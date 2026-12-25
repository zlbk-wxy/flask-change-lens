"""Render a self-contained offline Chinese HTML evolution report."""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any

REQUIRED_FILES = ("manifest.json", "metrics.json", "api.json")
TOP_HOTSPOT_LIMIT = 10

CHANGE_GROUPS: tuple[tuple[str, str, str, str], ...] = (
    ("added", "新增接口", "新增", "badge-added"),
    ("removed", "删除接口", "删除", "badge-removed"),
    ("modified", "修改签名", "修改", "badge-modified"),
)

KIND_LABELS: dict[str, str] = {
    "function": "函数 (function)",
    "method": "方法 (method)",
    "class": "类 (class)",
}

SIDE_LABELS: dict[str, str] = {
    "base": "起点快照 (base)",
    "head": "终点快照 (head)",
}


def _esc(value: str) -> str:
    """HTML-escape untrusted dynamic text including quotes."""
    return html.escape(value, quote=True)


def _is_non_negative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_valid_rate(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and 0.0 <= float(value) <= 1.0


def _require_str(mapping: dict[str, Any], key: str, source: Path) -> str:
    if key not in mapping:
        raise ValueError(f"{source}: missing required field '{key}'")
    value = mapping[key]
    if not isinstance(value, str):
        raise ValueError(f"{source}: field '{key}' must be a string")
    return value


def _require_optional_str(mapping: dict[str, Any], key: str, source: Path) -> str | None:
    if key not in mapping:
        raise ValueError(f"{source}: missing required field '{key}'")
    value = mapping[key]
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{source}: field '{key}' must be a string or null")
    return value


def _require_non_negative_int(mapping: dict[str, Any], key: str, source: Path) -> int:
    if key not in mapping:
        raise ValueError(f"{source}: missing required field '{key}'")
    value = mapping[key]
    if not _is_non_negative_int(value):
        raise ValueError(f"{source}: field '{key}' must be a non-negative integer")
    return int(value)


def _load_json_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Required input file not found: {path}")
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Failed to read {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ValueError(f"Invalid UTF-8 encoding in {path}: {exc}") from exc

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object at top level")
    return data


def _validate_manifest(raw: dict[str, Any], source: Path) -> dict[str, Any]:
    schema_version = _require_non_negative_int(raw, "schema_version", source)
    if "synthetic" not in raw or not isinstance(raw["synthetic"], bool):
        raise ValueError(f"{source}: field 'synthetic' must be a boolean")
    return {
        "schema_version": schema_version,
        "synthetic": raw["synthetic"],
        "base": _require_str(raw, "base", source),
        "head": _require_str(raw, "head", source),
        "base_sha": _require_str(raw, "base_sha", source),
        "head_sha": _require_str(raw, "head_sha", source),
    }


def _validate_metrics(raw: dict[str, Any], source: Path) -> dict[str, Any]:
    total_commits = _require_non_negative_int(raw, "total_commits", source)
    source_commits = _require_non_negative_int(raw, "source_commits", source)
    cochange_commits = _require_non_negative_int(raw, "cochange_commits", source)
    if "cochange_rate" not in raw or not _is_valid_rate(raw["cochange_rate"]):
        raise ValueError(
            f"{source}: field 'cochange_rate' must be null or a finite number in [0, 1]"
        )
    rate = None if raw["cochange_rate"] is None else float(raw["cochange_rate"])

    raw_hotspots = raw.get("hotspots")
    if not isinstance(raw_hotspots, list):
        raise ValueError(f"{source}: field 'hotspots' must be a list")

    hotspots: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_hotspots):
        if not isinstance(item, dict):
            raise ValueError(f"{source}: hotspots[{idx}] must be an object")
        hotspots.append(
            {
                "path": _require_str(item, "path", source),
                "touches": _require_non_negative_int(item, "touches", source),
                "churn": _require_non_negative_int(item, "churn", source),
                "cochanges": _require_non_negative_int(item, "cochanges", source),
            }
        )

    return {
        "total_commits": total_commits,
        "source_commits": source_commits,
        "cochange_commits": cochange_commits,
        "cochange_rate": rate,
        "hotspots": hotspots,
    }


def _validate_api(raw: dict[str, Any], source: Path) -> dict[str, Any]:
    raw_changes = raw.get("changes")
    if not isinstance(raw_changes, list):
        raise ValueError(f"{source}: field 'changes' must be a list")
    raw_skipped = raw.get("skipped")
    if not isinstance(raw_skipped, list):
        raise ValueError(f"{source}: field 'skipped' must be a list")

    changes: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_changes):
        if not isinstance(item, dict):
            raise ValueError(f"{source}: changes[{idx}] must be an object")
        changes.append(
            {
                "name": _require_str(item, "name", source),
                "kind": _require_str(item, "kind", source),
                "change": _require_str(item, "change", source),
                "before": _require_optional_str(item, "before", source),
                "after": _require_optional_str(item, "after", source),
            }
        )

    skipped: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_skipped):
        if not isinstance(item, dict):
            raise ValueError(f"{source}: skipped[{idx}] must be an object")
        skipped.append(
            {
                "path": _require_str(item, "path", source),
                "side": _require_str(item, "side", source),
                "reason": _require_str(item, "reason", source),
            }
        )

    return {"changes": changes, "skipped": skipped}


