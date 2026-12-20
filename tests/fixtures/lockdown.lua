-- Extra WoW mock rules, loaded only in the offline restriction lab.
-- "policy" is our conservative integration contract, not an assertion that
-- the underlying Blizzard function is protected on every build.
local L={combat=false, locked=false, roots={}, violations={}, buckets={}, denied=0, accepted=0}
Lab=L
function InCombatLockdown() return L.locked end
function UnitAffectingCombat() return L.combat end
function L.enter()
    assert(not L.combat)
    L.combat=true
    emitEvent("PLAYER_REGEN_DISABLED")
    L.locked=true
end
function L.leave()
    assert(L.combat)
    L.locked=false
    L.combat=false
    emitEvent("PLAYER_REGEN_ENABLED")
end

-- Restrictions extend from a protected frame to its parent and anchor
-- targets. Do not mark every sibling under UIParent as protected.
local function reaches(frame,wanted,visited)
    if type(frame)~="table" or visited[frame] then return false end
    if frame==wanted then return true end
    visited[frame]=true
    local point=frame.point
    return reaches(frame.parent,wanted,visited) or (point and reaches(point[2],wanted,visited))
end
function methods:IsProtected()
    for root in pairs(L.roots) do
        if reaches(root,self,{}) then return true end
    end
    return false
end
local function block(rule,fn)
    local event=rule=="forbidden" and "ADDON_ACTION_FORBIDDEN" or "ADDON_ACTION_BLOCKED"
    L.violations[#L.violations+1]={rule=rule,action=fn,event=event,clock=CLOCK,locked=L.locked}
    -- Report even if the addon pcalls the denied API. Keep the mock operation inert.
    emitEvent(event,"WarbandPvP",fn)
    return false
end
function methods:ClearAllPoints() self.point=nil end
function methods:SetParent(parent) self.parent=parent end
function methods:SetAttribute(k,v) self.attributes=self.attributes or {}; self.attributes[k]=v end
local function frameGuard(name,fn)
    return function(self,...)
        if L.locked and self:IsProtected() then return block("protected frame",name) end
        return fn(self,...)
    end
end
for _,name in ipairs({"Hide","Show","SetPoint","ClearAllPoints","SetParent","SetAttribute","SetSize","SetWidth","SetHeight"}) do
    methods[name]=frameGuard(name,methods[name])
end
function L.guard(t,key,label,rule)
    local original=assert(t[key],key)
    t[key]=function(...)
        if L.locked then return block(rule or "policy",label) end
        return original(...)
    end
end
function SetBinding() return true end
function SaveBindings() return true end
function GetBindingKey() end
function GetBindingAction() return "" end
function GetCurrentBindingSet() return 1 end
L.guard(_G,"SetBinding","SetBinding","binding")
L.guard(_G,"SaveBindings","SaveBindings","binding")
function TargetUnit() return block("forbidden","TargetUnit") end
function L.sharedUI()
    L.roots[WorldMapFrame]=true
    for _,k in ipairs({"SetMapID","AcquirePin","RemoveAllPinsByTemplate","AddDataProvider"}) do
        L.guard(WorldMapFrame,k,"WorldMapFrame:"..k)
    end
    for _,k in ipairs({"Search","CreateListing","UpdateListing","RemoveListing","ClearCreationTextFields"}) do
        L.guard(C_LFGList,k,"C_LFGList."..k)
    end
    if C_PartyInfo then L.guard(C_PartyInfo,"InviteUnit","C_PartyInfo.InviteUnit") end
end

-- Only the documented per-prefix allowance is modeled. No invented bandwidth
-- cap across the whole connection. A rejected send never reaches a peer.
Enum.SendAddonMessageResult.AddonMessageThrottle=3
local send=C_ChatInfo.SendAddonMessage
function C_ChatInfo.SendAddonMessage(prefix,...)
    local b=L.buckets[prefix] or {tokens=10,last=CLOCK,accepted=0,denied=0}
    L.buckets[prefix]=b
    b.tokens=math.min(10,b.tokens+CLOCK-b.last)
    b.last=CLOCK
    if b.tokens<1 then
        L.denied=L.denied+1; b.denied=b.denied+1; attempts=attempts+1
        return Enum.SendAddonMessageResult.AddonMessageThrottle
    end
    b.tokens=b.tokens-1
    local result=send(prefix,...)
    if result==0 then b.accepted=b.accepted+1; L.accepted=L.accepted+1 end
    return result
end
function L.size(t)
    local n=0
    for _ in pairs(t) do n=n+1 end
    return n
end
function L.receive(sender,packet)
    emitEvent("CHAT_MSG_ADDON","WBP_REPORT1",packet,"CHANNEL",sender,"",0,
              A.ReportChannelID(),"TotalWarcraftReportComms")
end
function L.clean()
    -- Drop only test recorder history. Keep active timers, live frames,
    -- addon tables, session entries, and pooled pins in the heap sample.
    local active={}
    for _,timer in ipairs(timers) do
        if not timer.cancelled then active[#active+1]=timer end
    end
    timers=active
    messages={}
    collectgarbage("collect")
    collectgarbage("collect")
    return collectgarbage("count")
end
