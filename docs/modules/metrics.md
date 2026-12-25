# 源码热点与测试同改统计（D 模块）

> 本文保留模块独立开发时的测试记录。五个模块现已集成，完整结果见[最终验收](../study.md)。

## 需求与设计

模块只读取 `commits.json` 并写出 `metrics.json`，不依赖 Git、网络或其他分析模块。以不同 SHA 为提交单位：完全相同的重复记录去重，内容冲突及同一提交重复路径会报错。源码限定为 `src/flask/` 下的 `.py` 文件，测试限定为 `tests/` 下的 `.py` 文件，路径判断保留目录边界且区分大小写。

`source_commits` 是至少修改一个源码文件的提交数；`cochange_commits` 是其中也修改至少一个测试文件的提交数；`cochange_rate = cochange_commits / source_commits`，分母为零时输出 `null`。每个源码文件的 `touches` 为触达提交数，`churn` 为新增与删除行数之和，`cochanges` 为该文件与任一测试文件同改的提交数。二进制文件触达计数，但 churn 为零。热点依次按 touches 降序、churn 降序、路径升序排列。

## 样例推导

合成样例有三个提交。第一个同时修改 `src/flask/app.py`（新增 3 行、删除 1 行）和测试；第二个只修改该源码文件（新增 2 行）；第三个只修改测试。因此总提交数为 3，源码提交为 2，同改提交为 1，同改率为 `1 / 2 = 0.5`。`app.py` 的触达数为 2、churn 为 `3 + 1 + 2 = 6`、同改数为 1，与 `examples/expected/metrics.json` 一致。该数值是合成样例结果，不是 Flask 上游实测。

同改率描述提交记录中源码与测试的共同变更，不代表测试覆盖率或测试质量。若测试在另一笔提交中补充，同改统计会将其视为未同改，因此提交拆分方式会影响比例。真实实验须在所有模块集成后按 `docs/validation.md` 复跑，并区分实际采集结果与合成样例。

## 实现与复现

实现先校验 JSON 结构、SHA、路径和增删行数，再按 SHA 聚合并对提交级源码/测试状态计数，最后累计热点并确定性排序。二进制两项必须同时为 `null`；整数不接受负数、布尔值或浮点数。

```shell
python -m unittest tests.test_metrics -v
python -m unittest tests.test_contract.ComponentTests.test_metrics -v
python -m unittest discover -s tests -v
```

个人测试覆盖空输入、仅测试、多个源码及测试文件、路径边界、二进制、重复及冲突 SHA、重复路径、非法行数、排序平局和零同改率。合成共享验收直接与预期 JSON 比较。运行结果应以执行环境中的实际测试输出为准，不在此预填未经验证的全仓结果。

## 局限

指标依赖提交边界和 numstat 行数，不能判断代码语义、测试是否真正覆盖源码或修改大小是否合理。文件改名按历史采集器提供的路径分别统计；具体真实数据仍需在采集器与其他模块完成后整体验证。
