"""Commit-level source churn and test co-change metrics."""

import json
import re
from datetime import date as _date
from pathlib import Path
from typing import Any


def _is_source(path: str) -> bool:
    return path.startswith("src/flask/") and path.endswith(".py")


def _is_test(path: str) -> bool:
    return path.startswith("tests/") and path.endswith(".py")


def _nonnegative_lines(value: Any, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a non-negative integer or null")
    return value


def _validated_commit(record: Any, index: int) -> tuple[str, dict[str, Any]]:
    if not isinstance(record, dict):
        raise ValueError(f"commit at index {index} must be an object")
    sha = record.get("sha")
    if not isinstance(sha, str) or not sha:
        raise ValueError(f"commit at index {index} has an invalid sha")
    date = record.get("date")
    if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError(f"commit {sha} has an invalid date")
    try:
        _date.fromisoformat(date)
    except ValueError as exc:
        raise ValueError(f"commit {sha} has an invalid date") from exc
    files = record.get("files")
    if not isinstance(files, list):
        raise ValueError(f"commit {sha} files must be a list")

    seen: set[str] = set()
    normalized_files = []
    for file_index, entry in enumerate(files):
        if not isinstance(entry, dict):
            raise ValueError(f"commit {sha} file at index {file_index} must be an object")
        path = entry.get("path")
        if (not isinstance(path, str) or not path or path.startswith("/") or "\\" in path
                or any(part in ("", ".", "..") for part in path.split("/"))):
            raise ValueError(f"commit {sha} has an invalid file path")
        if path in seen:
            raise ValueError(f"commit {sha} has duplicate path {path!r}")
        seen.add(path)
        if "added" not in entry or "deleted" not in entry:
            raise ValueError(f"{sha}:{path} must include added and deleted line counts")
        added = _nonnegative_lines(entry["added"], f"{sha}:{path} added")
        deleted = _nonnegative_lines(entry["deleted"], f"{sha}:{path} deleted")
        if (added is None) != (deleted is None):
            raise ValueError(f"{sha}:{path} must have both line counts null or neither")
        normalized_entry = dict(entry)
        normalized_entry.update(path=path, added=added, deleted=deleted)
        normalized_files.append(normalized_entry)

    normalized = dict(record)
    normalized.update(sha=sha, date=date, files=normalized_files)
    return sha, normalized


def analyze(data_dir: Path) -> None:
    """Read commits.json and write deterministic aggregate metrics.json."""
    data_dir = Path(data_dir)
    source = data_dir / "commits.json"
    try:
        records = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {source}: {exc}") from exc
    if not isinstance(records, list):
        raise ValueError("commits.json must contain a list")

    commits: dict[str, dict[str, Any]] = {}
    for index, record in enumerate(records):
        sha, normalized = _validated_commit(record, index)
        if sha in commits and commits[sha] != normalized:
            raise ValueError(f"conflicting records for commit {sha}")
        commits.setdefault(sha, normalized)

    source_commits = 0
    cochange_commits = 0
    hotspots: dict[str, dict[str, int | str]] = {}
    for commit in commits.values():
        source_files = [entry for entry in commit["files"] if _is_source(entry["path"])]
        has_tests = any(_is_test(entry["path"]) for entry in commit["files"])
        if not source_files:
            continue
        source_commits += 1
        if has_tests:
            cochange_commits += 1
        for entry in source_files:
            path = entry["path"]
            hotspot = hotspots.setdefault(path, {"path": path, "touches": 0, "churn": 0, "cochanges": 0})
            hotspot["touches"] += 1
            hotspot["churn"] += (entry["added"] or 0) + (entry["deleted"] or 0)
            hotspot["cochanges"] += int(has_tests)

    result = {
        "total_commits": len(commits),
        "source_commits": source_commits,
        "cochange_commits": cochange_commits,
        "cochange_rate": cochange_commits / source_commits if source_commits else None,
        "hotspots": sorted(hotspots.values(), key=lambda item: (-item["touches"], -item["churn"], item["path"])),
    }
    (data_dir / "metrics.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
