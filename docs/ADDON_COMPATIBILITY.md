# TotalWarcraft 0.7.13-dev.4 on WoW Forever

**No direct conflict was reproduced.** The tester reported an interface error
during combat, report clicks, map use or Group Finder. We have their addon
list. The first error line, blocked function and client logs are still unknown.
Keep the addons installed for the first reproduction.

## Checks and limits

The exact 15 archives listed below contained 2,789 Lua, XML and TOC files.
The scan found no literal reference to the TotalWarcraft or WarbandPvP names,
the quoted slash command `/tw` or any of the six addon-message prefixes.
Dynamically constructed names and shared UI state can still overlap.

The offline test loaded the developer ZIP and selected code from five addons
in one Lua 5.1 client with simulated WoW APIs. It exercised separate map
templates, a controller check, overlapping Finder searches, hook registration,
error forwarding and blocked-action callbacks. It passed. The remaining ten
archives were inspected statically. This environment cannot reproduce Blizzard's
protected execution, real add-on load order, player settings or combat taint.
The addon named by a blocked action can be where a problem surfaced.
Use a repeatable comparison to identify its cause.

The [WoW Forever combat lockdown reference](https://warcraft.wiki.gg/wiki/API_InCombatLockdown)
describes how restrictions can extend to parents and anchor frames. This
build defers world-map pin updates until combat ends and pauses minimap
changes when the host is protected. It also avoids programmatically opening
the map in controller mode and pauses recruitment while the native or
DaylightUI Finder is visible.

The dev.4 rerun passed the same archive scan and five selected integrations.
The separate [offline stress tests](RESTRICTION_LAB.md) put a protected
anchor on an alert and simulate combat. The click, timeout and clear paths
all deferred the protected hide. No third-party addon was needed to create
this condition. Affected testers can run `/tw perf` and save `/tw export`
immediately after a failure. Keep those logs private.

## Where to look first

Each link points to the file version in the tester's screenshot.

| Addon | What overlapped and what was checked |
| --- | --- |
| [DaylightUI 3.0.3 Forever](https://www.curseforge.com/wow/addons/daylightui/files/10428610) | Highest priority for Finder. Its `Lfg/Browse.lua` uses the same search results as TotalWarcraft. Ran its search function and `Core.lua` blocked-action callback. Confirmed TotalWarcraft yielded to the open Finder. DaylightUI's callback only printed its own named test event. |
| [ForeverDungeonScout 1.9.12](https://www.curseforge.com/wow/addons/forever-dungeon-scout/files/9984685) | `Maps.lua` opens and changes the map, and `DungeonMaps.lua` hooks map opening. Activity metadata reads in `DungeonLevels.lua` and `DataAudit.lua` are a weaker connection to Finder. Check a map click first. |
| [Hunter's Field Guide 1.6.5](https://www.curseforge.com/wow/addons/hunters-field-guide/files/10418314) | `Map.lua` describes controller binding risk and registers its own pin provider. Ran controller detection, provider setup, waypoint display and removal. TotalWarcraft pins remained intact. |
| [Total RP 3 3.5.7](https://www.curseforge.com/wow/addons/total-rp-3/files/10103453) | Ran `Modules/Map/MapDataProvider.lua` with a simulated scan, distinct template and map hide. Its pin cleanup left TotalWarcraft pins intact. |
| [Social Diary 5.2.0](https://www.curseforge.com/wow/addons/social-diary/files/10162170) | `UI/Blizzard/GroupFinder.lua` reads results and hooks browse rows and tooltips. Tested the hook registration with stub row and hover callbacks. Retest hovering a real result in WoW. |
| [Podium 1.20.8](https://www.curseforge.com/wow/addons/podium/files/10294455) | `Help.lua` wraps the error handler. Its wrapper forwarded sample Podium and TotalWarcraft errors to the previous handler. |
| [AutoBiographer 5.1.6](https://www.curseforge.com/wow/addons/autobiographer/files/10184364) | `UI/WorldMapWindow.lua` changes map IDs. Its bundled HereBeDragons library adds a provider. Check map transitions. |
| [RecipeFinder 0.5.1](https://www.curseforge.com/wow/addons/recipefinder/files/10363119) | `Modules/Location.lua` opens and changes the map. Compare a recipe location click with a report click. |
| [GearFinder 2.2.6](https://www.curseforge.com/wow/addons/gearfinder/files/10314847) | `Data/instances.lua` consults Finder activities for dungeon metadata. Lower priority than another search. |
| [DBM Core 12.1.30](https://www.curseforge.com/wow/addons/deadly-boss-mods/files/10313018) and [DBM Vanilla Forever r845](https://www.curseforge.com/wow/addons/dbm-vanilla/files/10396064) | Combat activity is a shared trigger. No matching protocol or direct world-map or Finder call surfaced in the scan. Keep core and its encounter module together. |
| [Auctionator 360](https://www.curseforge.com/wow/addons/auctionator/files/10356071) and [Black Mark 1.1.0](https://www.curseforge.com/wow/addons/black-mark/files/9574540) | No direct world-map or Finder reference surfaced. Revisit if the failing action involves their controls or a tooltip. |
| [Obvious Fishing 1.0.0 Forever](https://www.curseforge.com/wow/addons/obvious-fishing/files/9617974) and [SBF 2026.12.01.1](https://www.curseforge.com/wow/addons/sbf-single-button-fishing/files/9944662) | No direct world-map or Finder reference surfaced. Check input bindings if the failure follows a particular key or mouse button. |

## Live comparison

1. Restart WoW with the developer ZIP and usual addons. Check `/tw layer`
   shows version 3. Start with `/tw layer start ui`. One player is enough
   for map and Finder checks. A real incoming notification needs another sender.
2. Record the first failing action and any exact text. Try one action per run.
   Compare opening the map manually and using a report's map button. Try
   clicking a received alert in combat, then let combat end. Details should
   wait until combat ends if the report is still current. Use `/tw find`
   with Group Finder open and then closed. No warband is required to search.
3. Once safe, run `/tw layer stop`, `/tw layer export last` and `/tw export`.
   Copy both exports separately **before reloading**. Capture the first Lua
   error, named addon, function and input mode. Keep raw files private.
4. If reproducible, compare TotalWarcraft alone and then with the highest
   priority addon for that action. Keep required dependencies enabled.
   Reverse the change and repeat. If TotalWarcraft alone fails, investigate
   it first. If multiple addons are required, narrow the set by halves.

## Reproduce offline

Put the 15 linked ZIPs in `probe-logs/addon-compat/`. Use the project Python
environment with Lupa to run `python tools/check_addon_compat.py`. Source
hashes pin the reviewed modules. The tool reads the archives in place and
does not install addons or include them in a build. For party and raid
message replay, see [the tester guide](../WarbandPvP/LAYER_TESTING.txt)
and [the replay commands](../README.txt).
