from __future__ import annotations

import copy
import unittest

from tests.helpers import base_board, make_snapshot
from revcheck.diff import diff_snapshots, number_facts, rule_risk_floor, screen_for_llm


def kinds(facts):
    return sorted(f["kind"] for f in facts)


class DiffTests(unittest.TestCase):
    def test_identical_snapshots_have_no_facts(self):
        base = base_board()
        self.assertEqual(diff_snapshots(base, copy.deepcopy(base)), [])
        self.assertEqual(rule_risk_floor([]), "none")

    def test_parameter_change_single_fact(self):
        base = base_board()
        head = copy.deepcopy(base)
        head["bom"]["R1"]["Comment"] = "33R"
        facts = number_facts(diff_snapshots(base, head))
        self.assertEqual(len(facts), 1)
        f = facts[0]
        self.assertEqual((f["id"], f["kind"], f["severity_hint"], f["attribute"]), ("E001", "param_changed", "attention", "Comment"))
        self.assertEqual((f["before"], f["after"]), ("330R", "33R"))
        self.assertEqual(f["entities"], ["R1"])
        self.assertIn("LED_A", f["nets"])
        self.assertEqual(rule_risk_floor(facts), "medium")

    def test_removed_component_does_not_report_bom_row_renumbering(self):
        base = base_board()
        head = make_snapshot(
            {"J1": {"1": "VCC", "2": "GND"}, "R1": {"1": "VCC", "2": "LED_A"}, "D1": {"1": "LED_A", "2": "GND"}},
            {
                "J1": {"No.": "1", "Quantity": "1", "Comment": "VCC_IN", "Footprint": "HDR_2P", "Value": "", "Manufacturer Part": ""},
                "D1": {"No.": "2", "Quantity": "1", "Comment": "RED LED", "Footprint": "LED0603", "Value": "", "Manufacturer Part": ""},
                "R1": {"No.": "3", "Quantity": "1", "Comment": "330R", "Footprint": "R0603", "Value": "", "Manufacturer Part": ""},
            },
            project="demo-decap",
        )
        facts = number_facts(diff_snapshots(base, head))
        self.assertEqual(kinds(facts), ["component_removed"])
        self.assertEqual(facts[0]["subject"], "C1")
        self.assertEqual(facts[0]["entities"], ["C1"])
        self.assertEqual(rule_risk_floor(facts), "medium")

    def test_rename_only_has_no_electrical_impact(self):
        base = base_board()
        head = copy.deepcopy(base)
        for comp in head["components"].values():
            for pin, net in list(comp["pins"].items()):
                if net == "LED_A":
                    comp["pins"][pin] = "LED_DRIVE"
        head["nets"] = {"GND": ["C1.2", "D1.2", "J1.2"], "LED_A": [], "LED_DRIVE": ["D1.1", "R1.2"], "VCC": ["C1.1", "J1.1", "R1.1"]}
        head["nets"].pop("LED_A")
        facts = number_facts(diff_snapshots(base, head))
        self.assertEqual(kinds(facts), ["net_renamed"])
        f = facts[0]
        self.assertEqual((f["before"], f["after"]), ("LED_A", "LED_DRIVE"))
        self.assertFalse(f["electrical"])
        self.assertEqual(f["entities"], ["D1", "R1"])
        self.assertEqual(rule_risk_floor(facts), "none")

    def test_rename_plus_new_component_is_still_a_rename(self):
        base = base_board()
        head = copy.deepcopy(base)
        # add decoupling cap C2 on the renamed LED return path; stable pins keep the same signature
        head["components"]["C2"] = {"ref": "C2", "props": {}, "pins": {"1": "LED_DRIVE", "2": "GND"}}
        head["bom"]["C2"] = {"Comment": "100nF", "Footprint": "C0603"}
        head["components"]["D1"]["pins"]["1"] = "LED_DRIVE"
        head["components"]["R1"]["pins"]["2"] = "LED_DRIVE"
        head["nets"] = {"GND": ["C1.2", "C2.2", "D1.2", "J1.2"], "LED_DRIVE": ["C2.1", "D1.1", "R1.2"], "VCC": ["C1.1", "J1.1", "R1.1"]}
        facts = number_facts(diff_snapshots(base, head))
        self.assertEqual(kinds(facts), ["component_added", "net_renamed"])
        self.assertEqual(rule_risk_floor(facts), "none")

    def test_pin_rewire_causing_net_merge_is_high(self):
        base = base_board()
        head = copy.deepcopy(base)
        # R1.2 and D1.1 move from LED_A to GND; D1.2 stays on GND => old LED_A + GND merge into GND.
        head["components"]["R1"]["pins"]["2"] = "GND"
        head["components"]["D1"]["pins"]["1"] = "GND"
        head["nets"] = {"GND": ["C1.2", "D1.1", "D1.2", "J1.2", "R1.2"], "VCC": ["C1.1", "J1.1", "R1.1"]}
        facts = number_facts(diff_snapshots(base, head))
        self.assertEqual(kinds(facts), ["net_merged", "pin_rewired", "pin_rewired"])
        rewired = [f for f in facts if f["kind"] == "pin_rewired"]
        self.assertEqual([(f["subject"], f["attribute"], f["before"], f["after"]) for f in rewired],
                         [("D1", "1", "LED_A", "GND"), ("R1", "2", "LED_A", "GND")])
        merged = [f for f in facts if f["kind"] == "net_merged"][0]
        self.assertEqual(merged["subject"], "GND")
        self.assertEqual(merged["details"]["old_nets"], ["GND", "LED_A"])
        self.assertTrue(all(f["severity_hint"] == "high" for f in facts if f["kind"] != "net_merged"))
        self.assertEqual(rule_risk_floor(facts), "high")

    def test_net_split_detected(self):
        base = make_snapshot({"R1": {"1": "A", "2": "GND"}, "R2": {"1": "A", "2": "GND"}}, project="base")
        head = make_snapshot({"R1": {"1": "X", "2": "GND"}, "R2": {"1": "Y", "2": "GND"}}, project="head")
        facts = number_facts(diff_snapshots(base, head))
        self.assertIn("net_split", kinds(facts))
        split = [f for f in facts if f["kind"] == "net_split"][0]
        self.assertEqual((split["subject"], split["before"]), ("A", "A"))
        self.assertEqual(split["after"], ["X", "Y"])
        self.assertEqual(rule_risk_floor(facts), "high")

    def test_footprint_part_and_attribute_changes(self):
        base = base_board()
        head = copy.deepcopy(base)
        head["bom"]["R1"]["Footprint"] = "R0402"
        head["bom"]["D1"]["Manufacturer Part"] = "KT-0603R"
        head["components"]["R1"]["props"]["Add into BOM"] = "no"
        facts = number_facts(diff_snapshots(base, head))
        by_kind = {f["kind"]: f for f in facts}
        self.assertEqual(kinds(facts), ["bom_inclusion_changed", "footprint_changed", "part_changed"])
        self.assertEqual(by_kind["footprint_changed"]["attribute"], "Footprint")
        self.assertEqual(by_kind["part_changed"]["after"], "KT-0603R")
        self.assertEqual(by_kind["bom_inclusion_changed"]["before"], "yes")

    def test_drc_new_error_is_high_and_resolved_is_info(self):
        base = base_board()
        base["drc"]["pcb"] = [{"source": "pcb", "rule": "Old Rule", "type": "Clearance", "explanation": "old", "obj1": "", "obj2": ""}]
        head = copy.deepcopy(base)
        head["drc"]["pcb"] = [
            {"source": "pcb", "rule": "New Rule", "type": "Clearance", "explanation": "too close", "obj1": "track", "obj2": "pad"},
        ]
        facts = number_facts(diff_snapshots(base, head))
        self.assertEqual(kinds(facts), ["drc_new", "drc_resolved"])
        new = [f for f in facts if f["kind"] == "drc_new"][0]
        old = [f for f in facts if f["kind"] == "drc_resolved"][0]
        self.assertEqual((new["severity_hint"], new["details"]["rule"]), ("high", "New Rule"))
        self.assertIn("too close", new["summary"])
        self.assertEqual((old["severity_hint"], old["details"]["rule"]), ("info", "Old Rule"))
        self.assertEqual(rule_risk_floor(facts), "high")

    def test_import_changes_sync_noise_is_not_treated_as_drc_regression(self):
        sync_item = {"source": "pcb", "rule": "Import Changes", "type": "Netlist Error",
                     "explanation": "PCB and schematic netlist does not match.", "obj1": "Schematic Netlist", "obj2": "PCB Netlist"}
        base = base_board()
        head = base_board()
        base["drc"]["pcb"] = [sync_item]
        self.assertEqual(diff_snapshots(base, head), [])
        self.assertEqual(diff_snapshots(head, base), [])

    def test_screen_for_llm_keeps_high_facts_first(self):
        base = base_board()
        head = copy.deepcopy(base)
        head["bom"]["R1"]["Comment"] = "33R"
        facts = number_facts(diff_snapshots(base, head))
        # pad with info facts and make sure high/attention come first and truncation is flagged
        fake = facts + [{"id": f"E{i:03d}", "kind": "drc_resolved", "severity_hint": "info", "summary": "x"} for i in range(2, 8)]
        packed, truncated = screen_for_llm(fake, limit=3)
        self.assertTrue(truncated)
        self.assertEqual(len(packed), 3)
        self.assertEqual(packed[0]["severity_hint"], "attention")


if __name__ == "__main__":
    unittest.main()
