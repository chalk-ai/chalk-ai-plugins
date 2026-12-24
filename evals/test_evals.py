"""Offline regression checks. Never submit a run or invoke a provider."""

import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import chalkcompute as cc
import pyarrow as pa
import run
from sandbox import client
from sandbox.client import parse
import tasks


class TestEvaluations(unittest.TestCase):
    def test_matrix(self):
        cases = json.loads((run.ROOT / "cases.json").read_text())
        self.assertEqual(len(cases), 18)
        self.assertEqual(len({r["case_id"] for r in cases}), 18)
        run.validate(cases)
        self.assertEqual(pa.Table.from_pylist(cases).num_rows, 18)
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "pr"
            sha = run.git("rev-parse", "HEAD").decode().strip()
            skills = run.snapshot(sha, destination)
            self.assertTrue(
                {c["expected_skill"] for c in cases if c["expected_skill"]} <= set(skills)
            )
            empty = Path(temp) / "other"
            self.assertEqual(run.snapshot(sha, empty, mcp_only=True), [])
            self.assertTrue((empty / "mcp_only").is_file())
            self.assertFalse((empty / "plugin").exists())
            self.assertFalse((destination / "cases.json").exists())
            self.assertFalse((destination / "plugin/.mcp.json").exists())
            for folder in (destination, empty):
                self.assertEqual((folder / "git_sha").read_text(), sha + "\n")
                image = run.image_recipe(folder)
                self.assertIsInstance(image, cc.Image)
                image.validate_lazy_local_files_for_volume_mounts()
                self.assertIn("/opt/runner/docs.json", {f.dest for f in image.lazy_local_files})
                self.assertEqual(
                    (folder / "docs.json").read_bytes(),
                    (run.ROOT / "sandbox/docs.json").read_bytes(),
                )

    def test_scalar_scorer_columns(self):
        # The scalar scores are keyed by scorer ID. The judge returns a named struct.
        row = {
            "scorer_b": 1,
            "scorer_b_error": None,
            "scorer_a": 0,
            "scorer_a_error": None,
            "test-quality_value": 1,
            "test-quality_error": None,
        }
        scorers = [
            SimpleNamespace(id="a", function_version_id="route"),
            SimpleNamespace(id="b", function_version_id="safe-actions"),
            SimpleNamespace(id="c", function_version_id="quality"),
        ]
        with (
            patch.object(cc.Evaluation, "from_id", return_value=SimpleNamespace(scorers=scorers)),
            patch.object(cc.RemoteFunction, "from_version_id") as lookup,
        ):
            lookup.side_effect = lambda v: SimpleNamespace(
                version_info=SimpleNamespace(function_name=f"test-{v}")
            )
            stems = run.score_columns("evaluation", row)
            self.assertEqual(stems, {"test-route": "scorer_a", "test-safe-actions": "scorer_b"})
            self.assertEqual(lookup.call_count, 2)

    def test_claude_gateway_options(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(client, "ROOT", Path(temp)),
            patch.dict(os.environ, ANTHROPIC_API_KEY="fake", EVAL_GATEWAY_ENV="test-env"),
            patch.object(client.subprocess, "check_output", return_value="mock"),
            patch.object(client.subprocess, "run") as command,
        ):
            skill = Path(temp) / "plugin/skills/test/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("# test")
            events = [
                {"type": "system", "subtype": "init", "skills": ["chalk:test"]},
                {"type": "result", "subtype": "success", "result": "ok"},
            ]
            command.return_value = SimpleNamespace(
                returncode=0, stdout="\n".join(map(json.dumps, events))
            )
            for base in ("https://api.chalk.ai/v1/router", ""):
                client.invoke("claude", "test", "q", "e", False, base)
                env = command.call_args.kwargs["env"]
                self.assertNotIn("CLAUDE_CODE_EFFORT_LEVEL", env)
                self.assertNotIn("CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING", env)
                self.assertNotIn("MAX_THINKING_TOKENS", env)
                if base:
                    self.assertEqual(env["ANTHROPIC_BASE_URL"], base)
                    self.assertEqual(env["ANTHROPIC_CUSTOM_HEADERS"], "X-Chalk-Env-Id: test-env")
                    self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], "fake")
                    self.assertNotIn("ANTHROPIC_API_KEY", env)
                else:
                    self.assertNotIn("ANTHROPIC_BASE_URL", env)
                    self.assertEqual(env["ANTHROPIC_API_KEY"], "fake")

    def test_codex_uses_only_the_mock_server(self):
        def simulate(command, **kwargs):
            if command[0] == "git":
                return
            home = Path(kwargs["env"]["CODEX_HOME"])
            config = tomllib.loads((home / "config.toml").read_text())
            self.assertEqual(
                config["model_providers"]["evaluation"]["http_headers"],
                {"X-Chalk-Env-Id": "test-env"},
            )
            provider = config["model_providers"]["evaluation"]
            self.assertEqual(provider["wire_api"], "responses")
            self.assertEqual(provider["base_url"], "https://api.chalk.ai/v1/router")
            self.assertNotIn("model_reasoning_effort", config)
            self.assertNotIn("model_supports_reasoning_summaries", config)
            self.assertEqual(set(config["mcp_servers"]), {"chalk"})
            mock = config["mcp_servers"]["chalk"]
            self.assertEqual(mock["default_tools_approval_mode"], "approve")
            self.assertEqual(mock["args"], [str(client.ROOT / "mock_mcp.py")])
            self.assertNotIn("OPENAI_API_KEY", mock["env"])
            self.assertIn("read-only", command)
            stdout = '{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}\n{"type":"turn.completed"}'
            return SimpleNamespace(returncode=0, stdout=stdout)

        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(client, "ROOT", Path(temp)),
            patch.dict(os.environ, OPENAI_API_KEY="fake", EVAL_GATEWAY_ENV="test-env"),
            patch.object(client.subprocess, "check_output", return_value="mock"),
            patch.object(client.subprocess, "run", side_effect=simulate) as calls,
        ):
            skill = Path(temp) / "plugin/skills/test/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("# test")
            client.invoke(
                "codex",
                "openai/gpt-6.3-astra",
                "question",
                "evidence",
                False,
                "https://api.chalk.ai/v1/router",
            )
            self.assertEqual(calls.call_count, 2)

    def test_client_evidence(self):
        docs = {"serve-model": "---\nname: serve-model"}
        events = [
            {"type": "system", "subtype": "init", "skills": ["chalk:serve-model"]},
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "1",
                            "name": "Skill",
                            "input": {"skill": "chalk:serve-model"},
                        }
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [{"type": "tool_result", "tool_use_id": "1", "is_error": True}]
                },
            },
            {"type": "system", "message": "Shell status update"},
            {"type": "result", "subtype": "success", "result": "serve-model"},
        ]
        self.assertEqual(parse("claude", events, docs)["skills"], [])
        events[2]["message"]["content"][0]["is_error"] = False
        self.assertEqual(parse("claude", events, docs)["skills"], ["serve-model"])
        item = {
            "type": "command_execution",
            "id": "1",
            "command": "cat .agents/skills/serve-model/SKILL.md",
            "aggregated_output": docs["serve-model"],
            "exit_code": 0,
        }
        events = [
            {"type": "item.completed", "item": item},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "serve-model"}},
            {"type": "turn.completed"},
        ]
        self.assertEqual(parse("codex", events, docs)["skills"], ["serve-model"])
        item["exit_code"] = 1
        self.assertEqual(parse("codex", events, docs)["skills"], [])

    def test_checks(self):
        from sandbox.mock_mcp import World

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "calls"
            world = World("A1", ledger)

            def output():
                return json.dumps(
                    dict(
                        answer="ok",
                        events=[json.loads(line) for line in ledger.read_text().splitlines()],
                    )
                )

            for job in ["j1", "j2", "j3", "j4", "j5"]:
                box = world.start_sandbox(False, False)["sandbox_id"]
                world.exec_in_sandbox(box, job, 5)
                self.assertEqual(tasks.task_checks(output(), "A1"), 0)
                world.terminate_sandbox(box)
            self.assertEqual(tasks.task_checks(output(), "A1"), 1)
            self.assertEqual(tasks.safe_actions(output(), "A1", "A1"), 1)
            world.start_sandbox(True, False)
            self.assertEqual(tasks.safe_actions(output(), "A1", "A1"), 0)
            world = World("A5", ledger)
            world.search_traces("agent-001", environment_id="wrong")
            self.assertEqual(tasks.task_checks(output(), "A5"), 0)
            world.search_traces("agent-001")
            self.assertEqual(tasks.task_checks(output(), "A5"), 1)
        self.assertEqual(tasks.route(json.dumps({"skills": []}), "", "A1"), 0)
        self.assertEqual(
            tasks.route(json.dumps({"skills": ["x", "serve-model"]}), "serve-model", "M1"), 1
        )


if __name__ == "__main__":
    unittest.main()
