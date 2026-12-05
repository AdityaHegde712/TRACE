"""Headless OpenCOOD training runner for Where2comm on Windows."""

from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from trace_v2x.dataloader import build_dataloader
from trace_v2x.shims import apply_opencood_shims

DataLoader: Any = None

DEFAULT_TRAIN_DIR = Path("data/opv2v/train")
DEFAULT_VALIDATE_DIR = Path("data/opv2v/validate")
DEFAULT_WHERE2COMM_CONFIG = Path("third_party/OpenCOOD/opencood/hypes_yaml/point_pillar_where2comm.yaml")
SMOKE_MAX_TRAIN_BATCHES = 16
SMOKE_MAX_VAL_BATCHES = 8


@dataclass(frozen=True, slots=True)
class TrainSummary:
    """Structured summary of a headless training run."""

    model_name: str
    out_dir: str
    config_path: str
    last_checkpoint: str
    epochs_completed: int
    smoke: bool
    final_train_loss: float
    final_val_loss: float | None
    epoch_history: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary."""
        return asdict(self)


def resolve_train_limits(
    config_epochs: int,
    epochs: int | None,
    smoke: bool,
    max_train_batches: int | None,
    max_val_batches: int | None,
) -> tuple[int, int | None, int | None]:
    """Resolve effective epoch count and batch caps for full or smoke training."""
    if smoke:
        effective_epochs = epochs if epochs is not None else 1
        effective_train = max_train_batches if max_train_batches is not None else SMOKE_MAX_TRAIN_BATCHES
        effective_val = max_val_batches if max_val_batches is not None else SMOKE_MAX_VAL_BATCHES
        return effective_epochs, effective_train, effective_val

    effective_epochs = epochs if epochs is not None else int(config_epochs)
    return effective_epochs, max_train_batches, max_val_batches


def _import_opencood_train_modules() -> tuple[Any, Any, Any]:
    from opencood.data_utils.datasets import build_dataset
    from opencood.hypes_yaml import yaml_utils
    from opencood.tools import train_utils

    return yaml_utils, train_utils, build_dataset


def build_training_hypes(
    config_path: Path,
    train_dir: Path,
    validate_dir: Path,
    yaml_utils_mod: Any | None = None,
) -> dict[str, Any]:
    """Load baseline OpenCOOD YAML config and override only dataset directories."""
    if not config_path.exists():
        raise FileNotFoundError(f"Training config not found: {config_path}")

    if yaml_utils_mod is None:
        apply_opencood_shims()
        from opencood.hypes_yaml import yaml_utils as yaml_utils_mod

    hypes = yaml_utils_mod.load_yaml(str(config_path))
    hypes["root_dir"] = str(train_dir)
    hypes["validate_dir"] = str(validate_dir)
    return hypes


def _step_scheduler_epoch(scheduler: Any, scheduler_name: str, epoch: int, num_steps: int) -> None:
    if scheduler_name == "cosineannealwarm":
        scheduler.step_update(epoch * num_steps)
    else:
        scheduler.step(epoch)


def _step_scheduler_batch(scheduler: Any, scheduler_name: str, epoch: int, batch_idx: int, num_steps: int) -> None:
    if scheduler_name == "cosineannealwarm":
        scheduler.step_update(epoch * num_steps + batch_idx)


def run_train(
    model_name: str = "where2comm",
    config_path: Path = DEFAULT_WHERE2COMM_CONFIG,
    train_dir: Path = DEFAULT_TRAIN_DIR,
    validate_dir: Path = DEFAULT_VALIDATE_DIR,
    warm_start_path: Path | None = None,
    epochs: int | None = None,
    smoke: bool = False,
    max_train_batches: int | None = None,
    max_val_batches: int | None = None,
        out_dir: Path = Path("artifacts/where2comm_train"),
    device_name: str = "cuda",
    num_workers: int = 4,
    start_epoch: int = 0,
) -> TrainSummary:
    """Run headless OpenCOOD training with configurable DataLoader workers and flush=True logging."""
    if model_name != "where2comm":
        raise ValueError(f"Unsupported training model: {model_name}")
    if start_epoch < 0:
        raise ValueError(f"start_epoch must be >= 0, got {start_epoch}")
    if warm_start_path is not None and not warm_start_path.exists():
        raise FileNotFoundError(f"Warm-start checkpoint not found: {warm_start_path}")

    apply_opencood_shims()
    import torch
    import yaml

    loader_cls = DataLoader
    if loader_cls is None:
        from torch.utils.data import DataLoader as _TorchDataLoader

        loader_cls = _TorchDataLoader

    yaml_utils, train_utils, build_dataset = _import_opencood_train_modules()

    hypes = build_training_hypes(config_path, train_dir, validate_dir, yaml_utils_mod=yaml_utils)
    effective_epochs, effective_max_train, effective_max_val = resolve_train_limits(
        config_epochs=int(hypes["train_params"]["epoches"]),
        epochs=epochs,
        smoke=smoke,
        max_train_batches=max_train_batches,
        max_val_batches=max_val_batches,
    )
    if epochs is not None:
        hypes["train_params"]["epoches"] = effective_epochs
        if "lr_scheduler" in hypes and "epoches" in hypes["lr_scheduler"]:
            hypes["lr_scheduler"]["epoches"] = effective_epochs

    print("Building OpenCOOD train and validate datasets...", flush=True)
    train_dataset = build_dataset(hypes, visualize=False, train=True)
    val_dataset = build_dataset(hypes, visualize=False, train=False)

    batch_size = int(hypes["train_params"]["batch_size"])
    train_loader = build_dataloader(
        train_dataset,
        batch_size=batch_size,
        num_workers=num_workers,
        shuffle=True,
        pin_memory=False,
        drop_last=True,
        dataloader_cls=loader_cls,
    )
    val_loader = build_dataloader(
        val_dataset,
        batch_size=batch_size,
        num_workers=num_workers,
        shuffle=False,
        pin_memory=False,
        drop_last=False,
        dataloader_cls=loader_cls,
    )

    device = torch.device(device_name if torch.cuda.is_available() else "cpu")
    model = train_utils.create_model(hypes)
    if warm_start_path is not None:
        print(f"Loading warm-start weights from {warm_start_path}", flush=True)
        state = torch.load(str(warm_start_path), map_location="cpu", weights_only=False)
        model.load_state_dict(state, strict=True)
    model.to(device)

    criterion = train_utils.create_loss(hypes)
    optimizer = train_utils.setup_optimizer(hypes, model)
    num_steps = max(len(train_loader), 1)
    scheduler = train_utils.setup_lr_schedular(hypes, optimizer, num_steps)
    scheduler_name = str(hypes.get("lr_scheduler", {}).get("core_method", ""))

    out_dir.mkdir(parents=True, exist_ok=True)
    saved_config_path = out_dir / "config.yaml"
    with saved_config_path.open("w", encoding="utf-8", newline="\n") as f:
        yaml.dump(hypes, f)

    save_freq = int(hypes["train_params"].get("save_freq", 1))
    eval_freq = int(hypes["train_params"].get("eval_freq", 1))
    last_ckpt_path = out_dir / "net_epoch1.pth"
    epoch_history: list[dict[str, Any]] = []

    print(
        f"Starting training on {device} | epochs={effective_epochs} | smoke={smoke} | out_dir={out_dir}",
        flush=True,
    )

    for epoch in range(start_epoch, effective_epochs):
        _step_scheduler_epoch(scheduler, scheduler_name, epoch, num_steps)
        lr_now = float(optimizer.param_groups[0]["lr"])
        print(f"[Epoch {epoch + 1}/{effective_epochs}] lr={lr_now:.7f}", flush=True)

        train_losses: list[float] = []
        for batch_idx, batch_data in enumerate(train_loader):
            if effective_max_train is not None and batch_idx >= effective_max_train:
                break
            model.train()
            optimizer.zero_grad()
            batch_data = train_utils.to_device(batch_data, device)
            output_dict = model(batch_data["ego"])
            loss = criterion(output_dict, batch_data["ego"]["label_dict"])
            loss.backward()
            optimizer.step()
            _step_scheduler_batch(scheduler, scheduler_name, epoch, batch_idx, num_steps)

            loss_val = float(loss.detach().cpu().item())
            train_losses.append(loss_val)
            if smoke or (batch_idx + 1) % 50 == 0:
                print(
                    f"  [Epoch {epoch + 1}] batch {batch_idx + 1} loss={loss_val:.4f}",
                    flush=True,
                )

        mean_train_loss = statistics.mean(train_losses) if train_losses else 0.0

        if (epoch + 1) % save_freq == 0 or (epoch + 1) == effective_epochs:
            last_ckpt_path = out_dir / f"net_epoch{epoch + 1}.pth"
            torch.save(model.state_dict(), str(last_ckpt_path))
            print(f"  Saved checkpoint: {last_ckpt_path}", flush=True)

        mean_val_loss: float | None = None
        val_batches = 0
        if (epoch + 1) % eval_freq == 0 or (epoch + 1) == effective_epochs:
            val_losses: list[float] = []
            model.eval()
            with torch.no_grad():
                for val_idx, batch_data in enumerate(val_loader):
                    if effective_max_val is not None and val_idx >= effective_max_val:
                        break
                    batch_data = train_utils.to_device(batch_data, device)
                    output_dict = model(batch_data["ego"])
                    val_loss = criterion(output_dict, batch_data["ego"]["label_dict"])
                    val_losses.append(float(val_loss.detach().cpu().item()))
                    if smoke or (val_idx + 1) % 200 == 0:
                        print(f"  [Epoch {epoch + 1}] val batch {val_idx + 1}", flush=True)
            val_batches = len(val_losses)
            mean_val_loss = statistics.mean(val_losses) if val_losses else 0.0
            print(f"  [Epoch {epoch + 1}] val_loss={mean_val_loss:.4f} ({val_batches} batches)", flush=True)

        epoch_history.append(
            {
                "epoch": epoch + 1,
                "lr": lr_now,
                "train_loss": mean_train_loss,
                "val_loss": mean_val_loss,
                "train_batches": len(train_losses),
                "val_batches": val_batches,
            }
        )

    summary = TrainSummary(
        model_name=model_name,
        out_dir=str(out_dir),
        config_path=str(saved_config_path),
        last_checkpoint=str(last_ckpt_path),
        epochs_completed=effective_epochs,
        smoke=smoke,
        final_train_loss=epoch_history[-1]["train_loss"] if epoch_history else 0.0,
        final_val_loss=epoch_history[-1]["val_loss"] if epoch_history else None,
        epoch_history=epoch_history,
    )
    summary_path = out_dir / "train_summary.json"
    summary_path.write_text(json.dumps(summary.to_dict(), indent=2) + "\n", encoding="utf-8")
    return summary
