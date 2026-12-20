-- One send boundary for all transports. Each registered prefix has its
-- own allowance, shared across routes. Only warband work may wait in line.
local _,A=...
local P,W=A.WB,A.warbands
local Q={buckets={},peak=0,paced=0,coalesced=0,sent=0,throttled=0,failed=0,dropped=0,stale=0}
A.Outbound=Q
local home=Enum and Enum.PartyCategory and Enum.PartyCategory.Home or 1
local CAP=96
local function bucket(prefix,now)
    local b=Q.buckets[prefix]
    if not b then
        b={tokens=10,at=now,sent=0,failed=0,throttled=0}
        Q.buckets[prefix]=b
    end
    b.tokens=math.min(10,b.tokens+math.max(0,now-b.at))
    b.at=now
    return b
end
function Q.Send(prefix,packet,route,target)
    if A.Runtime.Paused() then Q.dropped=Q.dropped+1; return false,"paused" end
    local b=bucket(prefix,GetTime())
    if b.tokens<1 then Q.dropped=Q.dropped+1; return false,"paced" end
    -- Debit attempts even on errors. Never treat local queuing as delivery.
    b.tokens=b.tokens-1
    local result=P.Read(C_ChatInfo and C_ChatInfo.SendAddonMessage,prefix,packet,route,target)
    local codes=Enum and Enum.SendAddonMessageResult or {}
    local ok=result==true or result==(codes.Success or 0)
    local reason
    if ok then
        Q.sent=Q.sent+1; b.sent=b.sent+1
    elseif result==(codes.AddonMessageThrottle or 3) or result==(codes.ChannelThrottle or 8) then
        b.tokens=0
        Q.throttled=Q.throttled+1; b.throttled=b.throttled+1
        reason="throttled"
    else
        Q.failed=Q.failed+1; b.failed=b.failed+1
        reason="rejected"
    end
--@dev
    A.LayerTx(prefix,packet,route,target,ok)
--@enddev
    return ok,reason
end
function Q.Depth()
    local n=0
    for _ in pairs(W.queue) do n=n+1 end
    return n
end
-- Broadcast once to a known audience. Never guess membership from a name
-- alone. Use the cached native roster, without requesting any server refresh.
-- Missing, oversized or ambiguous rosters keep the direct-message fallback.
function Q.SharedTargets(targets)
    local group=P.Read(IsInGroup,home)==true and P.Read(IsInRaid,home)==false
        and P.Read(UnitIsGroupLeader,"player")==true
    if group then
        for i=1,4 do
            local key=P.Key(P.UnitName("party"..i))
            if key then targets[key]=nil end
        end
    end
    if not next(targets) or P.Read(IsInGuild)~=true then return end
    local n=P.Read(GetNumGuildMembers)
    if type(n)~="number" or n<1 or n>1000 or n%1~=0 or type(GetGuildRosterInfo)~="function" then return end
    local matches={}
    for i=1,n do
        local name=P.Read(GetGuildRosterInfo,i)
        local key=P.Key(name)
        if key and targets[key] then matches[key]=(matches[key] or 0)+1 end
    end
    for key,count in pairs(matches) do if count==1 then targets[key]=nil end end
end
local terminal={E=true,L=true,X=true}
local priority={J=0,R=0,V=0,I=0,K=0,L=0,E=0,X=0,U=1,S=1,D=1,F=1}
local function before(a,b)
    if a.priority~=b.priority then return a.priority<b.priority end
    if a.order~=b.order then return a.order<b.order end
    return a.key<b.key
end
function Q.Enqueue(packet,route,target,key)
    if A.Runtime.Paused() then return false end
    local fields=P.Fields(packet)
    if not fields or not fields[2] then return false end
    local kind=fields[2]
    local rank=priority[kind] or (route=="WHISPER" and 3 or 2)
    local previous=W.queue[key]
    local depth=Q.Depth()
    if previous then
        Q.coalesced=Q.coalesced+1
    elseif depth>=CAP then
        local worst
        for _,item in pairs(W.queue) do
            if not worst or before(worst,item) then worst=item end
        end
        Q.dropped=Q.dropped+1
        if worst.priority<=rank then return false end
        W.queue[worst.key]=nil
    end
    local now=GetTime()
    local recipient=kind=="I" and fields[11] or (kind=="R" and target)
    local recruit=recipient and W.host and W.host.members[P.Key(recipient)]
    W.queue[key]={packet=packet,fields=fields,route=route,target=target,at=now,prefix=P.ActivePrefix(),
        key=key,order=previous and previous.order or now,priority=rank,session=W.session,
        recruitSession=recruit and recruit.session,waited=previous and previous.waited}
    Q.peak=math.max(Q.peak,math.min(CAP,depth+(previous and 0 or 1)))
    A.UpdateWarbandTimer()
    return true
end

local function roster()
--@dev
    if P.IsSimulation() then return A.WarbandSimulationInfo() end
--@enddev
    return A.WarbandNativeInfo()
