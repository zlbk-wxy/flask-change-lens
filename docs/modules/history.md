# Git 历史与两端源码快照

> 本文保留模块独立开发时的测试记录。五个模块现已集成，完整结果见[最终验收](../study.md)。

## 研究需求

从 Flask 3.0.3 到 3.1.0，共有多少次非合并提交？哪些文件在同一次提交中变化？为了让统计模块能自行定义源码和测试范围，采集器保留全部文件的增删行记录。接口分析模块还需要还原两端的完整包结构，包括从未改动的文件。

入口为 `changelens.history.collect(repo, base, head, out)`。输入为本地普通仓库根目录或裸仓库、两个版本名、仓库外的新目录或空目录。成功返回 `None`。输出遵循[数据约定](../contract.md)，采集过程无需联网、切换分支或运行上游 Python 代码。

## 采集方法与取舍

1. 用 `rev-parse --verify --end-of-options` 解析 `<ref>^{commit}`，把带注释标签解引用到提交。用 `merge-base --is-ancestor` 拒绝反向或分叉范围。`manifest.json` 同时保存原版本名和完整 SHA，后续查询只使用对象 ID。
2. 用 `rev-list --reverse --topo-order --no-merges BASE..HEAD` 固定范围和顺序。若先按源码路径过滤，Git 会简化历史，丢掉空提交和只改测试、文档的提交，导致总数偏小。只沿第一父提交遍历还会漏掉已合入的侧分支。逐提交查询会多启动 Git 进程，但能清楚地区分空提交和缺失记录。
3. 从 `%ct` 取提交者时间戳，按 UTC 换算日期，避免跨时区时相同瞬间落在不同日期。例如东八区 1 月 3 日凌晨 1 点对应 UTC 1 月 2 日。只读取统计所需字段，不保存提交消息和作者邮箱。
4. 用 `diff-tree --root -r --numstat -z --no-renames` 读取文件变化。按 NUL 分记录，每条只拆前两个制表符，路径里的制表符或换行得以保留。二进制增删行均为 `null`，改名计作一删一增。每个提交按路径排序后写入 `commits.json`，空提交保留 `files: []`。
5. 用 `ls-tree -r -z` 枚举两端各自的 `src/flask/`。仅接受模式为 `100644` 或 `100755` 的普通 Python 文件，跳过符号链接和子模块。检查路径分量和解析后的边界，再用 `cat-file blob` 将原始字节写到 `snapshots/{base,head}/src/flask/`。这也避免了工作区修改或换行转换污染快照。

## 离线验收

在项目根目录使用 Python 3.10+ 和 Git 执行以下命令。

```shell
python -m unittest tests.test_history -v
python -m unittest tests.test_history_contract.HistoryContractTest.test_collect_tagged_history_ignores_worktree -v
python -m unittest discover -s tests -v
```

本次使用 Python 3.12.14、Git 2.54.0，在项目基线 `852a553c44bdfc3555940a580fffb0f31b518d67` 上加入本模块。可用 `git hash-object changelens/history.py` 核对实测代码版本 `babc35782e8658a914909052935890454c743b39`。

| 输入与检查 | 实测结果 |
| --- | --- |
| 临时仓库，含改名、中文与制表符和换行、二进制、裸仓库、同端点、非 UTF-8 内容、符号链接、子模块、合并与空提交、已暂存改动、无效引用、反向范围、非空输出和模拟越界树项 | 个人测试 6 项通过 |
| 共享临时仓库，含带注释标签、未暂存改动、跨日时区和嵌套源码 | 共享验收 1 项执行并通过 |
| 全仓发现测试，包含前两行及合成样例 | 共 14 项，10 通过，0 失败，0 错误，4 跳过 |

跳过项为 `test_demo_command`、`test_api`、`test_metrics`、`test_report`，基线尚缺对应模块。上述仓库为测试构造，`examples/demo` 也仅供离线验收。采集器直接读取 Git 对象时按约定写入 `synthetic=false`。

## Flask 上游实测

首次使用时克隆一次 [pallets/flask](https://github.com/pallets/flask)。再次运行请保留已有结果并换用新的空输出路径。以下命令单独执行本模块，适用于其余模块尚未合入时。

```shell
git clone --no-checkout https://github.com/pallets/flask.git upstream/flask
git -C upstream/flask rev-parse "3.0.3^{commit}" "3.1.0^{commit}"
git -C upstream/flask merge-base --is-ancestor 3.0.3 3.1.0
git -C upstream/flask rev-list --no-merges --count 3.0.3..3.1.0
python - <<'PY'
import json
from pathlib import Path
from subprocess import check_output
from changelens.history import collect

repo, out = Path("upstream/flask"), Path("build/history-check")
collect(repo, "3.0.3", "3.1.0", out)
rows = json.loads((out / "commits.json").read_bytes())
print(len(rows))
for side, tag in [("base", "3.0.3"), ("head", "3.1.0")]:
    root = out / "snapshots" / side
    files = list(root.rglob("*.py"))
    print(side, len(files))
    for path in files:
        obj = tag + ":" + path.relative_to(root).as_posix()
        assert path.read_bytes() == check_output(["git", "-C", repo, "show", obj])
print(next(row for row in rows if row["sha"].startswith("d718ecf6d3df")))
PY
git -C upstream/flask show --no-renames --numstat --format="%H %ct" d718ecf6d3dfc4656d262154c59672437c1ea075
```

| 标签 | 解析后的提交 SHA | 快照核对 |
| --- | --- | --- |
| 3.0.3 | `c12a5d874c5a014495eb2db8a73f40037bc813ac` | 24 个文件 |
| 3.1.0 | `ab8149664182b662453a563161aa89013c806dc9` | 24 个文件 |

实际采得 **93 个非合并提交**，顺序与 Git 遍历一致。逐条与 `git show --format= --numstat -z --no-renames` 核对，93 条文件统计均一致。两端路径集合与 Git 树一致，48 份文件逐字节相符，采集前后上游 HEAD 未变。结果符合[独立核对值](../validation.md)。

抽查 [d718ecf6](https://github.com/pallets/flask/commit/d718ecf6d3dfc4656d262154c59672437c1ea075)，提交者时间戳 `1717787058` 换算为 UTC 2024-06-07。JSON 与 Git 都显示 `CHANGES.rst` +2/−1、`docs/config.rst` +10/−0、`src/flask/app.py` +1/−0、`src/flask/sansio/app.py` +1/−1。保留文档路径使后续分析可以复核一次提交的完整改动。

## 局限与联调

需使用具备完整历史和对象的本地仓库，路径按 UTF-8 解码。改名不跟踪文件身份，统计时旧路径和新路径会分开；只在合并提交中解决冲突产生的修改不会单独计入非合并历史。快照仅表示两个端点，无法单靠它们发现中途出现又删除的接口。合入后仍需用 CLI 串联接口、统计和报告模块复跑真实实验。
