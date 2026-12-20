local _, A = ...
local LIMIT, MAX_SECONDS = 1200, 900
local db, frame, ticker, started, session, lastSnapshot, pending
local trial, moves, refreshPending, lastTransferEvent
local packetCount, packetSkipped, packetBytes = 0, 0, 0
local home = Enum and Enum.PartyCategory and Enum.PartyCategory.Home or 1
local counts, eventTimes = {}, {}
local evidenceSecond, evidenceBudget, evidenceSkipped = -1, 200, 0
local function secret(v) return issecretvalue and issecretvalue(v) end
local function scalar(v)
    if secret(v) then return "<secret>" end
    local kind = type(v)
    if kind == "string" then return v:gsub("|", ""):gsub("[%c]", " "):sub(1, 120) end
    if kind == "number" then
        return v == v and math.abs(v) < math.huge and tostring(v) or "<nonfinite>"
    end
    if kind == "boolean" then return v and "true" or "false" end
    return kind == "nil" and "nil" or "<" .. kind .. ">"
end
local function probe(fn, ...)
    if type(fn) ~= "function" then return "<unavailable>", "<unavailable>", "<unavailable>", "<unavailable>" end
    local ok, a, b, c, d = pcall(fn, ...)
    if not ok then return "<error>", "<error>", "<error>", "<error>" end
    return scalar(a), scalar(b), scalar(c), scalar(d)
