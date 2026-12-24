"""Offline checks for the metrics exported from CLI streams."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sandbox import client


class TestTelemetry(unittest.TestCase):
    def test_claude_session_totals_include_cache_once(self):
        result = client.parse(
            "claude",
            [
                {"type": "system", "subtype": "init", "skills": []},
                {"type": "assistant", "message": {"usage": {"input_tokens": 3}}},
                {
                    "type": "result",
                    "subtype": "success",
                    "result": "ok",
                    "usage": {
                        "input_tokens": 4,
                        "cache_read_input_tokens": 10,
                        "cache_creation_input_tokens": 5,
                        "output_tokens": 2,
                        "cache_creation": {"ephemeral_5m_input_tokens": 5},
                        "other": "private",
                    },
                    "total_cost_usd": 0.034,
                    "modelUsage": {"private": {"costUSD": 0.034}},
                },
            ],
            {},
        )
        self.assertEqual(result["input_tokens"], 19)
        self.assertEqual(result["output_tokens"], 2)
        self.assertEqual(result["cost_usd"], 0.034)
        self.assertNotIn("private", json.dumps(result))

    def test_codex_final_usage_excludes_duplicate_counters(self):
        result = client.parse(
            "codex",
            [
                {"type": "token_count", "usage": {"input_tokens": 100, "output_tokens": 3}},
                {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}},
                {
                    "type": "turn.completed",
                    "usage": {
                        "input_tokens": 120,
                        "cached_input_tokens": 90,
                        "cache_write_input_tokens": 5,
                        "output_tokens": 8,
                        "reasoning_output_tokens": 6,
                        "other": "private",
                    },
                },
            ],
            {},
        )
        self.assertEqual(result["input_tokens"], 120)
        self.assertEqual(result["output_tokens"], 8)
        self.assertIsNone(result["cost_usd"])
        self.assertNotIn("private", json.dumps(result))

    def test_codex_only_uses_explicit_usd_totals(self):
        for key in ("total_cost_usd", "cost_usd"):
            with self.subTest(key=key):
                turn = {"type": "turn.completed", key: 0.17}
                self.assertEqual(client.parse("codex", [turn], {})["cost_usd"], 0.17)
        usage = {"input_tokens": 2, "cost_usd": 0}
        self.assertEqual(client.reported_usage("codex", {"usage": usage})["cost_usd"], 0)

    def test_budget_errors_keep_reported_totals_including_zero(self):
        result = client.parse(
            "claude",
            [
                {"type": "system", "subtype": "init", "skills": []},
                {
                    "type": "result",
                    "subtype": "error_max_budget_usd",
                    "result": "private",
                    "usage": {"input_tokens": 0, "output_tokens": 0},
                    "total_cost_usd": 0,
                },
            ],
            {},
        )
        self.assertEqual(result["error"], "cli_budget")
        self.assertEqual(result["input_tokens"], 0)
        self.assertEqual(result["output_tokens"], 0)
        self.assertEqual(result["cost_usd"], 0)
        self.assertNotIn("private", json.dumps(result))

    def test_missing_or_invalid_values(self):
        for value in (None, -1, "private", {"private": 0}, False, float("inf"), float("nan")):
            with self.subTest(value=value):
                metrics = client.reported_usage(
                    "claude",
                    {
                        "usage": {
                            "input_tokens": 4,
                            "cache_read_input_tokens": value,
                            "output_tokens": value,
                        },
                        "total_cost_usd": value,
                    },
                )
                self.assertEqual(
                    metrics, dict(input_tokens=None, output_tokens=None, cost_usd=None)
                )

    def test_cli_elapsed_time_and_timeout(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(client, "ROOT", Path(tmp)),
            patch.dict(os.environ, ANTHROPIC_API_KEY="private"),
            patch.object(client.subprocess, "check_output", return_value="mock"),
            patch.object(client.subprocess, "run") as run,
            patch.object(client.time, "monotonic", side_effect=[10, 11.25, 100, 380]),
        ):
            (Path(tmp) / "mcp_only").touch()
            run.return_value = subprocess.CompletedProcess(
                [],
                0,
                stdout=(
                    '{"type":"system","subtype":"init","skills":[]}\n'
                    '{"type":"result","subtype":"success","result":"ok","usage":{"input_tokens":3}}'
                ),
            )
            done = client.invoke("claude", "model", "q", "e", "A2", "")
            self.assertEqual(done["elapsed_seconds"], 1.25)
            self.assertEqual(done["input_tokens"], 3)
            run.side_effect = subprocess.TimeoutExpired([], 280, output=b'{"type":"assistant"}')
            timeout = client.invoke("claude", "model", "q", "e", "A2", "")
            self.assertEqual(timeout["elapsed_seconds"], 280)
            self.assertEqual(timeout["error"], "cli_timeout")
            for key in ("input_tokens", "output_tokens", "cost_usd"):
                self.assertIsNone(timeout[key])

    def test_failed_attempts_do_not_export_error_contents(self):
        use = {"type": "tool_use", "id": "a", "name": "mcp__chalk__search_logs"}
        failure = {
            "type": "tool_result",
            "tool_use_id": "a",
            "is_error": True,
            "content": "private",
        }
        call = {"type": "mcp_tool_call", "id": "a", "tool": "search_logs"}
        for cli, events in {
            "claude": [
                {"type": "assistant", "message": {"content": [use]}},
                {"type": "user", "message": {"content": [failure]}},
            ],
            "codex": [
                {"type": "item.started", "item": call},
                {
                    "type": "item.completed",
                    "item": dict(call, status="completed", error={"message": "private"}),
                },
            ],
        }.items():
            with self.subTest(cli=cli):
                result = client.parse(cli, events, {})
                self.assertEqual(result["attempts"], [{"name": "search_logs", "status": "failed"}])
                self.assertNotIn("private", json.dumps(result))
