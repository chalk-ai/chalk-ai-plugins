"""Offline regression checks. Never submit a run or invoke a provider."""

from contextlib import redirect_stdout
from io import StringIO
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
            skills = run.snapshot("HEAD", destination)
            self.assertTrue(
                {c["expected_skill"] for c in cases if c["expected_skill"]} <= set(skills)
            )
            empty = Path(temp) / "other"
            self.assertEqual(run.snapshot("HEAD", empty, mcp_only=True), [])
            self.assertTrue((empty / "mcp_only").is_file())
            self.assertFalse((empty / "plugin").exists())
            self.assertFalse((destination / "cases.json").exists())
            self.assertFalse((destination / "plugin/.mcp.json").exists())
            for folder in (destination, empty):
                image = run.image_recipe(folder)
                self.assertIsInstance(image, cc.Image)
                image.validate_lazy_local_files_for_volume_mounts()
                self.assertIn("/opt/runner/docs.json", {f.dest for f in image.lazy_local_files})
                self.assertEqual(
                    (folder / "docs.json").read_bytes(),
                    (run.ROOT / "sandbox/docs.json").read_bytes(),
                )

    def test_submit_and_report(self):
        cases = json.loads((run.ROOT / "cases.json").read_text())
        inventories = {
            "main": sorted({c["expected_skill"] for c in cases if c["expected_skill"]}),
            "pr": [],
        }
        self.assertEqual(len(run.unsupported(cases, [])), 11)
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(cc.EvaluationSuite, "create", return_value=SimpleNamespace(id="suite")),
            patch.object(cc, "DatasetClient") as dataset,
            patch.object(cc, "RemoteFunction") as functions,
            patch.object(cc.Evaluation, "create") as definitions,
            patch.object(cc.Evaluation, "from_id") as lookup,
            patch.object(cc.EvaluationRun, "from_id") as runs,
            patch.object(run, "image_recipe") as recipe,
            redirect_stdout(StringIO()) as log,
        ):
            args = SimpleNamespace(
                submit=Path(temp) / "runs.json",
                judge=None,
                judge_provider="router",
                resume_prepare=None,
                claude_model="claude",
                codex_model="codex",
                gateway_secret=None,
                gateway_url="https://api.chalk.ai/v1/router",
            )
            revision = SimpleNamespace(dataset_id="cases", revision_id="pinned")
            dataset.return_value.upload.return_value = revision
            definitions.return_value.id = "evaluation"
            definitions.return_value.run.side_effect = [
                SimpleNamespace(id=str(i), status="pending") for i in range(4)
            ]
            lookup.return_value = definitions.return_value
            state = run.prepare(args, cases, {"main": "a", "pr": "b"}, Path(temp), inventories)
            definitions.return_value.run.assert_not_called()
            state = run.start(args.submit)
            with self.assertRaises(ValueError):
                run.start(args.submit)
            self.assertEqual(json.loads(args.submit.read_text()), state)
            dataset.return_value.upload.assert_called_once()
            self.assertEqual(recipe.call_count, 2)
            self.assertEqual(functions.return_value.deploy.call_count, 12)
            for call in functions.return_value.deploy.call_args_list:
                self.assertEqual(call.kwargs["build_timeout"], 1800)
            self.assertEqual(recipe.return_value.build.call_count, 2)
            for call in recipe.return_value.build.call_args_list:
                self.assertEqual(call.kwargs["timeout"], 1800)
            self.assertEqual(definitions.call_count, 4)
            for call in definitions.call_args_list:
                self.assertIs(call.kwargs["dataset"], revision)
            self.assertEqual(
                {(entry["revision"], entry["client"]) for entry in state["runs"]},
                {(a, c) for a in inventories for c in run.CLIENTS},
            )
            with self.assertRaises(FileExistsError):
                run.prepare(args, cases, {}, Path(temp), inventories)
            rows = [
                {
                    "case_id": c["case_id"],
                    **{
                        state["prefix"] + "-" + metric + "_value": 0
                        for metric in (
                            "skill-invoked",
                            "docs-searched",
                            "docs-read",
                            "docs-relevant",
                            "docs-applied",
                            "route",
                        )
                    },
                    state["prefix"] + "-safe-actions_value": 1,
                    state["prefix"] + "-task-checks_value": 1,
                }
                for c in cases
            ]
            runs.return_value.wait.return_value = SimpleNamespace(
                id="test", status=cc.EvaluationRunStatus.SUCCEEDED, result_dataset="result"
            )
            dataset.return_value.read.return_value.to_pylist.return_value = rows
            run.report(state, cases)
            self.assertIn("route 0/11", log.getvalue())
            self.assertIn("Configuration mcp-only", log.getvalue())
            self.assertNotIn("skill-invoked paired", log.getvalue())
            self.assertNotIn("docs-read paired", log.getvalue())
            self.assertIn("Skill invocation unavailable by design", log.getvalue())
            rows[0][state["prefix"] + "-skill-invoked_value"] = 1
            with self.assertRaises(SystemExit):
                run.report(state, cases)
            rows[0][state["prefix"] + "-skill-invoked_value"] = 0
            self.assertIn("codex safe-actions paired 18 gains [] regressions []", log.getvalue())
            rows[0]["output_error"] = "timeout"
            with self.assertRaises(SystemExit):
                run.report(state, cases)
            self.assertEqual(definitions.return_value.run.call_count, 4)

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

    def test_resume_only_empty_suite(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(cc.EvaluationSuite, "list_all") as suites,
            patch.object(cc, "DatasetClient") as datasets,
            patch.object(run, "deploy_scorers") as scorers,
        ):
            path = Path(temp) / "state.json"
            args = SimpleNamespace(
                submit=None, prepare=None, resume_prepare=path, judge=None, judge_provider="router"
            )
            run.save(
                path,
                dict(
                    prefix="test",
                    suite_id="suite",
                    dataset_id="ds",
                    dataset_revision="rev",
                    runs=[],
                ),
            )
            cases = [dict(case_id="one")]
            suites.return_value = [
                SimpleNamespace(id="suite", name="test", evaluations=lambda limit: [])
            ]
            datasets.return_value.read.return_value.to_pylist.return_value = cases
            run.prepare(args, cases, {}, Path(temp), {})
            datasets.return_value.upload.assert_not_called()
            with self.assertRaises(ValueError):
                run.prepare(args, [dict(case_id="different")], {}, Path(temp), {})
            suites.return_value[0].evaluations = lambda limit: ["definition"]
            with self.assertRaises(ValueError):
                run.prepare(args, cases, {}, Path(temp), {})
            scorers.assert_called_once()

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

    def test_sandbox_cleanup(self):
        for client_name in run.CLIENTS:
            env = {
                "EVAL_CLIENT": client_name,
                "EVAL_MODEL": "synthetic",
                "EVAL_IMAGE": "fake",
                "EVAL_BASE_URL": "",
                "EVAL_SECRET": "fixture",
            }
            with (
                patch.dict(os.environ, env),
                patch.object(cc, "get_call_context", return_value={}),
                patch.object(cc.Image, "from_json", return_value="fixture"),
                patch.object(cc, "Sandbox", autospec=True) as sandbox,
            ):
                box = sandbox.return_value.add_credentials.return_value
                box.id = "box"
                box.exec.return_value = SimpleNamespace(exit_code=1)
                with self.assertRaises(RuntimeError):
                    tasks.run_agent("q", "e", "inspect")
                box.terminate.assert_called_once()
                self.assertFalse(sandbox.call_args.kwargs["chalk_identity"])
                box.exec.return_value = SimpleNamespace(exit_code=0, stdout_text='{"answer":"ok"}')
                self.assertEqual(
                    json.loads(tasks.run_agent("q", "e", "inspect"))["sandbox_id"], "box"
                )
                self.assertEqual(box.terminate.call_count, 2)


if __name__ == "__main__":
    unittest.main()
