<div align="center">

# 🎮 EgoCS-400K: Multi-Grained Ego-Centric Counter-Strike Dataset

**A large-scale ego-centric CS dataset with synchronized video, replay telemetry, action chains, segments, and captions.**

<p>
  <a href="https://huggingface.co/spaces/Cooler-Master/cs2-action-annotation-viewer-preview">
    <img src="https://img.shields.io/badge/Dataset_Viewer-Hugging_Face_Space-FFB000?style=flat" alt="Dataset Viewer">
  </a>
  <a href="https://arxiv.org/pdf/2606.18180">
    <img src="https://img.shields.io/badge/Technical_Report-arXiv-7B4FD3?style=flat" alt="Technical Report">
  </a>
  <a href="https://github.com/egocs-400k/Dataset">
    <img src="https://img.shields.io/badge/Code-GitHub-24292F?style=flat&logo=github" alt="Code">
  </a>
  <a href="https://egocs-400k.github.io/">
    <img src="https://img.shields.io/badge/Project_Page-Website-2EAD62?style=flat" alt="Project Page">
  </a>
</p>

</div>


<p align="center">
  <b>Quick Navigation:</b>
  <a href="#overview"><b>Overview</b></a>
  &nbsp;·&nbsp;
  <a href="#dataset-composition"><b>Dataset Composition</b></a>
  &nbsp;·&nbsp;
  <a href="#data-construction"><b>Data Construction</b></a>
</p>


<a id="overview"></a>

## 📖 Overview

EgoCS-400K aligns **first-person gameplay video** with **demo-derived tick-level telemetry**,
**keyboard/mouse inputs**, **atomic actions**, **protected action chains**, **DP-based temporal segments**,
and **multi-grained video-language captions**.

<p align="center">
  <img src="docs/images/egocs-teaser.png" alt="EgoCS-400K dataset overview" width="100%">
</p>

<p align="center">
  <b>🎥 Player-view video</b> &nbsp; + &nbsp;
  <b>🕹️ Per-tick game state</b> &nbsp; + &nbsp;
  <b>⚔️ Action/segment annotations</b> &nbsp; + &nbsp;
  <b>📝 Multi-grained captions</b>
</p>

> **📢 Release status.** EgoCS-400K is publicly released. The dataset, viewer,
> annotations, code, technical report, and project page will continue to be
> expanded and updated.


<table>
<tr>
<td align="center"><b>⏱️ 10,000+ hrs</b><br>gameplay video</td>
<td align="center"><b>🔁 40,000+ rounds</b><br>round-level trajectories</td>
<td align="center"><b>🗺️ 13 maps</b><br>CSGO / CS2 scenes</td>
<td align="center"><b>👥 10 players</b><br>per-round perspectives</td>
<td align="center"><b>🧩 6 annotations</b><br>from ticks to captions</td>
</tr>
</table>

### 🚀 Ongoing Updates

- [x] Release the **EgoCS-400K** dataset on Hugging Face.
- [x] Release the interactive dataset viewer on Hugging Face Spaces.
- [ ] Release the technical report.
- [ ] Release the processing and annotation code.

<a id="why-egocs-key-features"></a>

### ✨ Why EgoCS? Key Features

> **Beyond raw gameplay video:** EgoCS connects every visible moment to the
> player's controls, game state, actions, and temporally coherent behaviors.

<table>
<tr>
<td width="33%" valign="top">
  <h4>🎥 Replay-Grounded Video</h4>
  <p>First-person video aligned with per-tick camera, spatial, weapon, player, round, and event states.</p>
</td>
<td width="33%" valign="top">
  <h4>⌨️ Control-Level Traces</h4>
  <p>Fine-grained keyboard and mouse inputs, including movement, fire, reload, inspect, and scope.</p>
</td>
<td width="33%" valign="top">
  <h4>🧩 Multi-Level Annotations</h4>
  <p>One hierarchy spanning per-tick states, atomic actions, protected chains, segments, and full sequences.</p>
