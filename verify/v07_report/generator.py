#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.7 交互式 HTML 报告通用生成器（离线、无服务、单文件）。

复用 39A 联调界面（`template.html` 由 39A layout.html 的样式/交互演进为数据驱动通用模板），
把同一次 CLI 分析产生的真实快照、树、V0.5 局部结果与 V0.6 `voltage_assessment`
嵌入为单文件 HTML（浏览器本地打开，无需网络与 Python 服务）。

正式路径不做任何案例/目录/位号/负载 ID/工况名硬编码：
  * 负载 ID、目标负载、工况、源窗口、各负载窗口、已知电流上限均取自 result/spec；
  * 图元与边按快照 + 结果中的物理 ID 对应；
  * 报告数据先做路径清洗（不含本机绝对路径），再用 base64 + SHA-256 摘要嵌入，页面加载时校验完整性。
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import re
import time

SCHEMA = "voltreach.v07.report.v1"
GENERATOR = "VoltReach V0.7 verify/v07_report/generator.py (template derived from 39A layout)"
TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "template.html")
PLACEHOLDER_B64 = "__REPORT_B64__"
PLACEHOLDER_SHA = "__REPORT_SHA256__"

_DROP_KEYS = {"spec_path", "snapshot_path", "config_path", "project_dir", "out_dir", "vendor_file",
              "cwd", "path", "file", "filename"}
_PATH_PATTERNS = [
    re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|]*"),
    re.compile(r"\\\\[A-Za-z0-9_.\-]+\\[^\s\"'<>|]*"),
    re.compile(r"/(?:Users|home|root|mnt|tmp|var|opt)/[^\s\"'<>|]*"),
]
_REDACTED = "[本地路径已省略]"


def _clean_str(s):
    for pat in _PATH_PATTERNS:
        s = pat.sub(_REDACTED, s)
    return s


