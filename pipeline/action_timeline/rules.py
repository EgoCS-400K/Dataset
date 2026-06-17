"""Shared action display and protection rules."""

from __future__ import annotations

from typing import Any


ACTION_COLORS = {
    "fire_burst": "#dd4b63",
    "weapon_fire": "#dd4b63",
    "weapon_fire.shot_recovery": "#dd4b63",
    "throw_grenade": "#d7942d",
    "grenade.throw_prepare": "#d7942d",
    "grenade.prepare_cancel": "#c96335",
    "grenade_flight": "#b6782d",
    "grenade.flight": "#b6782d",
    "grenade_effect": "#7c8d45",
    "grenade.effect": "#7c8d45",
    "switch_weapon": "#2f8fd0",
    "weapon_switch.draw": "#2f8fd0",
    "weapon_inspect": "#57a5a2",
    "weapon_inspect.inspect": "#57a5a2",
    "weapon_reload": "#8d6bd1",
    "weapon_reload.reload": "#8d6bd1",
    "secondary_attack": "#40a36f",
    "sniper": "#b35fc9",
    "sniper.scope_enter": "#b35fc9",
    "sniper.scope_exit": "#6f72cf",
    "sniper.scope_zoom_change": "#8f5cc9",
    "movement": "#7a8794",
    "movement.airborne": "#7a8794",
    "movement.duck_transition": "#5f8f86",
    "movement.duck_down": "#4f9f8f",
    "movement.duck_up": "#7aa96a",
    "movement.duck_quick": "#3d8c78",
    "player_state": "#8e9aaa",
    "player_state.duck": "#8e9aaa",
    "melee": "#d65c3a",
    "melee.light_attack": "#d65c3a",
    "melee.heavy_attack": "#9b3a63",
    "mixed": "#8d6bd1",
}


DISPLAY_LABELS = {
    "grenade.throw_prepare": "throw prepare",
    "grenade.prepare_cancel": "throw cancel",
    "grenade.flight": "grenade flight",
    "grenade.effect": "grenade effect",
    "melee.light_attack": "knife light",
    "melee.heavy_attack": "knife heavy",
    "movement.airborne": "airborne",
    "movement.duck_transition": "duck transition",
    "movement.duck_down": "duck down",
    "movement.duck_up": "stand up",
    "movement.duck_quick": "quick duck",
    "player_state.duck": "crouched",
    "sniper.scope_enter": "scope in",
    "sniper.scope_exit": "scope out",
    "sniper.scope_zoom_change": "scope zoom",
    "weapon_fire.shot_recovery": "shot",
    "weapon_inspect.inspect": "inspect",
    "weapon_reload.reload": "reload",
    "weapon_switch.draw": "switch",
}


def action_display_key(action_or_kind: dict[str, Any] | str) -> str:
    if isinstance(action_or_kind, str):
        return action_or_kind
    action_type = str(action_or_kind.get("actionType") or action_or_kind.get("type") or "")
    subtype = str(action_or_kind.get("subtype") or "")
    if action_type and subtype:
        return f"{action_type}.{subtype}"
    return str(action_or_kind.get("kind") or "")


def action_color(action_or_kind: dict[str, Any] | str) -> str:
    if isinstance(action_or_kind, str):
        return ACTION_COLORS.get(action_or_kind, ACTION_COLORS["mixed"])
    display_key = action_display_key(action_or_kind)
    kind = str(action_or_kind.get("kind") or "")
    return ACTION_COLORS.get(display_key, ACTION_COLORS.get(kind, ACTION_COLORS["mixed"]))


def display_action_label(action: dict[str, Any], default: str = "") -> str:
    return DISPLAY_LABELS.get(action_display_key(action), default)


def short_action_label(action: dict[str, Any]) -> str:
    display_label = display_action_label(action)
    if display_label:
        return display_label
    kind = action.get("kind", "")
    if kind == "switch_weapon":
        return "switch"
    if kind == "fire_burst":
        shots = action.get("shots")
        return f"fire x{shots}" if shots else "fire"
    if kind == "throw_grenade":
        return f"throw {action.get('weapon') or 'grenade'}"
    if kind == "secondary_attack":
        return "secondary"
    if kind == "weapon_fire":
        return "shot"
    if kind == "grenade_flight":
        return "flight"
    if kind == "grenade_effect":
        return "effect"
    if kind == "weapon_inspect":
        return "inspect"
    if kind == "weapon_reload":
        return "reload"
    if kind == "movement":
        return str(action.get("subtype") or "airborne")
    if kind == "melee":
        return str(action.get("subtype") or "melee").replace("_", " ")
    if kind == "sniper":
        return str(action.get("subtype") or "sniper").replace("_", " ")
    return str(action.get("label") or kind or "action")
