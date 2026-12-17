"""Markdown + JSON report rendering. Deterministic facts and AI opinions stay visibly separated."""

from __future__ import annotations

import json

from .diff import rule_risk_floor
from .grounding import max_risk, risk_rank

KIND_LABELS = {
    "component_added": "新增器件",
    "component_removed": "移除器件",
    "param_changed": "参数/属性变更",
    "footprint_changed": "封装变更",
    "part_changed": "料号/供应商变更",
    "attribute_changed": "属性变更",
    "bom_inclusion_changed": "BOM 收录变化",
    "pin_rewired": "引脚网络变更",
    "pin_added": "引脚新增",
    "pin_removed": "引脚移除",
    "net_merged": "网络合并",
    "net_split": "网络拆分",
    "net_renamed": "网络仅重命名",
    "drc_new": "新增 DRC 问题",
    "drc_resolved": "消除 DRC 问题",
}
_HINT_LABELS = {"high": "高", "attention": "关注", "info": "提示"}
_RISK_LABELS = {"high": "高", "medium": "中", "low": "低", "none": "无"}
_AI_SEV = {"high": "高", "medium": "中", "low": "低", "info": "提示"}


def _cell(v, limit: int = 240) -> str:
    if v is None:
        text = ""
    elif isinstance(v, (dict, list)):
        text = json.dumps(v, ensure_ascii=False)
    else:
        text = str(v)
    text = text.replace("\r", " ").replace("\n", " ").replace("|", "\\|").strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


def default_regression_checks(facts: list[dict]) -> list[str]:
    kinds = {f.get("kind") for f in facts}
    checks: list[str] = []
    if kinds & {"pin_rewired", "net_merged", "net_split", "pin_added", "pin_removed", "component_added", "component_removed"}:
        checks.append("对照受影响网络复核引脚连接，重跑原理图 ERC/DRC，并确认 PCB 网表已同步、无新增 DRC。")
    if "drc_new" in kinds:
        checks.append("逐条定位新增 DRC 报告，确认是修复后再验证，还是误报/需豁免。")
    if kinds & {"param_changed", "part_changed"}:
        checks.append("按变更参数重新核算相关电路（如分压、限流、滤波、偏置），必要时实测关键节点并重新生成 BOM。")
    if "footprint_changed" in kinds:
        checks.append("核对新封装的焊盘、极性与装配，重新导入 PCB 变更并检查 DRC。")
    if "component_removed" in kinds or "bom_inclusion_changed" in kinds:
        checks.append("确认移除/不贴器件后原功能（去耦、上拉、保护、端接等）是否仍满足要求，BOM 与贴片文件保持一致。")
    if "net_renamed" in kinds or not checks:
        checks.append("若仅有重命名/无电气变化，仍需常规回归 DRC；涉及外部测试脚本或约束的网表名时同步更新引用。")
    return checks


def default_summary(facts: list[dict], rule_risk: str) -> str:
    if not facts:
        return "未发现网表、BOM 或 DRC 的确定性电气变更。"
    if all(f.get("kind") == "net_renamed" or not f.get("electrical", True) for f in facts):
        return "仅发现无电气影响的变更（网络重命名/信息性变化），引脚归属与器件未变。"
    from collections import Counter
    c = Counter(f.get("kind") for f in facts)
    parts = [f"{KIND_LABELS.get(k, k)} {v} 条" for k, v in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))]
    return f"确定性差异引擎共发现 {len(facts)} 条变更（{'，'.join(parts)}）。规则提示最高等级：{_RISK_LABELS.get(rule_risk, rule_risk)}。"


def build_review_document(*, base: dict, head: dict, facts: list[dict], notes: str,
                          mode: str, ai: dict, created_at: str, base_ref: str = "", head_ref: str = "",
                          tool_version: str = "0.1.0") -> dict:
    rule_risk = rule_risk_floor(facts)
    ai = dict(ai or {"status": "offline"})
    status = ai.get("status", "offline")
    if status == "ok":
        overall = max_risk(rule_risk, ai.get("overall_risk") or "none", ai.get("ai_overall_risk") or "none")
    else:
        overall = rule_risk
    ai["overall_risk"] = overall
    counts = {"high": 0, "attention": 0, "info": 0}
    for f in facts:
        counts[f.get("severity_hint")] = counts.get(f.get("severity_hint"), 0) + 1
    return {
        "tool": {"name": "RevCheck", "version": tool_version},
        "created_at": created_at,
        "mode": mode,
        "notes": notes or "",
        "base": {"project": base.get("project", ""), "ref": base_ref, "backend": base.get("backend", {}),
                 "generated_at": base.get("generated_at", "")},
        "head": {"project": head.get("project", ""), "ref": head_ref, "backend": head.get("backend", {}),
                 "generated_at": head.get("generated_at", "")},
        "rule_risk": rule_risk,
        "overall_risk": overall,
        "counts": {"facts": len(facts), **counts},
        "facts": facts,
        "ai": ai,
    }


