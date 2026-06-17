#!/usr/bin/env python3
"""Export CS2 / Source 2 demo action and event CSVs for training."""

from __future__ import annotations

import csv
import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence, TextIO


ACTION_HEADER = [
    "player_index",
    "frame",
    "tick",
    "time_sec",
    "steamid",
    "name",
    "team_name",
    "is_alive",
    "X",
    "Y",
    "Z",
    "pitch",
    "yaw",
    "delta_pitch",
    "delta_yaw",
    "mouse_dx",
    "mouse_dy",
    "velocity_X",
    "velocity_Y",
    "velocity_Z",
    "speed_2d",
    "speed_3d",
    "buttons",
    "FORWARD",
    "BACK",
    "LEFT",
    "RIGHT",
    "JUMP",
    "DUCK",
    "WALK",
    "FIRE",
    "RIGHTCLICK",
    "RELOAD",
    "USE",
    "move_forward",
    "move_right",
    "move_up",
    "m_fFlags",
    "ON_GROUND",
    "FLAG_DUCKING",
    "FLAG_DUCKING_KEY",
    "m_hGroundEntity",
    "m_bIsWalking",
    "m_iMoveState",
    "movetype",
    "movecollide",
    "m_flMaxspeed",
    "m_flDuckAmount",
    "m_flDuckSpeed",
    "m_flMaxFallVelocity",
    "m_bCanMoveDuringFreezePeriod",
    "m_bHasMovedSinceSpawn",
    "m_flGroundAccelLinearFracLastTime",
    "m_flAutoMoveStartTime",
    "m_flAutoMoveTargetTime",
    "m_vecAutomoveTargetEnd.X",
    "m_vecAutomoveTargetEnd.Y",
    "m_vecAutomoveTargetEnd.Z",
    "active_weapon_name",
    "active_weapon_type",
    "active_weapon_ammo_clip",
    "active_weapon_ammo_reserve",
]

BUTTON_BITS = {
    "FIRE": 1 << 0,
    "JUMP": 1 << 1,
    "DUCK": 1 << 2,
    "FORWARD": 1 << 3,
    "BACK": 1 << 4,
    "USE": 1 << 5,
    "LEFT": 1 << 9,
    "RIGHT": 1 << 10,
    "RIGHTCLICK": 1 << 11,
    "RELOAD": 1 << 13,
    "WALK": 1 << 17,
}

FLAG_ON_GROUND = 1 << 0
FLAG_DUCKING = 1 << 1
FLAG_DUCKING_KEY = 1 << 2

COMMON_COMBAT_EVENTS = [
    "weapon_fire",
    "weapon_reload",
    "player_hurt",
    "player_death",
    "player_blind",
    "player_footstep",
    "player_jump",
    "item_equip",
    "grenade_thrown",
    "hegrenade_detonate",
    "flashbang_detonate",
    "smokegrenade_detonate",
    "smokegrenade_expired",
    "inferno_startburn",
    "inferno_expire",
    "decoy_started",
    "decoy_detonate",
    "bullet_impact",
]

EVENT_IDENTITY_HEADER = ["player_index", "frame", "tick", "time_sec", "steamid", "name"]
EVENT_HEADER = EVENT_IDENTITY_HEADER + COMMON_COMBAT_EVENTS
ALL_HEADER = ACTION_HEADER + COMMON_COMBAT_EVENTS

DEFAULT_TICK_RATE = 64.0

