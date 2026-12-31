"""GateFirst harness v0: parse -> propose -> simulate -> verify hard gates -> repair.

Design thesis (from PLE public findings): frontier agents satisfy ~91% of
constraints on average but only ~41% of deliverables pass *every* hard gate,
and the grading formula s = 0.4*p + 0.6*G*O' makes one failed hard gate
erase 60% of the score. So the harness is organised around hard gates:
never optimise cost until every gate passes, and treat verifier output as
the repair instruction.

This v0 uses deterministic solver-tools instead of an LLM so the loop is
fully reproducible offline. The Planner interface is where a model plugs in
for the real competition (model proposes, tools dispose).
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path


# ---------------------------------------------------------------- simulators
# Each simulator: design dict + task params -> metrics dict.
# Each verifier: metrics + limits -> list of gate results.

def sim_beam(design, p):
    """Simply supported beam, uniform load. Section from a small catalog."""
    sec = BEAM_CATALOG[design["section"]]
    L, w, E = p["span_m"], p["load_kn_m"] * 1000, 200e9
    I = sec["I_cm4"] * 1e-8
    M = w * L**2 / 8
    stress = M * (sec["depth_mm"] / 2000) / I / 1e6  # MPa
    deflection_mm = 5 * w * L**4 / (384 * E * I) * 1000
    return {"stress_mpa": stress, "deflection_mm": deflection_mm,
            "mass_kg": sec["mass_kg_m"] * L, "cost": sec["mass_kg_m"] * L * p["steel_cost_per_kg"]}


BEAM_CATALOG = {  # name: depth mm, I cm^4, mass kg/m (illustrative I-sections)
    "IPE200": {"depth_mm": 200, "I_cm4": 1943, "mass_kg_m": 22.4},
    "IPE270": {"depth_mm": 270, "I_cm4": 5790, "mass_kg_m": 36.1},
    "IPE330": {"depth_mm": 330, "I_cm4": 11770, "mass_kg_m": 49.1},
    "IPE400": {"depth_mm": 400, "I_cm4": 23130, "mass_kg_m": 66.3},
    "IPE500": {"depth_mm": 500, "I_cm4": 48200, "mass_kg_m": 90.7},
    "IPE600": {"depth_mm": 600, "I_cm4": 92080, "mass_kg_m": 122.0},
}


def sim_cable(design, p):
    """Three-phase feeder: voltage drop + ampacity (simplified)."""
    area = design["area_mm2"]
    rho = 0.0175  # ohm*mm2/m copper
    R = rho * p["length_m"] / area
    vdrop_pct = math.sqrt(3) * p["current_a"] * R * p["pf"] / p["voltage_v"] * 100
    ampacity = 11.0 * area**0.6  # rough derated ampacity curve
    return {"vdrop_pct": vdrop_pct, "ampacity_a": ampacity,
            "cost": area * p["length_m"] * p["copper_cost_factor"]}


def sim_cooling(design, p):
    """Cooling loop: pick flow + pipe diameter; heat removal vs pressure drop."""
    mdot, D = design["flow_kg_s"], design["diameter_m"]
    cp, rho, mu = 4186, 998, 1e-3
    q_kw = mdot * cp * p["dt_k"] / 1000
    v = mdot / (rho * math.pi * D**2 / 4)
    Re = rho * v * D / mu
    f = 0.316 * Re**-0.25 if Re > 4000 else 64 / max(Re, 1)
    dp_kpa = f * (p["pipe_length_m"] / D) * rho * v**2 / 2 / 1000
    pump_kw = dp_kpa * 1000 * (mdot / rho) / p["pump_eff"] / 1000
    return {"heat_kw": q_kw, "pressure_drop_kpa": dp_kpa, "velocity_m_s": v,
            "cost": pump_kw * 8760 * p["elec_cost_per_kwh"] * 10 + D * 1000 * p["pipe_cost_factor"]}


def sim_footing(design, p):
    """Square spread footing: bearing pressure + elastic settlement estimate."""
    B = design["width_m"]
    q_kpa = p["load_kn"] / B**2
    settlement_mm = q_kpa * B * (1 - 0.3**2) / (p["soil_E_mpa"] * 1000) * 1000 * 0.9
    concrete_m3 = B**2 * p["thickness_m"]
    return {"bearing_kpa": q_kpa, "settlement_mm": settlement_mm,
            "cost": concrete_m3 * p["concrete_cost_per_m3"]}


SIMULATORS = {"beam": sim_beam, "cable": sim_cable,
              "cooling": sim_cooling, "footing": sim_footing}


# ------------------------------------------------------------------- planner
class Planner:
    """Proposes an initial design and repairs from gate violations.

    v0 is rule-based (cheapest-first, then step up on violation) so runs are
    deterministic. In the competition build this is replaced by an LLM call
    with the same propose/repair contract.
    """

    def initial(self, task):
        kind = task["kind"]
        if kind == "beam":
            return {"section": "IPE200"}
        if kind == "cable":
            return {"area_mm2": 16}
        if kind == "cooling":
            return {"flow_kg_s": 2.0, "diameter_m": 0.08}
        if kind == "footing":
            return {"width_m": 1.2}
        raise ValueError(kind)

    def repair(self, task, design, violations):
        kind, d = task["kind"], dict(design)
        if kind == "beam":
            names = list(BEAM_CATALOG)
            i = names.index(d["section"])
            if i + 1 >= len(names):
                return None
            d["section"] = names[i + 1]
        elif kind == "cable":
            sizes = [16, 25, 35, 50, 70, 95, 120, 150, 185, 240]
            nxt = [s for s in sizes if s > d["area_mm2"]]
            if not nxt:
                return None
            d["area_mm2"] = nxt[0]
        elif kind == "cooling":
            # heat shortfall -> more flow; pressure/velocity -> bigger pipe
            if any("heat" in v for v in violations):
                d["flow_kg_s"] = round(d["flow_kg_s"] * 1.4, 3)
                d["diameter_m"] = round(d["diameter_m"] * 1.18, 4)  # keep velocity in check
            else:
                d["diameter_m"] = round(d["diameter_m"] * 1.25, 4)
            if d["flow_kg_s"] > 60 or d["diameter_m"] > 0.6:
                return None
        elif kind == "footing":
            d["width_m"] = round(d["width_m"] + 0.3, 2)
            if d["width_m"] > 6:
                return None
        return d


# ------------------------------------------------------------------ verifier
def verify(task, metrics):
    """Return (gates, violations). Gate: name, value, limit, passed, hard."""
    gates = []
    for g in task["gates"]:
        val = metrics[g["metric"]]
        passed = val <= g["limit"] if g["op"] == "<=" else val >= g["limit"]
        gates.append({**g, "value": round(val, 4), "passed": passed})
    violations = [f"{g['name']}: {g['metric']}={g['value']} violates {g['op']} {g['limit']}"
                  for g in gates if not g["passed"]]
    return gates, violations


def score(task, gates, metrics, best_cost):
    """PLE-style: s = 0.4*p + 0.6*G*O'  (p=gate pass share, G=all hard pass,
    O'=cost efficiency vs best known feasible cost, capped at 1)."""
    p_share = sum(g["passed"] for g in gates) / len(gates)
    hard_ok = all(g["passed"] for g in gates if g.get("hard", True))
    objective = min(1.0, best_cost / metrics["cost"]) if hard_ok and metrics["cost"] > 0 else 0.0
    return round(0.4 * p_share + 0.6 * (1 if hard_ok else 0) * objective, 4), hard_ok


