# 模块 E：离线 HTML 可视化报告（`changelens/report.py`）

> 本文保留模块独立开发时的测试记录。五个模块现已集成，完整结果见[最终验收](../study.md)。

## 1. 需求与设计目标

模块 E 负责实现 `changelens.report.render(data_dir: Path) -> None`，读取运行目录中的 `manifest.json`、`metrics.json` 与 `api.json`，在同一目录输出自包含、UTF-8（无 BOM）编码的 `report.html`。核心目标包括：

1. **先宏观、后微观的信息层次**：让读者先把握版本区间、数据来源属性、提交规模与源码/测试同改比例，再定位热点 Top 10 源码文件、公开接口增删改明细和 AST 未解析文件，最后核对指标定义与研究边界。
2. **纯标准库与完全离线**：仅使用 Python 3.10+ 标准库与内联 CSS、原生内联 SVG，不包含 `<script>`、`<link>`、`@import` 或任何 `http://` / `https://` 远端资源，断网双击即可阅读。
3. **语义严谨与边界安全**：显式区分 `synthetic=true`（合成样例）与 `synthetic=false`（真实采集），区分 `cochange_rate` 的 `0` 与 `null`（`null` 显示“无数据”而非 `0%`），所有动态文本按不可信输入做 HTML 转义，图表不单靠颜色传达类别。
4. **多终端可读与 A4 打印友好**：兼容桌面宽屏、窄屏（`<= 680px`）与 A4 纸张打印，长路径、长签名和错误信息均自动折行且不截断。

---

## 2. 方案与设计取舍

| 设计决策 | 采用方案 | 备选方案 | 取舍依据 |
| --- | --- | --- | --- |
| 交互与折叠机制 | 纯 HTML `<details>` / `<summary>` 按变更类型分组折叠，零 JavaScript | 引入内联 JS 实现筛选、排序或弹窗 | 零脚本天然消除客户端执行失败与脚本注入风险，且在禁用 JS、离线归档及打印预览下表现稳定。 |
| 图形展示方式 | 内联原生 `<svg>` 水平比例条与表格嵌入式条形图，同时展示文字与精确数值 | 引入 ECharts / Chart.js 或纯 CSS 背景条 | 外部图表库违背零远端依赖与标准库约束；纯 CSS 背景色在浏览器默认打印设置（不打印背景）下容易消失，而 `<svg><rect fill="...">` 在屏幕与 A4 打印中均清晰可见。 |
| 热点超过 10 项的处理 | 主表固定呈现 Top 10，其余文件收入默认折叠的 `<details>` | 截断丢弃第 11 名之后文件，或全部平铺 | 既突出最高频变动的 10 个核心热点、控制默认阅读与打印长度，又保留完整数据可追溯性。 |
| 窄屏表格排版 | 在 `@media (max-width: 680px)` 下将表格行转换为带 `data-label` 标签的纵向卡片 | 仅依赖横向滚动条 | 窄屏阅读无需左右频繁滑动，长路径和长函数签名可读性更好。 |
| 数据校验策略 | 渲染前集中校验三个 JSON 的存在性、UTF-8 编码、类型与数值范围（显式排除 `bool` 冒充 `int` 及 `NaN`/`Inf`） | 宽松容错、缺字段时用默认值填充 | 符合 `docs/contract.md`“失败时抛出有上下文的异常”的约定，避免上游数据异常被静默掩盖为误导性的 `0` 或空表。 |

---

## 3. 信息层次与输入字段映射

报告自上而下分为页首与五个主体章节，输入 JSON 与页面元素的对应关系如下：

| 报告区域 | 数据来源文件 | 读取字段 | 展示方式与边界规则 |
| --- | --- | --- | --- |
| 页首与数据来源标记 | `manifest.json` | `base`、`head`、`base_sha`、`head_sha`、`synthetic`、`schema_version` | `synthetic=true` 时显示醒目黄色提示条与 `[合成样例] synthetic=true` 徽标；`synthetic=false` 时显示 `[真实采集] synthetic=false` 且不出现“合成样例”字样。 |
| 一、变更规模与测试同改概览 | `metrics.json` | `total_commits`、`source_commits`、`cochange_commits`、`cochange_rate` | 4 张 KPI 卡片 + 2 组内联 SVG 水平比例条；同步展示百分比与分子/分母（`cochange_commits / source_commits`）。`cochange_rate` 为 `null` 时显示“无数据”；为 `0.0` 时显示 `0%`。 |
| 二、源码热点排行（Top 10） | `metrics.json` | `hotspots[].{path, touches, churn, cochanges}` | 保持上游排序，展示前 10 名完整路径、相对峰值 SVG 条形图 + 触达次数、增删行数、测试同改次数及单文件同改占比；超过 10 项时其余部分折叠展示；空列表时显示明确空状态说明。 |
| 三、公开接口演化明细 | `api.json` | `changes[].{name, kind, change, before, after}` | 顶部汇总总数、新增、删除、修改 4 项计数；下方按 `added`、`removed`、`modified` 分为可折叠 `<details>` 组，逐项展示符号全名、类别（函数/方法/类）、`before` 与 `after` 签名；`null` 明确标注为“无（该版本不存在）”。 |
| 四、未解析文件与跳过记录 | `api.json` | `skipped[].{path, side, reason}` | 列出未通过 AST 解析的文件路径、快照侧（`base` / `head`）及错误原因；为空时显示“无跳过文件（0 项）”。 |
| 五、指标定义与研究局限 | 静态口径说明 + `manifest.synthetic` | `synthetic` | 界定所有指标公式与静态 AST 边界，明确声明**同改率不等于测试覆盖率、不推断因果关系、签名变化不必然破坏兼容性、仅比较两端快照**。 |

