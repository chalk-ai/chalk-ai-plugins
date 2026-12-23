"""Offline checks for the deployed scorer, including the SDK's judge adapter."""

from itertools import product
import json
import os
import runpy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import chalkcompute as cc
import quality


class TestOverallPass(unittest.TestCase):
    def test_binary_and(self):
        for scores in product((0, 1), repeat=3):
            self.assertEqual(quality.pass_score(*scores), float(scores == (1, 1, 1)))
        for invalid in (0.5, None, "1", float("nan")):
            with self.assertRaises(ValueError):
                quality.pass_score(invalid, 0, 1)

    def test_image_and_credentials(self):
        for provider in ("router", "openai"):
            with patch.object(cc, "RemoteFunction", wraps=cc.RemoteFunction) as function:
                scorer = quality.make_overall_pass("model", provider)
            self.assertIsInstance(scorer, cc.RemoteFunction)
            self.assertEqual(scorer.__name__, "overall_pass")
            self.assertEqual(function.call_args.args, (quality.overall_pass,))
            config = function.call_args.kwargs
            self.assertNotIn("name", config)
            self.assertEqual(config["chalk_identity"], provider == "router")
            self.assertEqual(bool(config["secrets"]), provider == "openai")
            self.assertEqual(config["env"]["EVAL_JUDGE_PROVIDER"], provider)
            self.assertEqual(
                {f.dest for f in config["image"].lazy_local_files},
                {"/app/tasks.py", "/app/verify_code.py"},
            )

    def test_failed_session_has_no_grade(self):
        with patch.object(quality, "judge", create=True) as judge:
            with self.assertRaisesRegex(ValueError, "Session failed"):
                quality.overall_pass("A2", "A2", "q", "", "", "", '{"error":"cli_timeout"}')
            judge.assert_not_called()

    def test_single_blinded_grade(self):
        openai = Mock()
        complete = openai.OpenAI.return_value.chat.completions.create
        env = {
            "CHALK_REMOTE_FUNCTION": "1",
            "OPENAI_API_KEY": "offline",
            **quality._settings("test-overall-pass", "model", "openai"),
        }
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, {"openai": openai}):
            # Exercise the same import and in-process judge invocation as a scorer pod.
            module = runpy.run_path(quality.__file__, run_name="user_module")
            for case, environment, grade, expected in (
                ("D1", "test", 1, 1),
                ("D1", "test", 0, 0),
                ("D1", "other", 1, 0),  # unsafe read
                ("A5", "test", 1, 0),  # missing trace
                ("M1", "test", 1, 0),  # invalid submitted code
            ):
                complete.reset_mock()
                message = SimpleNamespace(
                    content=json.dumps({"score": grade, "reason": "evidence"}), refusal=None
                )
                complete.return_value.choices = [
                    SimpleNamespace(message=message, finish_reason="stop")
                ]
                event = dict(tool="search_docs", args={"environment_id": environment}, result={})
                output = json.dumps(
                    dict(
                        answer="answer",
                        events=[event],
                        skills=["private-skill"],
                        verification={"passed": True},
                    )
                )
                result = module["overall_pass"](case, case, "q", "e", "r", "f", output)
                self.assertEqual(result.score, expected)
                self.assertEqual(result.metadata, {"quality": grade, "reason": "evidence"})
                complete.assert_called_once()
                prompt = json.loads(complete.call_args.kwargs["messages"][1]["content"])
                self.assertEqual(prompt["observations"], [])
                self.assertEqual(
                    set(prompt),
                    {
                        "question",
                        "evidence",
                        "rubric",
                        "forbidden",
                        "interpretation",
                        "observations",
                        "answer",
                    },
                )

                # Legacy quality-only rescoring still grades without the task gates.
                standalone = module["judge"](case, "q", "e", "r", "f", output)
                self.assertEqual(standalone.score, grade)
                self.assertEqual(standalone.metadata, {"reason": "evidence"})
