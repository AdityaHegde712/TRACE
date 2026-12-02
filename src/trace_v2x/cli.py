"""Headless CLI entrypoint for TRACE V2X Baseline 1 and warm-start tools."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from trace_v2x.demo_export import (
    CULVER_CITY_TEST_DIR,
    DEFAULT_TOWNS_TEST_DIR,
    DEFAULT_WHERE2COMM_CFG,
    DEFAULT_WHERE2COMM_CKPT,
    export_demo_bundle,
)
from trace_v2x.runner import (
    DEFAULT_ATTFUSE_DIR,
    DEFAULT_VALIDATE_DIR,
    DEFAULT_WHERE2COMM_CONFIG,
    run_eval,
    run_warm_start,
)
from trace_v2x.trainer import DEFAULT_TRAIN_DIR, run_train


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(prog="trace_v2x", description="TRACE V2X headless CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    eval_parser = subparsers.add_parser("eval", help="Evaluate AttFuse, Where2comm, No-Fusion, or Late-Fusion on OPV2V")
    eval_parser.add_argument("--model", choices=["attfuse", "where2comm", "no_fusion", "late_fusion"], required=True)
    eval_parser.add_argument("--validate-dir", type=Path, default=DEFAULT_VALIDATE_DIR)
    eval_parser.add_argument("--checkpoint", type=Path, default=None)
    eval_parser.add_argument("--checkpoint-dir", type=Path, default=None)
    eval_parser.add_argument("--config", type=Path, default=None)
    eval_parser.add_argument("--scenario", type=str, default=None)
    eval_parser.add_argument("--max-samples", type=int, default=None)
    eval_parser.add_argument("--comm-thre", type=float, default=None)
    eval_parser.add_argument("--save-bev", action="store_true")
    eval_parser.add_argument("--out-dir", type=Path, default=Path("artifacts/baseline1_smoke"))
    eval_parser.add_argument("--no-global-sort", action="store_true")
    eval_parser.add_argument("--num-workers", type=int, default=0)

    ws_parser = subparsers.add_parser("warm-start", help="Warm-start Where2comm from AttFuse checkpoint")
    ws_parser.add_argument("--attfuse-ckpt", type=Path, default=DEFAULT_ATTFUSE_DIR / "latest.pth")
    ws_parser.add_argument("--where2comm-config", type=Path, default=DEFAULT_WHERE2COMM_CONFIG)
    ws_parser.add_argument("--out-ckpt", type=Path, default=Path("artifacts/warm_start/where2comm_warm.pth"))
    ws_parser.add_argument("--verify-sample", action="store_true")
    ws_parser.add_argument("--validate-dir", type=Path, default=DEFAULT_VALIDATE_DIR)
    ws_parser.add_argument("--scenario", type=str, default=None)

    train_parser = subparsers.add_parser("train", help="Train Where2comm on OPV2V")
    train_parser.add_argument("--model", choices=["where2comm"], default="where2comm")
    train_parser.add_argument("--config", type=Path, default=DEFAULT_WHERE2COMM_CONFIG)
    train_parser.add_argument("--train-dir", type=Path, default=DEFAULT_TRAIN_DIR)
    train_parser.add_argument("--validate-dir", type=Path, default=DEFAULT_VALIDATE_DIR)
    train_parser.add_argument("--warm-start", type=Path, default=None)
    train_parser.add_argument("--epochs", type=int, default=None)
    train_parser.add_argument("--start-epoch", type=int, default=0)
    train_parser.add_argument("--smoke", action="store_true")
    train_parser.add_argument("--max-train-batches", type=int, default=None)
    train_parser.add_argument("--max-val-batches", type=int, default=None)
    train_parser.add_argument("--num-workers", type=int, default=4)
    train_parser.add_argument("--out-dir", type=Path, default=Path("artifacts/where2comm_train"))

    demo_parser = subparsers.add_parser("export-demo", help="Export OPV2V BEV frames and Pareto metrics for demo UI")
    demo_parser.add_argument("--frames-per-split", type=int, default=20)
    demo_parser.add_argument("--out", type=Path, default=Path("artifacts/demo_bundle/demo_data.json"))
    demo_parser.add_argument("--default-towns-dir", type=Path, default=DEFAULT_TOWNS_TEST_DIR)
    demo_parser.add_argument("--culver-city-dir", type=Path, default=CULVER_CITY_TEST_DIR)
    demo_parser.add_argument("--default-scenario", type=str, default=None)
    demo_parser.add_argument("--culver-scenario", type=str, default=None)
    demo_parser.add_argument("--where2comm-ckpt", type=Path, default=DEFAULT_WHERE2COMM_CKPT)
    demo_parser.add_argument("--where2comm-config", type=Path, default=DEFAULT_WHERE2COMM_CFG)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and dispatch to the requested subcommand."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "eval":
        records = run_eval(
            model_name=args.model,
            validate_dir=args.validate_dir,
            checkpoint_path=args.checkpoint,
            checkpoint_dir=args.checkpoint_dir,
            config_path=args.config,
            scenario=args.scenario,
            max_samples=args.max_samples,
            comm_thre=args.comm_thre,
            save_bev=args.save_bev,
            out_dir=args.out_dir,
            global_sort=not args.no_global_sort,
            num_workers=args.num_workers,
        )
        print(json.dumps([r.to_dict() for r in records], indent=2))
        return 0

    if args.command == "warm-start":
        summary = run_warm_start(
            attfuse_ckpt_path=args.attfuse_ckpt,
            where2comm_config_path=args.where2comm_config,
            out_ckpt_path=args.out_ckpt,
            verify_sample=args.verify_sample,
            validate_dir=args.validate_dir,
            scenario=args.scenario,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "train":
        summary = run_train(
            model_name=args.model,
            config_path=args.config,
            train_dir=args.train_dir,
            validate_dir=args.validate_dir,
            warm_start_path=args.warm_start,
            epochs=args.epochs,
            start_epoch=args.start_epoch,
            smoke=args.smoke,
            max_train_batches=args.max_train_batches,
            max_val_batches=args.max_val_batches,
            out_dir=args.out_dir,
            num_workers=args.num_workers,
        )
        print(json.dumps(summary.to_dict(), indent=2))
        return 0

    if args.command == "export-demo":
        out_path = export_demo_bundle(
            out_path=args.out,
            frames_per_split=args.frames_per_split,
            default_towns_dir=args.default_towns_dir,
            culver_city_dir=args.culver_city_dir,
            default_scenario=args.default_scenario,
            culver_scenario=args.culver_scenario,
            where2comm_ckpt=args.where2comm_ckpt,
            where2comm_config=args.where2comm_config,
        )
        print(json.dumps({"out": str(out_path)}, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
