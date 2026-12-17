"""Deterministic electrical/BOM/DRC diff between two snapshots.

The diff engine is intentionally free of any LLM involvement: every fact here can be
recomputed from the two snapshots and checked against the engineering files.
"""

from __future__ import annotations

from collections import Counter

HIGH = "high"
ATTENTION = "attention"
INFO = "info"

_FOOTPRINT_FIELDS = {"footprint", "封装"}
_PART_FIELDS = {"manufacturer part", "manufacturer", "supplier part", "supplier", "lcsc part", "lcsc", "mpn"}
_NETLIST_ELECTRICAL_KEYS = ("PCB Layer", "Add into BOM", "Convert to PCB")
# BOM row number / quantity are presentation/grouping columns, not electrical attributes;
# they shift whenever a component is added or removed.
_IGNORED_BOM_FIELDS = {"no.", "no", "quantity", "数量", "序号"}


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _mk(kind: str, severity_hint: str, subject: str, *, summary: str, attribute: str = "",
        before="", after="", entities: list[str] | None = None, nets: list[str] | None = None,
        details: dict | None = None, electrical: bool = True) -> dict:
    return {
        "kind": kind,
        "severity_hint": severity_hint,
        "subject": subject,
        "attribute": attribute,
        "before": before,
        "after": after,
        "summary": summary,
        "entities": sorted(set(entities if entities is not None else ([subject] if subject else []))),
        "nets": sorted(set(nets or [])),
        "details": details or {},
        "electrical": bool(electrical),
    }


def _net_renames(base: dict, head: dict, stable_pins: set[str]) -> dict[str, str]:
    """Names present on only one side with the same stable-endpoint signature are renames."""
    old_nets, new_nets = base.get("nets", {}), head.get("nets", {})
    old_candidates = {}
    for name, eps in old_nets.items():
        if name in new_nets:
            continue
        sig = frozenset(set(eps) & stable_pins)
        if sig:
            old_candidates.setdefault(sig, []).append(name)
    new_by_sig: dict[frozenset, list[str]] = {}
    for name, eps in new_nets.items():
        if name in old_nets:
            continue
        sig = frozenset(set(eps) & stable_pins)
        if sig:
            new_by_sig.setdefault(sig, []).append(name)
    mapping: dict[str, str] = {}
    for sig, olds in old_candidates.items():
        news = new_by_sig.get(sig, [])
        if len(olds) == 1 and len(news) == 1:
            mapping[olds[0]] = news[0]
    return mapping


