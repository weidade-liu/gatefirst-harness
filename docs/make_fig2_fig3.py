#!/usr/bin/env python3
"""Fig. 2 (score vs iterations) + Fig. 3 (failure breakdown).

Data: results/ablation_20261228.json -- 8 SELF-BUILT toy tasks with analytic
simulators. NOT the official PLE dev set; no official scores.
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

NAVY, TEAL, AMBER, GREY = "#1b3a5c", "#0f766e", "#b45309", "#475569"
ROOT = Path(__file__).parent.parent
abl = json.loads((ROOT / "results" / "ablation_20261228.json").read_text())
BUDGETS = ["0", "1", "2", "3", "5", "10", "full"]
DISCLAIMER = "8 self-built toy tasks (analytic simulators) — not the official PLE dev set"

# ------------------------------------------------------------------- Fig. 2
fig, ax = plt.subplots(figsize=(10, 6.2), dpi=200)
for arm, color, ls, marker, label in [
    ("verify_on", TEAL, "-", "o", "Verify-and-repair (GateFirst)"),
    ("verify_off_blind", AMBER, "--", "s", "Blind escalation (verify off)"),
]:
    xs = [abl[arm][b]["mean_iterations"] for b in BUDGETS]
    ys = [abl[arm][b]["mean_score"] for b in BUDGETS]
    ax.plot(xs, ys, color=color, ls=ls, marker=marker, lw=2.4, ms=7, label=label)
    for b, x, y in zip(BUDGETS, xs, ys):
        dy = 0.035 if arm == "verify_on" else -0.055
        ax.annotate(f"b={b}", (x, y + dy), ha="center", fontsize=9.5, color=color)
    # all-gates pass counts at the informative budgets
    for b in ("5", "10", "full"):
        s = abl[arm][b]
        ax.annotate(f"pass {s['hard_gate_pass']}",
                    (s["mean_iterations"], s["mean_score"]),
                    textcoords="offset points",
                    xytext=(10, 8) if arm == "verify_on" else (10, -16),
                    fontsize=9.5, color=color, fontweight="bold")

ax.set_xlabel("Mean iterations per task (simulate/verify calls = cost proxy)", fontsize=11.5)
ax.set_ylabel("Mean PLE-style score  s = 0.4p + 0.6·G·O′", fontsize=11.5)
ax.set_title("Fig. 2 — Repair budget: score vs iterations (verify on/off)",
             fontsize=15, fontweight="bold", color=NAVY, pad=34)
ax.text(0.5, 1.02, DISCLAIMER, transform=ax.transAxes, ha="center",
        fontsize=11, color=AMBER, fontweight="bold")
ax.set_xlim(0.4, 12.3); ax.set_ylim(-0.03, 0.92)
ax.grid(alpha=0.25); ax.legend(loc="upper left", fontsize=10.5, framealpha=0.95)
ax.annotate("flat until b=3:\nno task closes its\nlast gate early",
            xy=(3.0, 0.092), xytext=(3.4, 0.30), fontsize=10, color=GREY,
            arrowprops=dict(arrowstyle="->", color=GREY),
            bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor="none", alpha=0.9))
fig.tight_layout()
fig.savefig(ROOT / "docs" / "fig2-score-vs-iterations.png", bbox_inches="tight")
print("wrote docs/fig2-score-vs-iterations.png")

# ------------------------------------------------------------------- Fig. 3
gates = ["stress", "deflection", "voltage_drop", "ampacity",
         "heat_removal", "bearing", "settlement"]
labels = [g.replace("_", " ") for g in gates]
single = [abl["verify_on"]["0"]["failure_breakdown"].get(g, 0) for g in gates]
repaired = [abl["verify_on"]["full"]["failure_breakdown"].get(g, 0) for g in gates]

fig, ax = plt.subplots(figsize=(10, 6.2), dpi=200)
x = np.arange(len(gates)); w = 0.38
b1 = ax.bar(x - w / 2, single, w, color=AMBER, label="Single-shot (budget 0)")
b2 = ax.bar(x + w / 2, repaired, w, color=TEAL, label="After verify-and-repair (full budget)")
for bars in (b1, b2):
    for bar in bars:
        ax.annotate(f"{int(bar.get_height())}",
                    (bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.05),
                    ha="center", fontsize=11, fontweight="bold", color=NAVY)
ax.annotate("beam_2: IPE600 still\nfails deflection\n(topology fix needed)",
            xy=(1 + w / 2, 1), xytext=(0.2, 2.35), fontsize=10, color=GREY,
            arrowprops=dict(arrowstyle="->", color=GREY),
            bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor="none", alpha=0.9))
ax.annotate("cable_2: 240 mm² single run\nshort on ampacity\n(parallel runs needed)",
            xy=(3 + w / 2, 1), xytext=(3.6, 2.35), fontsize=10, color=GREY,
            arrowprops=dict(arrowstyle="->", color=GREY),
            bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor="none", alpha=0.9))
ax.set_xticks(x, labels, fontsize=11)
ax.set_ylabel("Failed gates (count over 8 tasks)", fontsize=11.5)
ax.set_ylim(0, 3.15); ax.set_yticks([0, 1, 2])
ax.set_title("Fig. 3 — Failure breakdown by gate: single-shot vs after repair",
             fontsize=15, fontweight="bold", color=NAVY, pad=34)
ax.text(0.5, 1.02, DISCLAIMER, transform=ax.transAxes, ha="center",
        fontsize=11, color=AMBER, fontweight="bold")
ax.grid(axis="y", alpha=0.25); ax.legend(loc="upper right", fontsize=10.5)
ax.text(0.0, -0.15, "Pressure-drop and velocity gates never failed in either arm (0/8, omitted).\n"
                    "Remaining 2 failures are design-space (topology) problems, not sizing problems.",
        transform=ax.transAxes, fontsize=9.5, color=GREY)
fig.tight_layout()
fig.savefig(ROOT / "docs" / "fig3-failure-breakdown.png", bbox_inches="tight")
print("wrote docs/fig3-failure-breakdown.png")
