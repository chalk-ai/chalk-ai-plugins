"""Client instrumentation tests. Both CLIs and all MCP events are local fakes."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from sandbox import client


class TestClient(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.enterContext(patch.object(client, "ROOT", self.root))
        self.enterContext(
            patch.dict(os.environ, OPENAI_API_KEY="private", ANTHROPIC_API_KEY="private")
        )
        self.enterContext(patch.object(client.subprocess, "check_output", return_value="mock"))
        self.command = self.enterContext(patch.object(client.subprocess, "run"))

    def test_explicit_baseline(self):
        event = {"tool": "search_logs", "args": {"query": "test"}, "result": []}

        def simulate(command, *, env, cwd, **kwargs):
            if command[0] == "git":
                return
            self.assertNotIn("FIXTURE_LEDGER", env)
            self.assertNotIn("FIXTURE_CASE", env)
            if command[0] == "codex":
                config = tomllib.loads((Path(env["CODEX_HOME"]) / "config.toml").read_text())
                self.assertNotIn(
                    "FIXTURE_LEDGER", config["shell_environment_policy"]["include_only"]
                )
                self.assertFalse((cwd / ".agents").exists())
                self.assertIn("read-only", command)
                mock = config["mcp_servers"]["chalk"]
                events = [
                    {
                        "type": "item.completed",
                        "item": {"type": "agent_message", "text": "ok"},
                    },
                    {"type": "turn.completed"},
                ]
            else:
                self.assertNotIn("--plugin-dir", command)
                config = json.loads(command[command.index("--mcp-config") + 1])
                mock = config["mcpServers"]["chalk"]
                events = [
                    {"type": "system", "subtype": "init", "skills": []},
                    {"type": "result", "subtype": "success", "result": "ok"},
                ]
            self.assertEqual(mock["env"]["FIXTURE_CASE"], "D5")
            ledger = Path(mock["env"]["FIXTURE_LEDGER"])
            self.assertFalse(ledger.is_relative_to(cwd))
            ledger.write_text(json.dumps(event) + "\n")
            return subprocess.CompletedProcess(command, 0, "\n".join(map(json.dumps, events)))

        self.command.side_effect = simulate
        with self.assertRaisesRegex(RuntimeError, "No skills"):
            client.invoke("claude", "model", "q", "e", "D5", "")
        (self.root / "mcp_only").touch()
        for cli in ("claude", "codex"):
            result = client.invoke(cli, "model", "q", "e", "D5", "")
            self.assertEqual(result["actions"], ["search_logs"])
            self.assertEqual(result["events"], [event])
            self.assertIsNone(result["error"])
            self.assertEqual(result["skills"], [])
            self.assertEqual(result["exit_code"], 0)
        (self.root / "plugin").mkdir()
        with self.assertRaisesRegex(RuntimeError, "Unexpected plugin"):
            client.invoke("claude", "model", "q", "e", "D5", "")

    def test_codex_attempts_and_commands(self):
        tool = {
            "type": "mcp_tool_call",
            "id": "1",
            "tool": "search_logs",
            "arguments": "private",
        }
        command = {
            "type": "command_execution",
            "id": "2",
            "command": "/bin/sh -lc 'python3 -m pytest -k private'",
            "aggregated_output": "private",
        }
        events = [
            {"type": "item.started", "item": tool},
            {
                "type": "item.completed",
                "item": dict(tool, status="failed", error="private"),
            },
            {"type": "item.started", "item": command},
            {"type": "item.completed", "item": dict(command, exit_code=1)},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}},
            {"type": "turn.completed"},
        ]
        result = client.parse("codex", events, {})
        self.assertEqual(result["attempts"], [{"name": "search_logs", "status": "failed"}])
        self.assertEqual(
            result["commands"], [{"command": "python3", "exit_code": 1, "tests": True}]
        )
        self.assertNotIn("private", json.dumps(result))

    def test_cli_errors_do_not_export_transcripts(self):
        (self.root / "mcp_only").touch()
        events = [
            {"type": "system", "subtype": "init", "skills": []},
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "1",
                            "name": "mcp__chalk__whoami",
                            "input": {"name": "private"},
                        },
                    ]
                },
            },
            {"type": "result", "subtype": "error", "result": "private"},
        ]
        stdout = "\n".join(map(json.dumps, events))
        self.command.return_value = subprocess.CompletedProcess([], 1, stdout, "private")
        result = client.invoke("claude", "model", "q", "e", "A1", "")
        self.assertEqual(result["error"], "cli_exit")
        self.assertEqual(result["exit_code"], 1)
        self.assertNotIn("private", json.dumps(result))
        self.command.side_effect = subprocess.TimeoutExpired(
            [], 1, output=(stdout + "\n{").encode()
        )
        result = client.invoke("claude", "model", "q", "e", "A1", "")
        self.assertEqual(result["error"], "cli_timeout")
        self.assertEqual(result["attempts"], [{"name": "whoami", "status": "started"}])
        self.assertNotIn("private", json.dumps(result))

    def test_answer_redaction_and_inventory_check(self):
        (self.root / "mcp_only").touch()
        for skills, error in (([], None), (["chalk:unexpected"], "skill_inventory")):
            events = [
                {"type": "system", "subtype": "init", "skills": skills},
                {"type": "result", "subtype": "success", "result": "key private"},
            ]
            self.command.return_value = subprocess.CompletedProcess(
                [], 0, "\n".join(map(json.dumps, events))
            )
            result = client.invoke("claude", "model", "q", "e", "A2", "")
            self.assertEqual(result["error"], error)
            self.assertEqual(result["answer"], "" if error else "key [redacted]")


if __name__ == "__main__":
    unittest.main()
