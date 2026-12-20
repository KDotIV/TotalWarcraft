"""Replay exported observations through the dev ZIP's Lua diagnostics, offline."""
from dataclasses import dataclass, field
from collections import Counter
import json
from pathlib import Path
import re


HEADER = re.compile(r"^(?:CTA|WBP|Warband-PvP|TotalWarcraft) diagnostics v([123]) \| addon=(\S+) \| dropped=(\d+)$")
PREFIXES = {"WBP_REPORT1", "WBP_PRES1", "WBP_WB1", "WBP_WBT1", "WBP_SCOUT1", "WBP_CTL1"}
ROUTES = {"CHANNEL", "GUILD", "WHISPER", "PARTY", "RAID"}
ROW = re.compile(r"^(\d{1,12}) t=(\d{1,12}(?:\.\d+)?) run=(.+?-\d+|manual) ([A-Z][A-Z0-9_]*)(?: (.*))?$")
FIELD = re.compile(r"(?:^| )([A-Za-z]\w*)=(.*?)(?= [A-Za-z]\w*=|$)")
UNIT = re.compile(r"player|target|focus|party[1-4]|raid(?:[1-9]|[123]\d|40)")
EVENTS = set("""
SHARD_TRANSFER_IMMINENT SHARD_TRANSFER SHARD_TRANSFER_CANCELLED GROUP_ROSTER_UPDATE
GROUP_JOINED GROUP_LEFT PARTY_LEADER_CHANGED PARTY_INVITE_REQUEST PARTY_INVITE_CANCEL
ZONE_CHANGED_NEW_AREA PLAYER_ENTERING_WORLD UNIT_PHASE UNIT_CONNECTION PLAYER_REGEN_DISABLED
PLAYER_REGEN_ENABLED PLAYER_TARGET_CHANGED PLAYER_FOCUS_CHANGED GAME_RULES_CHANGED PLAYER_LOGOUT
""".split())


@dataclass
class Record:
    line: int
    server: int
    tick: float
    kind: str
    text: str
    units: dict = field(default_factory=dict)


@dataclass
class Capture:
    source: str
    label: str
    version: str
    addon: str
    simulated: bool
    rows: list = field(default_factory=list)
    warnings: set = field(default_factory=set)


def read_captures(path):
    """Only EVENT is an actual event. REGISTER and session traces can share its name."""
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError(f"{path.name} exceeds the 8 MiB limit per export")
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    lines = raw.decode(encoding).splitlines()
    captures, current, header, frame = [], None, None, None
    simulated = False
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        if len(line) > 4096:
            raise ValueError(f"{path.name} line {number} is too long for a diagnostic row")
        if line.startswith("SIMULATION ONLY |"):
            simulated = True
            continue
        match = HEADER.fullmatch(line)
        if match:
            header = (*match.groups(), simulated)
            simulated, current, frame = False, None, None
            continue
        if not header:
            raise ValueError(f"{path.name} needs a /tw layer export v1, v2 or v3 header")
        if line.startswith(("Local observations;", "NPC/object GUIDs ")):
            continue
        parsed = ROW.fullmatch(line)
        if not parsed:
            if not current:
                raise ValueError(f"{path.name} line {number} is not a layer diagnostic row")
            current.warnings.add(f"unreadable row {number}")
            frame = None
            continue
        server, tick, label, kind, text = parsed.groups()
        row = Record(number, int(server), float(tick), kind, text or "")
        if current is None or label != current.label or kind == "START":
            version, addon, dropped, synthetic = header
            current = Capture(path.name, label, version, addon, synthetic)
            captures.append(current)
            frame = None
            if int(dropped):
                current.warnings.add(f"export reports {dropped} dropped rows")
            if kind != "START":
                current.warnings.add("missing START")
        if "... (" in line and line.endswith(" left)"):
            current.warnings.add("truncated paste")
            continue
        if kind == "UNIT":
            data = dict(FIELD.findall(row.text))
            token = data.get("unit", "")
            if frame is None or not UNIT.fullmatch(token) or token in frame.units:
                current.warnings.add(f"unattached or invalid unit at line {number}")
            else:
                if not {"partyShard", "phase", "visible", "connected", "exists"} <= data.keys():
                    current.warnings.add(f"incomplete unit at line {number}")
                frame.units[token] = data
            continue
        frame = row if kind == "SNAPSHOT" else None
        if kind == "START":
            data = dict(FIELD.findall(row.text))
            current.addon = data.get("addon", current.addon)
            # Existing saved runs can be exported later with a newer header.
            if data.get("checks") in ("1", "2", "3"):
                current.version = data["checks"]
        if kind in ("START", "EVENT", "SNAPSHOT", "MANUAL", "STOP", "WIRE", "WIRE_STATS", "BLOCKED"):
            current.rows.append(row)
    if not captures:
        raise ValueError(f"{path.name} contains no diagnostic records")
    for capture in captures:
        if capture.version == "3" and not any(r.kind == "WIRE_STATS" for r in capture.rows):
            capture.warnings.add("missing packet totals")
        if not any(r.kind == "STOP" for r in capture.rows):
            capture.warnings.add("missing STOP")
        if not any("player" in r.units for r in capture.rows):
            capture.warnings.add("no player snapshots")
    return captures


