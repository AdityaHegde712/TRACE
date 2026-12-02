"""Track A GPU scene exporter for the TRACE V2X interactive concept demo."""

from __future__ import annotations

import base64
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np

from trace_v2x.bev_render import project_boxes_3d_to_bev
from trace_v2x.metrics import tensor_payload_kb
from trace_v2x.shims import apply_opencood_shims

DEFAULT_BASELINE1_EVAL_DIR = Path("artifacts/test_split_eval_noglobalsort")
DEFAULT_BASELINE2_EVAL_DIR = Path("artifacts/baseline2_eval_noglobalsort")
DEFAULT_TOWNS_TEST_DIR = Path("data/opv2v/test_splits/default_towns")
CULVER_CITY_TEST_DIR = Path("data/opv2v/test_splits/culver_city")
DEFAULT_WHERE2COMM_CKPT = Path("artifacts/where2comm_full_ckpt/net_epoch17.pth")
DEFAULT_WHERE2COMM_CFG = Path("artifacts/where2comm_full_ckpt/config.yaml")
DEFAULT_LATE_FUSION_CKPT_DIR = Path("data/checkpoints/late_fusion/pointpillar_late_fusion")


@dataclass(frozen=True, slots=True)
class OperatingPointSpec:
    """Definition of one operating point in the 6-point demo matrix."""

    key: str
    model_name: str
    comm_thre: float | None
    eval_subdir: str
    source_root: str


OPERATING_POINTS: tuple[OperatingPointSpec, ...] = (
    OperatingPointSpec("no_fusion", "no_fusion", None, "no_fusion", "baseline2"),
    OperatingPointSpec("late_fusion", "late_fusion", None, "late_fusion", "baseline2"),
    OperatingPointSpec("attfuse", "attfuse", None, "attfuse", "baseline1"),
    OperatingPointSpec("where2comm_0.01", "where2comm", 0.01, "where2comm_e17_thre_0.01", "baseline1"),
    OperatingPointSpec("where2comm_0.05", "where2comm", 0.05, "where2comm_e17_thre_0.05", "baseline1"),
    OperatingPointSpec("where2comm_0.10", "where2comm", 0.10, "where2comm_e17_thre_0.10", "baseline1"),
)


def load_pareto_metrics(
    baseline1_dir: Path = DEFAULT_BASELINE1_EVAL_DIR,
    baseline2_dir: Path = DEFAULT_BASELINE2_EVAL_DIR,
) -> list[dict[str, Any]]:
    """Load the 12 non-redundant Pareto rows (6 operating points x 2 splits)."""
    rows: list[dict[str, Any]] = []
    for split in ("default_towns", "culver_city"):
        for spec in OPERATING_POINTS:
            root = baseline1_dir if spec.source_root == "baseline1" else baseline2_dir
            metrics_path = root / split / spec.eval_subdir / "metrics.json"
            if not metrics_path.exists():
                raise FileNotFoundError(f"Missing evaluation metrics file: {metrics_path}")
            records = json.loads(metrics_path.read_text(encoding="utf-8"))
            if not records:
                raise ValueError(f"Empty metrics list in {metrics_path}")
            rec = records[0]
            rows.append(
                {
                    "split": split,
                    "model": spec.model_name,
                    "comm_thre": spec.comm_thre,
                    "ap_50": round(float(rec["ap_50"]), 6),
                    "ap_70": round(float(rec["ap_70"]), 6),
                    "avg_kb_per_frame": round(float(rec["avg_kb_per_frame"]), 3),
                    "num_samples": int(rec["num_samples"]),
                }
            )
    return rows