CORE_TICK_PROPS = [
    "steamid",
    "name",
    "is_alive",
    "health",
    "team_name",
    "X",
    "Y",
    "Z",
    "pitch",
    "yaw",
    "CCSPlayerPawn.m_angEyeAngles",
    "buttons",
    "m_nButtons",
    "velocity_X",
    "velocity_Y",
    "velocity_Z",
    "m_vecVelocity[0]",
    "m_vecVelocity[1]",
    "m_vecVelocity[2]",
    "CCSPlayerPawn.m_vecVelocity[0]",
    "CCSPlayerPawn.m_vecVelocity[1]",
    "CCSPlayerPawn.m_vecVelocity[2]",
    "m_fFlags",
    "CCSPlayerPawn.m_fFlags",
    "CCSPlayerController.m_fFlags",
    "m_hGroundEntity",
    "CCSPlayerPawn.m_hGroundEntity",
    "m_bIsWalking",
    "CCSPlayerPawn.m_bIsWalking",
    "m_iMoveState",
    "movetype",
    "CCSPlayerPawn.m_MoveType",
    "movecollide",
    "m_flMaxspeed",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flMaxspeed",
    "m_flDuckAmount",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckAmount",
    "m_flDuckSpeed",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckSpeed",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucked",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucking",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDesiresDuck",
    "m_flMaxFallVelocity",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flMaxFallVelocity",
    "m_bCanMoveDuringFreezePeriod",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bCanMoveDuringFreezePeriod",
    "m_bHasMovedSinceSpawn",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bHasMovedSinceSpawn",
    "m_flGroundAccelLinearFracLastTime",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flGroundAccelLinearFracLastTime",
    "m_flAutoMoveStartTime",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flAutoMoveStartTime",
    "m_flAutoMoveTargetTime",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flAutoMoveTargetTime",
    "m_vecAutomoveTargetEnd.X",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_vecAutomoveTargetEnd.X",
    "m_vecAutomoveTargetEnd.Y",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_vecAutomoveTargetEnd.Y",
    "m_vecAutomoveTargetEnd.Z",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_vecAutomoveTargetEnd.Z",
    "active_weapon_name",
    "active_weapon_type",
    "active_weapon_ammo_clip",
    "active_weapon_ammo_reserve",
]


def detect_demo_magic(path: Path) -> str:
    magic = path.read_bytes()[:8]
    if magic.startswith(b"PBDEMS2"):
        return "source2_pbde_ms2"
    if magic.startswith(b"HL2DEMO"):
        return "source1_hl2demo"
    return "unknown"


def requested_tick_props() -> list[str]:
    return list(dict.fromkeys(CORE_TICK_PROPS))


