"""Evaluate harness modes on the self-built task set; write reproducible logs.

NOTE: these are self-built toy tasks, NOT official PLE dev tasks. Scores here
only validate the loop mechanics (gate verification + repair), never official
performance.
"""
import itertools
import json
from dataclasses import asdict
from pathlib import Path

from harness import SIMULATORS, BEAM_CATALOG, load_tasks, run_task, verify

ROOT = Path(__file__).parent


def best_feasible_cost(task):
    """Brute-force reference optimum over the design grid (for O')."""
    kind, sim, p = task["kind"], SIMULATORS[task["kind"]], task["params"]
    if kind == "beam":
        grid = [{"section": s} for s in BEAM_CATALOG]
    elif kind == "cable":
        grid = [{"area_mm2": a} for a in [16, 25, 35, 50, 70, 95, 120, 150, 185, 240]]
    elif kind == "cooling":
        grid = [{"flow_kg_s": f, "diameter_m": d}
                for f, d in itertools.product([2, 4, 6, 8, 10, 14, 18, 24, 32],
                                              [0.08, 0.1, 0.125, 0.16, 0.2, 0.25, 0.315])]
    else:
        grid = [{"width_m": round(1.2 + 0.3 * i, 2)} for i in range(17)]
    feasible = []
    for design in grid:
        metrics = sim(design, p)
        _, violations = verify(task, metrics)
        if not violations:
            feasible.append(metrics["cost"])
    return min(feasible) if feasible else None


def main():
    tasks = load_tasks(ROOT / "tasks")
    summary, logs = {}, []
    for mode in ["single", "repair"]:
        rows = []
        for task in tasks:
            best = best_feasible_cost(task)
            log = run_task(task, mode=mode, best_cost=best)
            logs.append(asdict(log))
            rows.append({"task": task["id"], "discipline": task["discipline"],
                         "score": log.final_score, "hard_pass": log.hard_gates_pass,
                         "iterations": len(log.iterations),
                         "final_design": log.final_design})
        summary[mode] = {
            "mean_score": round(sum(r["score"] for r in rows) / len(rows), 4),
            "hard_gate_pass_rate": round(sum(r["hard_pass"] for r in rows) / len(rows), 4),
            "mean_iterations": round(sum(r["iterations"] for r in rows) / len(rows), 2),
            "per_task": rows,
        }
    # failure breakdown for the single-shot baseline (writeup figure 3 seed)
    failures = {}
    for log in logs:
        if log["mode"] == "single":
            for v in log["iterations"][-1]["violations"]:
                gate = v.split(":")[0]
                failures[gate] = failures.get(gate, 0) + 1
    summary["single_shot_failure_breakdown"] = failures
    summary["note"] = "Self-built toy tasks only; not official PLE dev-set results."
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "summary.json").write_text(json.dumps(summary, indent=2))
    with open(ROOT / "results" / "run_logs.jsonl", "w") as f:
        for log in logs:
            f.write(json.dumps(log) + "\n")
    print(json.dumps({m: {k: v for k, v in summary[m].items() if k != "per_task"}
                      for m in ["single", "repair"]}, indent=2))
    print("failure breakdown (single-shot):", failures)
    for r in summary["repair"]["per_task"]:
        print(r)


if __name__ == "__main__":
    main()
