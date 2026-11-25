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
