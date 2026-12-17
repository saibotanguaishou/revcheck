#!/usr/bin/env python3
"""Run the three shipped cases through the full RevCheck CLI (snapshot mode).

Examples (from the RevCheck repo root):
    python examples/run_reviews.py --outdir docs/runs/offline-all --offline
    python examples/run_reviews.py --outdir docs/runs/model-<vendor> --env-file .env

With a configured real model, case 1 (parameter change) and case 2 (removed decoupling cap)
call the model; case 3 (rename-only) is handled deterministically and does not call the model.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from revcheck import cli  # noqa: E402

CASES = [
    ("param", "为降低灯珠亮度，将限流电阻 R1 从 330R 调小到 33R"),
    ("decap", "评估去掉电源去耦电容 C1（100nF），确认电源完整性是否仍可接受"),
    ("rename", "整理网络命名：将 LED_A 重命名为 LED_DRIVE，不改变任何连接"),
]


def main() -> int:
    ap = argparse.ArgumentParser(description="Run all three RevCheck review cases from shipped snapshots.")
    ap.add_argument("--outdir", required=True, help="directory where case reports are written")
    ap.add_argument("--offline", action="store_true", help="skip LLM (deterministic-only reports)")
    ap.add_argument("--env-file", default=None, help="env file with LLM config (optional if cwd/.env is used)")
    args = ap.parse_args()

    outbase = Path(args.outdir)
    snaps = ROOT / "examples" / "snapshots"
    base = snaps / "revcheck-base.json"
    overall_ok = True
    for name, notes in CASES:
        out = outbase / name
        argv = [
            "review", "--base-snapshot", str(base),
            "--head-snapshot", str(snaps / f"revcheck-{name}.json"),
            "--notes", notes, "--out", str(out),
        ]
        if args.offline:
            argv.append("--offline")
        if args.env_file:
            argv += ["--env-file", args.env_file]
        buf = io.StringIO()
        # cli.main loads .env from the current working directory if no --env-file is given.
        print(f"\n=== case: {name} ===")
        with redirect_stdout(buf):
            rc = cli.main(argv)
        print(buf.getvalue().rstrip())
        report_path = out / "report.json"
        if report_path.is_file():
            rep = json.loads(report_path.read_text(encoding="utf-8"))
            ai = rep.get("ai", {})
            summary = {
                "exit_code": rc, "mode": rep.get("mode"), "overall_risk": rep.get("overall_risk"),
                "rule_risk": rep.get("rule_risk"), "facts": [f["kind"] for f in rep.get("facts", [])],
                "ai_status": ai.get("status"), "model": ai.get("model", ""),
                "findings_accepted": len(ai.get("findings") or []), "findings_rejected": len(ai.get("rejected") or []),
            }
            (out / "run-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print("summary:", json.dumps(summary, ensure_ascii=False))
        else:
            print("ERROR: report.json was not written")
        if rc != 0:
            overall_ok = False
    print("\nAll cases completed without errors." if overall_ok else "\nOne or more cases returned a non-zero exit code.")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
