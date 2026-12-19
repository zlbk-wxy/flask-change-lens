"""Unit tests for the offline HTML evolution report renderer."""

from __future__ import annotations

from html.parser import HTMLParser
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from changelens.report import render


class _TagAuditParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.attrs: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag.lower())
        for name, _ in attrs:
            self.attrs.append((tag.lower(), name.lower()))


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _base_manifest(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "schema_version": 1,
        "synthetic": True,
        "base": "v1",
        "head": "v2",
        "base_sha": "a" * 40,
        "head_sha": "b" * 40,
    }
    data.update(overrides)
    return data


def _base_metrics(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "total_commits": 3,
        "source_commits": 2,
        "cochange_commits": 1,
        "cochange_rate": 0.5,
        "hotspots": [
            {
                "path": "src/flask/app.py",
                "touches": 2,
                "churn": 6,
                "cochanges": 1,
            }
        ],
    }
    data.update(overrides)
    return data


def _base_api(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "changes": [
            {
                "name": "flask.app.App.new",
                "kind": "method",
                "change": "added",
                "before": None,
                "after": "(self)",
            },
            {
                "name": "flask.app.App.old",
                "kind": "method",
                "change": "removed",
                "before": "(self)",
                "after": None,
            },
            {
                "name": "flask.app.f",
                "kind": "function",
                "change": "modified",
                "before": "(x)",
                "after": "(x, *, debug=False)",
            },
        ],
        "skipped": [],
    }
    data.update(overrides)
    return data