def _format_percent(rate: float | None) -> str:
    """Format a [0, 1] ratio as a percentage string, distinguishing None from 0."""
    if rate is None:
        return "无数据"
    pct = round(rate * 100.0, 2)
    if pct == 0.0:
        return "0%"
    text = f"{pct:.2f}".rstrip("0").rstrip(".")
    return f"{text}%"


def _safe_ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return min(max(numerator / denominator, 0.0), 1.0)


def _format_signature(sig: str | None) -> str:
    if sig is None:
        return '<span class="sig-missing">无（该版本不存在）</span>'
    if sig == "":
        return '<span class="sig-empty">（空字符串）</span>'
    return f'<code class="sig-code">{_esc(sig)}</code>'


def _render_overview_bars(metrics: dict[str, Any]) -> str:
    total = metrics["total_commits"]
    source = metrics["source_commits"]
    cochange = metrics["cochange_commits"]
    cochange_rate = metrics["cochange_rate"]

    source_ratio = _safe_ratio(source, total)
    source_pct_text = _format_percent(source_ratio)
    cochange_pct_text = _format_percent(cochange_rate)

    source_bar_width = 0.0 if source_ratio is None else round(source_ratio * 100.0, 2)
    cochange_bar_width = 0.0 if cochange_rate is None else round(cochange_rate * 100.0, 2)

    non_source = max(total - source, 0)
    source_only = max(source - cochange, 0)

    source_note = (
        f"涉及源码 {source} 次 / 非源码 {non_source} 次（共 {total} 次，占比 {source_pct_text}）"
        if total > 0
        else "无非合并提交记录（0 / 0，无数据）"
    )
    cochange_note = (
        f"源码与测试同改 {cochange} 次 / 仅改源码未同改测试 {source_only} 次（{cochange} / {source}，{cochange_pct_text}）"
        if cochange_rate is not None
        else f"分子/分母：{cochange} / {source}（分母为 0 或比例缺失，记为无数据）"
    )

    return f"""
    <div class="bar-overview" aria-label="提交规模与同改比例概览图">
      <div class="bar-row">
        <div class="bar-row-head">
          <span class="bar-row-title">1. 源码提交占全部非合并提交比例</span>
          <span class="bar-row-value">{_esc(source_pct_text)}（{source} / {total}）</span>
        </div>
        <svg class="meter-svg" viewBox="0 0 100 10" preserveAspectRatio="none" role="img" aria-label="{_esc(source_note)}">
          <title>{_esc(source_note)}</title>
          <rect x="0" y="0" width="100" height="10" rx="2" fill="#e5e7eb"></rect>
          <rect x="0" y="0" width="{source_bar_width}" height="10" rx="2" fill="#1d4ed8"></rect>
        </svg>
        <p class="bar-row-note">{_esc(source_note)}</p>
      </div>
      <div class="bar-row">
        <div class="bar-row-head">
          <span class="bar-row-title">2. 源码与测试同改比例（同改提交 / 源码提交）</span>
          <span class="bar-row-value">{_esc(cochange_pct_text)}（{cochange} / {source}）</span>
        </div>
        <svg class="meter-svg" viewBox="0 0 100 10" preserveAspectRatio="none" role="img" aria-label="{_esc(cochange_note)}">
          <title>{_esc(cochange_note)}</title>
          <rect x="0" y="0" width="100" height="10" rx="2" fill="#e5e7eb"></rect>
          <rect x="0" y="0" width="{cochange_bar_width}" height="10" rx="2" fill="#0f766e"></rect>
        </svg>
        <p class="bar-row-note">{_esc(cochange_note)}</p>
      </div>
    </div>
    """


def _render_hotspot_rows(
    items: list[dict[str, Any]], max_touches: int, start_rank: int = 1
) -> str:
    rows: list[str] = []
    for offset, item in enumerate(items):
        rank = start_rank + offset
        path = item["path"]
        touches = item["touches"]
        churn = item["churn"]
        cochanges = item["cochanges"]

        bar_pct = round((touches / max_touches) * 100.0, 2) if max_touches > 0 else 0.0
        file_cochange_rate = _safe_ratio(cochanges, touches)
        file_cochange_pct = _format_percent(file_cochange_rate)
        cochange_cell = (
            f"{cochanges} 次（{cochanges}/{touches} · {file_cochange_pct}）"
            if file_cochange_rate is not None
            else f"{cochanges} 次（无数据）"
        )
        bar_label = f"{path}：触达 {touches} 次，增删 {churn} 行，同改 {cochanges} 次"

        rows.append(
            f"""
            <tr>
              <td class="col-rank" data-label="排名">#{rank}</td>
              <td class="col-path" data-label="源文件路径"><code class="path-code">{_esc(path)}</code></td>
              <td class="col-touches" data-label="触达提交数">
                <div class="inline-bar-cell">
                  <svg class="inline-bar-svg" viewBox="0 0 100 10" preserveAspectRatio="none" role="img" aria-label="{_esc(bar_label)}">
                    <title>{_esc(bar_label)}</title>
                    <rect x="0" y="0" width="100" height="10" rx="2" fill="#e2e8f0"></rect>
                    <rect x="0" y="0" width="{bar_pct}" height="10" rx="2" fill="#2563eb"></rect>
                  </svg>
                  <span class="num-strong">{touches} 次</span>
                </div>
              </td>
              <td class="col-num" data-label="增删总行数">{churn} 行</td>
              <td class="col-cochange" data-label="测试同改数">{_esc(cochange_cell)}</td>
            </tr>
            """
        )
    return "\n".join(rows)