def boxes_to_bev_list(boxes: Any) -> list[list[float]]:
    """Convert (N, 8, 3) or (N, 4, 2) boxes into [[x, y, dx, dy, yaw], ...]."""
    if boxes is None:
        return []
    arr = np.asarray(boxes, dtype=np.float32)
    if arr.size == 0:
        return []
    corners_2d = project_boxes_3d_to_bev(arr)
    result: list[list[float]] = []
    for poly in corners_2d:
        cx = float(poly[:, 0].mean())
        cy = float(poly[:, 1].mean())
        edge01 = poly[1] - poly[0]
        edge12 = poly[2] - poly[1]
        len01 = float(math.hypot(float(edge01[0]), float(edge01[1])))
        len12 = float(math.hypot(float(edge12[0]), float(edge12[1])))
        if len01 >= len12:
            dx, dy = len01, len12
            yaw = math.atan2(float(edge01[1]), float(edge01[0]))
        else:
            dx, dy = len12, len01
            yaw = math.atan2(float(edge12[1]), float(edge12[0]))
        result.append([round(cx, 3), round(cy, 3), round(dx, 3), round(dy, 3), round(yaw, 4)])
    return result


def downsample_lidar_xy(
    lidar_points: Any,
    max_points: int = 5000,
    x_range: tuple[float, float] = (-140.8, 140.8),
    y_range: tuple[float, float] = (-40.0, 40.0),
) -> list[list[float]]:
    """Filter LiDAR points to BEV bounds and deterministically cap point count."""
    if lidar_points is None:
        return []
    pts = np.asarray(lidar_points, dtype=np.float32)
    if pts.ndim != 2 or pts.shape[0] == 0 or pts.shape[1] < 2:
        return []
    mask = (
        (pts[:, 0] >= x_range[0])
        & (pts[:, 0] <= x_range[1])
        & (pts[:, 1] >= y_range[0])
        & (pts[:, 1] <= y_range[1])
    )
    filtered = pts[mask, :2]
    if filtered.shape[0] == 0:
        return []
    if filtered.shape[0] > max_points:
        indices = np.linspace(0, filtered.shape[0] - 1, num=max_points, dtype=np.int64)
        filtered = filtered[indices]
    return [[round(float(x), 2), round(float(y), 2)] for x, y in filtered]


def downsample_conf_heatmap(
    conf_map: Any,
    target_hw: tuple[int, int] = (24, 64),
) -> list[list[float]]:
    """Downsample a 2D confidence heatmap into a compact [H, W] float grid."""
    if conf_map is None:
        return []
    arr = np.asarray(conf_map, dtype=np.float32)
    if arr.ndim != 2 or arr.size == 0:
        return []
    src_h, src_w = arr.shape
    tgt_h, tgt_w = target_hw
    row_bins = np.array_split(np.arange(src_h), min(tgt_h, src_h))
    col_bins = np.array_split(np.arange(src_w), min(tgt_w, src_w))
    grid: list[list[float]] = []
    for r_idx in row_bins:
        row_vals: list[float] = []
        sub_rows = arr[r_idx, :]
        for c_idx in col_bins:
            val = float(np.max(sub_rows[:, c_idx]))
            row_vals.append(round(max(0.0, min(1.0, val)), 3))
        grid.append(row_vals)
    return grid


