"""C 模块独立测试：用临时构造的源码快照验证公开接口差异分析。"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from changelens.api import (
    ApiError,
    analyze,
    compare_indexes,
    discover_source_files,
    extract_symbols,
    module_name,
)


class SnapshotCase(unittest.TestCase):
    """提供在临时目录中写入 base / head 快照并运行分析的辅助方法。"""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data_dir = Path(tmp.name) / "run"
        self.base = self.data_dir / "snapshots" / "base"
        self.head = self.data_dir / "snapshots" / "head"
        for side in (self.base, self.head):
            (side / "src" / "flask").mkdir(parents=True)

    def write(self, side: Path, relative: str, text: str) -> None:
        path = side / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_analyze(self) -> dict:
        analyze(self.data_dir)
        return json.loads((self.data_dir / "api.json").read_text(encoding="utf-8"))

    def rows(self, payload: dict) -> list[tuple[str, str, str, object, object]]:
        return [
            (r["name"], r["kind"], r["change"], r["before"], r["after"])
            for r in payload["changes"]
        ]


class DiscoveryAndNamingTests(SnapshotCase):
    def test_module_names_for_package_and_subpackage(self):
        self.assertEqual(module_name("src/flask/__init__.py"), "flask")
        self.assertEqual(module_name("src/flask/app.py"), "flask.app")
        self.assertEqual(module_name("src/flask/json/__init__.py"), "flask.json")
        self.assertEqual(module_name("src/flask/json/provider.py"), "flask.json.provider")

    def test_module_name_rejects_paths_outside_flask(self):
        with self.assertRaises(ApiError):
            module_name("src/werkzeug/http.py")
        with self.assertRaises(ApiError):
            module_name("src/flask/app.txt")

    def test_discover_is_recursive_and_ignores_non_python_files(self):
        self.write(self.base, "src/flask/app.py", "def f():\n    pass\n")
        self.write(self.base, "src/flask/json/__init__.py", "def dumps():\n    pass\n")
        self.write(self.base, "src/flask/notes.txt", "not python\n")
        self.write(self.head, "src/flask/app.py", "def f():\n    pass\n")
        found = discover_source_files(self.data_dir)
        self.assertEqual(
            sorted(found),
            ["src/flask/app.py", "src/flask/json/__init__.py"],
        )
        self.assertEqual(set(found["src/flask/app.py"]), {"base", "head"})
        self.assertEqual(set(found["src/flask/json/__init__.py"]), {"base"})


class SymbolExtractionTests(SnapshotCase):
    def test_async_private_and_nested_symbols(self):
        code = (
            "import os\n"
            "from os import path as _alias\n"
            "public_value = 1\n"
            "\n"
            "def _private():\n"
            "    pass\n"
            "\n"
            "def outer(x):\n"
            "    def inner(y):\n"
            "        return y\n"
            "    class Local:\n"
            "        def method(self):\n"
            "            pass\n"
            "    return inner(x)\n"
            "\n"
            "async def fetch(url, *, timeout=1.0):\n"
            "    return url\n"
            "\n"
            "class _Hidden:\n"
            "    def visible(self):\n"
            "        pass\n"
            "\n"
            "class Client:\n"
            "    attr = 3\n"
            "\n"
            "    def __init__(self, name):\n"
            "        self.name = name\n"
            "\n"
            "    def _secret(self):\n"
            "        pass\n"
            "\n"
            "    def send(self, data):\n"
            "        def retry():\n"
            "            pass\n"
            "        return data\n"
            "\n"
            "    async def close(self) -> None:\n"
            "        pass\n"
        )
        self.write(self.base, "src/flask/core.py", code)
        self.write(
            self.head,
            "src/flask/core.py",
            code.replace("async def close(self) -> None:", "async def close(self):"),
        )
        payload = self.run_analyze()
        # 私有、嵌套、局部、导入与类属性都不进入结果，只有公开异步方法的签名变化被记录。
        self.assertEqual(
            self.rows(payload),
            [("flask.core.Client.close", "method", "modified",
              "async (self) -> None", "async (self)")],
        )
        self.assertEqual(payload["skipped"], [])
        # 换一对完全不同的快照，按实际定义重新计算新增与删除。
        self.head.joinpath("src/flask/core.py").unlink()
        self.write(self.head, "src/flask/core.py",
                   "class Client:\n"
                   "    async def close(self) -> None:\n"
                   "        pass\n"
                   "\n"
                   "async def fetch(url, *, timeout=1.0):\n"
                   "    return url\n")
        payload = self.run_analyze()
        self.assertEqual(self.rows(payload), [
            ("flask.core.Client.send", "method", "removed", "(self, data)", None),
            ("flask.core.outer", "function", "removed", "(x)", None),
        ])

    def test_positional_only_keyword_only_and_annotations(self):
        base = (
            "def f(a, /, b, *args, c=1, **kw):\n"
            "    pass\n"
            "\n"
            "def typed(x: int, y: 'Label' = 'a') -> bool:\n"
            "    pass\n"
            "\n"
            "async def job(item, /, *, delay: float = 0.0) -> None:\n"
            "    pass\n"
        )
        head = (
            "def f(a, /, b, *args, c=2, **kw):\n"
            "    pass\n"
            "\n"
            "def typed(x: int, y: 'Label' = 'b') -> bool:\n"
            "    pass\n"
            "\n"
            "async def job(item, /, *, delay: float = 0.0) -> None:\n"
            "    pass\n"
        )
        self.write(self.base, "src/flask/sig.py", base)
        self.write(self.head, "src/flask/sig.py", head)
        payload = self.run_analyze()
        self.assertEqual(
            self.rows(payload),
            [
                ("flask.sig.f", "function", "modified",
                 "(a, /, b, *args, c=1, **kw)", "(a, /, b, *args, c=2, **kw)"),
                ("flask.sig.typed", "function", "modified",
                 "(x: int, y: 'Label'='a') -> bool", "(x: int, y: 'Label'='b') -> bool"),
            ],
        )

    def test_async_change_and_return_annotation_only_change(self):
        self.write(self.base, "src/flask/io.py", "def load(path):\n    pass\n")
        self.write(self.head, "src/flask/io.py", "async def load(path) -> 'Data':\n    pass\n")
        payload = self.run_analyze()
        self.assertEqual(
            self.rows(payload),
            [("flask.io.load", "function", "modified", "(path)", "async (path) -> 'Data'")],
        )

    def test_overloads_ignored_and_last_definition_wins(self):
        # 两份定义直接位于模块顶层，后一份覆盖前一份；@overload 与 @t.overload 均被忽略。
        base = (
            "import typing as t\n"
            "from typing import overload\n"
            "\n"
            "@overload\n"
            "def parse(value: int) -> int: ...\n"
            "\n"
            "@overload\n"
            "def parse(value: str) -> str: ...\n"
            "\n"
            "def parse(value):\n"
            "    return value\n"
            "\n"
            "def parse(value, extra=None):\n"
            "    return value\n"
        )
        head = (
            "import typing as t\n"
            "from typing import overload\n"
            "\n"
            "@overload\n"
            "def parse(value: bytes, flag: bool = False) -> bytes: ...\n"
            "\n"
            "@t.overload\n"
            "def parse(value: str) -> str: ...\n"
            "\n"
            "def parse(value, extra=None):\n"
            "    return value\n"
        )
        self.write(self.base, "src/flask/parse.py", base)
        self.write(self.head, "src/flask/parse.py", head)
        payload = self.run_analyze()
        self.assertEqual(payload["changes"], [])
        self.assertEqual(payload["skipped"], [])

    def test_property_getter_setter_and_deleter_are_distinct(self):
        base = (
            "class Request:\n"
            "    @property\n"
            "    def max_content_length(self) -> int | None:\n"
            "        return None\n"
            "\n"
            "    @property\n"
            "    def tag(self):\n"
            "        return 'x'\n"
        )
        head = (
            "class Request:\n"
            "    @property\n"
            "    def max_content_length(self) -> int | None:\n"
            "        return None\n"
            "\n"
            "    @max_content_length.setter\n"
            "    def max_content_length(self, value: int | None) -> None:\n"
            "        pass\n"
            "\n"
            "    @max_content_length.deleter\n"
            "    def max_content_length(self) -> None:\n"
            "        pass\n"
            "\n"
            "    @property\n"
            "    def tag(self):\n"
            "        return 'y'\n"
        )
        self.write(self.base, "src/flask/wrappers.py", base)
        self.write(self.head, "src/flask/wrappers.py", head)
        payload = self.run_analyze()
        self.assertEqual(
            self.rows(payload),
            [
                ("flask.wrappers.Request.max_content_length.deleter", "method",
                 "added", None, "(self) -> None"),
                ("flask.wrappers.Request.max_content_length.setter", "method",
                 "added", None, "(self, value: int | None) -> None"),
            ],
        )

    def test_package_init_file_uses_package_name(self):
        base = "def dumps(obj):\n    pass\n"
        head = "def dumps(obj, *, ensure_ascii=True):\n    pass\n\ndef loads(data):\n    pass\n"
        self.write(self.base, "src/flask/json/__init__.py", base)
        self.write(self.head, "src/flask/json/__init__.py", head)
        self.write(self.base, "src/flask/__init__.py", "from .json import dumps\n")
        self.write(self.head, "src/flask/__init__.py", "from .json import dumps\n")
        payload = self.run_analyze()
        self.assertEqual(
            self.rows(payload),
            [
                ("flask.json.dumps", "function", "modified",
                 "(obj)", "(obj, *, ensure_ascii=True)"),
                ("flask.json.loads", "function", "added", None, "(data)"),
            ],
        )

    def test_extract_symbols_returns_expected_names(self):
        import ast

        tree = ast.parse("class A:\n    def m(self, x=1):\n        pass\n\ndef f(a: int) -> str:\n    pass\n")
        symbols = extract_symbols(tree, "flask.mod")
        self.assertEqual(
            symbols,
            {
                ("flask.mod.A", "class"): "class",
                ("flask.mod.A.m", "method"): "(self, x=1)",
                ("flask.mod.f", "function"): "(a: int) -> str",
            },
        )


class ComparisonTests(SnapshotCase):
    def test_whole_file_added_and_removed(self):
        self.write(self.base, "src/flask/legacy.py",
                   "def old_api(x):\n    pass\n\nclass Legacy:\n    def run(self):\n        pass\n")
        self.write(self.head, "src/flask/fresh.py",
                   "def new_api() -> None:\n    pass\n\nclass Fresh:\n    pass\n")
        payload = self.run_analyze()
        self.assertEqual(self.rows(payload), [
            ("flask.fresh.Fresh", "class", "added", None, "class"),
            ("flask.fresh.new_api", "function", "added", None, "() -> None"),
            ("flask.legacy.Legacy", "class", "removed", "class", None),
            ("flask.legacy.Legacy.run", "method", "removed", "(self)", None),
            ("flask.legacy.old_api", "function", "removed", "(x)", None),
        ])
        self.assertEqual(payload["skipped"], [])

    def test_body_whitespace_and_comment_changes_are_ignored(self):
        base = (
            "def f(x):\n"
            "    return x + 1\n"
            "\n"
            "class App:\n"
            "    def run(self):\n"
            "        return 1\n"
        )
        head = (
            "# a new comment\n"
            "def f(\n"
            "    x,\n"
            "):\n"
            "    '''docstring added'''\n"
            "    y = x + 2\n"
            "    return y * 3\n"
            "\n"
            "\n"
            "class App:\n"
            "\n"
            "    def run(self):\n"
            "        # changed body only\n"
            "        return 2\n"
        )
        self.write(self.base, "src/flask/app.py", base)
        self.write(self.head, "src/flask/app.py", head)
        payload = self.run_analyze()
        self.assertEqual(payload, {"changes": [], "skipped": []})

    def test_compare_indexes_directly(self):
        base = {("m.a", "function"): "(x)", ("m.b", "function"): "(y)"}
        head = {("m.a", "function"): "(x)", ("m.c", "class"): "class"}
        changes = compare_indexes(base, head)
        self.assertEqual(
            [(c["name"], c["kind"], c["change"], c["before"], c["after"]) for c in changes],
            [
                ("m.b", "function", "removed", "(y)", None),
                ("m.c", "class", "added", None, "class"),
            ],
        )

    def test_deterministic_output_and_input_untouched(self):
        self.write(self.base, "src/flask/app.py", "def f():\n    pass\n")
        self.write(self.head, "src/flask/app.py", "def f(x):\n    pass\n")
        before_files = sorted(p.relative_to(self.data_dir).as_posix() for p in self.data_dir.rglob("*") if p.is_file())
        first = (self.run_analyze(), (self.data_dir / "api.json").read_bytes())
        second = (self.run_analyze(), (self.data_dir / "api.json").read_bytes())
        self.assertEqual(first, second)
        after_files = sorted(p.relative_to(self.data_dir).as_posix() for p in self.data_dir.rglob("*") if p.is_file())
        self.assertEqual(after_files, sorted(before_files + ["api.json"]))
        raw = first[1]
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(raw.endswith(b"\n"))


class ErrorHandlingTests(SnapshotCase):
    def test_side_with_syntax_error_is_skipped_and_excluded_from_both_sides(self):
        self.write(self.base, "src/flask/broken.py",
                   "def fine(x):\n    pass\n\nclass Broken:\n    def m(self):\n        pass\n")
        self.write(self.head, "src/flask/broken.py", "def fine(:\n    pass\n")
        self.write(self.base, "src/flask/app.py", "def f():\n    pass\n")
        self.write(self.head, "src/flask/app.py", "def f(x):\n    pass\n")
        payload = self.run_analyze()
        self.assertEqual(self.rows(payload), [
            ("flask.app.f", "function", "modified", "()", "(x)"),
        ])
        self.assertEqual(len(payload["skipped"]), 1)
        item = payload["skipped"][0]
        self.assertEqual(item["path"], "src/flask/broken.py")
        self.assertEqual(item["side"], "head")
        self.assertTrue(item["reason"].startswith("SyntaxError: "))
        # 原因文本不暴露临时目录的绝对路径，便于稳定比较与展示。
        self.assertNotIn(str(self.data_dir), item["reason"])

    def test_both_sides_broken_produce_two_sorted_skip_records(self):
        self.write(self.base, "src/flask/broken.py", "class X(:\n    pass\n")
        self.write(self.head, "src/flask/broken.py", "def y(:\n    pass\n")
        payload = self.run_analyze()
        self.assertEqual(payload["changes"], [])
        self.assertEqual(
            [(item["path"], item["side"]) for item in payload["skipped"]],
            [("src/flask/broken.py", "base"), ("src/flask/broken.py", "head")],
        )

    def test_real_deletion_is_not_reported_as_skip(self):
        self.write(self.base, "src/flask/removed.py", "def gone():\n    pass\n")
        self.write(self.base, "src/flask/app.py", "def f():\n    pass\n")
        self.write(self.head, "src/flask/app.py", "def f():\n    pass\n")
        payload = self.run_analyze()
        self.assertEqual(payload["skipped"], [])
        self.assertEqual(self.rows(payload), [
            ("flask.removed.gone", "function", "removed", "()", None),
        ])

    def test_unreadable_file_is_recorded_as_skipped(self):
        from changelens.api import parse_module_file

        # 同名路径是目录时 read_bytes 抛 OSError，解析入口应返回原因而不是崩溃。
        unreadable = self.head / "src" / "flask" / "locked.py"
        unreadable.mkdir(parents=True)
        symbols, reason = parse_module_file(
            unreadable, "src/flask/locked.py", "flask.locked"
        )
        self.assertIsNone(symbols)
        self.assertTrue(reason.startswith("OSError: "))
        self.assertNotIn(str(self.data_dir), reason)

        # 含非法字节且无法按声明编码解码的文件同样归入 skipped。
        bad = self.head / "src" / "flask" / "bad.py"
        bad.write_bytes(b"# coding: ascii\nx = '\xff\xfe'\n")
        payload = self.run_analyze()
        self.assertEqual(payload["changes"], [])
        self.assertEqual(
            [(item["path"], item["side"]) for item in payload["skipped"]],
            [("src/flask/bad.py", "head")],
        )
        self.assertTrue(payload["skipped"][0]["reason"].startswith("SyntaxError: "))

    def test_missing_snapshot_tree_raises(self):
        self.write(self.base, "src/flask/app.py", "def f():\n    pass\n")
        (self.head / "src" / "flask").rmdir()
        with self.assertRaises(ApiError) as ctx:
            analyze(self.data_dir)
        self.assertIn("head", str(ctx.exception))
        self.assertFalse((self.data_dir / "api.json").exists())

    def test_missing_base_snapshot_raises(self):
        import shutil

        shutil.rmtree(self.base)
        with self.assertRaises(ApiError) as ctx:
            analyze(self.data_dir)
        self.assertIn("base", str(ctx.exception))

    def test_top_level_code_is_only_parsed_never_executed(self):
        poison = (
            "raise RuntimeError('top-level side effect must not run')\n"
            "import sys\n"
            "sys.exit(3)\n"
            "\n"
            "def alive(x):\n"
            "    raise ValueError('body must not run either')\n"
            "    return x\n"
        )
        self.write(self.base, "src/flask/poison.py", poison)
        self.write(self.head, "src/flask/poison.py", poison.replace("def alive(x):", "def alive(x, y=0):"))
        payload = self.run_analyze()
        self.assertEqual(self.rows(payload), [
            ("flask.poison.alive", "function", "modified", "(x)", "(x, y=0)"),
        ])


if __name__ == "__main__":
    unittest.main()
