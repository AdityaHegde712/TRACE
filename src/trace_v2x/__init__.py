"""TRACE V2X headless evaluation and warm-start package."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

__all__ = [
    "EvalRecord",
    "WarmStartReport",
    "compute_payload_kb",
    "render_bev_frame",
    "transfer_backbone_weights",
]

from trace_v2x.bev_render import render_bev_frame
from trace_v2x.metrics import EvalRecord, compute_payload_kb

if TYPE_CHECKING:
    from trace_v2x.warm_start import WarmStartReport, transfer_backbone_weights


def __getattr__(name: str) -> Any:
    if name in ("WarmStartReport", "transfer_backbone_weights"):
        from trace_v2x import warm_start

        return getattr(warm_start, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
