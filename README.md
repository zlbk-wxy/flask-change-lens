# Flask Change Lens

**基于 Git 历史与 Python AST 的 Flask 代码演化分析**

从 [Flask 3.0.3](https://github.com/pallets/flask/tree/3.0.3) 到 [3.1.0](https://github.com/pallets/flask/tree/3.1.0)，哪些源文件改得最频繁？改动源码时，有多少次一起修改了测试？两个版本之间，哪些公开函数和方法的调用签名发生了变化？

项目用 Git 读取历史，用 Python 标准库 `ast` 解析源码，最终生成一份离线 HTML 报告。研究对象是 [pallets/flask](https://github.com/pallets/flask)，项目不执行上游代码。

## 当前可以运行什么

仓库已提供接口约定、合成输入、预期输出和离线验收测试。五个模块正在分工开发。安装 Python 3.10 以上版本和 Git 后，在仓库根目录运行以下命令。

```shell
python -m unittest discover -s tests -v
```

初始状态下，三项样例检查通过，五项模块检查显示 `skipped`。相应模块就位后，测试会自动启用。最终验收要求这五项全部执行。

[合成样例](examples/demo) 有三个提交，两个改了源码，其中一个也改了测试。同改率为 1/2。`flask.app.f` 增加了仅限关键字的参数 `debug`，类 `App` 的方法发生一增一删。可直接对照 [预期 JSON](examples/expected) 开发。

## 五人如何并行

| 负责人 | 负责的问题 | 实现文件 | 开发分支 |
| --- | --- | --- | --- |
| A · 队长 | 怎样一键复现实验并验证整条流程？ | `changelens/cli.py`、`__main__.py` | `feat/cli` |
| B | 怎样稳定提取 Git 历史和两个版本的源码？ | `changelens/history.py` | `feat/history` |
| C | 哪些公开接口新增、删除或修改了签名？ | `changelens/api.py` | `feat/api` |
| D | 哪些文件频繁变动？源码和测试何时同改？ | `changelens/metrics.py` | `feat/metrics` |
| E | 怎样从概览定位到具体文件和接口？ | `changelens/report.py` | `feat/report` |

先读 [数据与接口约定](docs/contract.md) 和 [协作流程](CONTRIBUTING.md)。B 使用临时 Git 仓库，C 和 D 读取合成输入，E 使用预期输出，A 用临时替身测试调度。每个人都能独立提 PR。

## 研究边界

历史统计遍历 `3.0.3..3.1.0` 的非合并提交。接口分析仅比较两端快照。中途新增又删除的符号不会出现在两端的差异中。源码与测试同改率不能衡量测试覆盖率，签名发生变化也不一定会破坏已有调用。

正式运行使用固定的 [版本与核对方法](docs/validation.md)。提交报告时应使用程序实际生成并经复核的结果，将合成样例单独标识。
