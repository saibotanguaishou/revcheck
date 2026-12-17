from __future__ import annotations

import unittest

from tests.helpers import ROOT
from revcheck.diff import diff_snapshots, number_facts, rule_risk_floor
from revcheck.snapshots import load_snapshot


class ExampleCaseTests(unittest.TestCase):
    """The three shipped comparison cases, using snapshots extracted by the real LCEDA CLI."""

    @classmethod
    def setUpClass(cls):
        root = ROOT / "examples" / "snapshots"
        cls.base = load_snapshot(root / "revcheck-base.json")
        cls.heads = {name: load_snapshot(root / f"revcheck-{name}.json") for name in ("param", "decap", "rename")}

    def facts(self, name):
        return number_facts(diff_snapshots(self.base, self.heads[name]))

    def test_case_param_value_change(self):
        facts = self.facts("param")
        self.assertEqual([f["kind"] for f in facts], ["param_changed"])
        self.assertEqual(facts[0]["summary"], "R1 的 Comment 从「330R」变为「33R」")
        self.assertEqual(rule_risk_floor(facts), "medium")

    def test_case_decap_removed(self):
        facts = self.facts("decap")
        self.assertEqual([f["kind"] for f in facts], ["component_removed"])
        self.assertEqual(facts[0]["subject"], "C1")
        self.assertIn("100nF", facts[0]["summary"])
        self.assertEqual(rule_risk_floor(facts), "medium")

    def test_case_rename_only_no_electrical_change(self):
        facts = self.facts("rename")
        self.assertEqual([f["kind"] for f in facts], ["net_renamed"])
        self.assertEqual((facts[0]["before"], facts[0]["after"]), ("LED_A", "LED_DRIVE"))
        self.assertFalse(facts[0]["electrical"])
        self.assertEqual(rule_risk_floor(facts), "none")


if __name__ == "__main__":
    unittest.main()
