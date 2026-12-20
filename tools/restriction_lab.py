"""Offline scenarios for layer_lab.py --stress. No WoW install or account needed."""
import json
from pathlib import Path

from finder_scenarios import MOCK as FINDER
from minimap_scenarios import SETUP as MINIMAP
from warband_network import Network, WORLD

PROFILE = (Path(__file__).resolve().parents[1] / "tests/fixtures/lockdown.lua").read_text(encoding="utf-8")


def violations(lua):
    records = lua.globals().Lab.violations
    return [dict(records[i]) for i in range(1, len(records) + 1)]


def controls(client):
    lua = client("Control One")
    lua.execute("""
    A.LayerCommand("start synthetic-controls")
    local parent=CreateFrame("Frame")
    local anchor=CreateFrame("Frame")
    local secure=CreateFrame("Button",nil,parent)
    secure:SetPoint("CENTER",anchor)
    Lab.roots[secure]=true
    Lab.enter()
    assert(secure:IsProtected() and parent:IsProtected() and anchor:IsProtected())
    assert(secure:SetAttribute("test",true)==false and not secure.attributes)
    assert(parent:Show()==false and not parent:IsShown())
    assert(anchor:SetPoint("TOP")==false and not anchor.point)
    assert(SetBinding("F9","WARBANDPVP_OPEN")==false)
    local normal=CreateFrame("Frame",nil,parent)
    normal:Show()
    assert(normal:IsShown())
    Lab.leave()
    secure:ClearAllPoints()
    assert(not anchor:IsProtected())
    assert(TargetUnit("target")==false)
    A.LayerCommand("stop")
    for _,v in ipairs(Lab.violations) do
        local text=v.event.." namedAddon=WarbandPvP function="..v.action
        assert(A.DiagnosticText(true):find(text,1,true))
        assert(A.SessionLogText():find(text,1,true))
    end
    """)
    result = violations(lua)
    assert len(result) == 5
    return result


def protected_alert(client, logs):
    """Injected dependency, not a claim about any installed third-party addon."""
    sender = client("Reporter One")
    sender.execute("assert(A.Report())")
    def setup():
        observer = client("Observer Two")
        observer.execute("""
    A.LayerCommand("start synthetic-anchor")
    Lab.receive("Reporter One",...)
    local child=CreateFrame("Button")
    Lab.roots[child]=true
    -- Simulate another UI component anchoring a secure control to the alert.
    child:SetPoint("TOP",A.toast)
    assert(A.toast:IsProtected())
    Lab.enter()
    """, sender.globals().packets[1])
        return observer

    # A deliberately unguarded action remains the positive control, separate
    # from the current dev ZIP's button and its recorded session.
    observer = setup()
    observer.execute("""
    A.UIAction("report notification", function() A.toast:Hide() end)()
    assert(A.toast:IsShown())
    assert(A.SessionLogText():find("recentAction=report notification",1,true))
    assert(A.DiagnosticText(true):find("function=Hide",1,true))
    Lab.leave()
    advanceTimers(.1)
    A.LayerCommand("stop")
    """)
    denied = violations(observer)
    assert len(denied) == 1 and denied[0]["action"] == "Hide"
    if logs:
        logs.mkdir(parents=True, exist_ok=True)
        title = "SIMULATION ONLY | Injected secure anchor to a TotalWarcraft alert\n"
        addon = observer.globals().A
        (logs / "anchored-alert-layer.txt").write_text(title+addon.DiagnosticText(True)+"\n", encoding="utf-8")
        (logs / "anchored-alert-session.txt").write_text(title+addon.SessionLogText()+"\n", encoding="utf-8")
    for trigger in ("click", "timeout", "clear"):
        safe = setup()
        safe.execute("""
        local trigger=...
        if trigger=="click" then
            A.toast.scripts.OnClick(A.toast,"LeftButton")
            assert(A.pendingDetails)
        elseif trigger=="timeout" then advanceTimers(11)
        else A.ClearReports() end
        assert(A.toast:IsShown() and not A.toast.record and not A.details)
        Lab.leave()
        advanceTimers(.1)
        assert(not A.toast:IsShown())
        assert((A.details and A.details:IsShown() or false)==(trigger=="click"))
        assert(A.Runtime.blocked==0 and A.Runtime.deferred>=1)
        """, trigger)
        assert not violations(safe), violations(safe)
    return denied[0]


