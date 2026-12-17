"""Canonical, human-auditable snapshots built from LCEDA netlist/BOM/DRC exports."""

from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import re
from pathlib import Path

SNAPSHOT_SCHEMA = "revcheck.snapshot/v1"

# Netlist properties that are internal identifiers / geometry, not electrical review data.
_NOISY_PROP_KEYS = {
    "Device", "Footprint", "Symbol", "Unique ID", "Relevance", "Group ID", "Channel ID",
    "Reuse Block", "3D Model", "3D Model Title", "3D Model Transform", "DeviceName",
    "FootprintName", "Designator", "Value", "Comment", "LCSC", "Supplier Part",
    "Supplier", "Manufacturer", "Manufacturer Part",
}

_BOM_REQUIRED_HINTS = ("Designator", "Comment", "Value", "Footprint")


class SnapshotError(ValueError):
    pass


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _pin_sort_key(pin: str):
    return (0, int(pin), "") if pin.isdigit() else (1, 0, pin)


def parse_bom(text: str) -> dict[str, dict[str, str]]:
    """Parse the tab/comma separated BOM exported by the editor into {designator: fields}."""
    if not text or not text.strip():
        raise SnapshotError("BOM 内容为空")
    lines = [ln for ln in text.lstrip("\ufeff").splitlines() if ln.strip()]
    # The editor's "csv" export is usually TSV; support both delimiters.
    delimiter = "\t" if "\t" in lines[0] else ","
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter)
    rows = list(reader)
    if len(rows) < 2:
        raise SnapshotError("BOM 至少需要表头和一行数据")
    headers = [_s(h) for h in rows[0]]
    missing = [h for h in ("Designator",) if h not in headers]
    if missing:
        raise SnapshotError(f"BOM 表头缺少必要列：{missing}；实际表头：{headers}")
    des_idx = headers.index("Designator")
    result: dict[str, dict[str, str]] = {}
    for row in rows[1:]:
        if len(row) <= des_idx:
            continue
        raw_refs = _s(row[des_idx])
        if not raw_refs:
            continue
        refs = [r.strip() for r in re.split(r"[,;]", raw_refs) if r.strip()]
        for ref in refs:
            entry: dict[str, str] = {}
            for i, h in enumerate(headers):
                if not h or i == des_idx:
                    continue
                entry[h] = _s(row[i]) if i < len(row) else ""
            # First occurrence wins if the export repeats a designator.
            if ref not in result:
                result[ref] = entry
    return result


def parse_netlist(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise SnapshotError(f"网表不是合法 JSON：{e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("components"), dict):
        raise SnapshotError("网表缺少 components 对象（需要嘉立创EDA专业版 JLCEDA_PRO 网表 v2+）")
    return data


def build_snapshot(netlist_text: str, bom_text: str, *, project: str,
                   drc_items: dict | None = None, backend: dict | None = None) -> dict:
    nl = parse_netlist(netlist_text)
    bom = parse_bom(bom_text)

    components: dict[str, dict] = {}
    for uid, raw in nl["components"].items():
        if not isinstance(raw, dict):
            continue
        props = raw.get("props") or {}
        ref = _s(props.get("Designator")) or _s(uid)
        if not ref:
            continue
        entry = components.setdefault(ref, {"ref": ref, "props": {}, "pins": {}})
        # Keep stable/electrical attributes, including custom ones; drop internal UUIDs.
        for k, v in props.items():
            if k in _NOISY_PROP_KEYS or k.startswith("3D Model"):
                continue
            entry["props"][str(k)] = _s(v)
        pins = raw.get("pinInfoMap") or {}
        if isinstance(pins, dict):
            for num, pinfo in pins.items():
                if not isinstance(pinfo, dict):
                    continue
                net = pinfo.get("net")
                net = _s(net) if net is not None else ""
                num = _s(num)
                if num in entry["pins"] and entry["pins"][num] != net:
                    # Extremely rare: duplicate pin number across units. Keep both, deterministically.
                    alt = f"{num}#{uid}"
                    entry["pins"][alt] = net
                else:
                    entry["pins"][num] = net

    for ref, entry in components.items():
        entry["pins"] = {k: entry["pins"][k] for k in sorted(entry["pins"], key=_pin_sort_key)}

    nets_set: dict[str, set[str]] = {}
    for ref, entry in components.items():
        for pin, net in entry["pins"].items():
            if net and net.upper() != "NC" and "#" not in pin:
                nets_set.setdefault(net, set()).add(f"{ref}.{pin}")
    nets = {name: sorted(eps) for name, eps in sorted(nets_set.items())}

    normalized_drc = {"schematic": [], "pcb": []}
    for scope in ("schematic", "pcb"):
        items = (drc_items or {}).get(scope) or []
        cleaned = []
        for it in items:
            if not isinstance(it, dict):
                continue
            cleaned.append({
                "source": scope,
                "rule": _s(it.get("rule")),
                "type": _s(it.get("type")),
                "explanation": _s(it.get("explanation")),
                "obj1": _s(it.get("obj1")),
                "obj2": _s(it.get("obj2")),
            })
        cleaned.sort(key=lambda x: (x["rule"], x["type"], x["explanation"], x["obj1"], x["obj2"]))
        normalized_drc[scope] = cleaned

    return {
        "schema": SNAPSHOT_SCHEMA,
        "project": project,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "backend": backend or {},
        "netlist_version": _s(nl.get("version")),
        "components": {k: components[k] for k in sorted(components)},
        "nets": nets,
        "bom": {k: bom[k] for k in sorted(bom)},
        "drc": normalized_drc,
    }


def snapshot_from_lceda_extraction(extraction: dict) -> dict:
    project = _s((extraction.get("project") or {}).get("friendlyName")) or "unnamed"
    backend = {
        "name": "lceda-cli",
        "cli_version": _s(extraction.get("cli_version")),
        "netlist_file": _s(extraction.get("netlist_file")),
        "bom_file": _s(extraction.get("bom_file")),
        "include_drc": bool(extraction.get("include_drc", True)),
    }
    if extraction.get("warnings"):
        backend["warnings"] = list(extraction["warnings"])
    if extraction.get("drc_warnings"):
        backend["drc_warnings"] = list(extraction["drc_warnings"])
    return build_snapshot(
        extraction["netlist"], extraction["bom"], project=project,
        drc_items=extraction.get("drc"), backend=backend,
    )


def save_snapshot(snapshot: dict, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return p


def load_snapshot(path: str | Path) -> dict:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != SNAPSHOT_SCHEMA:
        raise SnapshotError(f"{p} 不是 {SNAPSHOT_SCHEMA} 快照")
    for key in ("components", "nets", "bom", "drc"):
        if key not in data:
            raise SnapshotError(f"快照 {p} 缺少 {key}")
    return data