def render_markdown(review: dict) -> str:
    base, head = review["base"], review["head"]
    facts = review.get("facts", [])
    ai = review.get("ai", {})
    status = ai.get("status", "offline")
    rule_risk = review.get("rule_risk", rule_risk_floor(facts))
    overall = review.get("overall_risk", rule_risk)
    lines: list[str] = []
    lines.append("# RevCheck 改版审阅报告")
    lines.append("")
    lines.append("| 项目 | 内容 |")
    lines.append("| --- | --- |")
    b_label = f"{base.get('project', '')}" + (f" @ `{base.get('ref')}`" if base.get("ref") else "")
    h_label = f"{head.get('project', '')}" + (f" @ `{head.get('ref')}`" if head.get("ref") else "")
    lines.append(f"| 基线 → 改版 | {_cell(b_label)} → {_cell(h_label)} |")
    lines.append(f"| 审阅时间 | {_cell(review.get('created_at', ''))} |")
    if status == "ok":
        model_label = f"{ai.get('provider', '')} / {ai.get('model', '')}".strip(" /")
        lines.append(f"| 大模型 | {_cell(model_label)} |")
    else:
        lines.append(f"| 大模型 | 未调用（{_cell(status)}） |")
    backend = head.get("backend") or base.get("backend") or {}
    if backend:
        src = f"{backend.get('name', '')} {backend.get('cli_version', '')}".strip()
        src += f"；DRC：{'已包含' if backend.get('include_drc') else '未提取'}"
        lines.append(f"| 快照来源 | {_cell(src)} |")
    lines.append(f"| 最终风险等级（规则下限 + AI） | **{_RISK_LABELS.get(overall, overall)}**（规则提示：{_RISK_LABELS.get(rule_risk, rule_risk)}） |")
    lines.append(f"| 确定性变更事实 | {len(facts)} 条（高 {review.get('counts', {}).get('high', 0)} / 关注 {review.get('counts', {}).get('attention', 0)} / 提示 {review.get('counts', {}).get('info', 0)}） |")
    lines.append("")
    if review.get("notes"):
        lines.append(f"> 工程师改版说明：{_cell(review['notes'], 600)}")
        lines.append("")

    lines.append("## 1. 结论摘要")
    lines.append("")
    if status == "ok":
        if ai.get("summary"):
            lines.append(ai["summary"].strip())
        else:
            lines.append(default_summary(facts, rule_risk))
        lines.append("")
        lines.append(f"- 规则提示等级：**{_RISK_LABELS.get(rule_risk, rule_risk)}**；AI 评估等级：{_RISK_LABELS.get(ai.get('ai_overall_risk') or 'none', ai.get('ai_overall_risk') or 'none')}；最终取较高者。")
        lines.append("- 下面的“变更事实”来自确定性引擎；AI 的推断均单列并附证据编号。AI 审阅不替代 DRC、仿真与人工签核。")
    elif status == "offline":
        lines.append(default_summary(facts, rule_risk))
        lines.append("")
        lines.append("- 当前为离线/确定性模式：未调用大模型，仅输出可由工程文件复核的事实与通用回归清单。")
    elif status in ("skipped", "skipped_no_facts", "skipped_info_only"):
        lines.append(default_summary(facts, rule_risk))
        lines.append("")
        lines.append("- 本次没有需要大模型介入的实质性电气变更，因此未调用模型（节省 token，也避免对无风险改动过度解读）。")
    else:
        lines.append(default_summary(facts, rule_risk))
        lines.append("")
        lines.append(f"- ⚠️ 大模型审阅不可用或输出异常，已降级为确定性报告：{_cell(ai.get('error', '未知错误'), 400)}")
        lines.append("- 请修复配置/网络后重跑以获取 AI 影响分析；确定性事实不受影响。")
    lines.append("")

    lines.append(f"## 2. 确定性变更事实（{len(facts)} 条）")
    lines.append("")
    if not facts:
        lines.append("未发现网表、BOM 或 DRC 的确定性变更（以快照提取范围为准，见第 7 节）。")
    else:
        lines.append("| 证据 | 类型 | 规则提示 | 事实（可逐项对照工程文件） |")
        lines.append("| --- | --- | --- | --- |")
        for f in facts:
            lines.append(
                f"| {_cell(f.get('id'))} | {_cell(KIND_LABELS.get(f.get('kind'), f.get('kind')))} | "
                f"{_cell(_HINT_LABELS.get(f.get('severity_hint'), f.get('severity_hint')))} | {_cell(f.get('summary'), 420)} |"
            )
        if any(f.get("kind") == "net_renamed" for f in facts):
            lines.append("")
            lines.append("注：`net_renamed` 表示网络只改了名字、引脚归属未变，未计为电气变更。")
    lines.append("")

    lines.append("## 3. AI 审阅意见（每条结论必须引用上方证据）")
    lines.append("")
    if status == "ok":
        findings = ai.get("findings") or []
        if not findings:
            lines.append("模型没有给出具有充分证据的 findings。")
        for i, f in enumerate(findings, 1):
            sev = _AI_SEV.get(f.get("severity"), f.get("severity"))
            lines.append(f"### 3.{i} [{sev}] {f.get('title', '')}")
            lines.append("")
            lines.append(f"- 证据：{', '.join(f.get('evidence_ids') or [])}")
            lines.append(f"- 性质：{'事实陈述' if f.get('basis') == 'fact' else '工程推断（需结合设计意图/人工确认）'}")
            if f.get("impact"):
                lines.append(f"- 影响：{f.get('impact')}")
            if f.get("action"):
                lines.append(f"- 建议：{f.get('action')}")
            lines.append("")
    elif status == "offline":
        lines.append("未调用大模型。可使用真实模型重新运行（去掉 `--offline` 并配置 `.env`），在事实表之上生成影响分析与回归清单。")
        lines.append("")
    elif status in ("skipped", "skipped_no_facts", "skipped_info_only"):
        lines.append("未调用大模型：本次只有无电气影响的变化或没有差异。")
        lines.append("")
    else:
        lines.append("大模型审阅未完成，本节为空。原因见下方“运行告警”；确定性事实仍然有效，可先用第 2 节做人工复核。")
        lines.append("")

    lines.append("## 4. 证据接地与拦截记录")
    lines.append("")
    if status == "ok":
        lines.append(f"- 接受的 AI 结论：{len(ai.get('findings') or [])} 条；被拦截的结论：{len(ai.get('rejected') or [])} 条。")
        lines.append("- 校验规则：必须引用真实存在的证据编号；结论中出现的位号必须属于所引证据涉及的位号；缺证据、假编号或越界位号的结论会被剔除并记录在下方/JSON。")
        rejected = ai.get("rejected") or []
        if rejected:
            lines.append("")
            lines.append("| 被拦截的结论 | 原因 |")
            lines.append("| --- | --- |")
            for r in rejected:
                lines.append(f"| {_cell(r.get('title', ''), 160)} | {_cell(r.get('reason', ''), 260)} |")
        warnings = ai.get("warnings") or []
        if warnings:
            lines.append("")
            lines.append("校验告警：" + "；".join(_cell(w, 240) for w in warnings))
        lines.append("")
        lines.append("> 说明：这是结构化/实体级校验，不是形式化语义证明；AI 的推断性措辞仍应由工程师结合设计意图判断。")
    elif status == "offline":
        lines.append("- 本次未调用大模型，因此没有 AI 结论需要接地校验。")
    elif status in ("skipped", "skipped_no_facts", "skipped_info_only"):
        lines.append("- 本次未调用大模型（无可审阅的实质性变更）。")
    else:
        lines.append("- 本次未获得可校验的 AI 输出。")
        if ai.get("error"):
            lines.append(f"- 运行告警：{_cell(ai.get('error'), 500)}")
    lines.append("")

    lines.append("## 5. 需要人工确认的问题")
    lines.append("")
    questions = ai.get("open_questions") if status == "ok" else []
    if questions:
        for q in questions:
            lines.append(f"- {q}")
    elif status == "ok":
        lines.append("- 模型未提出额外问题；请结合设计意图审阅上方事实与推断。")
    else:
        lines.append("- 未调用/未获得大模型审阅；请按第 2 节事实逐项确认改版意图。")
    lines.append("")

    lines.append("## 6. 回归验证清单")
    lines.append("")
    checks = list(ai.get("regression_checks") or []) if status == "ok" else []
    if not checks:
        checks = default_regression_checks(facts)
    for c in checks:
        lines.append(f"- [ ] {c}")
    lines.append("")

    lines.append("## 7. 审阅范围与限制")
    lines.append("")
    lines.append("- 快照内容：嘉立创EDA专业版导出的网表（器件、引脚→网络）、BOM（Comment / Value / Footprint / 料号等默认模板字段）以及原理图/PCB DRC 结果（提取时启用 DRC 的前提下）。")
    lines.append("- 不包含：走线、布局坐标、铺铜、层叠/阻抗、载流、热、EMI、可靠性、工艺 DFM 的完整审查；PCB 仅通过 DRC 结果间接反映。")
    lines.append("- 结论性质：RevCheck 是提审前的辅助审阅工具，不是签核工具；规则提示是关注度提示而非最终判定，AI 审阅可能出错，最终由有责任的工程师确认。")
    if backend:
        lines.append(f"- 提取后端：{backend.get('name', '未记录')} {backend.get('cli_version', '')}；只读：在临时副本上打开，不改写原工程。")
    if status == "ok" and ai.get("usage"):
        lines.append(f"- 模型用量记录：{_cell(ai.get('usage'))}。")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"