def timing(client):
    # A real wire payload goes through the normal CHAT_MSG_ADDON handler.
    sender = client("Reporter One")
    sender.execute("assert(A.Report())")
    packet = sender.globals().packets[1]
    runs = []
    for source in ("alert", "map", "minimap"):
        for order in ("normal", "reenter", "change_zone", "expire", "other_window"):
            lua = client("Observer Two")
            lua.execute(WORLD)
            lua.execute(FINDER)
            lua.execute(MINIMAP)
            lua.execute("""
            local source,order,body=...
            Lab.sharedUI()
            WorldMapFrame:Show()
            local method=WorldMapFrame.RemoveAllPinsByTemplate
            local clears=0
            WorldMapFrame.RemoveAllPinsByTemplate=function(...)
                clears=clears+1
                return method(...)
            end
            -- Center the mock minimap at the sender and make its host protected
            -- after a pre-combat pin has been drawn.
            playerNorth,playerWest=-250,250
            if source~="alert" then Lab.receive("Reporter One",body) end
            local protectedChild=CreateFrame("Button",nil,Minimap)
            Minimap.IsProtected=nil
            Lab.roots[protectedChild]=true
            assert(Minimap:IsProtected())
            Lab.enter()
            local baseline=clears
            Lab.receive("Reporter One",body)
            Lab.receive("Reporter One",body)
            assert(#A.List()==1)
            for i=1,4 do A.RefreshMap(); A.RefreshMinimapReports() end
            A.OpenMap(A.List()[1])
            assert(not A.AssignBinding("WARBANDPVP_OPEN","F9"))
            assert(not A.FinderSearch())
            if source=="alert" then
                assert(A.toast:IsShown())
                A.toast.scripts.OnClick(A.toast,"LeftButton")
            elseif source=="map" then
                local pin=assert(WorldMapFrame.pool[1])
                assert(pin.active)
                pin:OnMouseClickAction("LeftButton")
            else
                local pin=assert(A.minimapReports.pins[1])
                assert(pin:IsShown())
                pin.scripts.OnClick(pin,"LeftButton")
            end
            assert(A.pendingDetails and not A.details and clears==baseline)
            Lab.leave()
            assert(clears==baseline+4)
            -- These actions run between PLAYER_REGEN_ENABLED and After(0).
            if order=="reenter" then
                Lab.enter()
                advanceTimers(.01)
                assert(A.pendingDetails and not A.details)
                Lab.leave()
            elseif order=="change_zone" then emitEvent("PLAYER_ENTERING_WORLD")
            elseif order=="expire" then NOW=NOW+301
            elseif order=="other_window" then A.ShowHome() end
            advanceTimers(.1)
            assert(not A.pendingDetails)
            local shown=A.details and A.details:IsShown() or false
            assert(shown==(order=="normal" or order=="reenter"))
            if order=="other_window" then assert(A.ActiveWindow()==A.home) end
            assert(searches==0 and creates==0 and #invited==0)
            """, source, order, packet)
            assert not violations(lua), (source, order, violations(lua))
            runs.append(f"{source}/{order}")

    for event in ("combat", "other_finder", "timeout"):
        lua = client("Finder Observer")
        lua.execute(WORLD)
        lua.execute(FINDER)
        lua.execute("""
        local event=...
        Lab.sharedUI()
        assert(A.FinderSearch())
        RESULTS={{leaderName="Unknown Leader",activityIDs={1001},numMembers=1,isDelisted=false,hasSelf=false}}
        if event=="combat" then Lab.enter()
        elseif event=="other_finder" then DaylightUILfg={IsVisible=function() return true end}
        else advanceTimers(14) end
        emitEvent("LFG_LIST_SEARCH_RESULTS_RECEIVED")
        if Lab.combat then Lab.leave() end
        advanceTimers(2)
        assert(not A.finder.search and not next(A.finder.pending) and #invited==0 and sends==0)
        """, event)
        assert not violations(lua), (event, violations(lua))
        runs.append(f"finder/{event}")
    return runs


