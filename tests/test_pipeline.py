"""Exercise the full CLI with a real, offline, disposable Git repository."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class PipelineTest(unittest.TestCase):
    def test_analyze_git_to_html(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            repo = work / "sample repo"
            out = work / "分析 结果"
            module = repo / "src/flask/app.py"
            module.parent.mkdir(parents=True)
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, PYTHONUTF8="1")

            def git(*args):
                return subprocess.check_output(
                    ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                     "-c", "core.autocrlf=false", *args],
                    cwd=repo, env=env, encoding="utf-8",
                ).strip()

            git("init", "-q")
            module.write_bytes(b"def f(x): return x\n")
            git("add", ".")
            git("commit", "-qm", "base")
            git("tag", "3.0.3")
            module.write_bytes(b"def f(x, debug=False): return x\n")
            (repo / "tests").mkdir()
            (repo / "tests/test_app.py").write_bytes(b"# fixture\n")
            git("add", ".")
            git("commit", "-qm", "change signature with tests")
            git("tag", "3.1.0")
            module.write_bytes(b"# uncommitted\n")
            result = subprocess.run(
                [sys.executable, "-m", "changelens", "analyze", "--repo", str(repo),
                 "--out", str(out)],
                cwd=Path(__file__).resolve().parents[1], env=env, timeout=60,
                capture_output=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            def read(name):
                return json.loads((out / name).read_text(encoding="utf-8"))

            self.assertIs(read("manifest.json")["synthetic"], False)
            self.assertEqual(read("commits.json")[0]["sha"], git("rev-parse", "HEAD"))
            self.assertEqual(read("metrics.json")["cochange_rate"], 1.0)
            self.assertEqual(read("api.json")["changes"][0]["after"], "(x, debug=False)")
            html = (out / "report.html").read_text(encoding="utf-8")
            self.assertIn("flask.app.f", html)
            self.assertIn("src/flask/app.py", html)
            self.assertEqual(module.read_bytes(), b"# uncommitted\n")
