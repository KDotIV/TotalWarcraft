"""Run scripted three-player checks or replay /tw layer exports in the dev ZIP."""
import argparse
from pathlib import Path
import sys
from zipfile import ZipFile

from lupa.lua51 import LuaRuntime
from build_addon import ROOT, build
from layer_replay import replay_files

sys.path.insert(0, str(ROOT / "tests"))
from warband_network import Network, say
from wow_mock import BOOT

PLAYERS = ("Alice One", "Bob Two", "Carol Three")
A, B, C = PLAYERS
CHANNEL = "TotalWarcraftReportComms"
SCENARIOS = ("same", "guest", "leader", "group", "delayed", "cancel", "split")
DELIVERIES = ("normal", "duplicate", "drop", "delay")

# This is the model's ground truth. Only API observations enter the addon logs.
WORLD = """
MAP=1434
Enum.PhaseReason={Sharding=1, RuleSet=5}
function UnitIsUnit(u,v) return memberName(u)==memberName(v) end
function UnitIsGroupLeader(u) return IsInGroup() and memberName(u)==nativeLeader end
function UnitAffectingCombat() return false end
function UnitIsConnected(u) return UnitExists(u) end
function GetRaidRosterInfo(i) return PARTY[i],0,1 end
function UnitInPartyShard(u) return copies[memberName(u)]==groupCopy end
function UnitPhaseReason(u)
    if UnitExists(u) and copies[memberName(u)]~=copies[PLAYER] then return 1 end
end
function UnitIsVisible(u) return UnitExists(u) and not UnitPhaseReason(u) end
function UnitDistanceSquared(u)
    if UnitIsVisible(u) then return 25,true end
    return nil,false
end
function GetEvictionTimeRemaining() return math.max(0,(deadline or 0)-CLOCK) end
actions=0
function unexpected() actions=actions+1 end
C_PlayerInteractionManager={ShardTransferConfirm=unexpected}
C_PartyInfo={InviteUnit=unexpected,ConvertToRaid=unexpected}
AcceptGroup=unexpected; DeclineGroup=unexpected
"""


def dev_modules():
    _, manifest = build("dev")
    with ZipFile(manifest["zip"]) as z:
        toc = z.read("WarbandPvP/WarbandPvP.toc").decode().splitlines()
        assert b"/tw layer export last" in z.read("WarbandPvP/LAYER_TESTING.txt")
        return [z.read("WarbandPvP/" + p).decode() for p in toc if p.endswith(".lua")]


def boot(modules, name, channel=7, *, mock_extension=""):
    lua = LuaRuntime(unpack_returned_tuples=True)
    # Optional instrumentation shares the mock's local frame methods. The
    # addon's code and the normal trial/replay environment remain unchanged.
    lua.execute(BOOT + "\n" + mock_extension)
    g = lua.globals()
    g.PLAYER, g.inGuild, g.nextChannel = name, False, channel
    for source in modules:
        lua.execute('assert(loadstring(...))("WarbandPvP",A)', source)
    g.emitEvent("ADDON_LOADED", "WarbandPvP")
    g.emitEvent("PLAYER_LOGIN")
    return lua