def int_or_none(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def number_or_none(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(numeric) or math.isinf(numeric):
        return None
    return numeric


def format_value(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return ""
        if value.is_integer():
            return str(int(value))
        return format(value, ".15g")
    if isinstance(value, str) and value.strip().lower() in {"nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
        return ""
    return str(value)


def truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value in (None, ""):
        return False
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "none"}
    return bool(value)


def decode_buttons(value: Any) -> dict[str, str]:
    numeric = int_or_none(value)
    if numeric is None:
        return {name: "" for name in BUTTON_BITS}
    return {name: "1" if numeric & mask else "0" for name, mask in BUTTON_BITS.items()}


def first_present(row: Mapping[str, Any], names: Iterable[str]) -> Any:
    for name in names:
        if name in row and row[name] not in (None, ""):
            return row[name]
    return None


def parse_angle_vector(value: Any) -> list[Any] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return list(value)
    return None


def extract_view_angles(row: Mapping[str, Any]) -> tuple[float | None, float | None]:
    vector = parse_angle_vector(row.get("CCSPlayerPawn.m_angEyeAngles"))
    if vector is not None:
        return number_or_none(vector[0]), number_or_none(vector[1])
    pitch = first_present(row, ("pitch", "viewangle_pitch", "m_angEyeAngles[0]"))
    yaw = first_present(row, ("yaw", "viewangle_yaw", "m_angEyeAngles[1]"))
    return number_or_none(pitch), number_or_none(yaw)


def angle_delta(previous: float, current: float) -> float:
    return ((current - previous + 180.0) % 360.0) - 180.0


def player_key(row: Mapping[str, Any]) -> str:
    steamid = first_present(row, ("steamid", "user_steamid", "SteamID"))
    if steamid is not None:
        return str(steamid)
    name = first_present(row, ("name", "user_name", "player_name"))
    if name is not None:
        return str(name)
    return "unknown"


def movement_axis(positive: str, negative: str) -> str:
    if positive == "" or negative == "":
        return ""
    return str(int(positive) - int(negative))


def build_action_records(rows: Iterable[Mapping[str, Any]], *, tick_rate: float, player_mode: str) -> list[dict[str, str]]:
    if player_mode not in {"all", "active"}:
        raise ValueError("player_mode must be one of: all, active")

    records: list[dict[str, str]] = []
    player_order: dict[str, int] = {}
    previous_angles: dict[str, tuple[float, float]] = {}

    for row in rows:
        if player_mode == "active" and not truthy(row.get("is_alive")):
            continue

        tick = int_or_none(row.get("tick"))
        if tick is None:
            continue

        key = player_key(row)
        if key not in player_order:
            player_order[key] = len(player_order)

        pitch, yaw = extract_view_angles(row)
        record = {column: "" for column in ACTION_HEADER}
        record["player_index"] = str(player_order[key])
        record["frame"] = format_value(first_present(row, ("frame", "demo_frame")) or tick)
        record["tick"] = str(tick)
        record["time_sec"] = format_value(tick / tick_rate)
        record["steamid"] = format_value(first_present(row, ("steamid", "user_steamid", "SteamID")))
        record["name"] = format_value(first_present(row, ("name", "user_name", "player_name")))
        record["team_name"] = format_value(first_present(row, ("team_name", "team", "side")))
        record["is_alive"] = format_value(row.get("is_alive"))

        for column in ("X", "Y", "Z"):
            record[column] = format_value(first_present(row, (column, column.lower())))

        if pitch is not None:
            record["pitch"] = format_value(pitch)
        if yaw is not None:
            record["yaw"] = format_value(yaw)
        if pitch is not None and yaw is not None:
            if key in previous_angles:
                previous_pitch, previous_yaw = previous_angles[key]
                delta_pitch = pitch - previous_pitch
                delta_yaw = angle_delta(previous_yaw, yaw)
                record["delta_pitch"] = format_value(delta_pitch)
                record["delta_yaw"] = format_value(delta_yaw)
                record["mouse_dx"] = format_value(delta_yaw)
                record["mouse_dy"] = format_value(delta_pitch)
            previous_angles[key] = (pitch, yaw)

        buttons = first_present(row, ("buttons", "m_nButtons"))
        if buttons is not None:
            record["buttons"] = format_value(buttons)
            record.update(decode_buttons(buttons))
            record["move_forward"] = movement_axis(record["FORWARD"], record["BACK"])
            record["move_right"] = movement_axis(record["RIGHT"], record["LEFT"])
            record["move_up"] = movement_axis(record["JUMP"], record["DUCK"])

        for target, names in {
            "velocity_X": ("velocity_X", "velocity[0]", "m_vecVelocity[0]", "CCSPlayerPawn.m_vecVelocity[0]", "CBodyComponentBaseAnimatingOverlay.m_vecVelocity[0]"),
            "velocity_Y": ("velocity_Y", "velocity[1]", "m_vecVelocity[1]", "CCSPlayerPawn.m_vecVelocity[1]", "CBodyComponentBaseAnimatingOverlay.m_vecVelocity[1]"),
            "velocity_Z": ("velocity_Z", "velocity[2]", "m_vecVelocity[2]", "CCSPlayerPawn.m_vecVelocity[2]", "CBodyComponentBaseAnimatingOverlay.m_vecVelocity[2]"),
        }.items():
            record[target] = format_value(first_present(row, names))
        vx = number_or_none(record["velocity_X"])
        vy = number_or_none(record["velocity_Y"])
        vz = number_or_none(record["velocity_Z"])
        if vx is not None and vy is not None:
            record["speed_2d"] = format_value(math.hypot(vx, vy))
        if vx is not None and vy is not None and vz is not None:
            record["speed_3d"] = format_value(math.sqrt(vx * vx + vy * vy + vz * vz))

        state_aliases = {
            "m_fFlags": ("CCSPlayerPawn.m_fFlags", "m_fFlags", "CCSPlayerController.m_fFlags"),
            "m_hGroundEntity": ("CCSPlayerPawn.m_hGroundEntity", "m_hGroundEntity"),
            "m_bIsWalking": ("CCSPlayerPawn.m_bIsWalking", "m_bIsWalking"),
            "movetype": ("CCSPlayerPawn.m_MoveType", "movetype", "m_MoveType"),
            "movecollide": ("CCSPlayerPawn.m_MoveCollide", "movecollide", "m_MoveCollide"),
            "m_flMaxspeed": ("CCSPlayerPawn.CCSPlayer_MovementServices.m_flMaxspeed", "m_flMaxspeed"),
            "m_flDuckAmount": ("CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckAmount", "m_flDuckAmount"),
            "m_flDuckSpeed": ("CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckSpeed", "m_flDuckSpeed"),
            "m_flMaxFallVelocity": ("CCSPlayerPawn.CCSPlayer_MovementServices.m_flMaxFallVelocity", "m_flMaxFallVelocity"),
            "m_bCanMoveDuringFreezePeriod": (
                "CCSPlayerPawn.CCSPlayer_MovementServices.m_bCanMoveDuringFreezePeriod",
                "m_bCanMoveDuringFreezePeriod",
            ),
            "m_bHasMovedSinceSpawn": (
                "CCSPlayerPawn.CCSPlayer_MovementServices.m_bHasMovedSinceSpawn",
                "m_bHasMovedSinceSpawn",
            ),
            "m_flGroundAccelLinearFracLastTime": (
                "CCSPlayerPawn.CCSPlayer_MovementServices.m_flGroundAccelLinearFracLastTime",
                "m_flGroundAccelLinearFracLastTime",
            ),
            "m_flAutoMoveStartTime": (
                "CCSPlayerPawn.CCSPlayer_MovementServices.m_flAutoMoveStartTime",
                "m_flAutoMoveStartTime",
            ),
            "m_flAutoMoveTargetTime": (
                "CCSPlayerPawn.CCSPlayer_MovementServices.m_flAutoMoveTargetTime",
                "m_flAutoMoveTargetTime",
            ),
            "m_vecAutomoveTargetEnd.X": (
                "CCSPlayerPawn.CCSPlayer_MovementServices.m_vecAutomoveTargetEnd.X",
                "m_vecAutomoveTargetEnd.X",
            ),
            "m_vecAutomoveTargetEnd.Y": (
                "CCSPlayerPawn.CCSPlayer_MovementServices.m_vecAutomoveTargetEnd.Y",
                "m_vecAutomoveTargetEnd.Y",
            ),
            "m_vecAutomoveTargetEnd.Z": (
                "CCSPlayerPawn.CCSPlayer_MovementServices.m_vecAutomoveTargetEnd.Z",
                "m_vecAutomoveTargetEnd.Z",
            ),
        }
        for target, names in state_aliases.items():
            record[target] = format_value(first_present(row, names))

        flags = int_or_none(record["m_fFlags"])
        if flags is not None:
            record["ON_GROUND"] = "1" if flags & FLAG_ON_GROUND else "0"
            record["FLAG_DUCKING"] = "1" if flags & FLAG_DUCKING else "0"
            record["FLAG_DUCKING_KEY"] = "1" if flags & FLAG_DUCKING_KEY else "0"
        if record["FLAG_DUCKING"] == "":
            ducking = first_present(
                row,
                (
                    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucked",
                    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucking",
                    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDesiresDuck",
                ),
            )
            if ducking is not None:
                record["FLAG_DUCKING"] = "1" if truthy(ducking) else "0"

        for column in ACTION_HEADER:
            if not record[column] and column in row:
                record[column] = format_value(row[column])
        records.append(record)

    return sorted(records, key=lambda item: (int(item["player_index"]), int(item["tick"]), int_or_none(item["frame"]) or 0))


def build_event_sets(event_tables: Mapping[str, Iterable[Mapping[str, Any]]]) -> dict[int, set[str]]:
    event_sets: dict[int, set[str]] = {}
    allowed = set(COMMON_COMBAT_EVENTS)
    for event_name, rows in event_tables.items():
        if event_name not in allowed:
            continue
        for row in rows:
            tick = int_or_none(row.get("tick"))
            if tick is None:
                continue
            event_sets.setdefault(tick, set()).add(event_name)
    return event_sets


def event_values_for_tick(tick: Any, event_sets: Mapping[int, set[str]]) -> list[str]:
    numeric_tick = int_or_none(tick)
    events = event_sets.get(numeric_tick, set()) if numeric_tick is not None else set()
    return ["1" if event_name in events else "0" for event_name in COMMON_COMBAT_EVENTS]


def records_from_table(table: Any) -> list[dict[str, Any]]:
    if table is None:
        return []
    if hasattr(table, "to_dicts"):
        return [dict(record) for record in table.to_dicts()]
    if hasattr(table, "to_dict"):
        try:
            records = table.to_dict(orient="records")
        except TypeError:
            records = table.to_dict("records")
        return [dict(record) for record in records]
    if isinstance(table, Mapping):
        return [dict(table)]
    return [dict(record) for record in table]


def available_updated_fields(parser: Any) -> set[str] | None:
    method = getattr(parser, "list_updated_fields", None)
    if method is None:
        return None
    try:
        return {str(field) for field in method()}
    except Exception:
        return None


def list_available_events(parser: Any) -> set[str] | None:
    for method_name in ("list_game_events", "list_events"):
        method = getattr(parser, method_name, None)
        if method is None:
            continue
        try:
            return {str(name) for name in method()}
        except Exception:
            return None
    return None


def parse_ticks(parser: Any, props: Sequence[str], start_tick: int | None, end_tick: int | None) -> list[dict[str, Any]]:
    ticks = None
    if end_tick is not None:
        start = 0 if start_tick is None else start_tick
        if end_tick < start:
            raise ValueError("end tick must be greater than or equal to start tick")
        ticks = list(range(start, end_tick + 1))

    try:
        table = parser.parse_ticks(list(props), ticks=ticks) if ticks is not None else parser.parse_ticks(list(props))
    except Exception as exc:
        available = available_updated_fields(parser)
        if not available:
            raise RuntimeError(f"parse_ticks failed: {exc}") from exc
        filtered_props = [prop for prop in props if prop in available]
        if not filtered_props:
            raise RuntimeError(f"parse_ticks failed and no requested props are available: {exc}") from exc
        table = parser.parse_ticks(filtered_props, ticks=ticks) if ticks is not None else parser.parse_ticks(filtered_props)

    rows = records_from_table(table)
    if start_tick is not None or end_tick is not None:
        filtered = []
        for row in rows:
            tick = int_or_none(row.get("tick"))
            if tick is None:
                continue
            if start_tick is not None and tick < start_tick:
                continue
            if end_tick is not None and tick > end_tick:
                continue
            filtered.append(row)
        return filtered
    return rows


def parse_event_tables(parser: Any, event_names: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    available_events = list_available_events(parser)
    event_tables: dict[str, list[dict[str, Any]]] = {}
    for event_name in event_names:
        if available_events is not None and event_name not in available_events:
            event_tables[event_name] = []
            continue
        try:
            event_tables[event_name] = records_from_table(parser.parse_event(event_name))
        except Exception:
            event_tables[event_name] = []
    return event_tables


def playback_ticks(header: Mapping[str, Any]) -> int | None:
    for key in ("playback_ticks", "playback_frames", "protoplayback_tickscol"):
        value = int_or_none(header.get(key))
        if value is not None and value > 0:
            return value
    return None


def playback_time(header: Mapping[str, Any]) -> float | None:
    for key in ("playback_time", "duration", "demo_duration"):
        value = number_or_none(header.get(key))
        if value is not None and value > 0:
            return value
    return None


def tick_rate_from_header(header: Mapping[str, Any], explicit_tick_rate: float | None) -> float:
    if explicit_tick_rate is not None:
        return explicit_tick_rate
    for key in ("tick_rate", "tickrate"):
        value = number_or_none(header.get(key))
        if value is not None and value > 0:
            return value
    ticks = playback_ticks(header)
    seconds = playback_time(header)
    if ticks is not None and seconds is not None:
        return ticks / seconds
    return DEFAULT_TICK_RATE


def load_cs2_demo(
    parser: Any,
    *,
    tick_rate: float,
    start_tick: int | None,
    end_tick: int | None,
    player_mode: str,
) -> tuple[list[dict[str, str]], dict[int, set[str]]]:
    tick_rows = parse_ticks(parser, requested_tick_props(), start_tick, end_tick)
    if not tick_rows:
        raise RuntimeError("No tick rows parsed from demo")
    action_records = build_action_records(tick_rows, tick_rate=tick_rate, player_mode=player_mode)
    event_tables = parse_event_tables(parser, COMMON_COMBAT_EVENTS)
    event_sets = build_event_sets(event_tables)
    return action_records, event_sets


def validate_output_paths(action_csv: Any, events_csv: Any, all_csv: Any) -> None:
    if not any((action_csv, events_csv, all_csv)):
        raise ValueError("at least one of -action-csv, -events-csv, or -all-csv is required")


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def write_csv_file(path: Path, write: Any) -> None:
    ensure_parent(path)
    with path.open("w", encoding="utf-8", newline="") as stream:
        write(stream)


def export_demo(
    demo_path: Path,
    *,
    action_csv: Path | None,
    events_csv: Path | None,
    all_csv: Path | None,
    start_tick: int | None = None,
    end_tick: int | None = None,
    player_mode: str = "all",
    explicit_tick_rate: float | None = None,
) -> tuple[int, int]:
    if not demo_path.exists():
        raise ValueError(f"missing demo file: {demo_path}")
    validate_output_paths(action_csv, events_csv, all_csv)
    magic = detect_demo_magic(demo_path)
    if magic != "source2_pbde_ms2":
        raise ValueError(f"{demo_path} is {magic}; use the Source 1 Go exporter for HL2DEMO files")

    try:
        from demoparser2 import DemoParser
    except ImportError as exc:
        raise RuntimeError("demoparser2 is required to parse CS2 .dem files. Install it with: pip install demoparser2") from exc

    parser = DemoParser(str(demo_path))
    header = parser.parse_header()
    header_map = header if isinstance(header, Mapping) else {}
    tick_rate = tick_rate_from_header(header_map, explicit_tick_rate)
    action_records, event_sets = load_cs2_demo(
        parser,
        tick_rate=tick_rate,
        start_tick=start_tick,
        end_tick=end_tick,
        player_mode=player_mode,
    )

    if action_csv is not None:
        write_csv_file(action_csv, lambda stream: write_action_csv(stream, action_records))
    if events_csv is not None:
        write_csv_file(events_csv, lambda stream: write_event_csv(stream, action_records, event_sets))
    if all_csv is not None:
        write_csv_file(all_csv, lambda stream: write_all_csv(stream, action_records, event_sets))
    return len(action_records), len(event_sets)


def write_action_csv(stream: TextIO, records: list[Mapping[str, Any]]) -> None:
    writer = csv.writer(stream)
    writer.writerow(ACTION_HEADER)
    for record in records:
        writer.writerow(["" if record.get(column) is None else record.get(column, "") for column in ACTION_HEADER])


def write_event_csv(stream: TextIO, records: list[Mapping[str, Any]], event_sets: Mapping[int, set[str]]) -> None:
    writer = csv.writer(stream)
    writer.writerow(EVENT_HEADER)
    for record in records:
        identity = ["" if record.get(column) is None else record.get(column, "") for column in EVENT_IDENTITY_HEADER]
        writer.writerow(identity + event_values_for_tick(record.get("tick"), event_sets))


def write_all_csv(stream: TextIO, records: list[Mapping[str, Any]], event_sets: Mapping[int, set[str]]) -> None:
    writer = csv.writer(stream)
    writer.writerow(ALL_HEADER)
    for record in records:
        action = ["" if record.get(column) is None else record.get(column, "") for column in ACTION_HEADER]
        writer.writerow(action + event_values_for_tick(record.get("tick"), event_sets))


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-demo", "--demo", required=True, type=Path, help="Input Source 2 CS2 .dem file")
    parser.add_argument("-action-csv", "--action-csv", type=Path, default=None, help="Output action CSV path")
    parser.add_argument("-events-csv", "--events-csv", type=Path, default=None, help="Output event one-hot CSV path")
    parser.add_argument("-all-csv", "--all-csv", type=Path, default=None, help="Output combined action plus event CSV path")
    parser.add_argument("-start-tick", "--start-tick", type=int, default=None, help="Optional first tick to export")
    parser.add_argument("-end-tick", "--end-tick", type=int, default=None, help="Optional last tick to export")
    parser.add_argument("--players", choices=["all", "active"], default="all", help="Player rows to export")
    parser.add_argument("--tick-rate", type=float, default=None, help="Override tick rate for time_sec")
    args = parser.parse_args(argv)
    validate_output_paths(args.action_csv, args.events_csv, args.all_csv)
    return args


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        rows, event_ticks = export_demo(
            args.demo,
            action_csv=args.action_csv,
            events_csv=args.events_csv,
            all_csv=args.all_csv,
            start_tick=args.start_tick,
            end_tick=args.end_tick,
            player_mode=args.players,
            explicit_tick_rate=args.tick_rate,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"action_rows={rows}")
    print(f"event_ticks={event_ticks}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