def _render_hotspots_section(hotspots: list[dict[str, Any]]) -> str:
    total_files = len(hotspots)
    if total_files == 0:
        return """
        <section id="hotspots" class="panel">
          <div class="section-head">
            <h2>二、源码热点排行（Top 10）</h2>
            <span class="section-meta">触达源码文件：0 个</span>
          </div>
          <p class="empty-state">研究区间内未发现触达 <code>src/flask/**/*.py</code> 的非合并提交，暂无热点文件数据。</p>
        </section>
        """

    top_items = hotspots[:TOP_HOTSPOT_LIMIT]
    rest_items = hotspots[TOP_HOTSPOT_LIMIT:]
    max_touches = max((item["touches"] for item in hotspots), default=0)

    top_rows_html = _render_hotspot_rows(top_items, max_touches=max_touches, start_rank=1)
    rest_html = ""
    if rest_items:
        rest_rows_html = _render_hotspot_rows(
            rest_items, max_touches=max_touches, start_rank=TOP_HOTSPOT_LIMIT + 1
        )
        rest_html = f"""
        <details class="extra-details">
          <summary>展开其余 {len(rest_items)} 个触达源码文件（第 {TOP_HOTSPOT_LIMIT + 1} 至第 {total_files} 名）</summary>
          <div class="table-wrap">
            <table class="data-table hotspot-table">
              <thead>
                <tr>
                  <th scope="col">排名</th>
                  <th scope="col">源文件路径</th>
                  <th scope="col">触达提交数（相对峰值条形图）</th>
                  <th scope="col">增删总行数</th>
                  <th scope="col">测试同改数（分子/分母）</th>
                </tr>
              </thead>
              <tbody>
                {rest_rows_html}
              </tbody>
            </table>
          </div>
        </details>
        """

    subtitle = (
        f"共触达 {total_files} 个源码文件，展示前 {len(top_items)} 名"
        if total_files > TOP_HOTSPOT_LIMIT
        else f"共触达 {total_files} 个源码文件（全部展示）"
    )

    return f"""
    <section id="hotspots" class="panel">
      <div class="section-head">
        <h2>二、源码热点排行（Top 10）</h2>
        <span class="section-meta">{_esc(subtitle)}</span>
      </div>
      <p class="section-desc">
        按触达提交数（<code>touches</code>）降序、增删总行数（<code>churn</code>）降序、相对路径升序排列。
        条形长度按最高触达次数（{max_touches} 次）归一化，并同时给出精确数值。
      </p>
      <div class="table-wrap">
        <table class="data-table hotspot-table">
          <thead>
            <tr>
              <th scope="col">排名</th>
              <th scope="col">源文件路径</th>
              <th scope="col">触达提交数（相对峰值条形图）</th>
              <th scope="col">增删总行数</th>
              <th scope="col">测试同改数（分子/分母）</th>
            </tr>
          </thead>
          <tbody>
            {top_rows_html}
          </tbody>
        </table>
      </div>
      {rest_html}
    </section>
    """


def _render_api_group_table(items: list[dict[str, Any]], label_short: str, badge_cls: str) -> str:
    if not items:
        return f'<p class="empty-state compact">无{_esc(label_short)}类型的公开接口记录（0 项）。</p>'

    rows: list[str] = []
    for item in items:
        kind_text = KIND_LABELS.get(item["kind"], item["kind"])
        rows.append(
            f"""
            <tr>
              <td class="col-symbol" data-label="公开符号">
                <div class="symbol-cell">
                  <span class="badge {badge_cls}">[{_esc(label_short)}]</span>
                  <code class="symbol-code">{_esc(item["name"])}</code>
                </div>
              </td>
              <td class="col-kind" data-label="符号类别">{_esc(kind_text)}</td>
              <td class="col-sig" data-label="起点签名 (before)">{_format_signature(item["before"])}</td>
              <td class="col-sig" data-label="终点签名 (after)">{_format_signature(item["after"])}</td>
            </tr>
            """
        )

    return f"""
    <div class="table-wrap">
      <table class="data-table api-table">
        <thead>
          <tr>
            <th scope="col">公开符号</th>
            <th scope="col">符号类别</th>
            <th scope="col">起点签名 (before)</th>
            <th scope="col">终点签名 (after)</th>
          </tr>
        </thead>
        <tbody>
          {"".join(rows)}
        </tbody>
      </table>
    </div>
    """


