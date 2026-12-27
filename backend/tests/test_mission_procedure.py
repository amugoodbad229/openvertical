import unittest

from backend.orchestrator import PROCEDURE, _task_progress


class MissionProcedureTests(unittest.TestCase):
    def test_parallel_status_is_independent_of_the_headline_stage(self):
        initial = {key: {"status": "queued", "depends_on": deps} for key, deps in PROCEDURE}

        def stage(tasks, name):
            return _task_progress(tasks, name, {"type": "stage"})

        state = stage(initial, "ecad")
        self.assertEqual(initial["ecad"]["status"], "queued")
        self.assertEqual(state["ecad"]["status"], "running")
        for name in ("aero_emag", "manifest", "cad", "warp_physics"):
            state = stage(state, name)
        self.assertEqual(state["cad"]["status"], "completed")
        state = _task_progress(state, "", {"type": "task", "id": "string_world", "status": "running"})
        self.assertEqual({key for key, value in state.items() if value["status"] == "running"},
                         {"warp_physics", "string_world"})
        state = stage(state, "string_world")
        self.assertEqual(state["warp_physics"]["status"], "running")
        state = _task_progress(state, "", {"type": "task", "id": "string_world", "status": "completed"})
        state = stage(state, "candidate_checks")
        self.assertEqual(state["warp_physics"]["status"], "completed")
        self.assertEqual(state["string_world"]["status"], "completed")
        self.assertEqual(state["candidate_checks"]["status"], "running")
        self.assertTrue(all(item["status"] == "completed" for item in stage(state, "complete").values()))
