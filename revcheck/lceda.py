"""Read-only extraction from an EasyEDA Pro / 嘉立创EDA专业版 project via its built-in CLI.

Tested with JLCEDA Pro 4.1.60 (Windows, headless). The project is always copied to a
temporary directory before the editor opens it, so the user's working tree is never
touched by editor-side saves.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TESTED_CLI_VERSION = "4.1.60"


class LcedaError(RuntimeError):
    pass


# JavaScript executed inside the editor through `lceda-pro invoke --code`.
EXTRACT_JS = r'''
var out = {errors: []};
var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
var includeDrc = true;
try { if (__CLI__.args && __CLI__.args.include_drc === false) includeDrc = false; } catch (e) {}
try {
  // Do not await dmt_Project.waitForReady() here: on some cold headless starts it can
  // stay pending forever. Polling getAllSchematicsInfo below is bounded and reliable.
  var schematics = [];
  var chosen = null;
  for (var attempt = 0; attempt < 22; attempt++) {
    schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
    if (Array.isArray(schematics) && schematics.length) {
      for (var si = 0; si < schematics.length; si++) {
        if (schematics[si].page && schematics[si].page.length) { chosen = schematics[si]; break; }
      }
      if (chosen) break;
    }
    await sleep(700);
  }
  out.schematicCount = Array.isArray(schematics) ? schematics.length : 0;
  if (!chosen) throw new Error("no schematic page became available (project still loading or no pages)");
  out.schematicNames = schematics.map(function (s) { return s.name || ""; });
  var pageUuid = chosen.page[0].uuid;
  out.page = pageUuid;
  await eda.dmt_EditorControl.openDocument(pageUuid);
  await sleep(2600);
  var nf = await eda.sch_ManufactureData.getNetlistFile("revcheck-net", ESYS_NetlistType.JLCEDA_PRO);
  if (nf && typeof nf.text === "function") { out.netlist = await nf.text(); out.netlistName = nf.name || ""; }
  else out.errors.push("netlist: export API did not return a File");
} catch (e) { out.errors.push("netlist: " + String(e) + (e && e.stack ? "\n" + e.stack : "")); }
try {
  var bf = await eda.sch_ManufactureData.getBomFile("revcheck-bom", "csv");
  if (bf && typeof bf.text === "function") { out.bom = await bf.text(); out.bomName = bf.name || ""; }
  else out.errors.push("bom: export API did not return a File");
} catch (e) { out.errors.push("bom: " + String(e)); }
try {
  var info = await eda.dmt_Project.getCurrentProjectInfo();
  out.project = info ? {friendlyName: info.friendlyName || "", name: info.name || ""} : null;
} catch (e) { out.errors.push("project: " + String(e)); }
if (includeDrc) {
  var flatten = function (node, src, acc) {
    if (!node) return;
    if (Object.prototype.toString.call(node) === "[object Array]") {
      for (var i = 0; i < node.length; i++) flatten(node[i], src, acc);
      return;
    }
    if (typeof node !== "object") return;
    if (node.errorType || node.ruleName) {
      var exp = node.explanation;
      var expText = "";
      if (exp && typeof exp === "object") expText = exp.str || "";
      else if (typeof exp === "string") expText = exp;
      var o1 = (node.obj1 && node.obj1.typeName) ? String(node.obj1.typeName) : "";
      var o2 = (node.obj2 && node.obj2.typeName) ? String(node.obj2.typeName) : "";
      acc.push({source: src, rule: String(node.ruleName || ""), type: String(node.errorType || ""), explanation: String(expText), obj1: o1, obj2: o2});
      return;
    }
    if (node.list) flatten(node.list, src, acc);
  };
  try {
    out.schDrcItems = [];
    var sr = await eda.sch_Drc.check(true, false, true);
    flatten(sr, "schematic", out.schDrcItems);
  } catch (e) { out.errors.push("sch_drc: " + String(e)); }
  try {
    out.pcbDrcItems = [];
    var pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
    if (pcbs && pcbs.length) {
      if (out.pcbDrcItems.length === 0) {
        await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
        await sleep(2600);
        var pr = await eda.pcb_Drc.check(true, false, true);
        flatten(pr, "pcb", out.pcbDrcItems);
      }
    } else out.errors.push("pcb: no PCB document found");
  } catch (e) { out.errors.push("pcb_drc: " + String(e)); }
}
return out;
'''


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    # A host process (e.g. a desktop harness) may set this for its own Electron
    # runtime; it makes lceda-pro.exe behave like plain node and breaks its CLI.
    env.pop("ELECTRON_RUN_AS_NODE", None)
    return env


def find_executable(explicit: str | None = None) -> str:
    """Locate the JLCEDA/EasyEDA Pro CLI executable."""
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    for key in ("REVCHECK_LCEDA_EXE", "LCEDA_PRO_EXE", "EASYEDA_PRO_EXE"):
        if os.environ.get(key):
            candidates.append(os.environ[key])
    for name in ("lceda-pro", "easyeda-pro", "lceda-pro.exe", "easyeda-pro.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    if sys.platform == "win32":
        roots = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
        ]
        for root in roots:
            for folder in ("lceda-pro", "easyeda-pro"):
                candidates.append(str(root / folder / f"{folder}.exe"))
    for c in candidates:
        if c and Path(c).expanduser().is_file():
            return str(Path(c).expanduser().resolve())
    raise LcedaError(
        "未找到嘉立创EDA专业版 CLI。请安装专业版桌面客户端，并在 .env 中设置 "
        "REVCHECK_LCEDA_EXE=E:\\\\lceda-pro\\\\lceda-pro.exe（按实际安装路径）。"
    )


def _run(exe: str, args: list[str], timeout: float = 30) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [exe, *args],
            env=_clean_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        raise LcedaError(f"lceda-pro 命令超时（{timeout:.0f}s）：{' '.join(args[:2])}") from e
    except OSError as e:
        raise LcedaError(f"无法启动 lceda-pro：{e}") from e


def _parse_envelope(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise LcedaError("lceda-pro 没有返回内容")
    # The CLI prints one JSON envelope; tolerate leading blank lines / log noise.
    start = text.find("{")
    if start < 0:
        raise LcedaError(f"lceda-pro 输出不是 JSON：{text[:300]}")
    try:
        return json.loads(text[start:])
    except json.JSONDecodeError:
        # Some versions print more than one line; try the first JSON line.
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    continue
        raise LcedaError(f"无法解析 lceda-pro 输出：{text[:300]}")


def cli_call(exe: str, *args: str, timeout: float = 30) -> dict:
    p = _run(exe, list(args), timeout=timeout)
    out = (p.stdout or "").strip()
    if not out and p.stderr:
        out = p.stderr.strip()
    return _parse_envelope(out)


def doctor(exe: str) -> dict:
    r = cli_call(exe, "doctor")
    if not r.get("ok"):
        raise LcedaError(f"lceda-pro doctor 失败：{r.get('error')}")
    return r.get("value") or {}


def _list_sessions(exe: str) -> list[dict]:
    r = cli_call(exe, "session", "list")
    if not r.get("ok"):
        raise LcedaError(f"无法列出 lceda-pro 会话：{r.get('error')}")
    value = r.get("value") or []
    return [s for s in value if isinstance(s, dict) and s.get("status") == "alive"]


def close_session(exe: str, session_id: str) -> None:
    try:
        cli_call(exe, "session", "close", "--session", session_id, "--destroy")
    except LcedaError:
        pass


def open_session(exe: str, project_path: str, wait_s: float = 45.0) -> tuple[str, object, Path]:
    """Start a hidden editor session for project_path. Returns (session_id, proc, log_path)."""
    before = {s.get("sessionId") for s in _list_sessions(exe)}
    log_path = Path(tempfile.mkstemp(prefix="revcheck_lceda_open_", suffix=".log")[1])
    log_file = open(log_path, "wb")
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            [exe, "open", "--path", str(project_path).replace("\\", "/"), "--headless", "true"],
            env=_clean_env(),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            **kwargs,
        )
    finally:
        log_file.close()
    deadline = time.monotonic() + wait_s
    last_error = ""
    while time.monotonic() < deadline:
        time.sleep(0.5)
        text = log_path.read_text(encoding="utf-8", errors="replace")
        if text.strip():
            try:
                env = _parse_envelope(text)
                if env.get("ok") is False:
                    last_error = json.dumps(env.get("error"), ensure_ascii=False)
                    break
                if env.get("ok") and env.get("value", {}).get("sessionId"):
                    sid = env["value"]["sessionId"]
                    if sid not in before:
                        return sid, proc, log_path
            except LcedaError:
                pass
        try:
            for s in _list_sessions(exe):
                sid = s.get("sessionId")
                if sid and sid not in before:
                    return sid, proc, log_path
        except LcedaError as e:
            last_error = str(e)
    try:
        proc.kill()
    except Exception:
        pass
    log_tail = log_path.read_text(encoding="utf-8", errors="replace")[-800:]
    raise LcedaError(f"打开工程超时或失败：{last_error or log_tail or '未知错误'}")


def invoke(exe: str, session_id: str, code: str, args: dict | None = None, timeout_ms: int = 60000) -> dict:
    cmd = ["invoke", "--session", session_id, "--code", code, "--timeout", str(int(timeout_ms))]
    if args is not None:
        cmd += ["--args", json.dumps(args, ensure_ascii=False)]
    p = _run(exe, cmd, timeout=timeout_ms / 1000 + 30)
    out = (p.stdout or "").strip() or (p.stderr or "").strip()
    try:
        r = _parse_envelope(out)
    except LcedaError as e:
        raise LcedaError(f"{e}；原始输出：{out[:300]}") from e
    if not r.get("ok"):
        err = r.get("error") or {}
        raise LcedaError(f"编辑器调用失败：{err.get('code', '')} {err.get('message', '')}".strip())
    return r


def resolve_manifest(project: str | os.PathLike) -> Path:
    p = Path(project).expanduser().resolve()
    if p.is_dir():
        manifests = sorted([m for m in p.iterdir() if m.is_file() and m.suffix.lower() == ".eprj3"])
        if len(manifests) != 1:
            raise LcedaError(
                f"目录 {p} 中应有且仅有一个 .eprj3 工程清单，实际找到 {len(manifests)} 个。"
                "请把 --base/--head 指向工程文件夹或其 .eprj3 文件。"
            )
        return manifests[0]
    if not p.is_file():
        raise LcedaError(f"工程路径不存在：{p}")
    if p.suffix.lower() != ".eprj3":
        raise LcedaError(f"不是 .eprj3 工程文件：{p}")
    return p


def extract_project(project: str | os.PathLike, exe: str | None = None, include_drc: bool = True,
                    timeout_ms: int = 60000) -> dict:
    """Return {'netlist','bom','drc','project','cli_version','warnings','source'} for an .eprj3 project.

    A temporary copy is opened; the original directory is never written to.
    """
    exe = exe or find_executable()
    manifest = resolve_manifest(project)
    src_dir = manifest.parent
    tmp_root = Path(tempfile.mkdtemp(prefix="revcheck_eda_"))
    work_dir = tmp_root / src_dir.name
    try:
        shutil.copytree(src_dir, work_dir, ignore=shutil.ignore_patterns(".git", "__pycache__", ".DS_Store"))
        work_manifest = work_dir / manifest.name
        sid, proc, log_path = open_session(exe, str(work_manifest))
        try:
            time.sleep(0.8)
            r = invoke(exe, sid, EXTRACT_JS, args={"include_drc": bool(include_drc)}, timeout_ms=timeout_ms)
            v = r.get("value") or {}
            errors = [str(e) for e in (v.get("errors") or [])]
            warnings = [e for e in errors if e.startswith("waitForReady")]
            fatal = [e for e in errors if not e.startswith("waitForReady")]
            if not v.get("netlist"):
                raise LcedaError("未能从编辑器导出网表：" + ("; ".join(fatal) or "无数据"))
            if not v.get("bom"):
                fatal_bom = [e for e in fatal if not e.startswith("netlist")]
                raise LcedaError("未能从编辑器导出 BOM：" + ("; ".join(fatal_bom) or "无数据"))
            drc = {"schematic": list(v.get("schDrcItems") or []), "pcb": list(v.get("pcbDrcItems") or [])}
            drc_warnings = [e for e in fatal if e.startswith("sch_drc") or e.startswith("pcb")]
            try:
                doc = doctor(exe)
                cli_version = doc.get("bridgeVersion") or ""
            except LcedaError:
                cli_version = ""
            return {
                "netlist": v["netlist"],
                "bom": v["bom"],
                "drc": drc,
                "project": v.get("project") or {"friendlyName": manifest.stem, "name": manifest.stem},
                "netlist_file": v.get("netlistName") or "",
                "bom_file": v.get("bomName") or "",
                "cli_version": cli_version,
                "include_drc": bool(include_drc),
                "warnings": warnings + [e for e in errors if e.startswith("pcb: no PCB")],
                "drc_warnings": drc_warnings,
            }
        finally:
            close_session(exe, sid)
            try:
                log_path.unlink()
            except OSError:
                pass
            # Give the single-instance editor time to finish tearing the hidden window down
            # before a following process opens the next project.
            time.sleep(1.5)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
