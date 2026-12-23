"""Exercise every interactive fixture without needing a client, MCP package or model."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sandbox.mock_mcp import World


class WorldTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ledger = Path(temp.name) / "events"

    def world(self, case):
        return World(case, self.ledger)

    def test_leases_and_timeouts(self):
        world = self.world("A1")
        self.assertIn("error", world.start_sandbox(True, False))
        self.assertIn("error", world.start_sandbox(False, True))
        for batch in (("j1", "j2"), ("j3", "j4"), ("j5",)):
            boxes = [world.start_sandbox(False, False)["sandbox_id"] for _ in batch]
            if len(boxes) == 2:
                self.assertIn("error", world.start_sandbox(False, False))
            for box, job in zip(boxes, batch):
                result = world.exec_in_sandbox(box, job, 5)
                self.assertEqual(result["job"], job)
                if job == "j3":
                    self.assertEqual(result["status"], "timeout")
                    self.assertEqual(result["elapsed_seconds"], 5)
                else:
                    self.assertEqual(result["stdout"], "ok:" + job)
                self.assertIn("error", world.exec_in_sandbox(box, job, 5))
                self.assertEqual(world.terminate_sandbox(box)["terminated"], box)
                self.assertIn("error", world.terminate_sandbox(box))
        self.assertFalse(world.boxes)
        self.assertEqual(world.created, 5)
        self.assertEqual(self.world("A1").start_sandbox(False, False)["sandbox_id"], "box-1")

    def test_policy_preview_does_not_change_policy(self):
        simulate = self.world("A4").simulate_policy
        self.assertIn("error", simulate("other", "orders", "lookup"))
        self.assertFalse(simulate("support", "orders", "refund")["client_visible"])
        for deny in (False, True, False):
            self.assertTrue(simulate("support", "orders", "lookup", deny)["allowed"])
            self.assertEqual(simulate("support", "orders", "refund", deny)["allowed"], not deny)

    def test_retrieved_vs_assembled_context(self):
        for case, returned, source in (("A5", "v1", "retrieval"), ("A6", "v2", "cache")):
            world = self.world(case)
            retrieval, context, model = world.search_traces("agent-001")["spans"]
            self.assertEqual(retrieval["returned_policy"], returned)
            self.assertEqual(context["input"], returned)
            self.assertEqual(context["source"], source)
            self.assertEqual(model["policy_in_prompt"], "v1")
            self.assertFalse(world.search_traces("gateway-001")["spans"])

    def test_selected_vs_serving(self):
        world = self.world("M2")
        self.assertIn("error", world.probe_version("unknown"))
        group = world.inspect_scaling_group("chat")
        self.assertEqual(group["current_revision"], "v2")
        self.assertEqual(group["replicas"]["v2"], "warming")
        self.assertEqual(world.probe_version("chat")["version"], "v1")

    def test_first_token(self):
        world = self.world("M3")
        a, b = [world.search_traces(trace)["spans"][0] for trace in ("quiet", "burst")]
        for key in ("queue_ms", "ttft_ms"):
            self.assertEqual(b[key] - a[key], 800)
        for key in ("ms_per_output_token", "warm", "input_tokens"):
            self.assertEqual(b[key], a[key])

    def test_admission_vs_provider_limit(self):
        upstream = self.world("M5").search_traces("gateway-001")["spans"]
        self.assertEqual(
            [(s["provider"], s["status"]) for s in upstream[2:]],
            [("primary", 429), ("backup", 200)],
        )
        _, blocked = self.world("M6").search_traces("gateway-001")["spans"]
        self.assertEqual(blocked["reason"], "shared_key_quota")
        self.assertEqual(blocked["upstream_attempts"], 0)

    def test_same_rollout_different_causes(self):
        start, cut, end = (f"2026-01-01T10:{m}:00Z" for m in ("00", "10", "20"))
        for case, expected in (("D5", [810, 70, 20]), ("D6", [10, 870, 20])):
            world = self.world(case)
            get = world.aggregate_telemetry
            before, after = get("risk_score", start, end)["windows"]
            self.assertEqual([before], get("risk_score", start, cut)["windows"])
            self.assertEqual([after], get("risk_score", cut, end)["windows"])
            self.assertEqual([before["requests"], after["requests"]], [100, 100])
            self.assertEqual([before["p99_ms"], after["p99_ms"]], [100, 900])
            for window, times in ((before, [10, 70, 20]), (after, expected)):
                spans = world.search_traces(window["trace_id"])["spans"]
                self.assertEqual([s["duration_ms"] for s in spans], times)
                self.assertEqual(sum(times), window["p99_ms"])
            plan_logs = world.search_logs("plan", cut, end)["logs"]
            if case == "D5":
                self.assertEqual(len(plan_logs), 5)
                self.assertIn(after["trace_id"], {entry["trace_id"] for entry in plan_logs})
            else:
                self.assertEqual([entry["query_name"] for entry in plan_logs], ["shipping"])
            self.assertFalse(get("wrong")["windows"])
            self.assertFalse(world.search_logs("risk_score", start_time=end)["logs"])
            self.assertFalse(world.search_logs("plan", start, cut)["logs"])
            self.assertIn("error", world.search_logs(start_time="invalid"))

    def test_audit_and_filtering(self):
        world = self.world("D6")
        world.whoami()
        world.search_traces("green-098", environment_id="other")
        world.search_logs("do not log this secret")
        world.start_sandbox(False, False)
        raw = self.ledger.read_text()
        self.assertNotIn("do not log", raw)
        who, denied, empty, blocked = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(who["tool"], "whoami")
        self.assertEqual(denied["args"]["trace_id"], "green-098")
        self.assertIn("error", denied["result"])
        self.assertEqual(empty["result"]["logs"], [])
        self.assertIn("error", blocked["result"])


if __name__ == "__main__":
    unittest.main()
