"""Two commits, one catalog. Exercise SDK handles with no network or model calls."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import chalkcompute as cc
from connectrpc.code import Code
from connectrpc.errors import ConnectError

import rescore
import run


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.enterContext(redirect_stdout(StringIO()))
        self.cases = json.loads((run.ROOT / "cases.json").read_text())
        self.skills = {
            "skills": sorted({c["expected_skill"] for c in self.cases if c["expected_skill"]}),
            "mcp-only": [],
        }
        self.assertEqual(len(run.unsupported(self.cases, [])), 11)
        for config in run.CONFIGURATIONS:
            (self.root / config).mkdir()
        self.snapshots = {}
        self.args = SimpleNamespace(
            prepare=None,
            submit=None,
            resume_prepare=None,
            judge="judge",
            judge_provider="router",
            claude_model="claude",
            codex_model="codex",
            gateway_secret=None,
            gateway_url="",
        )
        self.catalog = {}
        self.defs = {}
        self.runs = {}
        self.suites = [cc.EvaluationSuite("old", "skills-legacy")]
        self.api = Mock()
        self.api.list.side_effect = lambda **kw: self.defs.values()
        self.api.list_runs.side_effect = lambda evaluation_id, **kw: (
            r for r in self.runs.values() if r.evaluation_id == evaluation_id
        )
        self.api.run.side_effect = self.launch
        self.enterContext(patch.object(cc.EvaluationSuite, "list_all", return_value=self.suites))
        self.create_suite = self.enterContext(
            patch.object(cc.EvaluationSuite, "create", side_effect=self.new_suite)
        )
        self.enterContext(patch.object(cc.Evaluation, "create", side_effect=self.define))
        self.ds = self.enterContext(patch.object(cc, "DatasetClient")).return_value
        self.ds.upload.return_value = cc.DatasetRevisionRef(dataset_id="data", revision_id="cases")
        self.ds.read.return_value.to_pylist.return_value = self.cases
        self.build = self.enterContext(
            patch.object(cc.Image, "build", autospec=True, side_effect=self.build_image)
        )
        self.deploy = self.enterContext(
            patch.object(cc.RemoteFunction, "deploy", autospec=True, side_effect=self.register)
        )
        self.enterContext(patch.object(cc.RemoteFunction, "from_name", side_effect=self.by_name))
        self.enterContext(
            patch.object(
                cc.RemoteFunction,
                "from_version_id",
                side_effect=lambda v: self.catalog[v.removeprefix("v-")],
            )
        )

    def new_suite(self, name):
        suite = cc.EvaluationSuite("stable", name, environment_id="env", _client=self.api)
        self.suites.append(suite)
        return suite

    def build_image(self, image, *, name=None, timeout):
        self.assertEqual(timeout, 1800)
        if not name:
            return cc.Image.from_json(
                json.dumps({"schema_version": 1, "image_uri": "fixture:base", "volumes": []})
            )
        self.assertTrue(image._materialized)
        self.assertEqual(list(image.lazy_local_files_grouped_for_volume_mounts()), ["/opt/runner"])
        mount = cc.VolumeMount(
            name + "-opt-runner", "/opt/runner", version_id=2**53 + self.build.call_count
        )
        stamp = next(f for f in image.lazy_local_files if f.dest == "/opt/runner/git_sha")
        self.snapshots[str(mount.version_id)] = Path(stamp.src).read_text().strip()
        return SimpleNamespace(volumes=[mount], as_image_uri_if_possible=lambda: "fixture:base")

    def register(self, function, *, build_timeout):
        self.assertEqual(build_timeout, 1800)
        name = function._explicit_name or function.__name__
        function._version_info = SimpleNamespace(id="v-" + name, function_name=name)
        self.catalog[name] = function

    def by_name(self, name):
        if name not in self.catalog:
            raise ConnectError(Code.NOT_FOUND, "missing")
        return self.catalog[name]

    def define(self, name, *, task, scorers, dataset, metadata, suite_id):
        self.assertNotIn(name, self.defs)
        self.assertEqual(suite_id, "stable")
        d = cc.Evaluation(
            name,
            name,
            dataset,
            task.version_info.id,
            tuple(cc.EvaluationScorer(str(i), s.version_info.id) for i, s in enumerate(scorers)),
            metadata=metadata,
            suite_id=suite_id,
            _client=self.api,
        )
        self.defs[name] = d
        return d

    def launch(self, evaluation_id, *, metadata, **kwargs):
        key = str(len(self.runs))
        record = cc.EvaluationRun(
            key,
            evaluation_id,
            cc.EvaluationRunStatus.SUCCEEDED,
            metadata=metadata,
            result_dataset_id="results",
            result_dataset_revision_id=key,
        )
        self.runs[key] = record
        return record

    def prepare(self, ref, filename="state", *, resume=False):
        path = self.root / filename
        self.args.prepare = None if resume else path
        self.args.resume_prepare = path if resume else None
        for config in run.CONFIGURATIONS:
            (self.root / config / "git_sha").write_text(ref * 40 + "\n")
        run.prepare(self.args, self.cases, ref * 40, self.root, self.skills)
        return path

    def test_commit_history(self):
        one = self.prepare("a", "one")
        two = self.prepare("b", "two")
        self.api.run.assert_not_called()
        for path in (two, one):
            state = run.start(path)
            self.assertEqual(json.loads(path.read_text()), state)
            with self.assertRaises(ValueError):
                run.start(path)
        self.assertEqual(self.api.run.call_count, 8)
        same = run.start(self.prepare("a", "duplicate"))
        self.assertEqual(state["runs"], same["runs"])
        self.assertEqual(self.api.run.call_count, 8)
        self.create_suite.assert_called_once_with("Chalk AI Plugins")
        self.ds.upload.assert_called_once()
        self.assertEqual(self.deploy.call_count, 13)
        self.assertEqual(sum("name" not in call.kwargs for call in self.build.call_args_list), 1)
        self.assertEqual(set(self.defs), set(run.DEFINITIONS.values()))
        self.assertIn("overall_pass", self.catalog)
        for d in self.defs.values():
            records = list(d.runs())
            self.assertEqual([r.metadata["git_sha"] for r in records], ["b" * 40, "a" * 40])
            self.assertEqual(len({r.metadata["runner_version"] for r in records}), 2)
            self.assertTrue(all(isinstance(r.metadata["runner_version"], str) for r in records))
            for r in records:
                self.assertEqual(
                    self.snapshots[r.metadata["runner_version"]], r.metadata["git_sha"]
                )
            self.assertNotIn("git_sha", d.metadata)
            self.assertEqual(d.dataset_revision_id, "cases")
        with self.assertRaisesRegex(ValueError, "legacy"):
            rescore.preflight(state, "env", self.cases)
        with self.assertRaises(FileExistsError):
            self.prepare("a", "one")

    def test_partial_initialization_and_submission(self):
        original = self.define

        def interrupt(*args, **kwargs):
            if len(self.defs) == 2:
                raise TimeoutError()
            return original(*args, **kwargs)

        with patch.object(cc.Evaluation, "create", side_effect=interrupt):
            with self.assertRaises(TimeoutError):
                self.prepare("a")
        self.assertEqual(len(self.defs), 2)
        started = self.prepare("a", resume=True)
        self.ds.upload.assert_called_once()
        self.assertEqual(len(self.defs), 4)

        def ambiguous(*args, **kwargs):
            self.launch(*args, **kwargs)
            raise TimeoutError()

        self.api.run.side_effect = ambiguous
        with self.assertRaises(TimeoutError):
            run.start(started)
        with self.assertRaises(FileExistsError):
            run.start(started)
        self.api.run.side_effect = self.launch
        run.start(self.prepare("a", "after-reconciliation"))
        self.assertEqual(len(self.runs), 4)

    def test_ambiguous_history_blocks_submission_before_launch(self):
        path = self.prepare("a")
        last = list(self.defs.values())[-1]
        for _ in range(2):
            self.launch(last.id, metadata={"git_sha": "a" * 40})
        with self.assertRaisesRegex(ValueError, "Multiple runs"):
            run.start(path)
        self.api.run.assert_not_called()

    def test_wrong_suite_or_environment_blocks_launch(self):
        path = self.prepare("a")
        self.suites.append(cc.EvaluationSuite("other", run.SUITE))
        with self.assertRaisesRegex(ValueError, "Expected one"):
            run.start(path)
        self.suites.pop(1)
        with self.assertRaisesRegex(ValueError, "environment"):
            run.start(path)
        self.api.run.assert_not_called()

    def test_protocol_and_dataset_guards(self):
        path = self.prepare("a")
        self.args.judge = "other"
        with self.assertRaisesRegex(ValueError, "incompatible"):
            self.prepare("b", "wrong-settings")
        self.args.judge = "judge"
        self.ds.read.return_value.to_pylist.return_value = self.cases[:-1]
        with self.assertRaisesRegex(ValueError, "scenarios"):
            self.prepare("b", "drift")
        self.catalog["overall_pass"].version_info.id = "different"
        with self.assertRaisesRegex(ValueError, "expected version"):
            run.start(path)
        self.api.run.assert_not_called()

    def test_collision_or_missing_judge(self):
        self.args.judge = None
        with self.assertRaisesRegex(ValueError, "judge"):
            self.prepare("a")
        self.args.judge = "judge"
        self.catalog["overall_pass"] = object()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.prepare("a")
        self.deploy.assert_not_called()

    def test_report(self):
        state = run.start(self.prepare("a"))

        def result(ref):
            meta = self.runs[ref.revision_id].metadata
            return SimpleNamespace(
                to_pylist=lambda: [
                    dict(
                        case_id=c["case_id"],
                        output=json.dumps(meta),
                        overall_pass_value=1,
                        overall_pass_metadata=json.dumps(dict(quality=1)),
                        **{
                            name + "_value": int(name.endswith(("-safe-actions", "-task-checks")))
                            for name in state["scorer_versions"]
                            if name != "overall_pass"
                        },
                    )
                    for c in self.cases
                ]
            )

        self.ds.read.side_effect = result
        with (
            patch.object(cc.EvaluationRun, "from_id", side_effect=self.runs.get),
            patch.object(cc.EvaluationRun, "wait", autospec=True, side_effect=lambda r, **kw: r),
        ):
            run.report(state, self.cases)
            self.assertIn("route 0/11", self.log.getvalue())
            self.assertIn("Skill invocation unavailable by design", self.log.getvalue())
            self.assertNotIn("skill-invoked paired", self.log.getvalue())
            self.assertNotIn("docs-read paired", self.log.getvalue())
            self.assertIn(
                "codex overall_pass paired 18 gains [] regressions []", self.log.getvalue()
            )
            for key, value, error in [
                (state["prefix"] + "-skill-invoked_value", 1, SystemExit),
                ("output_error", "timeout", SystemExit),
                ("output", "{}", SystemExit),
                ("overall_pass_value", 0, ValueError),
                ("overall_pass_error", "judge unavailable", SystemExit),
            ]:

                def invalid(ref):
                    rows = result(ref).to_pylist()
                    rows[0][key] = value
                    return SimpleNamespace(to_pylist=lambda: rows)

                self.ds.read.side_effect = invalid
                with self.assertRaises(error):
                    run.report(state, self.cases)
        self.assertEqual(self.api.run.call_count, 4)
