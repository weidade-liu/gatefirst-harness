#!/usr/bin/env python3
"""Fig. 1 — GateFirst architecture diagram (matplotlib, no run data)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

NAVY, TEAL, AMBER, GREY = "#1b3a5c", "#0f766e", "#b45309", "#475569"
LIGHT, LIGHT_TEAL, LIGHT_AMBER = "#e8eef5", "#e0f2f1", "#fef3c7"

fig, ax = plt.subplots(figsize=(11, 7.6), dpi=200)
ax.set_xlim(0, 11); ax.set_ylim(0, 7.6); ax.axis("off")

ax.text(5.5, 7.38, "GateFirst: hard gates first, cost last",
        ha="center", fontsize=19, fontweight="bold", color=NAVY)
ax.text(5.5, 7.05, "s = 0.4p + 0.6·G·O′  —  one failed hard gate (G = 0) erases 60% of the score",
        ha="center", fontsize=12.5, color=GREY)

# (step, title, subtitle, face, edge)
steps = [
    ("1", "Parse", "hard-gate list +\nobjective", LIGHT, NAVY),
    ("2", "Plan", "engineer-style\ncheck sequence", LIGHT, NAVY),
    ("3", "Propose", "LLM drafts design\n+ deliverables", LIGHT_TEAL, TEAL),
    ("4", "Simulate", "solver tools compute\ngate quantities", LIGHT, NAVY),
    ("5", "Verify", "every gate checked;\nviolations verbatim", LIGHT_AMBER, AMBER),
    ("6", "Repair", "targeted fix, incl.\ntopology changes", LIGHT_AMBER, AMBER),
    ("7", "Optimise", "cost down, gates\nstay green", LIGHT_TEAL, TEAL),
    ("8", "Package", "deliverables +\nreproducible log", LIGHT, NAVY),
]
# serpentine: top row 1-4 left->right, bottom row 5-8 left->right below 4..1?
# Use two rows of four, flow 1-4 top, down to 5 under 4, then 6,7,8 right->left is
# confusing; instead bottom row 5-8 left->right with a long connector 4 -> 5.
bw, bh = 2.35, 1.55
xs = [0.35, 2.95, 5.55, 8.15]
top_y, bot_y = 4.95, 2.15
pos = {}
for i, (num, title, sub, face, edge) in enumerate(steps):
    x = xs[i % 4]
    y = top_y if i < 4 else bot_y
    pos[num] = (x, y)
    ax.add_patch(FancyBboxPatch((x, y), bw, bh,
                                boxstyle="round,pad=0.06,rounding_size=0.14",
                                facecolor=face, edgecolor=edge, linewidth=2))
    ax.text(x + bw/2, y + bh - 0.34, f"{num}  {title}", ha="center",
            fontsize=16, fontweight="bold", color=edge)
    ax.text(x + bw/2, y + 0.52, sub, ha="center", va="center",
            fontsize=11.5, color="#1e293b", linespacing=1.35)

def arrow(p1, p2, color=NAVY, style="-", rad=0.0, lw=2.2):
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle="-|>", mutation_scale=22,
                                 color=color, linewidth=lw, linestyle=style,
                                 connectionstyle=f"arc3,rad={rad}",
                                 shrinkA=2, shrinkB=2))

# top row 1->2->3->4
for a, b in [("1", "2"), ("2", "3"), ("3", "4")]:
    (x1, y1), (x2, y2) = pos[a], pos[b]
    arrow((x1 + bw + 0.06, y1 + bh/2), (x2 - 0.06, y2 + bh/2))
# 4 -> 5 : down then left along the gap between rows
x4, y4 = pos["4"]; x5, y5 = pos["5"]
ax.plot([x4 + bw/2, x4 + bw/2], [y4 - 0.02, 4.55], color=NAVY, lw=2.2)
ax.plot([x5 + bw/2, x4 + bw/2], [4.55, 4.55], color=NAVY, lw=2.2)
arrow((x5 + bw/2, 4.55), (x5 + bw/2, y5 + bh + 0.08))
# bottom row 5 -> 6 (fail), 6 is repair; pass path 5 -> 7 drawn below
for a, b in [("7", "8")]:  # no 6->7: repair loops back; only PASS reaches Optimise
    (x1, y1), (x2, y2) = pos[a], pos[b]
    arrow((x1 + bw + 0.06, y1 + bh/2), (x2 - 0.06, y2 + bh/2))
x5, y5 = pos["5"]; x6, y6 = pos["6"]
arrow((x5 + bw + 0.06, y5 + bh/2 + 0.28), (x6 - 0.06, y6 + bh/2 + 0.28), color=AMBER)
ax.text((x5 + bw + x6)/2, y5 + bh/2 + 0.55, "FAIL", ha="center", zorder=5,
        fontsize=10.5, fontweight="bold", color=AMBER,
        bbox=dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor="none"))
# pass: 5 -> 7 along bottom, skipping repair
x7, y7 = pos["7"]
ax.plot([x5 + bw/2, x5 + bw/2], [y5 - 0.02, 1.55], color=TEAL, lw=2.2)
ax.plot([x5 + bw/2, x7 + bw/2], [1.55, 1.55], color=TEAL, lw=2.2)
arrow((x7 + bw/2, 1.55), (x7 + bw/2, y7 - 0.08), color=TEAL)
ax.text((x5 + x7)/2 + bw/2, 1.28, "PASS — all gates green", ha="center",
        fontsize=11.5, fontweight="bold", color=TEAL)
# repair loop: 6 -> back up to 3 (Propose) / re-simulate, dashed amber on left of 6
x3, y3 = pos["3"]
ax.plot([x6 + bw/2, x6 + bw/2], [y6 + bh + 0.02, 4.32], color=AMBER, lw=2.2, ls=(0, (5, 3)))
ax.plot([x3 + bw/2, x6 + bw/2], [4.32, 4.32], color=AMBER, lw=2.2, ls=(0, (5, 3)))
arrow((x3 + bw/2, 4.32), (x3 + bw/2, y3 - 0.08), color=AMBER, style=(0, (5, 3)))
ax.text((x3 + x6)/2 + bw/2, 4.06, "re-propose → re-simulate → re-verify  (≤2 rounds, budget-aware)",
        ha="center", fontsize=11.5, fontweight="bold", color=AMBER, zorder=5,
        bbox=dict(boxstyle="round,pad=0.22", facecolor="white", edgecolor="none"))

ax.text(5.5, 0.72, "Gate list is the central artefact: every step reads/writes against it.",
        ha="center", fontsize=12, color=NAVY)
ax.text(5.5, 0.38, "Guards: time reserve · cancel → prompt done · usage reported · no-model skeleton fallback",
        ha="center", fontsize=11.5, color=GREY)
ax.text(5.5, 0.08, "Input: task prompt + project files (drawings, IFC/DXF, schedules, code excerpts, MCP services)",
        ha="center", fontsize=11, color=GREY, style="italic")

fig.tight_layout(pad=0.4)
fig.savefig("docs/fig1-architecture.png", bbox_inches="tight")
print("wrote docs/fig1-architecture.png")