def diff_snapshots(base: dict, head: dict) -> list[dict]:
    """Return a deterministic, ordered list of evidence facts (without IDs yet)."""
    facts: list[dict] = []
    bcomp, hcomp = base.get("components", {}), head.get("components", {})
    bbom, hbom = base.get("bom", {}), head.get("bom", {})
    common_refs = sorted(set(bcomp) & set(hcomp))
    added = sorted(set(hcomp) - set(bcomp))
    removed = sorted(set(bcomp) - set(hcomp))

    # --- component add / remove ------------------------------------------------
    for ref in added:
        c = hcomp[ref]
        nets = sorted({n for n in (c.get("pins") or {}).values() if n})
        facts.append(_mk("component_added", INFO, ref,
                         summary=f"新增器件 {ref}（{c.get('props', {}).get('DeviceName') or (hbom.get(ref, {}) or {}).get('Comment') or '未知型号'}）",
                         after={"pins": c.get("pins", {}), "bom": hbom.get(ref, {})}, nets=nets,
                         details={"pins": c.get("pins", {}), "bom": hbom.get(ref, {})}))
    for ref in removed:
        c = bcomp[ref]
        nets = sorted({n for n in (c.get("pins") or {}).values() if n})
        facts.append(_mk("component_removed", ATTENTION, ref,
                         summary=f"移除器件 {ref}（改版前为 {c.get('props', {}).get('DeviceName') or (bbom.get(ref, {}) or {}).get('Comment') or '未知型号'}）",
                         before={"pins": c.get("pins", {}), "bom": bbom.get(ref, {})}, nets=nets,
                         details={"pins": c.get("pins", {}), "bom": bbom.get(ref, {})}))

    # --- BOM presence and attribute changes for components present in both ----
    for ref in common_refs:
        in_b, in_h = ref in bbom, ref in hbom
        if in_b != in_h:
            nets = sorted({n for n in (bcomp.get(ref, {}).get("pins") or {}).values() if n} |
                          {n for n in (hcomp.get(ref, {}).get("pins") or {}).values() if n})
            facts.append(_mk("bom_inclusion_changed", ATTENTION, ref,
                             summary=f"{ref} 的 BOM 收录状态变化：{'改版前在 BOM 中' if in_b else '改版前不在 BOM 中'} → {'改版后在 BOM 中' if in_h else '改版后不在 BOM 中'}",
                             before={"in_bom": in_b}, after={"in_bom": in_h}, nets=nets,
                             details={"before_in_bom": in_b, "after_in_bom": in_h}))
        if in_b and in_h:
            b_fields, h_fields = bbom[ref], hbom[ref]
            for field in sorted(set(b_fields) | set(h_fields)):
                old, new = _s(b_fields.get(field)), _s(h_fields.get(field))
                if old == new:
                    continue
                low = field.strip().lower()
                if low in _IGNORED_BOM_FIELDS:
                    continue
                if low in _FOOTPRINT_FIELDS:
                    kind, hint = "footprint_changed", ATTENTION
                elif low in _PART_FIELDS:
                    kind, hint = "part_changed", ATTENTION
                else:
                    kind, hint = "param_changed", ATTENTION
                facts.append(_mk(kind, hint, ref, attribute=field,
                                 summary=f"{ref} 的 {field} 从「{old or '空'}」变为「{new or '空'}」",
                                 before=old, after=new, nets=_ref_nets(bcomp, hcomp, ref)))
        # Netlist-side population/PCB flags not present in the BOM columns.
        for key in _NETLIST_ELECTRICAL_KEYS:
            old = _s((bcomp[ref].get("props") or {}).get(key))
            new = _s((hcomp[ref].get("props") or {}).get(key))
            if old != new:
                kind = "bom_inclusion_changed" if key == "Add into BOM" else "attribute_changed"
                facts.append(_mk(kind, ATTENTION, ref, attribute=key,
                                 summary=f"{ref} 的 {key} 从「{old or '空'}」变为「{new or '空'}」",
                                 before=old, after=new, nets=_ref_nets(bcomp, hcomp, ref)))

    # --- pin-level connectivity (only pins that exist in both versions) --------
    stable_pins: set[str] = set()
    common_pins_by_ref: dict[str, list[str]] = {}
    for ref in common_refs:
        bp, hp = bcomp[ref].get("pins") or {}, hcomp[ref].get("pins") or {}
        common_pins = sorted(set(bp) & set(hp))
        common_pins_by_ref[ref] = common_pins
        for pin in common_pins:
            stable_pins.add(f"{ref}.{pin}")
    renames = _net_renames(base, head, stable_pins)

    for ref in common_refs:
        bp, hp = bcomp[ref].get("pins") or {}, hcomp[ref].get("pins") or {}
        for pin in common_pins_by_ref[ref]:
            old, new = _s(bp.get(pin)), _s(hp.get(pin))
            mapped_old = renames.get(old, old) if old else old
            mapped_old = mapped_old if mapped_old else ""
            if mapped_old == new:
                continue
            nets = [n for n in (old, new) if n]
            old_disp, new_disp = old or "未连接", new or "未连接"
            facts.append(_mk("pin_rewired", HIGH, ref, attribute=pin,
                             summary=f"{ref}.{pin} 的网络从「{old_disp}」变为「{new_disp}」",
                             before=old or None, after=new or None, nets=nets,
                             details={"ref": ref, "pin": pin, "from_net": old or None,
                                      "to_net": new or None, "via_rename": mapped_old != old}))
        # pins only present on one side of an otherwise common component
        for pin in sorted(set(bp) - set(hp)):
            facts.append(_mk("pin_removed", ATTENTION, ref, attribute=pin,
                             summary=f"{ref} 的引脚 {pin} 在改版后不存在（原网络：{_s(bp.get(pin)) or '未连接'}）",
                             before=bp.get(pin), after=None, nets=[n for n in [_s(bp.get(pin))] if n],
                             details={"ref": ref, "pin": pin}))
        for pin in sorted(set(hp) - set(bp)):
            facts.append(_mk("pin_added", ATTENTION, ref, attribute=pin,
                             summary=f"{ref} 新增引脚 {pin}（网络：{_s(hp.get(pin)) or '未连接'}）",
                             before=None, after=hp.get(pin), nets=[n for n in [_s(hp.get(pin))] if n],
                             details={"ref": ref, "pin": pin}))

    # --- net-level topology on pins of components present in both versions ----
    # Rename-only nets carry no electrical impact.
    for old, new in sorted(renames.items()):
        eps = sorted(set(base.get("nets", {}).get(old, [])) & set(head.get("nets", {}).get(new, [])))
        refs = sorted({e.split(".", 1)[0] for e in eps})
        facts.append(_mk("net_renamed", INFO, old,
                         summary=f"网络仅重命名：{old} → {new}（引脚归属不变，无电气影响）",
                         before=old, after=new, entities=refs, nets=[old, new],
                         details={"from": old, "to": new, "stable_endpoints": eps}, electrical=False))

    old_nets, new_nets = base.get("nets", {}), head.get("nets", {})
    old_net_of = {ep: name for name, eps in old_nets.items() for ep in eps}
    # new net -> contributing old nets
    for new_name in sorted(new_nets):
        stable_eps = sorted(set(new_nets[new_name]) & stable_pins)
        if not stable_eps:
            continue
        contributors = sorted({old_net_of[ep] for ep in stable_eps if ep in old_net_of})
        if len(contributors) > 1:
            refs = sorted({ep.split(".", 1)[0] for ep in stable_eps})
            facts.append(_mk("net_merged", HIGH, new_name,
                             summary="网络合并：旧网络 " + "、".join(contributors) + f" 的引脚在改版后并入同一网络「{new_name}」",
                             before=contributors, after=new_name, entities=refs, nets=contributors + [new_name],
                             details={"old_nets": contributors, "new_net": new_name, "stable_endpoints": stable_eps}))
    # old net -> target new nets
    old_net_stable = {}
    for old_name, eps in old_nets.items():
        old_net_stable[old_name] = sorted(set(eps) & stable_pins)
    new_net_of = {ep: name for name, eps in new_nets.items() for ep in eps}
    for old_name in sorted(old_nets):
        stable_eps = old_net_stable[old_name]
        if not stable_eps:
            continue
        targets = sorted({new_net_of[ep] for ep in stable_eps if ep in new_net_of})
        if len(targets) > 1:
            refs = sorted({ep.split(".", 1)[0] for ep in stable_eps})
            facts.append(_mk("net_split", HIGH, old_name,
                             summary=f"网络拆分：旧网络「{old_name}」的引脚在改版后分属 " + "、".join(targets),
                             before=old_name, after=targets, entities=refs, nets=[old_name] + targets,
                             details={"old_net": old_name, "new_nets": targets, "stable_endpoints": stable_eps}))

    # --- DRC regressions -------------------------------------------------------
    for scope, label in (("schematic", "原理图"), ("pcb", "PCB")):
        def meaningful(items):
            # "Import Changes / Netlist Error" describes the editor's schematic↔PCB sync
            # state, not a design-rule violation. In headless copies it is commonly
            # present on otherwise DRC-clean projects, so it must not create false
            # regressions between two snapshots.
            return [it for it in (items or []) or []
                    if not (_s(it.get("rule")) == "Import Changes" and _s(it.get("type")) == "Netlist Error")]

        def sig(it: dict):
            return (_s(it.get("rule")), _s(it.get("type")), _s(it.get("explanation")),
                    _s(it.get("obj1")), _s(it.get("obj2")))
        b_items = Counter(sig(it) for it in meaningful((base.get("drc", {}) or {}).get(scope, [])))
        h_items = Counter(sig(it) for it in meaningful((head.get("drc", {}) or {}).get(scope, [])))
        for sg, extra in sorted((h_items - b_items).items()):
            rule, etype, expl, o1, o2 = sg
            title = rule or etype or "未命名规则"
            summary = f"新增{label} DRC 问题「{title}」" + (f" ×{extra}" if extra > 1 else "")
            if expl:
                summary += f"：{expl}"
            facts.append(_mk("drc_new", HIGH, label, summary=summary,
                             before=None, after={"rule": rule, "type": etype, "explanation": expl,
                                                 "obj1": o1, "obj2": o2, "count": extra},
                             details={"scope": scope, "rule": rule, "type": etype, "explanation": expl,
                                      "obj1": o1, "obj2": o2, "count": extra}))
        for sg, extra in sorted((b_items - h_items).items()):
            rule, etype, expl, o1, o2 = sg
            title = rule or etype or "未命名规则"
            summary = f"消除{label} DRC 问题「{title}」" + (f" ×{extra}" if extra > 1 else "")
            facts.append(_mk("drc_resolved", INFO, label, summary=summary,
                             before={"rule": rule, "type": etype, "explanation": expl,
                                     "obj1": o1, "obj2": o2, "count": extra}, after=None,
                             details={"scope": scope, "rule": rule, "type": etype, "explanation": expl,
                                      "obj1": o1, "obj2": o2, "count": extra}))
    return facts


