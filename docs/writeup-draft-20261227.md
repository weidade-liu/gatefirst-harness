# GateFirst: Organising an Engineering Agent Around Hard Gates

## 1. Thesis: the last gate is the product

Engineering deliverables do not fail the way essays fail. A beam that
satisfies stress, shear, and detailing checks but misses deflection by
5% is not 95% of a design; it is a design that cannot be built as drawn.
Physical-Engineering's Last Exam (PLE) encodes exactly this asymmetry.
Per the public PLE findings, the best published agent satisfies roughly
91% of constraints on average, yet only about 41% of its deliverables
pass *every* hard constraint (public PLE findings, as summarised in our
project README). Grading sharpens the point: `s = 0.4p + 0.6·G·O'`, where
`G` is the hard-gate indicator and `O'` the normalised objective. One
failed hard gate (`G = 0`) erases 60% of the score no matter how elegant
or cheap the design is. Average constraint satisfaction is therefore the
wrong optimisation target; the marginal value of closing the *last*
failing gate dwarfs the value of improving everything else.

GateFirst is built on that observation: extract the hard gates first,
treat them as the central artefact of the run, and spend the iteration
budget closing them from verbatim verifier output. Cost optimisation is
explicitly last, allowed only once every gate is green.

A small controlled ablation shows why the loop, not the first guess,
carries the score. On 8 **self-built toy tasks** (two per discipline:
beam, cable, cooling, footing; analytic simulators, **not** official PLE
dev tasks), a cheapest-first single-shot proposer scored a mean of
0.092 under PLE-style scoring and passed all hard gates on 0/8 tasks.
The same proposer wrapped in a verify-and-repair loop scored 0.775 and
passed 6/8, at a mean of 8.0 iterations. These numbers say nothing
about official dev-set performance — the official dev set has not been
run yet — but they isolate the mechanism: identical proposals, and the
only difference is whether verifier failures are fed back as repair
instructions. Single-shot failures were spread across every gate type
(stress 2, deflection 2, voltage drop 2, ampacity 2, heat removal 2,
bearing 2, settlement 1), i.e. first guesses fail almost everywhere,
which is precisely the regime where `G = 0` destroys the score.

## 2. The GateFirst loop

Figure 1 shows the eight-step loop. **Parse** converts the task prompt
and project files into two explicit lists: hard gates (each with its
source clause, quantity, limit, and unit) and the objective to optimise
afterwards. Making the gate list a written artefact, rather than leaving
constraints implicit in the prompt, is the single most consequential
design choice: every later step reads from and writes against that list,
so a constraint cannot be silently forgotten between planning and
packaging.

_[Fig. 1: GateFirst eight-step loop with verify–repair cycle
(fig1-architecture.png).]_

**Plan** then lays out an engineer-style workflow — which
drawings and code excerpts to read, which calculations to run, which
checks close which gates — mirroring the sequence a licensed engineer
would follow, and giving the trajectory a structure that can be audited
afterwards. **Propose** is where the language model plugs in: it drafts
the design and deliverable files against the gate list and plan.
**Simulate** runs the relevant solver tools (structural, electrical,
thermal, geotechnical) so that gate quantities come from computation,
not from the model's say-so. **Verify** checks every hard gate and
returns violations verbatim — gate, computed value, limit, margin —
rather than a summary judgement.

On failure, **Repair** makes a targeted fix driven by that verbatim
output, then re-simulates and re-verifies. Two lessons from the toy
prototype shaped this step. First, sizing repairs are not enough. In
one self-built task (`beam_2`) even the largest catalogue section
(IPE600) failed deflection; in another (`cable_2`) a 240 mm² single run
could not carry the required ampacity. Both are design-space problems,
not size problems: the real fixes are a deeper or trussed girder and
parallel conductors respectively — topology changes. Repair operators
must therefore include topology-changing moves, and catalogue exhaustion
must trigger redesign of the space, not surrender. These two tasks are
the loop's only failures in the ablation above, and we keep them
visible rather than tuning them away. Second, the verifier itself is a
failure source: our first prototype run exposed harness-side modelling
errors (an ampacity curve that was too strict; a cooling repair that
raised flow without enlarging pipe diameter and blew the velocity gate).
Verifier and simulator fidelity must be budgeted for, with margins and
sanity checks, not assumed.

Only when all gates pass does **Optimise** reduce cost while holding
every gate green, and **Package** emits the deliverables with a
reproducible log of gate values per iteration. In the current
competition build, the deterministic parts (gate extraction, recon,
verification bookkeeping, repair bookkeeping) run outside the model, and
the repair loop is capped at two rounds with a time reserve, so a
failing task degrades to a best-effort deliverable instead of a timeout.

## 3. Protocol and robustness

The harness is an original, standard-library-only implementation of the
PLE WebSocket protocol (version 1), written from the protocol
specification: it binds `0.0.0.0:$PORT`, receives the task frame, and
issues `exec` / `read_file` / `write_file` / `http` requests with id
pairing, at most 8 requests in flight, frames capped at 16 MiB, and
chunked writes for large deliverables. One-way `log`, `usage`, `done`,
and `error` frames report progress, token consumption, and completion;
a `cancel` frame (timeout) is answered with a prompt `done` so existing
deliverables are still graded. MCP traffic is restricted to the task's
declared server URLs. The model layer is pluggable through an
OpenAI-compatible chat-completions client configured by environment
variables, with usage reported per call. Crucially, with no model
configured the harness still completes: it emits a deterministic
skeleton deliverable (gate list, draft, explanatory final message)
rather than crashing — a harness fault scores zero, a skeleton at least
banks the process credit. Sixteen local tests (fake evaluator plus a
raw-socket WebSocket client covering the task→exec→write→done path,
cancel, chunking, the MCP URL guard, and the model repair loop) all
pass offline. What this does not yet prove is stated plainly in
Section 7: the official kit check and dev-set runs have not been
executed.

