# Outdoor parties, raids and world refreshes in WoW Forever

19 December 2026 · TotalWarcraft · Research and proposed live test

A responder can join the roster while still unable to see the raid leader.
The success condition for PvP is that the responder can see the original
observer **and** the observer can still see the encounter. A group that moves
together to an empty copy of the zone has missed the fight.

## What the evidence supports

- **Joining and moving are separate.** [Frank Williams explains the launch
  change at 41:08][podcast]. When a move is offered, players have time to
  finish what they are doing. [Blizzard's Kaivax][kaivax] asked players to
  look for the blue notice, choose **Refresh Now**, then check visibility.
  [The client disables that button in combat][dialog]. A missing prompt
  alone tells us little.
- **The leader can be a useful starting point.** [Blizzard's beta notes][beta]
  describe an intended fix to keep party leaders in place during composition
  changes. This leaves the destination of an outdoor raid unspecified.
  [Blizzard discussed large-scale PvP separately][large]. I found no published
  rule assigning the destination to the original leader, the inviter, the
  largest subgroup or the least populated copy.
- **The target can change as people travel.** [One multi-raid field report][field]
  describes separate raids splitting at zone boundaries and meeting again.
  This is anecdotal evidence across raids. It establishes no timer and says
  little about members of a single raid. Recheck at the destination.
- **A normal invite supplies a name.** [InviteUnit][invite] takes no layer.
  [Confirming a pending refresh][confirm] takes no destination either.
  A Finder zone or a TotalWarcraft UUID helps people organize. Neither
  supplies a world instance to these functions.

## What TotalWarcraft can measure

| Stage | Evidence and limits |
| --- | --- |
| Before acceptance | The sixth [PARTY_INVITE_REQUEST field][request] is `isCrossShard`. It is an invitation-time hint. The [Classic-family handler][handler] reads it without using it to choose a destination. Log it only when available and readable. |
| After joining | [Blizzard's party tooltip][party] handles `UnitPhaseReason(peer) == Enum.PhaseReason.Sharding` by checking `UnitInPartyShard` for self and peer. It distinguishes the peer outside, self outside, and both outside. A party shard is a reference for the group. It does not identify the leader's original layer. Keep other phase reasons separate. |
| During a move | [Blizzard's toast][toast] tracks `SHARD_TRANSFER_IMMINENT`, `SHARD_TRANSFER_CANCELLED`, `SHARD_TRANSFER` and `GetEvictionTimeRemaining()`. A transfer is local. Re-evaluate the roster and the encounter afterward. |
| At the rally | Record fresh mutual sightings at the same spot. Missing phase information, a hidden [phase icon][compact], proximity on the map and negative visibility at distance are inconclusive. A sighting applies only to the players observed at that time. |

[LayerSwap][ls] no longer lists selectable Forever layers. Installed version
1.14.83 excludes raid hosts (LayerSwap.lua lines 878–883, 1164–1170).
It reads the invite flag (9669–9687), stops trusting it after contradictory
movement (3129–3132) and can infer that the host moved toward the guest
(3919–3944). This is an inference by the addon. [Version 1.14.86][lsnew]
changes host preference for repeat swaps. [WorldSync][ws] checks raid members'
phase, visibility and roster zone. Its same-zone fallback is weaker than
confirming sight of a specific person at the fight.

## Three-player comparison

Use the same ruleset, faction and outdoor landmark, clear of a zone edge.
Disable automatic swap and refresh features for the test. Start out of combat.
Arrange A and B together and grouped, A leading. C is at the same landmark,
ungrouped and initially unable to see either. Check both directions and rule
out stealth, death and different quest phases where possible. If everyone
can already see each other, record a control. That run cannot demonstrate a move.

1. Each tester runs `/tw layer start party` on the **dev build** and
   `/tw layer snap before`. A invites C. After acceptance, everyone runs
   `/tw layer snap joined` before anyone clicks a refresh if possible.
2. Record which players saw a notice, including A. For example, use
   `/tw layer mark C sees refresh, A and B missing`. Anyone offered the
   native refresh records the click and uses it when safe. Each player runs
   `/tw layer snap after` and repeats at 30 and 60 seconds. These are sampling
   times. Also record any later prompt, cancellation or transfer.
3. Each tester runs `/tw layer stop` and `/tw layer export`. Compare server
   times, transfer events and who sees whom. The capture lasts up to 15
   minutes. Review names and locations before sharing logs.
4. On a fresh comparable split, use `/tw layer start raid`. Have A convert
   the A+B party to a raid **before inviting C**. Recheck A and B after
   conversion and repeat the same steps. A three-person raid tests raid mode.
   A separate six-player run would be needed to assess a second subgroup.

Record whether C came to A, A moved, both moved, or the result is unresolved.
If available, leave a fourth observer outside the group beside A to check
whether the original scene was preserved. In a real fight, independently
reconfirm the enemy sighting. Test crossing a zone boundary in a separate run.

[Development diagnostics v3](../WarbandPvP/Diagnostics.lua) record the
sixth invite field when readable, group type, raid subgroup, local transfers
and each member's phase, party shard and visibility. The party and raid runs
sample at 30 and 60 seconds after observing three members. Use
`/tw layer export last` for each run. See the [dev test guide](../WarbandPvP/LAYER_TESTING.txt).
Version 3 includes the client's own TotalWarcraft network traffic while a
capture is active. The release journal `/tw export` excludes these payloads.
Live results remain pending.

[podcast]: https://www.youtube.com/watch?v=BVyhnixdPQg&t=2468s
[kaivax]: https://us.forums.blizzard.com/en/wow/t/phasing-issues-with-group-still-persist-from-beta/2402367/2
[beta]: https://us.forums.blizzard.com/en/wow/t/wow-forever-beta-development-notes-%E2%80%93-updated-november-2/2360696
[large]: https://www.wowhead.com/news/blizzard-working-on-top-layering-issues-in-wow-forever-383650
[field]: https://www.reddit.com/r/wowforever/comments/1xq3y7b/we_gained_some_insights_into_their_measures_to/
[invite]: https://github.com/Gethe/wow-ui-source/blob/d3c9f5a2632e742b0314bd01ac547abf30d4b8f5/Interface/AddOns/Blizzard_APIDocumentationGenerated/PartyInfoDocumentation.lua#L357-L367
[request]: https://github.com/Gethe/wow-ui-source/blob/d3c9f5a2632e742b0314bd01ac547abf30d4b8f5/Interface/AddOns/Blizzard_APIDocumentationGenerated/PartyInfoDocumentation.lua#L765-L780
[handler]: https://github.com/Gethe/wow-ui-source/blob/d3c9f5a2632e742b0314bd01ac547abf30d4b8f5/Interface/AddOns/Blizzard_Game/Classic/EventImplementation.lua#L61-L72
[party]: https://github.com/Gethe/wow-ui-source/blob/d3c9f5a2632e742b0314bd01ac547abf30d4b8f5/Interface/AddOns/Blizzard_FrameXMLUtil/PartyUtil.lua#L55-L84
[compact]: https://github.com/Gethe/wow-ui-source/blob/d3c9f5a2632e742b0314bd01ac547abf30d4b8f5/Interface/AddOns/Blizzard_UnitFrame/Shared/CompactUnitFrame.lua#L1477-L1483
[toast]: https://github.com/Gethe/wow-ui-source/blob/d3c9f5a2632e742b0314bd01ac547abf30d4b8f5/Interface/AddOns/Blizzard_SocialToast/SocialToast.lua#L35-L108
[dialog]: https://github.com/Gethe/wow-ui-source/blob/d3c9f5a2632e742b0314bd01ac547abf30d4b8f5/Interface/AddOns/Blizzard_StaticPopup_Game/GameDialogDefs.lua#L3418-L3456
[confirm]: https://github.com/Gethe/wow-ui-source/blob/d3c9f5a2632e742b0314bd01ac547abf30d4b8f5/Interface/AddOns/Blizzard_APIDocumentationGenerated/PlayerInteractionManagerDocumentation.lua#L93-L95
[ls]: https://www.curseforge.com/wow/addons/layer
[lsnew]: https://www.curseforge.com/wow/addons/layer/files/10451146
[ws]: https://github.com/reflectedreverb/WorldSync/blob/7c61ad7b57237cd6bf001d6fa6826b5a87afc330/WorldSync.lua#L210-L267