# The source below is constant. Log values enter Lua only as data via Lupa.
# Keep expected observation, refresh and transfer fields out of the API adapter.
ADAPTER = r"""
local function value(x)
    if x == "true" then return true end
    if x == "false" then return false end
    if x == "<secret>" then return "SECRET" end
    if x == "nil" then return nil end
    if x == nil then return "<unavailable>" end
    return tonumber(x) or x
end
local function read(u,k) return value((units[u] or {})[k]) end
function UnitExists(u) return units[u] ~= nil and read(u,"exists") end
function UnitName(u)
    local first, second = ((units[u] or {}).unitName or ""):match("^(.-)/(.*)$")
    return value(first), value(second)
end
function UnitFullName(u) return read(u,"fullName"), read(u,"realm") end
function UnitGUID(u) return read(u,"guid") end
function UnitIsUnit(u,other)
    if other == "target" then return read(u,"targetMatches") end
    if other ~= "player" then return nil end
    local id = UnitGUID(u)
    return u == "player" or (type(id) == "string" and id:match("^Player%-") ~= nil and id == UnitGUID("player"))
end
function UnitIsPlayer(u) return read(u,"player") end
function UnitIsConnected(u) return read(u,"connected") end
function UnitIsGroupLeader(u) return read(u,"leader") end
function UnitInPartyShard(u) return read(u,"partyShard") end
function UnitIsVisible(u) return read(u,"visible") end
function UnitPhaseReason(u)
    local label, id = ((units[u] or {}).phase or ""):match("^(%a+)%((%d+)%)$")
    if id then Enum.PhaseReason[label]=tonumber(id); return tonumber(id) end
    return read(u,"phase")
end
function UnitDistanceSquared(u) return read(u,"distanceSq"), read(u,"checked") end
function UnitIsPVP(u) return read(u,"pvpFlag") end
function UnitAffectingCombat(u) return read(u,"combat") end
function UnitCanAttack(_,u) return read(u,"hostile") end
function IsInGroup() if group ~= "unknown" then return group ~= "solo" end end
function IsInRaid() if group ~= "unknown" then return group == "raid" end end
function GetNumGroupMembers() return value(sample.members) end
function GetRaidRosterInfo(i) return nil,nil,read("raid"..i,"subgroup") end
function GetEvictionTimeRemaining() return value(eviction) end
function InCombatLockdown() return value(sample.combatLock) end
function C_Map.GetBestMapForUnit(u) return read(u,"map") end
function C_Map.GetPlayerMapPosition(id)
    local map,x,y = (sample.location or ""):match("^(%d+):([^,]+),(.+)$")
    if tonumber(map) == id then return {GetXY=function() return tonumber(x),tonumber(y) end} end
end
function loadSample(s,rows,kind)
    sample, units, group, eviction = s, rows, kind, s.eviction
    Enum.PhaseReason = {}
end
function replayEvent(event, arg, cross, remaining)
    eviction = remaining
    A.OnDiagnosticEvent(event, value(arg),nil,nil,nil,nil,value(cross))
end
-- Only captured receives are delivered. An accepted send has no implied recipients.
-- Drop all generated replies at this offline boundary. Never authorize a controller.
suppressed=0
C_ChatInfo.SendAddonMessage=function() suppressed=suppressed+1; return 1 end
local rawUnitName=UnitName
local actor
function UnitName(u)
    if u=="player" and actor and not (units[u] and units[u].unitName) then return actor end
    return rawUnitName(u)
end
function replayWire(meta,body,peer,name,me)
    actor=me
    local rule,region=meta.scope:match("^(%a+)/(%d+)$")
    A.CurrentScope=function() return rule,tonumber(region) end
    UnitFactionGroup=function() return meta.faction end
    inGuild=meta.guild=="true"
    channels={}
    local idx=tonumber(meta.localID)
    if idx and idx>0 and idx<=100 then channels[idx]="TotalWarcraftReportComms" end
    A.RefreshScope()
    A.testMode=meta.test=="true"
    A.warbands.enabled=meta.discovery=="true"
    A.warbands.simulationCount=meta.simulation=="true" and 5 or nil
    A.presenceEnabled=meta.presence=="true"
    A.RefreshPresenceRoster()
    if meta.dir=="RX" then
        emitEvent("CHAT_MSG_ADDON",meta.prefix,body,meta.route,peer,"",0,tonumber(meta.channel),name)
    else
        -- Exercise the same local report decode as a successful submission.
        A.LayerTx(meta.prefix,body,meta.route,peer,meta.result=="accepted")
        if meta.prefix=="WBP_REPORT1" and meta.result=="accepted" and me then
            local r=A.DecodeReport(body,me)
            if r and A.Validate(r,NOW,meta.faction,A.db.ruleset) then A.Receive(r,true) end
        end
    end
    actor=nil
    return #A.List(), #A.PresenceList()
end
function drain()
    local rows = WarbandPvPDiagnosticsDB.entries
    WarbandPvPDiagnosticsDB.entries = {}
    return table.concat(rows,"\n")
end
loadSample({}, {}, "unknown")
"""