## 4. Cross-model generalizability

GateFirst's claim here is architectural, and we state its limits plainly:
we have **no cross-model dev-set data yet**, because the official dev set
has not been run (Section 7). What exists is a design that minimises what
the model must be good at. Everything deterministic sits outside the
model: gate extraction, file recon, verification bookkeeping, the
repair-round cap with time reserve, usage reporting, packaging. The model
only proposes and repairs, via an OpenAI-compatible interface configured
by environment variables, so swapping families is a configuration change,
not a code change. A weaker proposer is partially compensated by the loop:
its errors surface as verbatim violations with margins, an easier repair
prompt than the original task; and failure degrades gracefully — with no
model configured, the harness still emits a skeleton deliverable rather
than crashing. The honest risk is the converse: gate-extraction and
repair quality are model-dependent, and a model that misreads a drawing
repairs against the wrong gate list. The planned comparison, once dev
access lands, is the same dev subset at the same budget on two families
(mean score, all-gates pass, mean cost from `usage` frames); until then,
any cross-model number would be fabrication, so there is none.

## 5. Efficiency and scaling

The cost knob in GateFirst is the repair budget, so we ablated it on the 8
self-built toy tasks (budget = maximum repair steps after the initial
proposal; iterations actually used are the cost proxy; **not** official
dev tasks). Figure 2 plots mean score against mean iterations.

| Repair budget | Mean score | All gates pass | Mean iterations |
|---|---|---|---|
| 0 | 0.092 | 0/8 | 1.00 |
| 1 | 0.092 | 0/8 | 2.00 |
| 2 | 0.092 | 0/8 | 3.00 |
| 3 | 0.142 | 0/8 | 4.00 |
| 5 | 0.367 | 2/8 | 5.75 |
| 10 | 0.675 | 5/8 | 7.88 |
| full | 0.775 | 6/8 | 8.00 |

Three findings. First, the curve is a threshold, not a ramp: budgets 0–2
buy exactly nothing, because no task closes its *last* gate that early and
`G = 0` caps the score regardless of partial progress. Small uniform
budgets are therefore wasted spend; budget should be allocated adaptively
— keep repairing while violations shrink, stop on pass or on no progress.
Second, verifier feedback beats raw iteration count. A blind-escalation
arm (same step-up operator, no verifier feedback, scored only at the end)
reached only 0.484 and 4/8 at full budget while using *more* iterations
(10.75 vs 8.00): blind steps overshoot cost on tasks that would already
pass, and never fix the cooling tasks, where the correct move (raise flow)
is only identifiable from the violation. Third, a caveat: toy repairs are single catalogue steps from a
cheapest-first start, so absolute iteration counts do not transfer to an
LLM proposer. The shape does — value concentrates in closing the last
gate — as does the implication that repairs should jump using the
violation margin, not inch one size at a time.

_[Fig. 2: score vs iterations by repair budget, verify on/off — 8
self-built toy tasks, not the official dev set
(fig2-score-vs-iterations.png).]_

## 6. Failure analysis

Figure 3 breaks failures down by gate, single-shot versus after full
verify-and-repair, on the same 8 self-built toy tasks. Single-shot
proposals failed 13 gates across 7 gate types (stress, deflection,
voltage drop, ampacity, heat removal, bearing: 2 each; settlement: 1;
pressure drop and velocity never failed). After repair, 2 failures remain.
They sort into three classes, and the classes demand different responses.

**Sizing failures** — stress, voltage drop, heat removal, bearing, and
settlement all go to zero. These are what the loop is for: the design
space contains a feasible point and verifier margins point at it.
**Topology failures** — the two survivors. In `beam_2`, even IPE600, the
largest catalogue section, deflects 41.1 mm against a 33.3 mm limit; in
`cable_2`, a 240 mm² single run carries 295 A against 400 A required. No
amount of stepping fixes either; the fixes are a deeper/trussed girder
and parallel conductors. Catalogue exhaustion must therefore be detected
and escalated to a redesign of the space, and repair operators must
include topology-changing moves — this is now an explicit harness
requirement, not an afterthought. **Budget near-misses** — `footing_2` needs 11 steps; at budget 10 it
still fails settlement, at full budget it passes at 1.0. One step from
closing is score-identical to hopeless, arguing for Section 5's adaptive
allocation and margin-sized jumps. Verifier/simulator infidelity (Section 2) left no residual failures
here but is the class most likely to bite on real tasks.

_[Fig. 3: failure breakdown by gate, single-shot vs after repair — 8
self-built toy tasks, not the official dev set
(fig3-failure-breakdown.png).]_

## 7. Limitations and reproducibility

As of this draft the official 29-task dev set has **not** been run — no
Docker host, no dev inference access (there are no sponsored dev
credits), no gated dataset token — so there are no official scores,
cross-model results, or dev failure breakdown yet; Sections 4–6 rest on
the self-built ablation and say so where they do. All measured numbers above come from 8
self-built toy tasks (loop mechanics only) and 16 local protocol tests.
The final `model_api`, public repository with commit SHA, and
kit-generated `artifacts/` are likewise still to come. What is
reproducible today is the loop: deterministic gate extraction and
verification, a capped repair budget with time reserve, per-call usage
reporting, and a no-model fallback that always terminates with a
deliverable. If dev access lands, a budget ablation and two-family
comparison precede any upgraded claim; if not, this writeup stands on
the hard-gate thesis, with self-built evidence labelled as such.
