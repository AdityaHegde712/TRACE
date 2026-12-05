"""Weight transfer from AttFuse checkpoint into PointPillarWhere2comm."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from trace_v2x.shims import apply_opencood_shims

if TYPE_CHECKING:
    from torch import Tensor

WARM_START_PREFIXES: tuple[str, ...] = ("pillar_vfe.", "scatter.", "backbone.")


@dataclass(frozen=True, slots=True)
class WarmStartReport:
    """Structured summary of backbone weight transfer."""

    source_checkpoint: str
    target_config: str
    transferred_keys: list[str]
    skipped_keys: list[str]
    target_new_keys: list[str]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary."""
        return asdict(self)


def transfer_backbone_weights(
    src_state: Mapping[str, Tensor],
    dst_state: Mapping[str, Tensor],
    prefixes: tuple[str, ...] = WARM_START_PREFIXES,
) -> tuple[dict[str, Tensor], WarmStartReport]:
    """Copy matching backbone/VFE tensors from src_state into a copy of dst_state."""
    merged: dict[str, Tensor] = {}
    transferred: list[str] = []
    skipped: list[str] = []
    target_new: list[str] = []

    for key, dst_tensor in dst_state.items():
        if key in src_state:
            src_tensor = src_state[key]
            if key.startswith(prefixes) and src_tensor.shape == dst_tensor.shape:
                merged[key] = src_tensor.detach().clone()
                transferred.append(key)
            else:
                merged[key] = dst_tensor.detach().clone()
                skipped.append(key)
        else:
            merged[key] = dst_tensor.detach().clone()
            target_new.append(key)

    for key in src_state:
        if key not in dst_state:
            skipped.append(key)

    report = WarmStartReport(
        source_checkpoint="",
        target_config="",
        transferred_keys=transferred,
        skipped_keys=skipped,
        target_new_keys=target_new,
    )
    return merged, report


def build_warm_start_checkpoint(
    attfuse_ckpt_path: Path,
    where2comm_config_path: Path,
    out_ckpt_path: Path,
    opencood_root: Path | None = None,
) -> WarmStartReport:
    """Load AttFuse weights, transfer matching backbone layers to Where2comm, and save checkpoint."""
    if not attfuse_ckpt_path.exists():
        raise FileNotFoundError(f"AttFuse checkpoint not found: {attfuse_ckpt_path}")
    if not where2comm_config_path.exists():
        raise FileNotFoundError(f"Where2comm config not found: {where2comm_config_path}")

    apply_opencood_shims(opencood_root)
    import torch
    from opencood.hypes_yaml import yaml_utils
    from opencood.tools import train_utils

    hypes = yaml_utils.load_yaml(str(where2comm_config_path))
    model = train_utils.create_model(hypes)
    src_state = torch.load(str(attfuse_ckpt_path), map_location="cpu", weights_only=False)
    merged, base_report = transfer_backbone_weights(src_state, model.state_dict())

    model.load_state_dict(merged, strict=True)
    out_ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), str(out_ckpt_path))

    report = WarmStartReport(
        source_checkpoint=str(attfuse_ckpt_path),
        target_config=str(where2comm_config_path),
        transferred_keys=base_report.transferred_keys,
        skipped_keys=base_report.skipped_keys,
        target_new_keys=base_report.target_new_keys,
    )
    report_path = out_ckpt_path.with_suffix(".report.json")
    report_path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    return report
