Meeting Type: Advisor Correspondence (Email)
Date: 2026-12-04
Start-End Time: N/A (Asynchronous Email)
Location/Mode: Email

Attendees:
- Dr. Kaikai Liu (Advisor)
- Aditya Hegde
- Rishi Sheth
- Pranav Sehgal

1) Accomplished Since Last Meeting
- Completed the 32-paper V2X literature survey and `OpenCOOD`/`OPV2V` baseline pipeline (`src/trace_v2x/`).
- Completed `Where2comm` training and `no_fusion` / `late_fusion` / `AttFuse` evaluation support.

2) Accomplished During This Meeting
- Sent progress update email to Dr. Kaikai Liu reporting uniform `OPV2V/test` (`2,720`-frame, `--no-global-sort`) benchmark results across:
  - **Baseline 1 (`AttFuse` vs. `Where2comm`):** Side-by-side Rate-Perception evaluation (`AP_3D@0.5/0.7` vs. `KB/frame` across confidence thresholds).
  - **Baseline 2 (`No-Fusion` vs. `Late-Fusion` vs. `AttFuse`):** Separate baseline comparison table on the same `2,720`-frame `OPV2V/test` split.
- Requested Dr. Kaikai Liu's guidance on prioritizing the CMPE 295B research direction between two literature-grounded gaps:
  1. **Gap 1 (Primary): `Temporal Communication Gating` (*When* to Communicate)** — extending `Where2comm` spatial criticality to the temporal dimension to skip redundant frames across `OPV2V` sequences.
  2. **Gap 2 (Expandable): `Diversity-Aware Spatial Querying` (*What/Who* to Query)** — extending `QUEST`/`SEC` query-based cooperation to select geometrically diverse peers under correlated occlusions on `OPV2V` and `V2V4Real`.

3) Issues / Blockers
- Awaiting advisor feedback on CMPE 295B gap prioritization (`Temporal Gating` vs. `Diversity-Aware Spatial Querying`).
- Interactive Concept Demo UI and offline packager still needed to be assembled for the December 4 CMPE 295A milestone.

4) Action Items
- Action: Integrate the 3-track Concept Demo (`demo_export.py`, `demo_ui/index.html`, `demo_schema.py`, `demo_serve.py`) for the CMPE 295A early prototype video. | Owner: Aditya Hegde, Rishi Sheth, Pranav Sehgal | Due: 2026-12-03.
- Action: Keep Gap 2 (`PeerDiversityRouter`) as typed interface stubs until Gap 1 (`Temporal Communication Gating`) is validated or advisor directs otherwise. | Owner: Aditya Hegde | Due: Ongoing (CMPE 295B).

5) Plans / Goals for Next Meeting
- Finalize and record the CMPE 295A Concept Demo in the 2026-12-03 team sync.
