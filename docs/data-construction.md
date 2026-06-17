<div align="center">

# 🏗️ Data Construction

**How EgoCS-400K is built — from raw `.dem` replays into synchronized videos, structured annotations, filtered segments, and multi-grained captions.**

<a href="../README.md">⬅&nbsp; Back to the main README</a>

</div>

---

The following workflow describes how EgoCS-400K is constructed from public
replay files into synchronized videos, structured annotations, filtered
segments, and multi-grained captions.

<p align="center">
  <img src="images/pipeline-overview.png" alt="EgoCS data construction and annotation pipeline" width="100%">
</p>

## 1️⃣ Demo Collection

Replay `.dem` files are parsed into player-level, per-tick data using the demo
parser. Each player-round sample stores match metadata, map information, round
boundaries, player state, weapon state, camera state, spatial state, and raw
keyboard/mouse input.

Representative outputs:

```text
action.csv
segment.csv
summary.json
```

## 2️⃣ Video Rendering

For each selected player perspective, the corresponding first-person POV video
is rendered in parallel. Optional overlay videos can be generated for debugging
and visual inspection, while the original gameplay footage remains the primary
visual input for model training and evaluation.

## 3️⃣ Rendered Video Filter

Rendered videos are filtered to remove invalid samples, including mismatched
player/round videos, black screens, blank videos, missing media, and obvious
rendering failures.

## Raw Per-tick Annotation

The parser and annotation modules build several synchronized streams:

| 🔎 Stream | Examples |
| --- | --- |
| Metadata | map, match, demo, round |
| Game state | weapon state, camera state, spatial state, raw input |
| Global state | player state, round state |
| Raw events | system, sound, round, game events |
| Keyboard/mouse | WASD, jump, crouch, reload, inspect, fire, right-click |

### Keyboard/Mouse Annotation

Raw keyboard and mouse inputs are converted into synchronized control labels,
including movement, jump, crouch, reload, inspect, fire, and right-click.

### Action/Segment Annotation

Atomic actions are normalized into a timeline and grouped into protected chains.
This step captures both short actions and temporally extended behaviors:

```text
fire / scope / jump / duck / inspect / reload / switch / grenade / C4 / protected actions
```

Protected chains are then passed to a dynamic-programming segment planner. The
planner chooses clip boundaries that balance segment length, context coverage,
protected-chain integrity, and boundary penalties.

## 4️⃣ Spatial / Action Filter

Segments with little visual or gameplay value can be removed before captioning,
including clips with small camera/spatial changes, low angle or displacement,
and no-effect actions.

## 5️⃣ VLM Captioning

For each selected segment, structured action, camera, movement, and state
metadata can be supplied to a vision-language model together with the video.
The generated captions are stored separately from the parser-derived labels.

Typical caption artifacts:

```text
protected_caption.json
segment_caption.json
```
