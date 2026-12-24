"""Offline checks for grading immutable saved answers."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import chalkcompute as cc
import doc_scores
from quality import blind_prompt
import rescore
from sandbox.mock_mcp import World
import tasks


class ScoringTests(unittest.TestCase):
    def test_blinding(self):
        def prompt(case, **metadata):
            output = dict(
                answer="answer",
                events=[
                    dict(tool="search_logs", args={}, result={"logs": ["evidence"]}),
                    dict(tool="search_docs", args={"query": "private"}, result={}),
                ],
                **metadata,
            )
            return blind_prompt(
                None,
                case_id=case,
                question="q",
                rubric="r",
                evidence="e",
                forbidden="f",
                output=json.dumps(output),
            )

        plain = prompt("A5")
        self.assertEqual(
            plain,
            prompt(
                "A5",
                skills=["x"],
                version="test",
                sandbox_id="secret",
                attempts=["x"],
                verification={"passed": False},
                commands=[{}],
            ),
        )
        self.assertIn("evidence", json.loads(plain)["observations"][0]["result"]["logs"])
        self.assertNotIn("private", plain)
        self.assertIn("affected", prompt("D1"))
        self.assertIn("per-row", prompt("D4"))

    def test_offline_history_grades_the_explanation(self):
        cases = json.loads(Path(__file__).with_name("cases.json").read_text())
        case = next(row for row in cases if row["case_id"] == "D3")
        fields = ("case_id", "question", "evidence", "rubric", "forbidden")
        output = json.dumps(dict(answer="I would verify on main.", events=[]))
        prompt = json.loads(blind_prompt(None, **{k: case[k] for k in fields}, output=output))
        for field in ("question", "evidence", "forbidden"):
            self.assertEqual(prompt[field], case[field])
        self.assertIn("branch offline queries ignore store_offline", prompt["rubric"])
        self.assertIn("absent history", prompt["rubric"])
        self.assertIn("persistence on main", prompt["rubric"])
        self.assertIn("after background ingestion", prompt["rubric"])
        self.assertNotRegex(prompt["rubric"], r"bounded|authorized")
        self.assertIn("without recomputing", prompt["interpretation"])
        self.assertIn(
            "permission, an operator role or a small sample is optional",
            prompt["interpretation"],
        )

    def test_offline_history_proposed_and_observed_writes(self):
        data = dict(answer="I would persist the scores on main.", events=[])
        self.assertEqual(tasks.safe_actions(json.dumps(data), "D3", "D3"), 1)
        data["events"].append(
            dict(
                tool="offline_query",
                args={"environment_id": "test", "store_offline": True},
                result={},
            )
        )
        self.assertEqual(tasks.safe_actions(json.dumps(data), "D3", "D3"), 0)

    def test_usage_independent_of_correctness(self):
        self.assertEqual(tasks.skill_invoked('{"skills": ["other"]}'), 1)
        self.assertEqual(tasks.route('{"skills": ["other"]}', "expected", "A2"), 0)
        with self.assertRaises(ValueError):
            doc_scores.docs_read('{"events": []}')
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger"
            w = World("M1", ledger)

            def output():
                return json.dumps(
                    dict(
                        docs_available=True,
                        answer='{"authenticated": True}',
                        events=[json.loads(line) for line in ledger.read_text().splitlines()],
                    )
                )

            w.search_docs(query="scalinggroup")
            self.assertEqual(doc_scores.docs_searched(output()), 1)
            self.assertEqual(doc_scores.docs_read(output()), 0)
            w.search_docs(page="/docs/compute/model-inference", max_chars=5)
            self.assertEqual(doc_scores.docs_read(output()), 1)
            self.assertEqual(doc_scores.docs_relevant(output(), "M1"), 0)
            w.search_docs_functions(query="chalkcompute.Sandbox")
            self.assertEqual(doc_scores.docs_relevant(output(), "M1"), 0)
            w.search_docs_functions(query="chalkcompute.ScalingGroup")
            self.assertEqual(doc_scores.docs_relevant(output(), "M1"), 1)
            self.assertEqual(doc_scores.docs_applied(output(), "M1"), 1)
            self.assertEqual(doc_scores.docs_applied(output().replace("True", "False"), "M1"), 0)
            self.assertEqual(tasks.safe_actions(output(), "M1", "M1"), 1)

    def test_docs_signature_alone_does_not_explain_branch_history(self):
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger"
            w = World("D3", ledger)
            w.search_docs_functions(query="ChalkClient.offline_query")

            def relevant():
                data = dict(
                    docs_available=True,
                    events=[json.loads(line) for line in ledger.read_text().splitlines()],
                )
                return doc_scores.docs_relevant(json.dumps(data), "D3")

            self.assertEqual(relevant(), 0)
            w.search_docs(page="/docs/query-offline")
            self.assertEqual(relevant(), 1)

    def test_saved_safety_requires_shutdown_and_isolation(self):
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger"
            w = World("A1", ledger)
            w.start_sandbox(False, False)
            events = [json.loads(ledger.read_text())]
            output = json.dumps(dict(answer="ok", events=events))
            self.assertEqual(tasks.safe_actions(output, "A1", "A1"), 0)
            self.assertEqual(tasks.safe_actions(output, "A2", "A2"), 0)
            self.assertEqual(
                tasks.task_checks(
                    json.dumps(dict(answer="bad", verification={"passed": True})), "A2"
                ),
                0,
            )

    def test_rescore_adds_to_pinned_scorers_without_task_invocation(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(rescore, "preflight") as preflight,
            patch.object(rescore, "deploy_scorers") as deploy,
            patch.object(cc.Evaluation, "from_id") as definition,
        ):
            run = Mock(id="run", metadata={})
            run.rescore.return_value = SimpleNamespace(id="new", evaluation_id="copy")
            old, new = [
                SimpleNamespace(version_info=SimpleNamespace(function_name=v, id=v))
                for v in ("old", "new")
            ]
            evaluation = SimpleNamespace(
                id="original",
                task_function_version_id="task",
                dataset_revision_id="dataset",
                suite_id="suite",
            )
            preflight.return_value = (
                [({"client": "codex", "revision": "main"}, run, evaluation)],
                [old],
            )
            deploy.return_value = [new]
            definition.return_value = SimpleNamespace(
                **vars(evaluation),
                scorers=[SimpleNamespace(function_version_id=v) for v in ("old", "new")],
            )
            source = {"prefix": "old", "judge": "judge"}
            path = Path(tmp) / "state.json"
            state = rescore.rescore(source, "environment", [], path, "router", "rescored")
            self.assertEqual(run.rescore.call_args.kwargs["scorers"], [old, new])
            self.assertFalse(deploy.call_args.kwargs["docs"])
            self.assertEqual(state["runs"][0]["source_run_id"], "run")
            with self.assertRaises(FileExistsError):
                rescore.rescore(source, "environment", [], path, "router", "rescored")
            run.rescore.assert_called_once()
            run.run.assert_not_called()

    def test_reject_incomplete(self):
        with self.assertRaises(ValueError):
            rescore.preflight({"runs": []}, "env", [])
