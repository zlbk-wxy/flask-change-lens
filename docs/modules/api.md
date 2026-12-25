# C 模块：基于 Python AST 的公开接口变化分析

> 本文保留模块独立开发时的测试记录。五个模块现已集成，完整结果见[最终验收](../study.md)。

> 负责人：C · `yuqing-ctrl`　开发分支：`feat/api`　实现文件：`changelens/api.py`、`tests/test_api.py`　文档：`docs/modules/api.md`
>
> 本文用于小组报告，所有数值均来自本仓库实际运行结果。文中“合成样例”与“上游快照实测”分开标注，不混用。

## 1. 需求

研究问题：**Flask 从 3.0.3 到 3.1.0，哪些公开函数、类和方法被新增、移除或修改了调用签名？**

接口约定（`docs/contract.md` 的 C 节）：

| 项 | 约定 |
| --- | --- |
| 入口 | `changelens.api.analyze(data_dir: Path) -> None` |
| 输入 | 只读 `<data_dir>/snapshots/base/src/flask/` 与 `<data_dir>/snapshots/head/src/flask/` 下的 `.py` 文件，递归包含子目录 |
| 输出 | 写 `<data_dir>/api.json`，含 `changes` 与 `skipped` 两个键，UTF-8 无 BOM，相同输入得到相同字节 |
| 解析方式 | `ast.parse` 解析文件字节，绝不导入或执行被分析源码 |
| 符号范围 | 模块顶层公开函数、公开异步函数、公开类及其直接定义的公开方法；忽略 `_` 前缀、嵌套/局部定义、导入别名、继承所得方法和重载声明 |
| 符号标识 | 完整名称 + `kind`（`class` / `function` / `method`），例如 `flask.app.App.new`、`flask.wrappers.Request.max_content_length.setter` |
| 签名规则 | 类固定为 `"class"`；函数与方法为 `"(" + ast.unparse(node.args) + ")"`，异步加 `"async "` 前缀，有返回注解追加 `" -> " + ast.unparse(node.returns)` |
| 差异规则 | 只输出 `added` / `removed` / `modified`，按 `(name, kind)` 排序，缺失端签名写 `null` |
| 容错 | 单侧文件无法读取或解析时记入 `skipped`，并把该路径从两侧同时排除；整棵快照缺失直接报错 |

## 2. 方案与取舍

整个模块按“**发现文件 → 提取符号 → 比较索引 → 生成结果**”四步拆成独立函数，每一步都能单独测试，也便于和其他模块对接。

1. **只比较“两端快照”，不重建中间演化。** 这是任务边界：接口分析只回答“3.0.3 有、3.1.0 有/没有/变了什么”，中途新增又删除的符号不会出现在结果里。历史频率由 B、D 模块负责。
2. **用 `(name, kind)` 作键，而不是只用名字。** 同名函数/类/方法在同一个模块里可以并存（例如类 `App` 与函数 `App` 在理论上不冲突），把 `kind` 纳入键可避免互相覆盖。更关键的是把 getter 和 setter 分成两个键：getter 保持原名，`@x.setter` / `@x.deleter` 分别变成 `x.setter` / `x.deleter`。否则 setter 会以同名同类的身份覆盖 getter，把“新增一个 setter”误报成“getter 签名被改写”。
3. **签名统一交给 `ast.unparse`。** 自己拼接参数文本需要处理位置专用 `/`、关键字专用 `*`、`*args`、`**kwargs`、默认值与注解的括号，很容易和标准库的规范化结果产生偏差。`ast.unparse(node.args)` 的结果只取决于语法结构：换行、缩进、注释、函数体、文档字符串都不影响签名，所以“纯函数体修改”天然不会进入结果。代价是输出格式遵循 `ast.unparse` 而非 PEP 8，例如默认值前不空格（`mode: str='rb'`）。由于两侧用同一规则生成，比较是可靠的，展示时按原样引用即可。
4. **解析字节而不是文本。** `path.read_bytes()` 后直接交给 `ast.parse`，由 Python 自己处理编码声明（PEP 263）。这样既不会因 Windows 默认编码误判，也不会在读取阶段执行任何代码。
5. **失败路径两侧同时排除。** 如果只排除出错的一侧，另一侧该文件的所有符号都会被判为“整文件删除”，凭空多出大量 `removed`。因此只要任一侧解析失败，整个相对路径在两侧都不参与比较，只留 `skipped` 记录。真实删除（文件在一侧不存在）与语法错误由此被区分开。
6. **错误原因不写绝对路径。** `SyntaxError` 的 `msg` 与行号、`OSError` 的 `strerror` 都是稳定文本；不拼接异常自带的文件路径，保证 `skipped.reason` 不含临时目录信息，输出可复现、可直接展示。

