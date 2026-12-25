# Flask 3.0.3 至 3.1.0 的演化与测试同改

## 复现实验

本次在 Windows 上使用 Git 2.55.0.windows.5 和 Python 3.10.11 运行完整分析，使用 Python 3.12.14 复跑测试。程序与测试基准版本为 [d6324b5](https://github.com/zlbk-wxy/flask-change-lens/commit/d6324b56bcc01a80458a7e5c64378e6d24de9e03)。命令在项目根目录执行。已有本地 Flask 仓库时可跳过克隆，输出请使用空目录或新路径。

```shell
git clone --no-checkout https://github.com/pallets/flask.git upstream/flask
git -C upstream/flask rev-parse "3.0.3^{commit}" "3.1.0^{commit}"
git -C upstream/flask rev-list --no-merges --count 3.0.3..3.1.0
python -m unittest discover -s tests -v
python -m changelens demo --out build/demo
python -m changelens analyze --repo upstream/flask --base 3.0.3 --head 3.1.0 --out build/flask
```

本次真实运行使用同版本的本地裸仓库。两个版本依次解析到 `c12a5d874c5a014495eb2db8a73f40037bc813ac` 和 `ab8149664182b662453a563161aa89013c806dc9`。分析前后上游 HEAD 保持不变。按[核验方法](validation.md)对照独立导出的输入，93 条非合并提交的 SHA、日期、文件列表和增删计数均一致。两端各 24 份 Python 源文件逐字节吻合。

## 源码热点与测试同改

93 个提交中，8 个同时改了源码和测试，16 个仅涉及二者中的源码，另外 69 个都未涉及。仅改测试的提交为 0。同改率按源码提交计算，结果为 **8/24，即 33.33%**。同一提交中多个源码文件各计一次触达。

| 文件 | 触达次数 | 增删行数 | 同改测试的次数 |
| --- | ---: | ---: | ---: |
| `src/flask/app.py` | 11 | 131 | 7 |
| `src/flask/helpers.py` | 9 | 36 | 1 |
| `src/flask/sessions.py` | 6 | 48 | 3 |
| `src/flask/cli.py` | 2 | 120 | 1 |

前三行为触达次数前三名，最后一行供比较。13 个源码文件共触达 46 次，累计增删 550 行。前三个文件占 26/46 次触达。`cli.py` 只被修改两次，增删量却超过 `helpers.py` 的三倍，说明按次数排行容易漏掉低频的大幅修改。

[引入 Ruff 的提交](https://github.com/pallets/flask/commit/54ff9b297276a3add08c8faf1557b5e359b3ab99) 同时触及 6 个源码和 9 个测试文件。单独排除此提交后再统计，整体同改率变为 7/23（30.43%），`helpers.py` 从 1/9 变为 0/8。主结果保留该提交。这一对照说明指标受工具迁移影响，同改率无法衡量测试覆盖率。

## 接口演化

两端静态接口比较得到 **新增 6 项、移除 0 项、签名变化 5 项**，没有跳过文件。抽查时执行 `git -C upstream/flask diff 3.0.3 3.1.0 -- src/flask/app.py src/flask/wrappers.py`。

- `Flask.open_resource` 增加可选参数 `encoding`。[对应提交](https://github.com/pallets/flask/commit/28d5a4d71824ff5823ae310e3fd014b48b33d583) 还在 `tests/test_helpers.py` 中增加了两种编码的读取测试。
- `Request.max_content_length` 新增 setter，原读取方法签名未变。单独记录属性写入方法可以避免将其误判为读取签名变化。
- `stream_with_context` 的返回注解变化也计入签名修改。单凭静态差异不能判断已有调用是否失效。

## 集成验收

| 场景 | 结果 |
| --- | --- |
| Python 3.10.11 与 3.12.14 | 各 67 项通过，失败、错误和跳过均为 0 |
| 合成样例 | 3 个提交，同改率 50%，接口增删改各 1 项，两份结果与预期 JSON 一致 |
| 临时仓库端到端测试 | 从 Git 标签到 HTML 全程调用真实模块，未提交的改动保留 |
| 上游实测 | 93 个提交，285 条文件记录，含 1 个空提交，HTML 包含全部热点和接口名称 |

首次在 Windows 联调时，含制表和换行的测试文件名触发 WinError 123。修复后使用平台允许的中文文件名执行重命名，并在所有平台单独测试含制表和换行的 Git 原始记录。统计结果的换行统一为 LF。模块文档中的早期测试数量反映各自开发时的分支状态。

本实验只考察上述版本区间。端点比较无法发现中间新增又删除的定义，非合并提交统计也不单列仅在合并时发生的改动。即使测试文件与源码同时变化，还需要查看具体差异才能建立二者之间的关联。
