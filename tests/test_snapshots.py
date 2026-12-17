from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.helpers import ROOT
from revcheck.snapshots import (
    SNAPSHOT_SCHEMA, SnapshotError, build_snapshot, load_snapshot, parse_bom, parse_netlist,
    snapshot_from_lceda_extraction,
)

NETLIST = json.dumps({
    "version": "2.0.0",
    "projectId": "test",
    "components": {
        "u1": {"props": {"Designator": "R1", "DeviceName": "RES", "Device": "noise-uuid", "Name": "330R",
                         "Add into BOM": "yes", "Convert to PCB": "yes", "PCB Layer": "Default", "Description": ""},
               "pinInfoMap": {"2": {"name": "2", "net": "LED_A"}, "1": {"name": "1", "net": "VCC"}}},
        "u2": {"props": {"Designator": "C1", "DeviceName": "CAP", "Add into BOM": "yes"},
               "pinInfoMap": {"1": {"net": "VCC"}, "2": {"net": "GND"}}},
        "u3": {"props": {"Designator": "U1", "DeviceName": "IC"},
               "pinInfoMap": {"1": {"net": "GND"}, "2": {"net": "NC"}, "3": {"net": None}}},
    },
})
BOM = "\n".join([
    "No.\tQuantity\tComment\tDesignator\tFootprint\tValue\tManufacturer Part\tManufacturer\tSupplier Part\tSupplier",
    "1\t1\t330R\tR1\tR0603\t\t\t\t\t",
    "2\t2\t100nF\tC1, C2\tC0603\t\t\t\t\t",
])


class SnapshotTests(unittest.TestCase):
    def test_build_snapshot_normalises_components_nets_bom(self):
        snap = build_snapshot(NETLIST, BOM, project="unit", backend={"name": "lceda-cli", "cli_version": "4.1.60"})
        self.assertEqual(snap["schema"], SNAPSHOT_SCHEMA)
        self.assertEqual(snap["components"]["R1"]["pins"], {"1": "VCC", "2": "LED_A"})
        self.assertNotIn("Device", snap["components"]["R1"]["props"])
        self.assertEqual(snap["components"]["R1"]["props"]["Name"], "330R")
        self.assertEqual(snap["nets"], {"GND": ["C1.2", "U1.1"], "LED_A": ["R1.2"], "VCC": ["C1.1", "R1.1"]})
        self.assertEqual(set(snap["bom"]), {"R1", "C1", "C2"})
        self.assertEqual(snap["bom"]["C2"]["Comment"], "100nF")
        self.assertEqual(snap["bom"]["C2"]["Footprint"], "C0603")
        self.assertNotIn("Designator", snap["bom"]["C2"])
        self.assertEqual(snap["netlist_version"], "2.0.0")

    def test_parse_bom_handles_comma_separated(self):
        csv_text = 'Designator,Comment,Value,Footprint\n"R1,R2",330R,,R0603\n'
        parsed = parse_bom(csv_text)
        self.assertEqual(set(parsed), {"R1", "R2"})
        self.assertEqual(parsed["R2"]["Comment"], "330R")

    def test_parse_bom_requires_designator(self):
        with self.assertRaises(SnapshotError):
            parse_bom("No.\tQuantity\tComment\n1\t1\tx\n")
        with self.assertRaises(SnapshotError):
            parse_bom("")

    def test_parse_netlist_rejects_bad_json_and_wrong_shape(self):
        with self.assertRaises(SnapshotError):
            parse_netlist("not json")
        with self.assertRaises(SnapshotError):
            parse_netlist('{"version": "2.0.0"}')

    def test_drc_items_are_normalised_and_sorted(self):
        drc = {
            "schematic": [{"source": "schematic", "rule": "R2", "type": "T", "explanation": "b", "obj1": "", "obj2": ""},
                          {"rule": "R1", "type": "T", "explanation": "a", "obj1": "x", "obj2": "y", "extra": "ignored"}],
            "pcb": [{"rule": "Clearance", "type": "Error", "explanation": "too close", "obj1": "track", "obj2": "pad"}],
        }
        snap = build_snapshot(NETLIST, BOM, project="unit", drc_items=drc)
        self.assertEqual([x["rule"] for x in snap["drc"]["schematic"]], ["R1", "R2"])
        self.assertEqual(snap["drc"]["schematic"][0]["source"], "schematic")
        self.assertEqual(snap["drc"]["pcb"][0]["explanation"], "too close")
        self.assertNotIn("extra", snap["drc"]["schematic"][0])

    def test_snapshot_from_extraction_preserves_warnings(self):
        ext = {
            "netlist": NETLIST, "bom": BOM, "project": {"friendlyName": "unit"}, "cli_version": "4.1.60",
            "include_drc": False, "drc": {"schematic": [], "pcb": []}, "warnings": ["w"], "drc_warnings": ["d"],
        }
        snap = snapshot_from_lceda_extraction(ext)
        self.assertEqual(snap["backend"]["warnings"], ["w"])
        self.assertEqual(snap["backend"]["drc_warnings"], ["d"])
        self.assertFalse(snap["backend"]["include_drc"])
        self.assertEqual(snap["backend"]["name"], "lceda-cli")

    def test_example_snapshots_are_valid_current_schema(self):
        snaps = ROOT / "examples" / "snapshots"
        base = load_snapshot(snaps / "revcheck-base.json")
        self.assertEqual(base["schema"], SNAPSHOT_SCHEMA)
        self.assertEqual(len(base["components"]), 4)
        self.assertEqual(set(base["nets"]), {"VCC", "GND", "LED_A"})
        self.assertEqual(base["bom"]["R1"]["Comment"], "330R")
        self.assertEqual(base["bom"]["C1"]["Comment"], "100nF")
        self.assertIn("lceda-cli", base["backend"]["name"])
        self.assertTrue(base["backend"]["cli_version"].startswith("4.1."))
        for name in ("param", "decap", "rename"):
            head = load_snapshot(snaps / f"revcheck-{name}.json")
            self.assertEqual(head["schema"], SNAPSHOT_SCHEMA)

    def test_load_snapshot_rejects_wrong_schema_or_missing_parts(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            wrong = Path(td) / "wrong.json"
            wrong.write_text(json.dumps({"schema": "something-else"}), encoding="utf-8")
            with self.assertRaises(SnapshotError):
                load_snapshot(wrong)
            incomplete = Path(td) / "incomplete.json"
            incomplete.write_text(json.dumps({"schema": SNAPSHOT_SCHEMA, "components": {}}), encoding="utf-8")
            with self.assertRaises(SnapshotError):
                load_snapshot(incomplete)


if __name__ == "__main__":
    unittest.main()