class ReportRenderTests(unittest.TestCase):
    def _prepare_dir(
        self,
        manifest: dict[str, object] | None = None,
        metrics: dict[str, object] | None = None,
        api: dict[str, object] | None = None,
    ) -> Path:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run_dir = Path(tmp.name) / "run"
        run_dir.mkdir()
        _write_json(run_dir / "manifest.json", _base_manifest() if manifest is None else manifest)
        _write_json(run_dir / "metrics.json", _base_metrics() if metrics is None else metrics)
        _write_json(run_dir / "api.json", _base_api() if api is None else api)
        return run_dir

    def test_synthetic_flag_true_and_deterministic_utf8_output(self) -> None:
        run_dir = self._prepare_dir()
        result = render(run_dir)
        self.assertIsNone(result)

        report_path = run_dir / "report.html"
        self.assertTrue(report_path.is_file())
        raw_bytes_first = report_path.read_bytes()
        self.assertFalse(raw_bytes_first.startswith(b"\xef\xbb\xbf"))

        html_text = raw_bytes_first.decode("utf-8")
        self.assertIn("合成样例", html_text)
        self.assertIn("synthetic=true", html_text)
        self.assertIn("a" * 40, html_text)
        self.assertIn("b" * 40, html_text)
        self.assertRegex(html_text, r"(?<![\d.])50(?:\.0+)?\s*%")
        self.assertIn("1 / 2", html_text)
        self.assertIn("src/flask/app.py", html_text)
        self.assertIn("flask.app.f", html_text)
        self.assertIn("(x, *, debug=False)", html_text)
        self.assertIn("同改率不等同于测试覆盖率", html_text)

        # Repeated rendering on identical input produces identical bytes.
        render(run_dir)
        self.assertEqual(raw_bytes_first, report_path.read_bytes())

    def test_real_flag_false_omits_synthetic_banner(self) -> None:
        run_dir = self._prepare_dir(
            manifest=_base_manifest(
                synthetic=False,
                base="3.0.3",
                head="3.1.0",
                base_sha="c12a5d874c5a014495eb2db8a73f40037bc813ac",
                head_sha="ab8149664182b662453a563161aa89013c806dc9",
            ),
            metrics=_base_metrics(
                total_commits=93,
                source_commits=24,
                cochange_commits=8,
                cochange_rate=8 / 24,
            ),
        )
        render(run_dir)
        html_text = (run_dir / "report.html").read_text(encoding="utf-8")
        self.assertIn("真实采集", html_text)
        self.assertIn("synthetic=false", html_text)
        self.assertNotIn("合成样例", html_text)
        self.assertIn("3.0.3", html_text)
        self.assertIn("3.1.0", html_text)
        self.assertIn("33.33%", html_text)
        self.assertIn("8 / 24", html_text)

    def test_distinguishes_zero_and_null_cochange_rate(self) -> None:
        null_dir = self._prepare_dir(
            metrics=_base_metrics(
                total_commits=0,
                source_commits=0,
                cochange_commits=0,
                cochange_rate=None,
                hotspots=[],
            )
        )
        render(null_dir)
        null_html = (null_dir / "report.html").read_text(encoding="utf-8")
        null_body = null_html.split("<body>", 1)[1]
        self.assertIn("无数据", null_body)
        self.assertIn("0 / 0", null_body)
        self.assertIsNone(re.search(r"(?<![\d.])0(?:\.0+)?\s*%", null_body))

        zero_dir = self._prepare_dir(
            metrics=_base_metrics(
                total_commits=5,
                source_commits=4,
                cochange_commits=0,
                cochange_rate=0.0,
                hotspots=[
                    {
                        "path": "src/flask/helpers.py",
                        "touches": 4,
                        "churn": 22,
                        "cochanges": 0,
                    }
                ],
            )
        )
        render(zero_dir)
        zero_html = (zero_dir / "report.html").read_text(encoding="utf-8")
        self.assertIn("0%", zero_html)
        self.assertIn("0 / 4", zero_html)
        self.assertNotIn("无源码提交或比例缺失", zero_html)

    def test_empty_hotspots_changes_and_skipped(self) -> None:
        run_dir = self._prepare_dir(
            metrics=_base_metrics(
                total_commits=2,
                source_commits=0,
                cochange_commits=0,
                cochange_rate=None,
                hotspots=[],
            ),
            api=_base_api(changes=[], skipped=[]),
        )
        render(run_dir)
        html_text = (run_dir / "report.html").read_text(encoding="utf-8")
        self.assertIn("暂无热点文件数据", html_text)
        self.assertIn("未检测到静态可见的公开接口变化", html_text)
        self.assertIn("无跳过文件（0 项）", html_text)

    def test_hotspots_top_ten_and_skipped_table(self) -> None:
        hotspots = [
            {
                "path": f"src/flask/mod_{idx:02d}.py",
                "touches": 20 - idx,
                "churn": (20 - idx) * 5,
                "cochanges": max(0, 5 - idx),
            }
            for idx in range(12)
        ]
        skipped = [
            {
                "path": "src/flask/broken.py",
                "side": "head",
                "reason": "SyntaxError: invalid syntax (line 12)",
            }
        ]
        run_dir = self._prepare_dir(
            metrics=_base_metrics(hotspots=hotspots),
            api=_base_api(skipped=skipped),
        )
        render(run_dir)
        html_text = (run_dir / "report.html").read_text(encoding="utf-8")
        self.assertIn("共触达 12 个源码文件，展示前 10 名", html_text)
        self.assertIn("展开其余 2 个触达源码文件", html_text)
        self.assertIn("src/flask/mod_00.py", html_text)
        self.assertIn("src/flask/mod_11.py", html_text)
        self.assertIn("src/flask/broken.py", html_text)
        self.assertIn("SyntaxError: invalid syntax (line 12)", html_text)
        self.assertIn("<details class=\"api-group\"", html_text)
        self.assertIn("<svg", html_text)

    def test_long_strings_and_responsive_print_styles(self) -> None:
        long_path = "src/flask/" + "/".join(f"subpkg_{i}" for i in range(20)) + "/very_long_module_name.py"
        long_sig = "(" + ", ".join(f"param_{i}: dict[str, list[int]] | None = None" for i in range(14)) + ") -> str"
        long_reason = "SyntaxError: " + ("unexpected_token_" * 20)

        run_dir = self._prepare_dir(
            metrics=_base_metrics(
                hotspots=[
                    {"path": long_path, "touches": 7, "churn": 310, "cochanges": 3}
                ]
            ),
            api=_base_api(
                changes=[
                    {
                        "name": "flask." + ".".join(f"segment_{i}" for i in range(12)) + ".handler",
                        "kind": "function",
                        "change": "modified",
                        "before": "(self)",
                        "after": long_sig,
                    }
                ],
                skipped=[{"path": long_path, "side": "base", "reason": long_reason}],
            ),
        )
        render(run_dir)
        html_text = (run_dir / "report.html").read_text(encoding="utf-8")
        self.assertIn(long_path, html_text)
        self.assertIn("param_13: dict[str, list[int]] | None = None", html_text)
        self.assertIn(long_reason, html_text)
        self.assertIn("overflow-wrap: anywhere", html_text)
        self.assertIn("@media (max-width: 680px)", html_text)
        self.assertIn("@media print", html_text)
        self.assertIn("size: A4", html_text)

    def test_escapes_untrusted_html_and_xss_payloads(self) -> None:
        xss_script = '<script>alert("xss")</script>'
        xss_img = '<img src=x onerror=alert(1)>'
        xss_attr = '"><svg onload=alert(2)>&\'test'

        run_dir = self._prepare_dir(
            manifest=_base_manifest(
                base=f"v1-{xss_script}",
                head=f"v2-{xss_img}",
                base_sha=xss_attr,
                head_sha="1" * 40,
            ),
            metrics=_base_metrics(
                hotspots=[
                    {
                        "path": f"src/flask/{xss_script}.py",
                        "touches": 2,
                        "churn": 4,
                        "cochanges": 1,
                    }
                ]
            ),
            api=_base_api(
                changes=[
                    {
                        "name": f"flask.app.{xss_img}",
                        "kind": "function",
                        "change": "modified",
                        "before": xss_script,
                        "after": xss_attr,
                    }
                ],
                skipped=[
                    {
                        "path": f"src/flask/{xss_attr}.py",
                        "side": "head",
                        "reason": f"error: {xss_script} & {xss_img}",
                    }
                ],
            ),
        )
        render(run_dir)
        html_text = (run_dir / "report.html").read_text(encoding="utf-8")

        self.assertNotIn("<script>", html_text.lower())
        self.assertNotIn("<img ", html_text.lower())
        self.assertIn("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;", html_text)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html_text)
        self.assertIn("&quot;&gt;&lt;svg onload=alert(2)&gt;&amp;&#x27;test", html_text)

        parser = _TagAuditParser()
        parser.feed(html_text)
        self.assertNotIn("script", parser.tags)
        self.assertNotIn("img", parser.tags)
        self.assertFalse(any(attr.startswith("on") for _, attr in parser.attrs))

    def test_no_remote_resources_or_external_urls(self) -> None:
        run_dir = self._prepare_dir()
        render(run_dir)
        html_text = (run_dir / "report.html").read_text(encoding="utf-8")

        self.assertIn('<meta charset="utf-8">', html_text)
        self.assertIsNone(re.search(r"https?://", html_text, re.IGNORECASE))
        self.assertIsNone(re.search(r"<script\b", html_text, re.IGNORECASE))
        self.assertIsNone(re.search(r"<link\b", html_text, re.IGNORECASE))
        self.assertIsNone(re.search(r"@import\b", html_text, re.IGNORECASE))
        self.assertIsNone(re.search(r"url\s*\(", html_text, re.IGNORECASE))

    def test_missing_files_and_invalid_inputs_raise_clear_errors(self) -> None:
        with TemporaryDirectory() as tmp:
            missing_dir = Path(tmp) / "does-not-exist"
            with self.assertRaises(FileNotFoundError):
                render(missing_dir)

            file_path = Path(tmp) / "not-a-dir"
            file_path.write_text("x", encoding="utf-8")
            with self.assertRaises(NotADirectoryError):
                render(file_path)

        for filename in ("manifest.json", "metrics.json", "api.json"):
            with self.subTest(missing=filename):
                run_dir = self._prepare_dir()
                (run_dir / filename).unlink()
                with self.assertRaises(FileNotFoundError) as ctx:
                    render(run_dir)
                self.assertIn(filename, str(ctx.exception))

        # Invalid JSON syntax
        bad_json_dir = self._prepare_dir()
        (bad_json_dir / "metrics.json").write_text("{not valid json", encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            render(bad_json_dir)
        self.assertIn("metrics.json", str(ctx.exception))

        # Invalid field types (boolean masquerading as int / out-of-range rate / missing key)
        bad_bool_dir = self._prepare_dir(metrics=_base_metrics(total_commits=True))
        with self.assertRaises(ValueError):
            render(bad_bool_dir)

        bad_rate_dir = self._prepare_dir(metrics=_base_metrics(cochange_rate=1.5))
        with self.assertRaises(ValueError):
            render(bad_rate_dir)

        bad_manifest_dir = self._prepare_dir(manifest=_base_manifest(synthetic="yes"))
        with self.assertRaises(ValueError):
            render(bad_manifest_dir)


if __name__ == "__main__":
    unittest.main()