def _render_api_section(changes: list[dict[str, Any]]) -> str:
    grouped: dict[str, list[dict[str, Any]]] = {key: [] for key, _, _, _ in CHANGE_GROUPS}
    other_items: list[dict[str, Any]] = []
    for item in changes:
        change_type = item["change"]
        if change_type in grouped:
            grouped[change_type].append(item)
        else:
            other_items.append(item)

    added_count = len(grouped["added"])
    removed_count = len(grouped["removed"])
    modified_count = len(grouped["modified"])
    total_count = len(changes)

    summary_strip = f"""
    <div class="mini-kpi-grid" aria-label="公开接口变化统计">
      <div class="mini-kpi">
        <span class="mini-kpi-label">变化总数</span>
        <strong class="mini-kpi-value">{total_count}</strong>
      </div>
      <div class="mini-kpi mini-kpi-added">
        <span class="mini-kpi-label">[新增] added</span>
        <strong class="mini-kpi-value">{added_count}</strong>
      </div>
      <div class="mini-kpi mini-kpi-removed">
        <span class="mini-kpi-label">[删除] removed</span>
        <strong class="mini-kpi-value">{removed_count}</strong>
      </div>
      <div class="mini-kpi mini-kpi-modified">
        <span class="mini-kpi-label">[修改] modified</span>
        <strong class="mini-kpi-value">{modified_count}</strong>
      </div>
    </div>
    """

    if total_count == 0:
        body_html = (
            '<p class="empty-state">'
            "起点与终点快照之间未检测到静态可见的公开接口变化（新增 0、删除 0、修改 0）。"
            "</p>"
        )
    else:
        details_blocks: list[str] = []
        for change_key, title, short_label, badge_cls in CHANGE_GROUPS:
            group_items = grouped[change_key]
            open_attr = " open" if group_items else ""
            details_blocks.append(
                f"""
                <details class="api-group"{open_attr}>
                  <summary class="api-group-summary">
                    <span class="badge {badge_cls}">[{_esc(short_label)}]</span>
                    <span class="group-title">{_esc(title)}（<code>{_esc(change_key)}</code>）</span>
                    <span class="group-count">{len(group_items)} 项</span>
                  </summary>
                  <div class="api-group-body">
                    {_render_api_group_table(group_items, short_label, badge_cls)}
                  </div>
                </details>
                """
            )
        if other_items:
            details_blocks.append(
                f"""
                <details class="api-group" open>
                  <summary class="api-group-summary">
                    <span class="badge badge-neutral">[其他]</span>
                    <span class="group-title">其他变化类型</span>
                    <span class="group-count">{len(other_items)} 项</span>
                  </summary>
                  <div class="api-group-body">
                    {_render_api_group_table(other_items, "其他", "badge-neutral")}
                  </div>
                </details>
                """
            )
        body_html = "\n".join(details_blocks)

    return f"""
    <section id="api-changes" class="panel">
      <div class="section-head">
        <h2>三、公开接口演化明细</h2>
        <span class="section-meta">共 {total_count} 项差异（新增 {added_count} / 删除 {removed_count} / 修改 {modified_count}）</span>
      </div>
      <p class="section-desc">
        基于 Python <code>ast</code> 对两端 <code>src/flask/**/*.py</code> 快照进行静态解析，展示模块顶层公开函数、公开类及公开类直接定义的公开方法差异。
        点击下方各分类标题可折叠或展开明细。
      </p>
      {summary_strip}
      {body_html}
    </section>
    """


def _render_skipped_section(skipped: list[dict[str, Any]]) -> str:
    count = len(skipped)
    if count == 0:
        return """
        <section id="skipped" class="panel">
          <div class="section-head">
            <h2>四、未解析文件与跳过记录</h2>
            <span class="section-meta">跳过文件：0 项</span>
          </div>
          <p class="empty-state">两端快照中的 Python 源文件均已成功完成 AST 解析，无跳过文件（0 项）。</p>
        </section>
        """

    rows: list[str] = []
    for item in skipped:
        side_text = SIDE_LABELS.get(item["side"], item["side"])
        rows.append(
            f"""
            <tr>
              <td class="col-path" data-label="文件路径"><code class="path-code">{_esc(item["path"])}</code></td>
              <td class="col-side" data-label="快照侧">{_esc(side_text)}</td>
              <td class="col-reason" data-label="未解析原因">{_esc(item["reason"])}</td>
            </tr>
            """
        )

    return f"""
    <section id="skipped" class="panel">
      <div class="section-head">
        <h2>四、未解析文件与跳过记录</h2>
        <span class="section-meta">跳过文件：{count} 项</span>
      </div>
      <p class="section-desc">
        当某侧快照文件存在但无法通过 AST 解析时，该路径会记录在下表，并在起点与终点两侧同时排除，以避免误判为整份文件的新增或删除。
      </p>
      <div class="table-wrap">
        <table class="data-table skipped-table">
          <thead>
            <tr>
              <th scope="col">文件路径</th>
              <th scope="col">快照侧</th>
              <th scope="col">未解析原因</th>
            </tr>
          </thead>
          <tbody>
            {"".join(rows)}
          </tbody>
        </table>
      </div>
    </section>
    """


