"""Headless OpenCOOD evaluation and warm-start verification runners."""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    import torch

from trace_v2x.bev_render import render_bev_frame
from trace_v2x.dataloader import build_dataloader
from trace_v2x.metrics import (
    EvalRecord,
    late_fusion_payload_kb,
    tensor_payload_kb,
    write_metrics_csv,
    write_metrics_json,
)
from trace_v2x.shims import apply_opencood_shims
from trace_v2x.warm_start import build_warm_start_checkpoint

DEFAULT_ATTFUSE_DIR = Path("data/checkpoints/attfuse/pointpillar_attentive_fusion/pointpillar_attentive_fusion")
DEFAULT_LATE_FUSION_DIR = Path("data/checkpoints/late_fusion")
DEFAULT_LATE_FUSION_CONFIG = Path("third_party/OpenCOOD/opencood/hypes_yaml/point_pillar_late_fusion.yaml")
DEFAULT_WHERE2COMM_CONFIG = Path("third_party/OpenCOOD/opencood/hypes_yaml/point_pillar_where2comm.yaml")
DEFAULT_VALIDATE_DIR = Path("data/opv2v/validate")


@contextmanager
def _scenario_validate_dir(validate_dir: Path, scenario: str | None) -> Iterator[Path]:
    """Yield validate_dir, or a temporary directory linked to a single scenario."""
    if not scenario:
        yield validate_dir
        return
    scenario_path = (validate_dir / scenario).resolve()
    if not scenario_path.exists():
        raise FileNotFoundError(f"Scenario folder not found: {scenario_path}")
    with tempfile.TemporaryDirectory(prefix="trace_v2x_val_") as tmp_dir:
        link_path = Path(tmp_dir) / scenario
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(scenario_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        yield Path(tmp_dir)


def _to_numpy(tensor: Any) -> np.ndarray:
    if tensor is None:
        return np.zeros((0,), dtype=np.float32)
    if isinstance(tensor, np.ndarray):
        return tensor
    return tensor.detach().cpu().numpy()


def _build_dataset_and_loader(
    hypes: dict[str, Any],
    validate_dir: Path,
    visualize: bool,
    num_workers: int = 0,
) -> tuple[Any, Any]:
    from opencood.data_utils.datasets import build_dataset

    hypes["validate_dir"] = str(validate_dir)
    dataset = build_dataset(hypes, visualize=visualize, train=False)
    loader = build_dataloader(
        dataset,
        batch_size=1,
        num_workers=num_workers,
        shuffle=False,
        drop_last=False,
        collate_fn_name="collate_batch_test",
    )
    return dataset, loader


def resolve_checkpoint_dir(checkpoint_dir: Path) -> tuple[Path | None, Path]:
    """Resolve config.yaml and checkpoint (.pth) from a checkpoint directory."""
    if not checkpoint_dir.exists():
        raise FileNotFoundError(f"Checkpoint directory not found: {checkpoint_dir}")
    cfg_path = checkpoint_dir / "config.yaml"
    resolved_cfg = cfg_path if cfg_path.exists() else None
    latest = checkpoint_dir / "latest.pth"
    if latest.exists():
        return resolved_cfg, latest
    candidates = sorted(checkpoint_dir.glob("*.pth"))
    if not candidates:
        raise FileNotFoundError(f"No .pth checkpoint found in: {checkpoint_dir}")
    return resolved_cfg, candidates[-1]


def _load_model_for_eval(
    model_name: str,
    config_path: Path | None,
    checkpoint_path: Path | None,
    comm_thre: float | None,
    device: torch.device,
) -> tuple[dict[str, Any], torch.nn.Module]:
    import torch
    from opencood.hypes_yaml import yaml_utils
    from opencood.tools import train_utils

    if model_name == "attfuse":
        cfg = config_path or (DEFAULT_ATTFUSE_DIR / "config.yaml")
        ckpt = checkpoint_path or (DEFAULT_ATTFUSE_DIR / "latest.pth")
    elif model_name == "where2comm":
        cfg = config_path or DEFAULT_WHERE2COMM_CONFIG
        ckpt = checkpoint_path
    elif model_name in ("no_fusion", "late_fusion"):
        dir_cfg: Path | None = None
        dir_ckpt: Path | None = None
        if checkpoint_path is None and DEFAULT_LATE_FUSION_DIR.exists():
            dir_cfg, dir_ckpt = resolve_checkpoint_dir(DEFAULT_LATE_FUSION_DIR)
        cfg = config_path or dir_cfg or DEFAULT_LATE_FUSION_CONFIG
        ckpt = checkpoint_path or dir_ckpt
    else:
        raise ValueError(f"Unsupported model_name: {model_name}")

    hypes = yaml_utils.load_yaml(str(cfg))
    if model_name == "where2comm" and comm_thre is not None:
        hypes["model"]["args"]["where2comm_fusion"]["communication"]["threshold"] = float(comm_thre)

    model = train_utils.create_model(hypes)
    if ckpt is not None:
        if not ckpt.exists():
            raise FileNotFoundError(f"Checkpoint not found: {ckpt}")
        state = torch.load(str(ckpt), map_location="cpu", weights_only=False)
        model.load_state_dict(state, strict=True)

    model.to(device)
    model.eval()
    return hypes, model


def _run_single_batch_inference(
    model_name: str,
    batch_data: dict[str, Any],
    model: Any,
    dataset: Any,
    inference_utils_mod: Any,
) -> tuple[Any, Any, Any, float | None]:
    """Run one-batch inference and return (pred_boxes, pred_score, gt_boxes, frame_kb)."""
    if model_name == "no_fusion":
        ego_only = {"ego": batch_data["ego"]}
        output_dict = {"ego": model(batch_data["ego"])}
        pred_box_tensor, pred_score, gt_box_tensor = dataset.post_process(ego_only, output_dict)
        return pred_box_tensor, pred_score, gt_box_tensor, 0.0

    if model_name == "late_fusion":
        output_dict = {cav_id: model(cav_content) for cav_id, cav_content in batch_data.items()}
        pred_box_tensor, pred_score, gt_box_tensor = dataset.post_process(batch_data, output_dict)
        score_thre = float(dataset.params["postprocess"]["target_args"]["score_threshold"])
        return pred_box_tensor, pred_score, gt_box_tensor, late_fusion_payload_kb(output_dict, score_thre)

    pred_box_tensor, pred_score, gt_box_tensor = inference_utils_mod.inference_intermediate_fusion(
        batch_data,
        model,
        dataset,
    )
    return pred_box_tensor, pred_score, gt_box_tensor, None


def run_eval(
    model_name: str,
    validate_dir: Path = DEFAULT_VALIDATE_DIR,
    checkpoint_path: Path | None = None,
    checkpoint_dir: Path | None = None,
    config_path: Path | None = None,
    scenario: str | None = None,
    max_samples: int | None = None,
    comm_thre: float | None = None,
    save_bev: bool = False,
    out_dir: Path = Path("artifacts/baseline1_smoke"),
    global_sort: bool = True,
    device_name: str = "cuda",
    num_workers: int = 0,
) -> list[EvalRecord]:
    """Run headless OpenCOOD evaluation and write metrics/BEV artifacts."""
    apply_opencood_shims()
    import torch
    from opencood.tools import inference_utils, train_utils
    from opencood.utils import eval_utils

    if checkpoint_dir is not None:
        dir_cfg, dir_ckpt = resolve_checkpoint_dir(checkpoint_dir)
        config_path = config_path or dir_cfg
        checkpoint_path = checkpoint_path or dir_ckpt

    device = torch.device(device_name if torch.cuda.is_available() else "cpu")
    hypes, model = _load_model_for_eval(model_name, config_path, checkpoint_path, comm_thre, device)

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

    result_stat: dict[float, dict[str, Any]] = {
        0.3: {"tp": [], "fp": [], "gt": 0, "score": []},
        0.5: {"tp": [], "fp": [], "gt": 0, "score": []},
        0.7: {"tp": [], "fp": [], "gt": 0, "score": []},
    }
    kb_per_frame: list[float] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    bev_dir = out_dir / "bev"

    try:
        with _scenario_validate_dir(validate_dir, scenario) as active_val_dir:
            dataset, loader = _build_dataset_and_loader(
                hypes,
                active_val_dir,
                visualize=save_bev,
                num_workers=num_workers,
            )
            for idx, batch_data in enumerate(loader):
                if max_samples is not None and idx >= max_samples:
                    break
                captured.clear()
                with torch.no_grad():
                    batch_data = train_utils.to_device(batch_data, device)
                    pred_box_tensor, pred_score, gt_box_tensor, direct_kb = _run_single_batch_inference(
                        model_name,
                        batch_data,
                        model,
                        dataset,
                        inference_utils,
                    )

                for iou in (0.3, 0.5, 0.7):
                    eval_utils.caluclate_tp_fp(pred_box_tensor, pred_score, gt_box_tensor, result_stat, iou)

                if direct_kb is not None:
                    kb_per_frame.append(direct_kb)
                else:
                    record_len = int(batch_data["ego"]["record_len"][0].item())
                    collaborators = max(record_len - 1, 0)
                    spatial_feat = captured.get("spatial_features")
                    if spatial_feat is not None:
                        per_agent_feat = spatial_feat[0]
                        comm_rate = captured.get("comm_rate", 1.0)
                        kb_per_frame.append(
                            tensor_payload_kb(per_agent_feat, comm_rate=comm_rate, num_collaborators=collaborators)
                        )

                if save_bev:
                    origin_lidar = batch_data["ego"].get("origin_lidar")
                    lidar_np = _to_numpy(origin_lidar[0]) if origin_lidar is not None else np.zeros((0, 4), dtype=np.float32)
                    conf_np = _to_numpy(captured["conf_map"]) if "conf_map" in captured else None
                    render_bev_frame(
                        lidar_points=lidar_np,
                        gt_boxes=_to_numpy(gt_box_tensor),
                        pred_boxes=_to_numpy(pred_box_tensor),
                        out_path=bev_dir / f"{model_name}_{idx:04d}.png",
                        confidence_map=conf_np,
                        title=f"{model_name} | sample {idx:04d}",
                    )
    finally:
        for handle in hook_handles:
            handle.remove()

    ap_30, _, _ = eval_utils.calculate_ap(result_stat, 0.30, global_sort)
    ap_50, _, _ = eval_utils.calculate_ap(result_stat, 0.50, global_sort)
    ap_70, _, _ = eval_utils.calculate_ap(result_stat, 0.70, global_sort)

    record = EvalRecord(
        model_name=model_name,
        comm_thre=comm_thre,
        ap_30=float(ap_30),
        ap_50=float(ap_50),
        ap_70=float(ap_70),
        avg_kb_per_frame=float(np.mean(kb_per_frame)) if kb_per_frame else 0.0,
        num_samples=len(kb_per_frame) if kb_per_frame else int(max_samples or 0),
        scenario=scenario,
    )
    write_metrics_json([record], out_dir / "metrics.json")
    write_metrics_csv([record], out_dir / "metrics.csv")
    return [record]


def run_warm_start(
    attfuse_ckpt_path: Path = DEFAULT_ATTFUSE_DIR / "latest.pth",
    where2comm_config_path: Path = DEFAULT_WHERE2COMM_CONFIG,
    out_ckpt_path: Path = Path("artifacts/warm_start/where2comm_warm.pth"),
    verify_sample: bool = False,
    validate_dir: Path = DEFAULT_VALIDATE_DIR,
    scenario: str | None = None,
    device_name: str = "cuda",
) -> dict[str, Any]:
    """Build warm-started PointPillarWhere2comm checkpoint and optionally verify on real OPV2V data."""
    report = build_warm_start_checkpoint(
        attfuse_ckpt_path=attfuse_ckpt_path,
        where2comm_config_path=where2comm_config_path,
        out_ckpt_path=out_ckpt_path,
    )
    summary: dict[str, Any] = {
        "out_ckpt": str(out_ckpt_path),
        "transferred": len(report.transferred_keys),
        "skipped": len(report.skipped_keys),
        "target_new": len(report.target_new_keys),
        "verified_forward": False,
    }

    if verify_sample:
        apply_opencood_shims()
        import torch
        from opencood.tools import inference_utils, train_utils

        device = torch.device(device_name if torch.cuda.is_available() else "cpu")
        hypes, model = _load_model_for_eval(
            model_name="where2comm",
            config_path=where2comm_config_path,
            checkpoint_path=out_ckpt_path,
            comm_thre=0.01,
            device=device,
        )
        with _scenario_validate_dir(validate_dir, scenario) as active_val_dir:
            dataset, loader = _build_dataset_and_loader(hypes, active_val_dir, visualize=False)
            batch_data = next(iter(loader))
            with torch.no_grad():
                batch_data = train_utils.to_device(batch_data, device)
                pred_box_tensor, pred_score, gt_box_tensor = inference_utils.inference_intermediate_fusion(
                    batch_data,
                    model,
                    dataset,
                )
        summary["verified_forward"] = True
        summary["device"] = str(device)
        summary["num_pred_boxes"] = int(pred_box_tensor.shape[0]) if pred_box_tensor is not None else 0
        summary["num_gt_boxes"] = int(gt_box_tensor.shape[0])
        summary["max_score"] = float(pred_score.max().item()) if pred_score is not None and pred_score.numel() > 0 else 0.0

    return summary
