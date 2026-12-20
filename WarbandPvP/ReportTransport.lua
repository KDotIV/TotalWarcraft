local _, A = ...
-- Keep the existing prefix and wire IDs for compatible legacy guild reception.
local PREFIX = "WBP_REPORT1"
local seq, rates, budget, refill = 0, {}, 12, 0
local function secret(v) return issecretvalue and issecretvalue(v) end
local function integer(s, lo, hi)
    if type(s) ~= "string" or not s:match("^%d+$") then return end
    local n = tonumber(s)
    if n and n >= lo and n <= hi then return n end
end
local function identity(sender)
    if not sender:find("-", 1, true) then
        local realm = A.WB and A.WB.Read(GetNormalizedRealmName)
        if type(realm) == "string" and realm ~= "" then sender = sender .. "-" .. realm end
    end
    return sender
end
local function key(sender)
    -- Compact sender namespace; sender comes from the event, never the payload.
    -- Forever first/surname separators must not create a second self-echo ID.
    sender = (A.WB and A.WB.Key(sender)) or sender
    local a, b = 5381, 17
    for i = 1, #sender do
        a = (a * 33 + sender:byte(i)) % 4294967296
        b = (b * 31 + sender:byte(i)) % 4294967296
    end
    return string.format("%.0f-%.0f", a, b)
end
function A.ReportID(sender,nonce) return "guild:"..key(identity(sender))..":"..nonce end
--@dev
function A.ReportNote(test, observed, unknown, synthetic)
    if test then
        return "Simulated PvP: " .. observed .. " observed players incl. reporter; " .. synthetic
            .. " synthetic. 100yd sample incomplete; " .. unknown .. " unknown range. Not real combat evidence."
    end
    return ""
end
--@enddev

function A.EncodeReport(r)
--@dev
    if r.kind ~= "report" or r.demo then return nil, "Transport supports player reports only." end
--@enddev
--@release     if r.kind ~= "report" then return nil, "Only player reports are supported." end
    seq = seq + 1
    local nonce = string.format("%d-%d-%d", GetServerTime(), math.floor(GetTime() * 1000) % 1000000000, seq)
