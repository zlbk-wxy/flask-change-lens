"""离线检查 B 的 Git 采集器，所有 Git 写操作仅发生在临时仓库。"""

import json
import os
import subprocess
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


@unittest.skipUnless(
    find_spec("changelens") and find_spec("changelens.history"),
    "等待 B 实现 changelens.history",
)
class HistoryContractTest(unittest.TestCase):
    def test_collect_tagged_history_ignores_worktree(self):
        from changelens.history import collect

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, out, hooks = root / "repo", root / "output", root / "empty-hooks"
            repo.mkdir()
            hooks.mkdir()
            # 隔离外部仓库的索引、配置、签名和钩子。只使用合成身份。
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
            with patch.dict(os.environ, env, clear=True):
                self.check_collection(repo, out, hooks, collect)

    def check_collection(self, repo, out, hooks, collect):
        def git(*args):
            return subprocess.check_output(
                ["git", "-c", f"core.hooksPath={hooks.as_posix()}", *args],
                cwd=repo,
                encoding="utf-8",
            ).strip()

        git("init", "-q")
        for key, value in {
            "user.name": "Fixture",
            "user.email": "fixture@example.invalid",
            "commit.gpgSign": "false",
            "tag.gpgSign": "false",
            "core.autocrlf": "false",
        }.items():
            git("config", "--local", key, value)

        module = Path("src/flask/sub/api.py")
        package = Path("src/flask/__init__.py")
        (repo / module).parent.mkdir(parents=True)
        before = b"VERSION = 1\n"
        after = "VERSION = 2\n# 示例\n".encode("utf-8")
        (repo / package).write_bytes(b"# unchanged\n")
        (repo / module).write_bytes(before)
        git("add", ".")
        git("commit", "-qm", "base")
        base_sha = git("rev-parse", "HEAD")
        git("tag", "v1")

        (repo / module).write_bytes(after)
        (repo / "README.md").write_bytes(b"demo\n")
        git("add", ".")
        # 作者日期、提交者本地日期、UTC 提交日期分别为 1、3、2 日。
        os.environ["GIT_AUTHOR_DATE"] = "2026-01-01T12:00:00+00:00"
        os.environ["GIT_COMMITTER_DATE"] = "2026-01-03T01:00:00+08:00"
        git("commit", "-qm", "update")
        head_sha = git("rev-parse", "HEAD")
        git("tag", "-a", "v2", "-m", "annotated tag")
        (repo / module).write_bytes(b"# uncommitted\n")

        self.assertIsNone(collect(repo, "v1", "v2", out))
        self.assertEqual((repo / module).read_bytes(), b"# uncommitted\n")
        self.assertEqual(git("rev-parse", "HEAD"), head_sha)
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema_version"], 1)
        self.assertIs(manifest["synthetic"], False)
        self.assertEqual((manifest["base"], manifest["head"]), ("v1", "v2"))
        self.assertEqual((manifest["base_sha"], manifest["head_sha"]), (base_sha, head_sha))

        commits = json.loads((out / "commits.json").read_text(encoding="utf-8"))
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["sha"], head_sha)
        self.assertEqual(commits[0]["date"], "2026-01-02")
        files = commits[0]["files"]
        self.assertEqual(
            files,
            [
                {"path": "README.md", "added": 1, "deleted": 0},
                {"path": module.as_posix(), "added": 2, "deleted": 1},
            ],
        )
        for entry in files:
            for field in ("added", "deleted"):
                self.assertIs(type(entry[field]), int)
        for label, expected in (("base", before), ("head", after)):
            snapshot = out / "snapshots" / label
            self.assertEqual((snapshot / module).read_bytes(), expected)
            self.assertEqual((snapshot / package).read_bytes(), b"# unchanged\n")
            self.assertFalse((snapshot / "README.md").exists())
