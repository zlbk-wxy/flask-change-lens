"""Test the CLI independently of the four analysis modules."""

import io
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from changelens import cli


def files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "Flask 仓库.git"
        self.repo.mkdir()
        self.out = self.root / "分析结果 with spaces"
        self.steps = Mock()
        self.steps.history.collect.side_effect = lambda repo, base, head, out: out.mkdir()
        self.steps.report.render.side_effect = lambda out: (out / "report.html").write_text(
            "<html>demo</html>", encoding="utf-8"
        )
        modules = {
            "changelens.history": self.steps.history,
            "changelens.api": self.steps.api,
            "changelens.metrics": self.steps.metrics,
            "changelens.report": self.steps.report,
        }
        imports = patch.object(cli, "import_module", side_effect=modules.__getitem__)
        self.load = imports.start()
        self.addCleanup(imports.stop)

    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(list(map(str, args)))
        return code, stdout.getvalue(), stderr.getvalue()

    def test_help_without_importing_components(self):
        for arg in ([], ["demo"], ["analyze"]):
            with self.subTest(command=arg):
                code, stdout, stderr = self.invoke(*arg, "--help")
                self.assertEqual(code, 0)
                self.assertIn("python -m changelens", stdout)
                self.assertEqual(stderr, "")
        self.load.assert_not_called()

    def test_module_entry_point_exits_with_usage_error(self):
        result = subprocess.run(
            [sys.executable, "-m", "changelens", "analyze", "--out", str(self.out)],
            cwd=Path(cli.__file__).resolve().parents[1],
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--repo", result.stderr)
        self.assertFalse(self.out.exists())

    def test_missing_command_or_required_option(self):
        for args in ([], ["demo"], ["analyze", "--repo", self.repo]):
            with self.subTest(args=args):
                code, stdout, stderr = self.invoke(*args)
                self.assertEqual(code, 2)
                self.assertEqual(stdout, "")
                self.assertTrue(stderr)
        self.load.assert_not_called()

    def test_demo_copies_only_inputs_and_skips_history(self):
        self.out.mkdir()
        before = files(cli.DEMO)
        code, stdout, stderr = self.invoke("demo", "--out", self.out)
        self.assertEqual((code, stderr), (0, ""))
        self.assertIn(str(self.out / "report.html"), stdout)
        self.assertNotIn(call("changelens.history"), self.load.call_args_list)
        self.assertEqual(self.steps.mock_calls, [
            call.api.analyze(self.out),
            call.metrics.analyze(self.out),
            call.report.render(self.out),
        ])
        copied = files(self.out)
        copied.pop(Path("report.html"))
        self.assertEqual(copied, before)
        self.assertEqual(files(cli.DEMO), before)

    def test_analyze_forwards_default_and_explicit_versions(self):
        cases = [
            ([], "3.0.3", "3.1.0"),
            (["--base", "v1", "--head", "release/v2"], "v1", "release/v2"),
        ]
        for i, (options, base, head) in enumerate(cases):
            out = self.root / f"run {i}"
            with self.subTest(options=options):
                self.steps.reset_mock()
                code, stdout, stderr = self.invoke(
                    "analyze", "--repo", self.repo, "--out", out, *options
                )
                self.assertEqual((code, stderr), (0, ""))
                self.assertIn(str(out / "report.html"), stdout)
                self.assertEqual(self.steps.mock_calls, [
                    call.history.collect(self.repo, base, head, out),
                    call.api.analyze(out),
                    call.metrics.analyze(out),
                    call.report.render(out),
                ])
                self.assertFalse((out / "manifest.json").exists())

    def test_nonempty_directory_and_existing_file_are_preserved(self):
        self.out.mkdir()
        target = self.out / "report.html"
        target.write_bytes(b"old report")
        for path in (self.out, target):
            with self.subTest(path=path):
                code, stdout, stderr = self.invoke("demo", "--out", path)
                self.assertEqual((code, stdout), (1, ""))
                self.assertIn("检查路径", stderr)
                self.assertEqual(target.read_bytes(), b"old report")
        self.load.assert_not_called()

    def test_output_inside_inputs_is_rejected_before_copy(self):
        with patch.object(cli, "DEMO", self.root / "sample"):
            cli.DEMO.mkdir()
            for args, src in [(["demo"], cli.DEMO), (["analyze", "--repo", self.repo], self.repo)]:
                with self.subTest(source=src):
                    code, _, error = self.invoke(*args, "--out", src / "nested")
                    self.assertEqual(code, 1)
                    self.assertIn("检查路径", error)
                    self.assertFalse((src / "nested").exists())
        self.load.assert_not_called()

    def test_missing_source_directory(self):
        code, _, stderr = self.invoke(
            "analyze", "--repo", self.root / "absent", "--out", self.out
        )
        self.assertEqual(code, 1)
        self.assertIn("absent", stderr)
        self.assertFalse(self.out.exists())

    def test_missing_module_leaves_no_output(self):
        self.load.side_effect = ModuleNotFoundError("changelens.history")
        code, stdout, stderr = self.invoke("analyze", "--repo", self.repo, "--out", self.out)
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("加载模块", stderr)
        self.assertIn("changelens.history", stderr)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.steps.mock_calls, [])

    def test_bad_revision_stops_after_collection(self):
        self.steps.history.collect.side_effect = ValueError("unknown revision: bad-tag")
        code, stdout, stderr = self.invoke(
            "analyze", "--repo", self.repo, "--base", "bad-tag", "--out", self.out
        )
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("采集历史", stderr)
        self.assertIn("bad-tag", stderr)
        self.steps.api.analyze.assert_not_called()
        self.steps.metrics.analyze.assert_not_called()
        self.steps.report.render.assert_not_called()

    def test_analysis_failure_keeps_partial_results_and_stops(self):
        self.steps.metrics.analyze.side_effect = ValueError("bad commit")
        code, stdout, stderr = self.invoke("demo", "--out", self.out)
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("统计热点", stderr)
        self.assertIn("bad commit", stderr)
        self.steps.api.analyze.assert_called_once_with(self.out)
        self.steps.report.render.assert_not_called()
        self.assertEqual(files(self.out), files(cli.DEMO))

    def test_renderer_must_create_a_nonempty_report(self):
        for case, render in [("missing", None), ("empty", lambda d: (d / "report.html").touch())]:
            with self.subTest(case=case):
                self.steps.report.render.side_effect = render
                code, stdout, stderr = self.invoke("demo", "--out", self.out / case)
                self.assertEqual((code, stdout), (1, ""))
                self.assertIn("生成报告", stderr)
                self.assertIn("report.html", stderr)