---

## 4. 核心实现说明

核心实现位于 `changelens/report.py`，职责拆分为四层：

1. **输入读取与模式校验**（`_load_json_object`、`_validate_manifest`、`_validate_metrics`、`_validate_api`）：
   - 仅访问 `data_dir` 下的 `manifest.json`、`metrics.json`、`api.json`，不读取 `commits.json`、源码快照或 `examples/expected/`。
   - 目录缺失抛 `FileNotFoundError`，非目录抛 `NotADirectoryError`，缺失必需 JSON 抛 `FileNotFoundError`，编码/语法/字段类型异常抛带文件路径和字段名的 `ValueError`。
   - 数值校验显式拒绝 `bool`（避免 Python 中 `isinstance(True, int)` 为真）以及非有限浮点数。
2. **格式化与安全转义**（`_esc`、`_format_percent`、`_format_signature`）：
   - 所有来自 JSON 的动态文本均通过 `html.escape(value, quote=True)` 转义（覆盖 `&`、`<`、`>`、`"`、`'`）。
   - `_format_percent(None)` 返回 `"无数据"`；数值按 `[0, 1]` 乘以 100 保留最多两位小数并去除多余尾随零（如 `0.0 -> "0%"`、`0.5 -> "50%"`、`8/24 -> "33.33%"`）。
3. **分节渲染与确定性输出**（`_render_overview_bars`、`_render_hotspots_section`、`_render_api_section`、`_render_skipped_section`、`_render_methodology_section`、`_build_html`）：
   - 输出不包含当前时间或随机 ID，保证相同输入在多次运行下生成字节完全一致的 HTML。
   - 使用 `newline="\n"` 与 `encoding="utf-8"` 写入 `report.html`，不产生 BOM。
4. **响应式与打印样式**：
   - 使用 `overflow-wrap: anywhere` 与 `word-break: break-word` 处理 40 位 SHA、深层路径、超长函数签名和错误堆栈。
   - `@media print` 配置 `@page { size: A4; margin: 14mm; }`，隐藏章节跳转导航栏，通过 `break-after: avoid` 与 `break-inside: avoid` 防止小节标题孤立分页或表格行被拦腰截断。

---

## 5. 打开与打印方法

### 5.1 生成演示报告（基于合成样例）

在仓库根目录执行以下命令，将合成样例与预期 JSON 复制到已忽略的 `build/report-demo` 目录并渲染报告（生成物留在 `build/`，不提交进仓库）：

```shell
python -c "import shutil; from pathlib import Path; from changelens.report import render; out = Path('build/report-demo'); out.mkdir(parents=True, exist_ok=True); shutil.copy2('examples/demo/manifest.json', out / 'manifest.json'); shutil.copy2('examples/expected/api.json', out / 'api.json'); shutil.copy2('examples/expected/metrics.json', out / 'metrics.json'); render(out)"
```

### 5.2 本地离线打开与 A4 打印

1. **离线阅读**：断网环境下直接双击 `build/report-demo/report.html`（或拖入 Chrome / Edge / Firefox 等现代浏览器）即可阅读。点击接口变化分类标题可展开或收起对应明细。
2. **A4 打印 / 导出 PDF**：在浏览器按 `Ctrl+P`（macOS 为 `Cmd+P`），纸张选择 **A4**、纵向，边距选择默认（样式已声明 `@page { size: A4; margin: 14mm; }`），即可直接打印或另存为 PDF。

---

## 6. 复现命令、测试输入与实际结果

### 6.1 测试命令

在仓库根目录（Python 3.11.4，Windows）依次执行：

```shell
python -m unittest tests.test_report -v
python -m unittest tests.test_contract.ComponentTests.test_report -v
python -m unittest discover -s tests -v
```

### 6.2 个人测试覆盖矩阵（`tests/test_report.py`）

