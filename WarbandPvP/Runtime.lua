-- Session-only instance and combat safeguards. Never replace native methods.
local _,A=...
local P=A.WB
local R={deferred=0,blocked=0,cancelled=0}
A.Runtime=R
local hides={}
R.pauseMessage="TotalWarcraft is paused in this instance."
-- IsInRaid describes the roster. Only the player's current instance can
-- pause the world feed, including when entering solo or already in a raid.
local pauseTypes={party="dungeon",raid="raid",arena="arena",pvp="battleground",unknown="instance"}
local function instanceType()
    if P.Read(C_PvP and C_PvP.IsBattleground)==true then return "pvp" end
    local inside,kind=P.Read(IsInInstance)
    if inside==false and not kind then return "none" end
    if not kind or kind=="" or (inside==true and kind=="none") then
        kind=select(2,P.Read(GetInstanceInfo))
    end
    if inside==true and (not kind or kind=="" or kind=="none") then return "unknown" end
    return kind
end
function R.Outdoors()
    return not R.paused and instanceType()=="none"
end
function R.Paused()
    -- Check the native state too, in case a packet arrives before the zone event.
    return R.paused or pauseTypes[instanceType()]~=nil
end
function R.CheckZone()
    if not A.db then return end
    local kind=instanceType()
    if not kind then return end
    local zone,previous=pauseTypes[kind],R.pauseZone
    if zone==previous then return end
    R.pauseZone=zone
    R.paused=zone~=nil
    if zone and previous then
        -- A direct transfer between instances must never restart the queue
        -- or reset the time away from a warband.
        A.Trace("INSTANCE","still paused in "..zone)
        return
    end
    local w,f=A.warbands,A.finder
    A.pendingDetails=nil; A.pendingRequest=nil
    if zone then
        A.Trace("INSTANCE","paused world activity in "..zone)
--@dev
        if A.DiagnosticActive() then A.LayerCommand("stop") end
        if A.DamageDiagnosticActive() then A.DamageCommand("stop") end
        A.CancelPendingControls()
--@enddev
        R.since=GetTime()
        A.Outbound.dropped=A.Outbound.dropped+A.Outbound.Depth()
        w.queue={}; w.join=nil; w.invites={}; w.inviteConsents={}; w.records={}
        if w.timer then w.timer:Cancel(); w.timer=nil; w.timerInterval=nil end
        f.pending={}; f.search=nil; f.operation=nil
        if A.presenceTimer then A.presenceTimer:Cancel(); A.presenceTimer=nil end
        if A.timer then A.timer:Cancel(); A.timer=nil end
        if A.reportChannel.timer then
            A.reportChannel.timer:Cancel(); A.reportChannel.timer=nil; A.reportChannel.lastConnect=nil
        end
        A.records={}
        A.ClearPresence(); A.ClearScouting()
        R.DismissToast(); A.CloseWindows()
        A.UpdateAutoReports()
        A.Changed()
    else
        -- Discard work that belonged to the old roster. A long absence
        -- cannot silently restart an expired listing or recreate a party.
        A.Trace("INSTANCE","resumed world activity after "..previous)
        if w.host and GetTime()-(w.host.lastPublish or R.since)>=P.TTL then
            w.host=nil; w.subscribers={}
        end
        A.WarbandPrune()
        if w.host then w.host.dirty=true; w.host.lastPublish=nil end
        w.lastMaintenance=nil
        A.UpdateWarbandTimer()
        if A.presenceEnabled and not A.presenceTimer then
            A.presenceTimer=C_Timer.NewTicker(10,A.PresenceTick)
        end
        A.OnReportChannelEvent("PLAYER_ENTERING_WORLD")
        A.UpdateAutoReports()
        A.Changed()
    end
end
local zones=CreateFrame("Frame")
for _,event in ipairs({"PLAYER_LOGIN","PLAYER_ENTERING_WORLD","ZONE_CHANGED_NEW_AREA","UPDATE_BATTLEFIELD_STATUS"}) do
    pcall(zones.RegisterEvent,zones,event)
