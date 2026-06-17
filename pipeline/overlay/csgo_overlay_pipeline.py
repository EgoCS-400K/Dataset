#!/usr/bin/env python3
import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from tqdm import tqdm


DEFAULT_VIDEO = "data_our/our_2.mp4"
DEFAULT_CONTROLS = "cs2_dem/our_movement.csv"
DEFAULT_OUTPUT = "outputs/overlay_csgo_controls.mp4"
DEFAULT_SYNC_DEMO_TIME = 16.96875008
DEFAULT_TICK_RATE = 64.0


@dataclass(frozen=True)
class ChangeFrameResult:
    fps: float
    total_frames: int
    frame: int
    time_sec: float
    diff_score: float


BUTTON_BITS = (
    ("FIRE", 1 << 0),
    ("JUMP", 1 << 1),
    ("DUCK", 1 << 2),
    ("FORWARD", 1 << 3),
    ("BACK", 1 << 4),
    ("USE", 1 << 5),
    ("CANCEL", 1 << 6),
    ("LEFT", 1 << 7),
    ("RIGHT", 1 << 8),
    ("MOVELEFT", 1 << 9),
    ("MOVERIGHT", 1 << 10),
    ("RIGHTCLICK", 1 << 11),
    ("RUN", 1 << 12),
    ("RELOAD", 1 << 13),
    ("ALT1", 1 << 14),
    ("ALT2", 1 << 15),
    ("SCOREBOARD", 1 << 16),
    ("WALK", 1 << 17),
    ("ZOOM", 1 << 18),
    ("INSPECT", 1 << 35),
)


def angle_delta(previous: float, current: float) -> float:
    return ((current - previous + 180.0) % 360.0) - 180.0


def load_jsonl(path: str) -> pd.DataFrame:
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    df = pd.DataFrame(rows)
    if df.empty:
        raise ValueError(f"No rows found in {path}")
    return normalize_controls_df(df)


def load_controls_data(path: str) -> pd.DataFrame:
    if str(path).lower().endswith(".csv"):
        df = pd.read_csv(path)
        if df.empty:
            raise ValueError(f"No rows found in {path}")
        return normalize_controls_df(df)
    return load_jsonl(path)


