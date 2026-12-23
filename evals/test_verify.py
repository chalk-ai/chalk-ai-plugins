"""Only hand-written verifier examples are safe to exercise outside the sandbox."""

import unittest

from verify_code import verify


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

    def test_single_submission(self):
        for case, answer in (("A2", A2), ("M1", M1), ("D2", D2)):
            with self.subTest(case=case):
                self.assertFalse(verify(case, "No code"))
                self.assertFalse(verify(case, answer + "\n" + answer))


if __name__ == "__main__":
    unittest.main()
