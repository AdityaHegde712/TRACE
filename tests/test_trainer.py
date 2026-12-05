"""Tests for trace_v2x.trainer."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

torch = pytest.importorskip("torch")
nn = torch.nn

from trace_v2x.runner import resolve_checkpoint_dir
from trace_v2x.trainer import build_training_hypes, resolve_train_limits, run_train


class _DummyModel(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.proj = nn.Linear(4, 4)

    def forward(self, ego_dict: dict[str, torch.Tensor]) -> dict[str, torch.Tensor]:
        return {"pred": self.proj(ego_dict["x"])}


class _DummyLoss(nn.Module):
    def forward(
        self,
        output_dict: dict[str, torch.Tensor],
        label_dict: dict[str, torch.Tensor],
    ) -> torch.Tensor:
        return ((output_dict["pred"] - label_dict["y"]) ** 2).mean()


class _DummyDataset:
    def __init__(self, length: int) -> None:
        self._length = length
        self.params = {"preprocess": {}}
        self.train = True

    def __len__(self) -> int:
        return self._length

    def __getitem__(self, idx: int) -> dict[str, dict[str, torch.Tensor]]:
        return {
            "ego": {
                "x": torch.ones(1, 4, dtype=torch.float32),
                "label_dict": {"y": torch.zeros(1, 4, dtype=torch.float32)},
            }
        }

    @staticmethod
    def collate_batch_train(batch: list[dict[str, dict[str, torch.Tensor]]]) -> dict[str, dict[str, torch.Tensor]]:
        return batch[0]


def test_resolve_train_limits_defaults() -> None:
    assert resolve_train_limits(config_epochs=50, epochs=None, smoke=True, max_train_batches=None, max_val_batches=None) == (
        1,
        16,
        8,
    )
    assert resolve_train_limits(config_epochs=50, epochs=2, smoke=True, max_train_batches=4, max_val_batches=2) == (
        2,
        4,
        2,
    )
    assert resolve_train_limits(config_epochs=50, epochs=None, smoke=False, max_train_batches=None, max_val_batches=None) == (
        50,
        None,
        None,
    )


def test_build_training_hypes_overrides_only_dirs(tmp_path: Path) -> None:
    cfg_path = tmp_path / "where2comm.yaml"
    cfg_path.write_text(
        "name: point_pillar_where2comm\n"
        "root_dir: /old/train\n"
        "validate_dir: /old/val\n"
        "train_params:\n"
        "  batch_size: 1\n"
        "  epoches: 50\n"
        "  max_cav: 5\n",
        encoding="utf-8",
    )
    train_dir = tmp_path / "train"
    val_dir = tmp_path / "validate"
    fake_yaml_utils = SimpleNamespace(load_yaml=lambda path: {
        "name": "point_pillar_where2comm",
        "root_dir": "/old/train",
        "validate_dir": "/old/val",
        "train_params": {"batch_size": 1, "epoches": 50, "max_cav": 5},
    })

    hypes = build_training_hypes(cfg_path, train_dir, val_dir, yaml_utils_mod=fake_yaml_utils)

    assert hypes["root_dir"] == str(train_dir)
    assert hypes["validate_dir"] == str(val_dir)
    assert hypes["train_params"]["batch_size"] == 1
    assert hypes["train_params"]["epoches"] == 50
    assert hypes["train_params"]["max_cav"] == 5


def test_build_training_hypes_missing_config_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        build_training_hypes(tmp_path / "missing.yaml", tmp_path / "train", tmp_path / "val")


def test_run_train_smoke_saves_eval_compatible_checkpoint(tmp_path: Path) -> None:
    cfg_path = tmp_path / "where2comm.yaml"
    cfg_path.write_text("name: point_pillar_where2comm\n", encoding="utf-8")
    train_dir = tmp_path / "train"
    val_dir = tmp_path / "validate"
    train_dir.mkdir()
    val_dir.mkdir()
    out_dir = tmp_path / "smoke_ckpt"

    warm_ckpt = tmp_path / "warm.pth"
    ref_model = _DummyModel()
    torch.save(ref_model.state_dict(), warm_ckpt)

    base_hypes = {
        "name": "point_pillar_where2comm",
        "root_dir": "/old/train",
        "validate_dir": "/old/val",
        "train_params": {"batch_size": 1, "epoches": 50, "eval_freq": 1, "save_freq": 1, "max_cav": 5},
        "lr_scheduler": {"core_method": "cosineannealwarm", "epoches": 50},
    }

    fake_model = _DummyModel()
    fake_loss = _DummyLoss()
    fake_optimizer = torch.optim.Adam(fake_model.parameters(), lr=2e-4)
    fake_scheduler = MagicMock()

    fake_train_utils = SimpleNamespace(
        create_model=lambda h: fake_model,
        create_loss=lambda h: fake_loss,
        setup_optimizer=lambda h, m: fake_optimizer,
        setup_lr_schedular=lambda h, o, steps: fake_scheduler,
        to_device=lambda data, dev: data,
    )
    fake_yaml_utils = SimpleNamespace(load_yaml=lambda p: dict(base_hypes))
    train_ds = _DummyDataset(30)
    val_ds = _DummyDataset(20)

    def _build_dataset(hypes: dict, visualize: bool = False, train: bool = True):
        return train_ds if train else val_ds

    dataloader_num_workers: list[int] = []
    real_dataloader = torch.utils.data.DataLoader

    def _spy_dataloader(*args, **kwargs):
        dataloader_num_workers.append(kwargs.get("num_workers", -1))
        return real_dataloader(*args, **kwargs)

    with (
        patch("trace_v2x.trainer.apply_opencood_shims") as mock_shims,
        patch("trace_v2x.trainer._import_opencood_train_modules", return_value=(fake_yaml_utils, fake_train_utils, _build_dataset)),
        patch("trace_v2x.trainer.DataLoader", side_effect=_spy_dataloader),
    ):
        summary = run_train(
            model_name="where2comm",
            config_path=cfg_path,
            train_dir=train_dir,
            validate_dir=val_dir,
            warm_start_path=warm_ckpt,
            smoke=True,
            out_dir=out_dir,
            device_name="cpu",
            num_workers=0,
        )

    mock_shims.assert_called_once()
    assert dataloader_num_workers == [0, 0]
    assert summary.smoke is True
    assert summary.epochs_completed == 1
    assert summary.epoch_history[0]["train_batches"] == 16
    assert summary.epoch_history[0]["val_batches"] == 8
    assert (out_dir / "config.yaml").exists()
    assert (out_dir / "net_epoch1.pth").exists()
    assert (out_dir / "train_summary.json").exists()

    resolved_cfg, resolved_ckpt = resolve_checkpoint_dir(out_dir)
    assert resolved_cfg == out_dir / "config.yaml"
    assert resolved_ckpt == out_dir / "net_epoch1.pth"

    summary_json = json.loads((out_dir / "train_summary.json").read_text(encoding="utf-8"))
    assert summary_json["epochs_completed"] == 1


def test_run_train_uses_symmetric_workers_and_start_epoch(tmp_path: Path) -> None:
    cfg_path = tmp_path / "where2comm.yaml"
    cfg_path.write_text("name: point_pillar_where2comm\n", encoding="utf-8")
    train_dir = tmp_path / "train"
    val_dir = tmp_path / "validate"
    train_dir.mkdir()
    val_dir.mkdir()
    out_dir = tmp_path / "out"

    base_hypes = {
        "name": "point_pillar_where2comm",
        "root_dir": "/old/train",
        "validate_dir": "/old/val",
        "train_params": {"batch_size": 1, "epoches": 4, "eval_freq": 1, "save_freq": 1, "max_cav": 5},
        "lr_scheduler": {"core_method": "cosineannealwarm", "epoches": 4},
    }

    fake_model = _DummyModel()
    fake_loss = _DummyLoss()
    fake_optimizer = torch.optim.Adam(fake_model.parameters(), lr=2e-4)
    fake_scheduler = MagicMock()
    fake_train_utils = SimpleNamespace(
        create_model=lambda h: fake_model,
        create_loss=lambda h: fake_loss,
        setup_optimizer=lambda h, m: fake_optimizer,
        setup_lr_schedular=lambda h, o, steps: fake_scheduler,
        to_device=lambda data, dev: data,
    )
    fake_yaml_utils = SimpleNamespace(load_yaml=lambda p: dict(base_hypes))
    train_ds = _DummyDataset(4)
    val_ds = _DummyDataset(4)

    def _build_dataset(hypes: dict, visualize: bool = False, train: bool = True):
        return train_ds if train else val_ds

    dataloader_num_workers: list[int] = []
    real_dataloader = torch.utils.data.DataLoader

    def _spy_dataloader(dataset, **kwargs):
        dataloader_num_workers.append(kwargs.get("num_workers", -1))
        safe_kwargs = {k: v for k, v in kwargs.items() if k not in {"persistent_workers", "prefetch_factor"}}
        safe_kwargs["num_workers"] = 0
        return real_dataloader(dataset, **safe_kwargs)

    with (
        patch("trace_v2x.trainer.apply_opencood_shims"),
        patch("trace_v2x.trainer._import_opencood_train_modules", return_value=(fake_yaml_utils, fake_train_utils, _build_dataset)),
        patch("trace_v2x.trainer.DataLoader", side_effect=_spy_dataloader),
    ):
        summary = run_train(
            model_name="where2comm",
            config_path=cfg_path,
            train_dir=train_dir,
            validate_dir=val_dir,
            epochs=4,
            start_epoch=2,
            smoke=True,
            max_train_batches=2,
            max_val_batches=2,
            out_dir=out_dir,
            device_name="cpu",
            num_workers=10,
        )

    assert dataloader_num_workers == [10, 10]
    assert [entry["epoch"] for entry in summary.epoch_history] == [3, 4]
    assert not (out_dir / "net_epoch1.pth").exists()
    assert not (out_dir / "net_epoch2.pth").exists()
    assert (out_dir / "net_epoch3.pth").exists()
    assert (out_dir / "net_epoch4.pth").exists()
    # num_steps = len(train_loader) = 4; epoch=2 -> step 8, epoch=3 -> step 12, plus batch steps (8,9) & (12,13)
    epoch_step_calls = [call.args[0] for call in fake_scheduler.step_update.call_args_list]
    assert epoch_step_calls == [8, 8, 9, 12, 12, 13]


def test_run_train_missing_warm_start_raises(tmp_path: Path) -> None:
    cfg_path = tmp_path / "where2comm.yaml"
    cfg_path.write_text("name: point_pillar_where2comm\n", encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        run_train(
            model_name="where2comm",
            config_path=cfg_path,
            warm_start_path=tmp_path / "missing_warm.pth",
            smoke=True,
            out_dir=tmp_path / "out",
            device_name="cpu",
        )