def normalize_controls_df(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    rename = {}
    for upper, lower in (("X", "x"), ("Y", "y"), ("Z", "z")):
        if upper in df.columns and lower not in df.columns:
            rename[upper] = lower
    if rename:
        df = df.rename(columns=rename)

    for column in ("steamid", "time_sec", "tick"):
        if column not in df.columns:
            raise ValueError(f"Missing required column: {column}")

    if "team" not in df.columns:
        df["team"] = ""
    if "name" not in df.columns:
        df["name"] = ""
    if "is_alive" not in df.columns:
        df["is_alive"] = ""

    df = df.sort_values(["steamid", "time_sec", "tick"]).reset_index(drop=True)

    if "delta_pitch" not in df.columns:
        df["delta_pitch"] = np.nan
    if "delta_yaw" not in df.columns:
        df["delta_yaw"] = np.nan

    computed_delta_pitch = []
    computed_delta_yaw = []
    previous_by_player = {}
    for _, row in df.iterrows():
        key = str(row.get("steamid", ""))
        pitch = float(row["pitch"])
        yaw = float(row["yaw"])
        previous = previous_by_player.get(key)
        if previous is None:
            computed_delta_pitch.append(0.0)
            computed_delta_yaw.append(0.0)
        else:
            computed_delta_pitch.append(pitch - previous["pitch"])
            computed_delta_yaw.append(angle_delta(previous["yaw"], yaw))
        previous_by_player[key] = {"pitch": pitch, "yaw": yaw}

    df["delta_pitch"] = df["delta_pitch"].where(~df["delta_pitch"].isna(), computed_delta_pitch)
    df["delta_yaw"] = df["delta_yaw"].where(~df["delta_yaw"].isna(), computed_delta_yaw)
    df["delta_pitch"] = df["delta_pitch"].fillna(0.0)
    df["delta_yaw"] = df["delta_yaw"].fillna(0.0)

    return df


def choose_player(df: pd.DataFrame, steamid: str | None, name: str | None) -> pd.DataFrame:
    if steamid:
        out = df[df["steamid"].astype(str) == str(steamid)].copy()
    elif name:
        out = df[df["name"].astype(str) == str(name)].copy()
    else:
        # default: choose player with most records
        chosen = df["steamid"].astype(str).value_counts().idxmax()
        out = df[df["steamid"].astype(str) == str(chosen)].copy()

    if out.empty:
        raise ValueError("No rows matched the selected player.")

    out = out.sort_values("time_sec").reset_index(drop=True)
    return out


def yaw_to_forward_right(yaw_deg: float):
    """
    Approximate Source coordinate mapping:
    yaw = 0 points +X, yaw = 90 points +Y. Source strafe-right is the
    clockwise perpendicular, so yaw = 0 has right on world -Y.
    """
    yaw = math.radians(yaw_deg)
    forward = np.array([math.cos(yaw), math.sin(yaw)], dtype=np.float64)
    right = np.array([math.sin(yaw), -math.cos(yaw)], dtype=np.float64)
    return forward, right


def is_missing(value) -> bool:
    if value is None:
        return True
    missing = pd.isna(value)
    if isinstance(missing, (bool, np.bool_)):
        return bool(missing)
    return False


def decode_button_bits(value) -> list[str]:
    if is_missing(value):
        return []
    try:
        numeric = int(float(value))
    except (TypeError, ValueError):
        return []
    return [name for name, mask in BUTTON_BITS if numeric & mask]


def numeric_or_none(value) -> float | None:
    if is_missing(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def bool_or_none(value) -> bool | None:
    if is_missing(value):
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        return float(value) != 0.0
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("1", "true", "yes", "y", "on"):
            return True
        if normalized in ("0", "false", "no", "n", "off", ""):
            return False
        try:
            return float(normalized) != 0.0
        except ValueError:
            return None
    return None


def row_bool_or_none(row, column: str) -> bool | None:
    if column not in row.index:
        return None
    return bool_or_none(row.get(column))


def row_string_or_none(row, columns) -> str | None:
    for column in columns:
        if column in row.index and not is_missing(row.get(column)):
            value = str(row.get(column)).strip()
            if value:
                return value
    return None


def row_int_string_or_none(row, columns) -> str | None:
    for column in columns:
        value = numeric_or_none(row.get(column)) if column in row.index else None
        if value is not None:
            return str(int(value))
    return None


EXTRA_ACTION_COLUMNS = ("JUMP", "DUCK", "WALK", "FIRE", "RIGHTCLICK", "RELOAD", "USE")


def extra_action_state_from_row(row) -> dict[str, bool]:
    button_names = set()
    if "buttons" in row.index and not is_missing(row.get("buttons")):
        button_names = set(decode_button_bits(row.get("buttons")))

    state = {}
    for action in EXTRA_ACTION_COLUMNS:
        column_value = row_bool_or_none(row, action)
        state[action] = column_value if column_value is not None else action in button_names

    on_ground = row_bool_or_none(row, "ON_GROUND")
    if on_ground is None:
        flags = numeric_or_none(row.get("m_fFlags")) if "m_fFlags" in row.index else None
        if flags is not None:
            on_ground = bool(int(flags) & 1)

    if on_ground is None:
        ground_entity = numeric_or_none(row.get("m_hGroundEntity")) if "m_hGroundEntity" in row.index else None
        if ground_entity is not None:
            on_ground = int(ground_entity) not in (-1, 16777215, 4294967295)

    state["ON_GROUND"] = bool(on_ground) if on_ground is not None else False
    return state


def movement_status_label(action_state: dict[str, bool]) -> str:
    return "GROUND" if action_state.get("ON_GROUND", False) else "AIR"


def weapon_state_from_row(row, previous_row=None) -> dict[str, object]:
    name = row_string_or_none(row, ("active_weapon_name", "weapon_name", "weapon"))
    clip = row_int_string_or_none(row, ("active_weapon_ammo_clip", "active_weapon_clip", "ammo_clip"))
    reserve = row_int_string_or_none(row, ("active_weapon_ammo_reserve", "active_weapon_reserve", "ammo_reserve"))

    if clip is not None and reserve is not None:
        ammo = f"{clip}/{reserve}"
    elif clip is not None:
        ammo = clip
    else:
        ammo = "-"

    previous_name = None
    if previous_row is not None:
        previous_name = row_string_or_none(previous_row, ("active_weapon_name", "weapon_name", "weapon"))

    return {
        "name": name if name is not None else "-",
        "ammo": ammo,
        "switched": bool(name and previous_name and name != previous_name),
    }


def keys_from_movement_axes(row) -> tuple[str | None, str | None]:
    if "move_forward" in row.index or "move_right" in row.index:
        move_forward = numeric_or_none(row.get("move_forward", 0.0)) or 0.0
        move_right = numeric_or_none(row.get("move_right", 0.0)) or 0.0
        keys = []
        if move_forward > 0:
            keys.append("W")
        elif move_forward < 0:
            keys.append("S")
        if move_right > 0:
            keys.append("D")
        elif move_right < 0:
            keys.append("A")
        return "+".join(keys), "movement_csv"

    movement_columns = ("FORWARD", "BACK", "LEFT", "RIGHT")
    if any(column in row.index for column in movement_columns):
        keys = []
        if (numeric_or_none(row.get("FORWARD", 0.0)) or 0.0) != 0:
            keys.append("W")
        elif (numeric_or_none(row.get("BACK", 0.0)) or 0.0) != 0:
            keys.append("S")
        if (numeric_or_none(row.get("RIGHT", 0.0)) or 0.0) != 0:
            keys.append("D")
        elif (numeric_or_none(row.get("LEFT", 0.0)) or 0.0) != 0:
            keys.append("A")
        return "+".join(keys), "movement_csv"

    return None, None


def movement_keys_from_buttons(button_names) -> str:
    pressed = set(str(name) for name in button_names)
    keys = []

    if "FORWARD" in pressed:
        keys.append("W")
    elif "BACK" in pressed:
        keys.append("S")

    if "MOVERIGHT" in pressed:
        keys.append("D")
    elif "MOVELEFT" in pressed:
        keys.append("A")

    return "+".join(keys)


def pressed_buttons_from_value(value) -> list[str]:
    if is_missing(value):
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(name) for name in value]
    if isinstance(value, str):
        stripped = value.strip()
        return [stripped] if stripped else []
    return []


def keys_from_row_inputs(row) -> tuple[str | None, str | None]:
    if "keys" in row.index and not is_missing(row["keys"]):
        source = row.get("key_source", "jsonl")
        return str(row["keys"]), "jsonl" if is_missing(source) else str(source)
    if "movement_keys" in row.index and not is_missing(row["movement_keys"]):
        return str(row["movement_keys"]), "movement_keys"
    movement_keys, movement_source = keys_from_movement_axes(row)
    if movement_keys is not None:
        return movement_keys, movement_source
    if "pressed_buttons" in row.index and not is_missing(row["pressed_buttons"]):
        return movement_keys_from_buttons(pressed_buttons_from_value(row["pressed_buttons"])), "buttons"
    if "buttons" in row.index and not is_missing(row["buttons"]):
        return movement_keys_from_buttons(decode_button_bits(row["buttons"])), "buttons"
    return None, None


def infer_keys_for_df(df: pd.DataFrame, speed_threshold: float = 20.0) -> pd.DataFrame:
    df = df.copy()

    keys_list = []
    key_source_list = []
    speed_list = []
    forward_score_list = []
    right_score_list = []

    prev = None
    for _, cur in df.iterrows():
        input_keys, input_source = keys_from_row_inputs(cur)
        if prev is None:
            keys_list.append(input_keys if input_keys is not None else "")
            key_source_list.append(input_source if input_source is not None else "motion_inferred")
            speed_list.append(0.0)
            forward_score_list.append(0.0)
            right_score_list.append(0.0)
            prev = cur
            continue

        dt = float(cur["time_sec"] - prev["time_sec"])
        if dt <= 0:
            keys_list.append(input_keys if input_keys is not None else "")
            key_source_list.append(input_source if input_source is not None else "motion_inferred")
            speed_list.append(0.0)
            forward_score_list.append(0.0)
            right_score_list.append(0.0)
            prev = cur
            continue

        dx = float(cur["x"] - prev["x"])
        dy = float(cur["y"] - prev["y"])

        vx = dx / dt
        vy = dy / dt
        vel = np.array([vx, vy], dtype=np.float64)

        forward, right = yaw_to_forward_right(float(prev["yaw"]))

        forward_score = float(np.dot(vel, forward))
        right_score = float(np.dot(vel, right))
        speed = float(np.linalg.norm(vel))

        keys = []

        if forward_score > speed_threshold:
            keys.append("W")
        elif forward_score < -speed_threshold:
            keys.append("S")

        if right_score > speed_threshold:
            keys.append("D")
        elif right_score < -speed_threshold:
            keys.append("A")

        if input_keys is not None:
            keys_list.append(input_keys)
            key_source_list.append(input_source)
        else:
            keys_list.append("+".join(keys))
            key_source_list.append("motion_inferred")
        speed_list.append(speed)
        forward_score_list.append(forward_score)
        right_score_list.append(right_score)

        prev = cur

    df["keys"] = keys_list
    df["key_source"] = key_source_list
    if "speed_2d" in df.columns:
        df["speed_2d"] = df["speed_2d"].where(~df["speed_2d"].isna(), speed_list)
    else:
        df["speed_2d"] = speed_list
    df["forward_score"] = forward_score_list
    df["right_score"] = right_score_list
    return df


def draw_text(img, text, xy, scale=0.7, color=(255, 255, 255), thickness=2):
    x, y = xy
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), thickness + 3, cv2.LINE_AA)
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, thickness, cv2.LINE_AA)


