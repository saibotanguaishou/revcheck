"""Validate and sanitise LLM output against deterministic evidence facts.

Grounding rules enforced here:
  * every finding must cite at least one existing evidence ID (E001...);
  * every designator mentioned in a finding must belong to the cited evidence
    (a finding cannot cite E001 about C1 while talking about R9);
  * rejected findings are kept in the JSON report for transparency, never silently shown
    as accepted conclusions.

This is a structural/entity guard, not a theorem prover: it does not verify every
sentence semantically. The report therefore keeps the deterministic fact table separate
from the AI's opinions.
"""

from __future__ import annotations

import json
import re

ALLOWED_FINDING_SEVERITIES = {"high", "medium", "low", "info"}
ALLOWED_OVERALL = {"high", "medium", "low", "none"}
_SEV_ALIASES = {
    "high": "high", "critical": "high", "高": "high", "严重": "high", "高风险": "high",
    "medium": "medium", "moderate": "medium", "中": "medium", "中等": "medium", "中风险": "medium",
    "low": "low", "minor": "low", "低": "low", "低风险": "low",
    "info": "info", "informational": "info", "none": "info", "提示": "info", "信息": "info",
}
_OVERALL_ALIASES = {
    "high": "high", "critical": "high", "高": "high", "高风险": "high",
    "medium": "medium", "moderate": "medium", "中": "medium", "中风险": "medium",
    "low": "low", "低": "low", "低风险": "low",
    "none": "none", "无": "none", "没有风险": "none", "无风险": "none",
}
_RISK_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}
_DESIGNATOR_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z]{1,4}\d{1,4}[A-Z]?)(?![A-Za-z0-9_])")


def risk_rank(level: str | None) -> int:
    return _RISK_ORDER.get(level or "none", 0)


def max_risk(*levels: str | None) -> str:
    best = "none"
    for lv in levels:
        if risk_rank(lv) > risk_rank(best):
            best = lv
    return best


def _text(v, limit: int = 2000) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        v = str(v)
    v = v.strip()
    return v[:limit]


def _as_list(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, tuple):
        return list(v)
    if v is None or v == "":
        return []
    return [v]


def normalize_finding_severity(v) -> str:
    return _SEV_ALIASES.get(str(v or "").strip().lower(), _SEV_ALIASES.get(str(v or "").strip(), "medium"))


def normalize_overall(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return _OVERALL_ALIASES.get(s.lower()) or _OVERALL_ALIASES.get(s)


def _evidence_entities(fact: dict, known_designators: set[str]) -> set[str]:
    ents = set(fact.get("entities") or [])
    # Some facts (notably DRC messages) do not carry structured designators; let
    # designators that literally occur in that evidence's own text count as grounded.
    blob = json.dumps(fact, ensure_ascii=False)
    for tok in _DESIGNATOR_RE.findall(blob):
        if tok in known_designators:
            ents.add(tok)
    return ents


def validate_ai_output(obj, facts: list[dict], known_designators) -> dict:
    """Return sanitised fields; unsupported findings are listed in `rejected`."""
    known = set(known_designators or [])
    facts_by_id = {f["id"]: f for f in facts}
    if not isinstance(obj, dict):
        return {
            "ai_overall_risk": None, "summary": "", "findings": [], "rejected": [
                {"title": "", "reason": "模型返回的顶层结构不是 JSON 对象"}
            ], "open_questions": [], "regression_checks": [], "warnings": ["模型输出不是 JSON 对象"],
        }
    rejected: list[dict] = []
    accepted: list[dict] = []
    warnings: list[str] = []

    raw_findings = obj.get("findings")
    if not isinstance(raw_findings, list):
        raw_findings = []
        if obj.get("findings") is not None:
            warnings.append("findings 不是数组，已忽略")
    for idx, f in enumerate(raw_findings):
        if not isinstance(f, dict):
            rejected.append({"index": idx, "title": "", "reason": "finding 不是对象"})
            continue
        title = _text(f.get("title"), 200) or "(模型未给出标题)"
        ids_raw = _as_list(f.get("evidence_ids"))
        ids: list[str] = []
        for x in ids_raw:
            x = str(x).strip()
            if x and x not in ids:
                ids.append(x)
        if not ids:
            rejected.append({"index": idx, "title": title, "reason": "未引用任何证据编号"})
            continue
        unknown = [i for i in ids if i not in facts_by_id]
        if unknown:
            rejected.append({"index": idx, "title": title, "reason": "引用了不存在的证据编号：" + ", ".join(unknown[:8])})
            continue
        cited = [facts_by_id[i] for i in ids]
        allowed_refs: set[str] = set()
        for fc in cited:
            allowed_refs |= _evidence_entities(fc, known)
        impact = _text(f.get("impact"), 1500)
        action = _text(f.get("action") or f.get("what_to_check") or f.get("check"), 1000)
        basis = _text(f.get("basis") or f.get("reasoning_type"), 40)
        scan_text = " ".join([title, impact, action, basis])
        mentioned = set(_DESIGNATOR_RE.findall(scan_text))
        suspicious = sorted(t for t in mentioned if t in known and t not in allowed_refs)
        if suspicious:
            rejected.append({
                "index": idx, "title": title, "evidence_ids": ids,
                "reason": "结论提到了所引证据未涉及的位号：" + ", ".join(suspicious),
            })
            continue
        if not impact and not action:
            rejected.append({"index": idx, "title": title, "evidence_ids": ids, "reason": "结论缺少 impact/action"})
            continue
        accepted.append({
            "title": title,
            "severity": normalize_finding_severity(f.get("severity")),
            "evidence_ids": ids,
            "impact": impact,
            "action": action,
            "basis": basis or "inference",
        })
    if len(accepted) > 25:
        warnings.append(f"有效 findings 超过 25 条，仅保留前 25 条（原始 {len(accepted)} 条）")
        accepted = accepted[:25]

    summary = _text(obj.get("summary"), 2500)
    ai_overall_raw = obj.get("overall_risk")
    ai_overall = normalize_overall(ai_overall_raw)
    if ai_overall is None and ai_overall_raw is not None:
        warnings.append(f"无法识别的 overall_risk：{_text(ai_overall_raw, 40)}，已使用规则下限")

    def clean_str_list(v, name: str, limit_n: int = 15) -> list[str]:
        if not isinstance(v, list):
            if v is not None:
                warnings.append(f"{name} 不是数组，已忽略")
            return []
        out = []
        for x in v:
            t = _text(x, 600) if isinstance(x, (str, int, float)) else ""
            if t:
                out.append(t)
        return out[:limit_n]

    return {
        "ai_overall_risk": ai_overall,
        "summary": summary,
        "findings": accepted,
        "rejected": rejected,
        "open_questions": clean_str_list(obj.get("open_questions"), "open_questions"),
        "regression_checks": clean_str_list(obj.get("regression_checks"), "regression_checks"),
        "warnings": warnings,
    }
