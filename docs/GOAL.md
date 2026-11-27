# Project Goal & Baseline Specification (`TRACE V2X`)

> **Anchor Document:** This file defines the project direction, advisor alignment, decoupled milestones, and verified config parity. It survives context compaction across sessions.

---

## 1. Advisor Alignment (Dr. Kaikai Liu's Feedback)

Dr. Kaikai Liu reviewed our early 2D static-voting prototype and gave direct feedback.
We held off on any arXiv submission and pivoted to the standard 3D V2X collaborative perception ecosystem.

- **Deprecated Path:** The 2D CARLA static-voting code and tests are archived on branch `carla/deprecated`.
- **Active Ecosystem:** We now build on `OpenCOOD`, `OPV2V`, `V2V4Real`, and `Where2comm` using `PointPillars` BEV detection on native Windows Python (`torch 2.11.0+cu128`, `spconv-cu126==2.3.8`, RTX 5060 GPU).
- **Rule:** Replicate established industry baselines cleanly before introducing any new method.

---

## 2. Short-Term Goal: CMPE 295A Walking Skeleton (Target: Dec 4, 2026)

Build a reproducible, headless CLI pipeline (`src/trace_v2x/`) that outputs `AP_3D@0.5/0.7`, communication cost (`KB/frame` or `MB/frame`), and saved BEV detection renders.
Keep the two baseline benchmark sets strictly separate.

### Baseline 1 (Minimum Progress Gate)
- **Scope:** `AttFuse` vs. `Where2comm` (`arXiv:2209.12836`) side-by-side on `OPV2V` (`validate` split).
- **Outputs:** Rate-Perception Pareto curve (`AP_3D@0.5` and `AP_3D@0.7` vs. `KB/frame`) across `Where2comm` confidence thresholds, plus saved BEV renders.
- **Status:** Required for the December 4 walking-skeleton demo.

### Baseline 2 (Expandable)
- **Scope:** `OPV2V` (`arXiv:2109.07644`) `No-Fusion` vs. `Late-Fusion` vs. `AttFuse`.
- **Constraint:** Run and report as a separate table only after Baseline 1 passes.

---

## 3. Long-Term Goal: CMPE 295B Paper

Improve upon verified literature gaps in strict, decoupled order.
Do not implement Gap 2 logic until Gap 1 produces a measured Rate-Perception outcome against Baseline 1.

### Gap 1 (Primary): Temporal Communication Gating (*When* to Communicate)
- **Literature Grounding (`Where2comm`, `5-conclusion.tex:7` verbatim):**
  > *"The current work focuses on perceptually critical spatial areas. In future, we plan to expand a similar idea to the temporal dimension and determine critical time stamps. More cost will be reduced by exploring when to communicate."*
- **Objective:** Add a temporal trigger on top of `Where2comm` spatial gating so agents skip redundant frames across `OPV2V` sequences, reducing `KB/frame` while preserving `AP_3D@0.5/0.7`.

### Gap 2 (Stubbed / Expandable): Diversity-Aware Spatial Querying (*What/Who* to Query)
- **Literature Grounding:** `QUEST` (`arXiv:2308.01804`) and `SEC` (`arXiv:2611.22439`) use demand-driven or query-based cooperation, but both assume collaborator observations fail independently.
- **Objective:** Hold typed interface stubs (`PeerDiversityRouter` / spatial query request) during Gap 1. Activate Gap 2 after Gap 1 is validated to select geometrically diverse peers under correlated occlusions on `OPV2V` and `V2V4Real`.

---

## 4. Verified Config Integrity Summary (`Where2comm` Baseline)

We audited `src/trace_v2x/trainer.py` (`build_training_hypes` and `run_train`) and `third_party/OpenCOOD/opencood/hypes_yaml/point_pillar_where2comm.yaml` against:
1. Official `MediaBrain-SJTU/Where2comm` (`main` branch, `opencood/hypes_yaml/dair-v2x/dair_where2comm_attn_multiscale_resnet.yaml` — note: the official repo hosts `dair-v2x` configs only, not an OPV2V LiDAR YAML).
2. Primary LaTeX source `docs/research/sources/Where2comm_2209.12836/` (`4-experiments.tex`, `9-revision.tex`, `5-conclusion.tex`).
3. `third_party/OpenCOOD/opencood/tools/train.py` and `point_pillar_intermediate_fusion.yaml` (`AttFuse`).

### Parameter Parity Table

| Parameter | Official `Where2comm` (`dair-v2x` / Paper) | `OpenCOOD` `point_pillar_where2comm.yaml` | `src/trace_v2x/trainer.py` | Verdict & Notes |
| :--- | :--- | :--- | :--- | :--- |
| `voxel_size` | `[0.4, 0.4, 4]` (DAIR YAML & Paper `0.4m/px`) | `[0.4, 0.4, 4]` | Preserved from YAML | **Exact match** |
| `cav_lidar_range` | `[-100.8, -40, -3, 100.8, 40, 1]` (DAIR-V2X) | `[-140.8, -38.4, -3, 140.8, 38.4, 1]` | Preserved from YAML | **OPV2V port** (`AttFuse` uses `[-40, 40]` in `y`; `[-38.4, 38.4]` gives `192` cells for clean stride-4 divisibility) |
| `PointPillars` backbone | `resnet: true`, `[3, 4, 5]`, `shrink_header` stride `1` (DAIR) | `BaseBEVBackbone` `[3, 5, 8]`, `shrink_header` stride `2`, `feature_stride: 4` | Preserved from YAML | **OPV2V PointPillars standard** (matches `AttFuse` backbone + `Where2comm` shrink) |
| `where2comm_fusion` | `multi_scale: true`, `threshold: 0.01`, `k_size: 5`, `c_sigma: 1.0` | `fully: False`, `multi_scale: True`, `round: 1`, `threshold: 0.01`, `k_size: 5`, `c_sigma: 1.0` | Preserved from YAML | **Exact match** on fusion & communication settings |
| `use_dir` | Absent | Absent (`PointPillarWhere2comm` uses `cls_head` + `7`-param `reg_head`) | Preserved from YAML | **Exact match** (`use_dir` is only for FPV-RCNN/CIA-SSD) |
| `optimizer` | `Adam`, `lr: 0.002`, `wd: 1e-4` (DAIR) | `Adam`, `lr: 2e-4`, `eps: 1e-10`, `wd: 1e-2` | Preserved from YAML | **OPV2V OpenCOOD default** (no override in `trainer.py`) |
| `lr_scheduler` | `multistep` `[10, 20]` (DAIR) | `cosineannealwarm` (`epoches: 50`, `warmup_lr: 2e-5`, `warmup_epoches: 10`, `lr_min: 5e-6`) | Identical `step_update` calls to `OpenCOOD/tools/train.py` | **Exact match** to OpenCOOD (`epoches` overridden only if `--epochs` or `--smoke` is passed) |
| `batch_size` / `epoches` | `6` / `30` (DAIR) | `1` / `50` (`max_cav: 5`) | Preserved from YAML (`num_workers=0` for Windows) | **Exact match** (`num_workers=0` required on Windows) |
| Initialization | From scratch | From scratch | `warm_start_path=None` by default (from scratch) | **Exact match** (`--warm-start` is optional and off by default) |

### Audit Verdict
`src/trace_v2x/trainer.py` (`build_training_hypes`) introduces **zero hyperparameter drift** relative to `third_party/OpenCOOD/opencood/hypes_yaml/point_pillar_where2comm.yaml`: it overrides only `root_dir` and `validate_dir` (and `epoches` only when explicitly requested via `--epochs` or `--smoke`).
