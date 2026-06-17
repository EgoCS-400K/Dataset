#!/usr/bin/env python3
"""Export structured movement/view events from per-segment input CSVs."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


MOVEMENT_KEYS = ["FORWARD", "BACK", "LEFT", "RIGHT"]
HORIZONTAL_KEYS = ["FORWARD", "BACK", "LEFT", "RIGHT"]


@dataclass(frozen=True)
class EventSettings:
    min_movement_sec: float = 0.3
    min_move_distance: float = 1.0
    min_move_speed_2d: float = 5.0
    min_vlm_adjustment_distance: float = 16.0
    min_vlm_directional_distance: float = 40.0
    min_action_sec: float = 0.08
    view_bin_sec: float = 0.1
    active_abs_delta: float = 5.0
    min_event_abs_delta: float = 30.0
    min_directional_net_delta: float = 30.0
    directional_ratio: float = 0.65
    jitter_turn_count: int = 3
    tick_sign_eps: float = 0.05
    slow_deg_per_sec: float = 15.0
    fast_deg_per_sec: float = 60.0


def _float_value(row: dict[str, str], column: str) -> float:
    value = row.get(column, "")
    return 0.0 if value == "" or value is None else float(value)


def _round_float(value: float) -> float:
    return round(value, 4)


def _sign(value: float, eps: float = 0.0) -> int:
    if value > eps:
        return 1
    if value < -eps:
        return -1
    return 0


def _event_end_sec(rows: list[dict[str, str]]) -> float:
    if not rows:
        return 0.0
    times = [_float_value(row, "segment_rel_sec") for row in rows]
    if len(times) < 2:
        return times[-1]
    deltas = [b - a for a, b in zip(times, times[1:]) if b > a]
    tick_sec = statistics.median(deltas) if deltas else 0.0
    return times[-1] + tick_sec


def _speed_label(abs_delta: float, duration_sec: float, settings: EventSettings) -> str:
    if duration_sec <= 0:
        return "fast"
    degrees_per_sec = abs_delta / duration_sec
    if degrees_per_sec < settings.slow_deg_per_sec:
        return "slow"
    if degrees_per_sec < settings.fast_deg_per_sec:
        return "medium"
    return "fast"


def read_segment_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _movement_state(row: dict[str, str]) -> list[str]:
    active = [key for key in HORIZONTAL_KEYS if _float_value(row, key) >= 0.5]
    return active or ["STILL"]


def _movement_run_has_position_columns(rows: list[dict[str, str]]) -> bool:
    if not rows:
        return False
    return all(column in rows[0] for column in ("X", "Y", "speed_2d"))


def _movement_run_stats(rows: list[dict[str, str]], start_index: int, end_index: int) -> dict[str, float]:
    run_rows = rows[start_index : end_index + 1]
    if not run_rows or not _movement_run_has_position_columns(rows):
        return {"distance2d": 0.0, "meanSpeed2d": 0.0}
    first = run_rows[0]
    last = run_rows[-1]
    dx = _float_value(last, "X") - _float_value(first, "X")
    dy = _float_value(last, "Y") - _float_value(first, "Y")
    speeds = [_float_value(row, "speed_2d") for row in run_rows]
    return {
        "distance2d": math.hypot(dx, dy),
        "meanSpeed2d": sum(speeds) / len(speeds) if speeds else 0.0,
    }


def _effective_movement_state(rows: list[dict[str, str]], start_index: int, end_index: int, keys: list[str], settings: EventSettings) -> list[str]:
    if keys == ["STILL"] or not _movement_run_has_position_columns(rows):
        return keys
    stats = _movement_run_stats(rows, start_index, end_index)
    if stats["distance2d"] < settings.min_move_distance and stats["meanSpeed2d"] < settings.min_move_speed_2d:
        return ["STILL"]
    return keys


def _movement_vlm_label(keys: list[str]) -> str:
    table = {
        ("FORWARD",): "moves forward",
        ("BACK",): "moves backward",
        ("LEFT",): "strafes left",
        ("RIGHT",): "strafes right",
        ("FORWARD", "LEFT"): "moves forward-left",
        ("FORWARD", "RIGHT"): "moves forward-right",
        ("BACK", "LEFT"): "backs left",
        ("BACK", "RIGHT"): "backs right",
        ("STILL",): "holds still",
    }
    return table.get(tuple(keys), "moves " + "-".join(key.lower() for key in keys))


def _movement_vlm_prior(keys: list[str], *, distance2d: float, has_position_stats: bool, settings: EventSettings) -> dict[str, str]:
    if keys == ["STILL"]:
        return {"kind": "stationary", "label": "holds still", "reason": "stationary"}
    if not has_position_stats:
        return {"kind": "directional", "label": _movement_vlm_label(keys), "reason": "no_position_stats"}
    if distance2d < settings.min_vlm_adjustment_distance:
        return {"kind": "none", "label": "", "reason": "low_displacement"}
    if distance2d < settings.min_vlm_directional_distance:
        return {
            "kind": "slight_adjustment",
            "label": "makes a small position adjustment",
            "reason": "moderate_displacement",
        }
    return {"kind": "directional", "label": _movement_vlm_label(keys), "reason": "clear_displacement"}


def build_movement_events(rows: list[dict[str, str]], settings: EventSettings) -> list[dict[str, Any]]:
    if not rows:
        return []
    final_end = _event_end_sec(rows)
    raw_runs: list[dict[str, Any]] = []
    start_index = 0
    current = _movement_state(rows[0])

    def run_end_sec(end_index: int) -> float:
        next_index = min(end_index + 1, len(rows) - 1)
        return _float_value(rows[next_index], "segment_rel_sec") if end_index + 1 < len(rows) else final_end

    def append_run(end_index: int) -> None:
        start_sec = _float_value(rows[start_index], "segment_rel_sec")
        raw_runs.append(
            {
                "startIndex": start_index,
                "endIndex": end_index,
                "startSec": _round_float(start_sec),
                "endSec": _round_float(run_end_sec(end_index)),
                "keys": _effective_movement_state(rows, start_index, end_index, current, settings),
                "rawKeys": current,
                **_movement_run_stats(rows, start_index, end_index),
            }
        )

    for index, row in enumerate(rows[1:], start=1):
        state = _movement_state(row)
        if state != current:
            append_run(index - 1)
            start_index = index
            current = state
    append_run(len(rows) - 1)

    runs = _merge_short_movement_runs(raw_runs, settings.min_movement_sec)
    events: list[dict[str, Any]] = []
    has_position_stats = _movement_run_has_position_columns(rows)
    for run in runs:
        distance2d = float(run.get("distance2d", 0.0))
        keys = run["keys"]
        events.append(
            {
                "startSec": _round_float(run["startSec"]),
                "endSec": _round_float(run["endSec"]),
                "type": "movement",
                "keys": keys,
                "rawKeys": run.get("rawKeys", keys),
                "distance2d": _round_float(distance2d),
                "meanSpeed2d": _round_float(run.get("meanSpeed2d", 0.0)),
                "vlmPrior": _movement_vlm_prior(
                    keys,
                    distance2d=distance2d,
                    has_position_stats=has_position_stats,
                    settings=settings,
                ),
                "startTick": rows[run["startIndex"]].get("tick"),
                "endTick": rows[run["endIndex"]].get("tick"),
            }
        )
    return events


def _run_duration(run: dict[str, Any]) -> float:
    return float(run["endSec"]) - float(run["startSec"])


def _merge_adjacent_same_movement_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for run in runs:
        if merged and merged[-1]["keys"] == run["keys"]:
            merged[-1]["endIndex"] = run["endIndex"]
            merged[-1]["endSec"] = run["endSec"]
            merged[-1]["distance2d"] = max(float(merged[-1].get("distance2d", 0.0)), float(run.get("distance2d", 0.0)))
            merged[-1]["meanSpeed2d"] = max(float(merged[-1].get("meanSpeed2d", 0.0)), float(run.get("meanSpeed2d", 0.0)))
        else:
            merged.append(dict(run))
    return merged


def _merge_short_movement_runs(runs: list[dict[str, Any]], min_sec: float) -> list[dict[str, Any]]:
    runs = _merge_adjacent_same_movement_runs(runs)
    index = 0
    while index < len(runs):
        run = runs[index]
        if _run_duration(run) >= min_sec or len(runs) == 1:
            index += 1
            continue

        previous_run = runs[index - 1] if index > 0 else None
        next_run = runs[index + 1] if index + 1 < len(runs) else None
        if previous_run and next_run and previous_run["keys"] == next_run["keys"]:
            previous_run["endIndex"] = next_run["endIndex"]
            previous_run["endSec"] = next_run["endSec"]
            previous_run["distance2d"] = max(float(previous_run.get("distance2d", 0.0)), float(run.get("distance2d", 0.0)), float(next_run.get("distance2d", 0.0)))
            previous_run["meanSpeed2d"] = max(float(previous_run.get("meanSpeed2d", 0.0)), float(run.get("meanSpeed2d", 0.0)), float(next_run.get("meanSpeed2d", 0.0)))
            del runs[index : index + 2]
            runs = _merge_adjacent_same_movement_runs(runs)
            index = max(0, index - 1)
            continue

        if previous_run is None and next_run is not None:
            next_run["startIndex"] = run["startIndex"]
            next_run["startSec"] = run["startSec"]
            next_run["distance2d"] = max(float(next_run.get("distance2d", 0.0)), float(run.get("distance2d", 0.0)))
            next_run["meanSpeed2d"] = max(float(next_run.get("meanSpeed2d", 0.0)), float(run.get("meanSpeed2d", 0.0)))
            del runs[index]
            continue
        if next_run is None and previous_run is not None:
            previous_run["endIndex"] = run["endIndex"]
            previous_run["endSec"] = run["endSec"]
            previous_run["distance2d"] = max(float(previous_run.get("distance2d", 0.0)), float(run.get("distance2d", 0.0)))
            previous_run["meanSpeed2d"] = max(float(previous_run.get("meanSpeed2d", 0.0)), float(run.get("meanSpeed2d", 0.0)))
            del runs[index]
            index = max(0, index - 1)
            continue

        if previous_run and next_run:
            target = previous_run if _run_duration(previous_run) >= _run_duration(next_run) else next_run
            if target is previous_run:
                previous_run["endIndex"] = run["endIndex"]
                previous_run["endSec"] = run["endSec"]
                previous_run["distance2d"] = max(float(previous_run.get("distance2d", 0.0)), float(run.get("distance2d", 0.0)))
                previous_run["meanSpeed2d"] = max(float(previous_run.get("meanSpeed2d", 0.0)), float(run.get("meanSpeed2d", 0.0)))
            else:
                next_run["startIndex"] = run["startIndex"]
                next_run["startSec"] = run["startSec"]
                next_run["distance2d"] = max(float(next_run.get("distance2d", 0.0)), float(run.get("distance2d", 0.0)))
                next_run["meanSpeed2d"] = max(float(next_run.get("meanSpeed2d", 0.0)), float(run.get("meanSpeed2d", 0.0)))
            del runs[index]
            runs = _merge_adjacent_same_movement_runs(runs)
            index = max(0, index - 1)
            continue
    return runs


def _binary_state_events(
    rows: list[dict[str, str]],
    *,
    column: str,
    event_type: str,
    active_name: str,
    settings: EventSettings,
) -> list[dict[str, Any]]:
    if not rows or column not in rows[0]:
        return []
    events: list[dict[str, Any]] = []
    final_end = _event_end_sec(rows)
    start_index: int | None = None
    for index, row in enumerate(rows):
        active = _float_value(row, column) >= 0.5
        if active and start_index is None:
            start_index = index
        elif not active and start_index is not None:
            end_index = index - 1
            start_sec = _float_value(rows[start_index], "segment_rel_sec")
            end_sec = _float_value(rows[index], "segment_rel_sec")
            if end_sec - start_sec >= settings.min_action_sec:
                events.append(
                    {
                        "startSec": _round_float(start_sec),
                        "endSec": _round_float(end_sec),
                        "type": event_type,
                        "state": active_name,
                        "startTick": rows[start_index].get("tick"),
                        "endTick": rows[end_index].get("tick"),
                    }
                )
            start_index = None
    if start_index is not None:
        start_sec = _float_value(rows[start_index], "segment_rel_sec")
        end_sec = final_end
        if end_sec - start_sec >= settings.min_action_sec:
            events.append(
                {
                    "startSec": _round_float(start_sec),
                    "endSec": _round_float(end_sec),
                    "type": event_type,
                    "state": active_name,
                    "startTick": rows[start_index].get("tick"),
                    "endTick": rows[-1].get("tick"),
                }
            )
    return events


def build_action_events(rows: list[dict[str, str]], settings: EventSettings) -> list[dict[str, Any]]:
    return []


def _axis_bins(
    rows: list[dict[str, str]],
    *,
    column: str,
    duration_sec: float,
    settings: EventSettings,
) -> list[dict[str, Any]]:
    bin_count = max(1, math.ceil(duration_sec / settings.view_bin_sec))
    bins: list[dict[str, Any]] = []
    for index in range(bin_count):
        start_sec = index * settings.view_bin_sec
        end_sec = min(duration_sec, (index + 1) * settings.view_bin_sec)
        values = [
            _float_value(row, column)
            for row in rows
            if start_sec <= _float_value(row, "segment_rel_sec") < end_sec
        ]
        net_delta = sum(values)
        abs_delta = sum(abs(value) for value in values)
        peak_tick_delta = max([abs(value) for value in values] or [0.0])
        bins.append(
            {
                "startSec": start_sec,
                "endSec": end_sec,
                "netDelta": net_delta,
                "absDelta": abs_delta,
                "peakTickDelta": peak_tick_delta,
                "active": abs_delta >= settings.active_abs_delta,
                "sign": _sign(net_delta, settings.tick_sign_eps),
            }
        )
    return bins


def _count_turns(signs: list[int]) -> int:
    nonzero = [sign for sign in signs if sign != 0]
    return sum(1 for previous, current in zip(nonzero, nonzero[1:]) if previous != current)


def _make_directional_event(
    *,
    axis: str,
    bins: list[dict[str, Any]],
    positive_direction: str,
    negative_direction: str,
    settings: EventSettings,
) -> dict[str, Any] | None:
    net_delta = sum(bin_item["netDelta"] for bin_item in bins)
    abs_delta = sum(bin_item["absDelta"] for bin_item in bins)
    if abs_delta < settings.min_event_abs_delta or abs(net_delta) < settings.min_directional_net_delta:
        return None
    duration_sec = bins[-1]["endSec"] - bins[0]["startSec"]
    return {
        "startSec": _round_float(bins[0]["startSec"]),
        "endSec": _round_float(bins[-1]["endSec"]),
        "type": "directional",
        "axis": axis,
        "direction": positive_direction if net_delta > 0 else negative_direction,
        "netDelta": _round_float(net_delta),
        "absDelta": _round_float(abs_delta),
        "peakTickDelta": _round_float(max(bin_item["peakTickDelta"] for bin_item in bins)),
        "speed": _speed_label(abs_delta, duration_sec, settings),
    }


def _split_sign_runs(bins: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    runs: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_sign = 0
    for bin_item in bins:
        sign = bin_item["sign"]
        if sign == 0:
            continue
        if not current or sign == current_sign:
            current.append(bin_item)
            current_sign = sign
        else:
            runs.append(current)
            current = [bin_item]
            current_sign = sign
    if current:
        runs.append(current)
    return runs


def _make_jitter_event(
    *,
    axis: str,
    bins: list[dict[str, Any]],
    settings: EventSettings,
) -> dict[str, Any] | None:
    abs_delta = sum(bin_item["absDelta"] for bin_item in bins)
    if abs_delta < settings.min_event_abs_delta:
        return None
    net_delta = sum(bin_item["netDelta"] for bin_item in bins)
    duration_sec = bins[-1]["endSec"] - bins[0]["startSec"]
    return {
        "startSec": _round_float(bins[0]["startSec"]),
        "endSec": _round_float(bins[-1]["endSec"]),
        "type": "jitter",
        "axis": axis,
        "netDelta": _round_float(net_delta),
        "absDelta": _round_float(abs_delta),
        "turnCount": _count_turns([bin_item["sign"] for bin_item in bins]),
        "peakTickDelta": _round_float(max(bin_item["peakTickDelta"] for bin_item in bins)),
        "speed": _speed_label(abs_delta, duration_sec, settings),
    }


def build_axis_view_events(
    rows: list[dict[str, str]],
    *,
    axis: str,
    column: str,
    positive_direction: str,
    negative_direction: str,
    duration_sec: float,
    settings: EventSettings,
) -> list[dict[str, Any]]:
    bins = _axis_bins(rows, column=column, duration_sec=duration_sec, settings=settings)
    active_regions: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for bin_item in bins:
        if bin_item["active"] and bin_item["sign"] != 0:
            current.append(bin_item)
        elif current:
            active_regions.append(current)
            current = []
    if current:
        active_regions.append(current)

    events: list[dict[str, Any]] = []
    for region in active_regions:
        net_delta = sum(bin_item["netDelta"] for bin_item in region)
        abs_delta = sum(bin_item["absDelta"] for bin_item in region)
        if abs_delta < settings.min_event_abs_delta:
            continue
        ratio = abs(net_delta) / abs_delta if abs_delta else 0.0
        turns = _count_turns([bin_item["sign"] for bin_item in region])

        if ratio >= settings.directional_ratio:
            event = _make_directional_event(
                axis=axis,
                bins=region,
                positive_direction=positive_direction,
                negative_direction=negative_direction,
                settings=settings,
            )
            if event:
                event["directionalRatio"] = _round_float(ratio)
                event["turnCount"] = turns
                events.append(event)
            continue

        if turns >= settings.jitter_turn_count:
            event = _make_jitter_event(axis=axis, bins=region, settings=settings)
            if event:
                event["directionalRatio"] = _round_float(ratio)
                events.append(event)
            continue

        for run in _split_sign_runs(region):
            event = _make_directional_event(
                axis=axis,
                bins=run,
                positive_direction=positive_direction,
                negative_direction=negative_direction,
                settings=settings,
            )
            if event:
                event["type"] = "reversal_part" if len(_split_sign_runs(region)) > 1 else event["type"]
                event["directionalRatio"] = _round_float(abs(event["netDelta"]) / event["absDelta"]) if event["absDelta"] else 0.0
                event["turnCount"] = 0
                events.append(event)
    return events


def build_view_events(rows: list[dict[str, str]], settings: EventSettings) -> list[dict[str, Any]]:
    duration_sec = _event_end_sec(rows)
    events = [
        *build_axis_view_events(
            rows,
            axis="yaw",
            column="delta_yaw",
            positive_direction="left",
            negative_direction="right",
            duration_sec=duration_sec,
            settings=settings,
        ),
        *build_axis_view_events(
            rows,
            axis="pitch",
            column="delta_pitch",
            positive_direction="down",
            negative_direction="up",
            duration_sec=duration_sec,
            settings=settings,
        ),
    ]
    return sorted(events, key=lambda event: (event["startSec"], event["axis"]))


def build_segment_events(segment_csv: Path, *, segment_index: int, settings: EventSettings) -> dict[str, Any]:
    rows = read_segment_csv(segment_csv)
    duration_sec = _event_end_sec(rows)
    return {
        "segmentIndex": segment_index,
        "csvPath": segment_csv.name,
        "durationSec": _round_float(duration_sec),
        "tickCount": len(rows),
        "settings": asdict(settings),
        "movementEvents": build_movement_events(rows, settings),
        "actionEvents": build_action_events(rows, settings),
        "viewEvents": build_view_events(rows, settings),
    }


def export_action_events(input_dir: Path, *, settings: EventSettings) -> dict[str, Any]:
    input_dir = input_dir.resolve()
    output_records: list[dict[str, Any]] = []
    for csv_path in sorted(input_dir.glob("segment_*.csv")):
        stem = csv_path.stem
        try:
            segment_index = int(stem.split("_", 1)[1])
        except (IndexError, ValueError):
            continue
        payload = build_segment_events(csv_path, segment_index=segment_index, settings=settings)
        output_path = input_dir / f"segment_{segment_index:04d}.events.json"
        output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        output_records.append(
            {
                "index": segment_index,
                "csvPath": csv_path.name,
                "eventsJsonPath": output_path.name,
                "movementEventCount": len(payload["movementEvents"]),
                "actionEventCount": len(payload["actionEvents"]),
                "viewEventCount": len(payload["viewEvents"]),
            }
        )

    summary = {
        "inputDir": str(input_dir),
        "settings": asdict(settings),
        "segmentCount": len(output_records),
        "segments": output_records,
    }
    manifest_path = input_dir / "action_events_manifest.json"
    manifest_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--min-movement-sec", type=float, default=EventSettings.min_movement_sec)
    parser.add_argument("--min-vlm-adjustment-distance", type=float, default=EventSettings.min_vlm_adjustment_distance)
    parser.add_argument("--min-vlm-directional-distance", type=float, default=EventSettings.min_vlm_directional_distance)
    parser.add_argument("--min-action-sec", type=float, default=EventSettings.min_action_sec)
    parser.add_argument("--view-bin-sec", type=float, default=EventSettings.view_bin_sec)
    parser.add_argument("--active-abs-delta", type=float, default=EventSettings.active_abs_delta)
    parser.add_argument("--min-event-abs-delta", type=float, default=EventSettings.min_event_abs_delta)
    parser.add_argument("--min-directional-net-delta", type=float, default=EventSettings.min_directional_net_delta)
    parser.add_argument("--directional-ratio", type=float, default=EventSettings.directional_ratio)
    parser.add_argument("--jitter-turn-count", type=int, default=EventSettings.jitter_turn_count)
    parser.add_argument("--tick-sign-eps", type=float, default=EventSettings.tick_sign_eps)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = EventSettings(
        min_movement_sec=args.min_movement_sec,
        min_vlm_adjustment_distance=args.min_vlm_adjustment_distance,
        min_vlm_directional_distance=args.min_vlm_directional_distance,
        min_action_sec=args.min_action_sec,
        view_bin_sec=args.view_bin_sec,
        active_abs_delta=args.active_abs_delta,
        min_event_abs_delta=args.min_event_abs_delta,
        min_directional_net_delta=args.min_directional_net_delta,
        directional_ratio=args.directional_ratio,
        jitter_turn_count=args.jitter_turn_count,
        tick_sign_eps=args.tick_sign_eps,
    )
    summary = export_action_events(args.input_dir, settings=settings)
    print(json.dumps({"outputDir": summary["inputDir"], "segmentCount": summary["segmentCount"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