def decode_output(text):
    result, units = {}, {}
    for line in text.splitlines():
        match = ROW.fullmatch(line)
        if not match:
            continue
        kind, body = match.group(4, 5)
        data = dict(FIELD.findall(body or ""))
        if kind == "UNIT":
            units[data["unit"]] = data
        elif kind in ("EVENT", "SNAPSHOT"):
            result[kind] = data
    return result, units


def group_mode(data, units):
    if data.get("group") in ("party", "raid", "solo", "unknown"):
        return data["group"]
    # v1 did not record group type. An absent roster is inconclusive.
    for token in units:
        if token.startswith(("party", "raid")):
            return token.rstrip("0123456789")
    return "unknown"


def load_frame(lua, row):
    data = dict(FIELD.findall(row.text))
    sample = {k: data[k] for k in ("members", "location", "combatLock", "eviction") if k in data}
    raw = {u: {k: v for k, v in fields.items() if k != "observation"} for u, fields in row.units.items()}
    lua.globals().loadSample(lua.table_from(sample), lua.table_from(raw, recursive=True),
                             group_mode(data, row.units))


def decode_wire(data):
    def unpack(key, limit=128):
        value = data.get(key, "")
        if value == "-":
            return b"" if key == "hex" else None
        if not re.fullmatch(r"(?:[0-9a-f]{2})+", value) or len(value) > limit * 2:
            raise ValueError("bad wire field")
        return bytes.fromhex(value)

    if (data.get("prefix") not in PREFIXES or data.get("route") not in ROUTES
            or any(data.get(k) not in ("true", "false") for k in
                   ("presence", "discovery", "test", "simulation"))
            or (data.get("dir"), data.get("result")) not in
            {("RX", "received"), ("TX", "accepted"), ("TX", "unconfirmed")}
            or not re.fullmatch(r"(?:normal|rp|rppvp|pvp|hardcore)/[1-9]\d?", data.get("scope", ""))
            or data.get("faction") not in ("Horde", "Alliance")):
        raise ValueError("bad wire metadata")
    body = unpack("hex", 255)
    if str(len(body)) != data.get("bytes"):
        raise ValueError("packet length mismatch")
    return body, unpack("peer"), unpack("channelName"), unpack("actor")


