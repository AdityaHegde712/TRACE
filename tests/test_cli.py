"""Tests for trace_v2x.cli."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from trace_v2x.cli import main
from trace_v2x.metrics import EvalRecord


def test_cli_eval_dispatches_to_runner(tmp_path: Path) -> None:
    fake_record = EvalRecord(
        model_name="attfuse",
        comm_thre=None,
        ap_30=0.95,
        ap_50=0.92,
        ap_70=0.85,
        avg_kb_per_frame=1000.0,
        num_samples=2,
        scenario="2021_08_20_21_48_35",
    )
    with patch("trace_v2x.cli.run_eval", return_value=[fake_record]) as mock_eval:
        exit_code = main(
            [
                "eval",
                "--model",
                "attfuse",
                "--scenario",
                "2021_08_20_21_48_35",
                "--max-samples",
                "2",
                "--save-bev",
                "--out-dir",
                str(tmp_path),
            ]
        )

    assert exit_code == 0
    mock_eval.assert_called_once()
    kwargs = mock_eval.call_args.kwargs
    assert kwargs["model_name"] == "attfuse"
    assert kwargs["scenario"] == "2021_08_20_21_48_35"
    assert kwargs["max_samples"] == 2
    assert kwargs["save_bev"] is True
    assert kwargs["out_dir"] == tmp_path


def test_cli_warm_start_dispatches_to_runner(tmp_path: Path) -> None:
    with patch("trace_v2x.cli.run_warm_start", return_value={"transferred": 140}) as mock_ws:
        exit_code = main(
            [
                "warm-start",
                "--out-ckpt",
                str(tmp_path / "where2comm_warm.pth"),
                "--verify-sample",
            ]
        )

    assert exit_code == 0
    mock_ws.assert_called_once()
    kwargs = mock_ws.call_args.kwargs
    assert kwargs["out_ckpt_path"] == tmp_path / "where2comm_warm.pth"
    assert kwargs["verify_sample"] is True


def test_cli_eval_accepts_checkpoint_dir(tmp_path: Path) -> None:
    fake_record = EvalRecord(
        model_name="where2comm",
        comm_thre=0.01,
        ap_30=0.5,
        ap_50=0.4,
        ap_70=0.3,
        avg_kb_per_frame=500.0,
        num_samples=2,
        scenario="2021_08_20_21_48_35",
    )
    ckpt_dir = tmp_path / "agc_v2v"
    ckpt_dir.mkdir()
    with patch("trace_v2x.cli.run_eval", return_value=[fake_record]) as mock_eval:
        exit_code = main(
            [
                "eval",
                "--model",
                "where2comm",
                "--checkpoint-dir",
                str(ckpt_dir),
                "--out-dir",
                str(tmp_path / "out"),
            ]
        )

    assert exit_code == 0
    assert mock_eval.call_args.kwargs["checkpoint_dir"] == ckpt_dir


def test_resolve_checkpoint_dir_finds_config_and_latest(tmp_path: Path) -> None:
    from trace_v2x.runner import resolve_checkpoint_dir

    (tmp_path / "config.yaml").write_text("name: test\n", encoding="utf-8")
    (tmp_path / "latest.pth").write_bytes(b"pt")
    cfg, ckpt = resolve_checkpoint_dir(tmp_path)
    assert cfg == tmp_path / "config.yaml"
    assert ckpt == tmp_path / "latest.pth"


def test_cli_train_dispatches_to_trainer(tmp_path: Path) -> None:
    from trace_v2x.trainer import TrainSummary

    fake_summary = TrainSummary(
        model_name="where2comm",
        out_dir=str(tmp_path / "ckpt"),
        config_path=str(tmp_path / "ckpt" / "config.yaml"),
        last_checkpoint=str(tmp_path / "ckpt" / "net_epoch1.pth"),
        epochs_completed=1,
        smoke=True,
        final_train_loss=1.25,
        final_val_loss=1.10,
        epoch_history=[{"epoch": 1, "train_loss": 1.25, "val_loss": 1.10, "train_batches": 16, "val_batches": 8}],
    )
    warm_ckpt = tmp_path / "where2comm_warm.pth"
    with patch("trace_v2x.cli.run_train", return_value=fake_summary) as mock_train:
        exit_code = main(
            [
                "train",
                "--model",
                "where2comm",
                "--warm-start",
                str(warm_ckpt),
                "--smoke",
                "--out-dir",
                str(tmp_path / "ckpt"),
            ]
        )

    assert exit_code == 0
    mock_train.assert_called_once()
    kwargs = mock_train.call_args.kwargs
    assert kwargs["model_name"] == "where2comm"
    assert kwargs["warm_start_path"] == warm_ckpt
    assert kwargs["smoke"] is True
    assert kwargs["out_dir"] == tmp_path / "ckpt"


def test_cli_eval_dispatches_num_workers(tmp_path: Path) -> None:
    fake_record = EvalRecord(
        model_name="attfuse",
        comm_thre=None,
        ap_30=0.95,
        ap_50=0.92,
        ap_70=0.85,
        avg_kb_per_frame=1000.0,
        num_samples=2,
        scenario=None,
    )
    with patch("trace_v2x.cli.run_eval", return_value=[fake_record]) as mock_eval:
        exit_code = main(
            [
                "eval",
                "--model",
                "attfuse",
                "--num-workers",
                "8",
                "--out-dir",
                str(tmp_path),
            ]
        )

    assert exit_code == 0
    assert mock_eval.call_args.kwargs["num_workers"] == 8


def test_build_dataset_and_loader_uses_build_dataloader_with_test_collate(tmp_path: Path) -> None:
    import sys
    from types import ModuleType

    from trace_v2x.runner import _build_dataset_and_loader

    fake_ds = object()
    fake_datasets_mod = ModuleType("opencood.data_utils.datasets")
    fake_datasets_mod.build_dataset = lambda hypes, visualize, train: fake_ds  # type: ignore[attr-defined]
    fake_du_mod = ModuleType("opencood.data_utils")
    fake_du_mod.datasets = fake_datasets_mod  # type: ignore[attr-defined]
    fake_oc_mod = ModuleType("opencood")
    fake_oc_mod.data_utils = fake_du_mod  # type: ignore[attr-defined]

    with (
        patch.dict(
            sys.modules,
            {
                "opencood": fake_oc_mod,
                "opencood.data_utils": fake_du_mod,
                "opencood.data_utils.datasets": fake_datasets_mod,
            },
        ),
        patch("trace_v2x.runner.build_dataloader", return_value="fake_loader") as mock_bd,
    ):
        ds, loader = _build_dataset_and_loader({}, tmp_path, visualize=False, num_workers=8)

    assert ds is fake_ds
    assert loader == "fake_loader"
    mock_bd.assert_called_once_with(
        fake_ds,
        batch_size=1,
        num_workers=8,
        shuffle=False,
        drop_last=False,
        collate_fn_name="collate_batch_test",
    )