def _render_methodology_section(synthetic: bool) -> str:
    synthetic_note = (
        "<li><strong>当前数据为合成样例：</strong>本报告由 <code>synthetic=true</code> 的合成样例生成，仅用于验证计算口径与离线排版，不能直接作为上游 Flask 真实演化的结论。</li>"
        if synthetic
        else "<li><strong>真实仓库采集口径：</strong>本报告基于 <code>synthetic=false</code> 的仓库采集结果生成，请结合上游提交哈希、研究区间与复核记录进行解读。</li>"
    )
    return f"""
    <section id="methodology" class="panel">
      <div class="section-head">
        <h2>五、指标定义与研究局限</h2>
        <span class="section-meta">口径说明与解读边界</span>
      </div>
      <div class="method-grid">
        <div class="method-box">
          <h3>指标定义</h3>
          <ul>
            <li><strong>非合并提交总数（total_commits）：</strong>区间 <code>base..head</code>（不含起点、含终点）内去重后的非合并提交数量。</li>
            <li><strong>源码提交数（source_commits）：</strong>改动至少一个 <code>src/flask/**/*.py</code>（大小写敏感）的非合并提交数。</li>
            <li><strong>测试同改提交数（cochange_commits）：</strong>在源码提交中，同时改动至少一个 <code>tests/**/*.py</code> 的提交数。</li>
            <li><strong>源码测试同改率（cochange_rate）：</strong><code>cochange_commits / source_commits</code>；当分母为 0 时原始值为 <code>null</code>，报告明确显示“无数据”而非零值百分比。</li>
            <li><strong>热点指标（touches / churn / cochanges）：</strong>分别表示源码文件被非合并提交触达的次数、增删行之和（二进制文件触达计次但行数贡献为 0），以及该文件与测试文件同改的提交数。</li>
            <li><strong>静态公开接口范围：</strong>仅对比两端快照中非下划线开头的顶层函数、公开类及公开类直接定义的公开方法（含异步与 <code>setter</code>/<code>deleter</code>），忽略 <code>@overload</code>、局部定义、导入别名与继承方法。</li>
          </ul>
        </div>
        <div class="method-box">
          <h3>局限与解读边界</h3>
          <ul>
            <li><strong>同改率不等同于测试覆盖率，亦不构成因果推断：</strong>源码与测试同改率仅描述同一提交内的共现比例，不能衡量语句或分支覆盖率；未同改的提交可能已由既有测试覆盖，或在后续独立提交中补充测试。</li>
            <li><strong>签名变化不必然破坏兼容性：</strong>静态 AST 签名差异无法直接判定运行时破坏性变更（例如新增带默认值的仅限关键字参数通常保持向后兼容），也无法捕获仅改函数体逻辑的行为变化。</li>
            <li><strong>仅比较两端快照：</strong>区间中途新增后又删除的符号不会出现在 <code>base</code> 与 <code>head</code> 的接口差异中。</li>
            <li><strong>Git 历史统计边界：</strong>仅统计非合并提交，且重命名按删除与新增分别计入；若存在未解析的 <code>skipped</code> 文件，对应路径在两侧均被排除。</li>
            {synthetic_note}
          </ul>
        </div>
      </div>
    </section>
    """