## 3. 核心实现

文件：`changelens/api.py`（仅标准库 `ast`、`json`、`pathlib`）。

| 函数 | 职责 |
| --- | --- |
| `discover_source_files(data_dir)` | 校验两侧 `snapshots/<side>/src/flask` 目录存在（缺失抛 `ApiError`），递归收集 `.py` 文件，返回 `{相对路径: {side: 路径}}`，相对路径形如 `src/flask/json/__init__.py` |
| `module_name(relative_path)` | `src/flask/json/__init__.py` → `flask.json`，`src/flask/__init__.py` → `flask`，`src/flask/app.py` → `flask.app`；非 `src/flask/.py` 路径抛 `ApiError` |
| `parse_module_file(path, relative_path, module)` | 读字节并 `ast.parse`，成功返回 `(符号表, None)`，失败返回 `(None, 原因)`。捕获 `OSError`、`SyntaxError`、`ValueError` |
| `extract_symbols(tree, module)` | 遍历 `tree.body`：`ClassDef` 产生 `class` 符号并只检查其直接函数体成员；`FunctionDef` / `AsyncFunctionDef` 产生 `function` 或 `method`。`_is_overload` 跳过 `@overload`、`@t.overload`、`@t.overload(...)`；`_accessor_suffix` 识别 `@x.setter` / `@x.deleter` |
| `_signature(node)` | `"(" + ast.unparse(node.args) + ")"`，异步加前缀，有 `returns` 追加 ` -> ...` |
| `compare_indexes(base, head)` | 对并集按 `(name, kind)` 排序，分类 `added` / `removed` / `modified`，签名相同则跳过 |
| `analyze(data_dir)` | 串联以上步骤，按 `{"changes": [...], "skipped": [...]}` 写出 `api.json`（2 空格缩进、末尾换行、`newline="\n"`） |

几个实现细节：

- **重载忽略**在函数层生效，`@overload` 装饰的桩函数不产生符号，只有最后一个真实实现进入索引；同时“其余同名同类定义保留最后一项”，直接写两次同名函数以实现条件定义时，后一份生效。
- **局部定义**不会误入结果：只有 `ClassDef` 直接函数体里的 `def` 才被当作方法；函数体内部的 `def`、类内部的类、类型别名赋值都不在遍历范围内。
- **`skipped`** 按 `(path, side)` 排序，两侧都失败时同一路径会出现 `base`、`head` 两条记录。整文件新增/删除由集合差自动处理，不产生 `skipped`。
- **导入安全**：模块只在 `analyze()` 被调用时读文件、解析 AST、写一个 JSON；顶层语句（包括 `raise`、`sys.exit`、任意副作用）不会被执行。

## 4. 复现命令

在仓库根目录、已建立的 `feat/api` 分支上执行：

```shell
python -m unittest tests.test_api -v
python -m unittest tests.test_contract.ComponentTests.test_api -v
python -m unittest discover -s tests -v
```

真实快照抽查（离线，需要本机已按 `docs/validation.md` 准备好 Flask 两个标签的源码树）：

```shell
git clone --no-checkout https://github.com/pallets/flask.git upstream/flask
git -C upstream/flask rev-parse "3.0.3^{commit}" "3.1.0^{commit}"
# 将两个标签的 src/flask/ 分别导出到 <run>/snapshots/base 与 <run>/snapshots/head 后：
python -c "from pathlib import Path; from changelens.api import analyze; analyze(Path('<run>'))"
```

也可以在第 5 节之前先直接跑合成样例并对照预期：

```shell
python -m unittest tests.test_contract.ComponentTests.test_api -v   # 内部把 examples/demo 复制到临时目录后与 examples/expected/api.json 做结构化比较
```

## 5. 测试输入与实际结果

环境：Python 3.13.14、Git 2.55.0.windows.3；仓库基准提交 `852a553c44bdfc3555940a580fffb0f31b518d67`（`main`）。个人开发只修改 `changelens/api.py`、`tests/test_api.py`、`docs/modules/api.md`，未触碰共享测试、样例和其他模块。

### 5.1 合成样例（`examples/demo`，`synthetic=true`）

