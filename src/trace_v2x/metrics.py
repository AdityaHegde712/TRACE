"""Metrics dataclasses, communication payload sizing, and JSON/CSV writers."""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class EvalRecord:
    """Single-run Baseline 1 evaluation summary."""

    model_name: str
    comm_thre: float | None
    ap_30: float
    ap_50: float
    ap_70: float
    avg_kb_per_frame: float
    num_samples: int
    scenario: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return asdict(self)


def compute_payload_kb(
    tensor_shape: Sequence[int],
    element_size: int = 4,
    comm_rate: float = 1.0,
    num_collaborators: int = 1,
) -> float:
    """Compute transmitted communication payload in KiB/frame."""
    if num_collaborators <= 0 or comm_rate <= 0.0:
        return 0.0
    numel = math.prod(tensor_shape)
    total_bytes = numel * element_size * float(comm_rate) * int(num_collaborators)
    return total_bytes / 1024.0


def tensor_payload_kb(
    tensor: Any,
    comm_rate: float = 1.0,
    num_collaborators: int = 1,
) -> float:
    """Compute transmitted communication payload in KiB/frame from a tensor."""
    if num_collaborators <= 0 or comm_rate <= 0.0:
        return 0.0
    total_bytes = int(tensor.numel()) * int(tensor.element_size()) * float(comm_rate) * int(num_collaborators)
    return total_bytes / 1024.0


def late_fusion_payload_kb(
    output_dict: dict[str, Any],
    score_threshold: float,
) -> float:
    """Compute transmitted 3D bounding-box payload in KiB/frame for late fusion."""
    import torch

    total_boxes = 0
    for cav_id, cav_out in output_dict.items():
        if cav_id == "ego":
            continue
        prob = torch.sigmoid(cav_out["psm"].permute(0, 2, 3, 1)).reshape(-1)
        total_boxes += int((prob > score_threshold).sum().item())
    # Each transmitted 3D box is 7 float32 coordinates + 1 float32 score = 32 bytes.
    return (total_boxes * 32) / 1024.0


def write_metrics_json(records: Sequence[EvalRecord], path: Path) -> Path:
    """Write evaluation records to a UTF-8 JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [record.to_dict() for record in records]
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def write_metrics_csv(records: Sequence[EvalRecord], path: Path) -> Path:
    """Write evaluation records to a UTF-8 CSV file with LF line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "model_name",
        "comm_thre",
        "ap_30",
        "ap_50",
        "ap_70",
        "avg_kb_per_frame",
        "num_samples",
        "scenario",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for record in records:
            writer.writerow(record.to_dict())
    return path
