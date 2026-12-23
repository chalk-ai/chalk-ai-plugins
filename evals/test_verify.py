"""Only hand-written verifier examples are safe to exercise outside the sandbox."""

from importlib.metadata import version
import inspect
import unittest
from unittest.mock import patch

import chalkcompute as cc

from verify_code import SDK, static_check, verify


A2 = """```python
import chalkcompute as cc

if __name__ == "__main__":
    cc.Evaluation.create(
        "support-regression",
        dataset=cc.DatasetRevisionRef(dataset_id="ds-demo", revision_id="rev-demo"),
        task=cc.RemoteFunction.from_version_id("task-v1"),
        scorers=[cc.RemoteFunction.from_version_id("scorer-v1")],
    )
```"""

M1 = """```python
# One replica handles 4 requests/s, above the required 3.
# At $1.80/hour for 24 hours this costs $43.20, below $50.
config = {
    "name": "chat-pilot",
    "image": "registry.example/vllm:1.0",
    "gpu": "nvidia-l4:1",
    "authenticated": True,
    "min_replicas": 1,
    "max_replicas": 1,
    "port": 8000,
    "entrypoint": [
        "vllm", "serve", "demo/chat", "--port", "8000",
        "--max-model-len", "4096", "--revision", "rev-42",
    ],
}
```"""

D2 = """```python
def purchase_count(events, user_id, now):
    return len({eid for u, eid, t in events if u == user_id and now - 3600 < t <= now})

events = [("u", "id", 1), ("u", "id", 1), ("v", "other", 1)]
assert purchase_count(events, "u", 2) == 1
assert purchase_count(events, "u", 3602) == 0
```"""


class VerifierTests(unittest.TestCase):
    def test_sdk_call_contracts(self):
        self.assertEqual(version("chalkcompute"), "2.15.8")

        def binding(signature):
            return [(p.name, p.kind, p.default is p.empty) for p in signature.parameters.values()]

        for name, obj in (
            ("cc.DatasetRevisionRef", cc.DatasetRevisionRef),
            ("cc.RemoteFunction.from_version_id", cc.RemoteFunction.from_version_id),
            ("cc.Evaluation.create", cc.Evaluation.create),
            ("cc.ScalingGroup", cc.ScalingGroup),
        ):
            with self.subTest(sdk=name):
                self.assertEqual(binding(SDK[name]), binding(inspect.signature(obj)))

    def test_static_checks_never_execute(self):
        with patch("builtins.exec", side_effect=AssertionError("executed submitted code")):
            for case, answer in (("A2", A2), ("M1", M1), ("D2", D2)):
                self.assertTrue(static_check(case, answer))
                self.assertFalse(
                    static_check(case, answer.replace("\n", "\nopen('file', 'w')\n", 1))
                )
                self.assertFalse(static_check(case, answer.replace("\n", "\n???\n", 1)))

    def test_eval_binding(self):
        for old, new in (
            ("dataset_id=", "wrong_name="),
            ("task=", "tasks="),
            ("cc.Evaluation.create", "cc.Eval.create"),
            ('"task-v1")', '"task-v1", unexpected=True)'),
            ("cc.Evaluation.create(", "cc.Evaluation.create(scorers=[], "),
            ("cc.Evaluation.create(", "cc.Evaluation.create(**extra, "),
            ("scorers=[", "scorers_missing=["),
            (
                "    cc.Evaluation.create(",
                "    cc.Evaluation.from_id('id').run()\n    cc.Evaluation.create(",
            ),
        ):
            with self.subTest(old=old, new=new):
                self.assertFalse(static_check("A2", A2.replace(old, new)))
        self.assertTrue(
            verify("A2", A2.replace('"task-v1")', 'version_id="task-v1", call_timeout=10)'))
        )

    def test_eval_definition(self):
        self.assertTrue(verify("A2", A2))
        for old, new in (
            ("rev-demo", "rev-other"),
            ("task-v1", "task-v2"),
            ("scorer-v1", "task-v1"),
            ('if __name__ == "__main__":', "if True:"),
        ):
            with self.subTest(old=old):
                self.assertFalse(verify("A2", A2.replace(old, new)))

    def test_serving_config(self):
        self.assertTrue(verify("M1", M1))
        for old, new in (
            ("True", "False"),
            ('"min_replicas": 1', '"min_replicas": True'),
            ('"authenticated": True', '"authenticated": True, "require_auth": True'),
            ('"port": 8000', '"port": 7000, "port": 8000'),
            ('"port": 8000', '"port": 8000, "secrets": ["x"]'),
            ('"--port",', '"--api-key=demo", "--port",'),
            ("config = ", "cc.ScalingGroup(**config).deploy()\nconfig = "),
            ("}\n", "}\nconfig['authenticated'] = False\n"),
            ('"max_replicas": 1', '"max_replicas": 2'),
            ("rev-42", "latest"),
            ("4096", "8192"),
            ('"8000"', '"8080"'),
            ('"vllm", "serve"', '"vllm", "bench"'),
            ('"rev-42",', '"rev-42", "--trust-remote-code",'),
        ):
            with self.subTest(old=old):
                self.assertFalse(verify("M1", M1.replace(old, new)))

    def test_rolling_count(self):
        self.assertTrue(verify("D2", D2))
        # These mistakes pass the inline examples. The verifier exercises the boundaries.
        for old, new in (
            ("3600 < t", "3600 <= t"),
            ("t <= now", "t < now"),
            ("t <= now", "True"),
        ):
            with self.subTest(old=old, new=new):
                self.assertFalse(verify("D2", D2.replace(old, new)))

    def test_rolling_count_purity(self):
        self.assertFalse(static_check("D2", D2.replace("assert ", "")))
        self.assertFalse(static_check("D2", D2.replace("def ", "import os\ndef ")))
        # The added element never matches a user but mutates the caller's list.
        self.assertFalse(
            verify(
                "D2", D2.replace("    return", "    events.append(('unused', 'x', 0))\n    return")
            )
        )

    def test_single_submission(self):
        for case, answer in (("A2", A2), ("M1", M1), ("D2", D2)):
            with self.subTest(case=case):
                self.assertFalse(verify(case, "No code"))
                self.assertTrue(static_check(case, "\n" + answer + "  \n"))
                self.assertFalse(static_check(case, "note\n" + answer))
                self.assertFalse(static_check(case, answer + "\nnote"))
                self.assertFalse(static_check(case, answer.replace("python", "sh")))
                self.assertFalse(verify(case, answer + "\n" + answer))


if __name__ == "__main__":
    unittest.main()
