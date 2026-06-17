#!/usr/bin/env python3
"""Export CS2 segment clips and metadata for prompt inference benchmarks."""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_SOURCE_DIR = Path(
    "data/viewer_assets/round_player_viewer/"
    "players/76561198360682773_bnox"
)
DEFAULT_OUTPUT_DIR = Path(
    "data/exports/segment_clips/"
    "round-10-sequence-11_bnox_min2p5_base4_max6"
)


@dataclass(frozen=True)
class ExportSettings:
    min_sec: float = 2.5
    base_sec: float = 4.0
    max_sec: float = 6.0
    pre_context_sec: float = 0.5
    mode: str = "balanced"


DEFAULT_SYSTEM_PROMPT = (
    "You are a precise CS2 first-person gameplay segment captioning model. "
    "Return strict JSON only with a detailed long_prompt. Use DEM metadata as "
    "the action source of truth and use the video to enrich visible motion, "
    "camera movement, weapon/object appearance, and temporal ordering."
)

LOCAL_LABEL_INSTRUCTION = """Generate strict JSON with:
{
  "long_prompt": "A detailed CS2 first-person gameplay caption describing the visible action sequence, weapon or object, movement, camera motion, animation continuity, interruptions if any, and any uncertainty.",
  "confidence": "high|medium|low",
  "flags": ["multi_action"|"ambiguous"|"interrupted"|"low_visual_evidence"]
}
Use DEM metadata as the action source of truth. Use video to make the caption more visually specific and temporally detailed.
Do not invent enemies, kills, damage, map callouts, or tactical intent unless explicit in metadata/video.
Do not include raw frame numbers or ticks in the prompt.
Return only the JSON object."""