def _ref_nets(bcomp: dict, hcomp: dict, ref: str) -> list[str]:
    nets = set()
    for comp in (bcomp, hcomp):
        for n in ((comp.get(ref, {}) or {}).get("pins") or {}).values():
            if n:
                nets.add(n)
    return sorted(nets)


def number_facts(facts: list[dict]) -> list[dict]:
    """Return copies with stable evidence IDs E001... in the engine's deterministic order."""
    out = []
    for i, f in enumerate(facts, 1):
        g = dict(f)
        g["id"] = f"E{i:03d}"
        out.append(g)
    return out


def rule_risk_floor(facts: list[dict]) -> str:
    """Headline risk implied by deterministic hints; the LLM may escalate, never silently lower."""
    hints = {f.get("severity_hint") for f in facts if f.get("electrical", True) is not False}
    if HIGH in hints:
        return "high"
    if ATTENTION in hints:
        return "medium"
    return "none"


def screen_for_llm(facts: list[dict], limit: int = 80) -> tuple[list[dict], bool]:
    """Return facts trimmed for the model context, keeping all high/attention facts first."""
    order = {HIGH: 0, ATTENTION: 1, INFO: 2}
    ordered = sorted(facts, key=lambda f: (order.get(f.get("severity_hint"), 9), f.get("id", "")))
    return ordered[:limit], len(ordered) > limit
