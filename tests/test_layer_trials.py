"""Check joint visibility, diagnostics and independent messaging in the dev ZIP."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from layer_lab import A, B, C, Lab, PLAYERS, dev_modules, run

modules = dev_modules()
expected = {
    "same": ("-", "AB", "at fight"),
    "guest": ("C", "AB", "at fight"),
    "leader": ("A", "A", "split"),
    "group": ("AB", "AB", "away from fight"),
    "delayed": ("C", "AB", "at fight"),
    "cancel": ("-", "-", "split"),
    "split": ("-", "-", "split"),
}
for mode in ("party", "raid"):
    for scenario, result in expected.items():
        moved, reports, seen, outcome = run(modules, mode, scenario, "normal")
        assert (moved, seen, outcome) == result and reports == [1, 1, 1]
    for delivery in ("duplicate", "drop", "delay"):
        moved, reports, seen, outcome = run(modules, mode, "cancel", delivery)
        assert reports == [1, 1, int(delivery != "drop")] and outcome == "split"

# Back-to-back events, masked fields, independent runs and explicit notes.
net = Lab(modules, "normal")
net.place({A: 0, B: 0, C: 1}, 0)
lua = net.clients[C]
lua.execute(r"""
function cmd(s) SlashCmdList.WARBANDPVP("layer "..s) end
function has(s) return A.DiagnosticText(true):find(s,1,true) end
cmd("")
assert(table.concat(messages):find("Layer checks v3",1,true))
cmd("start party")
cmd("mark previous run")
cmd("stop")
cmd("start edge")
assert(A.DiagnosticText():find("MANUAL previous run",1,true) and not has("previous run"))
emitEvent("PARTY_INVITE_REQUEST","One",nil,nil,nil,true,false,true,"NEVER_LOG")
emitEvent("PARTY_INVITE_REQUEST","Two",nil,nil,nil,false,"SECRET")
emitEvent("PARTY_INVITE_REQUEST","Three")
assert(has("arg=One isCrossShard=false") and has("arg=Two isCrossShard=<secret>"))
assert(has("arg=Three isCrossShard=<unavailable>") and not has("NEVER_LOG"))
emitEvent("SHARD_TRANSFER_IMMINENT")
emitEvent("SHARD_TRANSFER_CANCELLED")
emitEvent("SHARD_TRANSFER_IMMINENT")
local _,notices=A.DiagnosticText(true):gsub("EVENT SHARD_TRANSFER_IMMINENT","")
assert(notices==2 and has("transfers=0"))
""")
net.roster(PLAYERS, True)
lua.execute(r"""
cmd("snap cross")
assert(has("observation=self-outside"))
function UnitInPartyShard() return false end
function UnitPhaseReason(u) if u=="raid1" then return 1 elseif u=="raid2" then return 5 end end
function GetRaidRosterInfo() return "SECRET","SECRET","SECRET" end
cmd("snap split")
assert(has("observation=both-outside") and has("observation=other-phase"))
assert(has("subgroup=<secret>") and not has("SECRET"))
function UnitInPartyShard() return "SECRET" end
function UnitIsVisible() return false end
function GetEvictionTimeRemaining() error("unavailable") end
cmd("snap ambiguous")
assert(has("observation=sharding") and has("eviction=<error>"))
function UnitPhaseReason() end
cmd("snap hidden")
assert(has("observation=unknown") and not has("SECRET"))
assert(not has("trio observed") and actions==0 and sends==0)
cmd("stop")
cmd("export last")
assert(A.diagnosticExport.edit.text==A.DiagnosticText(true))
""")
print("PASS: headless three-client party/raid scenarios, real addon payloads, local transfer checks, masked fields and isolated exports.")
