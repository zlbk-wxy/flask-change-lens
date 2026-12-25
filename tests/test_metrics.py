import json
import tempfile
import unittest
from pathlib import Path

from changelens.metrics import analyze


def commit(sha, files, date="2026-01-01"):
    return {"sha": sha, "date": date, "files": files}


def file(path, added=0, deleted=0):
    return {"path": path, "added": added, "deleted": deleted}


class MetricsTest(unittest.TestCase):
    def run_analysis(self, records):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "commits.json").write_text(json.dumps(records), encoding="utf-8")
        analyze(root)
        self.assertNotIn(b"\r", (root / "metrics.json").read_bytes())
        return json.loads((root / "metrics.json").read_text(encoding="utf-8"))

    def test_empty_and_test_only_inputs_have_null_rate(self):
        self.assertEqual(self.run_analysis([]), {
            "total_commits": 0, "source_commits": 0, "cochange_commits": 0,
            "cochange_rate": None, "hotspots": [],
        })
        result = self.run_analysis([commit("t", [file("tests/test_a.py")])])
        self.assertEqual((result["total_commits"], result["cochange_rate"], result["hotspots"]), (1, None, []))

    def test_aggregates_multi_file_cochange_and_binary_churn(self):
        record = commit("a", [file("src/flask/app.py", 3, 1), file("src/flask/sub.py", None, None),
                               file("tests/test_app.py"), file("tests/nested/test_more.py")])
        result = self.run_analysis([record])
        self.assertEqual((result["source_commits"], result["cochange_commits"]), (1, 1))
        self.assertEqual(result["hotspots"], [
            {"path": "src/flask/app.py", "touches": 1, "churn": 4, "cochanges": 1},
            {"path": "src/flask/sub.py", "touches": 1, "churn": 0, "cochanges": 1},
        ])

    def test_path_boundaries_exclude_similar_prefixes_and_non_python_files(self):
        result = self.run_analysis([commit("a", [file("src/flask/app.py", 1), file("src/flaskish/app.py", 9),
                                                       file("src/flask/readme.md", 8), file("testsuite/test_x.py", 7),
                                                       file("tests/data.py", 1)])])
        self.assertEqual((result["source_commits"], result["cochange_commits"]), (1, 1))
        self.assertEqual([x["path"] for x in result["hotspots"]], ["src/flask/app.py"])

    def test_identical_sha_is_deduplicated_and_order_does_not_change_result(self):
        a = commit("same", [file("src/flask/a.py", 2), file("tests/test_a.py")])
        b = commit("other", [file("src/flask/b.py", 1)])
        self.assertEqual(self.run_analysis([a, a, b]), self.run_analysis([b, a]))
        self.assertEqual(self.run_analysis([a, a, b])["total_commits"], 2)

    def test_conflicting_sha_and_duplicate_paths_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.run_analysis([commit("same", []), commit("same", [file("x.py")])])
        with self.assertRaisesRegex(ValueError, "duplicate path"):
            self.run_analysis([commit("same", [file("x.py"), file("x.py")])])

    def test_invalid_line_counts_are_rejected(self):
        for counts in ((-1, 0), (True, 0), (1.2, 0), (None, 0)):
            with self.subTest(counts=counts), self.assertRaises(ValueError):
                self.run_analysis([commit("bad", [file("src/flask/a.py", *counts)])])

    def test_missing_line_counts_and_escaping_paths_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "include added and deleted"):
            self.run_analysis([commit("bad", [{"path": "src/flask/a.py"}])])
        with self.assertRaisesRegex(ValueError, "invalid file path"):
            self.run_analysis([commit("bad", [file("src/flask/../outside.py")])])

    def test_hotspots_sort_by_touches_then_churn_then_path(self):
        records = [commit("a", [file("src/flask/z.py", 2), file("src/flask/b.py", 1), file("src/flask/a.py", 1)]),
                   commit("b", [file("src/flask/b.py", 1), file("src/flask/a.py", 1)])]
        result = self.run_analysis(records)
        self.assertEqual([x["path"] for x in result["hotspots"]], ["src/flask/a.py", "src/flask/b.py", "src/flask/z.py"])

    def test_positive_denominator_with_zero_cochanges(self):
        result = self.run_analysis([commit("a", [file("src/flask/a.py")])])
        self.assertEqual(result["cochange_rate"], 0.0)
        self.assertTrue(all(x["cochanges"] <= x["touches"] for x in result["hotspots"]))


if __name__ == "__main__":
    unittest.main()
