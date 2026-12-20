"""Replay redacted legacy evidence and round-trip real diagnostics from the dev ZIP."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from layer_lab import boot, dev_modules, run
from layer_replay import read_captures, replay_files
from warband_network import Network

modules = dev_modules()
fixture = Path(__file__).parent / "fixtures" / "legacy_layer_v1.txt"


def factory():
    return boot(modules, "Replay Observer")


with TemporaryDirectory() as folder:
    out = Path(folder)

    def check(paths, expected="MATCH"):
        _, status = replay_files(paths, factory, out)
        assert status == expected, (status, expected)
        result = json.loads((out / "replay-timeline.json").read_text(encoding="utf-8"))
        assert result["status"] == expected
        return result["streams"], result["timeline"]

    streams, rows = check([fixture])
    legacy = streams[0]
    assert (legacy["snapshots"], legacy["events"], legacy["transfers"]) == (3, 2, 1)
    assert legacy["maps"] == ["1452", "1447"] and legacy["groups"] == ["unknown"]
    assert not legacy["rosterUnits"] and not legacy["peerStates"]
    assert rows[-2]["transfers"] == "1" and rows[-2]["units"]["player"]["observation"] == "self"

    # Synchronize server seconds across three clients without merging identical run labels.
    for mode, scenario in (("party", "cancel"), ("raid", "delayed")):
        run(modules, mode, scenario, "duplicate", out)
        files = sorted(out.glob(f"{mode}-*.txt"))
        streams, rows = check(files)
        assert len(streams) == 3 and all(s["origin"] == "simulation" for s in streams)
        assert [r["server"] for r in rows] == sorted(r["server"] for r in rows)
        assert [s["transfers"] for s in streams] == [0, 0, int(mode == "raid")]
        assert [r["isCrossShard"] for r in rows if "isCrossShard" in r] == ["true"]
        assert streams[2]["peerStates"][0] == "2 self-outside"
        assert all(s["version"] == "3" and s["sent"] and s["received"] for s in streams)
        packets = [r for r in rows if r["kind"] == "WIRE"]
        assert all("hex" not in r and "peer" not in r for r in packets)
        assert sum(s["received"] + s["sent"] for s in streams) == len(packets)
        reports = [r for r in packets if r["prefix"] == "WBP_REPORT1"]
        assert [r["effects"] for r in reports if r["stream"] == 3] == [["REPORT_RECEIVE"], ["REPORT_DUPLICATE"]]
        assert [r["effects"] for r in reports if r["stream"] == 1] == [[], ["REPORT_DUPLICATE"]]
        assert all(r["reports"] == 1 for r in reports)
        assert any(r["route"] == mode.upper() and r["peers"] == 2
                   and "PRESENCE_RECEIVE" in r["effects"] for r in packets)
        if mode == "raid":
            assert streams[2]["peerStates"][-1] == "2 visible-locally"
        else:
            assert streams[2]["peerStates"][-1] == "2 self-outside"
            assert any(r.get("event") == "SHARD_TRANSFER_CANCELLED" for r in rows)

    # A full export can contain several runs with the same name and timestamp.
    source = files[-1].read_text(encoding="utf-8")
    bad = out / "bad.txt"
    bad.write_text(source.replace(" hex=", " hex=ff", 1), encoding="utf-8")
    streams, _ = check([bad], "PARTIAL")
    assert any("invalid packet" in s for s in streams[0]["warnings"])
    # v2 exports contain no original packets. Never manufacture any on replay.
    v2 = out / "old.txt"
    v2.write_text("\n".join(l for l in source.replace("diagnostics v3", "diagnostics v2").replace("checks=3", "checks=2").splitlines()
                             if " WIRE" not in l), encoding="utf-8")
    streams, _ = check([v2])
    assert not streams[0]["received"] and not streams[0]["sent"]
    lines = source.splitlines()
    combined = out / "several runs.txt"
    body = "\n".join(l for l in lines if l[:1].isdigit()).replace("run=raid-", "run=raid trial-")
    combined.write_text(lines[1] + "\n" + body + "\n" + body, encoding="utf-16")
    streams, _ = check([combined])
    assert len(streams) == 2 and all(s["transfers"] == 1 for s in streams)

    # A recorded verdict must never be used as a simulated API response.
    changed = out / "changed.txt"
    changed.write_text(source.replace("observation=self-outside", "observation=visible-locally", 1)
                      .replace("transfers=0", "transfers=9", 1), encoding="utf-8-sig")
    streams, _ = check([changed], "DIFF")
    assert {d["field"] for d in streams[0]["differences"]} == {"observation", "transfers"}
    assert any(d["actual"] == "self-outside" for d in streams[0]["differences"])

    # Truncated copies, opaque fields, manual notes, and unrelated log families.
    cut = out / "cut.txt"
    text = fixture.read_text(encoding="utf-8").replace("dropped=0", "dropped=5")
    text = text.replace("phase=nil", "phase=<secret>").replace("visible=true", "visible=<error>")
    text = text.replace(" STOP user", " MANUAL test note '); error('never run') --")
    cut.write_text(text + "\n... (111 KB left)", encoding="utf-8")
    streams, rows = check([cut], "PARTIAL")
    assert not streams[0]["differences"] and "missing STOP" in streams[0]["warnings"]
    assert rows[-1]["note"].startswith("test note") and rows[-2]["units"]["player"]["phase"] == "<secret>"
    cut.write_text("TotalWarcraft channel diagnostics v1 | addon=0.7.6 | dropped=0", encoding="utf-8")
    try:
        read_captures(cut)
    except ValueError as error:
        assert "/tw layer export" in str(error)
    else:
        raise AssertionError("Channel log accepted as layer observations")

    # Guild traffic is separate from the public report channel. Use a real
    # encoded warband announcement and a guild-only test report.
    net = Network(factory=lambda name: boot(modules, name))
    host, guest = net.add("Leader One"), net.add("Player Two")
    for cl in (host, guest):
        cl.execute('inGuild=true; A.SetWarbandsEnabled(true); A.LayerCommand("start guild")')
    host.execute('assert(A.StartWarband("Rally"))')
    net.advance(17)
    guest.execute('assert(#A.WarbandList()==1)')
    for cl in (host, guest):
        cl.execute("A.SetTestMode(true)")
    host.execute("assert(A.Report())")
    net.advance(1)
    guest.execute('A.LayerCommand("stop")')
    guild_log = out / "guild.txt"
    guild_log.write_text(guest.globals().A.DiagnosticText(True), encoding="utf-8")
    streams, rows = check([guild_log])
    for effect in ("WARBAND_RECEIVE", "REPORT_RECEIVE"):
        assert any(r.get("route") == "GUILD" and effect in r["effects"] for r in rows), effect

    client = factory()
    client.execute(r"""