共享验收 `tests.test_contract.ComponentTests.test_api`：把 `examples/demo` 复制到临时目录，调用 `analyze()`，与 `examples/expected/api.json` 做结构化比较 —— **通过**。实际输出：

```json
{"changes": [
  {"name": "flask.app.App.new", "kind": "method",   "change": "added",    "before": null,    "after": "(self)"},
  {"name": "flask.app.App.old", "kind": "method",   "change": "removed",  "before": "(self)", "after": null},
  {"name": "flask.app.f",       "kind": "function", "change": "modified", "before": "(x)",    "after": "(x, *, debug=False)"}
], "skipped": []}
```

私有函数 `_format` 函数体改了、`f` 增加了仅限关键字参数 `debug=False`，因此 `flask.app.f` 判为 `modified`；`App.old` 移除、`App.new` 新增；`_format` 被忽略。

### 5.2 个人测试（`tests/test_api.py`，全部为临时目录中的合成输入）

`python -m unittest tests.test_api -v`：**21 项通过，0 失败，0 跳过**。覆盖任务要求的六类以上边界：

| 类别 | 用例 | 断言要点 |
| --- | --- | --- |
| 异步与私有/局部符号 | `test_async_private_and_nested_symbols`、`test_extract_symbols_returns_expected_names` | `async def` 带 `-> None`；`_private`、`_Hidden`、`__init__`、`_secret`、嵌套函数与局部类、导入别名、类属性全部忽略；换一份 head 后按实际定义重算 |
| 位置专用/关键字专用参数与注解 | `test_positional_only_keyword_only_and_annotations`、`test_async_change_and_return_annotation_only_change` | `(a, /, b, *args, c=1, **kw)` → `c=2` 判为修改；前置字符串注解 `'Label'` 与返回注解保留；同步改异步为 `modified` |
| 包初始化文件 | `test_package_init_file_uses_package_name`、`test_module_names_for_package_and_subpackage` | `json/__init__.py` 归入 `flask.json`，`flask/__init__.py` 归入 `flask`，子模块用点连接；越界路径抛 `ApiError` |
| 重载与 setter/deleter | `test_overloads_ignored_and_last_definition_wins`、`test_property_getter_setter_and_deleter_are_distinct` | `@overload` 与 `@t.overload` 桩函数不参与比较；后置定义覆盖前置；getter 保持原名，setter/deleter 各自新增，**getter 不被标为 modified** |
| 整文件增删 | `test_whole_file_added_and_removed`、`test_real_deletion_is_not_reported_as_skip` | 新文件产生 `added`，被删文件产生 `removed`，`skipped` 为空 |
| 纯函数体/空白/注释修改 | `test_body_whitespace_and_comment_changes_are_ignored` | 结果为空 `{"changes": [], "skipped": []}` |
| 单侧/双侧语法错误与读取失败 | `test_side_with_syntax_error_is_skipped_and_excluded_from_both_sides`、`test_both_sides_broken_produce_two_sorted_skip_records`、`test_unreadable_file_is_recorded_as_skipped` | `skipped` 记录 `path`、`side`、`reason`（`SyntaxError: … (line N)` / `OSError: …`），原因不含绝对路径；出错路径在两侧同时排除，不误报整文件增删 |
| 整棵快照缺失 | `test_missing_snapshot_tree_raises`、`test_missing_base_snapshot_raises` | 抛 `ApiError` 且不写 `api.json` |
| 顶层语句只解析不执行 | `test_top_level_code_is_only_parsed_never_executed` | 样例顶层含 `raise RuntimeError(...)`、`import sys; sys.exit(3)`，函数体也含 `raise`，分析正常完成且只报告 `alive` 的签名变化 |
| 输出确定性 | `test_deterministic_output_and_input_untouched` | 连续两次运行 `api.json` 字节一致；不产生 BOM、以换行结尾；输入目录除新增 `api.json` 外无任何变化 |

### 5.3 全仓库测试

`python -m unittest discover -s tests -v`：**共 29 项，OK，4 项 skipped**。其中：

- 通过：个人测试 21 项；`ExampleTests` 3 项；共享验收 `tests.test_contract.ComponentTests.test_api` 1 项实际执行并通过。
- 跳过（均为其他模块尚未合入，与本模块无关）：`test_metrics`（D）、`test_report`（E）、`test_demo_command`（A，依赖 C/D/E 全部就位，等 `feat/metrics`、`feat/report`、`feat/cli` 合入后自动启用）、`test_history_contract`（B）。