</td>
</tr>
<tr>
<td width="33%" valign="top">
  <h4>🧮 Action-Aware Segmentation</h4>
  <p>Dynamic programming creates model-ready clips without breaking meaningful action chains.</p>
</td>
<td width="33%" valign="top">
  <h4>🔍 Quality-Aware Filtering</h4>
  <p>Visual, spatial, and action signals remove invalid renders and low-information segments.</p>
</td>
<td width="33%" valign="top">
  <h4>🤖 VLM-Ready &amp; Interactive</h4>
  <p>Structured captioning context plus a viewer for inspecting videos, timelines, actions, and segments.</p>
</td>
</tr>
</table>

<a id="dataset-composition"></a>

## 🧩 Dataset Composition

### Multi-Grained Composition

EgoCS is designed for models that need more than a caption over a clip. Each
sample can be studied at multiple temporal and semantic levels:

| 🧩 Level | 🎮 What it represents | 🎯 Typical supervision |
| --- | --- | --- |
| Player-view sequence | A full first-person round/player trajectory | Long video understanding, player behavior modeling |
| Coherent segment | A model-ready clip with stable temporal boundaries | Segment captioning, retrieval, video-language alignment |
| Protected action chain | A group of actions that should not be cut apart | Action-aware segmentation, long action modeling |
| Atomic replay action | Fire, inspect, reload, switch, jump, grenade, scope, etc. | Fine-grained action recognition/localization |
| Per-tick state trace | 32 Hz movement, camera, input, weapon, and player state | Grounded control/action analysis and evaluation |

<a id="data-example"></a>

### 🔎 Data Examples

The videos below present two EgoCS-400K samples with synchronized first-person
video, keyboard/mouse states, replay-grounded actions, environment attributes,
and VLM-generated prompts.

<p align="center">
  <img src="docs/videos/segment_01.gif" alt="EgoCS-400K sample 1" width="100%">
  <br><br>
  <img src="docs/videos/segment_02.gif" alt="EgoCS-400K sample 2" width="100%">
</p>

<!-- TEMP-HIDDEN: Annotation Files — uncomment to restore
<a id="annotation-files"></a>

### 📁 Annotation Files

The Hugging Face-ready export organizes each player-round sample as follows:

```text
matches/<match_id>/round-XX/<player_key>/
|-- sample_meta.json
|-- videos/
|   |-- original.mp4
|   `-- overlay.mp4                        # Optional
|-- parsed/
|   |-- action.csv                         # Per-tick player state and controls
|   |-- segment.csv                        # Atomic action spans
|   `-- summary.json
|-- annotations/
|   |-- action.json                        # Atomic action timeline
|   |-- protected_action.json              # Protected action chains
|   |-- dp_segment.json                    # DP-based coherent segments
|   |-- camera.json                        # Camera trajectory features
|   `-- movement.json                      # Movement/spatial features
`-- captions/
    |-- protected_caption.json
    `-- segment_caption.json
```

Global indexes are exported in both JSONL and Parquet:

```text
metadata/
|-- matches.jsonl / matches.parquet
|-- rounds.jsonl / rounds.parquet
|-- player_rounds.jsonl / player_rounds.parquet
|-- segments.jsonl / segments.parquet
|-- action_events.jsonl / action_events.parquet
`-- captions.jsonl / captions.parquet
```

Raw `.dem` files are used for local processing but are not included in the
published dataset export.
-->

<!-- TEMP-HIDDEN: Released Samples — uncomment to restore
<a id="released-samples"></a>

### 🧪 Released Samples

The current release includes two parsed player-round examples:

| Match | Round | Sequence | Player | Duration | ⚔️ Atomic actions | 🎞️ Final segments |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| `9ine-vs-sparta-m1-dust2` | 8 | 9 | `SoLb` | 78.9 s | 37 | 14 |
| `9ine-vs-sparta-m1-dust2` | 10 | 11 | `bnox` | 109.4 s | 90 | 18 |

Release statistics:

| Item | Value |
| --- | ---: |
| Matches | 1 |
| Maps | 1 (`dust2`) |
| Player-round samples | 2 |
| Total video duration | 188.3 seconds |
| Atomic actions | 127 |
| Protected action chains | 40 |
| Final video segments | 32 |
| Demo tick rate | 64 Hz |
-->

<a id="data-construction"></a>

## 🏗️ Data Construction

How EgoCS-400K is built from public replay files into synchronized videos,
structured annotations, filtered segments, and multi-grained captions — the full
step-by-step construction pipeline is documented in a dedicated guide.

<div align="center">
  <a href="docs/data-construction.md">
    <img src="https://img.shields.io/badge/%F0%9F%93%96_Read_the_full_guide-Data_Construction_Pipeline-1675D1?style=for-the-badge" alt="Data Construction Pipeline guide">
  </a>
</div>

<p align="center">
  <sub>
    Demo Collection · Video Rendering · Rendered Video Filter · Per-tick Annotation ·
    DP Segmentation · Spatial / Action Filter · VLM Captioning
  </sub>
</p>

## 🗂️ Repository Layout

```text
.
|-- README.md
|-- data/
|   |-- derived/parsed_rounds/              # Lightweight CSV/JSON examples
|   `-- viewer_assets/round_player_viewer/  # Viewer HTML and annotations
|-- docs/
|   |-- data-construction.md               # Data construction & pipeline guide
|   `-- images/                            # README figures
|       |-- egocs-teaser.png
|       `-- pipeline-overview.png
|-- pipeline/
|   |-- parse_dem/                         # Demo parsing
|   |-- overlay/                           # Video overlay rendering
|   |-- action_timeline/                   # Timeline and protected chains
|   |-- viewer_build/                      # Viewer asset generation
|-- requirements.txt
`-- .gitignore                             # Excludes demos, videos, caches
```

## 🚀 Getting Started

<a id="requirements"></a>

### ✅ Requirements

- Python 3.10 or newer
- `ffmpeg` and `ffprobe` on `PATH` for video processing
- An API key only if VLM caption generation is used

```bash
python -m venv .venv

# Linux/macOS
source .venv/bin/activate

# Windows PowerShell
# .venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

Install `pyarrow` as well when creating Parquet metadata:

```bash
pip install pyarrow
```

### 🧾 Parse a Demo

```bash
python pipeline/parse_dem/cs2_round_player_parser.py \
  data/raw/demos/9ine-vs-sparta-m1-dust2.dem \
  --out-dir data/derived/parsed_rounds/9ine-vs-sparta-m1-dust2 \
  --write-events
```

Use `--steamid` or `--sequence` to limit the export. Both options can be
repeated.

### 🖥️ Build Viewer Assets

Build the two samples included in this release:

```bash
python pipeline/viewer_build/build_round_player_viewer.py \
  --game-root data/derived/videos_overlay/9ine-vs-sparta-m1-dust2 \
  --all-sequences-root data/derived/parsed_rounds/9ine-vs-sparta-m1-dust2 \
  --original-video-root data/raw/videos_original \
  --output-root data/viewer_assets/round_player_viewer \
  --round 8 \
  --round 10
```

Overlay video is optional:

```bash
python pipeline/viewer_build/build_round_player_viewer.py \
  --all-sequences-root data/derived/parsed_rounds/9ine-vs-sparta-m1-dust2 \
  --original-video-root data/raw/videos_original \
  --output-root data/viewer_assets/round_player_viewer \
  --skip-overlay \
  --round 8 \
  --round 10
```

Use `--overlay-optional` when only some samples have overlay videos.

## 📝 Citation

If you use this dataset or pipeline, please cite:

```bibtex
@misc{guo2026egocs400k,
  title={EgoCS-400K: An Egocentric Gameplay Dataset for World Models},
  author={Guo, Rongjin and Liang, Dong and Liu, Yuhao and Liu, Fang and Huang, Tianyu and Hancke, Gerhard P. and Lau, Rynson W. H.},
  year={2026},
  note={Project page: https://EgoCS-400K.github.io}
}
```