def draw_key_box(img, key, center, active=False):
    x, y = center
    w, h = 48, 42
    x1, y1 = x - w // 2, y - h // 2
    x2, y2 = x + w // 2, y + h // 2

    if active:
        fill = (60, 220, 60)
        text_color = (0, 0, 0)
    else:
        fill = (50, 50, 50)
        text_color = (180, 180, 180)

    cv2.rectangle(img, (x1, y1), (x2, y2), fill, -1)
    cv2.rectangle(img, (x1, y1), (x2, y2), (240, 240, 240), 2)

    text_size = cv2.getTextSize(key, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)[0]
    tx = x - text_size[0] // 2
    ty = y + text_size[1] // 2
    cv2.putText(img, key, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.8, text_color, 2, cv2.LINE_AA)


def draw_status_chip(
    img,
    label: str,
    origin,
    active=False,
    width=82,
    active_color=(60, 220, 60),
    inactive_color=(50, 50, 50),
):
    x, y = origin
    h = 30
    fill = active_color if active else inactive_color
    text_color = (0, 0, 0) if active else (190, 190, 190)
    cv2.rectangle(img, (x, y), (x + width, y + h), fill, -1)
    cv2.rectangle(img, (x, y), (x + width, y + h), (230, 230, 230), 1)

    scale = 0.48
    thickness = 1
    text_size = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)[0]
    tx = x + max(4, (width - text_size[0]) // 2)
    ty = y + (h + text_size[1]) // 2 - 2
    cv2.putText(img, label, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, scale, text_color, thickness, cv2.LINE_AA)


def draw_keyboard_overlay(img, keys: str, origin=(70, 120)):
    active = set(keys.split("+")) if keys else set()
    ox, oy = origin

    draw_key_box(img, "W", (ox + 55, oy), "W" in active)
    draw_key_box(img, "A", (ox, oy + 48), "A" in active)
    draw_key_box(img, "S", (ox + 55, oy + 48), "S" in active)
    draw_key_box(img, "D", (ox + 110, oy + 48), "D" in active)


def draw_extra_actions_overlay(img, row, origin=(24, 286)):
    state = extra_action_state_from_row(row)
    ox, oy = origin
    gap = 8

    draw_status_chip(img, "JUMP", (ox, oy), state["JUMP"], active_color=(80, 210, 255))
    draw_status_chip(img, "DUCK", (ox + 90, oy), state["DUCK"], active_color=(80, 210, 255))
    ground_label = movement_status_label(state)
    ground_color = (60, 220, 90) if state["ON_GROUND"] else (0, 165, 255)
    draw_status_chip(img, ground_label, (ox + 180, oy), True, width=92, active_color=ground_color)

    row2_y = oy + 38
    draw_status_chip(img, "WALK", (ox, row2_y), state["WALK"], width=72, active_color=(120, 210, 255))
    draw_status_chip(img, "FIRE", (ox + 72 + gap, row2_y), state["FIRE"], width=72, active_color=(40, 40, 255))
    draw_status_chip(img, "ALT", (ox + 2 * (72 + gap), row2_y), state["RIGHTCLICK"], width=72, active_color=(80, 170, 255))
    draw_status_chip(img, "R", (ox + 3 * (72 + gap), row2_y), state["RELOAD"], width=48, active_color=(90, 220, 220))
    draw_status_chip(img, "USE", (ox + 3 * (72 + gap) + 56, row2_y), state["USE"], width=58, active_color=(90, 220, 220))


def draw_weapon_overlay(img, row, previous_row=None, origin=(24, 24)):
    state = weapon_state_from_row(row, previous_row)
    actions = extra_action_state_from_row(row)
    x, y = origin
    w, h = 250, 92

    border = (40, 40, 255) if actions["FIRE"] else (0, 220, 255) if state["switched"] else (220, 220, 220)
    cv2.rectangle(img, (x, y), (x + w, y + h), (28, 28, 28), -1)
    cv2.rectangle(img, (x, y), (x + w, y + h), border, 2)

    draw_text(img, "weapon", (x + 12, y + 24), scale=0.48, color=(210, 210, 210), thickness=1)
    draw_text(img, str(state["name"]), (x + 12, y + 55), scale=0.72, color=(255, 255, 255), thickness=2)
    draw_text(img, f"ammo {state['ammo']}", (x + 12, y + 80), scale=0.52, color=(230, 230, 230), thickness=1)

    if state["switched"]:
        draw_status_chip(img, "SWITCH", (x + w - 88, y + 10), True, width=76, active_color=(0, 220, 255))
    if actions["FIRE"]:
        cv2.circle(img, (x + w - 28, y + h - 24), 12, (40, 40, 255), -1)
        draw_text(img, "FIRE", (x + w - 72, y + h - 18), scale=0.45, color=(255, 255, 255), thickness=1)


def draw_mouse_delta_axis(img, delta_yaw, delta_pitch, origin, scale=18.0, max_len=90):
    """
    Draw a small x/y axis.
    Horizontal: delta_yaw
    Vertical: delta_pitch
    """
    ox, oy = origin

    cv2.circle(img, (ox, oy), 4, (255, 255, 255), -1)
    cv2.line(img, (ox - max_len, oy), (ox + max_len, oy), (120, 120, 120), 1)
    cv2.line(img, (ox, oy - max_len), (ox, oy + max_len), (120, 120, 120), 1)

    end = mouse_delta_endpoint(delta_yaw, delta_pitch, origin, scale=scale, max_len=max_len)
    cv2.arrowedLine(img, (ox, oy), end, (0, 220, 255), 3, tipLength=0.25)

    draw_text(img, "delta_yaw / delta_pitch", (ox - max_len, oy - max_len - 12), scale=0.5)
    draw_text(img, f"dyaw={delta_yaw:+.3f}", (ox - max_len, oy + max_len + 28), scale=0.5)
    draw_text(img, f"dpitch={delta_pitch:+.3f}", (ox - max_len, oy + max_len + 52), scale=0.5)


def mouse_delta_endpoint(delta_yaw, delta_pitch, origin, scale=18.0, max_len=90):
    ox, oy = origin
    # Source positive yaw is a left turn, while screen x grows to the right.
    dx = int(np.clip(-delta_yaw * scale, -max_len, max_len))
    # Screen y grows downward, so positive pitch is drawn downward.
    dy = int(np.clip(delta_pitch * scale, -max_len, max_len))
    return ox + dx, oy + dy


def draw_position_minimap(img, df, idx, rect):
    """
    Draw simple 2D position trace in x-y plane.
    """
    x1, y1, x2, y2 = rect
    cv2.rectangle(img, (x1, y1), (x2, y2), (30, 30, 30), -1)
    cv2.rectangle(img, (x1, y1), (x2, y2), (220, 220, 220), 1)

    xs = df["x"].to_numpy(dtype=np.float64)
    ys = df["y"].to_numpy(dtype=np.float64)

    xmin, xmax = xs.min(), xs.max()
    ymin, ymax = ys.min(), ys.max()

    if xmax - xmin < 1e-6:
        xmax = xmin + 1.0
    if ymax - ymin < 1e-6:
        ymax = ymin + 1.0

    def map_xy(x, y):
        px = int(x1 + (x - xmin) / (xmax - xmin) * (x2 - x1))
        py = int(y2 - (y - ymin) / (ymax - ymin) * (y2 - y1))
        return px, py

    # draw trajectory up to current idx
    start = max(0, idx - 500)
    pts = []
    for j in range(start, idx + 1):
        pts.append(map_xy(float(xs[j]), float(ys[j])))

    for a, b in zip(pts[:-1], pts[1:]):
        cv2.line(img, a, b, (80, 180, 255), 2)

    cur = map_xy(float(xs[idx]), float(ys[idx]))
    cv2.circle(img, cur, 5, (0, 255, 255), -1)

    draw_text(img, "x-y position", (x1 + 8, y1 + 24), scale=0.5)


def draw_angle_strip(img, df, idx, rect, field, label, value_scale=None):
    """
    Draw recent time series strip for pitch / delta_yaw.
    """
    x1, y1, x2, y2 = rect
    cv2.rectangle(img, (x1, y1), (x2, y2), (30, 30, 30), -1)
    cv2.rectangle(img, (x1, y1), (x2, y2), (220, 220, 220), 1)

    window = 180
    start = max(0, idx - window)
    vals = df[field].iloc[start:idx + 1].to_numpy(dtype=np.float64)

    if len(vals) < 2:
        return

    if value_scale is None:
        vmin, vmax = np.percentile(vals, [5, 95])
        if abs(vmax - vmin) < 1e-6:
            vmin -= 1
            vmax += 1
    else:
        vmin, vmax = -value_scale, value_scale

    pts = []
    for k, v in enumerate(vals):
        px = int(x1 + k / max(1, len(vals) - 1) * (x2 - x1))
        vv = np.clip(v, vmin, vmax)
        py = int(y2 - (vv - vmin) / (vmax - vmin) * (y2 - y1))
        pts.append((px, py))

    for a, b in zip(pts[:-1], pts[1:]):
        cv2.line(img, a, b, (255, 180, 80), 2)

    cur_v = float(df[field].iloc[idx])
    draw_text(img, f"{label}: {cur_v:+.3f}", (x1 + 8, y1 + 24), scale=0.5)


def nearest_indices(times: np.ndarray, query_times: np.ndarray) -> np.ndarray:
    """
    For each query time, find nearest index in sorted times.
    """
    idx = np.searchsorted(times, query_times, side="left")
    idx = np.clip(idx, 0, len(times) - 1)
    prev_idx = np.clip(idx - 1, 0, len(times) - 1)

    choose_prev = np.abs(query_times - times[prev_idx]) < np.abs(query_times - times[idx])
    idx[choose_prev] = prev_idx[choose_prev]
    return idx


def resolve_video_time_offset(
    video_time_offset: float,
    fps: float,
    anchor_video_frame: int | None = None,
    anchor_demo_time: float | None = None,
) -> float:
    has_anchor_frame = anchor_video_frame is not None
    has_anchor_time = anchor_demo_time is not None
    if has_anchor_frame != has_anchor_time:
        raise ValueError("--anchor-video-frame and --anchor-demo-time must be set together")
    if not has_anchor_frame:
        return float(video_time_offset)
    if fps <= 0:
        raise ValueError("Invalid video FPS.")

    anchor_video_time = float(anchor_video_frame) / float(fps)
    return float(anchor_demo_time) - anchor_video_time


def read_video_fps(video_path) -> float:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS))
    finally:
        cap.release()
    if fps <= 0:
        raise RuntimeError("Invalid video FPS.")
    return fps


