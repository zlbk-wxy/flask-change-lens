# 如何核对真实实验

## 固定输入

研究对象是 [pallets/flask](https://github.com/pallets/flask)。本项目只读取其历史与源码。请把克隆目录放在已忽略的 `upstream/` 内，不提交上游代码。

| 标签 | 解引用后的提交 |
| --- | --- |
| [3.0.3](https://github.com/pallets/flask/commit/c12a5d874c5a014495eb2db8a73f40037bc813ac) | `c12a5d874c5a014495eb2db8a73f40037bc813ac` |
| [3.1.0](https://github.com/pallets/flask/commit/ab8149664182b662453a563161aa89013c806dc9) | `ab8149664182b662453a563161aa89013c806dc9` |

首次下载执行第一行，已有完整克隆可直接复用。后续 Git 检查与程序运行均可离线完成。

```shell
git clone --no-checkout https://github.com/pallets/flask.git upstream/flask
git -C upstream/flask rev-parse "3.0.3^{commit}" "3.1.0^{commit}"
git -C upstream/flask merge-base --is-ancestor 3.0.3 3.1.0
git -C upstream/flask rev-list --no-merges --count 3.0.3..3.1.0
git -C upstream/flask log --no-merges --no-renames --numstat --format=commit=%H 3.0.3..3.1.0
```

## 独立复核值

以下数值来自建仓时对上游仓库的只读检查。程序完成后请独立复现，任何偏差都应保留并解释。不得在实现中写死这些答案。

| 检查项 | 核对值 |
| --- | ---: |
| 非合并提交 | 93 |
| 每端的 Python 源文件数 | 24 |
| 修改源码的提交 | 24 |
| 同时修改源码和测试的提交 | 8 |
| 同改率 | 8/24 ≈ 33.33% |
| `src/flask/app.py` 触达次数 / 增删行数 | 11 / 131 |
| `src/flask/helpers.py` 触达次数 / 增删行数 | 9 / 36 |
| `src/flask/sessions.py` 触达次数 / 增删行数 | 6 / 48 |

按 [静态接口约定](contract.md) 独立解析时，应重点复核 `Flask.open_resource` 新增的 `encoding` 参数与 `Request.max_content_length` 的 setter。不要将新增的 setter 误判为 getter 签名被替换。可运行以下命令定位上游差异。

```shell
git -C upstream/flask diff 3.0.3 3.1.0 -- src/flask/app.py src/flask/wrappers.py
```

**常见偏差** 按路径限制 `git log` 会触发历史简化，可能漏掉提交。应先取完整范围，再逐个检查文件。不要使用 `--first-parent`。日期使用提交者的 UTC 日期。合成样例的 50% 仅用于离线测试。

最终实验记录要写明本仓库版本、上游 SHA、Python 与 Git 版本、运行命令、实际结果、抽查过程和局限。若出现语法解析失败，请检查 `skipped` 后再解释接口差异。