--@dev
    local packet = table.concat({"1", r.test and "T" or "R", nonce, tostring(r.updatedAt),
--@enddev
--@release     local packet = table.concat({"1", "R", nonce, tostring(r.updatedAt),
        tostring(r.mapID), tostring(math.floor(r.x * 10000 + .5)), tostring(math.floor(r.y * 10000 + .5)),
        r.faction == "Horde" and "H" or "A", r.ruleset,
--@dev
        tostring(r.observedCount or 0), tostring(r.unknownRange or 0), tostring(r.syntheticCount or 0),
--@enddev
--@release         tostring(r.observedCount or 0), tostring(r.unknownRange or 0), "0",
        tostring(A.scopeRegion)}, "\t")
    if #packet > 255 then return nil, "Report exceeds message limit." end
    return packet
end

function A.DecodeReport(packet, sender)
    if type(packet) ~= "string" or #packet > 255 or type(sender) ~= "string" or #sender == 0 or #sender > 128 then return end
    local f = {}
    for value in (packet .. "\t"):gmatch("(.-)\t") do f[#f+1] = value; if #f > 13 then return end end
--@dev
    if #f ~= 13 or f[1] ~= "1" or (f[2] ~= "T" and f[2] ~= "R") then return end
--@enddev
--@release     if #f ~= 13 or f[1] ~= "1" or f[2] ~= "R" or f[12] ~= "0" then return end
    if #f[3] > 40 or not f[3]:match("^%d+%-%d+%-%d+$") then return end
    local now = GetServerTime()
    local time = integer(f[4], math.max(0, now - 299), now + 30)
    local map = integer(f[5], 1, 100000)
    local x, y = integer(f[6], 0, 10000), integer(f[7], 0, 10000)
--@dev
    local observed, unknown, synthetic = integer(f[10], 0, 64), integer(f[11], 0, 128), integer(f[12], 0, 4)
    if not time or not map or not x or not y or not observed or not unknown or not synthetic then return end
--@enddev
--@release     local observed, unknown = integer(f[10], 0, 64), integer(f[11], 0, 128)
--@release     if not time or not map or not x or not y or not observed or not unknown then return end
    if f[8] ~= "H" and f[8] ~= "A" then return end
    if f[9] ~= "pvp" and f[9] ~= "normal" and f[9] ~= "rp" and f[9] ~= "rppvp" and f[9] ~= "hardcore" then return end
    local region = integer(f[13], 1, 99)
    if not region or region ~= A.scopeRegion or f[9] ~= A.scopeRuleset then return end
--@dev
    local test = f[2] == "T"
    if test and synthetic ~= math.max(0, 4 - observed) then return end
    if not test and synthetic ~= 0 then return end
--@enddev

    sender = identity(sender)
    return {
        version=1, id=A.ReportID(sender,f[3]), kind="report",
        faction=f[8] == "H" and "Horde" or "Alliance", ruleset=f[9],
        mapID=map, x=x/10000, y=y/10000, updatedAt=time, expiresAt=time+300,
--@dev
        reporter=sender, title=test and "Simulated PvP report" or "PvP activity reported",
        test=test, count=test and (observed+synthetic) or 0, countUnknown=not test,
        observedCount=observed, unknownRange=unknown, syntheticCount=synthetic,
        note=A.ReportNote(test, observed, unknown, synthetic),
--@enddev
--@release         reporter=sender, title="PvP activity reported", count=0, countUnknown=true,
--@release         observedCount=observed, unknownRange=unknown,
--@release         note="",
    }
end

function A.ReportSend(r)
    if A.Runtime.Paused() then return false,A.Runtime.pauseMessage end
    if not A.RefreshScope() then return false, "Ruleset/region unavailable; network reporting disabled." end
    if not A.reportReady then return false, "Report messaging is unavailable; use /tw status." end
    local route="CHANNEL"
--@dev
    -- Development fixtures remain guild-only; never inject them into the public feed.
    if r.test then
        if not IsInGuild() then return false,"Test reports require a guild." end
        route="GUILD"
    end
--@enddev
    if route=="CHANNEL" and not A.ReportChannelID() then return false,"Report channel unavailable; use /tw status." end
    local packet, reason = A.EncodeReport(r)
    if not packet then return false, reason end
    -- Forever's second UnitName return is a surname; use the shared full identity.
    local sender = A.WB and A.WB.UnitName("player") or UnitName("player")
    if secret(sender) or type(sender) ~= "string" then return false, "Character identity unavailable." end
    local decoded = A.DecodeReport(packet, sender)
    if not decoded or not A.Validate(decoded, GetServerTime(), UnitFactionGroup("player"), A.db.ruleset) then
        return false, "Report could not be encoded safely."
    end
--@dev
    if decoded.test and not A.testMode then return false, "Enable test mode first." end
--@enddev

    local accepted=false
    if route=="CHANNEL" then accepted=A.SendReportChannel(PREFIX,packet) end
--@dev
    if route=="GUILD" then
        accepted=A.Outbound.Send(PREFIX,packet,"GUILD")
    end
--@enddev
    if not accepted then
        if A.Trace then A.Trace("REPORT_SEND", "rejected/unconfirmed") end
        return false, "Report send rejected or unconfirmed. No automatic retry."
    end
    if A.Trace then A.Trace("REPORT_SEND", "accepted route="..route.." id=" .. decoded.id .. " remoteAck=false") end
    -- Show the accepted submission locally. The same wire ID deduplicates self echo.
    local displayed, displayError = pcall(A.Receive, decoded, true)
    if not displayed then
        if A.TraceIssue then A.TraceIssue("REPORT_DISPLAY_ERROR",displayError) end
        A.Print("Report send accepted, but the local display failed. Use /tw export before reloading.")
    end
    if displayed and A.BeginEnemyScout then A.BeginEnemyScout(decoded,packet:match("^1\t[^\t]+\t([^\t]+)")) end
    return true, "Report send accepted; remote delivery is not confirmed."
end

function A.OnReportMessage(prefix, packet, route, sender, _, zoneID, localID, channelName)
    if secret(prefix) or prefix~=PREFIX or A.Runtime.Paused() then return end
--@dev
    A.LayerRx(prefix,packet,route,sender,localID,channelName)
--@enddev
    if secret(packet) or secret(route) or secret(sender) then return end
    if not A.db then return end
    if route=="CHANNEL" then
        if not A.IsReportChannel(localID,channelName) then return end
    elseif route~="GUILD" or not IsInGuild() then return end
    if type(sender)~="string" or #sender==0 or #sender>128 or sender:find("[|%c]") then return end
    local now = GetTime()
    budget = math.min(12, budget + math.max(0, now - refill)); refill = now
    if budget < 1 then return end
    budget = budget - 1
    if not A.RefreshScope() then return end
    local r = A.DecodeReport(packet, sender)
--@dev
    if not r or (r.test and (not A.testMode or route~="GUILD")) then return end
--@enddev
--@release     if not r then return end
    if not A.Validate(r, GetServerTime(), UnitFactionGroup("player"), A.db.ruleset) then return end
    if A.records[r.id] then
        if A.Trace then A.Trace("REPORT_DUPLICATE","route="..route.." id="..r.id) end
        return
    end
--@dev
    local rateKey = key(identity(sender)) .. (r.test and ":test" or ":real")
    if rates[rateKey] and now - rates[rateKey] < (r.test and 10 or 120) then return end
--@enddev
--@release     local rateKey = key(identity(sender))
--@release     if rates[rateKey] and now - rates[rateKey] < 120 then return end
    local size = 0
    for k, time in pairs(rates) do
        if now - time >= 120 then rates[k] = nil else size = size + 1 end
    end
    if size >= 128 and not rates[rateKey] then return end
    local accepted = A.Receive(r)
    if accepted then
--@dev
        if A.Trace then A.Trace("REPORT_RECEIVE", "route="..route.." id=" .. r.id .. " sender=" .. A.CleanText(sender,128) .. " test=" .. tostring(r.test)) end
--@enddev
--@release         if A.Trace then A.Trace("REPORT_RECEIVE", "route="..route.." id=" .. r.id .. " sender=" .. A.CleanText(sender,128)) end
        rates[rateKey] = now
--@dev
        A.Print((r.test and "[TEST] " or "") .. "Report received from " .. A.CleanText(sender,64) .. ".")
--@enddev
--@release         A.Print("Report received from " .. A.CleanText(sender,64) .. ".")
    end
end

function A.InitReportTransport()
    A.adapter = A.ReportSend
    local ci = C_ChatInfo
    if not ci or not ci.RegisterAddonMessagePrefix or not ci.SendAddonMessage then return end
    local ok, result = pcall(ci.RegisterAddonMessagePrefix, PREFIX)
    local success = Enum and Enum.RegisterAddonMessagePrefixResult and Enum.RegisterAddonMessagePrefixResult.Success or 0
    local duplicate = Enum and Enum.RegisterAddonMessagePrefixResult and Enum.RegisterAddonMessagePrefixResult.DuplicatePrefix or 1
    A.reportReady = ok and not secret(result) and (result == true or result == success or result == duplicate)
    if not A.reportReady then return end
    local frame = CreateFrame("Frame")
    frame:RegisterEvent("CHAT_MSG_ADDON")
    frame:SetScript("OnEvent", function(_, _, ...) A.OnReportMessage(...) end)
end
