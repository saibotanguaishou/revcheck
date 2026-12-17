"""Provider-agnostic OpenAI-compatible chat-completions client and review orchestration."""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .diff import rule_risk_floor, screen_for_llm
from .grounding import max_risk, validate_ai_output


class LLMConfigError(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


class _Retryable(LLMError):
    pass


@dataclass(frozen=True)
class LLMConfig:
    api_key: str
    base_url: str
    model: str
    provider: str = "openai-compatible"
    timeout_s: float = 120.0
    temperature: float = 0.1
    response_format: str = ""


def config_from_env(env=None) -> LLMConfig:
    env = os.environ if env is None else env
    api_key = (env.get("REVCHECK_LLM_API_KEY") or "").strip()
    base_url = (env.get("REVCHECK_LLM_BASE_URL") or "").strip()
    model = (env.get("REVCHECK_LLM_MODEL") or "").strip()
    missing = []
    if not api_key:
        missing.append("REVCHECK_LLM_API_KEY")
    if not base_url:
        missing.append("REVCHECK_LLM_BASE_URL")
    if not model:
        missing.append("REVCHECK_LLM_MODEL")
    if missing:
        raise LLMConfigError(
            "未配置大模型：" + "、".join(missing) + " 缺失。请参考 .env.example 创建 .env；"
            "或加 --offline 仅生成确定性审阅报告（不调用大模型）。"
        )
    try:
        timeout_s = float(env.get("REVCHECK_LLM_TIMEOUT") or 120)
        temperature = float(env.get("REVCHECK_LLM_TEMPERATURE") or 0.1)
    except ValueError as e:
        raise LLMConfigError(f"REVCHECK_LLM_TIMEOUT / REVCHECK_LLM_TEMPERATURE 必须是数字：{e}") from e
    return LLMConfig(
        api_key=api_key,
        base_url=base_url,
        model=model,
        provider=(env.get("REVCHECK_LLM_PROVIDER") or "openai-compatible").strip(),
        timeout_s=timeout_s,
        temperature=temperature,
        response_format=(env.get("REVCHECK_LLM_RESPONSE_FORMAT") or "").strip(),
    )


SYSTEM_PROMPT = """你是 RevCheck 的硬件改版审阅员。你会收到两份嘉立创EDA专业版工程快照之间由确定性引擎算出的【变更事实】，以及可选的工程师改版说明。请只基于这些事实做审阅。

必须遵守的规则：
1. 每条 findings 必须给出 evidence_ids，且只能引用输入中真实存在的证据编号（如 E001）。没有对应证据的判断不要写成 finding；可放入 open_questions。
2. findings 的 title/impact/action 中如果出现位号（如 R1、C3），该位号必须属于所引用证据涉及的位号。不得引用证据之外的位号、网络、参数或数值。
3. 区分事实与推断：basis 只能是 "fact"（直接由证据陈述）或 "inference"（基于事实的工程推断）。推断必须使用“可能”“若……则”“需人工确认”等措辞，不得写成已证实的结论。不得虚构数据手册参数、仿真结果、实测结果或未在证据中出现的器件作用。
4. 电气功能只能根据证据中的位号、网络、参数和常见工程常识谨慎推断。信息不足时，把需要确认的问题放入 open_questions，不要猜。
5. severity 取 high / medium / low / info 之一；overall_risk 取 high / medium / low / none 之一。纯重命名（net_renamed）没有电气影响，不应被说成风险；没有实质性变化时如实说明。
6. 只输出一个合法 JSON 对象，不要输出 Markdown 代码块或任何额外文字。使用简体中文。
7. 不要复述全部事实；findings 只写对审阅者有意义的结论，通常 0–8 条。regression_checks 给出改版后应重点复测/核对的具体项目。

JSON 结构：
{
  "overall_risk": "high|medium|low|none",
  "summary": "2-4 句总体判断，说明变更性质与最需要关注的点",
  "findings": [
    {"title": "简短标题", "severity": "high|medium|low|info", "evidence_ids": ["E001"], "basis": "fact|inference", "impact": "可能影响/为什么重要/需要确认的假设", "action": "建议的核对或复测动作"}
  ],
  "open_questions": ["需要工程师确认的问题"],
  "regression_checks": ["改版后的回归验证清单"]
}"""


def _compact_fact(f: dict) -> dict:
    keys = ("id", "kind", "severity_hint", "summary", "subject", "attribute", "before", "after",
            "entities", "nets", "electrical", "details")
    return {k: f[k] for k in keys if k in f and f[k] not in ("", None, [], {})}


def _build_user_message(base: dict, head: dict, facts: list[dict], notes: str) -> str:
    packed, truncated = screen_for_llm(facts, limit=80)
    ctx = {
        "base_project": base.get("project", ""),
        "head_project": head.get("project", ""),
        "change_note": notes.strip(),
        "context": {
            "base": {"components": len(base.get("components", {})), "nets": len(base.get("nets", {})),
                     "bom_rows": len(base.get("bom", {})),
                     "drc_schematic": len((base.get("drc") or {}).get("schematic", [])),
                     "drc_pcb": len((base.get("drc") or {}).get("pcb", []))},
            "head": {"components": len(head.get("components", {})), "nets": len(head.get("nets", {})),
                     "bom_rows": len(head.get("bom", {})),
                     "drc_schematic": len((head.get("drc") or {}).get("schematic", [])),
                     "drc_pcb": len((head.get("drc") or {}).get("pcb", []))},
        },
        "facts_total": len(facts),
        "facts_provided": len(packed),
        "facts_truncated": truncated,
        "facts": [_compact_fact(f) for f in packed],
    }
    msg = (
        "请审阅下面这次硬件改版。所有证据编号都来自确定性差异引擎；"
        "facts 按严重度优先排序，若 facts_truncated 为 true 则只提供了部分事实，"
        "请只审阅已提供的事实，不要假设未提供的变化不存在，也不要假设存在未提供的变化。\n\n"
        + json.dumps(ctx, ensure_ascii=False, indent=1)
        + "\n\n请仅返回符合系统提示结构的 JSON 对象。"
    )
    return msg


def _extract_content(data: dict) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except Exception as e:
        raise LLMError(f"模型响应缺少 choices[0].message.content：{str(e)[:120]}") from e
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        content = "".join(parts)
    if content is None:
        raise LLMError("模型响应 content 为空")
    return str(content)


def _post_once(cfg: LLMConfig, payload: dict) -> tuple[str, str, dict]:
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {cfg.api_key}",
        "User-Agent": "RevCheck/0.1 (+easyeda-eprj3-review)",
    })
    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
    except urllib.error.HTTPError as e:
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            err_body = ""
        msg = f"HTTP {e.code}：{err_body or e.reason}"
        if e.code in (429, 500, 502, 503, 504):
            raise _Retryable(msg) from e
        raise LLMError(msg) from e
    except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
        raise _Retryable(f"网络错误：{e}") from e
    except json.JSONDecodeError as e:
        raise LLMError(f"服务端响应不是 JSON：{e}") from e
    content = _extract_content(data)
    actual_model = str(data.get("model") or cfg.model)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return content, actual_model, usage