def find_first_changed_frame(
    video_path,
    threshold: float = 3.0,
    min_frame: int = 0,
    max_frames: int | None = None,
) -> ChangeFrameResult:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if fps <= 0:
            raise RuntimeError("Invalid video FPS.")

        prev_gray = None
        frame_idx = 0

        while True:
            ok, frame = cap.read()
            if not ok:
                break

            if max_frames is not None and frame_idx >= max_frames:
                break

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

            if prev_gray is not None and frame_idx >= min_frame:
                diff = cv2.absdiff(gray, prev_gray)
                score = float(np.mean(diff))
                if score >= threshold:
                    return ChangeFrameResult(
                        fps=fps,
                        total_frames=total_frames,
                        frame=frame_idx,
                        time_sec=frame_idx / fps,
                        diff_score=score,
                    )

            prev_gray = gray
            frame_idx += 1
    finally:
        cap.release()

    raise RuntimeError("No changed video frame found. Try lowering --change-threshold.")


def compute_demo_time(sync_demo_time: float | None, sync_tick: int | None, tick_rate: float) -> float:
    if sync_demo_time is not None:
        return float(sync_demo_time)
    if sync_tick is not None:
        if tick_rate <= 0:
            raise ValueError("tick_rate must be positive")
        return float(sync_tick) / float(tick_rate)
    return 0.0


