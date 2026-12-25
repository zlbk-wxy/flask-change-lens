# Flask Change Lens

**基于 Git 历史与 Python AST 的 Flask 代码演化分析**

从 [Flask 3.0.3](https://github.com/pallets/flask/tree/3.0.3) 到 [3.1.0](https://github.com/pallets/flask/tree/3.1.0)，哪些源文件改得最频繁？改动源码时，有多少次一起修改了测试？两个版本的公开函数和方法签名有哪些变化？

本工具读取本地 Git 对象，用 Python 标准库 `ast` 比较源码，输出独立 HTML 报告及可复查的 JSON。分析过程不执行上游项目代码。

## 快速开始

需要 Python 3.10 或更高版本和 Git。无需安装第三方 Python 库。下载本项目后，在项目根目录运行以下命令。

```shell
python -m unittest discover -s tests -v
python -m changelens demo --out build/demo
```

打开 `build/demo/report.html`。合成样例有 3 个提交，2 个改了源码，其中 1 个也改了测试。同改率为 50%，接口新增、移除和修改各 1 项。[样例输入](examples/demo) 与 [验收答案](examples/expected) 可以分别查看。

## 分析真实 Flask 仓库

首次克隆需要联网。已有含两个标签和完整区间历史的本地仓库时，跳过第一行，将 `--repo` 改为本地路径。普通仓库和裸仓库均可。

```shell
git clone --no-checkout https://github.com/pallets/flask.git upstream/flask
python -m changelens analyze --repo upstream/flask --base 3.0.3 --head 3.1.0 --out build/flask
```

成功后打开 `build/flask/report.html`。报告内的其余热点和签名明细可展开查看。每次运行请指定新的或空的输出目录，放在输入仓库之外。重复运行时可以改用 `--out build/flask-2`。

| 已核验的实验结果 | 数值 |
| --- | ---: |
| 非合并提交 | 93 |
| 修改 Python 源码的提交 | 24 |
| 同时修改测试的源码提交 | 8 |
| 源码与测试同改率 | 33.33% |
| 接口新增 / 移除 / 签名变化 | 6 / 0 / 5 |

最常改动的文件是 `src/flask/app.py`，共触达 11 次。一次格式化工具迁移也被统计为同改，详情见[实验记录与案例分析](docs/study.md)。同改率不能衡量测试覆盖率，签名变化也不一定破坏原有调用。

## 模块与协作

| 模块说明 | 入口 | 贡献记录 |
| --- | --- | --- |
| [命令行与集成](docs/modules/cli.md) | `changelens.cli.main` | [#4](https://github.com/zlbk-wxy/flask-change-lens/pull/4) |
| [Git 历史与源码快照](docs/modules/history.md) | `history.collect` | [#5](https://github.com/zlbk-wxy/flask-change-lens/pull/5) |
| [静态接口演化](docs/modules/api.md) | `api.analyze` | [#3](https://github.com/zlbk-wxy/flask-change-lens/pull/3) |
| [热点及测试同改](docs/modules/metrics.md) | `metrics.analyze` | [#1](https://github.com/zlbk-wxy/flask-change-lens/pull/1) |
| [离线报告](docs/modules/report.md) | `report.render` | [#2](https://github.com/zlbk-wxy/flask-change-lens/pull/2) |

完整测试在 Windows 的 Python 3.10.11 和 3.12.14 上各通过 67 项，包含临时 Git 仓库到 HTML 的端到端验收。可查阅[数据与接口约定](docs/contract.md)、[版本与核对方法](docs/validation.md)和[协作流程](CONTRIBUTING.md)。