end
local function add(kind, message)
    if not db then return end
    local row = string.format("%d t=%.3f run=%s %s %s", GetServerTime(), GetTime(), session or "manual", kind, message)
    db.entries[#db.entries+1] = row:sub(1, 1600)
    if #db.entries > LIMIT then table.remove(db.entries, 1); db.dropped = db.dropped + 1 end
end
function A.DiagnosticActive() return started ~= nil end
-- Called only with small, locally generated strings by the reporting adapters.
function A.DiagnosticTrace(kind, message)
    if started then add(kind, message) end
end
-- Called only by our own transports. No chat hooks or global API replacements.
-- Hex protects tabs, UTF-8 and WoW escape sequences during clipboard export.
local prefixes = {WBP_REPORT1=true, WBP_PRES1=true, WBP_WB1=true, WBP_WBT1=true, WBP_SCOUT1=true, WBP_CTL1=true}
local routes = {CHANNEL=true, PARTY=true, RAID=true, GUILD=true, WHISPER=true}
local function hex(s)
    if not s or s=="" then return "-" end
    return (s:gsub(".", function(c) return string.format("%02x", c:byte()) end))
end
local function optionalText(v)
    return not secret(v) and (v==nil or (type(v)=="string" and #v<=128))
end
local function capture(direction,prefix,body,route,peer,result,channelID,channelName)
    if secret(prefix) or not prefixes[prefix] then return end
    if packetCount>=256 or secret(body) or type(body)~="string" or #body>255
        or secret(route) or not routes[route] or not optionalText(peer)
        or secret(channelID) or not optionalText(channelName) then
        packetSkipped=packetSkipped+1; return
    end
    local sender=A.WB.UnitName("player")
    local record="dir="..direction.." prefix="..prefix.." route="..route.." peer="..hex(peer)
        .." result="..result.." channel="..scalar(channelID).." channelName="..hex(channelName)
        .." localID="..probe(A.ReportChannelID).." actor="..hex(optionalText(sender) and sender)
        .." guild="..probe(IsInGuild).." faction="..probe(UnitFactionGroup,"player")
        .." scope="..scalar(A.scopeRuleset).."/"..scalar(A.scopeRegion)
        .." test="..tostring(A.testMode==true).." simulation="..tostring(A.WB.IsSimulation())
        .." discovery="..tostring(A.warbands.enabled==true).." presence="..tostring(A.presenceEnabled==true)
        .." bytes="..#body.." hex="..hex(body)
    if #record>1450 or packetBytes+#record>131072 then packetSkipped=packetSkipped+1; return end
    packetBytes=packetBytes+#record; packetCount=packetCount+1
    add("WIRE",record)
end
function A.LayerRx(prefix,body,route,sender,channelID,channelName)
    if started and not pcall(capture,"RX",prefix,body,route,sender,"received",channelID,channelName) then
        packetSkipped=packetSkipped+1
    end
end
function A.LayerTx(prefix,body,route,target,accepted)
    if started and not pcall(capture,"TX",prefix,body,route,target,accepted and "accepted" or "unconfirmed") then
        packetSkipped=packetSkipped+1
    end
end
-- Mirror the client's party tooltip only for an explicit Sharding reason.
-- A nil reason, a visible unit or a shared map alone cannot identify a layer.
local function observation(unit, mine)
    local phase, phaseName = probe(UnitPhaseReason, unit), nil
    local reason = Enum and Enum.PhaseReason
    if reason then
        for key, value in pairs(reason) do
            if not secret(value) and phase == tostring(value) then
                phaseName, phase = key, key .. "(" .. phase .. ")"
                break
            end
        end
    end
    local shard = unit == "player" and mine or probe(UnitInPartyShard, unit)
    local connected, visible = probe(UnitIsConnected, unit), probe(UnitIsVisible, unit)
    local state = "unknown"
    if connected == "false" then state = "offline"
    elseif unit == "player" or probe(UnitIsUnit, unit, "player") == "true" then state = "self"
    elseif phaseName == "Sharding" then
        state = "sharding"
        if mine == "true" and shard == "false" then state = "peer-outside"
        elseif mine == "false" and shard == "true" then state = "self-outside"
        elseif mine == "false" and shard == "false" then state = "both-outside" end
    elseif phaseName then state = "other-phase"
    elseif phase == "nil" and visible == "true" and connected == "true" then state = "visible-locally" end
    return "partyShard=" .. shard .. " phase=" .. phase .. " visible=" .. visible
        .. " connected=" .. connected .. " observation=" .. state
end
local function unitRow(unit, mine)
    local name, realm = probe(UnitFullName, unit)
    local first, second = probe(UnitName, unit)
    local distance, checked = probe(UnitDistanceSquared, unit)
    local peer = A.PresencePeerForUnit and A.PresencePeerForUnit(unit)
    local index = tonumber(unit:match("^raid(%d+)$"))
    local subgroup = index and select(3, probe(GetRaidRosterInfo, index))
    local observed = observation(unit, mine)
    return "unit=" .. unit .. " guid=" .. probe(UnitGUID, unit)
        .. " fullName=" .. name .. " realm=" .. realm .. " unitName=" .. first .. "/" .. second
        .. " exists=" .. probe(UnitExists, unit) .. (subgroup and " subgroup=" .. subgroup or "")
        .. " player=" .. probe(UnitIsPlayer, unit) .. " leader=" .. probe(UnitIsGroupLeader, unit)
        .. " map=" .. probe(C_Map and C_Map.GetBestMapForUnit, unit)
        .. " " .. observed .. " distanceSq=" .. distance .. " checked=" .. checked
        .. " pvpFlag=" .. probe(UnitIsPVP, unit) .. " combat=" .. probe(UnitAffectingCombat, unit)
        .. " hostile=" .. probe(UnitCanAttack, "player", unit)
        .. " targetMatches=" .. probe(UnitIsUnit, "target", unit)
        .. " peerAge=" .. (peer and tostring(math.max(0, GetServerTime()-peer.updatedAt)) or "none"),
        unit .. " " .. first .. " " .. observed
end
local function groupContext()
    local raid, grouped = probe(IsInRaid, home), probe(IsInGroup, home)
    local mode = "unknown"
    if raid == "true" then mode = "raid"
    elseif raid == "false" and grouped == "true" then mode = "party"
    elseif raid == "false" and grouped == "false" then mode = "solo" end
    local size = probe(GetNumGroupMembers, home)
    local seconds = probe(GetEvictionTimeRemaining)
    local refresh = refreshPending and "pending" or (tonumber(seconds) or 0) > 0 and "countdown" or "unobserved"
    return mode, size, "group=" .. mode .. " members=" .. size .. " refresh=" .. refresh
        .. " eviction=" .. seconds .. " transfers=" .. (moves or 0)
end
local function snapshot(label, show)
    if not db then return end
    lastSnapshot = GetTime(); pending = false
    local mode, size, context = groupContext()
    if started and trial and not trial.joined and mode == trial.mode and size == "3" then
        trial.joined, trial.nextAt = lastSnapshot, 30
        add("CHECKPOINT", "trio observed " .. context)
        A.Print("Three in the " .. mode .. ". Sampling again in 30 and 60 seconds. Check who you can see.")
    end
    local loc = A.CurrentLocation and A.CurrentLocation()
    local location = loc and (scalar(loc.mapID) .. ":" .. scalar(loc.x) .. "," .. scalar(loc.y)) or "unavailable"
    add("SNAPSHOT", "label=" .. scalar(label) .. " location=" .. location
        .. " scope=" .. scalar(A.scopeRuleset) .. "/" .. scalar(A.scopeRegion)
        .. " combatLock=" .. probe(InCombatLockdown) .. " " .. context
        .. " test=" .. tostring(A.testMode == true) .. " presence=" .. tostring(A.presenceEnabled == true)
        .. " reports=" .. #A.List() .. " peers=" .. #(A.PresenceList and A.PresenceList() or {}))
    if show then A.Print(context .. " | observations from this client only") end
    local mine = probe(UnitInPartyShard, "player")
    local function record(unit)
        local detail, summary = unitRow(unit, mine)
        add("UNIT", detail)
        if show then A.Print(summary) end
    end
    record("player")
    local raid = mode == "raid"
    for i = 1, raid and 40 or 4 do
        local unit = (raid and "raid" or "party") .. i
        if probe(UnitExists, unit) == "true" then record(unit) end
    end
    for _, unit in ipairs({"target", "focus"}) do
        if probe(UnitExists, unit) == "true" then add("UNIT", unitRow(unit, mine)) end
    end
end
local function flushEvidence()
    local keys = {}
    for key in pairs(counts) do keys[#keys+1] = key end
    table.sort(keys)
    for _, key in ipairs(keys) do add("EVIDENCE", key .. " events=" .. counts[key]) end
    if evidenceSkipped > 0 then add("EVIDENCE_DROPPED", tostring(evidenceSkipped) .. " over 200 events/second cap") end
    evidenceSkipped = 0
    counts = {}
end
function A.EvidenceStatus()
    return "confirmedParticipants=unknown source=none; UNIT_COMBAT has no attacker; flags/targets/presence are context only"
end
local function stop(reason)
    if not started then return end
    flushEvidence(); snapshot("stop")
    add("WIRE_STATS","saved="..packetCount.." skipped="..packetSkipped)
    if A.Runtime then add("PERF",A.Runtime.Stats(false)) end
    add("STOP", reason or "user")
    started, trial, refreshPending = nil, nil, nil
    if ticker then ticker:Cancel(); ticker = nil end
    if frame then frame:UnregisterAllEvents() end
    pending = false
end
local EVENTS = {"SHARD_TRANSFER_IMMINENT", "SHARD_TRANSFER", "SHARD_TRANSFER_CANCELLED",
    "GROUP_ROSTER_UPDATE", "GROUP_JOINED", "GROUP_LEFT", "PARTY_LEADER_CHANGED",
    "PARTY_INVITE_REQUEST", "PARTY_INVITE_CANCEL", "ZONE_CHANGED_NEW_AREA", "PLAYER_ENTERING_WORLD",
    "UNIT_PHASE", "UNIT_CONNECTION", "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED",
    "PLAYER_TARGET_CHANGED", "PLAYER_FOCUS_CHANGED", "GAME_RULES_CHANGED", "PLAYER_LOGOUT",
    "UNIT_COMBAT", "UNIT_SPELLCAST_SENT", "UNIT_SPELLCAST_SUCCEEDED"}
local function evidence(event, unit, action)
    local second = math.floor(GetTime())
    if second ~= evidenceSecond then evidenceSecond = second; evidenceBudget = 200 end
    if evidenceBudget <= 0 then evidenceSkipped = math.min(1000000,evidenceSkipped+1); return end
    evidenceBudget = evidenceBudget - 1
    if secret(unit) or type(unit) ~= "string" then return end
    local allowed = unit == "player" or unit == "target" or unit == "focus"
        or unit:match("^party[1-4]$") or unit:match("^raid%d+$")
    if not allowed then return end
    local index = tonumber(unit:match("^raid(%d+)$"))
    if index and (index < 1 or index > 40) then return end
    -- Only count event occurrence and affected-unit context. Never inspect amount,
    -- spell target, cast GUID or other payloads; never infer the missing attacker.
    local key = event .. " unit=" .. unit
    if event == "UNIT_COMBAT" then
        local safeAction = scalar(action)
        if safeAction ~= "WOUND" and safeAction ~= "HEAL" and safeAction ~= "DODGE"
            and safeAction ~= "PARRY" and safeAction ~= "BLOCK" and safeAction ~= "MISS" then safeAction = "other/unknown" end
        key = key .. " action=" .. safeAction
    end
    key = key .. " player=" .. probe(UnitIsPlayer, unit) .. " attribution=unknown"
    counts[key] = math.min(1000000, (counts[key] or 0) + 1)
end
function A.OnDiagnosticEvent(event, ...)
    if not started then return end
    if event == "UNIT_COMBAT" or event == "UNIT_SPELLCAST_SENT" or event == "UNIT_SPELLCAST_SUCCEEDED" then
        evidence(event, ...); return
    end
    local now = GetTime()
    -- Invitations can arrive back to back. Keep only the inviter and the
    -- sixth field. It describes the invite, never the final placement.
    local extra = ""
    local transfer = event:match("^SHARD_TRANSFER")
    if event == "PARTY_INVITE_REQUEST" then
        local cross = select(6, ...)
        local hint = secret(cross) and "<secret>" or type(cross) == "boolean" and tostring(cross) or "<unavailable>"
        extra = " isCrossShard=" .. hint
    elseif eventTimes[event] and now - eventTimes[event] < .25
        and (not transfer or event == lastTransferEvent) then pending = true; return end
    eventTimes[event] = now
    if transfer then lastTransferEvent = event end
    if event == "SHARD_TRANSFER_IMMINENT" then
        refreshPending = true
        A.Print("World refresh pending. Check Blizzard's notice when safe.")
    elseif event == "SHARD_TRANSFER" or event == "SHARD_TRANSFER_CANCELLED" then
        refreshPending = false
        if event == "SHARD_TRANSFER" then moves = moves + 1 end
        A.Print(event == "SHARD_TRANSFER" and "Local transfer recorded. Recheck who you can see." or "World refresh cancelled.")
    elseif event == "PLAYER_ENTERING_WORLD" then refreshPending = nil end
    local arg = ...
    add("EVENT", event .. " arg=" .. scalar(arg) .. extra .. " eviction=" .. probe(GetEvictionTimeRemaining))
    if event == "PLAYER_LOGOUT" then stop("logout"); return end
    if transfer or event == "PARTY_INVITE_REQUEST" or event == "GROUP_JOINED"
        or (trial and not trial.joined and event == "GROUP_ROSTER_UPDATE")
        or not lastSnapshot or now - lastSnapshot >= 1 then snapshot(event) else pending = true end
end
local function start(label)
    stop("restart")
    session = scalar(label ~= "" and label or "test"):sub(1, 40) .. "-" .. GetServerTime()
    started = GetTime(); eventTimes = {}; counts = {}; evidenceSecond=-1; evidenceSkipped=0
    moves, refreshPending, lastTransferEvent = 0, nil, nil
    trial = (label == "party" or label == "raid") and {mode=label} or nil
    packetCount, packetSkipped, packetBytes = 0, 0, 0
    add("START", "addon=" .. (A.release or "unknown") .. " checks=3 build=" .. probe(GetBuildInfo)
        .. " buildNumber=" .. select(2, probe(GetBuildInfo)) .. " player=" .. probe(UnitName, "player"))
    add("POLICY", "Includes TotalWarcraft addon payloads, names and locations. Review before sharing. No chat or automatic upload.")
    if not frame then frame = CreateFrame("Frame"); frame:SetScript("OnEvent", function(_, event, ...) A.OnDiagnosticEvent(event, ...) end) end
    for _, event in ipairs(EVENTS) do
        local ok, result = pcall(frame.RegisterEvent, frame, event)
        add("REGISTER", event .. "=" .. (ok and not secret(result) and result ~= false and "ok" or "unavailable"))
    end
    snapshot("start")
    ticker = C_Timer.NewTicker(1, function()
        if not started then return end
        if GetTime() - started >= MAX_SECONDS then stop("15-minute limit"); A.Print("Diagnostic capture stopped at 15 minutes."); return end
        local now = GetTime()
        if trial and trial.nextAt and now - trial.joined >= trial.nextAt then
            local label = "trio+" .. trial.nextAt .. "s"
            trial.nextAt = trial.nextAt == 30 and 60 or nil
            flushEvidence(); snapshot(label)
            A.Print(label .. " captured. Record visibility with /tw layer mark <who you see>.")
        elseif pending or now - (lastSnapshot or 0) >= 5 then flushEvidence(); snapshot("sample") end
    end)
    A.diagnosticTicker = ticker
    A.Print("Layer checks v3 recording TotalWarcraft packets, names and locations locally for up to 15 minutes. /tw layer stop then /tw layer export last.")
end
function A.DiagnosticText(last)
    if not db then return "Diagnostics not initialized." end
    local first = 1
    if last then
        for i = #db.entries, 1, -1 do
            if db.entries[i]:match("^%d+ t=[%d%.]+ run=.- START addon=") then first = i; break end
        end
    end
    return "TotalWarcraft diagnostics v3 | addon=" .. (A.release or "unknown") .. " | dropped=" .. db.dropped
        .. "\nLocal observations; merge all testers' exports by server time and run label. Not proof of layer/PvP by itself.\n"
        .. "NPC/object GUIDs are opaque session-local observations; do not compare them across clients to infer a layer.\n"
        .. table.concat(db.entries, "\n", first)
end
local function export(last)
    if started then flushEvidence() end
    if not A.diagnosticExport then
        local f = CreateFrame("Frame", "WarbandPvPDiagnosticExport", UIParent, "BackdropTemplate")
        f:SetSize(760,480); f:SetPoint("CENTER"); f:SetFrameStrata("DIALOG"); f:SetClampedToScreen(true)
        f:SetBackdrop({bgFile="Interface\\Buttons\\WHITE8X8"}); f:SetBackdropColor(.04,.05,.07,.98)
        local title = f:CreateFontString(nil,"OVERLAY","GameFontNormal")
        title:SetPoint("TOPLEFT",16,-14); title:SetText("TotalWarcraft diagnostics - Ctrl+A, Ctrl+C to copy; Escape to close")
        local close = CreateFrame("Button",nil,f,"UIPanelCloseButton"); close:SetPoint("TOPRIGHT")
        close:SetScript("OnClick",function() A.Runtime.Hide(f) end)
        local scroll = CreateFrame("ScrollFrame",nil,f,"UIPanelScrollFrameTemplate")
        scroll:SetPoint("TOPLEFT",16,-42); scroll:SetPoint("BOTTOMRIGHT",-32,16)
        local edit = CreateFrame("EditBox",nil,scroll)
        edit:SetMultiLine(true); edit:SetFontObject(ChatFontNormal); edit:SetWidth(700); edit:SetAutoFocus(false)
        edit:SetScript("OnEscapePressed",function() A.Runtime.Hide(f) end)
        scroll:SetScrollChild(edit); f.edit=edit; A.diagnosticExport=f
        table.insert(UISpecialFrames,"WarbandPvPDiagnosticExport")
        A.RegisterWindow(f); f:Hide()
    end
    local f=A.diagnosticExport
    if not A.Runtime.Show(f) then return end
    f.edit:SetText(A.DiagnosticText(last)); f.edit:SetFocus(); f.edit:HighlightText()
end
function A.LayerCommand(input)
    local cmd, arg = input:match("^%s*(%S*)%s*(.-)%s*$")
    if cmd == "start" then start(arg)
    elseif cmd == "stop" then stop("user"); A.Print("Capture stopped. /tw layer export or reload/logout to save it to disk.")
    elseif cmd == "snap" then
        flushEvidence(); snapshot(arg, true)
    elseif cmd == "mark" then add("MANUAL", scalar(arg)); A.Print("Manual observation recorded (not automatic verification).")
    elseif cmd == "export" then export(arg == "last")
    elseif cmd == "clear" then
        stop("clear"); db.entries={}; db.dropped=0; session=nil; moves=0
        packetCount, packetSkipped, packetBytes = 0, 0, 0
        A.Print("Diagnostic log cleared.")
    else
        local _, _, context = groupContext()
        A.Print("Layer checks v3 | " .. (A.release or "dev") .. " | capture " .. (started and "ON" or "OFF")
            .. " | packets=" .. packetCount .. " skipped=" .. packetSkipped
            .. " | " .. context .. " | rows=" .. #db.entries .. " | dropped=" .. db.dropped)
        A.Print("/tw layer start <party|raid|label> | snap <label> | mark <observation> | stop | export [last] | clear")
    end
end
function A.InitDiagnostics()
    if type(WarbandPvPDiagnosticsDB) ~= "table" then WarbandPvPDiagnosticsDB = {} end
    db = WarbandPvPDiagnosticsDB
    local valid = {}
    if type(db.entries) == "table" then
        for i = math.max(1, #db.entries-LIMIT+1), #db.entries do
            local row = db.entries[i]
            if not secret(row) and type(row) == "string" then valid[#valid+1]=row:sub(1,1600) end
        end
    end
    db.entries=valid
    if secret(db.dropped) or type(db.dropped) ~= "number" or db.dropped ~= db.dropped
        or db.dropped < 0 or db.dropped > 1000000000 then db.dropped=0 end
    db.version=1
    -- Capturing never resumes on login/reload. Existing logs remain available.
end
