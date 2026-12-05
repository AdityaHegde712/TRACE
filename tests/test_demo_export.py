"""Unit tests for Track A demo_export and CLI export-demo subcommand."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from trace_v2x.cli import build_parser
from trace_v2x.demo_export import (
    OPERATING_POINTS,
    boxes_to_bev_list,
    downsample_conf_heatmap,
    downsample_lidar_xy,
    encode_camera0_jpeg_b64,
    load_pareto_metrics,
)


def _write_metrics(path: Path, model_name: str, comm_thre: float | None, ap50: float, ap70: float, kb: float, n: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "model_name": model_name,
            "comm_thre": comm_thre,
            "ap_30": min(1.0, ap50 + 0.02),
            "ap_50": ap50,
            "ap_70": ap70,
            "avg_kb_per_frame": kb,
            "num_samples": n,
            "scenario": None,
        }
    ]
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_load_pareto_metrics_reads_12_rows(tmp_path: Path) -> None:
    b1 = tmp_path / "test_split_eval_noglobalsort"
    b2 = tmp_path / "baseline2_eval_noglobalsort"

    for split, n in (("default_towns", 2170), ("culver_city", 550)):
        _write_metrics(b2 / split / "no_fusion" / "metrics.json", "no_fusion", None, 0.78, 0.65, 0.0, n)
        _write_metrics(b2 / split / "late_fusion" / "metrics.json", "late_fusion", None, 0.85, 0.78, 2.1, n)
        _write_metrics(b1 / split / "attfuse" / "metrics.json", "attfuse", None, 0.90, 0.81, 55000.0, n)
        _write_metrics(b1 / split / "where2comm_e17_thre_0.01" / "metrics.json", "where2comm", 0.01, 0.84, 0.71, 31000.0, n)
        _write_metrics(b1 / split / "where2comm_e17_thre_0.05" / "metrics.json", "where2comm", 0.05, 0.84, 0.73, 1190.0, n)
        _write_metrics(b1 / split / "where2comm_e17_thre_0.10" / "metrics.json", "where2comm", 0.10, 0.79, 0.69, 279.0, n)

    rows = load_pareto_metrics(baseline1_dir=b1, baseline2_dir=b2)
    assert len(rows) == 12
    assert {(r["split"], r["model"], r["comm_thre"]) for r in rows} == {
        (s, m, t)
        for s in ("default_towns", "culver_city")
        for m, t in (
            ("no_fusion", None),
            ("late_fusion", None),
            ("attfuse", None),
            ("where2comm", 0.01),
            ("where2comm", 0.05),
            ("where2comm", 0.10),
        )
    }


def test_load_pareto_metrics_real_artifacts() -> None:
    b1 = Path("artifacts/test_split_eval_noglobalsort")
    b2 = Path("artifacts/baseline2_eval_noglobalsort")
    if not b1.exists() or not b2.exists():
        pytest.skip("Real evaluation artifacts not present")
    rows = load_pareto_metrics(baseline1_dir=b1, baseline2_dir=b2)
    assert len(rows) == 12
    for row in rows:
        assert row["split"] in ("default_towns", "culver_city")
        assert 0.0 <= row["ap_50"] <= 1.0
        assert 0.0 <= row["ap_70"] <= 1.0
        assert row["avg_kb_per_frame"] >= 0.0
        assert row["num_samples"] > 0


def test_boxes_to_bev_list_handles_8x3_and_4x2_and_empty() -> None:
    # Axis-aligned 4x2 box centered at (10, -5) with dx=4.0, dy=2.0
    box_4x2 = np.array(
        [[[12.0, -4.0], [8.0, -4.0], [8.0, -6.0], [12.0, -6.0]]],
        dtype=np.float32,
    )
    out_4x2 = boxes_to_bev_list(box_4x2)
    assert len(out_4x2) == 1
    x, y, dx, dy, yaw = out_4x2[0]
    assert math.isclose(x, 10.0, abs_tol=1e-4)
    assert math.isclose(y, -5.0, abs_tol=1e-4)
    assert math.isclose(dx, 4.0, abs_tol=1e-4)
    assert math.isclose(dy, 2.0, abs_tol=1e-4)
    assert math.isfinite(yaw)

    # 8x3 box with identical XY footprint
    box_8x3 = np.zeros((1, 8, 3), dtype=np.float32)
    box_8x3[0, :4, :2] = box_4x2[0]
    box_8x3[0, 4:, :2] = box_4x2[0]
    box_8x3[0, 4:, 2] = 1.5
    out_8x3 = boxes_to_bev_list(box_8x3)
    assert out_8x3 == out_4x2

    assert boxes_to_bev_list(np.zeros((0, 8, 3), dtype=np.float32)) == []
    assert boxes_to_bev_list(None) == []


def test_downsample_lidar_xy_bounds_and_cap() -> None:
    pts = np.array(
        [
            [0.0, 0.0, 0.0, 1.0],
            [200.0, 0.0, 0.0, 1.0],  # out of x_range
            [10.0, 50.0, 0.0, 1.0],  # out of y_range
        ]
        + [[float(i % 50), float((i % 20) - 10), 0.0, 1.0] for i in range(500)],
        dtype=np.float32,
    )
    sampled = downsample_lidar_xy(pts, max_points=100)
    assert 0 < len(sampled) <= 100
    for xy in sampled:
        assert len(xy) == 2
        assert -140.8 <= xy[0] <= 140.8
        assert -40.0 <= xy[1] <= 40.0


def test_downsample_conf_heatmap_shape_and_range() -> None:
    heatmap = np.linspace(0.0, 1.0, 100 * 352, dtype=np.float32).reshape(100, 352)
    grid = downsample_conf_heatmap(heatmap, target_hw=(20, 44))
    assert len(grid) == 20
    assert all(len(row) == 44 for row in grid)
    flat = [v for row in grid for v in row]
    assert min(flat) >= 0.0
    assert max(flat) <= 1.0


def test_cli_export_demo_parser_defaults() -> None:
    parser = build_parser()
    args = parser.parse_args(["export-demo", "--frames-per-split", "15", "--out", "artifacts/demo_bundle/out.json"])
    assert args.command == "export-demo"
    assert args.frames_per_split == 15
    assert args.out == Path("artifacts/demo_bundle/out.json")
    assert len(OPERATING_POINTS) == 6


def test_downsample_lidar_xy_default_cap_5000() -> None:
    pts = np.array(
        [[float(i % 100), float((i % 30) - 15), 0.0, 1.0] for i in range(6000)],
        dtype=np.float32,
    )
    sampled = downsample_lidar_xy(pts)
    assert len(sampled) == 5000


def test_encode_camera0_jpeg_b64_encodes_and_handles_missing(tmp_path: Path) -> None:
    import base64
    from io import BytesIO

    from PIL import Image

    pcd_path = tmp_path / "000068.pcd"
    pcd_path.write_text("", encoding="utf-8")
    assert encode_camera0_jpeg_b64(pcd_path) is None

    cam_path = tmp_path / "000068_camera0.png"
    Image.new("RGB", (800, 600), color=(30, 120, 200)).save(cam_path, format="PNG")

    uri = encode_camera0_jpeg_b64(pcd_path, size=(480, 270))
    assert uri is not None
    assert uri.startswith("data:image/jpeg;base64,")
    raw = base64.b64decode(uri.split(",", 1)[1])
    with Image.open(BytesIO(raw)) as img:
        assert img.format == "JPEG"
        assert img.size == (480, 270)
