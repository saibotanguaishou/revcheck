from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def make_snapshot(components: dict, bom: dict | None = None, drc: dict | None = None,
                  nets: dict | None = None, project: str = "demo") -> dict:
    """Build a minimal snapshot for pure diff tests.

    components: {ref: {pin: net}}  (net values may be None)
    bom: {ref: {field: value}}
    drc: {"schematic": [...], "pcb": [...]}
    """
    comps = {}
    computed: dict[str, list[str]] = {}
    for ref, pins in components.items():
        comps[ref] = {"ref": ref, "props": {"Add into BOM": "yes", "Convert to PCB": "yes", "PCB Layer": "Default"},
                      "pins": dict(pins)}
        for pin, net in pins.items():
            if net:
                computed.setdefault(net, []).append(f"{ref}.{pin}")
    if nets is None:
        nets = {k: sorted(v) for k, v in computed.items()}
    return {
        "schema": "revcheck.snapshot/v1",
        "project": project,
        "backend": {},
        "components": comps,
        "nets": nets,
        "bom": bom or {},
        "drc": drc or {"schematic": [], "pcb": []},
    }


def base_board() -> dict:
    components = {
        "J1": {"1": "VCC", "2": "GND"},
        "R1": {"1": "VCC", "2": "LED_A"},
        "C1": {"1": "VCC", "2": "GND"},
        "D1": {"1": "LED_A", "2": "GND"},
    }
    bom = {
        "J1": {"No.": "1", "Quantity": "1", "Comment": "VCC_IN", "Footprint": "HDR_2P", "Value": "", "Manufacturer Part": ""},
        "R1": {"No.": "2", "Quantity": "1", "Comment": "330R", "Footprint": "R0603", "Value": "", "Manufacturer Part": ""},
        "C1": {"No.": "3", "Quantity": "1", "Comment": "100nF", "Footprint": "C0603", "Value": "", "Manufacturer Part": ""},
        "D1": {"No.": "4", "Quantity": "1", "Comment": "RED LED", "Footprint": "LED0603", "Value": "", "Manufacturer Part": ""},
    }
    return make_snapshot(components, bom, project="demo-base")