| 测试用例 | 输入场景 | 实际验证结果 |
| --- | --- | --- |
| `test_synthetic_flag_true_and_deterministic_utf8_output` | 合成样例（`synthetic=true`、`1/2=50%`、`app.py`、`flask.app.f`） | 通过；生成无 BOM UTF-8 HTML，醒目显示“合成样例”，重复执行输出字节完全一致。 |
| `test_real_flag_false_omits_synthetic_banner` | 模拟真实标志输入（`synthetic=false`、`3.0.3 -> 3.1.0`、`8/24`） | 通过；显示“真实采集”与 `33.33%`（`8 / 24`），不出现“合成样例”。 |
| `test_distinguishes_zero_and_null_cochange_rate` | 两组对照：① `0/0` 且 `cochange_rate=null`；② `0/4` 且 `cochange_rate=0.0` | 通过；`null` 场景正文出现“无数据”与 `0 / 0` 且不出现 `0%`；零值场景出现 `0%` 与 `0 / 4`。 |
| `test_empty_hotspots_changes_and_skipped` | `hotspots=[]`、`changes=[]`、`skipped=[]` | 通过；三处均渲染友好空状态提示，不崩溃。 |
| `test_hotspots_top_ten_and_skipped_table` | 12 个热点文件 + 1 条 `skipped` 语法错误记录 | 通过；主表展示前 10 名，其余 2 项折叠在 `<details>` 中；`skipped` 表格完整显示路径、快照侧和原因。 |
| `test_long_strings_and_responsive_print_styles` | 20 层嵌套长路径、14 参数长签名、长错误文本 | 通过；原文完整保留无截断，样式包含 `overflow-wrap: anywhere`、窄屏媒体查询与 A4 打印规则。 |
| `test_escapes_untrusted_html_and_xss_payloads` | 在版本、SHA、路径、符号名、签名、错误原因中注入 `<script>`、`<img onerror=...>`、`"><svg onload=...>` 与 `& ' "` | 通过；经 `HTMLParser` 解析核验，DOM 中无 `<script>`、`<img>` 标签及任何 `on*` 事件属性，原始载荷全部转义为实体文本。 |
| `test_no_remote_resources_or_external_urls` | 标准输入渲染结果静态扫描 | 通过；不含 `http://`、`https://`、`<script>`、`<link>`、`@import` 与 `url(...)`。 |
| `test_missing_files_and_invalid_inputs_raise_clear_errors` | 目录不存在、路径为文件、分别缺失 3 个 JSON、非法 JSON、布尔冒充整数、越界比例、非布尔 `synthetic` | 通过；均抛出带路径/字段上下文的 `FileNotFoundError`、`NotADirectoryError` 或 `ValueError`。 |

### 6.3 全仓测试与排版核验结果

- **个人单测**（`tests.test_report`）：9 项运行，9 项通过，0 失败。
- **共享验收项**（`tests.test_contract.ComponentTests.test_report`）：1 项运行，1 项通过。
- **整仓测试**（`python -m unittest discover -s tests -v`）：共发现 17 项，**13 项通过**（含 9 项报告单测、1 项 `test_report` 共享验收、3 项样例检查），**4 项跳过**（其余尚未合入的队员模块：`test_api`、`test_metrics`、`test_demo_command`、`test_collect_tagged_history_ignores_worktree`），**0 失败**。
- **离线视觉与打印检查**：已对 `build/report-demo/report.html` 使用本地无头 Microsoft Edge 分别渲染桌面端（`1280px`）、窄屏（`520px`）截图及 A4 PDF 打印输出并人工核对：
  - 桌面端页首、4 列 KPI、SVG 比例条、热点表与可折叠接口表层次清晰。
  - 窄屏模式下自动切换单列与纵向卡片，无横向溢出。
  - A4 打印共 3 页，导航栏自动隐藏，各章标题与内容无孤立分页，SVG 条形图正常着色打印。

> **合成样例与上游实测的区别**：上述 `50%`（`1 / 2`）、`src/flask/app.py`、`flask.app.f` 等数据均来自仓库自带的合成样例（`synthetic=true`），仅用于模块 E 离线开发与验收测试；本模块开发阶段未对真实上游 `pallets/flask` 仓库运行端到端采集，真实 `3.0.3..3.1.0` 数据须待 A、B、C、D 全部合入后由完整流程统一生成并核对（参见 `docs/validation.md`）。

---

## 7. 局限与待联调事项

1. **大数据集下的展示尺度**：当前仅基于合成样例（1 个热点、3 条接口差异）及单元测试自构造的 12 项热点做过验证；若真实仓库存在数百条接口变化，单页 HTML 虽可按类型折叠，但展开打印页数会较多，后续合入后需用真实 `3.0.3..3.1.0` 输出复查版面密度。
2. **仅做字符级展示，不计算词法级签名 Diff**：`before` 与 `after` 签名目前并列完整展示，未做高亮逐字符 diff，以便保持零外部依赖与简洁实现。
3. **待联调项**：待 A（`cli.py`）、B（`history.py`）、C（`api.py`）、D（`metrics.py`）合入 `main` 后，需联调 `python -m changelens demo --out build/demo` 与 `python -m changelens analyze --repo upstream/flask --base 3.0.3 --head 3.1.0 --out build/flask`，核对真实 `synthetic=false` 报告中的热点与接口渲染效果。

## 参考资料

- 仓库接口与验收约定：`docs/contract.md`、`docs/validation.md`、`tests/test_contract.py`
- Python 3.11 标准库文档：`html.escape`、`json`、`pathlib`、`html.parser`、`unittest`
