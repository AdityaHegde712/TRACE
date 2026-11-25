"""Headless Matplotlib BEV renderer for LiDAR, GT/Pred boxes, and confidence maps."""

from __future__ import annotations

from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon


def project_boxes_3d_to_bev(boxes: np.ndarray) -> np.ndarray:
    """Project (N, 8, 3) or (N, 4, 2) boxes into (N, 4, 2) BEV XY polygons."""
    arr = np.asarray(boxes, dtype=np.float32)
    if arr.size == 0:
        return np.zeros((0, 4, 2), dtype=np.float32)
    if arr.ndim == 3 and arr.shape[1] == 8 and arr.shape[2] >= 2:
        return arr[:, :4, :2]
    if arr.ndim == 3 and arr.shape[1] == 4 and arr.shape[2] == 2:
        return arr
    raise ValueError(f"Expected box shape (N, 8, 3) or (N, 4, 2), got {arr.shape}")


def _draw_bev_boxes(ax: plt.Axes, boxes_2d: np.ndarray, color: str, label: str) -> None:
    for idx, poly in enumerate(boxes_2d):
        patch = Polygon(
            poly,
            closed=True,
            fill=False,
            edgecolor=color,
            linewidth=1.4,
            label=label if idx == 0 else None,
        )
        ax.add_patch(patch)


def render_bev_frame(
    lidar_points: np.ndarray,
    gt_boxes: np.ndarray | None,
    pred_boxes: np.ndarray | None,
    out_path: Path,
    confidence_map: np.ndarray | None = None,
    x_range: tuple[float, float] = (-140.8, 140.8),
    y_range: tuple[float, float] = (-40.0, 40.0),
    title: str | None = None,
) -> Path:
    """Render a headless BEV PNG with LiDAR points, GT (green), Pred (cyan), and optional heatmap."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(12, 4.2), facecolor="#121212")
    ax.set_facecolor("#121212")

    if confidence_map is not None:
        conf = np.asarray(confidence_map, dtype=np.float32)
        ax.imshow(
            conf,
            extent=[x_range[0], x_range[1], y_range[0], y_range[1]],
            origin="lower",
            cmap="inferno",
            alpha=0.45,
            aspect="auto",
        )

    pts = np.asarray(lidar_points, dtype=np.float32)
    if pts.ndim == 2 and pts.shape[0] > 0 and pts.shape[1] >= 2:
        ax.scatter(pts[:, 0], pts[:, 1], s=0.35, c="#8C96A0", alpha=0.55, rasterized=True)

    if gt_boxes is not None and len(gt_boxes) > 0:
        _draw_bev_boxes(ax, project_boxes_3d_to_bev(gt_boxes), color="#00FF66", label="GT")

    if pred_boxes is not None and len(pred_boxes) > 0:
        _draw_bev_boxes(ax, project_boxes_3d_to_bev(pred_boxes), color="#00E5FF", label="Pred")

    ax.set_xlim(x_range)
    ax.set_ylim(y_range)
    ax.set_aspect("equal", adjustable="box")
    ax.tick_params(colors="#CCCCCC", labelsize=8)
    for spine in ax.spines.values():
        spine.set_color("#333333")
    if title:
        ax.set_title(title, color="#EEEEEE", fontsize=10)
    if (gt_boxes is not None and len(gt_boxes) > 0) or (pred_boxes is not None and len(pred_boxes) > 0):
        ax.legend(loc="upper right", facecolor="#1E1E1E", edgecolor="#444444", labelcolor="#EEEEEE", fontsize=8)

    fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_path