class Lab(Network):
    """Pass addon payloads through CHAT_MSG_ADDON without a WoW connection."""

    def __init__(self, modules, delivery):
        super().__init__(scheduled=True, factory=lambda name: boot(modules, name, (7, 8, 12)[PLAYERS.index(name)]))
        self.delivery = delivery
        self.queue = []
        for name in PLAYERS:
            self.add(name, guild=None).execute(WORLD)

    def deliver(self):
        for sender, prefix, body, route, target in self.outgoing():
            origin = self.clients[sender].globals()
            if prefix == "WBP_REPORT1":
                assert route == "CHANNEL" and origin.channels[int(target)] == CHANNEL
                recipients = PLAYERS
            else:
                assert prefix == "WBP_PRES1" and route == ("RAID" if origin.RAID else "PARTY")
                recipients = origin.PARTY.values()
            for name in recipients:
                peer = self.clients[name].globals()
                channel = route == "CHANNEL"
                if not channel and (name == sender or sender not in peer.PARTY.values()):
                    continue
                index = peer.A.ReportChannelID() if channel else 0
                if channel and not index:
                    continue
                # Faults apply only to C's copy of the report. Positions are independent.
                fault = self.delivery if channel and name == C else "normal"
                if fault == "drop":
                    continue
                payload = (prefix, body, route, sender, "", 0, index, CHANNEL if channel else "")
                for _ in range(2 if fault == "duplicate" else 1):
                    self.queue.append((self.clock + (8 if fault == "delay" else 0), peer, payload))
        waiting = []
        for due, peer, payload in self.queue:
            if due <= self.clock:
                peer.emitEvent("CHAT_MSG_ADDON", *payload)
            else:
                waiting.append((due, peer, payload))
        self.queue = waiting

    def place(self, copies, group_copy):
        for client in self.clients.values():
            client.globals().copies = client.table_from(copies)
            client.globals().groupCopy = group_copy

    def roster(self, members, raid):
        self.party(A, members)
        for name in members:
            g = self.clients[name].globals()
            g.RAID = raid
            g.emitEvent("GROUP_ROSTER_UPDATE")

    def command(self, command):
        for client in self.clients.values():
            say(client, command)


