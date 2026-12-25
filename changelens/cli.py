"""Coordinate offline Flask history analysis and demo runs."""

import argparse
import shutil
import sys
from importlib import import_module
from pathlib import Path
from typing import Sequence

DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m changelens",
        description="比较 Flask 两个版本的静态接口和源码热点，生成离线 HTML 报告。",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="使用内置合成样例，无需 Git 仓库")
    analyze = commands.add_parser("analyze", help="读取本地 Flask 版本库")
    analyze.add_argument("--repo", required=True, type=Path, help="普通或裸 Git 仓库")
    analyze.add_argument("--base", default="3.0.3", help="起始版本，默认 %(default)s")
    analyze.add_argument("--head", default="3.1.0", help="结束版本，默认 %(default)s")
    for command in (demo, analyze):
        command.add_argument("--out", required=True, type=Path, help="新目录或空目录")
    return parser


def _check_paths(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    if out.exists():
        if not out.is_dir():
            raise NotADirectoryError(f"输出路径不是目录 {out}")
        if any(out.iterdir()):
            raise FileExistsError(f"输出目录非空，保留已有文件 {out}")

    source = DEMO if args.command == "demo" else args.repo
    if not source.is_dir():
        raise FileNotFoundError(f"找不到输入目录 {source}")
    # Prevent recursive copying and writes into the upstream repository.
    if out.is_relative_to(source.resolve()) or out.is_relative_to(DEMO.resolve()):
        raise ValueError("输出目录不能位于输入仓库或合成样例内")


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 on success or help, 2 for usage errors, 1 for runtime failures."""
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)

    out = args.out
    stage, hint = "检查路径", "请核对输入路径，并用 --out 指定新的目录。"
    try:
        _check_paths(args)

        # Check all required entry points before creating any output.
        stage, hint = "加载模块", "请确认所需模块已合入当前分支。"
        if args.command == "analyze":
            collect = import_module("changelens.history").collect
        analyze_api = import_module("changelens.api").analyze
        analyze_metrics = import_module("changelens.metrics").analyze
        render = import_module("changelens.report").render

        if args.command == "demo":
            stage, hint = "复制样例", "请检查 examples/demo 和输出目录的读写权限。"
            shutil.copytree(DEMO, out, dirs_exist_ok=True)
        else:
            stage, hint = "采集历史", "请检查 Git、仓库路径、两个版本及祖先关系。"
            collect(args.repo, args.base, args.head, out)

        stage, hint = "分析接口", "请检查 snapshots 下的两份源码快照。"
        analyze_api(out)
        stage, hint = "统计热点", "请核对 commits.json 中的提交及文件记录。"
        analyze_metrics(out)
        stage, hint = "生成报告", "请核对 manifest.json、api.json、metrics.json 和写入权限。"
        render(out)
        report = out / "report.html"
        if not report.is_file() or not report.stat().st_size:
            raise RuntimeError("未生成有效的 report.html")
    except Exception as exc:
        # Components raise different exception types. Only the CLI sets exit codes.
        reason = str(exc) or type(exc).__name__
        print(f"[{stage}] {reason}。{hint}", file=sys.stderr)
        return 1

    print(f"离线报告 {report.resolve()}")
    return 0