def _build_html(
    manifest: dict[str, Any], metrics: dict[str, Any], api: dict[str, Any]
) -> str:
    synthetic = manifest["synthetic"]
    base = manifest["base"]
    head = manifest["head"]
    base_sha = manifest["base_sha"]
    head_sha = manifest["head_sha"]
    schema_version = manifest["schema_version"]

    total_commits = metrics["total_commits"]
    source_commits = metrics["source_commits"]
    cochange_commits = metrics["cochange_commits"]
    cochange_rate = metrics["cochange_rate"]
    cochange_pct = _format_percent(cochange_rate)

    source_share = _format_percent(_safe_ratio(source_commits, total_commits))
    cochange_fraction = (
        f"分子/分母：{cochange_commits} / {source_commits}"
        if cochange_rate is not None
        else f"分子/分母：{cochange_commits} / {source_commits}（无源码提交或比例缺失）"
    )

    if synthetic:
        banner_html = """
        <div class="notice-banner notice-synthetic" role="note">
          <span class="notice-tag">[合成样例]</span>
          <span>当前报告由 <strong>合成样例（synthetic=true）</strong> 数据生成，仅用于离线流程验证与界面展示，不代表真实上游仓库统计结果。</span>
        </div>
        """
        source_badge = '<span class="header-badge badge-synthetic">[合成样例] synthetic=true</span>'
    else:
        banner_html = ""
        source_badge = '<span class="header-badge badge-real">[真实采集] synthetic=false</span>'

    page_title = f"Flask Change Lens 演化分析报告（{base} → {head}）"
    api_total = len(api["changes"])
    skipped_total = len(api["skipped"])

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_esc(page_title)}</title>
  <style>
    :root {{
      --bg: #f8fafc;
      --surface: #ffffff;
      --surface-alt: #f1f5f9;
      --border: #cbd5e1;
      --border-soft: #e2e8f0;
      --text: #0f172a;
      --muted: #475569;
      --primary: #1d4ed8;
      --teal: #0f766e;
      --added-bg: #dcfce7;
      --added-fg: #14532d;
      --removed-bg: #fee2e2;
      --removed-fg: #7f1d1d;
      --modified-bg: #dbeafe;
      --modified-fg: #1e3a8a;
      --warn-bg: #fef3c7;
      --warn-border: #d97706;
      --warn-fg: #78350f;
      --radius: 10px;
      --font-sans: "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
    }}

    * {{
      box-sizing: border-box;
    }}

    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: var(--font-sans);
      font-size: 15px;
      line-height: 1.6;
      -webkit-font-smoothing: antialiased;
    }}

    .page {{
      max-width: 1100px;
      margin: 0 auto;
      padding: 24px 18px 48px;
    }}

    .report-header {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 22px 24px;
      margin-bottom: 18px;
    }}

    .header-top {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px 16px;
      margin-bottom: 12px;
    }}

    h1 {{
      margin: 0;
      font-size: 1.55rem;
      line-height: 1.3;
      letter-spacing: -0.01em;
    }}

    h2 {{
      margin: 0;
      font-size: 1.2rem;
      line-height: 1.35;
    }}

    h3 {{
      margin: 0 0 8px;
      font-size: 1.02rem;
    }}

    .header-badge {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.85rem;
      font-weight: 700;
      border: 1px solid transparent;
      white-space: nowrap;
    }}

    .badge-synthetic {{
      background: var(--warn-bg);
      color: var(--warn-fg);
      border-color: var(--warn-border);
    }}

    .badge-real {{
      background: #e0f2fe;
      color: #0c4a6e;
      border-color: #0284c7;
    }}

    .notice-banner {{
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 8px;
      padding: 12px 14px;
      border-radius: 8px;
      margin: 12px 0 14px;
      font-size: 0.94rem;
    }}

    .notice-synthetic {{
      background: var(--warn-bg);
      color: var(--warn-fg);
      border: 1px solid var(--warn-border);
      border-left-width: 5px;
    }}

    .notice-tag {{
      font-weight: 700;
      white-space: nowrap;
    }}

    .meta-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
      gap: 10px 16px;
      margin: 0;
      padding-top: 10px;
      border-top: 1px solid var(--border-soft);
    }}

    .meta-item {{
      min-width: 0;
    }}

    .meta-item dt {{
      font-size: 0.8rem;
      color: var(--muted);
      margin-bottom: 2px;
    }}

    .meta-item dd {{
      margin: 0;
      font-weight: 600;
      overflow-wrap: anywhere;
      word-break: break-word;
    }}

    code {{
      font-family: var(--font-mono);
      font-size: 0.88em;
      background: var(--surface-alt);
      padding: 1px 5px;
      border-radius: 4px;
      overflow-wrap: anywhere;
      word-break: break-word;
    }}

    .toc-nav {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 18px;
    }}

    .toc-nav a {{
      display: inline-block;
      padding: 6px 12px;
      border-radius: 999px;
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--text);
      text-decoration: none;
      font-size: 0.88rem;
      font-weight: 600;
    }}

    .toc-nav a:hover,
    .toc-nav a:focus {{
      border-color: var(--primary);
      color: var(--primary);
    }}

    .panel {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 20px 22px;
      margin-bottom: 18px;
    }}

    .section-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 6px 16px;
      margin-bottom: 10px;
      padding-bottom: 8px;
      border-bottom: 1px solid var(--border-soft);
    }}

    .section-meta {{
      font-size: 0.86rem;
      color: var(--muted);
      font-weight: 600;
    }}

    .section-desc {{
      margin: 0 0 14px;
      color: var(--muted);
      font-size: 0.92rem;
    }}

    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 200px), 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }}

    .kpi-card {{
      background: var(--bg);
      border: 1px solid var(--border-soft);
      border-radius: 8px;
      padding: 14px 16px;
      min-width: 0;
    }}

    .kpi-card-highlight {{
      border-color: #99f6e4;
      background: #f0fdfa;
    }}

    .kpi-label {{
      display: block;
      font-size: 0.84rem;
      color: var(--muted);
      margin-bottom: 4px;
    }}

    .kpi-value {{
      display: block;
      font-size: 1.65rem;
      line-height: 1.2;
      font-weight: 700;
      color: var(--text);
      overflow-wrap: anywhere;
    }}

    .kpi-sub {{
      display: block;
      margin-top: 6px;
      font-size: 0.82rem;
      color: var(--muted);
      overflow-wrap: anywhere;
    }}

    .bar-overview {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr));
      gap: 14px;
    }}

    .bar-row {{
      background: var(--bg);
      border: 1px solid var(--border-soft);
      border-radius: 8px;
      padding: 12px 14px;
      min-width: 0;
    }}

    .bar-row-head {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 4px 10px;
      font-size: 0.88rem;
      margin-bottom: 6px;
    }}

    .bar-row-title {{
      font-weight: 600;
    }}

    .bar-row-value {{
      font-weight: 700;
      color: var(--text);
    }}

    .meter-svg {{
      display: block;
      width: 100%;
      height: 12px;
    }}

    .bar-row-note {{
      margin: 6px 0 0;
      font-size: 0.82rem;
      color: var(--muted);
    }}

    .table-wrap {{
      width: 100%;
      overflow-x: auto;
    }}

    .data-table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9rem;
    }}

    .data-table th,
    .data-table td {{
      padding: 10px 10px;
      border-bottom: 1px solid var(--border-soft);
      text-align: left;
      vertical-align: top;
    }}

    .data-table thead th {{
      background: var(--surface-alt);
      font-weight: 700;
      color: var(--text);
      white-space: nowrap;
    }}

    .col-rank {{
      width: 58px;
      font-weight: 700;
      color: var(--muted);
      white-space: nowrap;
    }}

    .col-path,
    .col-symbol,
    .col-sig,
    .col-reason {{
      overflow-wrap: anywhere;
      word-break: break-word;
    }}

    .col-touches {{
      min-width: 185px;
    }}

    .col-num,
    .col-side,
    .col-kind {{
      white-space: nowrap;
    }}

    .inline-bar-cell {{
      display: flex;
      align-items: center;
      gap: 8px;
    }}

    .inline-bar-svg {{
      width: 110px;
      min-width: 72px;
      height: 10px;
      flex: 0 0 auto;
    }}

    .num-strong {{
      font-weight: 700;
      white-space: nowrap;
    }}

    .path-code,
    .symbol-code,
    .sig-code {{
      display: inline-block;
      max-width: 100%;
      white-space: pre-wrap;
      overflow-wrap: anywhere;
      word-break: break-word;
    }}

    .sig-missing,
    .sig-empty {{
      color: var(--muted);
      font-style: italic;
      font-size: 0.86rem;
    }}

    .mini-kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 140px), 1fr));
      gap: 10px;
      margin-bottom: 14px;
    }}

    .mini-kpi {{
      border: 1px solid var(--border-soft);
      border-radius: 8px;
      padding: 10px 12px;
      background: var(--bg);
    }}

    .mini-kpi-added {{
      border-color: #86efac;
      background: #f0fdf4;
    }}

    .mini-kpi-removed {{
      border-color: #fca5a5;
      background: #fef2f2;
    }}

    .mini-kpi-modified {{
      border-color: #93c5fd;
      background: #eff6ff;
    }}

    .mini-kpi-label {{
      display: block;
      font-size: 0.8rem;
      color: var(--muted);
    }}

    .mini-kpi-value {{
      display: block;
      font-size: 1.3rem;
      line-height: 1.25;
      margin-top: 2px;
    }}

    .badge {{
      display: inline-block;
      padding: 2px 7px;
      border-radius: 5px;
      font-size: 0.78rem;
      font-weight: 700;
      white-space: nowrap;
      vertical-align: middle;
    }}

    .badge-added {{
      background: var(--added-bg);
      color: var(--added-fg);
    }}

    .badge-removed {{
      background: var(--removed-bg);
      color: var(--removed-fg);
    }}

    .badge-modified {{
      background: var(--modified-bg);
      color: var(--modified-fg);
    }}

    .badge-neutral {{
      background: var(--surface-alt);
      color: var(--text);
    }}

    .symbol-cell {{
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 6px;
    }}

    .api-group,
    .extra-details {{
      border: 1px solid var(--border-soft);
      border-radius: 8px;
      margin-top: 12px;
      background: var(--surface);
    }}

    .api-group-summary,
    .extra-details > summary {{
      cursor: pointer;
      list-style: none;
      padding: 10px 14px;
      background: var(--bg);
      border-radius: 8px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      font-weight: 700;
    }}

    .api-group[open] > .api-group-summary,
    .extra-details[open] > summary {{
      border-bottom: 1px solid var(--border-soft);
      border-bottom-left-radius: 0;
      border-bottom-right-radius: 0;
    }}

    .api-group-summary::before,
    .extra-details > summary::before {{
      content: "▶";
      font-size: 0.72rem;
      color: var(--muted);
    }}

    .api-group[open] > .api-group-summary::before,
    .extra-details[open] > summary::before {{
      content: "▼";
    }}

    .group-count {{
      margin-left: auto;
      font-size: 0.85rem;
      color: var(--muted);
    }}

    .api-group-body {{
      padding: 8px 12px 12px;
    }}

    .empty-state {{
      margin: 0;
      padding: 14px 16px;
      background: var(--bg);
      border: 1px dashed var(--border);
      border-radius: 8px;
      color: var(--muted);
      font-size: 0.92rem;
    }}

    .empty-state.compact {{
      padding: 10px 12px;
    }}

    .method-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr));
      gap: 14px;
    }}

    .method-box {{
      background: var(--bg);
      border: 1px solid var(--border-soft);
      border-radius: 8px;
      padding: 14px 16px;
    }}

    .method-box ul {{
      margin: 0;
      padding-left: 18px;
    }}

    .method-box li {{
      margin-bottom: 6px;
      font-size: 0.9rem;
    }}

    .method-box li:last-child {{
      margin-bottom: 0;
    }}

    .report-footer {{
      text-align: center;
      color: var(--muted);
      font-size: 0.82rem;
      padding-top: 4px;
    }}

    @media (max-width: 680px) {{
      .page {{
        padding: 14px 10px 32px;
      }}

      .report-header,
      .panel {{
        padding: 14px 14px;
      }}

      h1 {{
        font-size: 1.25rem;
      }}

      .meta-grid,
      .kpi-grid,
      .bar-overview,
      .method-grid {{
        grid-template-columns: 1fr;
      }}

      .mini-kpi-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }}

      .data-table thead {{
        display: none;
      }}

      .data-table,
      .data-table tbody,
      .data-table tr,
      .data-table td {{
        display: block;
        width: 100%;
      }}

      .data-table tr {{
        border: 1px solid var(--border-soft);
        border-radius: 8px;
        padding: 8px 10px;
        margin-bottom: 10px;
        background: var(--bg);
      }}

      .data-table td {{
        border-bottom: 1px solid var(--border-soft);
        padding: 6px 0;
        white-space: normal;
      }}

      .data-table td:last-child {{
        border-bottom: none;
      }}

      .data-table td::before {{
        content: attr(data-label);
        display: block;
        font-size: 0.76rem;
        font-weight: 700;
        color: var(--muted);
        margin-bottom: 2px;
      }}

      .col-touches {{
        min-width: 0;
      }}

      .inline-bar-svg {{
        flex: 1 1 auto;
        width: auto;
        max-width: 180px;
      }}
    }}

    @media print {{
      @page {{
        size: A4;
        margin: 14mm;
      }}

      body {{
        background: #ffffff;
        color: #000000;
        font-size: 11pt;
      }}

      .page {{
        max-width: none;
        padding: 0;
      }}

      .toc-nav {{
        display: none;
      }}

      .report-header,
      .panel {{
        padding: 12px 14px;
        margin-bottom: 12px;
      }}

      .report-header,
      .panel,
      .kpi-card,
      .bar-row,
      .mini-kpi,
      .method-box,
      .api-group {{
        background: #ffffff;
        box-shadow: none;
        border-color: #94a3b8;
      }}

      .kpi-grid {{
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 8px;
      }}

      .kpi-card {{
        padding: 10px 10px;
      }}

      .kpi-value {{
        font-size: 1.35rem;
      }}

      .section-head,
      .section-desc,
      .api-group-summary {{
        break-after: avoid;
        page-break-after: avoid;
      }}

      .report-header,
      #overview,
      #skipped,
      #methodology,
      .kpi-card,
      .bar-row,
      .mini-kpi,
      .method-box,
      .notice-banner,
      .empty-state,
      tr {{
        break-inside: avoid;
        page-break-inside: avoid;
      }}

      thead {{
        display: table-header-group;
      }}

      .table-wrap {{
        overflow: visible;
      }}

      .data-table {{
        font-size: 9.5pt;
      }}

      .inline-bar-svg {{
        width: 80px;
      }}

      code {{
        background: #f1f5f9;
        border: 1px solid #e2e8f0;
      }}
    }}
  </style>