def fanout(client, listeners):
    """Use independent clients and real subscriptions across guilds."""
    net = Network(scheduled=True, factory=client)
    leader = net.add("Leader One", "A")
    leader.execute('inGuild=true; assert(A.StartWarband("Stress patrol"))')
    observers = []
    for n in range(listeners):
        peer = net.add(f"Observer Number{n}", "B")
        peer.execute('inGuild=true; assert(A.WatchWarband("Leader One"))')
        observers.append(peer)
    net.advance(24)
    assert leader.eval("Lab.size(A.warbands.subscribers)") == listeners
    assert not leader.eval("next(A.warbands.queue)")
    b = leader.globals().Lab.buckets.WBP_WB1
    assert b.accepted + b.denied == leader.globals().attempts
    assert all(not violations(lua) for lua in net.clients.values())
    q = leader.globals().A.Outbound
    assert q.sent == b.accepted and q.throttled == b.denied
    return dict(listeners=listeners, sent=b.accepted, throttled=b.denied,
                delayed=q.paced, peak=q.peak,
                listings=sum(peer.eval("#A.WarbandList()") for peer in observers),
                positions=sum(bool(peer.eval("A.WarbandList()[1] and A.WarbandList()[1].groups[1]"))
                              for peer in observers))


def pressure(client):
    lua = client("Receiver Three")
    lua.execute("""
    -- Keep UI traffic real, including log writes and the report-expiry ticker.
    -- Hide the map outside combat like an ordinary player.
    WorldMapFrame:Hide()
    Lab.processed=0
    local receive=A.Receive
    function A.Receive(...)
        local ok,reason=receive(...)
        if ok then Lab.processed=Lab.processed+1 end
        return ok,reason
    end
    function Lab.burst(start,seconds)
        for t=start,start+seconds-1 do
            local msg=assert(A.EncodeReport({kind="report",updatedAt=NOW,mapID=1,x=.25,y=.75,
                                            faction="Horde",ruleset="pvp"}))
            for i=1,12 do Lab.receive("Scout "..(12*t+i),msg) end
            assert(#A.List()<=A.MAX_ALERTS)
            advanceTimers(1)
        end
        return #A.List()
    end
    """)
    lab = lua.globals().Lab
    retained = []
    # Include the initial journal fill. Compare the final half after warmup.
    for minute in range(0, 60, 10):
        assert lab.burst(minute * 60, 600) == 64
        retained.append(dict(minute=minute+10, kib=round(lab.clean(), 1),
                             frames=lua.eval("#frames"), timers=lua.eval("activeTimers()")))
    assert not violations(lua) and lua.globals().sends == 0
    lua.execute("advanceTimers(320); assert(#A.List()==0 and not A.timer)")
    return dict(received=3600*12, processed=lab.processed, samples=retained,
                expired=lua.eval("#A.List()")==0,
                retainedDeltaKiB=round(retained[-1]["kib"]-retained[2]["kib"], 1))


def run_stress(modules, boot, logs=None):
    def client(name):
        return boot(modules, name, mock_extension=PROFILE)

    data = dict(simulated=True, controls=controls(client), anchoredAlert=protected_alert(client, logs),
                timing=timing(client), warbands=[fanout(client, n) for n in (1, 4, 8)], memory=pressure(client))
    heap = data["memory"]
    lines = ["OFFLINE SIMULATION | No native secure code, live players or game network.",
             f"Controls: {len(data['controls'])} expected denials recorded in both logs.",
             "Protected popup: unguarded control blocked. Dev click, timeout and clear all deferred safely.",
             f"Timing: {len(data['timing'])} scenarios passed with no unexpected protected actions."]
    for w in data["warbands"]:
        lines.append("Dev | {listeners} watching | {sent} accepted | {delayed} paced | {throttled} throttled | "
                     "{listings} listings seen | {positions} group positions seen at 24s".format(**w))
    lines.append(f"Receiver: {heap['received']} incoming events, {heap['processed']} reports admitted in 60 simulated minutes. "
                 f"Retained Lua heap change from minute 30 to 60: {heap['retainedDeltaKiB']:+.1f} KiB.")
    lines.append("Memory includes the Lua mock. Throttling is a delivery result, separate from UI violations.")
    summary = "\n".join(lines)
    if logs:
        logs.mkdir(parents=True, exist_ok=True)
        (logs / "stress.json").write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
        (logs / "stress.txt").write_text(summary+"\n", encoding="utf-8")
    return summary, data
