#!/usr/bin/env python3
"""Run the three shipped RevCheck cases against the real LCEDA-extracted snapshots.

No EDA client and no API key are required: this validates the deterministic layer
(snapshot loading, diff engine, expected facts). To run the full review with reports:

    python -m revcheck review --base-snapshot examples/snapshots/revcheck-base.json \
        --head-snapshot examples/snapshots/revcheck-param.json --offline --out examples/reports/case-param

Remove --offline and configure .env to add the LLM review layer.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from revcheck.diff import diff_snapshots, number_facts, rule_risk_floor  # noqa: E402
from revcheck.snapshots import load_snapshot  # noqa: E402

SNAPS = ROOT / "examples" / "snapshots"


def check(name: str, base: dict, head: dict) -> tuple[bool, str]:
    facts = number_facts(diff_snapshots(base, head))
    kinds = [f["kind"] for f in facts]
    floor = rule_risk_floor(facts)
    if name == "param":
        ok = (kinds == ["param_changed"]
              and facts[0]["summary"] == "R1 的 Comment 从「330R」变为「33R」"
              and floor == "medium")
        expect = "仅 1 条 param_changed（R1 330R→33R）；规则提示=中"
    elif name == "decap":
        ok = (kinds == ["component_removed"] and facts[0]["subject"] == "C1"
              and "100nF" in facts[0]["summary"] and floor == "medium")
        expect = "仅 1 条 component_removed（C1，100nF）；不因 BOM 行号变化产生伪变更；规则提示=中"
    elif name == "rename":
        ok = (kinds == ["net_renamed"] and facts[0]["before"] == "LED_A"
              and facts[0]["after"] == "LED_DRIVE" and facts[0]["electrical"] is False
              and floor == "none")
        expect = "仅 1 条 net_renamed（LED_A→LED_DRIVE，无电气影响）；不误报引脚改接；规则提示=无"
    else:
        ok = False
        expect = "unknown case"
    got = "; ".join(f"{f['id']} {f['kind']}: {f['summary']}" for f in facts) or "(no facts)"
    detail = f"expected: {expect}\n    got:      {got}"
    return ok, detail


def main() -> int:
    base = load_snapshot(SNAPS / "revcheck-base.json")
    cases = [("param", "参数变更：R1 Comment 330R→33R"),
             ("decap", "移除器件：删除去耦电容 C1（100nF）"),
             ("rename", "仅重命名：网络 LED_A→LED_DRIVE，引脚不变")]
    all_ok = True
    for i, (name, title) in enumerate(cases, 1):
        head = load_snapshot(SNAPS / f"revcheck-{name}.json")
        ok, detail = check(name, base, head)
        all_ok = all_ok and ok
        print(f"[{'PASS' if ok else 'FAIL'}] Case {i} {name} — {title}")
        print("    " + detail.replace("\n", "\n    "))
        print()
    if all_ok:
        print(f"All {len(cases)} deterministic cases passed. (Snapshots were exported by JLCEDA Pro "
              f"{base.get('backend', {}).get('cli_version', '')} through the built-in CLI.)")
        return 0
    print("Some cases FAILED.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
