"""用隔离的临时仓库验证历史与快照边界。"""

import json
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from changelens.history import _commit, collect


class NumstatTest(unittest.TestCase):
    def test_tabs_and_newlines_in_git_output(self):
        # Windows can't create such a filename. Exercise the raw -z record everywhere.
        name = "src/flask/中文\t新\n名.py"
        record = b"1\t2\t" + name.encode("utf-8") + b"\0"
        with patch("changelens.history._git", side_effect=[b"1717787058\n", record]):
            result = _commit(Path("."), "a" * 40)
        self.assertEqual(result["files"], [{"path": name, "added": 1, "deleted": 2}])


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.out = Path(tmp.name) / "out"
        self.repo.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        isolation = patch.dict(os.environ, env, clear=True)
        isolation.start()
        self.addCleanup(isolation.stop)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.module = Path("src/flask/nested/original.py")
        (self.repo / self.module).parent.mkdir(parents=True)
        (self.repo / self.module).write_bytes(b"# original\n")
        self.base = self.commit()
        self.git("tag", "-a", "start", "-m", "base tag")

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, encoding="utf-8",
        ).strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def read(self, name):
        return json.loads((self.out / name).read_text(encoding="utf-8"))

    def test_rename_binary_and_unusual_paths(self):
        new = "src/flask/中文 新 名.py" if os.name == "nt" else "src/flask/中文\t新\n名.py"
        (self.repo / self.module).rename(self.repo / new)
        (self.repo / "data.bin").write_bytes(b"\0\x80")
        self.commit()
        collect(self.repo, "start", "HEAD", self.out)
        self.assertEqual(self.read("commits.json")[0]["files"], [
            {"path": "data.bin", "added": None, "deleted": None},
            {"path": self.module.as_posix(), "added": 0, "deleted": 1},
            {"path": new, "added": 1, "deleted": 0},
        ])
        head = self.out / "snapshots/head"
        self.assertFalse((head / self.module).exists())
        self.assertEqual((head / new).read_bytes(), b"# original\n")

    def test_bare_empty_range_and_blob_bytes(self):
        source = self.repo / "src/flask/run.py"
        source.write_bytes(b"# coding: latin-1\r\n# \xff\r\n")
        source.chmod(0o755)
        (source.parent / "skip.txt").write_bytes(b"other")
        (self.repo / "outside.py").write_bytes(b"outside")
        self.git("add", ".")
        # 直接创建 Git 符号链接和子模块条目，无需系统允许创建链接。
        oid = self.git("hash-object", "-w", "outside.py")
        self.git("update-index", "--add", "--cacheinfo", f"120000,{oid},src/flask/link.py")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.base},src/flask/sub.py")
        self.git("commit", "-qm", "mixed modes")
        bare = self.repo.parent / "bare.git"
        self.git("clone", "-q", "--bare", ".", str(bare))
        self.out.mkdir()
        collect(bare, "main", "HEAD", self.out)
        self.assertEqual(self.read("commits.json"), [])
        for side in ("base", "head"):
            root = self.out / "snapshots" / side
            files = {p.relative_to(root) for p in root.rglob("*") if p.is_file()}
            self.assertEqual(files, {self.module, Path("src/flask/run.py")})
            self.assertEqual((root / "src/flask/run.py").read_bytes(), source.read_bytes())

    def test_merged_branch_empty_commit_and_dirty_worktree(self):
        self.git("switch", "-qc", "side")
        (self.repo / "notes").write_bytes(b"side\n")
        branch = self.commit()
        self.git("switch", "-q", "main")
        empty = self.commit()
        self.git("merge", "-q", "--no-ff", "-m", "merge", "side")
        tip = self.git("rev-parse", "HEAD")
        (self.repo / self.module).write_bytes(b"local")
        self.git("add", ".")
        status = self.git("status", "--porcelain")
        collect(self.repo, "start", "HEAD", self.out)
        commits = self.read("commits.json")
        self.assertEqual(self.read("manifest.json")["base_sha"], self.base)
        self.assertCountEqual([c["sha"] for c in commits], [branch, empty])
        order = self.git("rev-list", "--reverse", "--topo-order", "--no-merges", "start..HEAD")
        self.assertEqual([c["sha"] for c in commits], order.splitlines())
        by_sha = {c["sha"]: c["files"] for c in commits}
        self.assertEqual(by_sha[empty], [])
        self.assertEqual(by_sha[branch], [{"path": "notes", "added": 1, "deleted": 0}])
        self.assertEqual(self.git("rev-parse", "HEAD"), tip)
        self.assertEqual(self.git("status", "--porcelain"), status)
        self.assertEqual((self.repo / self.module).read_bytes(), b"local")
        self.assertEqual((self.out / "snapshots/head" / self.module).read_bytes(), b"# original\n")

    def test_invalid_and_reversed_ranges(self):
        self.commit()
        for ref in ("missing", "--help", "HEAD^{tree}"):
            with self.subTest(ref=ref), self.assertRaises(RuntimeError):
                collect(self.repo, "start", ref, self.out)
        with self.assertRaisesRegex(ValueError, "祖先"):
            collect(self.repo, "HEAD", "start", self.out)
        self.assertFalse(self.out.exists())

    def test_refuse_nonempty_output(self):
        self.out.mkdir()
        existing = self.out / "manifest.json"
        existing.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            collect(self.repo, "start", "HEAD", self.out)
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertEqual(list(self.out.iterdir()), [existing])

    def test_reject_tree_path_traversal(self):
        entry = b"100644 blob " + b"1" * 40 + b"\tsrc/flask/../../../escape.py\0"
        from changelens.history import _git

        def bad_tree(repo, *args):
            return entry if args[0] == "ls-tree" else _git(repo, *args)

        with patch("changelens.history._git", side_effect=bad_tree):
            with self.assertRaisesRegex(ValueError, "快照路径"):
                collect(self.repo, "start", "HEAD", self.out)
        self.assertFalse((self.out / "snapshots/escape.py").exists())