def run_capture(capture, boot, stream):
    lua = boot()
    lua.execute(ADAPTER)
    g = lua.globals()
    timeline, differences, maps, groups = [], [], [], set()
    snapshots = events = transfers = roster = checks = 0
    peer_states = []
    packets = Counter()

    def compare(data, actual, fields, token):
        nonlocal checks
        for key in fields:
            if key not in data:
                continue
            checks += 1
            if data[key] != actual.get(key):
                differences.append(dict(line=row.line, token=token, field=key,
                                        expected=data[key], actual=actual.get(key)))

    # Each client has its own monotonic clock. Advance only to recorded times.
    # Explicit snapshots replace polling so long gaps do not create fake samples.
    g.NOW, g.CLOCK = capture.rows[0].server, capture.rows[0].tick
    g.A.LayerCommand("start replay")
    g.drain()
    for index, row in enumerate(capture.rows):
        g.NOW, g.CLOCK = row.server, row.tick
        entry = dict(stream=stream, server=row.server, tick=row.tick, line=row.line, kind=row.kind)
        data = dict(FIELD.findall(row.text))
        if row.kind == "MANUAL":
            entry["note"] = row.text
        elif row.kind == "BLOCKED":
            entry["blockedAction"] = row.text
        elif row.kind == "WIRE_STATS":
            if data.get("skipped") != "0" or str(packets["TX"] + packets["RX"]) != data.get("saved"):
                capture.warnings.add("packet capture incomplete or restricted")
            continue
        elif row.kind == "WIRE":
            if capture.version != "3":
                capture.warnings.add(f"unexpected packet in legacy export at line {row.line}")
                continue
            try:
                args = decode_wire(data)
            except ValueError:
                capture.warnings.add(f"invalid packet at line {row.line}")
                continue
            reports, peers = g.replayWire(lua.table_from(data), *args)
            traces = g.drain()
            wire = next((dict(FIELD.findall(line)) for line in traces.splitlines() if " WIRE dir=" in line), {})
            # Check that the current adapter observed the exact bytes, without
            # copying bodies, targets or sender identities into JSON.
            checks += 1
            if any(wire.get(key) != data[key] for key in ("hex", "prefix", "route", "dir", "result", "peer")):
                differences.append(dict(line=row.line, token="wire", field="payload",
                                        expected="captured bytes", actual="missing or changed"))
            packets[data["dir"]] += 1
            entry.update(direction=data["dir"], prefix=data["prefix"], route=data["route"],
                         result=data["result"], bytes=len(args[0]), reports=reports, peers=peers,
                         effects=[m[1] for m in re.finditer(r" (REPORT_RECEIVE|REPORT_DUPLICATE|PRESENCE_RECEIVE|PRESENCE_REJECT|WARBAND_RECEIVE|SCOUT_RECEIVE|SCOUT_RELAY) ", traces)])
        elif row.kind == "EVENT":
            event = row.text.partition(" ")[0]
            if event not in EVENTS:
                capture.warnings.add(f"unsupported event at line {row.line}")
                continue
            # The logger may sample inside the event callback. Use that frame
            # only when it was recorded at this event, never a future sample.
            next_row = capture.rows[index + 1] if index + 1 < len(capture.rows) else None
            if (next_row and next_row.kind == "SNAPSHOT" and next_row.tick == row.tick
                    and next_row.text.startswith("label=" + event + " ")):
                load_frame(lua, next_row)
            g.replayEvent(event, data.get("arg"), data.get("isCrossShard"), data.get("eviction"))
            output, _ = decode_output(g.drain())
            event_data = output.get("EVENT", {})
            if "EVENT" not in output:
                capture.warnings.add(f"event skipped by current diagnostics at line {row.line}")
            else:
                events += 1
                transfers += int(event == "SHARD_TRANSFER")
            compare(data, event_data, ("isCrossShard", "eviction"), event)
            entry.update(event=event, eviction=event_data.get("eviction"))
            if event == "PARTY_INVITE_REQUEST":
                entry["isCrossShard"] = event_data.get("isCrossShard", "<unavailable>")
        elif row.kind == "SNAPSHOT":
            if "player" not in row.units:
                capture.warnings.add(f"missing player at line {row.line}")
                continue
            load_frame(lua, row)
            g.A.LayerCommand("snap replay")
            output, units = decode_output(g.drain())
            snapshot = output["SNAPSHOT"]
            snapshots += 1
            groups.add(snapshot["group"])
            fields = ["group", "members", "combatLock", "eviction"]
            if capture.rows[0].kind == "START":
                fields += ["refresh", "transfers"]
            compare(data, snapshot, fields, "snapshot")
            map_id = snapshot["location"].partition(":")[0]
            if map_id != "unavailable" and (not maps or maps[-1] != map_id):
                maps.append(map_id)
            entry.update(label=data.get("label"), map=map_id, units={})
            entry.update({k: snapshot[k] for k in ("group", "members", "refresh", "eviction", "transfers")})
            keys = ("connected", "leader", "map", "partyShard", "phase", "visible", "observation", "subgroup")
            views = Counter()
            for token, recorded in row.units.items():
                current = units.get(token, {})
                check_keys = keys
                # The export does not include UnitIsUnit(unit, "player").
                # A masked raid GUID can make the self row indeterminate.
                if token.startswith("raid") and not all(
                    row.units[u].get("guid", "").startswith("Player-") for u in ("player", token)
                ):
                    capture.warnings.add("hidden raid identity, self check unavailable")
                    check_keys = tuple(k for k in keys if k != "observation")
                    current["observation"] = "unknown"
                compare(recorded, current, check_keys, token)
                entry["units"][token] = {k: current[k] for k in keys if k in current}
                if token.startswith(("party", "raid")):
                    roster += 1
                    if current.get("observation") != "self":
                        views[current.get("observation", "unknown")] += 1
            if views or peer_states:
                view = ", ".join(f"{n} {k}" for k, n in sorted(views.items())) or "no peers recorded"
                if not peer_states or peer_states[-1] != view:
                    peer_states.append(view)
        timeline.append(entry)
    g.A.LayerCommand("stop")
    if g.sends:
        raise RuntimeError("Unexpected outbound addon message during replay")
    return dict(stream=stream, file=capture.source, run=capture.label,
                origin="simulation" if capture.simulated else "export",
                version=capture.version, addon=capture.addon, snapshots=snapshots,
                events=events, transfers=transfers, rosterUnits=roster, groups=sorted(groups), maps=maps,
                peerStates=peer_states, received=packets["RX"], sent=packets["TX"], suppressed=g.suppressed,
                warnings=sorted(capture.warnings), checks=checks,
                differences=differences), timeline


