"""Fixture maintenance stays offline in the evaluation and test suites."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import refresh_docs as docs
from sandbox import doc_tools


class TestRefreshDocs(unittest.TestCase):
    def setUp(self):
        self.snapshot = json.loads(docs.SNAPSHOT.read_text())

    def test_checked_in_snapshot(self):
        docs.validate(self.snapshot)
        self.assertEqual(len(self.snapshot["pages"]), 16)
        self.assertEqual(len(self.snapshot["functions"]), 18)
        for name, signature in (
            ("abs", "abs(value: int64 | double) -> int64 | double"),
            ("list_count", "list_count(array)"),
            ("st_centroid", "st_centroid(geometry: large_binary) -> large_binary"),
        ):
            (entry,) = doc_tools.functions(name, "chalksql", 1)["functions"]
            self.assertEqual(entry["signatures"], [signature])
            self.assertTrue(entry["url"].endswith("#" + name))

    def test_integrity_and_compatibility(self):
        page = self.snapshot["pages"]["/docs/snowflake"]
        page["content"] += "unexpected change"
        with self.assertRaisesRegex(ValueError, "checksum"):
            docs.validate(self.snapshot)
        fn = next(f for f in self.snapshot["functions"] if f["source"] == "compute")
        for change in ({"sdk_version": "unknown"}, {"signatures": ["incorrect()"]}):
            with self.assertRaisesRegex(ValueError, "pinned chalkcompute"):
                docs.check_sdk(fn | change)

    def test_reject_invalid_selectors_and_exports(self):
        for path in ("/docs/../file", "//example.org", "/docs/a?q=1", "/docs/%2e%2e/a"):
            with self.assertRaises(ValueError):
                docs.page_file(path)
        for spec in ("0-1", "1-2, 2-3", "3-2", "1-5"):
            with self.assertRaises(ValueError):
                docs.excerpt(b"one\ntwo\nthree\n", spec)
        fn = next(f for f in self.snapshot["functions"] if f["source"] == "chalksql")
        fn["url"] = fn["url"].replace("docs.chalk.ai", "docs.chalk.ai.invalid")
        with self.assertRaisesRegex(ValueError, "reference URL"):
            docs.validate(self.snapshot)
        for exported in ([], [fn, fn]):
            with self.assertRaisesRegex(ValueError, "Expected one"):
                list(docs.signatures([fn], exported))

    def test_staged_refresh_and_drift(self):
        raw = b"# Example\nsource: https://docs.chalk.ai/docs/example\n\nOmit\nInclude\n"
        fn = next(f for f in self.snapshot["functions"] if f["source"] == "chalksql")
        with (
            TemporaryDirectory() as tmp,
            patch.object(docs, "SNAPSHOT", Path(tmp) / "snapshot.json") as snapshot,
            patch.object(docs, "urlopen") as network,
            redirect_stdout(StringIO()),
            redirect_stderr(StringIO()),
        ):
            initial = json.dumps(
                dict(pages={"/docs/example": {"lines": "1-2, 5-5"}}, functions=[fn])
            )
            snapshot.write_text(initial)
            page = Path(tmp) / "llms-pages/docs/example.txt"
            page.parent.mkdir(parents=True)
            page.write_bytes(raw)
            exported = Path(tmp) / "download.json"
            exported.write_text(json.dumps([fn]))
            command = ["refresh_docs.py", "--public-dir", tmp, "--signatures", str(exported)]
            with patch("sys.argv", command), self.assertRaises(SystemExit):
                docs.main()
            self.assertEqual(snapshot.read_text(), initial)
            with patch("sys.argv", command + ["--write"]):
                docs.main()
            saved = json.loads(snapshot.read_text())
            excerpt = saved["pages"]["/docs/example"]
            self.assertEqual(excerpt["sha256"], sha256(raw).hexdigest())
            self.assertTrue(excerpt["content"].endswith("\n\n[…]\n\nInclude"))
            self.assertNotIn("Omit", excerpt["content"])
            with patch("sys.argv", command):
                docs.main()
            with patch("sys.argv", ["refresh_docs.py"]):
                docs.main()
            network.assert_not_called()

            response = network.return_value.__enter__.return_value
            response.url = docs.BASE + "/llms-pages/docs/example.txt"
            response.read.return_value = raw
            with patch("sys.argv", ["refresh_docs.py", "--live", "--signatures", str(exported)]):
                docs.main()
            network.assert_called_once_with(response.url, timeout=20)