def load_space_server_module(source_dir: Path):
    """Load the existing Space server helpers beside a generated player page."""

    bundle_root = Path(__file__).resolve().parents[2]
    serve_path = bundle_root / "viewer" / "hf_space" / "serve.py"
    if not serve_path.is_file():
        raise FileNotFoundError(f"serve.py not found at {serve_path}")
    spec = importlib.util.spec_from_file_location("sequence11_space_server_for_export", serve_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {serve_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def export_segments(
    *,
    source_dir: Path,
    output_dir: Path,
    settings: ExportSettings,
    ffmpeg: str = "ffmpeg",
    overwrite: bool = False,
    skip_clips: bool = False,
) -> dict[str, Any]:
    source_dir = source_dir.resolve()
    output_dir = output_dir.resolve()
    source_path = source_dir / "segment_source.json"
    if not source_path.is_file():
        source_path = source_dir / "action_model.json"
    video_path = source_dir / "video.mp4"
    if not source_path.is_file():
        raise FileNotFoundError(f"missing segment_source.json or action_model.json in {source_dir}")
    if not video_path.is_file():
        raise FileNotFoundError(f"missing {video_path}")
    if output_dir.exists():
        if not overwrite:
            raise FileExistsError(f"{output_dir} exists; pass --overwrite")
        shutil.rmtree(output_dir)

    output_dir.mkdir(parents=True)
    clips_dir = output_dir / "clips"
    metadata_dir = output_dir / "metadata"
    clips_dir.mkdir()
    metadata_dir.mkdir()

    server = load_space_server_module(source_dir)
    source = read_json(source_path)
    segmentation = server.compute_resegmentation_payload(
        source,
        min_sec=settings.min_sec,
        base_sec=settings.base_sec,
        max_sec=settings.max_sec,
        pre_context_sec=settings.pre_context_sec,
        mode=settings.mode,
    )

    manifest_segments: list[dict[str, Any]] = []
    request_lines: list[str] = []
    for segment in segmentation["segments"]:
        index = int(segment["index"]) + 1
        stem = f"segment_{index:04d}"
        clip_path = clips_dir / f"{stem}.mp4"
        metadata_path = metadata_dir / f"{stem}.json"
        request_payload = server.build_label_request_payload(source, segment)
        request_payload["instruction"] = LOCAL_LABEL_INSTRUCTION
        metadata = {
            "sample": source_dir.name,
            "sourceDir": str(source_dir),
            "sourceVideo": str(video_path),
            "clipPath": str(clip_path.relative_to(output_dir)),
            "metadataPath": str(metadata_path.relative_to(output_dir)),
            "segmentationSettings": segmentation["settings"],
            "segment": segment,
            "requestPayload": request_payload,
        }
        write_json(metadata_path, metadata)
        if not skip_clips:
            write_segment_clip(
                video_path=video_path,
                output_path=clip_path,
                start_sec=float(segment["startSec"]),
                duration_sec=float(segment["durationSec"]),
                ffmpeg=ffmpeg,
            )
        manifest_entry = {
            "index": index,
            "clipPath": str(clip_path.relative_to(output_dir)),
            "metadataPath": str(metadata_path.relative_to(output_dir)),
            "startSec": segment["startSec"],
            "endSec": segment["endSec"],
            "durationSec": segment["durationSec"],
            "actionIds": segment.get("actionIds", []),
        }
        manifest_segments.append(manifest_entry)
        request_lines.append(json.dumps(metadata, ensure_ascii=False, separators=(",", ":")))

    (output_dir / "requests.jsonl").write_text("\n".join(request_lines) + "\n", encoding="utf-8")
    (output_dir / "system_prompt.txt").write_text(DEFAULT_SYSTEM_PROMPT + "\n", encoding="utf-8")
    write_model_candidates(output_dir / "model_candidates.json")
    manifest = {
        "sourceDir": str(source_dir),
        "sourceVideo": str(video_path),
        "sourceJson": str(source_path),
        "segmentsDir": "clips",
        "metadataDir": "metadata",
        "requestsJsonl": "requests.jsonl",
        "systemPrompt": "system_prompt.txt",
        "modelCandidates": "model_candidates.json",
        "segmentCount": len(manifest_segments),
        "segmentationSettings": segmentation["settings"],
        "gaps": segmentation.get("gaps", []),
        "diagnostics": segmentation.get("diagnostics", []),
        "segments": manifest_segments,
    }
    write_json(output_dir / "manifest.json", manifest)
    write_readme(output_dir / "README.md", manifest)
    return manifest


def write_segment_clip(*, video_path: Path, output_path: Path, start_sec: float, duration_sec: float, ffmpeg: str) -> None:
    command = [
        ffmpeg,
        "-y",
        "-loglevel",
        "error",
        "-ss",
        f"{start_sec:.4f}",
        "-i",
        str(video_path),
        "-t",
        f"{max(0.1, duration_sec):.4f}",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def write_model_candidates(path: Path) -> None:
    candidates = [
        {
            "name": "qwen3.5-397b-a17b",
            "tier": "strong",
            "reason": "Current Space default; use as quality baseline.",
        },
        {
            "name": "qwen-vl-max",
            "tier": "strong",
            "reason": "Large Qwen vision-language baseline if available in Yunwu.",
        },
        {
            "name": "qwen-vl-plus",
            "tier": "middle",
            "reason": "Likely cheaper/faster Qwen VLM baseline if available in Yunwu.",
        },
        {
            "name": "qwen2.5-vl-72b-instruct",
            "tier": "middle",
            "reason": "Open-weight VLM candidate for quality/speed comparison.",
        },
        {
            "name": "qwen2.5-vl-32b-instruct",
            "tier": "fast",
            "reason": "Smaller open-weight VLM candidate for latency testing.",
        },
        {
            "name": "qwen2.5-vl-7b-instruct",
            "tier": "fast",
            "reason": "Smallest practical Qwen VLM speed baseline.",
        },
    ]
    write_json(path, {"candidates": candidates, "note": "Verify exact Yunwu model IDs with /v1/models for your key."})


def write_readme(path: Path, manifest: dict[str, Any]) -> None:
    text = f"""# Prompt Benchmark Export

Source video: `{manifest['sourceVideo']}`

Segments: `{manifest['segmentCount']}`

Segmentation settings:

```json
{json.dumps(manifest['segmentationSettings'], ensure_ascii=False, indent=2)}
```

Run benchmark example:

```bash
export YUNWU_API_KEY=...
python3 pipeline/vlm_caption/benchmark_yunwu_segment_prompts.py \\
  --manifest {path.parent / 'manifest.json'} \\
  --model qwen3.5-397b-a17b \\
  --limit 5
```

List candidate model IDs available to your key:

```bash
export YUNWU_API_KEY=...
python3 pipeline/vlm_caption/benchmark_yunwu_segment_prompts.py --list-models --model-filter qwen
python3 pipeline/vlm_caption/benchmark_yunwu_segment_prompts.py --list-models --model-filter vl
```

Suggested speed test loop:

```bash
for model in qwen2.5-vl-7b-instruct qwen2.5-vl-32b-instruct qwen2.5-vl-72b-instruct qwen3.5-397b-a17b; do
  python3 pipeline/vlm_caption/benchmark_yunwu_segment_prompts.py \\
    --manifest {path.parent / 'manifest.json'} \\
    --model "$model" \\
    --limit 5
done
```

Edit `system_prompt.txt` before benchmarking if you want to test a different labeling prompt.
"""
    path.write_text(text, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--min-sec", type=float, default=2.5)
    parser.add_argument("--base-sec", type=float, default=4.0)
    parser.add_argument("--max-sec", type=float, default=6.0)
    parser.add_argument("--pre-context-sec", type=float, default=0.5)
    parser.add_argument("--mode", choices=["balanced", "dense", "compact"], default="balanced")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--skip-clips", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = ExportSettings(
        min_sec=args.min_sec,
        base_sec=args.base_sec,
        max_sec=args.max_sec,
        pre_context_sec=args.pre_context_sec,
        mode=args.mode,
    )
    manifest = export_segments(
        source_dir=args.source_dir,
        output_dir=args.output_dir,
        settings=settings,
        ffmpeg=args.ffmpeg,
        overwrite=args.overwrite,
        skip_clips=args.skip_clips,
    )
    print(json.dumps({"output": str(args.output_dir), "segments": manifest["segmentCount"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
