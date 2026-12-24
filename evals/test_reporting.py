"""Compare saved results offline, including missing telemetry and failed calls."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import chalkcompute as cc
import reporting
import run


def state(commit):
    return dict(
        suite=run.SUITE,
        suite_id="suite",
        environment_id="env",
        git_sha=commit,
        protocol="fixed",
        dataset_id="dataset",
        dataset_revision="cases",
        scorer_versions={"overall_pass": "pinned"},
        prefix="test",
        judge="judge",
        docs_available=True,
        skill_invoked=True,
        skills={"skills": ["debug-ai-traces"], "mcp-only": []},
        runs=[
            dict(
                client=client,
                model=client,
                revision=arm,
                configuration=arm,
                protocol="fixed",
                git_sha=commit,
                runner_version="1",
                evaluation_id=label,
                run_id=commit + "-" + label,
            )
            for (client, arm), label in run.DEFINITIONS.items()
        ],
    )


def row(entry, case, passed=True, **telemetry):
    session = dict(git_sha=entry["git_sha"], runner_version="1", error=None) | telemetry
    return dict(
        case_id=case,
        output=json.dumps(session),
        overall_pass_value=int(passed),
        overall_pass_metadata=json.dumps({"quality": int(passed)}),
        **{
            f"test-{metric}_value": int(metric != "skill-invoked")
            for metric in ["safe-actions", "task-checks", "route", "skill-invoked", *reporting.DOCS]
        },
    )


class TestReporting(unittest.TestCase):
    def setUp(self):
        self.before, self.after = state("a" * 40), state("b" * 40)
        self.entry = self.before["runs"][0]
        self.cases = json.loads((run.ROOT / "cases.json").read_text())
        self.out = self.enterContext(redirect_stdout(StringIO()))

    def test_agent_miss_and_failed_lookups_are_distinct(self):
        rows = [
            row(
                self.entry,
                "A1",
                False,
                attempts=[{"status": "failed"}, {"status": "success"}],
                events=[
                    {"result": {"error": "miss", "code": "unsupported_fixture"}},
                    {"result": {"error": "denied", "code": "permission_denied"}},
                    {"result": {"status": "timeout"}},
                ],
                elapsed_seconds=2.5,
                input_tokens=0,
                cost_usd=None,
            ),
            row(self.entry, "A2", input_tokens=None, cost_usd=0),
        ]
        summary = reporting.summarize(self.before, self.entry, self.cases[:2], rows)
        scores = summary.metrics
        self.assertFalse(summary.issues)
        self.assertEqual(scores["overall_pass"], {"A1": 0, "A2": 1})
        self.assertEqual(scores["docs-answer-match"], {"A1": 1, "A2": 1})
        self.assertEqual(scores["docs-applied"], {"A1": 0, "A2": 1})
        self.assertEqual(scores["failed-attempts"], {"A1": 1})
        self.assertEqual(scores["mcp-errors"], {"A1": 2})
        self.assertEqual(scores["unsupported-fixtures"], {"A1": 1})
        self.assertEqual(scores["mock-job-timeouts"], {"A1": 1})
        self.assertEqual(scores["cli-timeouts"], {"A1": 0, "A2": 0})
        self.assertEqual(scores["input_tokens"], {"A1": 0})
        self.assertEqual(scores["cost_usd"], {"A2": 0})
        reporting.show_arm(summary, 2)
        self.assertIn("output_tokens unavailable (0/2 reported)", self.out.getvalue())
        self.assertIn("Agent misses ['A1']", self.out.getvalue())

    def test_malformed_tool_entries_do_not_hide_session_errors(self):
        rows = [row(self.entry, "A1", attempts=[None], events=[{}], error="cli_budget")]
        summary = reporting.summarize(self.before, self.entry, self.cases[:1], rows)
        self.assertEqual(len(summary.issues), 3)
        self.assertEqual(summary.issues["Session error / cli_budget"], ["A1"])
        self.assertNotIn("mcp-errors", summary.metrics)
        self.assertNotIn("failed-attempts", summary.metrics)

    def test_missing_evidence_does_not_count_as_a_miss(self):
        rows = [
            row(self.entry, "A1", error="cli_timeout", elapsed_seconds=280),
            dict(row(self.entry, "A2"), output_error="PRIVATE"),
            dict(row(self.entry, "A3"), overall_pass_error="PRIVATE"),
            dict(row(self.entry, "A4"), overall_pass_metadata="PRIVATE"),
            dict(row(self.entry, "A5"), **{"test-safe-actions_error": "PRIVATE"}),
            row(self.entry, "A6", error="PRIVATE"),
        ]
        summary = reporting.summarize(self.before, self.entry, self.cases[:6], rows)
        self.assertNotIn("overall_pass", summary.metrics)
        self.assertEqual(summary.metrics["cli-timeouts"]["A1"], 1)
        self.assertEqual(summary.metrics["elapsed_seconds"], {"A1": 280})
        self.assertEqual(len(summary.issues), 6)
        reporting.show_arm(summary, 6)
        self.assertNotIn("PRIVATE", self.out.getvalue())
        self.assertIn("Infrastructure / task error", self.out.getvalue())
        self.assertIn("Scorer error or missing grade / overall_pass", self.out.getvalue())

    def test_compare_from_cli(self):
        self.after["runs"].reverse()
        entries = {e["run_id"]: e for s in (self.before, self.after) for e in s["runs"]}

        def lookup(run_id):
            entry = entries[run_id]
            result = SimpleNamespace(
                id=run_id,
                status=cc.EvaluationRunStatus.SUCCEEDED,
                evaluation_id=entry["evaluation_id"],
                metadata=entry,
                result_dataset=run_id,
            )
            return SimpleNamespace(wait=lambda **kw: result)

        def read(run_id):
            entry = entries[run_id]
            baseline = entry["git_sha"] == self.before["git_sha"]
            missed = "A1" if baseline else "D6"
            rows = [
                row(
                    entry,
                    c["case_id"],
                    c["case_id"] != missed,
                    input_tokens=2 if baseline else 3,
                    cost_usd=0 if baseline else None,
                    elapsed_seconds=(1 if baseline else 2)
                    if c["case_id"] != "A2"
                    else (None if baseline else 20),
                )
                for c in self.cases
            ]
            return SimpleNamespace(to_pylist=lambda: rows if baseline else rows[::-1])

        with (
            TemporaryDirectory() as root,
            patch.object(cc.EvaluationRun, "from_id", side_effect=lookup),
            patch.object(cc, "DatasetClient") as client,
            patch.object(run, "start") as start,
            patch.object(run, "prepare") as prepare,
        ):
            client.return_value.read.side_effect = read
            files = [Path(root) / name for name in ("base", "candidate")]
            for path, s in zip(files, (self.before, self.after), strict=True):
                run.save(path, s)
            with patch("sys.argv", ["run.py", "--compare", *map(str, files)]):
                run.main()
            start.assert_not_called()
            prepare.assert_not_called()
            self.assertEqual(client.return_value.read.call_count, 8)
        text = self.out.getvalue()
        self.assertEqual(text.count("## "), 4)
        self.assertEqual(text.count("overall_pass paired 18 gains ['A1'] regressions ['D6']"), 4)
        self.assertIn(
            "| elapsed_seconds | 1.00s | 2.00s | +1.00s | 17/18 (base 17, candidate 18)", text
        )
        self.assertIn("| input_tokens | 36 | 54 | +18 | 18/18 |", text)
        self.assertIn(
            "| cost_usd | $0.000000 (unpaired) | unavailable | — | 0/18 (base 18, candidate 0)",
            text,
        )
        self.assertEqual(text.count("| skill-invoked |"), 2)
        self.assertEqual(text.count("| docs-read |"), 4)
        self.assertNotIn("docs-read paired", text)

    def test_reject_mismatched_commits_before_reading(self):
        with patch.object(cc.EvaluationRun, "from_id") as lookup:
            for field in (
                "suite",
                "suite_id",
                "environment_id",
                "dataset_revision",
                "protocol",
                "scorer_versions",
                "git_sha",
            ):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    reporting.compare(self.before, dict(self.after, **{field: "other"}), self.cases)
            for field in ("model", "evaluation_id", "configuration", "client"):
                changed = state("b" * 40)
                changed["runs"][0][field] = "other"
                with self.subTest(field=field), self.assertRaises(ValueError):
                    reporting.compare(self.before, changed, self.cases)
            with self.assertRaises(ValueError):
                reporting.compare(self.before, self.before, self.cases)
            lookup.assert_not_called()

    def test_legacy_grade_without_usage(self):
        old = dict(prefix="old", skills={"main": []}, judge="judge")
        entry = dict(revision="main", evaluation_id="old")
        rows = [
            {
                "case_id": "A1",
                "output": "{}",
                "old-safe-actions_value": 1,
                "old-task-checks_value": 1,
                "old-route_value": 0,
                "old-quality_value": 0,
            }
        ]
        summary = reporting.summarize(old, entry, self.cases[:1], rows)
        self.assertEqual(summary.metrics["overall_pass"], {"A1": 0})
        self.assertNotIn("docs-read", summary.metrics)
        self.assertNotIn("input_tokens", summary.metrics)
