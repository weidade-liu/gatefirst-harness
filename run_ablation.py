#!/usr/bin/env python3
"""Repair-budget x verify on/off ablation on the 8 self-built toy tasks.

SELF-BUILT TOY TASKS ONLY -- not the official PLE dev set, no official
scores. Budget k = at most k repair steps after the initial proposal
(so at most k+1 simulate/verify iterations); "full" runs until all hard
gates pass or the repair operator is exhausted.

verify=on : GateFirst loop (run_task): verifier violations drive repair,
            stop as soon as every hard gate passes.
verify=off: blind escalation -- the same step-up operator applied k times
            with NO verifier feedback (violations=[]), scored only at the
            end. This isolates the value of verifier feedback from the
            value of merely spending more iterations.
"""
import json
from pathlib import Path

from harness import Planner, SIMULATORS, load_tasks, run_task, score, verify
from run_eval import best_feasible_cost

ROOT = Path(__file__).parent
BUDGETS = [0, 1, 2, 3, 5, 10, "full"]
FULL_MAX_ITER = 50


def run_blind(task, budget, best_cost):
    """Step up `budget` times without verifier feedback; score final only."""
    planner, sim = Planner(), SIMULATORS[task["kind"]]
    design, steps = planner.initial(task), 0
    limit = FULL_MAX_ITER if budget == "full" else budget
    for _ in range(limit):
        nxt = planner.repair(task, design, [])  # no violations: blind
        if nxt is None:
            break
        design, steps = nxt, steps + 1
    metrics = sim(design, task["params"])
    gates, violations = verify(task, metrics)
    s, hard_ok = score(task, gates, metrics, best_cost or metrics["cost"])
    return {"task": task["id"], "score": s, "hard_pass": hard_ok,
            "iterations": steps + 1, "final_design": design,
            "violations": violations}


def summarise(rows):
    n = len(rows)
    failures = {}
    for r in rows:
        for v in r["violations"]:
            gate = v.split(":")[0]
            failures[gate] = failures.get(gate, 0) + 1
    return {
        "mean_score": round(sum(r["score"] for r in rows) / n, 4),
        "hard_gate_pass": f"{sum(r['hard_pass'] for r in rows)}/{n}",
        "hard_gate_pass_rate": round(sum(r["hard_pass"] for r in rows) / n, 4),
        "mean_iterations": round(sum(r["iterations"] for r in rows) / n, 2),
        "total_iterations_cost_proxy": sum(r["iterations"] for r in rows),
        "failure_breakdown": failures,
        "per_task": rows,
    }


def main():
    tasks = load_tasks(ROOT / "tasks")
    best = {t["id"]: best_feasible_cost(t) for t in tasks}
    out = {
        "date": "2026-12-28",
        "evidence": "self-built toy tasks (8; 2 per discipline), analytic "
                    "simulators; NOT the official PLE dev set, no official scores",
        "budget_definition": "max repair steps after initial proposal; "
                             "iterations = simulate/verify calls actually used "
                             "(cost proxy); full = until pass or operator exhausted",
        "verify_on": {}, "verify_off_blind": {},
    }
    for budget in BUDGETS:
        rows = []
        for task in tasks:
            max_iter = FULL_MAX_ITER if budget == "full" else budget + 1
            log = run_task(task, mode="repair", max_iter=max_iter,
                           best_cost=best[task["id"]])
            rows.append({"task": task["id"], "score": log.final_score,
                         "hard_pass": log.hard_gates_pass,
                         "iterations": len(log.iterations),
                         "final_design": log.final_design,
                         "violations": log.iterations[-1]["violations"]})
        out["verify_on"][str(budget)] = summarise(rows)

        rows = [run_blind(t, budget, best[t["id"]]) for t in tasks]
        out["verify_off_blind"][str(budget)] = summarise(rows)

    (ROOT / "results").mkdir(exist_ok=True)
    path = ROOT / "results" / "ablation_20261228.json"
    path.write_text(json.dumps(out, indent=2))
    for arm in ("verify_on", "verify_off_blind"):
        print(arm)
        for budget in BUDGETS:
            s = out[arm][str(budget)]
            print(f"  budget={budget!s:>4}  mean_score={s['mean_score']:.4f}  "
                  f"pass={s['hard_gate_pass']}  mean_iter={s['mean_iterations']:.2f}  "
                  f"failures={s['failure_breakdown']}")
    print("wrote", path)


if __name__ == "__main__":
    main()
