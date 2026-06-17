#!/usr/bin/env python3
"""Export per-player, per-round CS2 action and segment tables."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from cs2_player_event_extractor import classify_event_for_player, json_safe
from cs2_view_exporter import (
    ACTION_HEADER,
    build_action_records,
    first_present,
    format_value,
    int_or_none,
    parse_ticks,
    records_from_table,
    requested_tick_props,
    tick_rate_from_header,
    truthy,
)


INSPECT_BUTTON = 1 << 35
FIRE_BUTTON = 1 << 0
RIGHTCLICK_BUTTON = 1 << 11
ON_GROUND_FLAG = 1 << 0
DUCKING_FLAG = 1 << 1
DEFAULT_FIRST_SEQUENCE_ID = 2
DUCK_AMOUNT_EPSILON = 1e-3
QUICK_DUCK_STATE_MAX_TICKS = 12

EXTRA_TICK_PROPS = [
    "CCSPlayerPawn.CCSPlayer_WeaponServices.m_hActiveWeapon",
    "CCSPlayerPawn.CCSPlayer_WeaponServices.m_bIsLookingAtWeapon",
    "CCSPlayerPawn.CCSPlayer_WeaponServices.m_bIsHoldingLookAtWeapon",
    "CCSPlayerPawn.CCSPlayer_WeaponServices.m_bBlockInspectUntilNextGraphUpdate",
    "CCSPlayerPawn.m_bIsScoped",
    "CCSPlayerPawn.m_bResumeZoom",
    "CCSPlayerPawn.CCSPlayer_CameraServices.m_hZoomOwner",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucking",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucked",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDesiresDuck",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_bInDuckJump",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckAmount",
    "CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckSpeed",
    "Weapon.m_zoomLevel",
    "Weapon.m_bInReload",
    "Weapon.m_iWeaponGameplayAnimState",
    "Weapon.m_flWeaponGameplayAnimStateTimestamp",
    "Weapon.CBodyComponentBaseAnimGraph.m_hSequence",
    "Weapon.CBodyComponentBaseAnimGraph.m_flSeqStartTime",
    "Weapon.CBodyComponentBaseAnimGraph.m_flSeqFixedCycle",
    "Weapon.CBodyComponentBaseAnimGraph.m_flPlaybackRate",
    "Weapon.m_bInspectPending",
    "Weapon.m_bInspectShouldLoop",
    "Weapon.m_flInspectCancelCompleteTime",
]

ACTION_EXTRA_HEADER = [
    "INSPECT",
    "active_weapon_handle",
    "is_scoped",
    "zoom_level",
    "is_reloading",
    "duck_amount",
    "duck_speed",
    "is_ducking",
    "is_ducked",
    "desires_duck",
    "in_duck_jump",
    "weapon_anim_state",
    "weapon_anim_state_timestamp",
    "weapon_sequence",
    "weapon_sequence_start_time",
    "weapon_sequence_cycle",
    "weapon_playback_rate",
    "inspect_pending",
    "inspect_should_loop",
    "inspect_cancel_complete_time",
    "is_looking_at_weapon",
    "is_holding_look_at_weapon",
    "block_inspect_until_next_graph_update",
]

ROUND_ACTION_HEADER = ACTION_HEADER + ACTION_EXTRA_HEADER

EVENT_HEADER = [
    "tick",
    "time_sec",
    "event",
    "role",
    "steamid",
    "name",
    "other_steamid",
    "other_name",
    "weapon",
    "grenade",
    "site",
    "x",
    "y",
    "z",
    "damage_health",
    "damage_armor",
    "health",
    "armor",
    "hitgroup",
    "headshot",
    "details_json",
]

ACTION_SEGMENT_HEADER = [
    "segment_id",
    "action_type",
    "subtype",
    "start_tick",
    "end_tick",
    "start_time_sec",
    "end_time_sec",
    "duration_sec",
    "duration_ticks",
    "steamid",
    "name",
    "team_name",
    "weapon",
    "from_weapon",
    "to_weapon",
    "grenade_id",
    "event_tick",
    "start_event",
    "end_event",
    "weapon_anim_state",
    "weapon_sequence",
    "x",
    "y",
    "z",
    "end_x",
    "end_y",
    "end_z",
    "other_steamids",
    "damage_total",
    "source",
    "confidence",
    "end_reason",
    "details_json",
]

SNIPER_WEAPONS = {"AWP", "SSG 08", "SCAR-20", "G3SG1"}
SCOPED_WEAPONS = SNIPER_WEAPONS | {"AUG", "SG 553"}
SNIPER_EVENT_WEAPONS = {
    "weapon_awp": "AWP",
    "weapon_ssg08": "SSG 08",
    "weapon_scar20": "SCAR-20",
    "weapon_g3sg1": "G3SG1",
}
EVENT_WEAPON_NAMES = {
    **SNIPER_EVENT_WEAPONS,
    "weapon_ak47": "AK-47",
    "weapon_aug": "AUG",
    "weapon_bizon": "PP-Bizon",
    "weapon_cz75a": "CZ75-Auto",
    "weapon_deagle": "Desert Eagle",
    "weapon_elite": "Dual Berettas",
    "weapon_famas": "FAMAS",
    "weapon_fiveseven": "Five-SeveN",
    "weapon_galilar": "Galil AR",
    "weapon_glock": "Glock-18",
    "weapon_hkp2000": "P2000",
    "weapon_m249": "M249",
    "weapon_m4a1": "M4A4",
    "weapon_m4a1_silencer": "M4A1-S",
    "weapon_mac10": "MAC-10",
    "weapon_mag7": "MAG-7",
    "weapon_mp5sd": "MP5-SD",
    "weapon_mp7": "MP7",
    "weapon_mp9": "MP9",
    "weapon_negev": "Negev",
    "weapon_nova": "Nova",
    "weapon_p250": "P250",
    "weapon_p90": "P90",
    "weapon_revolver": "R8 Revolver",
    "weapon_sawedoff": "Sawed-Off",
    "weapon_sg556": "SG 553",
    "weapon_taser": "Zeus x27",
    "weapon_tec9": "Tec-9",
    "weapon_ump45": "UMP-45",
    "weapon_usp_silencer": "USP-S",
    "weapon_xm1014": "XM1014",
}
GRENADE_WEAPONS = {
    "flashbang",
    "smokegrenade",
    "hegrenade",
    "molotov",
    "incgrenade",
    "decoy",
}
MELEE_EVENT_PREFIXES = ("weapon_knife",)
MELEE_EVENT_WEAPONS = {"weapon_bayonet"}
GRENADE_EVENT_TYPES = {
    "hegrenade_detonate": "hegrenade",
    "flashbang_detonate": "flashbang",
    "smokegrenade_detonate": "smokegrenade",
    "smokegrenade_expired": "smokegrenade",
    "inferno_startburn": "inferno",
    "inferno_expire": "inferno",
    "decoy_started": "decoy",
    "decoy_detonate": "decoy",
}

EXTRA_EVENT_NAMES = {
    "round_start",
    "round_end",
    "weapon_reload",
    "item_equip",
    "player_footstep",
    "player_jump",
    "bullet_impact",
    "decoy_started",
    "decoy_detonate",
}


def requested_round_tick_props() -> list[str]:
    return list(dict.fromkeys(requested_tick_props() + EXTRA_TICK_PROPS))


def text(value: Any) -> str:
    return format_value(value)


def sid_text(value: Any) -> str:
    if value in (None, ""):
        return ""
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isdigit():
            return stripped
    numeric = int_or_none(value)
    return str(numeric) if numeric is not None else str(value)


def tick_int(row: Mapping[str, Any]) -> int | None:
    return int_or_none(row.get("tick"))


def row_sid(row: Mapping[str, Any]) -> str:
    return sid_text(first_present(row, ("steamid", "user_steamid", "SteamID")))


def state_int(row: Mapping[str, Any]) -> int | None:
    return int_or_none(row.get("Weapon.m_iWeaponGameplayAnimState"))


def sequence_int(row: Mapping[str, Any]) -> int | None:
    return int_or_none(row.get("Weapon.CBodyComponentBaseAnimGraph.m_hSequence"))


def weapon_handle(row: Mapping[str, Any]) -> str:
    return text(row.get("CCSPlayerPawn.CCSPlayer_WeaponServices.m_hActiveWeapon"))


def active_weapon(row: Mapping[str, Any]) -> str:
    value = row.get("active_weapon_name")
    return "" if value is None or str(value).lower() == "nan" else str(value)


def is_scoped_state(row: Mapping[str, Any]) -> bool:
    return truthy(row.get("CCSPlayerPawn.m_bIsScoped"))


def zoom_level_int(row: Mapping[str, Any]) -> int:
    return int_or_none(row.get("Weapon.m_zoomLevel")) or 0


def buttons_int(row: Mapping[str, Any]) -> int:
    return int_or_none(first_present(row, ("buttons", "m_nButtons"))) or 0


def float_or_none(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def duck_amount(row: Mapping[str, Any]) -> float | None:
    return float_or_none(first_present(row, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckAmount", "m_flDuckAmount", "duck_amount")))


def is_duck_transition_state(row: Mapping[str, Any]) -> bool:
    if truthy(first_present(row, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucking", "m_bDucking", "is_ducking"))):
        return True
    amount = duck_amount(row)
    if amount is None:
        return False
    return DUCK_AMOUNT_EPSILON < amount < 1.0 - DUCK_AMOUNT_EPSILON


def is_duck_state(row: Mapping[str, Any]) -> bool:
    if truthy(first_present(row, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucked", "m_bDucked", "is_ducked"))):
        return True
    flags = int_or_none(first_present(row, ("m_fFlags", "CCSPlayerPawn.m_fFlags", "CCSPlayerController.m_fFlags")))
    if flags is not None and flags & DUCKING_FLAG:
        return True
    amount = duck_amount(row)
    return amount is not None and amount >= 1.0 - DUCK_AMOUNT_EPSILON


def duck_transition_subtype(rows: Sequence[Mapping[str, Any]], index: int) -> str:
    amount = duck_amount(rows[index]) or 0.0
    previous_amount = duck_amount(rows[index - 1]) if index > 0 else None
    next_amount = duck_amount(rows[index + 1]) if index + 1 < len(rows) else None
    if previous_amount is not None and amount > previous_amount + DUCK_AMOUNT_EPSILON:
        return "duck_down"
    if next_amount is not None and next_amount > amount + DUCK_AMOUNT_EPSILON:
        return "duck_down"
    if previous_amount is not None and amount < previous_amount - DUCK_AMOUNT_EPSILON:
        return "duck_up"
    if next_amount is not None and next_amount < amount - DUCK_AMOUNT_EPSILON:
        return "duck_up"
    if truthy(first_present(rows[index], ("DUCK", "CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucking", "m_bDucking", "is_ducking", "desires_duck"))):
        return "duck_down"
    return "duck_up"


def is_melee_event_weapon(value: Any) -> bool:
    weapon = str(value or "")
    return weapon in MELEE_EVENT_WEAPONS or weapon.startswith(MELEE_EVENT_PREFIXES)


def is_grenade_event_weapon(value: Any) -> bool:
    return normalize_grenade(value) in GRENADE_WEAPONS


def is_firearm_event_weapon(value: Any) -> bool:
    weapon = str(value or "")
    return weapon.startswith("weapon_") and not is_melee_event_weapon(weapon) and not is_grenade_event_weapon(weapon)


def event_weapon_name(value: Any) -> str:
    weapon = str(value or "")
    return EVENT_WEAPON_NAMES.get(weapon, weapon.removeprefix("weapon_").replace("_", " ").title())


def on_ground_state(row: Mapping[str, Any]) -> bool | None:
    value = first_present(row, ("ON_GROUND",))
    if value not in (None, ""):
        return truthy(value)
    flags = int_or_none(first_present(row, ("m_fFlags", "CCSPlayerPawn.m_fFlags", "CCSPlayerController.m_fFlags")))
    if flags is None:
        return None
    return bool(flags & ON_GROUND_FLAG)


def bool_text(value: Any) -> str:
    return "1" if truthy(value) else "0"


def seconds(tick: int, tick_rate: float) -> str:
    return format_value(tick / tick_rate)


def duration_seconds(start_tick: int, end_tick: int, tick_rate: float) -> str:
    return format_value((end_tick - start_tick + 1) / tick_rate)


def is_same_sid(left: Any, right: str) -> bool:
    return sid_text(left) == str(right)


def safe_dir_name(value: str) -> str:
    value = value.strip() or "unknown"
    value = re.sub(r"[^\w.-]+", "_", value, flags=re.ASCII)
    return value.strip("_") or "unknown"


def write_csv(path: Path, header: Sequence[str], rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(list(header))
        for row in rows:
            writer.writerow([row.get(column, "") for column in header])


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(json_safe(payload), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_all_events(parser: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    event_names = set(parser.list_game_events()) | EXTRA_EVENT_NAMES
    for event_name in sorted(event_names):
        try:
            event_rows = records_from_table(parser.parse_event(event_name))
        except Exception:
            continue
        for row in event_rows:
            tick = tick_int(row)
            if tick is None:
                continue
            rows.append({"event": event_name, **dict(row)})
    return sorted(rows, key=lambda item: (tick_int(item) or -1, str(item.get("event"))))


def build_rounds(events: Iterable[Mapping[str, Any]], *, first_sequence_id: int = DEFAULT_FIRST_SEQUENCE_ID) -> list[dict[str, Any]]:
    freeze_ticks = sorted(tick_int(row) for row in events if row.get("event") == "round_freeze_end" and tick_int(row) is not None)
    round_ends = sorted(
        (row for row in events if row.get("event") == "round_end" and tick_int(row) is not None and (tick_int(row) or 0) > 100),
        key=lambda row: tick_int(row) or -1,
    )
    end_ticks = [tick_int(row) for row in round_ends if tick_int(row) is not None]
    rounds: list[dict[str, Any]] = []
    for index, start_tick in enumerate(freeze_ticks):
        if start_tick is None:
            continue
        later_end_ticks = [value for value in end_ticks if value >= start_tick]
        if not later_end_ticks:
            continue
        end_tick = later_end_ticks[0]
        end_row = next((row for row in round_ends if tick_int(row) == end_tick), {})
        rounds.append(
            {
                "round_id": index + 1,
                "sequence_id": first_sequence_id + index,
                "start_tick": start_tick,
                "end_tick": end_tick,
                "winner": text(end_row.get("winner")),
                "reason": text(end_row.get("reason")),
            }
        )
    return rounds


def filter_events_for_window(events: Iterable[Mapping[str, Any]], start_tick: int, end_tick: int) -> list[dict[str, Any]]:
    rows = []
    for row in events:
        tick = tick_int(row)
        if tick is not None and start_tick <= tick <= end_tick:
            rows.append(dict(row))
    return rows


def filter_player_raw_events(events: Iterable[Mapping[str, Any]], target_steamid: str, tick_rate: float) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    raw_rows: list[dict[str, Any]] = []
    normalized: list[dict[str, str]] = []
    for row in events:
        event_name = str(row.get("event") or "")
        player_event = classify_event_for_player(event_name, row, target_steamid, tick_rate=tick_rate)
        if player_event is None:
            continue
        raw_rows.append(dict(row))
        normalized.append(player_event)
    normalized.sort(key=lambda item: (int(item.get("tick") or 0), item.get("event", ""), item.get("role", "")))
    raw_rows.sort(key=lambda item: (tick_int(item) or -1, str(item.get("event"))))
    return raw_rows, normalized


def augment_action_records(action_records: Iterable[Mapping[str, Any]], tick_rows: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    raw_by_key = {(row_sid(row), tick_int(row)): row for row in tick_rows if row_sid(row) and tick_int(row) is not None}
    augmented: list[dict[str, str]] = []
    for record in action_records:
        row = dict(record)
        raw = raw_by_key.get((sid_text(row.get("steamid")), int_or_none(row.get("tick"))))
        buttons = int_or_none(row.get("buttons"))
        row["INSPECT"] = "1" if buttons is not None and buttons & INSPECT_BUTTON else "0"
        if raw is not None:
            row.update(
                {
                    "active_weapon_handle": weapon_handle(raw),
                    "is_scoped": bool_text(raw.get("CCSPlayerPawn.m_bIsScoped")),
                    "zoom_level": text(raw.get("Weapon.m_zoomLevel")),
                    "is_reloading": bool_text(raw.get("Weapon.m_bInReload")),
                    "duck_amount": text(first_present(raw, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckAmount", "m_flDuckAmount"))),
                    "duck_speed": text(first_present(raw, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckSpeed", "m_flDuckSpeed"))),
                    "is_ducking": bool_text(first_present(raw, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucking", "m_bDucking"))),
                    "is_ducked": bool_text(first_present(raw, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucked", "m_bDucked"))),
                    "desires_duck": bool_text(first_present(raw, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_bDesiresDuck", "m_bDesiresDuck"))),
                    "in_duck_jump": bool_text(first_present(raw, ("CCSPlayerPawn.CCSPlayer_MovementServices.m_bInDuckJump", "m_bInDuckJump"))),
                    "weapon_anim_state": text(raw.get("Weapon.m_iWeaponGameplayAnimState")),
                    "weapon_anim_state_timestamp": text(raw.get("Weapon.m_flWeaponGameplayAnimStateTimestamp")),
                    "weapon_sequence": text(raw.get("Weapon.CBodyComponentBaseAnimGraph.m_hSequence")),
                    "weapon_sequence_start_time": text(raw.get("Weapon.CBodyComponentBaseAnimGraph.m_flSeqStartTime")),
                    "weapon_sequence_cycle": text(raw.get("Weapon.CBodyComponentBaseAnimGraph.m_flSeqFixedCycle")),
                    "weapon_playback_rate": text(raw.get("Weapon.CBodyComponentBaseAnimGraph.m_flPlaybackRate")),
                    "inspect_pending": bool_text(raw.get("Weapon.m_bInspectPending")),
                    "inspect_should_loop": bool_text(raw.get("Weapon.m_bInspectShouldLoop")),
                    "inspect_cancel_complete_time": text(raw.get("Weapon.m_flInspectCancelCompleteTime")),
                    "is_looking_at_weapon": bool_text(raw.get("CCSPlayerPawn.CCSPlayer_WeaponServices.m_bIsLookingAtWeapon")),
                    "is_holding_look_at_weapon": bool_text(raw.get("CCSPlayerPawn.CCSPlayer_WeaponServices.m_bIsHoldingLookAtWeapon")),
                    "block_inspect_until_next_graph_update": bool_text(raw.get("CCSPlayerPawn.CCSPlayer_WeaponServices.m_bBlockInspectUntilNextGraphUpdate")),
                }
            )
        else:
            for column in ACTION_EXTRA_HEADER:
                row.setdefault(column, "")
        augmented.append({column: text(row.get(column)) for column in ROUND_ACTION_HEADER})
    return augmented


def segment_row(
    *,
    action_type: str,
    subtype: str,
    start_tick: int,
    end_tick: int,
    tick_rate: float,
    steamid: str,
    name: str,
    weapon: str = "",
    from_weapon: str = "",
    to_weapon: str = "",
    grenade_id: str = "",
    event_tick: int | None = None,
    start_event: str = "",
    end_event: str = "",
    weapon_anim_state: int | None = None,
    weapon_sequence: int | None = None,
    x: Any = "",
    y: Any = "",
    z: Any = "",
    end_x: Any = "",
    end_y: Any = "",
    end_z: Any = "",
    other_steamids: Iterable[str] = (),
    damage_total: Any = "",
    source: str = "",
    confidence: str = "",
    end_reason: str = "",
    details: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    return {
        "segment_id": "",
        "action_type": action_type,
        "subtype": subtype,
        "start_tick": str(start_tick),
        "end_tick": str(end_tick),
        "start_time_sec": seconds(start_tick, tick_rate),
        "end_time_sec": seconds(end_tick, tick_rate),
        "duration_sec": duration_seconds(start_tick, end_tick, tick_rate),
        "duration_ticks": str(end_tick - start_tick + 1),
        "steamid": str(steamid),
        "name": name,
        "weapon": weapon,
        "from_weapon": from_weapon,
        "to_weapon": to_weapon,
        "grenade_id": grenade_id,
        "event_tick": "" if event_tick is None else str(event_tick),
        "start_event": start_event,
        "end_event": end_event,
        "weapon_anim_state": "" if weapon_anim_state is None else str(weapon_anim_state),
        "weapon_sequence": "" if weapon_sequence is None else str(weapon_sequence),
        "x": text(x),
        "y": text(y),
        "z": text(z),
        "end_x": text(end_x),
        "end_y": text(end_y),
        "end_z": text(end_z),
        "other_steamids": ";".join(sorted(set(other_steamids))),
        "damage_total": text(damage_total),
        "source": source,
        "confidence": confidence,
        "end_reason": end_reason,
        "details_json": json.dumps(json_safe(details or {}), ensure_ascii=False, sort_keys=True),
    }


def assign_segment_ids(segments: list[dict[str, str]]) -> list[dict[str, str]]:
    for index, row in enumerate(sorted(segments, key=lambda item: (int(item["start_tick"]), item["action_type"], item["subtype"])), start=1):
        row["segment_id"] = f"s{index:04d}"
    return sorted(segments, key=lambda item: (int(item["start_tick"]), item["segment_id"]))


def player_name_from_rows(rows: Sequence[Mapping[str, Any]], events: Sequence[Mapping[str, Any]], target_steamid: str) -> str:
    for row in rows:
        if row_sid(row) == str(target_steamid) and text(row.get("name")):
            return text(row.get("name"))
    for row in events:
        if is_same_sid(row.get("user_steamid"), target_steamid) and text(row.get("user_name")):
            return text(row.get("user_name"))
    return ""


def team_names_from_rows(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    seen: list[str] = []
    for row in rows:
        team_name = text(row.get("team_name"))
        if team_name and team_name not in seen:
            seen.append(team_name)
    return seen


def end_reason_for_next(rows: Sequence[Mapping[str, Any]], end_index: int, same_weapon: str) -> str:
    if end_index + 1 >= len(rows):
        return "action_window_end"
    next_row = rows[end_index + 1]
    if active_weapon(next_row) != same_weapon:
        return "weapon_switch"
    return "state_change"


def build_weapon_switch_segments(rows: Sequence[Mapping[str, Any]], *, target_steamid: str, tick_rate: float) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []
    if not rows:
        return segments
    name = player_name_from_rows(rows, [], target_steamid)
    previous_weapon = active_weapon(rows[0])
    previous_handle = weapon_handle(rows[0])
    for index, row in enumerate(rows[1:], start=1):
        weapon = active_weapon(row)
        handle = weapon_handle(row)
        if not weapon or weapon == "nan":
            previous_weapon, previous_handle = weapon, handle
            continue
        if weapon == previous_weapon and handle == previous_handle:
            continue
        start_tick = tick_int(row)
        if start_tick is None or not previous_weapon:
            previous_weapon, previous_handle = weapon, handle
            continue
        end_index = index
        if state_int(row) == 11:
            while (
                end_index + 1 < len(rows)
                and tick_int(rows[end_index + 1]) == (tick_int(rows[end_index]) or 0) + 1
                and active_weapon(rows[end_index + 1]) == weapon
                and weapon_handle(rows[end_index + 1]) == handle
                and state_int(rows[end_index + 1]) == 11
            ):
                end_index += 1
        end_tick = tick_int(rows[end_index]) or start_tick
        segments.append(
            segment_row(
                action_type="weapon_switch",
                subtype="draw",
                start_tick=start_tick,
                end_tick=end_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=weapon,
                from_weapon=previous_weapon,
                to_weapon=weapon,
                weapon_anim_state=state_int(row),
                weapon_sequence=sequence_int(row),
                source="active_weapon_change",
                confidence="high" if state_int(row) == 11 else "medium",
                end_reason=end_reason_for_next(rows, end_index, weapon),
                details={"active_weapon_handle": handle, "previous_weapon_handle": previous_handle},
            )
        )
        previous_weapon, previous_handle = weapon, handle
    return segments


def build_contiguous_state_segments(
    rows: Sequence[Mapping[str, Any]],
    *,
    target_steamid: str,
    tick_rate: float,
    predicate: Any,
    action_type: str,
    subtype: str,
    source: str,
    confidence: str,
) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []
    name = player_name_from_rows(rows, [], target_steamid)
    index = 0
    while index < len(rows):
        row = rows[index]
        tick = tick_int(row)
        if tick is None or not predicate(row):
            index += 1
            continue
        weapon = active_weapon(row)
        handle = weapon_handle(row)
        end_index = index
        while (
            end_index + 1 < len(rows)
            and tick_int(rows[end_index + 1]) == (tick_int(rows[end_index]) or 0) + 1
            and predicate(rows[end_index + 1])
            and active_weapon(rows[end_index + 1]) == weapon
            and weapon_handle(rows[end_index + 1]) == handle
        ):
            end_index += 1
        end_tick = tick_int(rows[end_index]) or tick
        segments.append(
            segment_row(
                action_type=action_type,
                subtype=subtype,
                start_tick=tick,
                end_tick=end_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=weapon,
                weapon_anim_state=state_int(row),
                weapon_sequence=sequence_int(row),
                source=source,
                confidence=confidence,
                end_reason=end_reason_for_next(rows, end_index, weapon),
                details={"active_weapon_handle": handle},
            )
        )
        index = end_index + 1
    return segments


def build_duck_segments(rows: Sequence[Mapping[str, Any]], *, target_steamid: str, tick_rate: float) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []
    name = player_name_from_rows(rows, [], target_steamid)
    index = 0

    def duck_category(row_index: int) -> str:
        row = rows[row_index]
        if is_duck_state(row):
            return "player_state.duck"
        if is_duck_transition_state(row):
            return f"movement.{duck_transition_subtype(rows, row_index)}"
        return ""

    while index < len(rows):
        row = rows[index]
        tick = tick_int(row)
        category = duck_category(index)
        if tick is None or not category:
            index += 1
            continue
        weapon = active_weapon(row)
        handle = weapon_handle(row)
        end_index = index
        while (
            end_index + 1 < len(rows)
            and tick_int(rows[end_index + 1]) == (tick_int(rows[end_index]) or 0) + 1
            and duck_category(end_index + 1) == category
            and active_weapon(rows[end_index + 1]) == weapon
            and weapon_handle(rows[end_index + 1]) == handle
        ):
            end_index += 1
        end_tick = tick_int(rows[end_index]) or tick
        action_type, subtype = category.split(".", 1)
        start_amount = duck_amount(row)
        end_amount = duck_amount(rows[end_index])
        segments.append(
            segment_row(
                action_type=action_type,
                subtype=subtype,
                start_tick=tick,
                end_tick=end_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=weapon,
                weapon_anim_state=state_int(row),
                weapon_sequence=sequence_int(row),
                source="m_bDucking+m_bDucked+m_fFlags+m_flDuckAmount",
                confidence="high",
                end_reason=end_reason_for_next(rows, end_index, weapon),
                details={
                    "active_weapon_handle": handle,
                    "start_duck_amount": start_amount,
                    "end_duck_amount": end_amount,
                },
            )
        )
        index = end_index + 1
    return merge_quick_duck_segments(segments, target_steamid=target_steamid, name=name, tick_rate=tick_rate)


def merge_quick_duck_segments(
    segments: list[dict[str, str]],
    *,
    target_steamid: str,
    name: str,
    tick_rate: float,
    max_state_ticks: int = QUICK_DUCK_STATE_MAX_TICKS,
) -> list[dict[str, str]]:
    merged: list[dict[str, str]] = []
    index = 0
    while index < len(segments):
        if index + 2 < len(segments):
            down = segments[index]
            state = segments[index + 1]
            up = segments[index + 2]
            down_end = int_or_none(down.get("end_tick")) or 0
            state_start = int_or_none(state.get("start_tick")) or 0
            state_end = int_or_none(state.get("end_tick")) or 0
            up_start = int_or_none(up.get("start_tick")) or 0
            state_ticks = state_end - state_start + 1
            if (
                down.get("action_type") == "movement"
                and down.get("subtype") == "duck_down"
                and state.get("action_type") == "player_state"
                and state.get("subtype") == "duck"
                and up.get("action_type") == "movement"
                and up.get("subtype") == "duck_up"
                and state_ticks <= max_state_ticks
                and state_start <= down_end + 1
                and up_start <= state_end + 1
                and down.get("weapon") == state.get("weapon") == up.get("weapon")
            ):
                start_tick = int_or_none(down.get("start_tick")) or down_end
                end_tick = int_or_none(up.get("end_tick")) or up_start
                merged.append(
                    segment_row(
                        action_type="movement",
                        subtype="duck_quick",
                        start_tick=start_tick,
                        end_tick=end_tick,
                        tick_rate=tick_rate,
                        steamid=target_steamid,
                        name=name,
                        weapon=down.get("weapon", ""),
                        source=f"duck_state_merge<={max_state_ticks}ticks",
                        confidence="high",
                        end_reason=up.get("end_reason", "duck_up"),
                        details={
                            "duck_down_ticks": [int_or_none(down.get("start_tick")), int_or_none(down.get("end_tick"))],
                            "duck_state_ticks": [state_start, state_end],
                            "duck_up_ticks": [up_start, int_or_none(up.get("end_tick"))],
                            "duck_state_duration_ticks": state_ticks,
                        },
                    )
                )
                index += 3
                continue
        merged.append(segments[index])
        index += 1
    return merged


def row_indices_by_tick(rows: Sequence[Mapping[str, Any]]) -> dict[int, int]:
    return {tick: index for index, row in enumerate(rows) if (tick := tick_int(row)) is not None}


def find_matching_state_index(
    rows: Sequence[Mapping[str, Any]],
    rows_by_tick: Mapping[int, int],
    *,
    start_tick: int,
    max_offset: int,
    predicate: Any,
) -> int | None:
    for candidate_tick in range(start_tick, start_tick + max_offset + 1):
        candidate_index = rows_by_tick.get(candidate_tick)
        if candidate_index is not None and predicate(rows[candidate_index]):
            return candidate_index
    return None


def contiguous_same_weapon_state_end(
    rows: Sequence[Mapping[str, Any]],
    start_index: int,
    *,
    predicate: Any,
) -> int:
    weapon = active_weapon(rows[start_index])
    handle = weapon_handle(rows[start_index])
    end_index = start_index
    while (
        end_index + 1 < len(rows)
        and tick_int(rows[end_index + 1]) == (tick_int(rows[end_index]) or 0) + 1
        and active_weapon(rows[end_index + 1]) == weapon
        and weapon_handle(rows[end_index + 1]) == handle
        and predicate(rows[end_index + 1])
    ):
        end_index += 1
    return end_index


def build_weapon_fire_segments(
    rows: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    *,
    target_steamid: str,
    tick_rate: float,
) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []
    name = player_name_from_rows(rows, events, target_steamid)
    rows_by_tick = row_indices_by_tick(rows)
    fire_events = [
        event
        for event in sorted(events, key=lambda item: tick_int(item) or -1)
        if event.get("event") == "weapon_fire"
        and is_same_sid(event.get("user_steamid"), target_steamid)
        and is_firearm_event_weapon(event.get("weapon"))
    ]
    fire_ticks = [tick for event in fire_events if (tick := tick_int(event)) is not None]

    for event in fire_events:
        event_tick = tick_int(event)
        if event_tick is None:
            continue
        event_weapon = str(event.get("weapon") or "")
        expected_weapon = EVENT_WEAPON_NAMES.get(event_weapon)

        def is_post_fire_state(row: Mapping[str, Any]) -> bool:
            if state_int(row) != 100 or sequence_int(row) != 3:
                return False
            return expected_weapon is None or active_weapon(row) == expected_weapon

        start_index = find_matching_state_index(
            rows,
            rows_by_tick,
            start_tick=event_tick,
            max_offset=4,
            predicate=is_post_fire_state,
        )
        if start_index is None:
            segments.append(
                segment_row(
                    action_type="weapon_fire",
                    subtype="shot_recovery",
                    start_tick=event_tick,
                    end_tick=event_tick,
                    tick_rate=tick_rate,
                    steamid=target_steamid,
                    name=name,
                    weapon=event_weapon_name(event_weapon),
                    event_tick=event_tick,
                    start_event="weapon_fire",
                    end_event="weapon_fire",
                    source="weapon_fire",
                    confidence="low",
                    end_reason="missing_anim_state",
                    details={"event_weapon": event_weapon, "no_matching_anim_state": True},
                )
            )
            continue

        state_start = tick_int(rows[start_index]) or event_tick
        end_index = contiguous_same_weapon_state_end(rows, start_index, predicate=is_post_fire_state)
        state_end = tick_int(rows[end_index]) or state_start
        next_fire_tick = next((tick for tick in fire_ticks if event_tick < tick <= state_end), None)
        end_tick = (next_fire_tick - 1) if next_fire_tick is not None else state_end
        if end_tick < event_tick:
            end_tick = event_tick
        sequence_fire_ticks = [tick for tick in fire_ticks if state_start <= tick <= state_end]
        shot_index = sequence_fire_ticks.index(event_tick) + 1 if event_tick in sequence_fire_ticks else ""
        weapon = active_weapon(rows[start_index]) or event_weapon_name(event_weapon)
        details = {
            "event_weapon": event_weapon,
            "state_segment_start": state_start,
            "state_segment_end": state_end,
            "next_fire_tick": next_fire_tick,
            "is_complete_recovery": next_fire_tick is None,
            "fire_ticks_in_state_segment": sequence_fire_ticks,
            "shot_index_in_sequence": shot_index,
            "shot_count_in_sequence": len(sequence_fire_ticks),
        }
        if weapon in SNIPER_WEAPONS:
            details["semantic_label"] = "likely_bolt_after_fire"
        segments.append(
            segment_row(
                action_type="weapon_fire",
                subtype="shot_recovery",
                start_tick=event_tick,
                end_tick=end_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=weapon,
                event_tick=event_tick,
                start_event="weapon_fire",
                weapon_anim_state=state_int(rows[start_index]),
                weapon_sequence=sequence_int(rows[start_index]),
                source="weapon_fire+weapon_anim_state",
                confidence="medium",
                end_reason="next_fire" if next_fire_tick is not None else end_reason_for_next(rows, end_index, weapon),
                details=details,
            )
        )
    return segments


def classify_melee_attack(rows: Sequence[Mapping[str, Any]], rows_by_tick: Mapping[int, int], fire_tick: int) -> tuple[str, list[dict[str, Any]]]:
    button_ticks: list[dict[str, Any]] = []
    has_fire = False
    has_rightclick = False
    for tick in range(fire_tick - 8, fire_tick + 2):
        row_index = rows_by_tick.get(tick)
        if row_index is None:
            continue
        buttons = buttons_int(rows[row_index])
        fire = bool(buttons & FIRE_BUTTON)
        rightclick = bool(buttons & RIGHTCLICK_BUTTON)
        if not fire and not rightclick:
            continue
        has_fire = has_fire or fire
        has_rightclick = has_rightclick or rightclick
        button_ticks.append({"tick": tick, "fire": fire, "rightclick": rightclick})
    if has_rightclick:
        return "heavy_attack", button_ticks
    if has_fire:
        return "light_attack", button_ticks
    return "attack", button_ticks


def build_melee_segments(
    rows: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    *,
    target_steamid: str,
    tick_rate: float,
) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []
    name = player_name_from_rows(rows, events, target_steamid)
    rows_by_tick = row_indices_by_tick(rows)
    melee_events = [
        event
        for event in sorted(events, key=lambda item: tick_int(item) or -1)
        if event.get("event") == "weapon_fire"
        and is_same_sid(event.get("user_steamid"), target_steamid)
        and is_melee_event_weapon(event.get("weapon"))
    ]
    melee_ticks = [tick for event in melee_events if (tick := tick_int(event)) is not None]

    for event in melee_events:
        event_tick = tick_int(event)
        if event_tick is None:
            continue

        def is_melee_state(row: Mapping[str, Any]) -> bool:
            return state_int(row) in {500, 501} and sequence_int(row) is not None

        start_index = find_matching_state_index(
            rows,
            rows_by_tick,
            start_tick=event_tick,
            max_offset=5,
            predicate=is_melee_state,
        )
        if start_index is None:
            continue
        end_index = contiguous_same_weapon_state_end(rows, start_index, predicate=is_melee_state)
        state_start = tick_int(rows[start_index]) or event_tick
        state_end = tick_int(rows[end_index]) or state_start
        next_melee_tick = next((tick for tick in melee_ticks if event_tick < tick <= state_end), None)
        end_tick = (next_melee_tick - 1) if next_melee_tick is not None else state_end
        if end_tick < event_tick:
            end_tick = event_tick
        subtype, button_ticks = classify_melee_attack(rows, rows_by_tick, event_tick)
        weapon = active_weapon(rows[start_index]) or event_weapon_name(event.get("weapon"))
        segments.append(
            segment_row(
                action_type="melee",
                subtype=subtype,
                start_tick=event_tick,
                end_tick=end_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=weapon,
                event_tick=event_tick,
                start_event="weapon_fire",
                weapon_anim_state=state_int(rows[start_index]),
                weapon_sequence=sequence_int(rows[start_index]),
                source="weapon_fire+buttons+weapon_anim_state",
                confidence="medium" if subtype == "attack" else "high",
                end_reason="next_attack" if next_melee_tick is not None else end_reason_for_next(rows, end_index, weapon),
                details={
                    "event_weapon": event.get("weapon"),
                    "button_ticks": button_ticks,
                    "state_segment_start": state_start,
                    "state_segment_end": state_end,
                    "next_melee_tick": next_melee_tick,
                    "is_complete_recovery": next_melee_tick is None,
                },
            )
        )
    return segments


def build_airborne_segments(
    rows: Sequence[Mapping[str, Any]],
    *,
    target_steamid: str,
    tick_rate: float,
) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []
    name = player_name_from_rows(rows, [], target_steamid)
    index = 0
    while index < len(rows):
        row = rows[index]
        tick = tick_int(row)
        if tick is None or on_ground_state(row) is not False:
            index += 1
            continue
        end_index = index
        while (
            end_index + 1 < len(rows)
            and tick_int(rows[end_index + 1]) == (tick_int(rows[end_index]) or 0) + 1
            and on_ground_state(rows[end_index + 1]) is False
        ):
            end_index += 1
        end_tick = tick_int(rows[end_index]) or tick
        next_ground = end_index + 1 < len(rows) and on_ground_state(rows[end_index + 1]) is True
        segments.append(
            segment_row(
                action_type="movement",
                subtype="airborne",
                start_tick=tick,
                end_tick=end_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=active_weapon(row),
                weapon_anim_state=state_int(row),
                weapon_sequence=sequence_int(row),
                source="ON_GROUND",
                confidence="high",
                end_reason="landed" if next_ground else "action_window_end",
                details={"start_on_ground": False, "end_next_on_ground": next_ground},
            )
        )
        index = end_index + 1
    return segments


def build_scope_transition_segments(
    rows: Sequence[Mapping[str, Any]],
    *,
    target_steamid: str,
    tick_rate: float,
) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []
    name = player_name_from_rows(rows, [], target_steamid)
    previous_row: Mapping[str, Any] | None = None
    for row in rows:
        tick = tick_int(row)
        weapon = active_weapon(row)
        if tick is None or weapon not in SCOPED_WEAPONS:
            previous_row = row
            continue

        scoped = is_scoped_state(row)
        zoom_level = zoom_level_int(row)
        previous_scoped = is_scoped_state(previous_row) if previous_row is not None else False
        previous_zoom_level = zoom_level_int(previous_row) if previous_row is not None else 0
        previous_weapon = active_weapon(previous_row) if previous_row is not None else ""
        same_weapon = previous_weapon == weapon

        subtype = ""
        if scoped and (not previous_scoped or not same_weapon):
            subtype = "scope_enter"
        elif not scoped and previous_scoped and same_weapon:
            subtype = "scope_exit"
        elif scoped and previous_scoped and same_weapon and zoom_level != previous_zoom_level:
            subtype = "scope_zoom_change"

        if subtype:
            segments.append(
                segment_row(
                    action_type="sniper",
                    subtype=subtype,
                    start_tick=tick,
                    end_tick=tick,
                    tick_rate=tick_rate,
                    steamid=target_steamid,
                    name=name,
                    weapon=weapon,
                    weapon_anim_state=state_int(row),
                    weapon_sequence=sequence_int(row),
                    source="CCSPlayerPawn.m_bIsScoped+Weapon.m_zoomLevel",
                    confidence="high",
                    end_reason="state_change",
                    details={
                        "previous_scoped": previous_scoped,
                        "scoped": scoped,
                        "previous_zoom_level": previous_zoom_level,
                        "zoom_level": zoom_level,
                        "previous_weapon": previous_weapon,
                    },
                )
            )
        previous_row = row
    return segments


def normalize_grenade(value: Any) -> str:
    weapon = str(value or "").strip().lower()
    if weapon.startswith("weapon_"):
        weapon = weapon[len("weapon_") :]
    weapon = re.sub(r"[\s_-]+", "", weapon)
    active_aliases = {
        "flashbang": "flashbang",
        "smokegrenade": "smokegrenade",
        "hegrenade": "hegrenade",
        "highexplosivegrenade": "hegrenade",
        "he": "hegrenade",
        "molotov": "molotov",
        "incgrenade": "incgrenade",
        "incendiarygrenade": "incgrenade",
        "decoy": "decoy",
        "decoygrenade": "decoy",
    }
    if weapon in active_aliases:
        return active_aliases[weapon]
    if weapon == "decoygrenade":
        return "decoy"
    return weapon


def grenade_effect_type(event: Mapping[str, Any]) -> str:
    event_name = str(event.get("event") or "")
    if event_name in GRENADE_EVENT_TYPES:
        return GRENADE_EVENT_TYPES[event_name]
    return normalize_grenade(event.get("weapon"))


def grenade_types_match(thrown: str, effect: str) -> bool:
    if thrown == effect:
        return True
    return effect == "inferno" and thrown in {"incgrenade", "molotov"}


def event_position(event: Mapping[str, Any], prefix: str = "") -> tuple[Any, Any, Any]:
    return (
        event.get(prefix + "x", ""),
        event.get(prefix + "y", ""),
        event.get(prefix + "z", ""),
    )


def collect_grenade_damage(events: Sequence[Mapping[str, Any]], target_steamid: str, grenade_type: str, start_tick: int, end_tick: int) -> tuple[list[str], int]:
    victims: list[str] = []
    damage_total = 0
    damage_weapons = {grenade_type}
    if grenade_type == "inferno":
        damage_weapons.update({"inferno", "molotov", "incgrenade"})
    for event in events:
        if event.get("event") != "player_hurt" or not is_same_sid(event.get("attacker_steamid"), target_steamid):
            continue
        tick = tick_int(event)
        if tick is None or tick < start_tick or tick > end_tick:
            continue
        if normalize_grenade(event.get("weapon")) not in damage_weapons:
            continue
        victim = sid_text(event.get("user_steamid"))
        if victim:
            victims.append(victim)
        damage_total += int_or_none(event.get("dmg_health")) or 0
    return victims, damage_total


def active_grenade(row: Mapping[str, Any]) -> str:
    weapon = normalize_grenade(active_weapon(row))
    return weapon if weapon in GRENADE_WEAPONS else ""


def grenade_hold_spans(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    holds: list[dict[str, Any]] = []
    active_hold: dict[str, Any] | None = None
    previous_tick: int | None = None
    for row in rows:
        tick = tick_int(row)
        if tick is None:
            continue
        weapon = active_grenade(row)
        buttons = buttons_int(row)
        pressed = bool(buttons & (FIRE_BUTTON | RIGHTCLICK_BUTTON))
        alive = not ("is_alive" in row and not truthy(row.get("is_alive")))

        if active_hold is not None:
            same_weapon = weapon == active_hold["weapon"]
            if not alive or not same_weapon or not pressed:
                if not alive:
                    end_event = "player_death"
                    end_tick = tick
                elif not same_weapon:
                    end_event = "weapon_switch"
                    end_tick = tick
                else:
                    end_event = "button_release"
                    end_tick = previous_tick if previous_tick is not None else tick
                active_hold["end_tick"] = end_tick
                active_hold["end_event"] = end_event
                holds.append(active_hold)
                active_hold = None

        if active_hold is None and alive and weapon and pressed:
            active_hold = {
                "weapon": weapon,
                "start_tick": tick,
                "hold_end_tick": tick,
                "end_tick": tick,
                "end_event": "clip_end",
                "button": "rightclick" if buttons & RIGHTCLICK_BUTTON else "fire",
            }
        elif active_hold is not None:
            active_hold["hold_end_tick"] = tick
            active_hold["end_tick"] = tick

        previous_tick = tick

    if active_hold is not None:
        holds.append(active_hold)
    return holds


def grenade_draw_windows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    windows: list[dict[str, Any]] = []
    if not rows:
        return windows
    previous_weapon = active_weapon(rows[0])
    previous_handle = weapon_handle(rows[0])
    index = 1
    while index < len(rows):
        row = rows[index]
        weapon = active_weapon(row)
        handle = weapon_handle(row)
        grenade = active_grenade(row)
        changed_weapon = weapon and (weapon != previous_weapon or handle != previous_handle)
        if grenade and changed_weapon and state_int(row) == 11:
            start_tick = tick_int(row)
            if start_tick is not None:
                end_index = index
                while (
                    end_index + 1 < len(rows)
                    and tick_int(rows[end_index + 1]) == (tick_int(rows[end_index]) or 0) + 1
                    and active_grenade(rows[end_index + 1]) == grenade
                    and weapon_handle(rows[end_index + 1]) == handle
                    and state_int(rows[end_index + 1]) == 11
                ):
                    end_index += 1
                windows.append(
                    {
                        "weapon": grenade,
                        "handle": handle,
                        "start_tick": start_tick,
                        "end_tick": tick_int(rows[end_index]) or start_tick,
                    }
                )
                index = end_index + 1
                previous_weapon = active_weapon(rows[end_index])
                previous_handle = weapon_handle(rows[end_index])
                continue
        previous_weapon = weapon
        previous_handle = handle
        index += 1
    return windows


def grenade_hold_no_effect_reason(hold: Mapping[str, Any], draw_windows: Sequence[Mapping[str, Any]]) -> str:
    hold_start = int(hold["start_tick"])
    hold_end = int(hold.get("hold_end_tick", hold.get("end_tick", hold_start)))
    weapon = str(hold.get("weapon") or "")
    for window in draw_windows:
        if (
            weapon == str(window.get("weapon") or "")
            and hold_start >= int(window["start_tick"])
            and hold_end <= int(window["end_tick"])
        ):
            return "weapon_switch_draw"
    return ""


def matching_grenade_hold(
    holds: Sequence[Mapping[str, Any]],
    *,
    used_holds: set[int],
    grenade_type: str,
    throw_tick: int,
    fire_tick: int | None,
) -> tuple[int, Mapping[str, Any]] | None:
    candidates: list[tuple[int, Mapping[str, Any]]] = []
    for index, hold in enumerate(holds):
        if index in used_holds or hold.get("weapon") != grenade_type:
            continue
        hold_start = int(hold["start_tick"])
        hold_end = int(hold["hold_end_tick"])
        if hold_start > throw_tick:
            continue
        if fire_tick is not None and hold_start <= fire_tick <= throw_tick and fire_tick <= hold_end + 96:
            candidates.append((index, hold))
            continue
        if fire_tick is None and 0 <= throw_tick - hold_end <= 96:
            candidates.append((index, hold))
    return candidates[-1] if candidates else None


def build_grenade_segments(rows: Sequence[Mapping[str, Any]], events: Sequence[Mapping[str, Any]], *, target_steamid: str, tick_rate: float) -> list[dict[str, str]]:
    segments: list[dict[str, str]] = []
    name = player_name_from_rows(rows, events, target_steamid)
    actor_events = [event for event in events if is_same_sid(event.get("user_steamid"), target_steamid)]
    weapon_fires = [
        event
        for event in actor_events
        if event.get("event") == "weapon_fire" and normalize_grenade(event.get("weapon")) in GRENADE_WEAPONS
    ]
    throws = [event for event in actor_events if event.get("event") == "grenade_thrown"]
    effects = [
        event
        for event in actor_events
        if event.get("event") in {"hegrenade_detonate", "flashbang_detonate", "smokegrenade_detonate", "inferno_startburn", "decoy_started", "decoy_detonate"}
    ]
    expires = [event for event in actor_events if event.get("event") in {"smokegrenade_expired", "inferno_expire"}]
    used_effects: set[int] = set()
    used_expires: set[int] = set()
    used_fires: set[int] = set()
    holds = grenade_hold_spans(rows)
    draw_windows = grenade_draw_windows(rows)
    used_holds: set[int] = set()

    for grenade_index, throw in enumerate(sorted(throws, key=lambda item: tick_int(item) or -1), start=1):
        throw_tick = tick_int(throw)
        if throw_tick is None:
            continue
        grenade_type = normalize_grenade(throw.get("weapon"))
        grenade_id = f"g{grenade_index:03d}"
        matching_fire = None
        for fire_index, fire in enumerate(weapon_fires):
            fire_tick = tick_int(fire)
            if fire_index in used_fires or fire_tick is None or fire_tick > throw_tick or throw_tick - fire_tick > 96:
                continue
            if normalize_grenade(fire.get("weapon")) == grenade_type:
                matching_fire = (fire_index, fire)
        if matching_fire is not None:
            fire_index, fire = matching_fire
            used_fires.add(fire_index)
            fire_tick = tick_int(fire)
            hold_match = matching_grenade_hold(holds, used_holds=used_holds, grenade_type=grenade_type, throw_tick=throw_tick, fire_tick=fire_tick)
            hold_index, hold = hold_match if hold_match is not None else (-1, {})
            if hold_match is not None:
                used_holds.add(hold_index)
            start_tick = int(hold["start_tick"]) if hold_match is not None else (fire_tick or throw_tick)
            segments.append(
                segment_row(
                    action_type="grenade",
                    subtype="throw_prepare",
                    start_tick=start_tick,
                    end_tick=throw_tick,
                    tick_rate=tick_rate,
                    steamid=target_steamid,
                    name=name,
                    weapon=grenade_type,
                    grenade_id=grenade_id,
                    event_tick=throw_tick,
                    start_event="button_hold" if hold_match is not None else "weapon_fire",
                    end_event="grenade_thrown",
                    source="buttons+weapon_fire+grenade_thrown" if hold_match is not None else "weapon_fire+grenade_thrown",
                    confidence="high",
                    end_reason="grenade_thrown",
                    details={"throw_event": throw, "fire_event": fire, "hold": hold if hold_match is not None else None},
                )
            )
        else:
            hold_match = matching_grenade_hold(holds, used_holds=used_holds, grenade_type=grenade_type, throw_tick=throw_tick, fire_tick=None)
            if hold_match is not None:
                hold_index, hold = hold_match
                used_holds.add(hold_index)
                segments.append(
                    segment_row(
                        action_type="grenade",
                        subtype="throw_prepare",
                        start_tick=int(hold["start_tick"]),
                        end_tick=throw_tick,
                        tick_rate=tick_rate,
                        steamid=target_steamid,
                        name=name,
                        weapon=grenade_type,
                        grenade_id=grenade_id,
                        event_tick=throw_tick,
                        start_event="button_hold",
                        end_event="grenade_thrown",
                        source="buttons+grenade_thrown",
                        confidence="high",
                        end_reason="grenade_thrown",
                        details={"throw_event": throw, "hold": hold},
                    )
                )
            else:
                segments.append(
                    segment_row(
                        action_type="grenade",
                        subtype="throw",
                        start_tick=throw_tick,
                        end_tick=throw_tick,
                        tick_rate=tick_rate,
                        steamid=target_steamid,
                        name=name,
                        weapon=grenade_type,
                        grenade_id=grenade_id,
                        event_tick=throw_tick,
                        start_event="grenade_thrown",
                        end_event="grenade_thrown",
                        source="grenade_thrown",
                        confidence="high",
                        end_reason="instant_event",
                        details={"throw_event": throw},
                    )
                )

        matching_effect = None
        for effect_index, effect in enumerate(effects):
            effect_tick = tick_int(effect)
            if effect_index in used_effects or effect_tick is None or effect_tick < throw_tick:
                continue
            if grenade_types_match(grenade_type, grenade_effect_type(effect)):
                matching_effect = (effect_index, effect)
                break
        if matching_effect is None:
            continue
        effect_index, effect = matching_effect
        used_effects.add(effect_index)
        effect_tick = tick_int(effect) or throw_tick
        end_event = str(effect.get("event") or "")
        start_x, start_y, start_z = event_position(throw)
        end_x, end_y, end_z = event_position(effect)
        segments.append(
            segment_row(
                action_type="grenade",
                subtype="flight",
                start_tick=throw_tick,
                end_tick=effect_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=grenade_type,
                grenade_id=grenade_id,
                event_tick=throw_tick,
                start_event="grenade_thrown",
                end_event=end_event,
                x=start_x,
                y=start_y,
                z=start_z,
                end_x=end_x,
                end_y=end_y,
                end_z=end_z,
                source="grenade_events",
                confidence="high",
                end_reason=end_event,
                details={"throw_event": throw, "effect_event": effect},
            )
        )

        expire_event = None
        if grenade_effect_type(effect) in {"smokegrenade", "inferno"}:
            for expire_index, expire in enumerate(expires):
                expire_tick = tick_int(expire)
                if expire_index in used_expires or expire_tick is None or expire_tick < effect_tick:
                    continue
                if grenade_types_match(grenade_type, grenade_effect_type(expire)):
                    expire_event = expire
                    used_expires.add(expire_index)
                    break
        expire_tick = tick_int(expire_event) if expire_event is not None else effect_tick
        if expire_tick is None:
            expire_tick = effect_tick
        victims, damage_total = collect_grenade_damage(events, target_steamid, grenade_effect_type(effect), effect_tick, expire_tick)
        segments.append(
            segment_row(
                action_type="grenade",
                subtype="effect",
                start_tick=effect_tick,
                end_tick=expire_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=grenade_type,
                grenade_id=grenade_id,
                event_tick=effect_tick,
                start_event=end_event,
                end_event=str(expire_event.get("event") if expire_event is not None else end_event),
                x=end_x,
                y=end_y,
                z=end_z,
                other_steamids=victims,
                damage_total=damage_total if damage_total else "",
                source="grenade_events",
                confidence="high",
                end_reason=str(expire_event.get("event") if expire_event is not None else "instant_effect"),
                details={"effect_event": effect, "expire_event": expire_event},
            )
        )
    for hold_index, hold in enumerate(holds):
        if hold_index in used_holds:
            continue
        start_tick = int(hold["start_tick"])
        end_tick = int(hold["end_tick"])
        if end_tick < start_tick:
            continue
        no_effect_reason = grenade_hold_no_effect_reason(hold, draw_windows)
        details = {"hold": hold}
        if no_effect_reason:
            details.update(
                {
                    "no_effect": True,
                    "no_effect_reason": no_effect_reason,
                    "input_effect": "ignored",
                }
            )
        segments.append(
            segment_row(
                action_type="grenade",
                subtype="prepare_cancel",
                start_tick=start_tick,
                end_tick=end_tick,
                tick_rate=tick_rate,
                steamid=target_steamid,
                name=name,
                weapon=str(hold["weapon"]),
                start_event="button_hold",
                end_event=str(hold["end_event"]),
                source="buttons",
                confidence="medium",
                end_reason=str(hold["end_event"]),
                details=details,
            )
        )
    return segments


def build_action_segments(
    tick_rows: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    *,
    target_steamid: str,
    tick_rate: float,
) -> list[dict[str, str]]:
    rows = sorted([row for row in tick_rows if row_sid(row) == str(target_steamid)], key=lambda item: tick_int(item) or -1)
    team_names_seen = team_names_from_rows(rows)
    team_name = team_names_seen[0] if team_names_seen else ""
    segments: list[dict[str, str]] = []
    segments.extend(build_weapon_switch_segments(rows, target_steamid=target_steamid, tick_rate=tick_rate))
    segments.extend(build_weapon_fire_segments(rows, events, target_steamid=target_steamid, tick_rate=tick_rate))
    segments.extend(build_melee_segments(rows, events, target_steamid=target_steamid, tick_rate=tick_rate))
    segments.extend(build_scope_transition_segments(rows, target_steamid=target_steamid, tick_rate=tick_rate))
    segments.extend(
        build_contiguous_state_segments(
            rows,
            target_steamid=target_steamid,
            tick_rate=tick_rate,
            predicate=lambda row: state_int(row) == 1000,
            action_type="weapon_inspect",
            subtype="inspect",
            source="weapon_anim_state",
            confidence="medium",
        )
    )
    segments.extend(
        build_contiguous_state_segments(
            rows,
            target_steamid=target_steamid,
            tick_rate=tick_rate,
            predicate=lambda row: truthy(row.get("Weapon.m_bInReload")),
            action_type="weapon_reload",
            subtype="reload",
            source="Weapon.m_bInReload",
            confidence="high",
        )
    )
    segments.extend(
        build_contiguous_state_segments(
            rows,
            target_steamid=target_steamid,
            tick_rate=tick_rate,
            predicate=lambda row: active_weapon(row) in SCOPED_WEAPONS and is_scoped_state(row),
            action_type="sniper",
            subtype="scoped",
            source="CCSPlayerPawn.m_bIsScoped",
            confidence="high",
        )
    )
    segments.extend(build_duck_segments(rows, target_steamid=target_steamid, tick_rate=tick_rate))
    segments.extend(build_airborne_segments(rows, target_steamid=target_steamid, tick_rate=tick_rate))
    segments.extend(build_grenade_segments(rows, events, target_steamid=target_steamid, tick_rate=tick_rate))
    for segment in segments:
        segment["team_name"] = team_name
    return assign_segment_ids(segments)


def group_by_steamid(rows: Iterable[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        sid = sid_text(row.get("steamid"))
        if sid:
            grouped[sid].append(dict(row))
    return grouped


def output_player_dir(round_dir: Path, steamid: str, name: str) -> Path:
    label = f"{steamid}_{safe_dir_name(name)}" if name else steamid
    return round_dir / "players" / label


def summarize_player(
    *,
    demo_path: Path,
    round_info: Mapping[str, Any],
    steamid: str,
    name: str,
    actions: Sequence[Mapping[str, Any]],
    segments: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    out_dir: Path,
) -> dict[str, Any]:
    weapons_seen = sorted({str(row.get("active_weapon_name")) for row in actions if row.get("active_weapon_name")})
    team_names_seen = team_names_from_rows(actions)
    segment_counts = Counter(str(row.get("action_type")) for row in segments)
    event_counts = Counter(str(row.get("event")) for row in events)
    return {
        "demo": str(demo_path),
        "round_id": round_info.get("round_id"),
        "sequence_id": round_info.get("sequence_id"),
        "start_tick": round_info.get("start_tick"),
        "end_tick": round_info.get("end_tick"),
        "steamid": steamid,
        "name": name,
        "team_name": team_names_seen[0] if team_names_seen else "",
        "team_names_seen": team_names_seen,
        "actions": len(actions),
        "segments": len(segments),
        "events": len(events),
        "has_sniper": any(weapon in SNIPER_WEAPONS for weapon in weapons_seen),
        "has_grenade": any(row.get("action_type") == "grenade" for row in segments),
        "has_inspect": any(row.get("action_type") == "weapon_inspect" for row in segments) or any(row.get("INSPECT") == "1" for row in actions),
        "has_weapon_fire": any(row.get("action_type") == "weapon_fire" for row in segments),
        "has_melee": any(row.get("action_type") == "melee" for row in segments),
        "has_airborne": any(row.get("action_type") == "movement" and row.get("subtype") == "airborne" for row in segments),
        "weapons_seen": weapons_seen,
        "segment_counts": dict(segment_counts),
        "event_counts": dict(event_counts),
        "out_dir": str(out_dir),
    }


def export_rounds(
    demo_path: Path,
    *,
    out_dir: Path,
    steamids: set[str] | None = None,
    sequences: set[int] | None = None,
    first_sequence_id: int = DEFAULT_FIRST_SEQUENCE_ID,
    explicit_tick_rate: float | None = None,
    write_events: bool = False,
) -> dict[str, Any]:
    from demoparser2 import DemoParser

    parser = DemoParser(str(demo_path))
    header = parser.parse_header()
    tick_rate = tick_rate_from_header(header if isinstance(header, Mapping) else {}, explicit_tick_rate)
    all_events = load_all_events(parser)
    rounds = build_rounds(all_events, first_sequence_id=first_sequence_id)
    if sequences:
        rounds = [round_info for round_info in rounds if int(round_info["sequence_id"]) in sequences]

    exported_players = 0
    for round_info in rounds:
        start_tick = int(round_info["start_tick"])
        end_tick = int(round_info["end_tick"])
        round_dir = out_dir / f"round-{int(round_info['round_id']):02d}-sequence-{int(round_info['sequence_id']):02d}"
        write_json(round_dir / "round_meta.json", {**round_info, "tick_rate": tick_rate})

        tick_rows = parse_ticks(parser, requested_round_tick_props(), start_tick, end_tick)
        base_actions = build_action_records(tick_rows, tick_rate=tick_rate, player_mode="all")
        actions = augment_action_records(base_actions, tick_rows)
        actions_by_sid = group_by_steamid(actions)
        raw_tick_by_sid = group_by_steamid(tick_rows)
        round_events = filter_events_for_window(all_events, start_tick, end_tick)

        selected_steamids = sorted(steamids or set(actions_by_sid.keys()))
        for steamid in selected_steamids:
            player_actions = actions_by_sid.get(steamid, [])
            if not player_actions:
                continue
            player_raw_events, player_events = filter_player_raw_events(round_events, steamid, tick_rate)
            player_tick_rows = raw_tick_by_sid.get(steamid, [])
            name = text(player_actions[0].get("name")) or player_name_from_rows(player_tick_rows, player_raw_events, steamid)
            player_dir = output_player_dir(round_dir, steamid, name)
            segments = build_action_segments(player_tick_rows, player_raw_events, target_steamid=steamid, tick_rate=tick_rate)

            write_csv(player_dir / "ticks.csv", ROUND_ACTION_HEADER, player_actions)
            write_csv(player_dir / "events.csv", ACTION_SEGMENT_HEADER, segments)
            if write_events:
                write_csv(player_dir / "game_events.csv", EVENT_HEADER, player_events)
            write_json(
                player_dir / "summary.json",
                summarize_player(
                    demo_path=demo_path,
                    round_info=round_info,
                    steamid=steamid,
                    name=name,
                    actions=player_actions,
                    segments=segments,
                    events=player_events,
                    out_dir=player_dir,
                ),
            )
            exported_players += 1

    summary = {
        "demo": str(demo_path),
        "out_dir": str(out_dir),
        "tick_rate": tick_rate,
        "rounds": len(rounds),
        "players": exported_players,
        "sequences": [round_info["sequence_id"] for round_info in rounds],
        "write_events": write_events,
    }
    write_json(out_dir / "summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--steamid", action="append", default=None, help="Limit output to one player. Can be repeated.")
    parser.add_argument("--sequence", action="append", type=int, default=None, help="Limit output to one sequence id. Can be repeated.")
    parser.add_argument("--first-sequence-id", type=int, default=DEFAULT_FIRST_SEQUENCE_ID)
    parser.add_argument("--tick-rate", type=float, default=None)
    parser.add_argument("--write-events", action="store_true", help="Also write raw game_events.csv for each player.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    steamids = {str(item) for item in args.steamid} if args.steamid else None
    sequences = set(args.sequence) if args.sequence else None
    summary = export_rounds(
        args.demo,
        out_dir=args.out_dir,
        steamids=steamids,
        sequences=sequences,
        first_sequence_id=args.first_sequence_id,
        explicit_tick_rate=args.tick_rate,
        write_events=args.write_events,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
