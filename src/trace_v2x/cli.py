"""Headless CLI entrypoint for TRACE V2X Baseline 1 and warm-start tools."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from trace_v2x.runner import (
    DEFAULT_ATTFUSE_DIR,
    DEFAULT_VALIDATE_DIR,
    DEFAULT_WHERE2COMM_CONFIG,
    run_eval,
    run_warm_start,
)


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(prog="trace_v2x", description="TRACE V2X headless CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    eval_parser = subparsers.add_parser("eval", help="Evaluate AttFuse or Where2comm on OPV2V")
    eval_parser.add_argument("--model", choices=["attfuse", "where2comm"], required=True)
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

    ws_parser = subparsers.add_parser("warm-start", help="Warm-start Where2comm from AttFuse checkpoint")
    ws_parser.add_argument("--attfuse-ckpt", type=Path, default=DEFAULT_ATTFUSE_DIR / "latest.pth")
    ws_parser.add_argument("--where2comm-config", type=Path, default=DEFAULT_WHERE2COMM_CONFIG)
    ws_parser.add_argument("--out-ckpt", type=Path, default=Path("artifacts/warm_start/where2comm_warm.pth"))
    ws_parser.add_argument("--verify-sample", action="store_true")
    ws_parser.add_argument("--validate-dir", type=Path, default=DEFAULT_VALIDATE_DIR)
    ws_parser.add_argument("--scenario", type=str, default=None)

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

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
