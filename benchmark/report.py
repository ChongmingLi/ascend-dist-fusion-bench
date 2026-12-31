"""最小报告：结果表 + 不支持/缺测清单 + **强制数据质量清单**。

数据质量清单由程序从记录里**推导**，不是手写（docs/SCENARIO_DESIGN.md §3.4）。
现有项目的 11 条数据质量问题（``A5-calibration-report-20261231/report.md:461-473``）
说明这一节不能省。
"""

from __future__ import annotations

import collections
from pathlib import Path

#: 设计要求的最小独立重复次数（docs/SCENARIO_DESIGN.md §0 约束 3）
MIN_REPEATS = 6


def _fmt(value, digits=3):
    return "—" if value is None else f"{value:.{digits}f}"


def quality_issues(records):
    """从记录推导数据质量问题，返回 ``[(级别, 说明)]``。"""
    issues = []
    total = len(records)
    passed = [r for r in records if r["status"] == "pass"]

    missing = [r for r in records if r["status"] != "pass"]
    if missing:
        by_status = collections.Counter(r["status"] for r in missing)
        issues.append(("WARN",
                       f"缺测 {len(missing)}/{total}：{dict(by_status)}；"
                       f"缺测率 {len(missing) / total:.1%}"))

    thin = [r for r in passed if r["repeats"] < MIN_REPEATS]
    if thin:
        issues.append(("ERROR",
                       f"{len(thin)} 个任务独立重复次数 < {MIN_REPEATS}："
                       f"{[r['task_id'] for r in thin]}"))

    versions = {r["cann_version"] for r in passed if r["cann_version"]}
    if len(versions) > 1:
        issues.append(("ERROR",
                       f"同一报告内 CANN 版本不一致 {sorted(versions)}；"
                       f"跨后端不得给排名"))

    scopes = {r["timing_scope"] for r in passed}
    if len(scopes) > 1:
        issues.append(("INFO",
                       f"报告含多种计时口径 {sorted(scopes)}；"
                       f"它们不可互相横比，只可在同口径内比较"))

    # 同一 (op, 口径) 内 p50 随规模应单调不减；非单调点需复测。
    # **必须按 timing_scope 分组** —— 跨口径比较是设计明令禁止的
    # （docs/SCENARIO_DESIGN.md §3.4）。
    curves = collections.defaultdict(list)
    for r in passed:
        if r["resource_state"] == "S2_steady" and r.get("latency"):
            key = (r["op"], r["timing_scope"])
            curves[key].append((r["size_bytes"], r["latency"]["p50_us"], r["task_id"]))
    for (op, scope), points in curves.items():
        points.sort()
        for (s0, t0, i0), (s1, t1, i1) in zip(points, points[1:]):
            if t1 < t0:
                issues.append(("WARN",
                               f"op={op} scope={scope} 非单调：{i0}({s0}B)={t0:.3f}us > "
                               f"{i1}({s1}B)={t1:.3f}us；该点需复测"))

    scopes = {r.get("gate_scope") for r in records}
    if "degraded" in scopes:
        issues.append(("ERROR",
                       "本报告含 **degraded（降级门控）** 数据：接受了 Health 非 OK "
                       "或占用超阈值的卡。**不得用于标定结论，也不得与 calibration 数据混用**"))

    issues.append(("INFO",
                   "设备快照只说明采样时刻，**无法证明整个计时期间独占设备**；"
                   "残余争用无法排除"))
    issues.append(("INFO",
                   "首发/稳态只报倍数，不报绝对值（现有项目 first/hot 批次 "
                   "p95/p50 ≈ 9.4×）"))
    return issues


def render(config, records):
    """生成 Markdown 报告文本。"""
    lines = [f"# 阶段 1 报告 · {config['run_id']}", "",
             f"- 场景：`{config['scenario']}`",
             f"- 后端：`{records[0]['backend_id'] if records else '—'}`",
             f"- 设备：`{config['devices']}`；候选卡对：`{config.get('device_pairs')}`",
             f"- 任务数：{len(records)}", ""]

    lines += ["## 1. 结果", "",
              "| task_id | 状态 | 状态/口径 | 规模 | p50 us | p95 us | algbw GB/s | 重复 |",
              "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for r in records:
        lat = r.get("latency") or {}
        lines.append(
            f"| `{r['task_id']}` | {r['status']} | {r['resource_state']}/{r['timing_scope']} "
            f"| {r['size_bytes']} | {_fmt(lat.get('p50_us'))} | {_fmt(lat.get('p95_us'))} "
            f"| {_fmt(r.get('algbw_GBps'))} | {r['repeats']} |")

    not_passed = [r for r in records if r["status"] != "pass"]
    lines += ["", "## 2. 未通过 / 不支持 / 缺测", ""]
    if not not_passed:
        lines.append("无。")
    else:
        lines += ["| task_id | 状态 | 原因 |", "| --- | --- | --- |"]
        for r in not_passed:
            detail = str(r['detail']).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| `{r['task_id']}` | {r['status']} | {detail} |")

    lines += ["", "## 3. 数据质量清单（强制）", ""]
    for level, message in quality_issues(records):
        lines.append(f"- **{level}** {message}")

    lines += ["", "## 4. 口径说明", ""]
    seen = {}
    for r in records:
        if r["status"] == "pass":
            seen[r["timing_scope"]] = (r["clock_source"], r["cycles_per_us"],
                                       r["completion_semantics"])
    for scope, (clock, cycles, semantics) in sorted(seen.items()):
        lines += [f"### `{scope}`", "",
                  f"- clock_source：`{clock}`",
                  f"- cycles_per_us：`{cycles}`"
                  + ("（0 表示非设备计数器）" if cycles == 0 else ""),
                  f"- completion_semantics：{semantics}", ""]
    return "\n".join(lines) + "\n"


def write(config, records, results_dir):
    path = Path(results_dir) / "report.md"
    path.write_text(render(config, records), encoding="utf-8")
    return path