local function rx(prefix, text) emitEvent("CHAT_MSG_ADDON",prefix,text,"WHISPER","Peer Two") end
rx("WBP_CTL1","off")
A.LayerCommand("start capture")
rx("OtherAddon","do not record")
emitEvent("CHAT_MSG_GUILD","ordinary text")
emitEvent("ADDON_ACTION_BLOCKED","WarbandPvP","OpenExample")
rx("WBP_CTL1","SECRET")
rx("WBP_CTL1",string.rep("x",256))
for _,k in ipairs({"WBP_REPORT1","WBP_WB1","WBP_WBT1","WBP_SCOUT1","WBP_PRES1","WBP_CTL1"}) do
    rx(k,"a|\t\n\255b")
end
A.LayerCommand("stop")
rx("WBP_CTL1","off")
local s=A.DiagnosticText(true)
assert(s:find("WIRE_STATS saved=6 skipped=2",1,true))
assert(not s:find("OtherAddon") and not s:find("ordinary text") and not s:find("SECRET"))
assert(not A.SessionLogText():find("617c090aff62",1,true))
""")
    wire_file = out / "opaque.txt"
    wire_file.write_text(client.globals().A.DiagnosticText(True), encoding="utf-8")
    streams, rows = check([wire_file], "PARTIAL")
    assert streams[0]["received"] == 6 and not streams[0]["sent"]
    assert any("OpenExample" in r.get("blockedAction", "") for r in rows)
    assert wire_file.read_text().count("hex=617c090aff62") == 6
    client.execute("""
A.LayerCommand("clear")
A.LayerCommand("start cap")
for i=1,270 do A.LayerTx("WBP_CTL1","x","WHISPER","Other User",false) end
A.LayerCommand("stop")
assert(A.DiagnosticText(true):find("WIRE_STATS saved=256 skipped=14",1,true))
""")
print("PASS: v1/v2 replay, v3 party/raid messages, self echoes, duplicates, opaque bytes, limits, privacy and partial data.")
