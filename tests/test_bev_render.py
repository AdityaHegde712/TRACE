"""Tests for trace_v2x.bev_render."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from trace_v2x.bev_render import project_boxes_3d_to_bev, render_bev_frame


def test_project_boxes_3d_to_bev_from_8_corners() -> None:
    boxes_3d = np.zeros((2, 8, 3), dtype=np.float32)
    boxes_3d[0, :4, :2] = [[0, 0], [4, 0], [4, 2], [0, 2]]
    bev = project_boxes_3d_to_bev(boxes_3d)
    assert bev.shape == (2, 4, 2)
    assert np.allclose(bev[0, 1], [4.0, 0.0])


def test_project_boxes_3d_to_bev_accepts_2d_corners() -> None:
    boxes_2d = np.zeros((3, 4, 2), dtype=np.float32)
    bev = project_boxes_3d_to_bev(boxes_2d)
    assert bev.shape == (3, 4, 2)


def test_project_boxes_3d_to_bev_rejects_invalid_shape() -> None:
    with pytest.raises(ValueError, match="Expected box shape"):
        project_boxes_3d_to_bev(np.zeros((2, 7), dtype=np.float32))


def test_render_bev_frame_writes_png_with_heatmap(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    lidar = rng.uniform(-30.0, 30.0, size=(200, 4)).astype(np.float32)
    gt = np.array([[[0, 0, 0], [4, 0, 0], [4, 2, 0], [0, 2, 0]] * 2], dtype=np.float32)
    pred = np.array([[[0.5, 0.2, 0], [4.5, 0.2, 0], [4.5, 2.2, 0], [0.5, 2.2, 0]] * 2], dtype=np.float32)
    conf_map = rng.uniform(0.0, 1.0, size=(50, 176)).astype(np.float32)

    out_png = tmp_path / "bev_0000.png"
    saved = render_bev_frame(
        lidar_points=lidar,
        gt_boxes=gt,
        pred_boxes=pred,
        out_path=out_png,
        confidence_map=conf_map,
        title="Smoke BEV",
    )

    assert saved == out_png
    assert out_png.exists()
    assert out_png.stat().st_size > 1000