def compute_video_time_from_sync(
    *,
    sync_video_time: float | None,
    sync_video_frame: int | None,
    fps: float | None,
    changed_video_time: float | None,
) -> float:
    if sync_video_time is not None:
        return float(sync_video_time)
    if sync_video_frame is not None:
        if fps is None or fps <= 0:
            raise ValueError("fps is required when sync_video_frame is set")
        return float(sync_video_frame) / float(fps)
    if changed_video_time is not None:
        return float(changed_video_time)
    raise ValueError("Set sync_video_time, sync_video_frame, or changed_video_time")


def compute_sync_offset(
    *,
    video_time_offset: float | None,
    sync_demo_time: float | None,
    sync_tick: int | None,
    tick_rate: float,
    sync_video_time: float | None,
    sync_video_frame: int | None,
    fps: float | None,
    changed_video_time: float | None,
) -> float:
    if video_time_offset is not None:
        return float(video_time_offset)
    demo_time = compute_demo_time(sync_demo_time, sync_tick, tick_rate)
    video_time = compute_video_time_from_sync(
        sync_video_time=sync_video_time,
        sync_video_frame=sync_video_frame,
        fps=fps,
        changed_video_time=changed_video_time,
    )
    return demo_time - video_time


def run_pipeline(
    *,
    video_path=DEFAULT_VIDEO,
    controls_path=DEFAULT_CONTROLS,
    output_path=DEFAULT_OUTPUT,
    steamid=None,
    name=None,
    video_time_offset: float | None = None,
    sync_demo_time: float | None = DEFAULT_SYNC_DEMO_TIME,
    sync_tick: int | None = None,
    tick_rate: float = DEFAULT_TICK_RATE,
    sync_video_time: float | None = None,
    sync_video_frame: int | None = None,
    fps: float | None = None,
    auto_find_change_frame: bool = True,
    change_threshold: float = 3.0,
    change_min_frame: int = 0,
    change_max_frames: int | None = None,
    speed_threshold: float = 20.0,
    max_seconds: float | None = 30.0,
) -> float:
    changed_video_time = None
    if video_time_offset is None and sync_video_time is None and sync_video_frame is None:
        if not auto_find_change_frame:
            raise ValueError("Set video_time_offset, sync_video_time, sync_video_frame, or enable auto_find_change_frame")
        change = find_first_changed_frame(
            video_path,
            threshold=change_threshold,
            min_frame=change_min_frame,
            max_frames=change_max_frames,
        )
        changed_video_time = change.time_sec
        fps = change.fps
        print("fps:", change.fps)
        print("total_frames:", change.total_frames)
        print("first_change_frame:", change.frame)
        print("first_change_time_sec:", change.time_sec)
        print("diff_score:", change.diff_score)
    elif sync_video_frame is not None and fps is None:
        fps = read_video_fps(video_path)

    resolved_offset = compute_sync_offset(
        video_time_offset=video_time_offset,
        sync_demo_time=sync_demo_time,
        sync_tick=sync_tick,
        tick_rate=tick_rate,
        sync_video_time=sync_video_time,
        sync_video_frame=sync_video_frame,
        fps=fps,
        changed_video_time=changed_video_time,
    )

    print("computed VIDEO_TIME_OFFSET:", f"{resolved_offset:.9f}")
    print("video:", video_path)
    print("controls:", controls_path)
    print("out:", output_path)

    render_overlay(
        video_path=video_path,
        jsonl_path=controls_path,
        output_path=output_path,
        steamid=steamid,
        name=name,
        video_time_offset=resolved_offset,
        speed_threshold=speed_threshold,
        max_seconds=max_seconds,
    )
    return resolved_offset


