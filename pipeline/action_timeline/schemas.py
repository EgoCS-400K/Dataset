"""Lightweight schemas for action modeling outputs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ActionModel:
    original_actions: list[dict[str, Any]]
    original_action_lanes: list[list[dict[str, Any]]]
    protected_chains: list[dict[str, Any]]
    protected_chain_spans: list[Any] = field(repr=False)

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "originalActions": self.original_actions,
            "originalActionLanes": self.original_action_lanes,
            "protectedChains": self.protected_chains,
            "protectedChainSpans": self.protected_chain_spans,
        }

