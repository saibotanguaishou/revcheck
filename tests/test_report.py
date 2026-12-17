from __future__ import annotations

import copy
import json
import unittest

from tests.helpers import base_board
from revcheck.diff import diff_snapshots, number_facts, rule_risk_floor
from revcheck.report import build_review_document, default_regression_checks, default_summary, render_markdown


def sample_case():
    base = base_board()
    head = copy.deepcopy(base)
    head["bom"]["R1"]["Comment"] = "33R"
    head["project"] = "demo-param"
    facts = number_facts(diff_snapshots(base, head))
    return base, head, facts


class ReportTests(unittest.TestCase):
    def test_ai_findings_and_facts_render_separately(self):
        base, head, facts = sample_case()
        ai = {
            "status": "ok", "provider": "demo-vendor", "model": "demo-model", "usage": {"total_tokens": 42},
            "ai_overall_risk": "high", "findings": [{
                "title": "R1 限流电阻降至 33R", "severity": "high", "evidence_ids": ["E001"], "basis": "inference",
                "impact": "LED 电流可能显著增大。", "action": "核对 LED 额定电流并复测。",
            }],
            "rejected": [{"title": "R1 变更导致 D9 过热", "reason": "结论提到了所引证据未涉及的位号：D9"}],
            "open_questions": ["供电电压是多少？"], "regression_checks": ["复测 LED 电流"], "warnings": [],
        }
        review = build_review_document(base=base, head=head, facts=facts, notes="降低灯珠亮度", mode="live", ai=ai,
                                       created_at="2026-12-17 12:00:00 +0800")
        self.assertEqual((review["rule_risk"], review["overall_risk"]), ("medium", "high"))
        md = render_markdown(review)
        self.assertIn("# RevCheck 改版审阅报告", md)
        self.assertIn("R1 的 Comment 从「330R」变为「33R」", md)
        self.assertIn("R1 限流电阻降至 33R", md)
        self.assertIn("工程推断", md)
        self.assertIn("R1 变更导致 D9 过热", md)
        self.assertIn("被拦截的结论", md)
        self.assertIn("复测 LED 电流", md)
        self.assertIn("降低灯珠亮度", md)
        self.assertIn("不是签核工具", md)
        json.dumps(review, ensure_ascii=False)  # must be serialisable

    def test_offline_mode_does_not_call_ai(self):
        base, head, facts = sample_case()
        review = build_review_document(base=base, head=head, facts=facts, notes="", mode="offline",
                                       ai={"status": "offline"}, created_at="t")
        md = render_markdown(review)
        self.assertEqual(review["overall_risk"], "medium")
        self.assertIn("未调用大模型", md)
        self.assertNotIn("AI 审阅意见（每条结论必须引用上方证据）\n\n###", md)
        self.assertIn("按变更参数重新核算相关电路", md)

    def test_degraded_mode_surfaces_error_and_keeps_facts(self):
        base, head, facts = sample_case()
        from revcheck.llm import degraded_result
        review = build_review_document(base=base, head=head, facts=facts, notes="", mode="degraded",
                                       ai=degraded_result("网络错误：connection reset", facts), created_at="t")
        md = render_markdown(review)
        self.assertEqual(review["overall_risk"], "medium")
        self.assertIn("已降级为确定性报告", md)
        self.assertIn("connection reset", md)
        self.assertIn("R1 的 Comment 从「330R」变为「33R」", md)

    def test_no_facts_report(self):
        base = base_board()
        review = build_review_document(base=base, head=copy.deepcopy(base), facts=[], notes="", mode="deterministic",
                                       ai={"status": "skipped_no_facts"}, created_at="t")
        md = render_markdown(review)
        self.assertEqual(review["overall_risk"], "none")
        self.assertIn("未发现网表、BOM 或 DRC 的确定性电气变更", md)
        self.assertIn("没有需要大模型介入的实质性电气变更", md)

    def test_default_regression_checks_cover_fact_kinds(self):
        checks = default_regression_checks([{"kind": "drc_new"}, {"kind": "footprint_changed"}, {"kind": "param_changed"}])
        joined = "\n".join(checks)
        self.assertIn("新增 DRC", joined)
        self.assertIn("封装", joined)
        self.assertIn("重新核算", joined)
        self.assertTrue(default_summary([], "none").startswith("未发现"))

    def test_markdown_table_cells_escape_pipes_and_newlines(self):
        base, head, facts = sample_case()
        facts[0]["summary"] = "a | b\nc"
        review = build_review_document(base=base, head=head, facts=facts, notes="", mode="offline", ai={"status": "offline"}, created_at="t")
        md = render_markdown(review)
        self.assertIn("a \\| b c", md)


if __name__ == "__main__":
    unittest.main()