end
local function current(item,now)
    local f=item.fields
    if not f or item.session~=W.session then return false end
    local kind=f[2]
    local h,m=W.host,W.member
    local key=P.Key(item.target)
    local pos=kind=="U" and 9 or (kind=="A" or kind=="G" or kind=="E") and 8 or 7
    local rule,region=A.CurrentScope()
    local own=P.Read(UnitFactionGroup,"player")
    if not rule or rule~=f[pos+1] or tostring(region)~=f[pos+2]
        or (own=="Horde" and "H" or own=="Alliance" and "A")~=f[pos] then return false end
    if item.route=="GUILD" and P.Read(IsInGuild)~=true then return false end
    if item.route=="PARTY" and (P.Read(IsInGroup,home)~=true or P.Read(IsInRaid,home)~=false
        or P.Read(UnitIsGroupLeader,"player")~=true) then return false end
    -- A goodbye can outlive the session it closes. Keep the original prefix.
    if terminal[kind] then return kind~="X" or not W.watches[key] end
    if not W.ready or not W.enabled or item.prefix~=P.ActivePrefix() then return false end
    if kind=="S" then return W.watches[key]~=nil end
    if kind=="D" or kind=="F" then return A.CurrentFinderPacket(f,key) end
    if kind=="J" then
        local j,r=W.join,W.records[f[3]]
        local info=roster()
        return j and j.untilAt>now and j.nonce==f[5] and j.ownerKey==key and r and r.session==f[4]
            and r.expiresAt>GetServerTime() and (r.recruiting or (m and m.id==r.id))
            and info and info.mode==f[10] and info.leader==f[11] and info.count==tonumber(f[12])
    end
    if kind=="V" or kind=="U" then
        if not m or m.untilAt<=now or m.id~=f[3] or m.session~=f[4] or m.memberSession~=f[5] then return false end
        local info=roster()
        if not info then return false end
        if kind=="U" then
            return key==m.ownerKey and info.mode==f[12] and info.leader==f[13] and info.count==tonumber(f[14])
        end
        local r=W.records[m.id]
        return r and r.session==m.session and r.expiresAt>GetServerTime() and info.mode=="solo"
            and key==P.Key(m.host) and key==P.Key(f[11]) and m.slot==tonumber(f[10])
    end
    if not h or h.id~=f[3] or W.session~=f[4] then return false end
    local info=roster()
    if not info or info.mode=="member" then return false end
    local peer=h.members[key]
    if kind=="A" or kind=="G" then
        local sub=W.subscribers[key]
        return item.route~="WHISPER" or (sub and sub.untilAt>now) or (peer and peer.untilAt>now)
    elseif kind=="K" then
        return peer and peer.untilAt>now and peer.session==f[5]
    elseif kind=="I" then
        local slot=tonumber(f[10])
        local group=h.groups[slot]
        local recruit=h.members[P.Key(f[11])]
        return group and not group.retired and group.key==key and peer and peer.untilAt>now
            and peer.slot==slot and recruit and recruit.slot==slot
            and recruit.untilAt>now and recruit.session==item.recruitSession
    elseif kind=="R" then
        local rate=W.rates[key]
        if not rate or rate.nonce~=f[5] then return false end
        if f[10]~="joined" then return true end
        local group=peer and h.groups[peer.slot]
        return group and not group.retired and group.key==P.Key(f[12]) and peer.untilAt>now
            and peer.slot==tonumber(f[11]) and peer.session==item.recruitSession
    end
    return false
end
local lastAttempt=-10
function Q.Flush()
    if A.Runtime.Paused() then return end
    local now=GetTime()
    if now-lastAttempt<.25 then return end
    local best
    for key,item in pairs(W.queue) do
        local kind=item.packet:sub(3,3)
        local ttl=(kind=="A" or kind=="G") and 31 or kind=="U" and 15 or 25
        if now-item.at>=ttl or not item.fields then
            W.queue[key]=nil; Q.stale=Q.stale+1
        elseif bucket(item.prefix,now).tokens<1 then
            if not item.waited then item.waited=true; Q.paced=Q.paced+1 end
        elseif not best or before(item,best) then best=item end
    end
    if not best then A.UpdateWarbandTimer(); return end
    if not current(best,now) then
        W.queue[best.key]=nil; Q.stale=Q.stale+1
        if best.fields[2]=="J" and W.join and W.join.nonce==best.fields[5] then
            W.join=nil
            A.Print("Group or listing changed. Check the warband before joining again.")
            A.RefreshWarbandUI()
        end
        A.UpdateWarbandTimer()
        return
    end
    W.queue[best.key]=nil; lastAttempt=now
    local ok,reason=Q.Send(best.prefix,best.packet,best.route,best.target)
    if reason=="throttled" and not best.retried and not W.queue[best.key] then
        best.retried=true
        W.queue[best.key]=best
    end
    W.sendStatus=ok and "accepted; delivery unconfirmed" or reason
    A.Trace("WARBAND_SEND",best.prefix.." "..best.route.." "..best.packet:sub(1,3).." "..W.sendStatus)
    A.UpdateWarbandTimer()
end
