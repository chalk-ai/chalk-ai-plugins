"""Exercise the task's snapshot checks without starting a sandbox or agent."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import chalkcompute as cc
import tasks


class TestSnapshot(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sha = "a" * 40
        (self.root / "git_sha").write_text(self.sha + "\n")
        self.metadata = dict(
            client="claude",
            model="synthetic",
            configuration="skills",
            git_sha=self.sha,
            runner_version="9007199254740993",
        )
        self.enterContext(
            patch.dict(
                os.environ,
                EVAL_CLIENT="claude",
                EVAL_MODEL="synthetic",
                EVAL_CONFIGURATION="skills",
                EVAL_IMAGE="fixed",
                EVAL_VOLUME="runner",
                EVAL_SECRET="fixture",
                EVAL_BASE_URL="",
            )
        )
        self.context = self.enterContext(
            patch.object(cc, "get_call_context", return_value={"x-chalk-evaluation-run-id": "run"})
        )
        self.lookup = self.enterContext(
            patch.object(
                cc.EvaluationRun, "from_id", return_value=SimpleNamespace(metadata=self.metadata)
            )
        )
        self.sandbox = self.enterContext(patch.object(cc, "Sandbox", autospec=True))
        self.box = self.sandbox.return_value.add_credentials.return_value
        self.box.id = "box"
        self.box.exec.side_effect = self.execute
        self.client = SimpleNamespace(exit_code=0, stdout_text='{"answer":"ok"}')

    def execute(self, command, *args, **kwargs):
        if args[0] == "/opt/runner/client.py":
            return self.client
        self.assertEqual(kwargs["workdir"], "/opt/runner")
        self.assertEqual(args[:3], ("-I", "-S", "-c"))
        result = subprocess.run(
            [sys.executable, *args], cwd=self.root, capture_output=True, text=True
        )
        return SimpleNamespace(exit_code=result.returncode, stdout_text=result.stdout)

    def test_pinned_snapshot(self):
        # Extra metadata must not override the deployed image or source volume.
        self.metadata.update(image="other", volume="untrusted")
        data = json.loads(tasks.run_agent("q", "e", "inspect"))
        self.lookup.assert_called_once_with("run")
        options = self.sandbox.call_args.kwargs
        self.assertFalse(options["chalk_identity"])
        self.assertEqual(options["image"], "fixed")
        self.assertEqual(
            options["volumes"],
            [cc.VolumeMount("runner", "/opt/runner", version_id=9007199254740993)],
        )
        self.assertEqual(data["sandbox_id"], "box")
        self.assertEqual(data["git_sha"], self.sha)
        self.assertEqual(data["runner_version"], self.metadata["runner_version"])
        self.box.terminate.assert_called_once()

    def test_requires_run_context(self):
        self.context.return_value = {}
        with self.assertRaisesRegex(ValueError, "run ID"):
            tasks.run_agent("q", "e", "inspect")
        self.lookup.assert_not_called()
        self.sandbox.assert_not_called()

    def test_invalid_metadata_before_sandbox(self):
        for field, values in {
            "client": ["codex"],
            "model": ["other"],
            "configuration": ["mcp-only"],
            "git_sha": [None, "A" * 40, "a" * 39, "z" * 40],
            "runner_version": [None, 3, "0", "-1", "1.0", "latest"],
        }.items():
            for value in values:
                with (
                    self.subTest(field=field, value=value),
                    patch.dict(self.metadata, {field: value}),
                ):
                    with self.assertRaisesRegex(ValueError, field):
                        tasks.run_agent("q", "e", "inspect")
        self.sandbox.assert_not_called()

    def test_wrong_commit_or_baseline_stops_before_client(self):
        for sha, marker in [("f" * 40 + "\n", False), (self.sha, False), (self.sha + "\n", True)]:
            with self.subTest(sha=sha, marker=marker):
                self.box.reset_mock()
                (self.root / "git_sha").write_text(sha)
                if marker:
                    (self.root / "mcp_only").touch()
                with self.assertRaisesRegex(RuntimeError, "Snapshot"):
                    tasks.run_agent("q", "e", "inspect")
                self.box.exec.assert_called_once()
                self.box.terminate.assert_called_once()

    def test_mcp_only_cleanup_on_client_failure(self):
        os.environ.update(EVAL_CLIENT="codex", EVAL_CONFIGURATION="mcp-only")
        self.metadata.update(client="codex", configuration="mcp-only")
        (self.root / "mcp_only").touch()
        self.client.exit_code = 1
        with self.assertRaisesRegex(RuntimeError, "codex exited 1"):
            tasks.run_agent("q", "e", "inspect")
        self.box.terminate.assert_called_once()
        self.assertFalse(self.sandbox.call_args.kwargs["chalk_identity"])
