import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from harness import load_tasks, run_task, verify, SIMULATORS  # noqa: E402
from run_eval import best_feasible_cost  # noqa: E402

TASKS = load_tasks(Path(__file__).parent.parent / "tasks")


class TestHarness(unittest.TestCase):
    def test_eight_tasks_four_disciplines(self):
        self.assertEqual(len(TASKS), 8)
        self.assertEqual({t["discipline"] for t in TASKS},
                         {"structural", "civil", "electrical", "mechanical"})

    def test_repair_beats_single_shot(self):
        for mode, acc in [("single", []), ("repair", [])]:
            for t in TASKS:
                acc.append(run_task(t, mode=mode, best_cost=best_feasible_cost(t)).final_score)
            if mode == "single":
                single = sum(acc) / len(acc)
            else:
                repair = sum(acc) / len(acc)
        self.assertGreater(repair, single + 0.3)

    def test_repair_never_stops_with_fixable_violation_early(self):
        # footing_1 must end gate-clean
        t = [x for x in TASKS if x["id"] == "footing_1"][0]
        log = run_task(t, mode="repair", best_cost=best_feasible_cost(t))
        self.assertTrue(log.hard_gates_pass)
        self.assertGreater(len(log.iterations), 1)

    def test_verifier_flags_undersized_beam(self):
        t = [x for x in TASKS if x["id"] == "beam_1"][0]
        metrics = SIMULATORS["beam"]({"section": "IPE200"}, t["params"])
        _, violations = verify(t, metrics)
        self.assertTrue(any("deflection" in v for v in violations))

    def test_deterministic(self):
        t = TASKS[0]
        a = run_task(t, mode="repair", best_cost=best_feasible_cost(t))
        b = run_task(t, mode="repair", best_cost=best_feasible_cost(t))
        self.assertEqual(a.final_design, b.final_design)
        self.assertEqual(a.final_score, b.final_score)


if __name__ == "__main__":
    unittest.main()