def replay_files(paths, boot, logs=None):
    paths = [Path(p) for p in paths]
    if len({p.resolve() for p in paths}) != len(paths):
        raise ValueError("Specify each input file only once")
    captures = [capture for path in paths for capture in read_captures(path)]
    captures = [c for c in captures if c.rows]
    if not any("player" in r.units for c in captures for r in c.rows):
        raise ValueError("No usable layer snapshots with player observations")
    streams, timeline = [], []
    lines = ["OFFLINE REPLAY | Recorded observations only | Separate runs remain independent"]
    for index, capture in enumerate(captures, 1):
        report, entries = run_capture(capture, boot, index)
        streams.append(report)
        timeline.extend(entries)
        lines.append(f"{index}. {capture.source} | {report['origin']} v{capture.version} | {capture.label}")
        lines.append(f"   Snapshots {report['snapshots']} | Events {report['events']} | "
                     f"Local transfers {report['transfers']} | Party/raid unit rows {report['rosterUnits']}")
        lines.append("   Groups " + ", ".join(report["groups"]) + " | Maps " + (" -> ".join(report["maps"]) or "unknown"))
        if capture.version == "3":
            lines.append(f"   Packets | {report['received']} received, {report['sent']} send attempts, "
                         f"{report['suppressed']} generated replies suppressed")
        views = report["peerStates"]
        if views:
            if len(views) > 6:
                views = views[:3] + ["..."] + views[-2:]
            lines.append("   Peer observations  " + " -> ".join(views))
        for entry in entries:
            if entry["kind"] == "BLOCKED":
                lines.append(f"   {entry['server']} {entry['blockedAction']}")
            if entry.get("event", "").startswith("SHARD_TRANSFER"):
                lines.append(f"   {entry['server']} {entry['event']}")
        for warning in report["warnings"]:
            lines.append("   WARNING | " + warning)
        for diff in report["differences"][:5]:
            lines.append("   DIFF | line {line} {token}.{field} | recorded {expected} | current {actual}".format(**diff))
    # Server seconds are shared. Subsecond client clocks are unrelated.
    timeline.sort(key=lambda e: (e["server"], e["stream"], e["line"]))
    count = sum(len(s["differences"]) for s in streams)
    status = "DIFF" if count else "PARTIAL" if any(s["warnings"] for s in streams) else "MATCH"
    lines.append(f"{status} | {sum(s['checks'] for s in streams)} recorded fields checked, {count} differences")
    lines.append("No native roster evidence." if not any(s["rosterUnits"] for s in streams)
                 else "Local visibility is per observer. Arrival at the original encounter remains unverified.")
    summary = "\n".join(lines)
    if logs:
        summary_path, data_path = logs / "replay-summary.txt", logs / "replay-timeline.json"
        for out in (summary_path, data_path):
            if out.exists() and any(out.samefile(p) for p in paths):
                raise ValueError("Choose a separate --logs folder to preserve the source export")
        logs.mkdir(exist_ok=True, parents=True)
        data = dict(status=status, streams=streams, timeline=timeline)
        data_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        summary_path.write_text(summary + "\n", encoding="utf-8")
    return summary, status
