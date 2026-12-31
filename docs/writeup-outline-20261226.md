# Stage 1 Writeup outline (2026-12-26) — ≤2,000 words + 3 figures

Status honesty: **the official 29-task dev set has not been run** (no Docker
host, no dev inference access, no HF gated-dataset token on this machine —
see checkpoint). Every number available today comes from 8 self-built toy
tasks and local protocol tests. The outline below marks, per section, what
is evidenced now vs. what must wait for dev runs; nothing self-built may be
presented as an official score.

## Rubric map (100 pts) and word budget (~1,850 words)

| Section | Rubric | Pts | Words | Evidence today | Waits for dev run |
|---|---|---|---|---|---|
| 1. Thesis: last-gate failure | Insight & Failure Analysis | 25 | 350 | Public PLE findings (91% constraints vs 41% all-gates; `s=0.4p+0.6·G·O'`); self-built ablation 0.092→0.775, gates 0/8→6/8 | Dev failure breakdown by gate type |
| 2. GateFirst loop design | Engineering Reasoning | 25 | 450 | Architecture (Fig.1); gate extraction→plan→produce→verify→repair≤2; topology-changing repair lesson (beam_2/cable_2 catalog exhaustion) | Trajectory examples from real tasks |
| 3. Protocol & robustness | Engineering Reasoning (cont.) | — | 200 | Original stdlib WS v1 implementation; id pairing, ≤8 in-flight, chunked writes, cancel→done, degraded no-model skeleton; 14/14 local tests | `kit check` smoke/cancel stages |
| 4. Cross-model plan | Cross-Model Generalizability | 15 | 250 | Model-agnostic loop; pluggable OpenAI-compatible client; `model_api` provisional (gemini-4-neon) | Same subset on ≥2 model families — **no data yet** |
| 5. Efficiency & scaling | Efficiency & Scaling | 20 | 300 | Repair budget as cost knob; self-built score-vs-iterations from logs; time-reserve/cancel budgeting | Dev score-vs-cost curve (Fig.2) — **no data yet** |
| 6. Failure analysis | Insight (cont.) | — | 200 | Self-built failure counts (stress/deflection/voltage/ampacity/heat/bearing/settlement); verifier-fidelity failures found in v0 | Fig.3 from dev logs |
| 7. Limitations & reproducibility | Clarity & Visuals | 15 | 100 | Explicit not-run list; deterministic fallback; usage reporting | artifacts/ + commit SHA |

## The 3 required figures

1. **Architecture diagram** — data source: this design (README text diagram).
   Status: **drawable now**, no run data needed. Show gate list as the
   central artefact, verifier output feeding repair, budget/cancel guards.
2. **Score-vs-cost plot** — data source: dev-set runs at repair budgets
   0/1/2 (+ model cost from `usage` frames). Status: **blocked** — only a
   self-built proxy exists (single-shot vs repair on 8 toy tasks); usable
   as a clearly-labelled preliminary panel, not as the dev curve.
3. **Dev-set failure breakdown** — data source: per-gate failure counts from
   dev trajectories. Status: **blocked** — self-built breakdown exists
   (README) and can seed the chart format; final figure needs dev logs.

## Drafting order while dev runs are blocked

1. Write sections 1–3 and 7 now (≈1,100 words) from existing evidence.
2. Leave 4–6 as structured placeholders with the exact tables/figures to
   fill (cross-model table shell, budget-ablation shell, failure taxonomy).
3. If dev access never lands before Jan 4: submit with self-built evidence
   labelled as such and the dev-run plan stated plainly — a top-100 shot
   rests on insight/engineering clarity, not on invented numbers.