</head>
<body>
  <main class="page">
    <header class="report-header">
      <div class="header-top">
        <h1>Flask Change Lens · 代码演化分析报告</h1>
        {source_badge}
      </div>
      {banner_html}
      <dl class="meta-grid">
        <div class="meta-item">
          <dt>研究版本区间（base → head）</dt>
          <dd><code>{_esc(base)}</code> → <code>{_esc(head)}</code></dd>
        </div>
        <div class="meta-item">
          <dt>起点提交 SHA（base_sha）</dt>
          <dd><code>{_esc(base_sha)}</code></dd>
        </div>
        <div class="meta-item">
          <dt>终点提交 SHA（head_sha）</dt>
          <dd><code>{_esc(head_sha)}</code></dd>
        </div>
        <div class="meta-item">
          <dt>数据协议版本（schema_version）</dt>
          <dd>v{schema_version}</dd>
        </div>
      </dl>
    </header>

    <nav class="toc-nav" aria-label="报告章节导航">
      <a href="#overview">一、变更规模与同改概览</a>
      <a href="#hotspots">二、源码热点 Top 10（{len(metrics["hotspots"])}）</a>
      <a href="#api-changes">三、公开接口演化（{api_total}）</a>
      <a href="#skipped">四、未解析文件（{skipped_total}）</a>
      <a href="#methodology">五、指标定义与局限</a>
    </nav>

    <section id="overview" class="panel">
      <div class="section-head">
        <h2>一、变更规模与测试同改概览</h2>
        <span class="section-meta">先看整体规模与同改比例，再定位热点文件与接口变化</span>
      </div>
      <div class="kpi-grid">
        <div class="kpi-card">
          <span class="kpi-label">非合并提交总数</span>
          <strong class="kpi-value">{total_commits}</strong>
          <span class="kpi-sub">区间 <code>{_esc(base)}..{_esc(head)}</code> 去重后提交数</span>
        </div>
        <div class="kpi-card">
          <span class="kpi-label">涉及源码的提交数</span>
          <strong class="kpi-value">{source_commits}</strong>
          <span class="kpi-sub">占全部提交：{source_commits} / {total_commits}（{_esc(source_share)}）</span>
        </div>
        <div class="kpi-card">
          <span class="kpi-label">源码与测试同改提交数</span>
          <strong class="kpi-value">{cochange_commits}</strong>
          <span class="kpi-sub">同时改动 <code>src/flask/**/*.py</code> 与 <code>tests/**/*.py</code></span>
        </div>
        <div class="kpi-card kpi-card-highlight">
          <span class="kpi-label">源码测试同改率</span>
          <strong class="kpi-value">{_esc(cochange_pct)}</strong>
          <span class="kpi-sub">{_esc(cochange_fraction)}</span>
        </div>
      </div>
      {_render_overview_bars(metrics)}
    </section>

    {_render_hotspots_section(metrics["hotspots"])}
    {_render_api_section(api["changes"])}
    {_render_skipped_section(api["skipped"])}
    {_render_methodology_section(synthetic)}

    <footer class="report-footer">
      Flask Change Lens 离线分析报告 · 仅基于同目录 <code>manifest.json</code>、<code>metrics.json</code> 与 <code>api.json</code> 生成，无外部网络依赖，可直接本地阅读或 A4 打印。
    </footer>
  </main>
</body>
</html>
"""


def render(data_dir: Path) -> None:
    """Read manifest.json, metrics.json, and api.json from data_dir and write report.html."""
    target_dir = Path(data_dir)
    if not target_dir.exists():
        raise FileNotFoundError(f"Report data directory does not exist: {target_dir}")
    if not target_dir.is_dir():
        raise NotADirectoryError(f"Report data path is not a directory: {target_dir}")

    manifest_path = target_dir / "manifest.json"
    metrics_path = target_dir / "metrics.json"
    api_path = target_dir / "api.json"

    manifest = _validate_manifest(_load_json_object(manifest_path), manifest_path)
    metrics = _validate_metrics(_load_json_object(metrics_path), metrics_path)
    api = _validate_api(_load_json_object(api_path), api_path)

    rendered_html = _build_html(manifest=manifest, metrics=metrics, api=api)
    out_path = target_dir / "report.html"
    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(rendered_html)