# --------------------------------------------------------------------- loop
@dataclass
class RunLog:
    task_id: str
    mode: str
    iterations: list = field(default_factory=list)
    final_design: dict = field(default_factory=dict)
    final_score: float = 0.0
    hard_gates_pass: bool = False
    wall_s: float = 0.0


def run_task(task, mode="repair", max_iter=12, best_cost=None):
    """mode: 'single' = one shot, no verification loop (baseline ablation);
    'repair' = verify-and-repair until all hard gates pass."""
    planner, sim = Planner(), SIMULATORS[task["kind"]]
    log = RunLog(task_id=task["id"], mode=mode)
    t0 = time.time()
    design = planner.initial(task)
    budget = 1 if mode == "single" else max_iter
    for it in range(budget):
        metrics = sim(design, task["params"])
        gates, violations = verify(task, metrics)
        s, hard_ok = score(task, gates, metrics, best_cost or metrics["cost"])
        log.iterations.append({
            "iter": it, "design": dict(design),
            "metrics": {k: round(v, 4) for k, v in metrics.items()},
            "violations": violations, "score": s})
        log.final_design, log.final_score, log.hard_gates_pass = dict(design), s, hard_ok
        if hard_ok or mode == "single":
            break
        design = planner.repair(task, design, violations)
        if design is None:
            break
    log.wall_s = round(time.time() - t0, 4)
    return log


def load_tasks(directory):
    return [json.loads(p.read_text()) for p in sorted(Path(directory).glob("*.json"))]
