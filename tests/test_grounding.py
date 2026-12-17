from __future__ import annotations

import unittest

from revcheck.grounding import max_risk, normalize_overall, validate_ai_output


def sample_facts():
    return [
        {
            "id": "E001", "kind": "param_changed", "severity_hint": "attention",
            "subject": "R1", "attribute": "Comment", "before": "330R", "after": "33R",
            "summary": "R1 的 Comment 从「330R」变为「33R」", "entities": ["R1"],
            "nets": ["LED_A", "VCC"], "details": {}, "electrical": True,
        },
        {
            "id": "E002", "kind": "component_removed", "severity_hint": "attention",
            "subject": "C1", "attribute": "", "before": {"pins": {"1": "VCC", "2": "GND"}}, "after": None,
            "summary": "移除器件 C1（改版前为 100nF）", "entities": ["C1"],
            "nets": ["GND", "VCC"], "details": {}, "electrical": True,
        },
    ]


class GroundingTests(unittest.TestCase):
    def setUp(self):
        self.facts = sample_facts()
        self.known = {"R1", "C1", "D1", "J1"}

    def test_valid_finding_is_accepted(self):
        out = validate_ai_output({
            "overall_risk": "high",
            "summary": "限流电阻减小 10 倍，需确认 LED 电流。",
            "findings": [{
                "title": "R1 限流电阻 330R→33R",
                "severity": "高",
                "evidence_ids": ["E001"],
                "basis": "inference",
                "impact": "LED 电流可能显著增大，若超过 LED 额定电流可能损坏。",
                "action": "核对 LED 与 IO 的电流上限并实测电流。",
            }],
            "open_questions": ["驱动源是否由 GPIO 直接供电？"],
            "regression_checks": ["复测 R1 两端压降与 LED 电流"],
        }, self.facts, self.known)
        self.assertEqual(out["ai_overall_risk"], "high")
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["rejected"], [])
        f = out["findings"][0]
        self.assertEqual((f["severity"], f["evidence_ids"], f["basis"]), ("high", ["E001"], "inference"))
        self.assertEqual(out["open_questions"], ["驱动源是否由 GPIO 直接供电？"])

    def test_missing_evidence_ids_is_rejected(self):
        out = validate_ai_output({"findings": [{"title": "R1 可能过热", "severity": "high", "impact": "很热", "action": "换大功率"}]}, self.facts, self.known)
        self.assertEqual(out["findings"], [])
        self.assertEqual(len(out["rejected"]), 1)
        self.assertIn("未引用任何证据编号", out["rejected"][0]["reason"])

    def test_unknown_evidence_id_is_rejected(self):
        out = validate_ai_output({"findings": [{"title": "R1 过热", "evidence_ids": ["E001", "E999"], "impact": "x", "action": "y"}]}, self.facts, self.known)
        self.assertEqual(out["findings"], [])
        self.assertIn("E999", out["rejected"][0]["reason"])

    def test_designator_outside_cited_evidence_is_rejected(self):
        # E001 is about R1; mentioning C1 (a known designator not in E001's entities) must be rejected.
        out = validate_ai_output({"findings": [{"title": "C1 被移除", "evidence_ids": ["E001"], "impact": "C1 不再存在", "action": "检查 C1"}]}, self.facts, self.known)
        self.assertEqual(out["findings"], [])
        self.assertIn("C1", out["rejected"][0]["reason"])

    def test_multiple_evidence_ids_allow_union_of_entities(self):
        out = validate_ai_output({"findings": [{"title": "C1 被移除且 R1 变更", "evidence_ids": ["E001", "E002"], "impact": "可能影响滤波与限流", "action": "复核"}]}, self.facts, self.known)
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual(out["rejected"], [])

    def test_finding_without_impact_or_action_is_rejected(self):
        out = validate_ai_output({"findings": [{"title": "R1 变更", "evidence_ids": ["E001"]}]}, self.facts, self.known)
        self.assertEqual(out["findings"], [])
        self.assertIn("缺少", out["rejected"][0]["reason"])

    def test_severity_and_overall_normalisation(self):
        out = validate_ai_output({"overall_risk": "中风险", "findings": []}, self.facts, self.known)
        self.assertEqual(out["ai_overall_risk"], "medium")
        out = validate_ai_output({"overall_risk": "低", "findings": [{"title": "R1 参数变更", "evidence_ids": ["E001"], "severity": "moderate", "impact": "i", "action": "a"}]}, self.facts, self.known)
        self.assertEqual(out["findings"][0]["severity"], "medium")
        self.assertEqual(normalize_overall("none"), "none")
        self.assertIsNone(normalize_overall("不知道"))

    def test_non_object_input_rejected(self):
        out = validate_ai_output(["not", "an", "object"], self.facts, self.known)
        self.assertEqual(out["findings"], [])
        self.assertTrue(out["rejected"])

    def test_max_risk_order(self):
        self.assertEqual(max_risk("low", "high", "medium"), "high")
        self.assertEqual(max_risk("none", "low"), "low")
        self.assertEqual(max_risk(None, "none"), "none")

    def test_unknown_designator_like_token_does_not_false_reject(self):
        # "ABC123" is not a known designator in this project, so it is not treated as an out-of-evidence reference.
        out = validate_ai_output({"findings": [{"title": "C1 移除可能触发 ABC123 告警", "evidence_ids": ["E002"], "impact": "i", "action": "a"}]}, self.facts, self.known)
        self.assertEqual(len(out["findings"]), 1)

    def test_drc_fact_allows_designators_found_in_its_own_text(self):
        drc_fact = {
            "id": "E003", "kind": "drc_new", "severity_hint": "high", "subject": "PCB", "summary": "新增PCB DRC 问题「Clearance」：C1 pad too close to R1 track",
            "entities": [], "nets": [], "details": {}, "electrical": True,
        }
        out = validate_ai_output({"findings": [{"title": "C1 与 R1 间距新增 DRC", "evidence_ids": ["E003"], "impact": "i", "action": "a"}]}, self.facts + [drc_fact], self.known)
        self.assertEqual(len(out["findings"]), 1)


if __name__ == "__main__":
    unittest.main()