def run(modules, mode, scenario, delivery, logs=None):
    net = Lab(modules, delivery)
    copies = {A: 0, B: 0, C: 0 if scenario == "same" else 1}
    net.place(copies, 0)
    net.roster((A, B), False)
    net.command("layer start " + mode)
    net.advance(1)
    if mode == "raid":
        net.roster((A, B), True)
        net.command("layer snap converted")
        net.advance(1)
    net.command("layer snap before")
    # The reporter is at the encounter. C is still ungrouped and unguilded.
    net.clients[A].execute("assert(A.Report())")
    net.deliver()
    guest = net.clients[C]
    assert guest.eval("#A.List()") == int(delivery not in ("delay", "drop"))
    guest.globals().emitEvent("PARTY_INVITE_REQUEST", A, False, True, False, False, copies[A] != copies[C])
    net.advance(1)
    net.roster(PLAYERS, mode == "raid")
    net.command("layer snap joined")
    net.command("presence on")
    net.deliver()
    movers = {"guest": (C,), "delayed": (C,), "leader": (A,), "group": (A, B)}.get(scenario, ())
    offered = (C,) if scenario == "cancel" else movers
    wait = 45 if scenario == "delayed" else 5
    for name in offered:
        g = net.clients[name].globals()
        g.deadline = net.clock + wait + 5
        g.emitEvent("SHARD_TRANSFER_IMMINENT")
    net.advance(wait)
    for name in movers:
        copies[name] = 1 - copies[name]
    net.place(copies, copies[A])
    for name in offered:
        g = net.clients[name].globals()
        g.deadline = 0
        g.emitEvent("SHARD_TRANSFER" if name in movers else "SHARD_TRANSFER_CANCELLED")
    net.command("layer snap after")
    net.advance(61 - wait)
    net.command("layer stop")
    net.command("layer export last")

    seen, reports, transfers, exports = {}, [], [], {}
    for name, client in net.clients.items():
        log = client.globals().A.diagnosticExport.edit.text
        exports[name] = log
        final = log.rsplit("SNAPSHOT label=stop ", 1)[1]
        seen[name] = {peer for peer in PLAYERS if peer != name and any(
            "fullName=" + peer + " realm=" in line and "observation=visible-locally" in line
            for line in final.splitlines())}
        assert seen[name] == {p for p in PLAYERS if p != name and copies[p] == copies[name]}
        assert "group=" + mode + " members=3" in final and "peers=2" in final
        assert log.count("label=trio+30s") == log.count("label=trio+60s") == 1
        assert "dropped=0" in log and "run=" + mode + "-" in log
        if mode == "raid":
            assert "subgroup=1" in final and "label=converted" in log
        if name in offered:
            assert "refresh=pending" in log
        assert client.eval("actions==0 and not A.DiagnosticActive()")
        assert log.count("EVENT SHARD_TRANSFER arg=") == int(name in movers)
        if "EVENT SHARD_TRANSFER arg=" in log:
            transfers.append(name[0])
        reports.append(client.eval("#A.List()"))
    assert not net.queue and reports == [1, 1, int(delivery != "drop")]
    assert "isCrossShard=" + str(scenario != "same").lower() in exports[C]
    if scenario != "same":
        assert "observation=peer-outside" in exports[A] and "observation=self-outside" in exports[C]
    assert ("EVENT SHARD_TRANSFER_CANCELLED" in exports[C]) == (scenario == "cancel")
    assert ("REPORT_DUPLICATE" in exports[C]) == (delivery == "duplicate")
    if scenario == "delayed":
        assert exports[C].index("label=trio+30s") < exports[C].index("EVENT SHARD_TRANSFER arg=") < exports[C].index("label=trio+60s")
    if logs:
        logs.mkdir(parents=True, exist_ok=True)
        for name, log in exports.items():
            path = logs / f"{mode}-{scenario}-{delivery}-{name[0]}.txt"
            path.write_text(f"SIMULATION ONLY | {mode} {scenario} {delivery} | {name}\n" + log, encoding="utf-8")
    together = all(len(peers) == 2 for peers in seen.values())
    outcome = "split" if not together else "at fight" if copies[A] == 0 else "away from fight"
    return "".join(transfers) or "-", reports, "".join(sorted(n[0] for n in seen[C])) or "-", outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stress", action="store_true",
                        help="Test simulated lockdown, event order, message throttling and memory")
    parser.add_argument("--replay", nargs="+", type=Path, metavar="FILE",
                        help="Replay v1-v3 layer exports including recorded TotalWarcraft messages")
    parser.add_argument("--mode", choices=("both", "party", "raid"))
    parser.add_argument("--scenario", choices=("all", *SCENARIOS))
    parser.add_argument("--delivery", choices=("all", *DELIVERIES),
                        help="Delivery of the report to C. Delay holds it for eight virtual seconds.")
    parser.add_argument("--logs", type=Path, help="Output folder for synthetic logs or the replay timeline")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O to enable validation")
    if args.stress:
        if args.replay or args.mode or args.scenario or args.delivery:
            parser.error("--stress runs independent scenarios. Only --logs may be combined with it.")
        from restriction_lab import run_stress
        print(run_stress(dev_modules(), boot, args.logs)[0])
        return 0
    if args.replay:
        if args.mode or args.scenario or args.delivery:
            parser.error("--replay uses recorded data and cannot be combined with scripted options")
        modules = dev_modules()
        try:
            summary, status = replay_files(args.replay, lambda: boot(modules, "Replay Observer"), args.logs)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        print(summary)
        return {"MATCH": 0, "DIFF": 1, "PARTIAL": 3}[status]
    args.mode = args.mode or "both"
    args.scenario = args.scenario or "all"
    args.delivery = args.delivery or "normal"
    modules = dev_modules()
    rows = ["SIMULATION ONLY | A leads, B observes, C joins | Delivery affects C's report",
            "Mode    Scenario  Delivery    Moved   Reports A/B/C   C sees   Modeled result"]
    for delivery in DELIVERIES if args.delivery == "all" else [args.delivery]:
        for mode in ("party", "raid") if args.mode == "both" else [args.mode]:
            for scenario in SCENARIOS if args.scenario == "all" else [args.scenario]:
                moved, counts, seen, result = run(modules, mode, scenario, delivery, args.logs)
                reports = "/".join(map(str, counts))
                rows.append(f"{mode:7} {scenario:9} {delivery:11} {moved:7} {reports:15} {seen:8} {result}")
    rows.append(f"PASS | {len(rows)-2} scenarios | Placement was scripted. No connection to WoW.")
    summary = "\n".join(rows)
    print(summary)
    if args.logs:
        (args.logs / "summary.txt").write_text(summary + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
