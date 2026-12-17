"""Check the shared example and each available component independently."""

import ast
import json
import re
import shutil
import subprocess
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "demo"
EXPECTED = ROOT / "examples" / "expected"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def available(name):
    return find_spec("changelens." + name) is not None


class ExampleTests(unittest.TestCase):
    def test_demo_history(self):
        manifest = read(DEMO / "manifest.json")
        self.assertIs(manifest["synthetic"], True)
        self.assertEqual(manifest["schema_version"], 1)
        rows = read(DEMO / "commits.json")
        self.assertEqual(len({r["sha"] for r in rows}), 3)
        self.assertEqual(rows[-1]["sha"], manifest["head_sha"])
        self.assertNotIn(manifest["base_sha"], {r["sha"] for r in rows})
        for row in rows:
            self.assertRegex(row["sha"], r"^[a-f0-9]{40}$")
            self.assertRegex(row["date"], r"^\d{4}-\d{2}-\d{2}$")
            paths = [f["path"] for f in row["files"]]
            self.assertEqual(paths, sorted(set(paths)))

    def test_demo_sources_and_signatures(self):
        for side in ("base", "head"):
            path = DEMO / "snapshots" / side / "src/flask/app.py"
            ast.parse(path.read_bytes(), filename=str(path))
        api = read(EXPECTED / "api.json")
        self.assertEqual(api["skipped"], [])
        self.assertEqual(
            [(r["name"], r["change"]) for r in api["changes"]],
            [("flask.app.App.new", "added"), ("flask.app.App.old", "removed"),
             ("flask.app.f", "modified")],
        )

    def test_demo_counts(self):
        metrics = read(EXPECTED / "metrics.json")
        self.assertEqual(metrics["total_commits"], 3)
        self.assertEqual(metrics["source_commits"], 2)
        self.assertEqual(metrics["cochange_commits"], 1)
        self.assertEqual(metrics["cochange_rate"], 0.5)
        self.assertEqual(metrics["hotspots"], [
            {"path": "src/flask/app.py", "touches": 2, "churn": 6, "cochanges": 1}
        ])


class ComponentTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = Path(tmp.name) / "demo"

    def check_output(self, filename):
        self.assertEqual(read(self.run_dir / filename), read(EXPECTED / filename))

    def check_report(self):
        html = (self.run_dir / "report.html").read_text(encoding="utf-8")
        self.assertIn("合成", html)
        self.assertIn("flask.app.f", html)
        self.assertIn("src/flask/app.py", html)
        self.assertRegex(html, r"(?<![\d.])50(?:\.0+)?\s*%")
        self.assertIsNone(re.search(r'<(?:script|link)\b[^>]*(?:src|href)\s*=\s*["\x27]https?://', html, re.I))

    @unittest.skipUnless(available("api"), "C · waiting for changelens.api")
    def test_api(self):
        from changelens.api import analyze
        shutil.copytree(DEMO, self.run_dir)
        analyze(self.run_dir)
        self.check_output("api.json")

    @unittest.skipUnless(available("metrics"), "D · waiting for changelens.metrics")
    def test_metrics(self):
        from changelens.metrics import analyze
        shutil.copytree(DEMO, self.run_dir)
        analyze(self.run_dir)
        self.check_output("metrics.json")

    @unittest.skipUnless(available("report"), "E · waiting for changelens.report")
    def test_report(self):
        from changelens.report import render
        shutil.copytree(DEMO, self.run_dir)
        shutil.copytree(EXPECTED, self.run_dir, dirs_exist_ok=True)
        render(self.run_dir)
        self.check_report()

    @unittest.skipUnless(
        all(available(m) for m in ("__main__", "api", "metrics", "report")),
        "A · demo requires the CLI and C, D, E",
    )
    def test_demo_command(self):
        subprocess.run(
            [sys.executable, "-m", "changelens", "demo", "--out", str(self.run_dir)],
            cwd=ROOT, check=True, timeout=60,
        )
        self.assertIs(read(self.run_dir / "manifest.json")["synthetic"], True)
        for name in ("api.json", "metrics.json"):
            self.check_output(name)
        self.check_report()


if __name__ == "__main__":
    unittest.main()
