#!/usr/bin/env python3
"""Extract player-scoped CS2 actions and events from a demo tick window."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping, TextIO

from cs2_view_exporter import (
    ACTION_HEADER,
    build_action_records,
    int_or_none,
    parse_ticks,
    records_from_table,
    requested_tick_props,
    tick_rate_from_header,
)


PLAYER_EVENT_HEADER = [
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

GLOBAL_EVENT_HEADER = [
    "tick",
    "time_sec",
    "event",
    "site",
    "x",
    "y",
    "z",
    "details_json",
]

VICTIM_EVENTS = {"player_hurt", "player_death", "player_blind"}
ASSISTER_EVENTS = {"player_death"}


def json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "item"):
        return json_safe(value.item())
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return str(value)


def value_text(value: Any) -> str:
    value = json_safe(value)
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def first_value(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        value = row.get(name)
        if value_text(value) != "":
            return value
    return None


def same_steamid(left: Any, right: str) -> bool:
    return value_text(left) == str(right)


def event_time(tick: Any, tick_rate: float) -> str:
    numeric_tick = int_or_none(tick)
    if numeric_tick is None:
        return ""
    return value_text(numeric_tick / tick_rate)


def base_player_event(event_name: str, row: Mapping[str, Any], tick_rate: float) -> dict[str, str]:
    return {
        "tick": value_text(row.get("tick")),
        "time_sec": event_time(row.get("tick"), tick_rate),
        "event": event_name,
        "role": "",
        "steamid": "",
        "name": "",
        "other_steamid": "",
        "other_name": "",
        "weapon": value_text(first_value(row, "weapon", "weapon_name", "item")),
        "grenade": value_text(first_value(row, "grenade", "grenade_name")),
        "site": value_text(first_value(row, "site", "bombsite")),
        "x": value_text(first_value(row, "x", "origin_x")),
        "y": value_text(first_value(row, "y", "origin_y")),
        "z": value_text(first_value(row, "z", "origin_z")),
        "damage_health": value_text(first_value(row, "dmg_health", "damage_health")),
        "damage_armor": value_text(first_value(row, "dmg_armor", "damage_armor")),
        "health": value_text(row.get("health")),
        "armor": value_text(row.get("armor")),
        "hitgroup": value_text(row.get("hitgroup")),
        "headshot": value_text(row.get("headshot")),
        "details_json": json.dumps(json_safe(row), ensure_ascii=False, sort_keys=True),
    }


def classify_event_for_player(event_name: str, row: Mapping[str, Any], target_steamid: str, tick_rate: float = 64.0) -> dict[str, str] | None:
    target_steamid = str(target_steamid)
    user_id = first_value(row, "user_steamid", "player_steamid", "steamid")
    user_name = first_value(row, "user_name", "player_name", "name")
    attacker_id = first_value(row, "attacker_steamid", "killer_steamid")
    attacker_name = first_value(row, "attacker_name", "killer_name")
    assister_id = first_value(row, "assister_steamid")
    assister_name = first_value(row, "assister_name")

    event = base_player_event(event_name, row, tick_rate)

    if event_name in VICTIM_EVENTS:
        if same_steamid(user_id, target_steamid):
            event.update(
                {
                    "role": "victim",
                    "steamid": value_text(user_id),
                    "name": value_text(user_name),
                    "other_steamid": value_text(attacker_id),
                    "other_name": value_text(attacker_name),
                }
            )
            return event
        if same_steamid(attacker_id, target_steamid):
            event.update(
                {
                    "role": "attacker",
                    "steamid": value_text(attacker_id),
                    "name": value_text(attacker_name),
                    "other_steamid": value_text(user_id),
                    "other_name": value_text(user_name),
                }
            )
            return event

    if event_name in ASSISTER_EVENTS and same_steamid(assister_id, target_steamid):
        event.update(
            {
                "role": "assister",
                "steamid": value_text(assister_id),
                "name": value_text(assister_name),
                "other_steamid": value_text(user_id),
                "other_name": value_text(user_name),
            }
        )
        return event

    if same_steamid(user_id, target_steamid):
        event.update({"role": "actor", "steamid": value_text(user_id), "name": value_text(user_name)})
        return event

    return None


def is_global_event(event_name: str, row: Mapping[str, Any]) -> bool:
    if event_name.startswith(("round_", "cs_", "hltv_", "server_", "demo_")):
        return True
    if event_name in {"announce_phase_end", "bomb_exploded", "warmup_end", "switch_team"}:
        return True
    return not any(
        value_text(row.get(name))
        for name in (
            "user_steamid",
            "player_steamid",
            "steamid",
            "attacker_steamid",
            "assister_steamid",
        )
    )


def write_csv(path: Path, header: list[str], rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        for row in rows:
            writer.writerow([row.get(column, "") for column in header])


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(json_safe(payload), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_raw_events(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(json_safe(row), ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count


def extract_events(parser: Any, *, target_steamid: str, start_tick: int, end_tick: int, tick_rate: float) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[dict[str, str]], dict[str, Any]]:
    raw_events: list[dict[str, Any]] = []
    player_events: list[dict[str, str]] = []
    global_events: list[dict[str, str]] = []
    schema: dict[str, Any] = {}

    for event_name in sorted(parser.list_game_events()):
        try:
            rows = records_from_table(parser.parse_event(event_name))
        except Exception as exc:
            schema[event_name] = {"error": str(exc), "rows_in_window": 0, "columns": []}
            continue

        rows_in_window = []
        columns = set()
        for row in rows:
            tick = int_or_none(row.get("tick"))
            if tick is None or tick < start_tick or tick > end_tick:
                continue
            record = {"event": event_name, **dict(row)}
            rows_in_window.append(record)
            columns.update(record.keys())
            raw_events.append(record)

            player_event = classify_event_for_player(event_name, row, target_steamid, tick_rate=tick_rate)
            if player_event is not None:
                player_events.append(player_event)

            if is_global_event(event_name, row):
                global_events.append(
                    {
                        "tick": value_text(row.get("tick")),
                        "time_sec": event_time(row.get("tick"), tick_rate),
                        "event": event_name,
                        "site": value_text(first_value(row, "site", "bombsite")),
                        "x": value_text(first_value(row, "x", "origin_x")),
                        "y": value_text(first_value(row, "y", "origin_y")),
                        "z": value_text(first_value(row, "z", "origin_z")),
                        "details_json": json.dumps(json_safe(row), ensure_ascii=False, sort_keys=True),
                    }
                )

        schema[event_name] = {
            "columns": sorted(columns),
            "rows_in_window": len(rows_in_window),
        }

    raw_events.sort(key=lambda item: (int_or_none(item.get("tick")) or -1, str(item.get("event"))))
    player_events.sort(key=lambda item: (int(item["tick"] or 0), item["event"], item["role"]))
    global_events.sort(key=lambda item: (int(item["tick"] or 0), item["event"]))
    return raw_events, player_events, global_events, schema


def extract_actions(parser: Any, *, target_steamid: str, start_tick: int, end_tick: int, tick_rate: float) -> list[dict[str, str]]:
    tick_rows = parse_ticks(parser, requested_tick_props(), start_tick, end_tick)
    action_records = build_action_records(tick_rows, tick_rate=tick_rate, player_mode="all")
    return [row for row in action_records if row.get("steamid") == str(target_steamid)]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", type=Path)
    parser.add_argument("--steamid", required=True)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--start-tick", required=True, type=int)
    parser.add_argument("--end-tick", required=True, type=int)
    parser.add_argument("--tick-rate", type=float, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from demoparser2 import DemoParser

    parser = DemoParser(str(args.demo))
    header = parser.parse_header()
    tick_rate = tick_rate_from_header(header if isinstance(header, Mapping) else {}, args.tick_rate)

    actions = extract_actions(
        parser,
        target_steamid=args.steamid,
        start_tick=args.start_tick,
        end_tick=args.end_tick,
        tick_rate=tick_rate,
    )
    raw_events, player_events, global_events, schema = extract_events(
        parser,
        target_steamid=args.steamid,
        start_tick=args.start_tick,
        end_tick=args.end_tick,
        tick_rate=tick_rate,
    )

    write_csv(args.out_dir / "ticks.csv", ACTION_HEADER, actions)
    write_csv(args.out_dir / "player_events.csv", PLAYER_EVENT_HEADER, player_events)
    write_csv(args.out_dir / "global_events.csv", GLOBAL_EVENT_HEADER, global_events)
    raw_count = write_raw_events(args.out_dir / "raw_events.jsonl", raw_events)
    write_json(args.out_dir / "event_schema.json", schema)

    summary = {
        "demo": str(args.demo),
        "steamid": str(args.steamid),
        "start_tick": args.start_tick,
        "end_tick": args.end_tick,
        "tick_rate": tick_rate,
        "actions": len(actions),
        "raw_events": raw_count,
        "player_events": len(player_events),
        "global_events": len(global_events),
        "out_dir": str(args.out_dir),
    }
    write_json(args.out_dir / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