def encode_camera0_jpeg_b64(
    pcd_or_frame_path: Path | str | None,
    size: tuple[int, int] = (480, 270),
    quality: int = 75,
) -> str | None:
    """Load `<timestamp>_camera0.png` next to an ego frame file and encode as JPEG data URI."""
    if pcd_or_frame_path is None:
        return None
    frame_path = Path(pcd_or_frame_path)
    cam_path = frame_path.with_name(f"{frame_path.stem}_camera0.png")
    if not cam_path.exists():
        return None
    from PIL import Image

    with Image.open(cam_path) as img:
        rgb = img.convert("RGB").resize(size, Image.Resampling.BILINEAR)
        buf = BytesIO()
        rgb.save(buf, format="JPEG", quality=quality, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _resolve_ego_frame_path(dataset: Any, frame_idx: int) -> Path | None:
    """Resolve ego `.pcd`/`.yaml` path for `frame_idx` from an OpenCOOD scenario_database."""
    scenario_db = getattr(dataset, "scenario_database", None)
    if not scenario_db:
        return None
    scenario_entry = scenario_db[0]
    for cav_data in scenario_entry.values():
        if isinstance(cav_data, dict) and cav_data.get("ego"):
            timestamps = [k for k in cav_data if k != "ego"]
            if 0 <= frame_idx < len(timestamps):
                frame_meta = cav_data[timestamps[frame_idx]]
                if isinstance(frame_meta, dict):
                    raw = frame_meta.get("lidar") or frame_meta.get("yaml")
                    return Path(raw) if raw else None
    return None


def _resolve_scenario_name(split_dir: Path, requested: str | None) -> str:
    if requested:
        candidate = split_dir / requested
        if not candidate.exists():
            raise FileNotFoundError(f"Scenario not found: {candidate}")
        return requested
    scenarios = sorted(p.name for p in split_dir.iterdir() if p.is_dir())
    if not scenarios:
        raise FileNotFoundError(f"No scenario directories found in {split_dir}")
    return scenarios[0]


def _run_spec_on_scenario(
    spec: OperatingPointSpec,
    split_dir: Path,
    scenario_id: str,
    frames_per_split: int,
    where2comm_ckpt: Path,
    where2comm_config: Path,
    device_name: str,
    collect_camera0: bool = False,
) -> tuple[list[list[list[float]]], list[list[list[float]]], list[dict[str, Any]], list[str | None]]:
    import torch

    from trace_v2x.runner import (
        _build_dataset_and_loader,
        _load_model_for_eval,
        _run_single_batch_inference,
        _scenario_validate_dir,
        _to_numpy,
        resolve_checkpoint_dir,
    )

    apply_opencood_shims()
    from opencood.tools import inference_utils, train_utils

    device = torch.device(device_name if torch.cuda.is_available() else "cpu")
    if spec.model_name == "where2comm":
        cfg, ckpt = where2comm_config, where2comm_ckpt
    elif spec.model_name in ("no_fusion", "late_fusion"):
        cfg, ckpt = resolve_checkpoint_dir(DEFAULT_LATE_FUSION_CKPT_DIR)
    else:
        cfg, ckpt = None, None
    hypes, model = _load_model_for_eval(
        model_name=spec.model_name,
        config_path=cfg,
        checkpoint_path=ckpt,
        comm_thre=spec.comm_thre,
        device=device,
    )

    captured: dict[str, Any] = {}
    hook_handles = []

    def _scatter_hook(_mod: Any, _inp: Any, out: dict[str, Any]) -> None:
        if "spatial_features" in out:
            captured["spatial_features"] = out["spatial_features"].detach()

    hook_handles.append(model.scatter.register_forward_hook(_scatter_hook))

    if hasattr(model, "fusion_net") and hasattr(model.fusion_net, "naive_communication"):
        def _comm_hook(_mod: Any, inp: Any, out: Any) -> None:
            batch_conf = inp[0]
            if batch_conf:
                conf_map, _ = batch_conf[0].sigmoid().max(dim=1)
                captured["conf_map"] = conf_map[0].detach()
            captured["comm_rate"] = float(out[1].detach().cpu().item())

        hook_handles.append(model.fusion_net.naive_communication.register_forward_hook(_comm_hook))

    lidar_frames: list[list[list[float]]] = []
    gt_frames: list[list[list[float]]] = []
    pred_frames: list[dict[str, Any]] = []
    camera0_frames: list[str | None] = []

    try:
        with _scenario_validate_dir(split_dir, scenario_id) as active_val_dir:
            dataset, loader = _build_dataset_and_loader(
                hypes,
                active_val_dir,
                visualize=True,
                num_workers=0,
            )
            for idx, batch_data in enumerate(loader):
                if idx >= frames_per_split:
                    break
                captured.clear()
                with torch.no_grad():
                    batch_data = train_utils.to_device(batch_data, device)
                    pred_box_tensor, _pred_score, gt_box_tensor, direct_kb = _run_single_batch_inference(
                        spec.model_name,
                        batch_data,
                        model,
                        dataset,
                        inference_utils,
                    )

                if direct_kb is not None:
                    kb = float(direct_kb)
                else:
                    record_len = int(batch_data["ego"]["record_len"][0].item())
                    collaborators = max(record_len - 1, 0)
                    spatial_feat = captured.get("spatial_features")
                    comm_rate = captured.get("comm_rate", 1.0)
                    kb = (
                        tensor_payload_kb(spatial_feat[0], comm_rate=comm_rate, num_collaborators=collaborators)
                        if spatial_feat is not None
                        else 0.0
                    )

                origin_lidar = batch_data["ego"].get("origin_lidar")
                lidar_np = _to_numpy(origin_lidar[0]) if origin_lidar is not None else np.zeros((0, 4), dtype=np.float32)
                lidar_frames.append(downsample_lidar_xy(lidar_np))
                gt_frames.append(boxes_to_bev_list(_to_numpy(gt_box_tensor)))
                camera0_frames.append(
                    encode_camera0_jpeg_b64(_resolve_ego_frame_path(dataset, idx)) if collect_camera0 else None
                )

                pred_entry: dict[str, Any] = {
                    "boxes": boxes_to_bev_list(_to_numpy(pred_box_tensor)),
                    "kb_per_frame": round(kb, 3),
                }
                if "conf_map" in captured:
                    pred_entry["conf_heatmap"] = downsample_conf_heatmap(_to_numpy(captured["conf_map"]))
                pred_frames.append(pred_entry)
    finally:
        for handle in hook_handles:
            handle.remove()

    return lidar_frames, gt_frames, pred_frames, camera0_frames


def export_demo_bundle(
    out_path: Path = Path("artifacts/demo_bundle/demo_data.json"),
    frames_per_split: int = 20,
    default_towns_dir: Path = DEFAULT_TOWNS_TEST_DIR,
    culver_city_dir: Path = CULVER_CITY_TEST_DIR,
    default_scenario: str | None = None,
    culver_scenario: str | None = None,
    where2comm_ckpt: Path = DEFAULT_WHERE2COMM_CKPT,
    where2comm_config: Path = DEFAULT_WHERE2COMM_CFG,
    baseline1_dir: Path = DEFAULT_BASELINE1_EVAL_DIR,
    baseline2_dir: Path = DEFAULT_BASELINE2_EVAL_DIR,
    device_name: str = "cuda",
) -> Path:
    """Export real OPV2V/test BEV frames, heatmaps, and Pareto metrics to demo_data.json."""
    pareto_metrics = load_pareto_metrics(baseline1_dir=baseline1_dir, baseline2_dir=baseline2_dir)

    split_configs = {
        "default_towns": (default_towns_dir, _resolve_scenario_name(default_towns_dir, default_scenario)),
        "culver_city": (culver_city_dir, _resolve_scenario_name(culver_city_dir, culver_scenario)),
    }

    scenarios_payload: dict[str, Any] = {}
    for split, (split_dir, scenario_id) in split_configs.items():
        frames_data: list[dict[str, Any]] = []
        for spec_idx, spec in enumerate(OPERATING_POINTS):
            lidar_frames, gt_frames, pred_frames, camera0_frames = _run_spec_on_scenario(
                spec=spec,
                split_dir=split_dir,
                scenario_id=scenario_id,
                frames_per_split=frames_per_split,
                where2comm_ckpt=where2comm_ckpt,
                where2comm_config=where2comm_config,
                device_name=device_name,
                collect_camera0=(spec_idx == 0),
            )
            if not frames_data:
                frames_data = [
                    {
                        "frame_idx": idx,
                        "lidar_xy": lidar_frames[idx],
                        "gt_boxes": gt_frames[idx],
                        "camera0_b64": camera0_frames[idx],
                        "predictions": {},
                    }
                    for idx in range(len(pred_frames))
                ]
            for idx, pred_entry in enumerate(pred_frames):
                if not frames_data[idx]["lidar_xy"] and lidar_frames[idx]:
                    frames_data[idx]["lidar_xy"] = lidar_frames[idx]
                frames_data[idx]["predictions"][spec.key] = pred_entry

        scenarios_payload[split] = {
            "scenario_id": scenario_id,
            "frames": frames_data,
        }

    bundle = {
        "metadata": {
            "generated_at": datetime.now(UTC).isoformat(),
            "splits": ["default_towns", "culver_city"],
            "models": [spec.key for spec in OPERATING_POINTS],
        },
        "pareto_metrics": pareto_metrics,
        "scenarios": scenarios_payload,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bundle, separators=(",", ":")) + "\n", encoding="utf-8")
    return out_path
