"""用 Python AST 比较两个源码快照的公开静态接口。

只读取 ``<data_dir>/snapshots/{base,head}/src/flask/`` 下的 ``.py`` 文件，
使用 ``ast.parse`` 解析字节，绝不导入或执行被分析的源码。
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

__all__ = [
    "ApiError",
    "SIDES",
    "analyze",
    "compare_indexes",
    "discover_source_files",
    "extract_symbols",
    "module_name",
    "parse_module_file",
]

SIDES = ("base", "head")
MODULE_DIR = ("src", "flask")
OUTPUT_NAME = "api.json"
_ACCESSOR_SUFFIXES = ("setter", "deleter")


class ApiError(RuntimeError):
    """接口分析失败时抛出的异常，消息中包含定位信息。"""


def _snapshot_module_dir(data_dir: Path, side: str) -> Path:
    """返回某一侧 ``snapshots/<side>/src/flask`` 目录，缺失时直接报错。"""
    module_dir = Path(data_dir).joinpath("snapshots", side, *MODULE_DIR)
    if not module_dir.is_dir():
        raise ApiError(
            f"{side} snapshot is missing: expected a directory at {module_dir}"
        )
    return module_dir


def discover_source_files(data_dir: Path) -> dict[str, dict[str, Path]]:
    """递归发现两侧 ``src/flask`` 下的 ``.py`` 文件。

    返回 ``{相对路径: {side: 绝对路径}}``，相对路径相对于快照根目录，
    例如 ``src/flask/json/__init__.py``，用 ``/`` 分隔。
    """
    found: dict[str, dict[str, Path]] = {}
    for side in SIDES:
        module_dir = _snapshot_module_dir(data_dir, side)
        snapshot_root = module_dir.parent.parent
        for path in module_dir.rglob("*.py"):
            if not path.is_file() or path.suffix != ".py":
                continue
            relative = path.relative_to(snapshot_root).as_posix()
            found.setdefault(relative, {})[side] = path
    return found


def module_name(relative_path: str) -> str:
    """把 ``src/flask/json/__init__.py`` 这类路径换算为模块名 ``flask.json``。"""
    text = Path(relative_path).as_posix()
    if not text.startswith("src/flask/") or not text.endswith(".py"):
        raise ApiError(f"not a Flask source path: {relative_path}")
    parts = text[len("src/") : -len(".py")].split("/")
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _is_overload(node: ast.AST) -> bool:
    """判断装饰器是否为 ``@overload``、``@t.overload`` 或 ``@t.overload(...)``。"""
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Name):
        return target.id == "overload"
    if isinstance(target, ast.Attribute):
        return target.attr == "overload"
    return False


def _accessor_suffix(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """识别 ``@x.setter`` / ``@x.deleter``，返回附在方法名后的后缀。"""
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Attribute) and decorator.attr in _ACCESSOR_SUFFIXES:
            return "." + decorator.attr
    return ""


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """按共享约定生成函数或方法签名，不比较函数体、行号与注释。"""
    text = "(" + ast.unparse(node.args) + ")"
    if isinstance(node, ast.AsyncFunctionDef):
        text = "async " + text
    if node.returns is not None:
        text += " -> " + ast.unparse(node.returns)
    return text


def extract_symbols(tree: ast.Module, module: str) -> dict[tuple[str, str], str]:
    """从已解析的模块中提取公开函数、公开类及其直接公开方法。

    以 ``(完整名称, kind)`` 为键，``kind`` 取 ``class``、``function`` 或 ``method``。
    同名同类定义保留源码顺序中的最后一项。
    """
    symbols: dict[tuple[str, str], str] = {}
    for statement in tree.body:
        if isinstance(statement, ast.ClassDef):
            if statement.name.startswith("_"):
                continue
            symbols[(f"{module}.{statement.name}", "class")] = "class"
            for item in statement.body:
                if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if item.name.startswith("_"):
                    continue
                if any(_is_overload(decorator) for decorator in item.decorator_list):
                    continue
                suffix = _accessor_suffix(item)
                key = (f"{module}.{statement.name}.{item.name}{suffix}", "method")
                symbols[key] = _signature(item)
        elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if statement.name.startswith("_"):
                continue
            if any(_is_overload(decorator) for decorator in statement.decorator_list):
                continue
            symbols[(f"{module}.{statement.name}", "function")] = _signature(statement)
    return symbols


def parse_module_file(
    path: Path, relative_path: str, module: str
) -> tuple[dict[tuple[str, str], str] | None, str | None]:
    """解析单个文件：成功返回符号表与 ``None``，失败返回 ``None`` 与原因。"""
    try:
        source = path.read_bytes()
    except OSError as exc:
        return None, f"OSError: {exc.strerror or type(exc).__name__}"
    try:
        tree = ast.parse(source, filename=relative_path)
    except SyntaxError as exc:
        line = f"line {exc.lineno}" if exc.lineno else "unknown line"
        return None, f"SyntaxError: {exc.msg} ({line})"
    except ValueError as exc:
        return None, f"ValueError: {exc}"
    return extract_symbols(tree, module), None


def _build_indexes(
    files: dict[str, dict[str, Path]],
) -> tuple[dict[str, dict[tuple[str, str], str]], list[dict[str, str]]]:
    """解析全部文件并合并为两侧索引；任一侧失败的路径会在两侧同时排除。"""
    indexes: dict[str, dict[tuple[str, str], str]] = {side: {} for side in SIDES}
    skipped: list[dict[str, str]] = []
    for relative in sorted(files):
        sides = files[relative]
        module = module_name(relative)
        parsed: dict[str, dict[tuple[str, str], str]] = {}
        failures: list[dict[str, str]] = []
        for side in SIDES:
            if side not in sides:
                continue
            symbols, reason = parse_module_file(sides[side], relative, module)
            if reason is not None:
                failures.append({"path": relative, "side": side, "reason": reason})
            else:
                parsed[side] = symbols or {}
        if failures:
            skipped.extend(failures)
            continue
        for side, symbols in parsed.items():
            indexes[side].update(symbols)
    skipped.sort(key=lambda item: (item["path"], item["side"]))
    return indexes, skipped


def compare_indexes(
    base: dict[tuple[str, str], str], head: dict[tuple[str, str], str]
) -> list[dict[str, str | None]]:
    """比较两侧索引，只保留签名发生变化的记录，按 ``(name, kind)`` 排序。"""
    changes: list[dict[str, str | None]] = []
    for key in sorted(set(base) | set(head)):
        name, kind = key
        before = base.get(key)
        after = head.get(key)
        if before is None and after is not None:
            change = "added"
        elif before is not None and after is None:
            change = "removed"
        elif before != after:
            change = "modified"
        else:
            continue
        changes.append(
            {
                "name": name,
                "kind": kind,
                "change": change,
                "before": before,
                "after": after,
            }
        )
    return changes


def analyze(data_dir: Path) -> None:
    """读取两棵源码快照，把公开接口差异写入 ``<data_dir>/api.json``。"""
    target = Path(data_dir)
    files = discover_source_files(target)
    indexes, skipped = _build_indexes(files)
    changes = compare_indexes(indexes["base"], indexes["head"])
    payload = {"changes": changes, "skipped": skipped}
    output = target / OUTPUT_NAME
    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
