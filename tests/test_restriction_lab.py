"""Regression tests for the opt-in offline combat and pressure model."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from layer_lab import boot, dev_modules
from layer_replay import replay_files
from restriction_lab import PROFILE, run_stress

modules = dev_modules()
with TemporaryDirectory() as temp:
    out = Path(temp)
    summary, result = run_stress(modules, boot, out)
    assert (out / "stress.txt").read_text(encoding="utf-8").strip() == summary
    assert json.loads((out / "stress.json").read_text(encoding="utf-8")) == result
    assert len(set(result["timing"])) == 18
    assert result["anchoredAlert"]["event"] == "ADDON_ACTION_BLOCKED"
    assert result["anchoredAlert"]["locked"]
    # A forced failure is a simulation and remains labelled when replayed.
    text, status = replay_files([out / "anchored-alert-layer.txt"], lambda: boot(modules, "Replay Observer"))
    assert status == "MATCH" and "simulation v3" in text and "function=Hide" in text, text
    small, medium, current = result["warbands"]
    assert not small["throttled"] and not medium["throttled"]
    assert current["positions"] == current["listings"] == 8 and not current["throttled"]
    assert current["delayed"] > 0 and current["peak"] <= 96
    heap = result["memory"]
    assert heap["received"] == 43200 and 0 < heap["processed"] < heap["received"]
    assert heap["expired"] and len(heap["samples"]) == 6
    assert len({(s["frames"], s["timers"]) for s in heap["samples"][-3:]}) == 1
    # A loose regression tripwire, not a claim about the client's memory budget.
    assert heap["retainedDeltaKiB"] < 128, heap

# A send denial stays observable even if a future queue avoids this situation.
lua = boot(modules, "Throttle Control", mock_extension=PROFILE)
lua.execute("""
local function send(prefix) return C_ChatInfo.SendAddonMessage(prefix,"control","GUILD") end
for i=1,10 do assert(send("WBP_WB1")==0) end
assert(send("WBP_WB1")==Enum.SendAddonMessageResult.AddonMessageThrottle)
assert(send("WBP_REPORT1")==0)
advanceTimers(.75)
assert(send("WBP_WB1")==Enum.SendAddonMessageResult.AddonMessageThrottle)
advanceTimers(.25)
assert(send("WBP_WB1")==0 and sends==12 and #Lab.violations==0)
""")
print("PASS: simulated protected controls, event ordering, replayable blocked click, burst limits and retained heap.")
