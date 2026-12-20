# Offline combat and load checks

Run from the project root with the development environment installed.

~~~powershell
.\.venv\Scripts\python.exe tools\layer_lab.py --stress --logs probe-logs\restrictions
~~~

This runs the packaged developer Lua in isolated simulated clients. It does
not contact a game server, send real messages, or install anything. Omit
`--logs` for terminal output only. Reusing an output folder replaces the
four lab files there.

| Output | What to inspect |
| --- | --- |
| `stress.txt` | Timing results, accepted sends, throttled attempts and observed group positions |
| `stress.json` | Denied calls, individual scenarios, queue delays, memory, frames and timers |
| `anchored-alert-session.txt` | Synthetic error with the combat state, recent action and blocked function |
| `anchored-alert-layer.txt` | Synthetic v3 packet and event capture for the existing replay tool |

~~~powershell
.\.venv\Scripts\python.exe tools\layer_lab.py --replay probe-logs\restrictions\anchored-alert-layer.txt --logs probe-logs\restrictions\replay
~~~

Replay preserves a recorded blocked event. Only the stress run constructs
the protected control and exercises the alert. A successful replay verifies the
recorded fields. It cannot establish which addon caused a live failure.

## What the scenarios exercise

**UI protection.** The profile follows the documented [combat lockdown
transitions](https://warcraft.wiki.gg/wiki/InCombatLockdown). It models
protected frames, their parents and the current mock anchor target as
described in [Secure Execution and Tainting](https://warcraft.wiki.gg/wiki/Secure_Execution_and_Tainting).
The mock tracks one anchor per frame. It can deny frame changes and key
binding writes during lockdown, and a simulated targeting call at any time.
It records [blocked](https://warcraft.wiki.gg/wiki/Event%3AADDON_ACTION_BLOCKED)
and [forbidden](https://warcraft.wiki.gg/wiki/Event%3AADDON_ACTION_FORBIDDEN)
events through the addon's real journals. Each denied operation returns
false without changing its target. Five intentional denials check that this
instrumentation works.

The extra rules for map updates, Finder writes, searches and native invites
are conservative TotalWarcraft test policies. They catch unexpected calls
even inside a protected Lua call. They do not establish which functions
Blizzard marks secure on a particular patch. The lab does not implement
Blizzard's internal data taint, signed execution, all secure templates,
actual third-party load order or the client's full event scheduler.

**Event order.** An incoming report, world-map pin and minimap pin each
exercise five orderings around combat end. The cases include a new fight,
a zone load, expiry and another window opening before a deferred callback.
Three additional cases deliver Finder results during combat, while a second
Finder is visible and after timeout. Any unexpected denial fails the run.

**Protected popup.** A positive control anchors an artificial protected
button to an alert and deliberately calls Hide without the guard. This
produces the blocked action in both example logs. The three dev.4 checks
use the real click, timeout and clear paths with the same anchor. They must
release the report immediately and hide the protected frame after combat.
Only a click may open current details. The mock supplies the addon name in
these events. The synthetic failure cannot identify a live conflict.

**Delivery.** A guilded leader starts a warband, then one, four or eight
clients in another guild subscribe. Each client uses its own Lua state and
the actual warband protocol. The simulated [addon message allowance](https://warcraft.wiki.gg/wiki/SendAddonMessage)
starts with ten sends per prefix and refills by one each second. Channels
and whispers on one prefix share it. The lab does not model global connection
limits, lag, account restrictions or the server's actual budget.

At 24 seconds the lab counts the listing and group positions independently.
The 0.7.13-dev.3 run admitted 16 of 20 leader sends with eight watchers.
All eight saw the listing and four saw a group position. Dev.4 runs the
addon's own scheduler and checks that all eight receive positions with
zero simulated throttles. Warband work has 96 slots. Joins, consent,
acknowledgments and departures have priority over replaceable snapshots.
Before sending, the addon checks the current session, roster and expiry.
Other transports return their send result immediately.

**Instances and races.** Run `tests/test_dev_runtime.py` against the
packaged dev build. It exercises login and entry in dungeons, raid
instances, battlegrounds and arenas, packets before a zone event, expiry
and direct transfers. A separate case keeps the raid roster intact on
exit and checks both sending and receiving. Simulated combat checks that
an unfinished fight is discarded and a fresh outdoor fight can report.
The [instance type](https://warcraft.wiki.gg/wiki/API%3AIsInInstance)
drives the pause. [GetInstanceInfo](https://warcraft.wiki.gg/wiki/API%3AGetInstanceInfo)
provides a fallback when the type is missing. A confirmed instance
without a readable type pauses world activity until the next zone check.
It also fills the queue, injects throttle responses, changes a group before
a queued join and tests memory readings in and out of combat. In game,
`/tw perf` prints counters and requests a memory refresh only outside combat.
`/tw export` includes the latest counters. See the ZIP's LAYER_TESTING.txt
for a live checklist.

**Memory.** A receiver with the map closed processes twelve synthetic report
events per second for an hour. The normal incoming limits, expiry, UI and
session journal run. Layer recording is off. Every ten minutes the harness
discards its own console history and cancelled timer references, collects
garbage and samples retained Lua memory. The final half-hour comparison
allows the bounded journal to fill. A stable result is evidence for this
workload only. It says little about transient allocations, GPU textures,
native frame memory or an actual player's other addons.
