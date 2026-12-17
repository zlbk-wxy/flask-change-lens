# 参与开发

1. 使用自己的 GitHub 账号接受队长的协作邀请。在自己的设备上确认 Git 提交邮箱已关联该账号，推荐使用 GitHub 的 noreply 邮箱。
2. 从最新 `origin/main` 建立 [分工表](README.md) 指定的个人分支。已有分支就继续使用。保留已有工作，不使用强制推送。
3. 按 [接口约定](docs/contract.md) 实现负责模块，补充独立测试和实验记录。接口若需调整，先和上下游同步。请勿直接修改共享样例来适配错误输出。
4. 从仓库根目录运行 `python -m unittest discover -s tests -v`。确认自己的验收项实际执行，记录执行、失败和跳过的数量。
5. 用 `git diff --cached` 检查准备提交的文件。按实际功能提交，保留原作者信息。推送本人分支，向 `main` 提交 Pull Request，说明实现、复现命令、测试结果、局限与待联调事项。
6. 队长审查并保留各人的提交历史，合并后再执行 [真实实验](docs/validation.md)。用 Git 历史和 PR 记录核对各自贡献。

## 文件边界

| 角色 | 个人源文件 | 个人测试 | 报告素材 |
| --- | --- | --- | --- |
| A | `changelens/cli.py`、`changelens/__main__.py` | `tests/test_cli.py` | `docs/modules/cli.md`、`docs/study.md` |
| B | `changelens/history.py` | `tests/test_history.py` | `docs/modules/history.md` |
| C | `changelens/api.py` | `tests/test_api.py` | `docs/modules/api.md` |
| D | `changelens/metrics.py` | `tests/test_metrics.py` | `docs/modules/metrics.md` |
| E | `changelens/report.py` | `tests/test_report.py` | `docs/modules/report.md` |

各模块文档需包含需求、设计、关键实现、测试方法、实测结果和局限。报告素材可以使用原创示意图、合成样例以及自行计算的汇总值。严禁提交个人学号、私人邮箱、凭据、上游仓库、真实源码快照、未授权材料或未核实的实验结论。
