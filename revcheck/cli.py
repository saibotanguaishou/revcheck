"""RevCheck command-line interface."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from . import __version__
from .diff import diff_snapshots, number_facts
from .env import load_env_file
from .gitutil import GitError, archive_project, detect_project_dir, normalize_project_path
from .grounding import max_risk
from .lceda import LcedaError, extract_project, find_executable
from .llm import LLMConfigError, LLMError, config_from_env, degraded_result, run_ai_review
from .report import build_review_document, render_markdown
from .snapshots import SnapshotError, load_snapshot, save_snapshot, snapshot_from_lceda_extraction

_RISK_CN = {"high": "高", "medium": "中", "low": "低", "none": "无"}


def _print_err(msg: str) -> None:
    print(f"错误：{msg}", file=sys.stderr)


def _safe_slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", text or "project").strip("._")
    return slug[:48] or "project"


def _snapshot_brief(snap: dict) -> str:
    drc = snap.get("drc") or {}
    return (f"器件 {len(snap.get('components', {}))} / 网络 {len(snap.get('nets', {}))} / "
            f"BOM {len(snap.get('bom', {}))} 行 / DRC 原理图 {len(drc.get('schematic', []))} · PCB {len(drc.get('pcb', []))}")


def _reset_headless_editor(exe: str) -> None:
    """Opt-in recovery for flaky headless runs: stop the editor service between snapshots.

    Only called when REVCHECK_EDA_FRESH_EACH=1; this terminates lceda-pro processes on
    this machine, so it is intended for dedicated/headless test machines, never for a
    desktop where someone has unsaved editor work open.
    """
    env = dict(os.environ)
    env.pop("ELECTRON_RUN_AS_NODE", None)
    try:
        subprocess.run([exe, "stop"], env=env, capture_output=True, timeout=12)
    except Exception:
        pass
    time.sleep(0.8)
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/IM", Path(exe).name, "/F"], capture_output=True, timeout=15)
        except Exception:
            pass
    time.sleep(1.6)


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--env-file", default=None, help="从指定 .env 文件读取配置（不覆盖已有环境变量）")
    parser.add_argument("--no-drc", action="store_true", help="不提取原理图/PCB DRC（更快，但报告中 DRC 为未提取）")


def _take_snapshot(project_arg, exe: str, include_drc: bool) -> tuple[dict, dict]:
    ext = extract_project(project_arg, exe=exe, include_drc=include_drc)
    snap = snapshot_from_lceda_extraction(ext)
    return snap, ext


def _load_env(args) -> None:
    if args.env_file:
        load_env_file(args.env_file)
    elif Path(".env").is_file():
        load_env_file(".env")


def _snapshot_in_subprocess(project_arg, env_file, include_drc: bool, tmpdir: str, tag: str) -> dict:
    """Extract one snapshot in a fresh Python process.

    The headless editor bridge proved unreliable when a second session was opened from
    the same Python process after closing the first; a fresh process per project is
    deterministic (same code path as the public `revcheck snapshot` command).
    """
    out_path = Path(tmpdir) / f"{tag}-snapshot.json"
    cmd = [sys.executable, "-m", "revcheck", "snapshot", str(project_arg), "-o", str(out_path)]
    if not include_drc:
        cmd.append("--no-drc")
    if env_file:
        cmd += ["--env-file", str(env_file)]
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["PYTHONUTF8"] = "1"
    try:
        attempts = max(1, int(os.environ.get("REVCHECK_SNAPSHOT_ATTEMPTS", "2")))
    except ValueError:
        attempts = 2
    detail = ""
    for attempt in range(attempts):
        if out_path.exists():
            out_path.unlink()
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                               timeout=240)
            if p.returncode == 0 and out_path.is_file():
                return load_snapshot(out_path)
            detail = (p.stderr or p.stdout or "").strip()
        except subprocess.TimeoutExpired as e:
            detail = f"提取 {tag} 快照超时：{e}"
        if attempt + 1 < attempts:
            print(f"  [{tag}] 快照提取失败，2 秒后重试一次…", file=sys.stderr)
            time.sleep(2.0)
    raise LcedaError(f"提取 {tag} 快照失败：{detail[-1000:]}")


def cmd_snapshot(args) -> int:
    _load_env(args)
    exe = find_executable()
    snap, ext = _take_snapshot(args.project, exe, include_drc=not args.no_drc)
    out = Path(args.out)
    save_snapshot(snap, out)
    drc = snap.get("drc", {})
    print(f"RevCheck 快照已生成：{out}")
    print(f"  工程：{snap.get('project')}；器件 {len(snap.get('components', {}))} 个；网络 {len(snap.get('nets', {}))} 个；BOM {len(snap.get('bom', {}))} 行")
    print(f"  DRC：原理图 {len(drc.get('schematic', []))} 条；PCB {len(drc.get('pcb', []))} 条")
    if ext.get("drc_warnings"):
        print("  DRC 提取告警：" + "；".join(ext["drc_warnings"]))
    return 0


def cmd_review(args) -> int:
    # --- validate mode ---------------------------------------------------------
    path_mode = bool(args.base or args.head)
    git_mode = bool(args.repo or args.base_rev or args.head_rev)
    snap_mode = bool(args.base_snapshot or args.head_snapshot)
    if sum(1 for x in (path_mode, git_mode, snap_mode) if x) > 1:
        _print_err("不能混用 --base/--head（路径）、--base-snapshot/--head-snapshot（快照）与 --repo/--base-rev/--head-rev（Git）三种模式。")
        return 1
    if not path_mode and not git_mode and not snap_mode:
        _print_err(
            "请指定要比较的两个版本：\n"
            "  · 实时工程（需嘉立创EDA CLI）：--base 工程A --head 工程B\n"
            "  · Git 仓库（需嘉立创EDA CLI）：--repo 仓库 --base-rev 旧版本 --head-rev 新版本\n"
            "  · 已有快照（无需EDA，用于复现/离线审阅）：--base-snapshot 旧.json --head-snapshot 新.json"
        )
        return 1
    if path_mode:
        if not (args.base and args.head):
            _print_err("路径模式需要同时提供 --base 与 --head。")
            return 1
    elif git_mode:
        if not (args.repo and args.base_rev and args.head_rev):
            _print_err("Git 模式需要同时提供 --repo、--base-rev、--head-rev。")
            return 1
    else:
        if not (args.base_snapshot and args.head_snapshot):
            _print_err("快照模式需要同时提供 --base-snapshot 与 --head-snapshot。")
            return 1

    _load_env(args)
    temp_roots: list[Path] = []
    base_ref = head_ref = ""
    if snap_mode:
        base_snap = load_snapshot(args.base_snapshot)
        head_snap = load_snapshot(args.head_snapshot)
        base_ref = head_ref = "snapshot"
    else:
        exe = find_executable()
        snap_tmp = Path(tempfile.mkdtemp(prefix="revcheck_snap_"))
        try:
            if path_mode:
                base_input, head_input = args.base, args.head
                base_label, head_label = args.base, args.head
            else:
                repo = str(Path(args.repo).expanduser().resolve())
                if args.project:
                    proj_b = proj_h = normalize_project_path(args.project)
                else:
                    proj_b = detect_project_dir(repo, args.base_rev)
                    proj_h = detect_project_dir(repo, args.head_rev)
                root_b = Path(tempfile.mkdtemp(prefix="revcheck_base_"))
                root_h = Path(tempfile.mkdtemp(prefix="revcheck_head_"))
                temp_roots += [root_b, root_h]
                _, p_b = archive_project(repo, args.base_rev, proj_b, dest_root=str(root_b))
                _, p_h = archive_project(repo, args.head_rev, proj_h, dest_root=str(root_h))
                base_input, head_input = p_b, p_h
                base_ref, head_ref = args.base_rev, args.head_rev
                base_label, head_label = f"{args.base_rev}:{proj_b}", f"{args.head_rev}:{proj_h}"

            fresh_each = os.environ.get("REVCHECK_EDA_FRESH_EACH", "").strip().lower() in ("1", "true", "yes")
            if fresh_each:
                _reset_headless_editor(exe)
            print(f"→ [1/2] 用 lceda-pro 无头提取基线快照：{base_label} …", flush=True)
            base_snap = _snapshot_in_subprocess(base_input, args.env_file, not args.no_drc, str(snap_tmp), "base")
            print(f"  ✓ 基线快照：{_snapshot_brief(base_snap)}", flush=True)
            if fresh_each:
                _reset_headless_editor(exe)
            print(f"→ [2/2] 用 lceda-pro 无头提取改版快照：{head_label} …", flush=True)
            head_snap = _snapshot_in_subprocess(head_input, args.env_file, not args.no_drc, str(snap_tmp), "head")
            print(f"  ✓ 改版快照：{_snapshot_brief(head_snap)}", flush=True)
        finally:
            for r in temp_roots:
                shutil.rmtree(r, ignore_errors=True)
            shutil.rmtree(snap_tmp, ignore_errors=True)

    facts = number_facts(diff_snapshots(base_snap, head_snap))
    notes = args.notes or ""
    substantive = any(f.get("severity_hint") in ("high", "attention") for f in facts)

    if args.offline:
        ai, mode = {"status": "offline"}, "offline"
    elif not facts:
        ai, mode = {"status": "skipped_no_facts"}, "deterministic"
    elif not substantive:
        ai, mode = {"status": "skipped_info_only"}, "deterministic"
    else:
        try:
            cfg = config_from_env()
            print(f"→ 已得出 {len(facts)} 条确定性事实；调用大模型 {cfg.provider} / {cfg.model} 审阅 …", flush=True)
            ai = run_ai_review(cfg, base_snap, head_snap, facts, notes)
            mode = "live"
        except (LLMConfigError, LLMError) as e:
            ai = degraded_result(str(e), facts)
            mode = "degraded"

    now = datetime.now().astimezone()
    created_at = now.strftime("%Y-%m-%d %H:%M:%S %z")
    if args.out:
        outdir = Path(args.out)
    else:
        outdir = Path("reports") / f"{_safe_slug(head_snap.get('project', 'project'))}-{now.strftime('%Y%m%d-%H%M%S')}"
    outdir.mkdir(parents=True, exist_ok=True)

    save_snapshot(base_snap, outdir / "base-snapshot.json")
    save_snapshot(head_snap, outdir / "head-snapshot.json")
    review = build_review_document(
        base=base_snap, head=head_snap, facts=facts, notes=notes, mode=mode, ai=ai,
        created_at=created_at, base_ref=base_ref, head_ref=head_ref, tool_version=__version__,
    )
    # Persist any extraction warnings for auditability.
    warnings = []
    for tag, snap in (("base", base_snap), ("head", head_snap)):
        backend = snap.get("backend") or {}
        for w in (backend.get("warnings") or []) + (backend.get("drc_warnings") or []):
            warnings.append(f"{tag}: {w}")
    if warnings:
        review["extraction_warnings"] = warnings
    review["snapshots"] = {"base": "base-snapshot.json", "head": "head-snapshot.json"}
    md_path = outdir / "report.md"
    json_path = outdir / "report.json"
    md_path.write_text(render_markdown(review), encoding="utf-8")
    json_path.write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    overall = review.get("overall_risk", review.get("rule_risk", "none"))
    print(f"RevCheck 审阅完成：最终风险 {_RISK_CN.get(overall, overall)}；确定性事实 {len(facts)} 条"
          f"（高 {review['counts'].get('high', 0)} / 关注 {review['counts'].get('attention', 0)} / 提示 {review['counts'].get('info', 0)}）")
    if ai.get("status") == "ok":
        print(f"  大模型：{ai.get('provider')} / {ai.get('model')}；接受结论 {len(ai.get('findings') or [])} 条，拦截 {len(ai.get('rejected') or [])} 条")
    elif ai.get("status") == "offline":
        print("  大模型：未调用（离线模式，仅确定性报告）")
    elif ai.get("status", "").startswith("skipped"):
        print("  大模型：未调用（没有需要模型审阅的实质性电气变更）")
    else:
        print(f"  大模型：调用失败，已降级为确定性报告：{ai.get('error', '')}")
    print(f"  报告：{md_path.resolve()}")
    print(f"  机器可读：{json_path.resolve()}")
    if warnings:
        print("  提取告警：" + "；".join(warnings))
    return 2 if ai.get("status") == "degraded" else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="revcheck",
        description="RevCheck 改版审阅官：用确定性差异 + 可追溯的大模型审阅，检查嘉立创EDA .eprj3 硬件改版。",
    )
    p.add_argument("--version", action="version", version=f"RevCheck {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("review", help="对比两个改版并生成审阅报告（Markdown + JSON）")
    r.add_argument("--base", help="（路径模式）改版前工程：.eprj3 文件或其所在的工程文件夹")
    r.add_argument("--head", help="（路径模式）改版后工程：.eprj3 文件或其所在的工程文件夹")
    r.add_argument("--repo", help="（Git 模式）Git 仓库路径")
    r.add_argument("--project", help="（Git 模式）仓库内工程文件夹相对路径；省略时自动检测唯一的 .eprj3")
    r.add_argument("--base-rev", dest="base_rev", help="（Git 模式）改版前的 commit/tag/branch")
    r.add_argument("--head-rev", dest="head_rev", help="（Git 模式）改版后的 commit/tag/branch")
    r.add_argument("--base-snapshot", help="（快照模式）改版前快照 JSON（revcheck snapshot 的输出或仓库 examples/snapshots 中的文件）；无需 EDA")
    r.add_argument("--head-snapshot", help="（快照模式）改版后快照 JSON；无需 EDA")
    r.add_argument("--notes", default="", help="工程师的改版说明（会交给模型作为设计意图参考）")
    r.add_argument("--out", default=None, help="报告输出目录（默认 reports/<工程名>-<时间>）")
    r.add_argument("--offline", action="store_true", help="不调用大模型，仅输出确定性审阅报告")
    _add_common(r)
    r.set_defaults(func=cmd_review)

    s = sub.add_parser("snapshot", help="用嘉立创EDA CLI 提取一个工程的规范化快照（调试/集成用）")
    s.add_argument("project", help=".eprj3 文件或其所在的工程文件夹")
    s.add_argument("-o", "--out", required=True, help="快照 JSON 输出路径")
    _add_common(s)
    s.set_defaults(func=cmd_snapshot)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (LcedaError, SnapshotError, GitError, LLMConfigError, FileNotFoundError) as e:
        _print_err(str(e))
        return 1
    except KeyboardInterrupt:
        _print_err("已中断")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
