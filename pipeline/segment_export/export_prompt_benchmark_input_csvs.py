#!/usr/bin/env python3
"""Export per-segment input-only CSVs aligned to prompt benchmark clips."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any, Iterable


DEFAULT_COLUMNS = [
    "delta_pitch",
    "delta_yaw",
    "FORWARD",
    "BACK",
    "LEFT",
    "RIGHT",
    "X",
    "Y",
    "Z",
    "speed_2d",
]

TIME_COLUMNS = ["segment_rel_sec", "video_rel_sec", "tick"]
KEY_COLUMNS = ["FORWARD", "BACK", "LEFT", "RIGHT"]
DEFAULT_WINDOW_SEC = 0.5
DEFAULT_VIEW_DELTA_EPS = 0.05


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_columns(value: str | None) -> list[str]:
    if not value:
        return list(DEFAULT_COLUMNS)
    columns = [column.strip() for column in value.split(",") if column.strip()]
    if not columns:
        raise ValueError("--columns must include at least one column")
    return columns


def _require_columns(fieldnames: Iterable[str] | None, required: Iterable[str]) -> None:
    available = set(fieldnames or [])
    missing = [column for column in required if column not in available]
    if missing:
        raise ValueError(f"missing required ticks.csv columns: {', '.join(missing)}")


def read_ticks_csv(path: Path, columns: list[str]) -> tuple[list[dict[str, str]], float]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        _require_columns(reader.fieldnames, ["time_sec", "tick", *columns])
        rows = list(reader)
    if not rows:
        raise ValueError(f"{path} has no rows")
    zero_time = float(rows[0]["time_sec"])
    return rows, zero_time


def _format_sec(value: float) -> str:
    return f"{value:.4f}"


def _output_value(row: dict[str, str], column: str) -> str:
    value = row[column]
    return "0" if value == "" else value


def _float_value(row: dict[str, str], column: str) -> float:
    value = _output_value(row, column)
    return float(value)


def _round_float(value: float) -> float:
    return round(value, 4)


def _threshold_delta(value: float, eps: float) -> float:
    return 0.0 if abs(value) < eps else value


def rows_for_segment(
    rows: list[dict[str, str]],
    *,
    zero_time: float,
    start_sec: float,
    end_sec: float,
) -> list[tuple[dict[str, str], float]]:
    selected: list[tuple[dict[str, str], float]] = []
    for row in rows:
        video_rel_sec = float(row["time_sec"]) - zero_time
        if start_sec <= video_rel_sec < end_sec:
            selected.append((row, video_rel_sec))
    return selected


def write_segment_csv(
    *,
    path: Path,
    selected_rows: list[tuple[dict[str, str], float]],
    segment_start_sec: float,
    columns: list[str],
) -> None:
    fieldnames = [*TIME_COLUMNS, *columns]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row, video_rel_sec in selected_rows:
            writer.writerow(
                {
                    "segment_rel_sec": _format_sec(video_rel_sec - segment_start_sec),
                    "video_rel_sec": _format_sec(video_rel_sec),
                    "tick": row["tick"],
                    **{column: _output_value(row, column) for column in columns},
                }
            )


def build_windows(
    *,
    selected_rows: list[tuple[dict[str, str], float]],
    segment_start_sec: float,
    segment_end_sec: float,
    segment_index: int,
    window_sec: float,
    columns: list[str],
    view_delta_eps: float = DEFAULT_VIEW_DELTA_EPS,
) -> dict[str, Any]:
    if window_sec <= 0:
        raise ValueError("window_sec must be positive")
    if view_delta_eps < 0:
        raise ValueError("view_delta_eps must be non-negative")
    windows: list[dict[str, Any]] = []
    duration = max(0.0, segment_end_sec - segment_start_sec)
    start = 0.0
    key_columns = [column for column in KEY_COLUMNS if column in columns]
    while start < duration - 1e-9:
        end = min(duration, start + window_sec)
        bucket = [
            (row, video_rel_sec)
            for row, video_rel_sec in selected_rows
            if start <= video_rel_sec - segment_start_sec < end
        ]
        if bucket:
            row_count = len(bucket)
            keys = {
                column: _round_float(sum(_float_value(row, column) for row, _ in bucket) / row_count)
                for column in key_columns
            }
            delta_yaw_values = [
                _threshold_delta(_float_value(row, "delta_yaw"), view_delta_eps)
                for row, _ in bucket
                if "delta_yaw" in columns
            ]
            delta_pitch_values = [
                _threshold_delta(_float_value(row, "delta_pitch"), view_delta_eps)
                for row, _ in bucket
                if "delta_pitch" in columns
            ]
            view = {
                "sumDeltaYaw": _round_float(sum(delta_yaw_values)),
                "sumDeltaPitch": _round_float(sum(delta_pitch_values)),
                "absDeltaYaw": _round_float(sum(abs(value) for value in delta_yaw_values)),
                "absDeltaPitch": _round_float(sum(abs(value) for value in delta_pitch_values)),
            }
            windows.append(
                {
                    "startSec": _round_float(start),
                    "endSec": _round_float(end),
                    "rowCount": row_count,
                    "keys": keys,
                    "view": view,
                    "startTick": bucket[0][0]["tick"],
                    "endTick": bucket[-1][0]["tick"],
                }
            )
        start = end
    return {
        "segmentIndex": segment_index,
        "startSec": _round_float(segment_start_sec),
        "endSec": _round_float(segment_end_sec),
        "durationSec": _round_float(duration),
        "windowSec": window_sec,
        "viewDeltaEps": view_delta_eps,
        "columns": columns,
        "windows": windows,
    }


def export_input_csvs(
    *,
    manifest_path: Path,
    ticks_csv: Path,
    output_dir: Path | None = None,
    columns: list[str] | None = None,
    window_sec: float | None = None,
    view_delta_eps: float = DEFAULT_VIEW_DELTA_EPS,
) -> dict[str, Any]:
    manifest_path = manifest_path.resolve()
    ticks_csv = ticks_csv.resolve()
    output_dir = (output_dir or (manifest_path.parent / "input_only_segments")).resolve()
    columns = list(columns or DEFAULT_COLUMNS)

    manifest = read_json(manifest_path)
    rows, zero_time = read_ticks_csv(ticks_csv, columns)
    output_dir.mkdir(parents=True, exist_ok=True)

    segment_records: list[dict[str, Any]] = []
    for segment in manifest.get("segments", []):
        index = int(segment["index"])
        start_sec = float(segment["startSec"])
        end_sec = float(segment["endSec"])
        selected = rows_for_segment(rows, zero_time=zero_time, start_sec=start_sec, end_sec=end_sec)
        output_path = output_dir / f"segment_{index:04d}.csv"
        write_segment_csv(path=output_path, selected_rows=selected, segment_start_sec=start_sec, columns=columns)
        windows_json_path = None
        if window_sec is not None:
            windows = build_windows(
                selected_rows=selected,
                segment_start_sec=start_sec,
                segment_end_sec=end_sec,
                segment_index=index,
                window_sec=window_sec,
                columns=columns,
                view_delta_eps=view_delta_eps,
            )
            windows_output_path = output_dir / f"segment_{index:04d}.windows.json"
            windows_output_path.write_text(json.dumps(windows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            windows_json_path = str(windows_output_path.relative_to(output_dir))
        segment_records.append(
            {
                "index": index,
                "startSec": start_sec,
                "endSec": end_sec,
                "rowCount": len(selected),
                "csvPath": str(output_path.relative_to(output_dir)),
                "windowsJsonPath": windows_json_path,
                "clipPath": segment.get("clipPath"),
                "startTick": selected[0][0]["tick"] if selected else None,
                "endTick": selected[-1][0]["tick"] if selected else None,
            }
        )

    summary = {
        "manifest": str(manifest_path),
        "ticksCsv": str(ticks_csv),
        "outputDir": str(output_dir),
        "zeroTimeSec": zero_time,
        "columns": columns,
        "windowSec": window_sec,
        "viewDeltaEps": view_delta_eps,
        "segmentCount": len(segment_records),
        "segments": segment_records,
    }
    (output_dir / "input_csv_manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--ticks-csv", type=Path)
    parser.add_argument("--actions-csv", type=Path, help="Legacy alias for --ticks-csv.")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument(
        "--columns",
        help="Comma-separated source columns to include after segment_rel_sec, video_rel_sec, tick.",
    )
    parser.add_argument(
        "--window-sec",
        type=float,
        default=DEFAULT_WINDOW_SEC,
        help=f"Also write segment_XXXX.windows.json using this window size. Defaults to {DEFAULT_WINDOW_SEC}.",
    )
    parser.add_argument(
        "--view-delta-eps",
        type=float,
        default=DEFAULT_VIEW_DELTA_EPS,
        help=f"Ignore per-tick abs(delta_yaw/delta_pitch) values below this threshold. Defaults to {DEFAULT_VIEW_DELTA_EPS}.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ticks_csv = args.ticks_csv or args.actions_csv
    if ticks_csv is None:
        raise SystemExit("--ticks-csv is required")
    summary = export_input_csvs(
        manifest_path=args.manifest,
        ticks_csv=ticks_csv,
        output_dir=args.output_dir,
        columns=parse_columns(args.columns),
        window_sec=args.window_sec,
        view_delta_eps=args.view_delta_eps,
    )
    print(json.dumps({"outputDir": summary["outputDir"], "segmentCount": summary["segmentCount"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
