from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.helpers import ROOT
from revcheck import cli

SNAPS = ROOT / "examples" / "snapshots"


class CliTests(unittest.TestCase):
    def test_offline_review_from_snapshots_writes_reports(self):
        with tempfile.TemporaryDirectory() as td:
            outdir = Path(td) / "out"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main([
                    "review", "--base-snapshot", str(SNAPS / "revcheck-base.json"),
                    "--head-snapshot", str(SNAPS / "revcheck-param.json"),
                    "--offline", "--out", str(outdir),
                ])
            self.assertEqual(rc, 0)
            self.assertIn("RevCheck 审阅完成", buf.getvalue())
            for name in ("report.md", "report.json", "base-snapshot.json", "head-snapshot.json"):
                self.assertTrue((outdir / name).is_file(), name)
            review = json.loads((outdir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(review["mode"], "offline")
            self.assertEqual(review["overall_risk"], "medium")
            self.assertEqual(review["ai"]["status"], "offline")
            self.assertEqual([f["kind"] for f in review["facts"]], ["param_changed"])
            md = (outdir / "report.md").read_text(encoding="utf-8")
            self.assertIn("R1 的 Comment 从「330R」变为「33R」", md)

    def test_mixing_modes_is_rejected_before_touching_eda(self):
        buf = io.StringIO()
        with redirect_stderr(buf):
            rc = cli.main(["review", "--base", "a", "--head", "b", "--base-snapshot", "x", "--head-snapshot", "y"])
        self.assertEqual(rc, 1)
        self.assertIn("不能混用", buf.getvalue())

    def test_incomplete_snapshot_pair_is_rejected(self):
        buf = io.StringIO()
        with redirect_stderr(buf):
            rc = cli.main(["review", "--base-snapshot", "only-one.json"])
        self.assertEqual(rc, 1)
        self.assertIn("需要同时提供", buf.getvalue())

    def test_missing_snapshot_file_gives_friendly_error(self):
        with tempfile.TemporaryDirectory() as td:
            buf = io.StringIO()
            with redirect_stderr(buf), redirect_stdout(io.StringIO()):
                rc = cli.main([
                    "review", "--base-snapshot", str(Path(td) / "nope1.json"),
                    "--head-snapshot", str(Path(td) / "nope2.json"), "--offline", "--out", str(Path(td) / "out"),
                ])
            self.assertEqual(rc, 1)
            self.assertIn("错误：", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
