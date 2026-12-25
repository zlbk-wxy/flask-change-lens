# 数据与接口约定 v1

所有模块使用 Python 3.10+ 标准库，Git 负责读取版本库。所有路径参数均为 `pathlib.Path`，版本参数为字符串。函数成功时返回 `None`，失败时抛出有上下文的异常。仅 CLI 决定进程退出码。模块导入时不运行分析，不联网。

## 一次运行的目录

```text
<out>/
  manifest.json
  commits.json
  snapshots/
    base/src/flask/...
    head/src/flask/...
  api.json
  metrics.json
  report.html
```

JSON 为 UTF-8 无 BOM，路径相对于上游仓库根目录，用 `/` 分隔。相同输入得到相同顺序和内容。各模块只写自己负责的文件，不修改输入或共享样例。合成输入位于 [examples/demo](../examples/demo)，验收答案位于 [examples/expected](../examples/expected)。生产模块不得读取验收答案。

## B · Git 历史

`changelens.history.collect(repo: Path, base: str, head: str, out: Path) -> None`

- `out` 不存在或为空。把版本解析为完整提交 SHA，解引用带注释标签。检查 base 是 head 的祖先。范围为 base..head，不含起点，含终点，排除合并提交，遍历所有可达分支。两端相同可得到空列表。
- [manifest.json](../examples/demo/manifest.json) 存放 `schema_version=1`、`synthetic`、`base`、`head`、`base_sha`、`head_sha`。采集结果一律 `synthetic=false`。保留用户传入的版本名。
- [commits.json](../examples/demo/commits.json) 是列表。按 `git rev-list --reverse --topo-order --no-merges BASE..HEAD` 顺序，每个提交有 `sha`、UTC 提交者日期 `date`（YYYY-MM-DD）和 `files`。保留所有文件类型与空提交，不按路径预筛提交。
- `files` 按 `path` 升序。每项含 `path`、`added`、`deleted`。按 `--numstat -z --no-renames` 读取，增删行为非负整数，二进制文件的两项均为 `null`。改名按删除和新增分别计数。
- 从 Git 对象直接导出两个版本 `src/flask/` 下所有普通 `.py` 文件的字节，包括子目录和未变化文件。保留相对路径。禁止切换分支、覆盖工作区、跟随符号链接、写到输出目录之外或执行上游代码。

## C · 静态接口

`changelens.api.analyze(data_dir: Path) -> None` 只读两棵快照，写 [api.json](../examples/expected/api.json)。

1. 递归解析两个版本的 `src/flask/**/*.py`，包含直属文件。仅看模块顶层公开函数、公开类和公开类直接定义的公开方法。名称以 `_` 开头的定义、局部定义、导入别名、继承所得方法均忽略。支持异步定义。
2. 去掉 `src/` 和 `.py`，以点连接，末尾 `.__init__` 折叠为包名。用 `(name, kind)` 标识符号，`kind` 取 `class`、`function` 或 `method`。忽略 `@overload` 或 `@t.overload` 等重载声明。属性读取仍用原名，`@x.setter` 与 `@x.deleter` 分别附加 `.setter` 与 `.deleter`。其余同名同类定义保留最后一项。
3. 类的签名固定为 `"class"`。函数和方法用 `"(" + ast.unparse(node.args) + ")"`，保留 self、参数类型、默认值及参数种类。异步在前面加 `"async "`，有返回注解则追加 `" -> " + ast.unparse(node.returns)`。不比较行号、函数体或注释。
4. `changes` 仅含有差异的记录，按 `(name, kind)` 排序。`change` 取 `added`、`removed`、`modified`。`before` 与 `after` 为签名字符串，不存在的一端为 `null`。整文件增加或删除也要处理。
5. `skipped` 为按 `(path, side)` 排序的列表，每项含 `path`、`side`（base 或 head）、`reason`。某侧文件存在却无法解析时，记录错误并在两侧排除此路径，防止误判整份文件增删。缺失整棵快照必须报错。

## D · 热点与测试同改

`changelens.metrics.analyze(data_dir: Path) -> None` 只读 commits.json，写 [metrics.json](../examples/expected/metrics.json)。

- `total_commits` 为不同 SHA 的数量。完全重复记录只计一次，同 SHA 内容冲突或同一提交内路径重复时报错。源码为 `src/flask/` 下全部 `.py`，测试为 `tests/` 下全部 `.py`，都包含直属文件。大小写敏感。
- `source_commits` 为改动至少一个源码文件的提交数。`cochange_commits` 为这些提交中同时改动至少一个测试文件的数量。`cochange_rate` 是二者相除的 0 到 1 的原始比例，分母为 0 则为 `null`。展示时再转成百分数。
- `hotspots` 包含全部触达的源码路径，按 `touches` 降序、`churn` 降序、`path` 升序。每项含路径 `path`、改过它的提交数 `touches`、增删行之和 `churn`、改过它且改测试的提交数 `cochanges`。二进制触达计次，增删量贡献为 0。

## E · 离线报告

`changelens.report.render(data_dir: Path) -> None` 只读 manifest.json、api.json、metrics.json，写 UTF-8 的 `report.html`。

显示版本、SHA、样例标记、提交计数、同改比例与分子分母、热点排行、接口增删改及签名、跳过文件和指标局限。输入 `synthetic=true` 时显著标记“合成样例”。比例 `null` 显示“无数据”。所有动态文本须做 HTML 转义，禁止远程资源。断网打开也要可读、可打印。

## A · 命令行与集成

两条命令分别运行合成样例和真实数据分析，详见[集成验收记录](study.md)。

```shell
python -m changelens demo --out build/demo
python -m changelens analyze --repo upstream/flask --base 3.0.3 --head 3.1.0 --out build/flask
```

`demo` 从项目内复制 examples/demo 到新输出目录，再顺序调用 C、D、E。`analyze` 调用 B、C、D、E，传递同一输出目录。遇到已存在的非空输出目录时安全退出。禁止删除已有内容。成功输出报告位置并返回 0，参数错误返回 2，运行错误返回 1 并在 stderr 说明阶段及原因。

使用 `python -m unittest discover -s tests -v` 验收。各人另外提交自己的边界测试。共享测试不依赖真实 Flask 仓库。