def render_overlay(
    video_path,
    jsonl_path,
    output_path,
    steamid=None,
    name=None,
    video_time_offset=0.0,
    anchor_video_frame=None,
    anchor_demo_time=None,
    speed_threshold=20.0,
    max_seconds=None,
):
    df = load_controls_data(jsonl_path)
    df = choose_player(df, steamid=steamid, name=name)
    df = infer_keys_for_df(df, speed_threshold=speed_threshold)

    print("Selected player:")
    print("  name:", df["name"].iloc[0])
    print("  steamid:", df["steamid"].iloc[0])
    print("  records:", len(df))
    print("  demo time:", float(df["time_sec"].min()), "->", float(df["time_sec"].max()))

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if fps <= 0:
        raise RuntimeError("Invalid video FPS.")

    video_time_offset = resolve_video_time_offset(
        video_time_offset=video_time_offset,
        fps=fps,
        anchor_video_frame=anchor_video_frame,
        anchor_demo_time=anchor_demo_time,
    )
    if anchor_video_frame is not None:
        anchor_video_time = float(anchor_video_frame) / float(fps)
        print(
            "  sync anchor:",
            f"video_frame={anchor_video_frame}",
            f"video_time={anchor_video_time:.9f}s",
            f"demo_time={float(anchor_demo_time):.9f}s",
        )
    print("  video_time_offset:", video_time_offset)

    if max_seconds is not None:
        total_frames = min(total_frames, int(max_seconds * fps))

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(output_path), fourcc, fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError(f"Cannot create output video: {output_path}")

    demo_times = df["time_sec"].to_numpy(dtype=np.float64)

    pbar = tqdm(total=total_frames)
    frame_idx = 0

    while frame_idx < total_frames:
        ok, frame = cap.read()
        if not ok:
            break

        video_t = frame_idx / fps
        demo_t = video_t + video_time_offset

        idx = nearest_indices(demo_times, np.array([demo_t], dtype=np.float64))[0]
        row = df.iloc[idx]
        previous_row = df.iloc[idx - 1] if idx > 0 else None

        # Top info
        draw_text(frame, f"video_t={video_t:.3f}s  demo_t={demo_t:.3f}s", (24, 36), scale=0.65)
        draw_text(frame, f"tick={int(row['tick'])}  time={float(row['time_sec']):.3f}s", (24, 66), scale=0.65)
        draw_text(frame, f"{row['name']}  team={row['team']}  alive={row['is_alive']}", (24, 96), scale=0.65)

        # Keyboard
        draw_keyboard_overlay(frame, str(row["keys"]), origin=(80, 165))
        draw_text(frame, f"keys: {row['keys'] if row['keys'] else '-'}", (24, 260), scale=0.65)
        draw_extra_actions_overlay(frame, row, origin=(24, 286))

        # Position / view text
        draw_text(frame, f"pos=({row['x']:.1f}, {row['y']:.1f}, {row['z']:.1f})", (24, 390), scale=0.6)
        draw_text(frame, f"pitch={row['pitch']:+.3f}  yaw={row['yaw']:+.3f}", (24, 418), scale=0.6)
        draw_text(frame, f"speed2d={row['speed_2d']:.1f}", (24, 446), scale=0.6)

        # Mouse delta axis
        draw_mouse_delta_axis(
            frame,
            delta_yaw=float(row["delta_yaw"]),
            delta_pitch=float(row["delta_pitch"]),
            origin=(width - 150, 155),
            scale=20.0,
            max_len=80,
        )
        draw_weapon_overlay(
            frame,
            row,
            previous_row=previous_row,
            origin=(width - 280, 310),
        )

        # Mini-map position
        draw_position_minimap(
            frame,
            df,
            idx,
            rect=(width - 280, height - 280, width - 30, height - 30),
        )

        # Recent strips
        draw_angle_strip(
            frame,
            df,
            idx,
            rect=(30, height - 180, 360, height - 105),
            field="delta_yaw",
            label="delta_yaw",
            value_scale=5.0,
        )
        draw_angle_strip(
            frame,
            df,
            idx,
            rect=(30, height - 90, 360, height - 15),
            field="pitch",
            label="pitch",
            value_scale=None,
        )

        writer.write(frame)

        frame_idx += 1
        pbar.update(1)

    pbar.close()
    cap.release()
    writer.release()

    print("Saved:", output_path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", default=DEFAULT_VIDEO, help="Input MP4 video")
    parser.add_argument("--controls", "--jsonl", dest="controls", default=DEFAULT_CONTROLS,
                        help="CSGO parsed JSONL or movement CSV")
    parser.add_argument("--out", default=DEFAULT_OUTPUT, help="Output MP4")
    parser.add_argument("--steamid", default=None, help="Player SteamID64")
    parser.add_argument("--name", default=None, help="Player name")
    parser.add_argument("--video-time-offset", type=float, default=None,
                        help="demo_time = video_time + offset. Use this to align video and demo.")
    parser.add_argument("--sync-demo-time", type=float, default=DEFAULT_SYNC_DEMO_TIME,
                        help="Demo time in seconds to align to the video sync point.")
    parser.add_argument("--sync-tick", type=int, default=None,
                        help="Demo tick to align when --sync-demo-time is not set.")
    parser.add_argument("--tick-rate", type=float, default=DEFAULT_TICK_RATE,
                        help="Demo tick rate used with --sync-tick.")
    parser.add_argument("--sync-video-time", type=float, default=None,
                        help="Video time in seconds to align to the demo sync point.")
    parser.add_argument("--sync-video-frame", type=int, default=None,
                        help="Video frame index to align to the demo sync point.")
    parser.add_argument("--fps", type=float, default=None,
                        help="FPS used with --sync-video-frame; read from video when omitted.")
    parser.add_argument("--auto-find-change-frame", dest="auto_find_change_frame", action="store_true", default=True,
                        help="Find the first changed input-video frame and use it as the video sync point.")
    parser.add_argument("--no-auto-find-change-frame", dest="auto_find_change_frame", action="store_false",
                        help="Disable automatic changed-frame sync detection.")
    parser.add_argument("--change-threshold", type=float, default=3.0,
                        help="Mean absolute adjacent-frame difference threshold.")
    parser.add_argument("--change-min-frame", type=int, default=0,
                        help="First frame index considered by changed-frame detection.")
    parser.add_argument("--change-max-frames", type=int, default=None,
                        help="Maximum frames to scan for changed-frame detection.")
    parser.add_argument("--anchor-video-frame", type=int, default=None,
                        help="Legacy alias for --sync-video-frame.")
    parser.add_argument("--anchor-demo-time", type=float, default=None,
                        help="Legacy alias for --sync-demo-time.")
    parser.add_argument("--speed-threshold", type=float, default=20.0,
                        help="Movement speed threshold for inferred WASD.")
    parser.add_argument("--max-seconds", type=float, default=30.0,
                        help="Only render first N seconds for quick test.")
    args = parser.parse_args()

    sync_video_frame = args.sync_video_frame
    if sync_video_frame is None:
        sync_video_frame = args.anchor_video_frame
    sync_demo_time = args.sync_demo_time
    if args.anchor_demo_time is not None:
        sync_demo_time = args.anchor_demo_time

    run_pipeline(
        video_path=args.video,
        controls_path=args.controls,
        output_path=args.out,
        steamid=args.steamid,
        name=args.name,
        video_time_offset=args.video_time_offset,
        sync_demo_time=sync_demo_time,
        sync_tick=args.sync_tick,
        tick_rate=args.tick_rate,
        sync_video_time=args.sync_video_time,
        sync_video_frame=sync_video_frame,
        fps=args.fps,
        auto_find_change_frame=args.auto_find_change_frame,
        change_threshold=args.change_threshold,
        change_min_frame=args.change_min_frame,
        change_max_frames=args.change_max_frames,
        speed_threshold=args.speed_threshold,
        max_seconds=args.max_seconds,
    )


if __name__ == "__main__":
    main()