def _post_with_retry(cfg: LLMConfig, payload: dict) -> tuple[str, str, dict]:
    last: Exception | None = None
    for attempt in range(2):
        try:
            return _post_once(cfg, payload)
        except _Retryable as e:
            last = e
            if attempt == 0:
                time.sleep(2.0)
                continue
            raise LLMError(str(e)) from e
    raise LLMError(str(last))


def parse_json_loose(text: str):
    """Extract a JSON object from model text (tolerates ```json fences and preamble)."""
    if text is None:
        raise ValueError("空响应")
    s = text.strip().lstrip("\ufeff")
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        return json.loads(s[start:end + 1])
    raise ValueError("未找到合法 JSON 对象")


def run_ai_review(cfg: LLMConfig, base: dict, head: dict, facts: list[dict], notes: str = "") -> dict:
    """Call the configured model, parse and ground the output. Raises LLMError/LLMConfigError."""
    rule_risk = rule_risk_floor(facts)
    known = set(base.get("components", {})) | set(head.get("components", {}))
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_message(base, head, facts, notes)},
    ]
    payload = {"model": cfg.model, "messages": messages, "temperature": cfg.temperature, "stream": False}
    if cfg.response_format:
        payload["response_format"] = {"type": cfg.response_format}
    raw, actual_model, usage = _post_with_retry(cfg, payload)
    try:
        parsed = parse_json_loose(raw)
    except (ValueError, json.JSONDecodeError) as e:
        # One repair round: ask for strict JSON only.
        repair_messages = messages + [
            {"role": "assistant", "content": raw[:7000]},
            {"role": "user", "content": "上一次输出无法解析为 JSON（" + str(e)[:200] + "）。请只返回一个合法 JSON 对象，不要代码块或额外文字，保持原审阅内容但修正格式。"},
        ]
        payload2 = {"model": cfg.model, "messages": repair_messages, "temperature": cfg.temperature, "stream": False}
        raw2, actual_model, usage = _post_with_retry(cfg, payload2)
        try:
            parsed = parse_json_loose(raw2)
        except (ValueError, json.JSONDecodeError) as e2:
            raise LLMError(f"模型两次输出都不是合法 JSON：{str(e2)[:160]}") from e2
    if not isinstance(parsed, dict):
        raise LLMError("模型输出的顶层 JSON 不是对象")
    checked = validate_ai_output(parsed, facts, known)
    accepted = checked.get("findings", [])
    sev_to_risk = {"high": "high", "medium": "medium", "low": "low", "info": "none"}
    accepted_floor = max_risk(*[sev_to_risk.get(f.get("severity"), "none") for f in accepted]) if accepted else "none"
    # An AI headline rating unsupported by any accepted (grounded) finding must not
    # raise the final risk level; rejected findings remain visible in the report.
    ai_overall = checked.get("ai_overall_risk") if accepted else None
    final_risk = max_risk(rule_risk, ai_overall or "none", accepted_floor)
    return {
        "status": "ok",
        "provider": cfg.provider,
        "model_requested": cfg.model,
        "model": actual_model,
        "base_url": cfg.base_url,
        "usage": usage,
        "rule_risk": rule_risk,
        "ai_overall_risk": ai_overall,
        "overall_risk": final_risk,
        "summary": checked.get("summary", ""),
        "findings": accepted,
        "rejected": checked.get("rejected", []),
        "open_questions": checked.get("open_questions", []),
        "regression_checks": checked.get("regression_checks", []),
        "warnings": checked.get("warnings", []),
    }


def degraded_result(error: str, facts: list[dict]) -> dict:
    return {
        "status": "degraded",
        "provider": "",
        "model": "",
        "model_requested": "",
        "usage": {},
        "rule_risk": rule_risk_floor(facts),
        "ai_overall_risk": None,
        "overall_risk": rule_risk_floor(facts),
        "summary": "",
        "findings": [],
        "rejected": [],
        "open_questions": [],
        "regression_checks": [],
        "warnings": [],
        "error": error,
    }