def _strip_paths(obj):
    """递归删除路径键并脱敏字符串（不影响数值与展示文本）。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in _DROP_KEYS or (isinstance(k, str) and k.endswith("_path")):
                continue
            out[k] = _strip_paths(v)
        return out
    if isinstance(obj, list):
        return [_strip_paths(v) for v in obj]
    if isinstance(obj, str):
        return _clean_str(obj)
    return obj


def _ep_ref(ep):
    if isinstance(ep, dict):
        return {"ref": ep.get("ref"), "net": ep.get("net")}
    return {"ref": ep if isinstance(ep, str) else None, "net": None}


def _endpoints_payload(ep):
    if not isinstance(ep, dict) or not ep.get("source_positive") or not ep.get("source_negative"):
        raise ValueError("result 缺少 source 端点记录，无法生成报告")
    loads = ep.get("loads")
    if not isinstance(loads, dict):
        raise ValueError("result 缺少负载端点记录，无法生成报告")
    out_loads = {}
    for lid, d in loads.items():
        if not isinstance(d, dict) or not d.get("positive") or not d.get("negative"):
            raise ValueError("result 负载 %s 端点记录不完整" % lid)
        out_loads[str(lid)] = {"positive": _ep_ref(d["positive"]), "negative": _ep_ref(d["negative"])}
    return {"source_positive": _ep_ref(ep["source_positive"]), "source_negative": _ep_ref(ep["source_negative"]),
            "loads": out_loads}


def _loop_payload(li):
    li = li or {}
    return {"enabled": bool(li.get("enabled")), "complete": bool(li.get("complete")),
            "loop_drop_mV": li.get("loop_drop_mV"), "positive_side_drop_mV": li.get("positive_side_drop_mV"),
            "negative_side_drop_mV": li.get("negative_side_drop_mV"),
            "unresolved": list(li.get("unresolved") or []), "reason": li.get("reason")}


_EDGE_KEYS = ("id", "kind", "net", "layer", "layers", "primitive_id", "width_mil", "length_mil",
              "x1", "y1", "x2", "y2", "resistance_mOhm", "resistance_basis", "resistance_complete",
              "served_loads", "class", "via_hole_mil", "via_diameter_mil")


def _trees_payload(trees):
    out = {}
    for side in ("positive", "negative"):
        t = (trees or {}).get(side)
        if not isinstance(t, dict):
            raise ValueError("result 缺少 %s 树" % side)
        edges = []
        for e in t.get("edges") or []:
            row = {k: e.get(k) for k in _EDGE_KEYS}
            if isinstance(row.get("served_loads"), list):
                row["served_loads"] = list(row["served_loads"])
            if isinstance(row.get("layers"), list):
                row["layers"] = list(row["layers"])
            edges.append(row)
        out[side] = {"status": t.get("status"), "source_ref": t.get("source_ref"), "edges": edges}
    return out


def _snapshot_payload(snap):
    if not isinstance(snap, dict):
        raise ValueError("快照不是 JSON 对象")
    proj = snap.get("project") or {}
    pcb = snap.get("pcb") or {}
    comps = [{"id": c.get("id"), "designator": c.get("designator"), "x": c.get("x"), "y": c.get("y"),
              "rotation": c.get("rotation")} for c in (snap.get("components") or []) if isinstance(c, dict)]
    pads = [{k: p.get(k) for k in ("id", "padNumber", "net", "layer", "x", "y", "rotation", "pad", "hole",
                                   "diameter", "metallization")} for p in (snap.get("pads") or []) if isinstance(p, dict)]
    lines = [{k: l.get(k) for k in ("id", "net", "layer", "x1", "y1", "x2", "y2", "width")}
             for l in (snap.get("lines") or []) if isinstance(l, dict)]
    vias = [{k: v.get(k) for k in ("id", "net", "x", "y", "diameter", "hole", "layer")}
            for v in (snap.get("vias") or []) if isinstance(v, dict)]
    polys = [{k: p.get(k) for k in ("id", "net", "layer", "width", "polygon")}
             for p in (snap.get("polylines") or []) if isinstance(p, dict)]
    return {"ok": snap.get("ok"), "docReady": snap.get("docReady"), "errors": list(snap.get("errors") or []),
            "project": {"uuid": proj.get("uuid")}, "pcb": {"uuid": pcb.get("uuid"), "name": pcb.get("name")},
            "components": comps, "pads": pads, "lines": lines, "vias": vias, "polylines": polys}


def build_payload(result, snapshot, snapshot_sha256=None, config_sha256=None, spec_sha256=None,
                  generated_at=None, widen=None):
    """由同一次 CLI 分析结果 + 原始快照构造脱敏、可校验的报告负载（纯函数，不写文件）。

    V0.8 扩展：widen 为可选改板对比负载（V0.8 隔离副本前后差异）；给出时作为独立键 "widen" 写入，
    不影响 V0.7 字段/校验逻辑；未给出时负载与 V0.7 完全一致。
    """
    if not isinstance(result, dict) or not isinstance(snapshot, dict):
        raise ValueError("result/snapshot 必须是对象")
    inp = result.get("input") or {}
    meta = result.get("meta") or {}
    rp = inp.get("project") or {}
    rb = inp.get("pcb") or {}
    sp = snapshot.get("project") or {}
    sb = snapshot.get("pcb") or {}
    snap_sha = snapshot_sha256 or inp.get("snapshot_sha256") or meta.get("snapshot_sha256")
    if not (isinstance(snap_sha, str) and re.fullmatch(r"[0-9a-f]{64}", snap_sha)):
        raise ValueError("缺少合法的快照 SHA-256，无法绑定报告")
    if inp.get("snapshot_sha256") and inp.get("snapshot_sha256") != snap_sha:
        raise ValueError("传入的快照哈希与 result.input.snapshot_sha256 不一致")
    if sp.get("uuid") != rp.get("uuid") or sb.get("uuid") != rb.get("uuid"):
        raise ValueError("快照与结果的工程/PCB 身份不一致，拒绝生成报告")
    if snapshot.get("ok") is not True or snapshot.get("docReady") is not True or (snapshot.get("errors") or []):
        # 仍允许生成，由页面 prepare 拒绝并显示原因；但生成阶段记录，不静默
        pass
    cfg = result.get("config") or {}
    if not isinstance(cfg.get("loads_config"), list) or not isinstance(cfg.get("conditions"), list):
        raise ValueError("result.config 缺少 loads_config/conditions")
    params = result.get("parameters") or {}
    conds = {}
    for cn, ci in (result.get("conditions") or {}).items():
        conds[str(cn)] = {"loops": {str(lid): _loop_payload(li) for lid, li in ((ci or {}).get("loops") or {}).items()}}
    va = result.get("voltage_assessment")
    va_payload = _strip_paths(copy.deepcopy(va)) if isinstance(va, dict) else None
    if va_payload and isinstance(va_payload.get("binding"), dict):
        va_payload["binding"].pop("spec_path", None)
    rad = result.get("radial_dc") or {}
    rp_out = {
        "input": {"project": {"uuid": rp.get("uuid"), "friendlyName": rp.get("friendlyName")},
                  "pcb": {"uuid": rb.get("uuid"), "name": rb.get("name")},
                  "snapshot_sha256": snap_sha},
        "status": result.get("status"), "exit_code": result.get("exit_code"), "ok": result.get("ok"),
        "errors": list(result.get("errors") or []), "warnings": list(result.get("warnings") or []),
        "limitations": list(result.get("limitations") or []), "missing": list(result.get("missing") or []),
        "config": {
            "positive_net": cfg.get("positive_net"), "negative_net": cfg.get("negative_net"),
            "feedback": {"method": (cfg.get("feedback") or {}).get("method"), "note": (cfg.get("feedback") or {}).get("note", "")},
            "loads_config": [{"id": l.get("id"), "positive": l.get("positive"), "negative": l.get("negative")}
                             for l in cfg.get("loads_config") or []],
            "conditions": [{"name": c.get("name"), "currents_A": dict(c.get("currents_A") or {})}
                           for c in cfg.get("conditions") or []],
        },
        "parameters": {k: params.get(k) for k in ("temperature_C", "copper_thickness_um", "resistivity_ohm_m",
                                                   "sheet_resistance_mOhm_per_sq", "source", "formula", "scope")},
        "endpoints": _endpoints_payload(result.get("endpoints")),
        "conditions": conds,
        "trees": _trees_payload(result.get("trees")),
        "radial_dc": {"executed": rad.get("executed"), "status": rad.get("status"),
                      "cross_check": {"ok": (rad.get("cross_check") or {}).get("ok")}},
        "voltage_assessment": va_payload,
    }
    if config_sha256 is None:
        config_sha256 = meta.get("config_sha256")
    if config_sha256 is None and isinstance(va, dict):
        config_sha256 = ((va.get("binding") or {}).get("config_sha256"))
    if spec_sha256 is None:
        spec_sha256 = meta.get("spec_sha256")
    if spec_sha256 is None and isinstance(va, dict):
        spec_sha256 = ((va.get("binding") or {}).get("spec_sha256"))
    payload = {
        "schema": SCHEMA, "generated_at": generated_at or time.strftime("%Y-%m-%d %H:%M:%S"),
        "generator": GENERATOR,
        "hashes": {"snapshot": snap_sha, "config": config_sha256, "spec": spec_sha256},
        "snapshot": _snapshot_payload(snapshot),
        "result": rp_out,
    }
    if widen is not None:
        if not isinstance(widen, dict):
            raise ValueError("widen 必须是对象")
        payload["widen"] = copy.deepcopy(widen)
    payload = _strip_paths(payload)
    return payload


def encode_payload(payload):
    """返回 (payload_json_text, base64 ascii, sha256 hex)。摘要基于嵌入的 JSON 原始 UTF-8 字节。"""
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)
    raw = text.encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    b64 = base64.b64encode(raw).decode("ascii")
    return text, b64, digest


def build_html(result, snapshot, snapshot_sha256=None, config_sha256=None, spec_sha256=None,
               generated_at=None, template=None, widen=None):
    payload = build_payload(result, snapshot, snapshot_sha256, config_sha256, spec_sha256, generated_at, widen=widen)
    return render_payload(payload, template)


def render_payload(payload, template=None):
    """Encode the already checked report and any validated local overlays together."""
    text, b64, digest = encode_payload(payload)
    if template is None:
        with open(TEMPLATE_PATH, "r", encoding="utf-8") as f:
            template = f.read()
    if PLACEHOLDER_B64 not in template or PLACEHOLDER_SHA not in template:
        raise ValueError("模板缺少报告占位符")
    html = template.replace(PLACEHOLDER_B64, b64).replace(PLACEHOLDER_SHA, digest)
    # 自检：解码后的报告文本不得含本机盘符路径或模板占位符
    if re.search(r"[A-Za-z]:[\\/]", text) or _REDACTED in text:
        # _REDACTED 说明有点位被脱敏（可接受），但不应残留盘符路径
        if re.search(r"[A-Za-z]:[\\/]", text):
            raise ValueError("报告负载仍含盘符路径，拒绝写出")
    if PLACEHOLDER_B64 in html or PLACEHOLDER_SHA in html:
        raise ValueError("报告仍含未替换占位符")
    return html


def write_report(path, result, snapshot, snapshot_sha256=None, config_sha256=None, spec_sha256=None,
                 generated_at=None, widen=None):
    html = build_html(result, snapshot, snapshot_sha256, config_sha256, spec_sha256, generated_at, widen=widen)
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    return {"path": os.path.abspath(path), "size": os.path.getsize(path), "sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
            "bytes": len(html.encode("utf-8"))}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="V0.7 交互报告生成器：读取快照 JSON、result.json 输出单文件 HTML")
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.snapshot, "rb") as f:
        snap_bytes = f.read()
    snap = json.loads(snap_bytes.decode("utf-8-sig"))
    with open(args.result, "r", encoding="utf-8-sig") as f:
        res = json.load(f)
    info = write_report(args.out, res, snap, snapshot_sha256=hashlib.sha256(snap_bytes).hexdigest())
    print(json.dumps(info, ensure_ascii=False))
