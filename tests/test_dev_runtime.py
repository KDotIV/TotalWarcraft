"""Instance and combat checks shared by both installable Lua packages."""
from zipfile import ZipFile
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from layer_lab import boot, dev_modules
from restriction_lab import PROFILE, timing, fanout, pressure
from build_addon import build
from warband_network import WORLD
from finder_scenarios import MOCK
from auto_report_scenarios import SETUP as COMBAT

ZONES = {"pvp": "battleground", "party": "dungeon", "raid": "raid", "arena": "arena"}
INSTANCE_API = "function IsInInstance() return ZONE~=nil, ZONE or 'none' end"


def check(modules):
    def fresh(name="Scout One", login=""):
        lua = boot(modules, name, mock_extension=PROFILE + "\n" + INSTANCE_API + "\n" + login)
        lua.execute(WORLD)
        lua.execute(INSTANCE_API)
        lua.execute("""
    inGuild=true; GUILD_ROSTER={PLAYER}
    W=A.warbands; Q=A.Outbound; R=A.Runtime; P=A.WB
    """)
        if not login:
            lua.execute(MOCK)
        return lua


    sender = fresh("Reporter One")
    sender.execute("assert(A.Report()); assert(A.StartWarband('Outdoor patrol'))")
    report, listing = sender.globals().packets[1], sender.globals().packets[2]

    # In a battleground before login, even the first report channel join waits.
    login = fresh(login="C_PvP={IsBattleground=function() return true end}")
    login.execute("""
    assert(R.Paused() and not A.reportChannel.started and not A.ReportChannelID())
    SlashCmdList.WARBANDPVP("start Patrol")
    SlashCmdList.WARBANDPVP("layer start paused")
    assert(not W.host and not (A.DiagnosticActive and A.DiagnosticActive()) and sends==0)
    C_PvP.IsBattleground=function() return false end
    emitEvent("UPDATE_BATTLEFIELD_STATUS")
    assert(not R.Paused() and A.ReportChannelID() and A.Report())
    -- A queued battlefield by itself must not pause the outdoor client.
    emitEvent("UPDATE_BATTLEFIELD_STATUS")
    assert(not R.Paused())
    function IsInInstance() return true end
    function GetInstanceInfo() return "Warsong Gulch","pvp" end
    emitEvent("ZONE_CHANGED_NEW_AREA")
    assert(R.Paused() and not A.Report())
    """)


    def receiver():
        lua = fresh()
        lua.globals().report, lua.globals().listing = report, listing
        lua.execute("""
    A.SetWarbandsEnabled(true)
    function receiveBoth()
        Lab.receive("Reporter One",report)
        emitEvent("CHAT_MSG_ADDON","WBP_WB1",listing,"GUILD","Reporter One")
    end
    """)
        return lua


    # Exercise the same full pause and resume contract in every supported zone.
    for kind, label in ZONES.items():
        login = fresh(login=f"ZONE='{kind}'")
        login.execute("""
    assert(R.Paused() and not A.reportChannel.started and channelJoins==0)
    assert(not A.Report() and not A.StartWarband("Inside") and sends==0)
    ZONE=nil; emitEvent("PLAYER_ENTERING_WORLD")
    assert(R.Outdoors() and A.ReportChannelID() and channelJoins==1)
    """)
        client = receiver()
        client.globals().kind, client.globals().label = kind, label
        client.execute("""
    receiveBoth()
    assert(#A.List()==1 and Lab.size(W.records)==1 and A.toast:IsShown())
    oldRecord=A.List()[1]
    assert(A.StartWarband("Host Me")); finishListing()
    A.SetPresenceEnabled(true)
    if A.buildFlavor=="dev" then A.LayerCommand('start before'); assert(A.DiagnosticActive()) end
    assert(A.presenceTimer and W.timer and Q.Depth()>0)
    W.invites.old={}; W.inviteConsents.old={}; A.finder.pending.old={}
    A.pendingDetails=oldRecord.id; A.pendingRequest={}
    A.scouting.pending.old={}; A.scouting.orphans.old={}
    local before=sends
    ZONE=kind
    -- A late packet or key binding can beat PLAYER_ENTERING_WORLD.
    assert(not A.Report() and not A.Receive(oldRecord))
    emitEvent("PLAYER_ENTERING_WORLD")
    assert(R.Paused() and not (A.DiagnosticActive and A.DiagnosticActive()))
    assert(not W.timer and not A.presenceTimer and not A.timer and not A.minimapReports.timer)
    assert(not next(A.records) and not next(W.records) and not next(W.queue))
    assert(not next(A.scouting.pending) and not next(A.scouting.orphans))
    assert(not next(W.invites) and not next(W.inviteConsents) and not next(A.finder.pending))
    assert(not A.pendingDetails and not A.pendingRequest and not A.toast:IsShown())
    assert(A.finder.owned)
    finderEvent("LFG_LIST_ACTIVE_ENTRY_UPDATE",true)
    assert(not A.finder.owned and removes==0)
    assert(not A.Report() and not A.FinderSearch() and not A.WatchWarband("Reporter One"))
    assert(not A.StartWarband("No") and not A.JoinWarband("No"))
    assert(not A.InviteWarbandMember("Reporter One"))
    WarbandPvP.Open(); WarbandPvP.Warbands(); WarbandPvP.Report()
    assert(not A.ActiveWindow())
    assert(not Q.Send("WBP_REPORT1",report,"GUILD"))
    Lab.enter(); receiveBoth(); A.WarbandTick(); A.PresenceTick()
    emitEvent("GROUP_ROSTER_UPDATE"); emitEvent("PARTY_LEADER_CHANGED")
    advanceTimers(120); Lab.leave()
    assert(not A.autoReports.capture and not A.autoReports.timer)
    assert(not next(A.records) and not next(W.records) and not A.toast:IsShown())
    assert(sends==before and #invited==0 and updates==0 and removes==0 and searches==0)
    SlashCmdList.WARBANDPVP("perf")
    assert(A.SessionLogText():find("world=paused instance="..label,1,true))
    if A.buildFlavor=="dev" then
        SlashCmdList.WARBANDPVP("layer export last")
        assert(A.diagnosticExport:IsShown())
    end
    SlashCmdList.WARBANDPVP("export")
    assert(A.exportPanel:IsShown() and not (A.diagnosticExport and A.diagnosticExport:IsShown()))
    A.CloseWindows()
    ZONE=nil; emitEvent("PLAYER_ENTERING_WORLD"); advanceTimers(2)
    assert(not R.Paused() and not W.host and not W.member and not W.join)
    assert(A.presenceTimer and W.timer and not next(A.records))
    assert(sends==before and #invited==0 and #Lab.violations==0 and removes==0)
    assert(A.SessionLogText():find("resumed world activity",1,true))
    assert(A.Report())
    """)

    # Membership expires independently. Never replay invitations or a deferred
    # request for the old report, even after a protected popup can hide again.
    client = receiver()
    client.execute("""
    Lab.receive("Reporter One",report)
    assert(A.toast:IsShown())
    Lab.roots[A.toast]=true
    Lab.enter()
    W.member={untilAt=GetTime()+90}; W.join={untilAt=GetTime()+30}
    ZONE="pvp"; emitEvent("PLAYER_ENTERING_WORLD")
    assert(not W.join and not A.toast.record and R.deferred>0)
    advanceTimers(91); Lab.leave()
    assert(not A.toast:IsShown() and #Lab.violations==0)
    ZONE=nil; emitEvent("PLAYER_ENTERING_WORLD")
    assert(not W.member and not A.ActiveWindow() and #invited==0)
    """)

    client = receiver()
    client.execute("""
    ZONE="pvp"; emitEvent("PLAYER_ENTERING_WORLD")
    receiveBoth(); advanceTimers(6)
    assert(not next(A.records) and not next(W.records) and sends==0)
    ZONE=nil; emitEvent("PLAYER_ENTERING_WORLD")
    assert(not next(A.records) and not next(W.records))
    receiveBoth()
    assert(#A.List()==1 and Lab.size(W.records)==1 and A.toast:IsShown())
    """)

    # Keep the same raid roster while entering and exiting. Accept the remote
    # packet and send a manual report only after returning to the open world.
    client = receiver()
    client.execute("""
    RAID=true; PARTY={PLAYER,"Reporter One"}; nativeLeader="Reporter One"
    emitEvent("GROUP_ROSTER_UPDATE")
    assert(IsInRaid() and R.Outdoors() and not R.Paused())
    assert(not A.StartWarband("Still party only"))
    A.SetPresenceEnabled(true)
    assert(sentRoutes[1]=="RAID")
    local before=sends
    ZONE="raid"; emitEvent("PLAYER_ENTERING_WORLD"); receiveBoth()
    local started=R.since
    assert(R.Paused() and not next(A.records) and not A.Report())
    advanceTimers(10)
    ZONE="party"; emitEvent("ZONE_CHANGED_NEW_AREA")
    assert(R.since==started and R.pauseZone=="dungeon" and not A.presenceTimer)
    ZONE="arena"; emitEvent("PLAYER_ENTERING_WORLD"); receiveBoth()
    assert(R.since==started and sends==before and not next(A.records))
    ZONE=nil; emitEvent("PLAYER_ENTERING_WORLD")
    assert(IsInRaid() and R.Outdoors() and R.Stats():find("world=active",1,true))
    assert(not next(A.records))
    receiveBoth()
    assert(#A.List()==1 and A.toast:IsShown() and A.Report())
    assert(sentPrefixes[sends]=="WBP_REPORT1" and sentRoutes[sends]=="CHANNEL")
    """)

    # Confirmed incoming PvP damage must still trigger automatic reporting for
    # an open-world raid. Discard combat spanning an instance load.
    for outside in ("false", "nil"):
        client = fresh()
        client.execute(COMBAT)
        client.execute(f"function IsInInstance() if ZONE then return true,ZONE end return {outside},'none' end")
        client.execute("""
    RAID=true; PARTY={PLAYER,"Reporter One"}; rows={damage("Wide Guy",400)}
    -- Match the damage meter fixture, including a target outside our roster.
    function UnitGUID(u) return "Player-"..u end
    emitEvent("GROUP_ROSTER_UPDATE")
    fight(); assert(A.autoReports.capture)
    ZONE="raid"; emitEvent("PLAYER_ENTERING_WORLD"); peace()
    assert(not A.autoReports.capture and reportCount()==0)
    fight(); peace(); assert(reportCount()==0)
    ZONE=nil; emitEvent("PLAYER_ENTERING_WORLD")
    assert(IsInRaid() and R.Outdoors())
    fight(); peace()
    assert(reportCount()==1 and A.SessionLogText():find("incoming opposing-player damage confirmed",1,true))
    """)

    # An incomplete or unavailable primary API must never require a raid roster.
    client = fresh()
    client.execute("""
    function IsInInstance() return true end
    function GetInstanceInfo() return "Test dungeon","party" end
    emitEvent("ZONE_CHANGED_NEW_AREA")
    assert(R.pauseZone=="dungeon" and not IsInRaid())
    IsInInstance=nil
    function GetInstanceInfo() return "Test arena","arena" end
    emitEvent("PLAYER_ENTERING_WORLD")
    assert(R.pauseZone=="arena" and not A.Report())
    GetInstanceInfo=nil
    emitEvent("ZONE_CHANGED_NEW_AREA")
    assert(R.Paused())
    function IsInInstance() return false,"none" end
    emitEvent("PLAYER_ENTERING_WORLD")
    assert(R.Outdoors() and A.Report())
    """)

    # Bounded retries, separate allowance for a field report and current-session checks.
    for code in (3, 8):
        client = fresh()
        client.globals().code = code
        client.execute("""
    local send=C_ChatInfo.SendAddonMessage
    local count=0
    function C_ChatInfo.SendAddonMessage(prefix,...)
        if prefix==P.PREFIX then
            count=count+1
            if count<=2 then return code end
        end
        return send(prefix,...)
    end
    assert(A.StartWarband("Patrol"))
    assert(count==1 and Q.throttled==1 and Q.Depth()==2)
    assert(A.Report() and sentPrefixes[1]=="WBP_REPORT1")
    advanceTimers(.9); assert(count==1)
    advanceTimers(.2); assert(count==2 and Q.throttled==2 and Q.Depth()==1)
    advanceTimers(2); assert(count==3 and Q.Depth()==0 and Q.sent==2)
    assert(packets[2]:sub(3,3)=="G" and Q.paced>0 and Lab.denied==0)
    """)

    client = receiver()
    client.execute("""
    receiveBoth()
    local id=next(W.records)
    local function snapshot(i) return Q.Enqueue(listing,"WHISPER","Reporter One","state"..i) end
    for i=1,96 do assert(snapshot(i)) end
    assert(snapshot(1) and Q.coalesced==1 and not snapshot(97))
    assert(Q.Depth()==96 and Q.peak==96)
    -- Control work can replace a low priority snapshot under load.
    assert(A.JoinWarband(id))
    assert(Q.Depth()==95 and sends==1 and packets[1]:sub(3,3)=="J")
    W.queue={}; W.join=nil
    local p=P.Request("X",nil,nil,P.UUID())
    for i=1,96 do assert(Q.Enqueue(p,"WHISPER","Reporter One","urgent"..i)) end
    assert(not A.JoinWarband(id) and not W.join)
    assert(not A.WatchWarband("Reporter One") and not next(W.watches))
    CLOCK=CLOCK+26; Q.Flush()
    assert(Q.Depth()==0 and Q.stale==96 and sends==1)
    """)
    client = receiver()
    client.execute("""
    receiveBoth()
    assert(A.WatchWarband("Reporter One"))
    assert(A.JoinWarband(next(W.records)))
    PARTY={PLAYER,"Party Friend"}; nativeLeader="Party Friend"
    advanceTimers(.5)
    assert(not W.join and Q.stale>=1 and sends==1 and packets[1]:sub(3,3)=="S")
    """)

    client = fresh()
    client.execute("""
    local refreshes=0
    function UpdateAddOnMemoryUsage() refreshes=refreshes+1 end
    function GetAddOnMemoryUsage(name) assert(name=="WarbandPvP"); return 321.25 end
    SlashCmdList.WARBANDPVP("perf")
    if A.buildFlavor=="dev" then
    assert(refreshes==1 and A.SessionLogText():find("KiB",1,true))
    Lab.enter(); SlashCmdList.WARBANDPVP("perf")
    assert(refreshes==1)
    Lab.leave()
    function GetAddOnMemoryUsage() error("not available") end
    assert(R.Stats():find("memory=unavailable",1,true))
    else
        assert(not R.PrintStats and refreshes==0 and not A.SessionLogText():find("KiB",1,true))
    end
    local targets={["guest-one"]="Guest One"}
    GUILD_ROSTER={"Guest One","Guest One"}
    Q.SharedTargets(targets); assert(next(targets))
    GetGuildRosterInfo=nil
    Q.SharedTargets(targets); assert(next(targets))
    PARTY={PLAYER,"Guest One"}
    Q.SharedTargets(targets); assert(not next(targets))
    """)

    print("PASS: packaged", client.globals().A.buildFlavor,
          "instance pause, outdoor raid, expiry, protected alert, queue, backoff and audience checks.")


check(dev_modules())
_, manifest = build("release")
with ZipFile(manifest["zip"]) as archive:
    toc = archive.read("WarbandPvP/WarbandPvP.toc").decode().splitlines()
    release = [archive.read("WarbandPvP/" + line).decode() for line in toc if line.endswith(".lua")]
check(release)


def release_client(name):
    return boot(release, name, mock_extension=PROFILE)


assert len(timing(release_client)) == 18
watchers = fanout(release_client, 8)
assert watchers["positions"] == watchers["listings"] == 8 and watchers["throttled"] == 0
heap = pressure(release_client)
assert heap["expired"] and heap["received"] == 43200
print("PASS: production ZIP timing, eight-watcher delivery and report stress.", watchers, heap["retainedDeltaKiB"])