### 5.4 上游真实快照实测（`synthetic=false` 的输入，非合成样例）

按 `docs/validation.md` 取 `pallets/flask` 标签，解引用后的 SHA 与文档一致：`3.0.3 = c12a5d874c5a014495eb2db8a73f40037bc813ac`，`3.1.0 = ab8149664182b662453a563161aa89013c806dc9`。两侧 `src/flask` 下各有 **24** 个 `.py` 文件（另有 `py.typed` 与 `sansio/README.md` 两个非 Python 文件，按约定不参与）。

实际运行结果：`skipped` 为空，`changes` 共 **11** 条（`added` 6、`removed` 0、`modified` 5；按 `kind` 计 `method` 9、`function` 2），分布在 `flask.app`（2）、`flask.wrappers`（5）、`flask.blueprints`、`flask.cli`、`flask.helpers`、`flask.sessions`（各 1）。逐条如下，并用 `git diff 3.0.3 3.1.0 -- src/flask/...` 核对：

| 变化 | 符号 | 变化前签名 | 变化后签名 |
| --- | --- | --- | --- |
| modified | `flask.app.Flask.open_instance_resource` | `(self, resource: str, mode: str='rb') -> t.IO[t.AnyStr]` | `(self, resource: str, mode: str='rb', encoding: str \| None='utf-8') -> t.IO[t.AnyStr]` |
| modified | `flask.app.Flask.open_resource` | `(self, resource: str, mode: str='rb') -> t.IO[t.AnyStr]` | `(self, resource: str, mode: str='rb', encoding: str \| None=None) -> t.IO[t.AnyStr]` |
| modified | `flask.blueprints.Blueprint.open_resource` | `(self, resource: str, mode: str='rb') -> t.IO[t.AnyStr]` | `(self, resource: str, mode: str='rb', encoding: str \| None='utf-8') -> t.IO[t.AnyStr]` |
| modified | `flask.cli.load_dotenv` | `(path: str \| os.PathLike[str] \| None=None) -> bool` | `(path: str \| os.PathLike[str] \| None=None, load_defaults: bool=True) -> bool` |
| modified | `flask.helpers.stream_with_context` | `(generator_or_function: t.Iterator[t.AnyStr] \| t.Callable[..., t.Iterator[t.AnyStr]]) -> t.Iterator[t.AnyStr]` | `(generator_or_function: t.Iterator[t.AnyStr] \| t.Callable[..., t.Iterator[t.AnyStr]]) -> t.Iterator[t.AnyStr] \| t.Callable[[t.Iterator[t.AnyStr]], t.Iterator[t.AnyStr]]` |
| added | `flask.sessions.SessionInterface.get_cookie_partitioned` | `null` | `(self, app: Flask) -> bool` |
| added | `flask.wrappers.Request.max_content_length.setter` | `null` | `(self, value: int \| None) -> None` |
| added | `flask.wrappers.Request.max_form_memory_size` | `null` | `(self) -> int \| None` |
| added | `flask.wrappers.Request.max_form_memory_size.setter` | `null` | `(self, value: int \| None) -> None` |
| added | `flask.wrappers.Request.max_form_parts` | `null` | `(self) -> int \| None` |
| added | `flask.wrappers.Request.max_form_parts.setter` | `null` | `(self, value: int \| None) -> None` |

（表中签名的 `\|` 是 Markdown 表格转义写法，实际字符串里是类型注解的竖线 `|`。）

#### 5.4.1 用一对签名解释变更：`Flask.open_resource`

```text
before  (self, resource: str, mode: str='rb') -> t.IO[t.AnyStr]
after   (self, resource: str, mode: str='rb', encoding: str | None=None) -> t.IO[t.AnyStr]
```

- `self`、`resource`、`mode` 三个参数及默认值、返回注解逐字未变，新增的是末尾带默认值的 `encoding: str | None=None` —— 这是一个**向后兼容的扩展**：旧的 `open_resource("x.txt")`、`open_resource("x.txt", "r")` 调用仍然成立，只是多了按文本编码打开文件的能力。上游 `src/flask/app.py` 的 diff 也印证了参数与 docstring 中 “Added the ``encoding`` parameter.” 的说明。
- 正因如此，本文把它记为 `modified` 而**不称为破坏性变更**。本模块只客观报告“签名文本变了”，是否破坏调用兼容需要结合参数位置、是否有默认值、是新增还是删除来判断：例如 `removed`（如合成样例里的 `App.old`）才更可能破坏已有调用；仅修改返回注解或把同步改成异步，对调用方的影响也要具体分析。
- 同样的规则解释了 `Blueprint.open_resource`（新增 `encoding: str | None='utf-8'`）与 `Flask.open_instance_resource`（也是 `encoding`，默认 `'utf-8'`）。

