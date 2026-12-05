"""Tests for trace_v2x.metrics."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from trace_v2x.metrics import (
    EvalRecord,
    compute_payload_kb,
    late_fusion_payload_kb,
    tensor_payload_kb,
    write_metrics_csv,
    write_metrics_json,
)


def test_compute_payload_kb_full_feature_map() -> None:
    # (1, 256, 100, 352) float32 -> 256 * 100 * 352 * 4 / 1024 = 35200.0 KB
    kb = compute_payload_kb((256, 100, 352), element_size=4, comm_rate=1.0, num_collaborators=1)
    assert kb == pytest.approx(35200.0)


def test_compute_payload_kb_scales_with_comm_rate_and_collaborators() -> None:
    kb = compute_payload_kb((256, 100, 352), element_size=4, comm_rate=0.25, num_collaborators=2)
    assert kb == pytest.approx(17600.0)


def test_compute_payload_kb_zero_collaborators_returns_zero() -> None:
    assert compute_payload_kb((256, 100, 352), element_size=4, comm_rate=1.0, num_collaborators=0) == 0.0


def test_tensor_payload_kb_duck_typed() -> None:
    class _FakeTensor:
        def numel(self) -> int:
            return 1024

        def element_size(self) -> int:
            return 4

    assert tensor_payload_kb(_FakeTensor(), comm_rate=0.5, num_collaborators=3) == pytest.approx(6.0)


def test_write_metrics_json_and_csv(tmp_path: Path) -> None:
    records = [
        EvalRecord(
            model_name="attfuse",
            comm_thre=None,
            ap_30=0.96,
            ap_50=0.95,
            ap_70=0.89,
            avg_kb_per_frame=35200.0,
            num_samples=10,
            scenario="2021_08_20_21_48_35",
        ),
        EvalRecord(
            model_name="where2comm",
            comm_thre=0.01,
            ap_30=0.90,
            ap_50=0.88,
            ap_70=0.80,
            avg_kb_per_frame=1200.5,
            num_samples=10,
            scenario="2021_08_20_21_48_35",
        ),
    ]

    json_path = write_metrics_json(records, tmp_path / "metrics.json")
    csv_path = write_metrics_csv(records, tmp_path / "metrics.csv")

    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(loaded) == 2
    assert loaded[0]["model_name"] == "attfuse"
    assert loaded[1]["comm_thre"] == pytest.approx(0.01)

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    assert rows[0]["model_name"] == "attfuse"
    assert float(rows[0]["ap_50"]) == pytest.approx(0.95)
    assert float(rows[1]["avg_kb_per_frame"]) == pytest.approx(1200.5)


def test_late_fusion_payload_kb_counts_collaborator_boxes_only() -> None:
    torch = pytest.importorskip("torch")

    # sigmoid(0.0) = 0.5 > 0.20 (counts); sigmoid(-5.0) ~= 0.0067 <= 0.20 (ignored)
    ego_psm = torch.tensor([[[[5.0, 5.0]]]])  # ego must be excluded from tx payload
    cav1_psm = torch.tensor([[[[5.0, -5.0], [5.0, -5.0]]]])  # 2 boxes above 0.20
    cav2_psm = torch.tensor([[[[-5.0, -5.0]]]])  # 0 boxes above 0.20
    output_dict = {
        "ego": {"psm": ego_psm},
        "cav_1": {"psm": cav1_psm},
        "cav_2": {"psm": cav2_psm},
    }
    # 2 boxes * 8 float32 (7 box coords + 1 score) * 4 bytes / 1024 = 64 / 1024 = 0.0625 KiB
    assert late_fusion_payload_kb(output_dict, score_threshold=0.20) == pytest.approx(0.0625)


def test_late_fusion_payload_kb_ego_only_returns_zero() -> None:
    torch = pytest.importorskip("torch")

    output_dict = {"ego": {"psm": torch.tensor([[[[5.0]]]])}}
    assert late_fusion_payload_kb(output_dict, score_threshold=0.20) == 0.0