end
zones:SetScript("OnEvent",R.CheckZone)
function R.Locked()
    return P.Read(InCombatLockdown)~=false
end
function R.Protected(frame)
    if not frame or not R.Locked() then return false end
    -- Unknown protection is unsafe while locked. A different addon may
    -- anchor a secure control after our frame has already been displayed.
    return P.Read(frame.IsProtected,frame)~=false
end
function R.Hide(frame)
    if not frame then return end
    if R.Protected(frame) then
        if frame:IsShown() and not hides[frame] then
            hides[frame]=true
            R.deferred=R.deferred+1
            A.Trace("UI_DEFER","protected hide "..(frame.ctaName or "notification"))
        end
        return false
    end
    hides[frame]=nil
    frame:Hide()
    return true
end
function R.CanShow(frame)
    if R.Paused() and frame~=A.exportPanel then
--@dev
        if frame~=A.diagnosticExport and frame~=A.damageExport then return false end
--@enddev
--@release         return false
    end
    for other in pairs(hides) do
        if other~=frame and other:IsShown() and R.Protected(other) then return false end
    end
    local active=A.ActiveWindow()
    return not R.Protected(frame) and not (active and active~=frame and R.Protected(active))
        and not (A.toast and A.toast:IsShown() and R.Protected(A.toast))
end
function R.Show(frame)
    if not R.CanShow(frame) then
        R.cancelled=R.cancelled+1
        A.Print(R.Paused() and R.pauseMessage or "Open this window after combat.")
        return false
    end
    hides[frame]=nil
    frame:Show()
    return true
end
function R.Resume()
    if R.Locked() then return end
    for frame in pairs(hides) do
        hides[frame]=nil
        if frame:IsShown() then R.Hide(frame) end
    end
end
function R.DismissToast()
    if A.toastTimer then A.toastTimer:Cancel(); A.toastTimer=nil end
    if A.toast then
        A.toast.record=nil
        R.Hide(A.toast)
    end
end
function R.StartToast(frame)
    hides[frame]=nil
    frame:Show()
    local record=frame.record
    local timer
    timer=C_Timer.NewTimer(10,function()
        if A.toastTimer~=timer or A.toast~=frame or frame.record~=record then return end
        A.toastTimer=nil
        R.DismissToast()
    end)
    A.toastTimer=timer
end
--@dev
local function memory(refresh)
    -- These APIs report KiB for this addon only. Refreshing attribution can
    -- be expensive, so only request it on explicit demand outside combat.
    local api=C_AddOns or {}
    local read=api.GetAddOnMemoryUsage or GetAddOnMemoryUsage
    if not read then return "unavailable" end
    if refresh and not R.Locked() then P.Read(api.UpdateAddOnMemoryUsage or UpdateAddOnMemoryUsage) end
    local usage=P.Read(read,"WarbandPvP")
    if type(usage)=="number" and usage>=0 and usage<math.huge then
        return string.format("%.1f KiB",usage)
    end
    return "unavailable"
end
--@enddev
function R.Stats(refresh)
    local q=A.Outbound
    local zone=R.pauseZone or pauseTypes[instanceType()]
    return string.format("queue=%d/96 peak=%d paced=%d coalesced=%d sent=%d throttled=%d failed=%d dropped=%d stale=%d",
        q.Depth(),q.peak,q.paced,q.coalesced,q.sent,q.throttled,q.failed,q.dropped,q.stale)
        .." | UI deferred="..R.deferred.." cancelled="..R.cancelled.." blocked="..R.blocked
        .." | reports="..#A.List()
--@dev
        .." memory="..memory(refresh)
--@enddev
        .." world="..(zone and ("paused instance="..zone) or "active")
end
--@dev
function R.PrintStats()
    local text=R.Stats(true)
    A.Trace("PERF",text)
    A.Print(text)
    for prefix,b in pairs(A.Outbound.buckets) do
        A.Print(prefix.." sent="..b.sent.." throttled="..b.throttled.." failed="..b.failed)
    end
end
--@enddev
