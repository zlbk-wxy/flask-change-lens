"""从本地 Git 对象读取完整提交范围与两端的 Flask 源码。"""

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def _git(repo: Path, *args: str) -> bytes:
    # 不让外层 Git 进程的仓库、索引或路径过滤设置改变采集目标。
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"
    try:
        return subprocess.run(
            ["git", "--no-replace-objects", *args],
            cwd=repo, env=env, check=True, capture_output=True,
        ).stdout
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        if args[0] == "merge-base" and exc.returncode == 1:
            raise ValueError(f"{args[-2]} 不是 {args[-1]} 的祖先") from exc
        raise RuntimeError(f"{repo}: git {args[0]} 失败: {detail}") from exc


def _resolve(repo: Path, ref: str) -> str:
    sha = _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    return sha.decode("ascii").strip()


def _commit(repo: Path, sha: str) -> dict:
    timestamp = _git(repo, "show", "-s", "--format=%ct", "--no-show-signature", sha)
    day = datetime.fromtimestamp(int(timestamp), timezone.utc).date()
    stats = _git(
        repo, "diff-tree", "--root", "-r", "--no-commit-id", "--no-ext-diff",
        "--no-textconv", "--numstat", "-z", "--no-renames", sha,
    )
    files = []
    for record in stats.split(b"\0"):
        if not record:
            continue
        added, deleted, path = record.split(b"\t", 2)
        files.append({
            "path": path.decode("utf-8"),
            "added": None if added == b"-" else int(added),
            "deleted": None if deleted == b"-" else int(deleted),
        })
    files.sort(key=lambda item: item["path"])
    return {"sha": sha, "date": day.isoformat(), "files": files}


def _snapshot(repo: Path, sha: str, root: Path) -> None:
    package = root / "src" / "flask"
    package.mkdir(parents=True)
    tree = _git(repo, "ls-tree", "-r", "-z", sha, "--", "src/flask/")
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if mode not in (b"100644", b"100755") or kind != b"blob":
            continue
        if not raw_path.endswith(b".py"):
            continue
        path = raw_path.decode("utf-8")
        parts = path.split("/")
        if parts[:2] != ["src", "flask"] or any(p in ("", ".", "..") for p in parts):
            raise ValueError(f"非法快照路径: {path!r}")
        target = root.joinpath(*parts)
        if not target.resolve().is_relative_to(package.resolve()):
            raise ValueError(f"快照路径越界: {path!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(_git(repo, "cat-file", "blob", oid.decode("ascii")))


def collect(repo: Path, base: str, head: str, out: Path) -> None:
    """在新的或空的目录中写入版本清单、非合并提交与源码快照。"""
    if out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise ValueError(f"输出目录必须不存在或为空: {out}")
    if out.resolve().is_relative_to(repo.resolve()):
        raise ValueError(f"输出目录不能位于上游仓库内: {out}")
    if _git(repo, "rev-parse", "--show-prefix").strip():
        raise ValueError(f"请指定 Git 仓库根目录: {repo}")

    base_sha, head_sha = _resolve(repo, base), _resolve(repo, head)
    _git(repo, "merge-base", "--is-ancestor", base_sha, head_sha)
    manifest = {
        "schema_version": 1, "synthetic": False,
        "base": base, "head": head, "base_sha": base_sha, "head_sha": head_sha,
    }
    # 路径限制会简化历史，漏掉空提交和只改测试或文档的提交。
    revisions = _git(
        repo, "rev-list", "--reverse", "--topo-order", "--no-merges",
        f"{base_sha}..{head_sha}",
    )
    commits = [_commit(repo, sha) for sha in revisions.decode("ascii").splitlines()]

    out.mkdir(parents=True, exist_ok=True)
    _snapshot(repo, base_sha, out / "snapshots" / "base")
    _snapshot(repo, head_sha, out / "snapshots" / "head")
    for name, data in (("commits.json", commits), ("manifest.json", manifest)):
        with (out / name).open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
