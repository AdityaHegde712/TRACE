# TRACE: Collaborative 3D Perception for Connected Vehicles

SJSU capstone (CMPE 295A/B), advised by Dr. Kaikai Liu.

## The idea

Connected vehicles can share what their LiDAR sensors see, so each car can detect objects it cannot see itself. Sharing everything costs a lot of bandwidth. Sharing too little misses objects. This project studies that trade-off on the standard V2X benchmarks. It first replicates the established baselines, then adds a new way to decide **when** a vehicle needs to send data at all.

Everything runs on the public [OPV2V](https://arxiv.org/abs/2109.07644) dataset through [OpenCOOD](https://github.com/DerrickXuNu/OpenCOOD), using PointPillars bird's-eye-view (BEV) 3D detection.

## Change of direction (November 2026)

The project began as a 2D study of correlated failure between camera agents in CARLA. On 2026-11-17 Dr. Liu reviewed that prototype. He asked us to hold the arXiv submission, survey the V2X literature properly, and move to the standard 3D collaborative-perception ecosystem. Replicate the known baselines before proposing anything new.

- The 2D CARLA code, tests, corpus tooling and draft paper are archived on branch [`carla/deprecated`](https://github.com/AdityaHegde712/TRACE/tree/carla/deprecated).
- The anchor document for the current direction is [`docs/GOAL.md`](docs/GOAL.md).

## Results so far: baselines replicated

All numbers come from the full OPV2V test split (2,720 frames, evaluated with `--no-global-sort`). The split has 2,170 frames from the default CARLA towns and 550 from Culver City. AP is 3D average precision at IoU 0.5 and 0.7. KB/frame is the data each vehicle sends per frame.

| Method | Default towns AP@0.5 / AP@0.7 | KB/frame | Culver City AP@0.5 / AP@0.7 | KB/frame |
| --- | --- | --- | --- | --- |
| No-Fusion (ego only) | 0.789 / 0.651 | 0 | 0.702 / 0.553 | 0 |
| Late-Fusion (share boxes) | 0.859 / 0.782 | 2.04 | 0.799 / 0.668 | 2.75 |
| AttFuse (share all features) | 0.905 / 0.815 | 55,882 | 0.855 / 0.736 | 38,464 |
| Where2comm, threshold 0.01 | 0.842 / 0.715 | 31,742 | 0.835 / 0.656 | 22,399 |
| Where2comm, threshold 0.05 | 0.844 / 0.731 | 1,190 | 0.814 / 0.654 | 1,467 |
| Where2comm, threshold 0.10 | 0.797 / 0.695 | 279 | 0.740 / 0.607 | 377 |

**What this shows.** Where2comm at threshold 0.05 sends 47 times less data than AttFuse in the default towns and 26 times less in Culver City. It gives up about 6 points of AP@0.5 for that. Sharing helps in every setting: each fusion method beats ego-only detection.

- **Baseline 1** (minimum progress gate): AttFuse versus Where2comm, the rate-versus-accuracy (Pareto) curve.
- **Baseline 2**: No-Fusion versus Late-Fusion versus AttFuse, reported as a separate table.
- Where2comm was trained from scratch on one RTX 5060 laptop GPU. The best checkpoint is epoch 17 (validation loss 0.3226). A config audit found no hyperparameter drift from the OpenCOOD reference YAML. See [`docs/GOAL.md`](docs/GOAL.md) section 4.

## Status

- [x] **2D CARLA prototype** (Oct to Nov 2026): built, reviewed by the advisor, and archived on `carla/deprecated`.
- [x] **Literature survey:** 32 V2X papers with verified primary quotes ([`docs/research/`](docs/research/)).
- [x] **Headless OpenCOOD pipeline** on native Windows: training, evaluation, BEV renders and metrics (`src/trace_v2x/`).
- [x] **Baselines 1 and 2** replicated on the full OPV2V test split (table above).
- [x] **CMPE 295A concept demo** (2026-12-04): an offline browser viewer comparing No-Fusion, AttFuse and Where2comm, frame by frame.
- [ ] **CMPE 295B research:** the new method (planned work below).

## Planned work (CMPE 295B)

The two gaps come from the survey. They are done in strict order. Gap 2 starts only after Gap 1 has a measured result against Baseline 1. The advisor was asked on 2026-12-04 to confirm this order.

1. **Gap 1 (primary): temporal communication gating, or *when* to communicate.** Where2comm already decides *where* in the scene to send features. Its authors name the time dimension as future work. We add a trigger that skips frames with nothing new to share across OPV2V sequences. Success means lower KB/frame at the same AP@0.5/0.7 as Where2comm.
2. **Gap 2 (held as stubs): diversity-aware querying, or *who* to ask.** Query-based methods such as QUEST assume that collaborators fail independently. Gap 2 would pick geometrically diverse peers when occlusions are shared, on OPV2V and V2V4Real. Until Gap 1 is validated, only typed interface stubs exist (`PeerDiversityRouter`).

## Quickstart (no GPU needed)

Requires Python 3.12 exactly and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/AdityaHegde712/TRACE.git
cd TRACE
git switch dev
uv sync
uv run pytest        # 133 tests; no GPU, OpenCOOD or dataset needed
uv run ruff check .
```

### View the concept demo

The demo needs an exported bundle at `artifacts/demo_bundle/demo_data.json`. Making one needs the GPU setup below. A small CPU-only sample is in `tests/fixtures/demo_sample.json`.

```bash
uv run python src/trace_v2x/demo_serve.py --data tests/fixtures/demo_sample.json --check        # validate only
uv run python src/trace_v2x/demo_serve.py --data tests/fixtures/demo_sample.json --bundle-only  # write offline HTML
uv run python src/trace_v2x/demo_serve.py --data tests/fixtures/demo_sample.json                # serve at 127.0.0.1:8765
```

## Full pipeline (GPU machine)

None of these inputs are in git:

| Need | Where it goes |
| --- | --- |
| OpenCOOD source | `third_party/OpenCOOD/` (found automatically by `src/trace_v2x/shims.py`) |
| OPV2V dataset | `data/opv2v/` (test splits under `data/opv2v/test_splits/default_towns` and `culver_city`) |
| Pretrained AttFuse and Late-Fusion checkpoints | `data/checkpoints/` |
| CUDA stack | `torch 2.11.0+cu128` (`uv sync --extra spike`) and `spconv-cu126==2.3.8`, installed by hand |

Commands, all through one CLI (`uv run python -m trace_v2x.cli <command> --help` for every option):

```bash
# Train Where2comm (use --smoke first for a short check run)
uv run python -m trace_v2x.cli train --model where2comm --smoke

# Evaluate one method on the test split, with BEV renders
uv run python -m trace_v2x.cli eval --model where2comm --checkpoint-dir artifacts/where2comm_full_ckpt --comm-thre 0.05 --no-global-sort --save-bev
uv run python -m trace_v2x.cli eval --model attfuse --no-global-sort
uv run python -m trace_v2x.cli eval --model late_fusion --no-global-sort
uv run python -m trace_v2x.cli eval --model no_fusion --no-global-sort

# Export frames and Pareto metrics for the demo viewer
uv run python -m trace_v2x.cli export-demo --out artifacts/demo_bundle/demo_data.json
```

The GPU dependencies (OpenCOOD, spconv) are not yet declared in `pyproject.toml`. That is a known setup gap.

## Repository map

| Path | What it holds |
| --- | --- |
| `src/trace_v2x/` | OpenCOOD pipeline: training, evaluation runner, metrics, BEV renderer, Windows shims, demo exporter |
| `src/trace_v2x/demo_ui/`, `demo_schema.py`, `demo_serve.py` | Concept demo viewer, data validator and offline packager |
| `tests/` | Unit and integration tests, plus `fixtures/` (CPU demo sample) |
| `docs/GOAL.md` | Project direction, advisor alignment, milestones and config audit |
| `docs/research/` | V2X literature survey, quote verification audit and primary sources |
| `meetings/` | Advisor and team meeting records |
| `scripts/` | Helper scripts (arXiv source fetcher) |
| `.agents/skills/` | Skills that guide AI coding agents in this repo |
| `.githooks/`, `.github/` | Test-change guard hook, PR template, lint and test workflow |

## Team

| Member | Role |
| --- | --- |
| Aditya Hegde (lead) | Research direction, GPU training and evaluation, demo exporter |
| Rishi Sheth | Demo viewer and BEV scene inspector |
| Pranav Sehgal | Demo data validator, packager and system view; baseline pipeline |

Only the lead's machine has a CUDA GPU. Teammate tasks are planned to run on CPU or in the browser.

## Contributing

1. Branch from `dev`. Never commit to `dev` or `main` directly.
2. Test first: write a failing test, make it pass, then clean up. Never edit or weaken an existing test assertion without asking Aditya.
3. Install the commit guard once: `uv run python .agents/skills/git-workflow/scripts/install_hooks.py`.
4. Open a pull request into `dev`. The PR template has a required "Test changes" section.
5. Using an AI agent? Start it in this folder. It loads `AGENTS.md`, asks who you are, and routes you to your track.

Rule for every result: numbers shown anywhere (README, demo, reports) must come from verified OPV2V test outputs. No synthetic or extrapolated metrics.

## License

No license has been chosen yet. Apache-2.0 is planned for the first release.