#### 5.4.2 抽查 `Request.max_content_length.setter`

3.0.3 的 `src/flask/wrappers.py` 里 `Request.max_content_length` 只有一个 `@property` 读取器：

```python
@property
def max_content_length(self) -> int | None:  # type: ignore[override]
    """Read-only view of the ``MAX_CONTENT_LENGTH`` config key."""
```

3.1.0 在保留 getter 的同时新增了 `@max_content_length.setter` 与对应的 `value` 参数。本模块的输出里：

- `flask.wrappers.Request.max_content_length`（getter）**没有出现在 `changes` 中**，说明前后签名一致，未被 setter 覆盖；
- 只有 `flask.wrappers.Request.max_content_length.setter` 一条 `added`，`after` 为 `(self, value: int | None) -> None`。

这正是约定要求“getter 与同名 setter/deleter 不能互相覆盖”的验收点；同理，3.1.0 新增的 `max_form_memory_size`、`max_form_parts` 两个属性各自贡献一条 `added`（getter 用原名）和一条 `added`（`.setter`）。

## 6. 局限与边界

1. **只看静态签名文本。** 参数名、默认值、注解写法（`int | None` 与 `Optional[int]`、引号注解与真实注解）变化都会判为 `modified`，即使运行时等价；反过来，函数体逻辑变化、装饰器改变运行时行为（如改变可调用方式）不会被本模块发现。签名变化不等于破坏性变更，需要人工判断。
2. **重载只取实现。** `@overload` / `@t.overload` 桩函数被忽略。如 `stream_with_context` 在 3.1.0 新增了两个重载声明，本模块只报告真实实现返回注解的变化；若某版本只改重载桩而不改实现，则不会记录。
3. **动态注入看不到。** 运行时通过 `setattr`、元类、`__getattr__`、装饰器工厂挂到类或模块上的属性/方法，以及 `functools.partial` 生成的调用签名、`exec`/`eval` 动态生成的代码，静态 AST 无法识别，不会进入结果。
4. **继承与重导出不追踪。** 继承所得的方法、`from .x import y` 重导出的名字、`__all__` 声明都不产生符号；因此“子类继承了某个方法”或“包顶层导出某函数”的变化要靠所属模块自己的定义体现。子类覆盖父类同名方法只按子类自身定义比较，不判断是否符合父类接口。
5. **只比较两端快照。** 中途新增又删除、或先改后改回的符号不会出现在 `changes` 中；这符合研究边界，也意味着它不能替代 Git 历史统计。
6. **语法与范围限制。** 仅解析 `src/flask/` 下的 `.py`；非 Python 文件、`TYPE_CHECKING` 块内或 `if` 分支内定义的名字不纳入（按约定只取模块顶层语句与类体直接成员）。遇到当前 Python 版本无法解析的新语法会进入 `skipped`，本次实测两侧 `skipped` 均为空。
7. **格式来自 `ast.unparse`。** 如 `mode: str='rb'` 默认值两侧不空格、字符串注解保留单引号，属于工具输出的规范化形式，不是上游源码排版；用于报告时按原样引用即可。

## 7. 待联调事项

- 与 A 的 `cli.py`：`analyze()` 失败抛 `ApiError`（含 `base`/`head` 快照定位信息），由 CLI 决定退出码与 stderr 文案；成功时只写 `api.json`，不创建其他目录。
- 与 E 的 `report.py`：消费 `changes` 的 `name/kind/change` 四键结构与 `skipped` 的 `path/side/reason`；空 `changes`、空 `skipped`、`before/after` 为 `null` 的情况都已在输出中出现过（见 5.1 与 5.4），可直接渲染。
- 与 B 的 `history.py`：本模块不依赖 `manifest.json`/`commits.json`，只要求 `snapshots/{base,head}/src/flask/` 目录就位；B 导出的相对路径与 `src/flask/**/*.py` 结构一致即可对接。
- 与 D 的 `metrics.py` 无直接数据依赖。`test_demo_command` 待 A、D、E 合入后应自动从 `skipped` 转为执行并通过。
