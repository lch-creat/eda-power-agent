#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.6 负载端电压评估与单变量电流反求（离线集成层）。

复用：
  * verify/power_tree.py + verify/radial_adapter.py + verify/vendor/radial_dc/：V0.5 已验证的同一次分析结果
    （主分析状态、径向模型、原始 radial_dc 报告、交叉核对）；
  * verify/vendor/voltage36a/voltage.py（36A 原字节，evaluate(report, model, spec)）：数学核心，不重复开发。

本层职责：
  1. 输入/来源校验（非法参数 → INPUT_ERROR；源窗口、负载范围、反馈方式、provenance 必填）；
  2. 门禁：主分析必须 ok、交叉核对通过、报告与模型绑定一致、parameters.source 存在、反馈非远端采样、
     非多源/非树/关键电阻未知（否则 UNDETERMINED，并保留 V0.5 可核实的局部信息）；
  3. 调用 36A evaluate 得到逐工况电压窗口/余量/判定与单变量可行区间；
  4. 解释：正线压降/回流地抬升、分负载压降贡献与共用铜段、限制标签解码、条件上限与已知电流上限、
     当前电流上限违规核对；
  5. 独立工程结论（PASS / FAIL / UNDETERMINED / INPUT_ERROR）与 CLI 退出码（0 / 1 / 2 / 2），
     不与求解状态 COMPUTED 混同。

单位：evaluate 的输入输出沿用 SI（V、A、Ω）；本层 JSON 中数值字段以 _v/_mv/_a/_ohm 后缀标明单位；
CSV/文本摘要统一显示 mV / A。
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
V36A_FILE = os.path.join(HERE, "vendor", "voltage36a", "voltage.py")
SCHEMA = "voltreach.v06.voltage_assess.v1"
FEEDBACK_SUPPORTED = ("none", "local_pad")
FEEDBACK_KNOWN = ("none", "local_pad", "remote_sense")
EXIT_ENGINEERING = {"PASS": 0, "FAIL": 1, "UNDETERMINED": 2, "INPUT_ERROR": 2}
TOL = 1e-12
_V36A = {}


def _load_voltage36a():
    if "mod" not in _V36A:
        if not os.path.isfile(V36A_FILE):
            raise FileNotFoundError("缺少 36A 模块：%s" % V36A_FILE)
        spec = importlib.util.spec_from_file_location("voltreach_vendor_voltage36a", V36A_FILE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _V36A["mod"] = mod
    return _V36A["mod"]


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))


def _window(w, label, errors):
    """校验 [min,max] 电压窗口；与 36A window() 同口径：0<=min<=max 且 max>0。"""
    if not isinstance(w, (list, tuple)) or len(w) != 2:
        errors.append("%s 必须是 [下限, 上限] 两元素数组：%r" % (label, w))
        return None
    a, b = w
    if not _finite(a) or not _finite(b):
        errors.append("%s 含非有限/非数值：%r" % (label, w))
        return None
    a, b = float(a), float(b)
    if b <= 0 or a < 0 or a > b:
        errors.append("%s 窗口无效（需 0<=下限<=上限 且上限>0）：%r" % (label, w))
        return None
    return [a, b]


def _nonneg(x, label, errors):
    if not _finite(x) or float(x) < 0:
        errors.append("%s 必须是非负有限数值：%r" % (label, x))
        return None
    return float(x)


def _nonempty_str(x):
    return isinstance(x, str) and bool(x.strip())


def validate_spec(spec, load_ids=None, edge_ids=None):
    """校验并规范化 load spec。返回 (norm_for_36a, extra, errors)。不访问文件。"""
    errors = []
    if not isinstance(spec, dict):
        return None, None, ["load spec 必须是 JSON 对象"]
    # feedback
    fb = spec.get("feedback")
    if fb is None or (isinstance(fb, str) and not fb.strip()):
        errors.append("缺少 feedback（允许：none / local_pad / remote_sense；远端采样将给出未定）")
    elif not isinstance(fb, str) or fb not in FEEDBACK_KNOWN:
        errors.append("feedback 非法：%r（允许：none / local_pad / remote_sense）" % (fb,))
    # source window
    if "source_v" not in spec:
        errors.append("缺少 source_v（源端正负参考点之间的稳压窗口 [下限, 上限]，V）")
        source_v = None
    else:
        source_v = _window(spec.get("source_v"), "source_v", errors)
    # limits
    limits, limits_norm = spec.get("limits_v"), {}
    if not isinstance(limits, dict) or not limits:
        errors.append("缺少 limits_v（各负载端子间允许电压范围 {负载: [下限, 上限]}）")
    else:
        for lid, w in limits.items():
            if not isinstance(lid, str) or not lid.strip():
                errors.append("limits_v 含非法负载 id：%r" % (lid,))
                continue
            ww = _window(w, "limits_v[%s]" % lid, errors)
            if ww is not None:
                limits_norm[lid] = ww
        if load_ids is not None:
            miss = sorted(set(load_ids) - set(limits_norm))
            extra_k = sorted(set(limits) - set(load_ids))
            if miss:
                errors.append("limits_v 未覆盖负载：%s" % miss)
            if extra_k:
                errors.append("limits_v 含未知负载 id：%s" % extra_k)
    # vary
    vary = spec.get("vary")
    if not isinstance(vary, str) or not vary.strip():
        errors.append("缺少 vary（待调目标负载 id）")
        vary = None
    elif load_ids is not None and vary not in load_ids:
        errors.append("vary 不是已知负载 id：%r（负载：%s）" % (vary, sorted(load_ids)))
    # optional current limits
    source_max_a = spec.get("source_max_a")
    if source_max_a is not None:
        source_max_a = _nonneg(source_max_a, "source_max_a", errors)
    edge_max = spec.get("edge_max_a")
    edge_max_norm = {}
    if edge_max is not None:
        if not isinstance(edge_max, dict):
            errors.append("edge_max_a 必须是 {边ID: 安培上限} 对象")
        else:
            for eid, cap in edge_max.items():
                if not isinstance(eid, str) or not eid.strip():
                    errors.append("edge_max_a 含非法边 ID：%r" % (eid,))
                    continue
                c = _nonneg(cap, "edge_max_a[%s]" % eid, errors)
                if c is not None:
                    edge_max_norm[eid] = c
            if edge_ids is not None:
                unknown = sorted(set(edge_max_norm) - set(edge_ids))
                if unknown:
                    errors.append("edge_max_a 含模型不存在的边 ID：%s（V0.5 径向模型边 ID 见 radial_model.json）" % unknown)
    elif edge_max is not None:
        errors.append("edge_max_a 必须是 {边ID: 安培上限} 对象")
    # provenance
    prov = spec.get("provenance")
    prov_out = None
    if not isinstance(prov, dict):
        errors.append("缺少 provenance（需含 source_v / feedback_location / conditions / temperature_C / resistance_scope）")
    else:
        sv = prov.get("source_v")
        if not (_nonempty_str(sv) or (isinstance(sv, dict) and sv and all(_nonempty_str(k) for k in sv))):
            errors.append("provenance.source_v 缺失或无效（需非空说明：v0.2 或明确假设）")
        fl = prov.get("feedback_location")
        if not _nonempty_str(fl):
            errors.append("provenance.feedback_location 缺失或无效")
        elif isinstance(fb, str) and fl.strip() != fb.strip():
            errors.append("provenance.feedback_location=%r 与 feedback=%r 不一致" % (fl, fb))
        if not _nonempty_str(prov.get("conditions")):
            errors.append("provenance.conditions 缺失或无效（需说明适用条件）")
        if not _finite(prov.get("temperature_C")):
            errors.append("provenance.temperature_C 缺失或非有限数值")
        if not _nonempty_str(prov.get("resistance_scope")):
            errors.append("provenance.resistance_scope 缺失或无效（需说明电阻覆盖范围/未建模项）")
        prov_out = copy.deepcopy(prov)
    if errors:
        return None, None, errors
    norm = {"feedback": fb, "source_v": source_v, "limits_v": limits_norm, "vary": vary}
    if source_max_a is not None:
        norm["source_max_a"] = source_max_a
    if edge_max_norm or edge_max == {}:
        norm["edge_max_a"] = edge_max_norm
    extra = {"provenance": prov_out, "source_max_a": source_max_a, "edge_max_a": edge_max_norm if edge_max is not None else None,
             "has_current_limits": (source_max_a is not None) or bool(edge_max_norm)}
    return norm, extra, []


# ---------------------------------------------------------------------------
# 由 36A 输出解码 / 解释
# ---------------------------------------------------------------------------
def _model_edge_index(model):
    idx = {}
    for side_key, side in (("pos", "positive"), ("neg", "negative")):
        for e in (model.get("edges") or {}).get(side_key) or []:
            idx[str(e["id"])] = {"side": side, "edge": e}
    return idx


def _decode_constraint(tag, op, z, model, edge_idx, var):
    out = {"tag": tag, "op": op, "value_a": z, "kind": "other", "load": None, "edge_id": None,
           "edge_primitive_id": None, "side": None, "description": ""}
    if tag == "source":
        out["kind"] = "source_current_limit"
        out["description"] = "源总电流上限 source_max_a（扣除其他负载电流后）对 %s 电流的上界" % var
    elif tag.startswith("edge:"):
        eid = tag[5:]
        out["kind"] = "edge_current_limit"; out["edge_id"] = eid
        meta = edge_idx.get(eid)
        if meta:
            out["side"] = meta["side"]; out["edge_primitive_id"] = meta["edge"].get("original_id")
        out["description"] = "分段电流上限 edge_max_a[%s]（图元 %s，%s 侧）对 %s 电流的约束" % (
            eid, out["edge_primitive_id"], out["side"], var)
    elif tag.endswith(":min_v"):
        lid = tag[:-6]
        out.update({"kind": "load_lower_voltage", "load": lid,
                    "description": "负载 %s 端电压下限（source_v 下限 − 压降 ≥ limits_v 下限）" % lid})
    elif tag.endswith(":max_v"):
        lid = tag[:-len(":max_v")]
        out.update({"kind": "load_upper_voltage", "load": lid,
                    "description": "负载 %s 端电压上限（source_v 上限 − 压降 ≤ limits_v 上限）；形成目标电流下界" % lid})
    if op == "impossible":
        out["description"] = "约束冲突（固定负载已违规）：" + out["description"]
    return out


def _case_limits(spec_extra, model, var):
    return {"source_max_a": spec_extra.get("source_max_a"), "edge_max_a": spec_extra.get("edge_max_a") or {}}


def _interpret(raw, model, report, spec_norm, spec_extra, binding, local_evidence=None, provider="v05_snapshot"):
    if raw.get("status") == "UNDETERMINED":
        return _undetermined(raw.get("reason") or "36A UNDETERMINED", binding, spec_extra, local_evidence, provider)
    if raw.get("status") == "ERROR":
        return _input_error_from_spec(["36A evaluate 报错：%s" % raw.get("reason")], binding, spec_extra, provider)
    if raw.get("status") != "COMPUTED":
        return _undetermined("36A 返回未知状态：%r" % (raw.get("status"),), binding, spec_extra, local_evidence, provider)
    try:
        return _interpret_computed(raw, model, report, spec_norm, spec_extra, binding, local_evidence, provider)
    except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError) as exc:
        return _undetermined("集成层一致性检查失败：%s" % exc, binding, spec_extra, local_evidence, provider)


def _interpret_computed(raw, model, report, spec_norm, spec_extra, binding, local_evidence, provider):
    var = spec_norm["vary"]
    windows = spec_norm["limits_v"]
    src_low, src_high = spec_norm["source_v"]
    edge_idx = _model_edge_index(model)
    has_current_limits = bool(spec_extra.get("has_current_limits"))
    bound_basis = "voltage_plus_known_current_limits" if has_current_limits else "voltage_only_conditional"
    bound_label = ("电压+已知电流上限交集（已知上限由外部输入，不是热/载流签核）" if has_current_limits
                   else "条件上限（仅电压约束；不是安全载流值）")
    cases_out = {}
    case_verdicts = {}
    failed_loads, cur_violations, undetermined_cases = [], [], []

    for cn, case_raw in raw["cases"].items():
        currents = {k: float(v) for k, v in (model.get("cases") or {}).get(cn, {}).items()}
        if not currents:
            raise ValueError("模型缺少工况 %s 的电流" % cn)
        rep_case = report["cases"][cn]
        raw_loads = case_raw["loads"]
        loads_out = {}
        for lid in model["loads"]:
            enabled = currents.get(lid, 0.0) > 0.0
            rl = raw_loads[lid]
            if enabled:
                pos_edges = list(report["paths"]["pos"][lid])
                neg_edges = list(report["paths"]["neg"][lid])
                trail = pos_edges + neg_edges
                if len(trail) != len(set(trail)):
                    raise ValueError("负载 %s 路径含重复边" % lid)
                pos_drop = 0.0
                neg_drop = 0.0
                by_load = {o: 0.0 for o in model["loads"]}
                shared_segments = []
                slope = 0.0
                fixed_from_others = 0.0
                for eid in trail:
                    er = rep_case["edges"][eid]
                    if er.get("r_ohm") is None:
                        raise ValueError("边 %s 电阻未知" % eid)
                    r = float(er["r_ohm"]); ea = float(er["current_a"])
                    if abs(r * ea - float(er["drop_v"])) > 1e-9:
                        raise ValueError("边 %s 报告 drop_v 与 r*I 不一致" % eid)
                    d = r * ea
                    if eid in pos_edges:
                        pos_drop += d
                    else:
                        neg_drop += d
                    e_served = er["loads"]
                    if lid not in e_served:
                        raise ValueError("边 %s 不在负载 %s 的下游集合" % (eid, lid))
                    for o in e_served:
                        if o in by_load:
                            by_load[o] += r * currents.get(o, 0.0)
                    if var in e_served:
                        slope += r
                    # 36A fixed_drop_v = 目标电流为 0 时该负载的压降：所有非目标负载电流（含该负载自身）沿该边贡献；
                    # 目标也在该共用边上时既贡献斜率 r，也把其他负载的固定压降计入 d。
                    fixed_from_others += r * sum(currents[o] for o in e_served if o != var and o in currents)
                    if len(e_served) > 1:
                        em = (edge_idx.get(eid) or {}).get("edge") or {}
                        lm, wm = em.get("length_m"), em.get("width_m")
                        shared_segments.append({
                            "edge_id": eid, "primitive_id": er.get("original_id"), "side": "positive" if eid in pos_edges else "negative",
                            "layer": None,
                            "length_mil": (float(lm) / 25.4e-6) if _finite(lm) else None,
                            "width_mil": (float(wm) / 25.4e-6) if _finite(wm) else None,
                            "r_ohm": r, "served_loads": list(e_served), "current_a": ea, "drop_v": d, "class": "shared"})
                total = pos_drop + neg_drop
                if abs(total - float(rl["drop_v"])) > 1e-8:
                    raise ValueError("负载 %s 正+负压降 %.12g 与 36A drop_v %.12g 不一致" % (lid, total, rl["drop_v"]))
                if abs(slope - float(rl["slope_ohm"])) > 1e-10:
                    raise ValueError("负载 %s 斜率 %.12g 与 36A %.12g 不一致" % (lid, slope, rl["slope_ohm"]))
                if abs(fixed_from_others - float(rl["fixed_drop_v"])) > 1e-9:
                    raise ValueError("负载 %s 固定压降 %.12g 与 36A %.12g 不一致" % (lid, fixed_from_others, rl["fixed_drop_v"]))
                wlo, whi = rl["window_v"]
                if abs((src_low - total) - wlo) > 1e-9 or abs((src_high - total) - whi) > 1e-9:
                    raise ValueError("负载 %s 电压窗口与源窗口/压降不一致" % lid)
                other_effect = {o: by_load[o] for o in by_load if o != lid and currents.get(o, 0.0) != 0.0}
                loads_out[lid] = {
                    "enabled": True, "status": rl["status"],
                    "drop_v": float(rl["drop_v"]), "drop_mv": float(rl["drop_v"]) * 1000.0,
                    "positive_drop_v": pos_drop, "positive_drop_mv": pos_drop * 1000.0,
                    "return_rise_v": neg_drop, "return_rise_mv": neg_drop * 1000.0,
                    "terminal_window_v": [float(wlo), float(whi)],
                    "terminal_v_low": float(wlo), "terminal_v_high": float(whi),
                    "margin_low_v": float(rl["margin_low_v"]), "margin_high_v": float(rl["margin_high_v"]),
                    "margin_low_mv": float(rl["margin_low_v"]) * 1000.0, "margin_high_mv": float(rl["margin_high_v"]) * 1000.0,
                    "limits_v": list(windows[lid]),
                    "slope_ohm": float(rl["slope_ohm"]), "fixed_drop_v": float(rl["fixed_drop_v"]),
                    "drop_by_load_v": by_load, "other_loads_effect_v": other_effect,
                    "shared_segments": shared_segments,
                    "explain": "端电压 = 源端窗口 %.6g–%.6g V 减正线压降与回流抬升（各边只扣一次）；其他开启负载经共用段影响 %s" % (
                        src_low, src_high, ", ".join("%s %.3f mV" % (o, v * 1000.0) for o, v in other_effect.items()) or "无"),
                }
                if rl["status"] == "FAIL":
                    failed_loads.append({"case": cn, "load": lid, "drop_v": float(rl["drop_v"]),
                                         "margin_low_v": float(rl["margin_low_v"]), "margin_high_v": float(rl["margin_high_v"])})
            else:
                entry = {"enabled": False, "status": "OFF", "drop_v": None, "positive_drop_v": None, "return_rise_v": None,
                         "terminal_window_v": None, "margin_low_v": None, "margin_high_v": None,
                         "slope_ohm": float(rl.get("slope_ohm", 0.0)), "fixed_drop_v": float(rl.get("fixed_drop_v", 0.0))}
                if lid == var:
                    entry["note"] = "目标负载当前关断（0 A）；其开启可行性见 on_interval，不参与当前工况达标判定"
                    entry["target_assumed_on_status_at_current"] = rl.get("status")
                loads_out[lid] = entry

        # --- 单变量反求区间 ---
        inv = case_raw["on_interval"]
        now = float(case_raw["now_a"])  # 36A：now_a 在 case 级（on_interval 之外）
        feasible = inv["status"] != "NO_FEASIBLE_ON"
        constraints = [_decode_constraint(t, op, z, model, edge_idx, var) for t, op, z in inv["constraints"]]
        min_a = inv["min_a"]; max_a = inv["max_a"]
        binding_tags = list(inv.get("binding") or [])
        lower_binding = []
        if feasible and min_a is not None:
            lower_binding = [t for (t, op, z) in inv["constraints"] if op == "min" and abs(z - min_a) <= 1e-10]
        delta_min = (min_a - now) if (feasible and min_a is not None) else None
        inc_avail = max(0.0, max_a - now) if (feasible and max_a is not None) else None
        red_req = max(0.0, now - max_a) if (feasible and max_a is not None) else None
        need_inc = max(0.0, min_a - now) if (feasible and min_a is not None) else None
        impossible = [t for (t, op, z) in inv["constraints"] if op == "impossible"]
        if inv["status"] == "NO_FEASIBLE_ON":
            inv_note = "无可行正电流区间：约束冲突或固定负载/固定支路已超出限制%s" % (
                ("（impossible: %s）" % ", ".join(impossible)) if impossible else "")
        elif inv["status"] == "NO_FINITE_BOUND":
            inv_note = "给定模型未形成有限上界（无 max_a）；不代表可无限供电或安全，仅报条件结论"
        else:
            inv_note = "可行电流区间 [min_a, max_a] A（%s）；当前 %.6g A，距上限差 %.6g A%s" % (
                bound_label, now, (max_a - now) if max_a is not None else float("nan"),
                ("，距下限需增加 %.6g A" % need_inc) if (need_inc or 0) > 0 else "")
        inv_out = {
            "target": var, "now_a": now, "target_current_enabled": now > 0.0,
            "status": inv["status"], "feasible": feasible, "min_a": min_a, "max_a": max_a,
            "binding": binding_tags, "lower_binding": lower_binding,
            "binding_constraints": [c for c in constraints if c["tag"] in binding_tags],
            "lower_binding_constraints": [c for c in constraints if c["tag"] in lower_binding],
            "constraints": constraints, "impossible_constraints": impossible,
            "delta_to_max_a": inv.get("delta_to_max_a"), "delta_to_min_a": delta_min,
            "increase_available_a": inc_avail, "reduce_required_a": red_req, "need_increase_to_min_a": need_inc,
            "bound_basis": bound_basis, "bound_label": bound_label, "note": inv_note,
        }

        # --- 当前工况已知电流上限核对 ---
        total_i = sum(currents.values())
        edge_checks, violations = [], []
        src_cap = spec_extra.get("source_max_a")
        src_check = {"limit_a": src_cap, "current_a": total_i, "ok": None, "checked": src_cap is not None}
        if src_cap is not None:
            ok = total_i <= src_cap + 1e-12
            src_check["ok"] = ok
            if not ok:
                v = {"type": "source_current", "limit_a": src_cap, "current_a": total_i, "excess_a": total_i - src_cap}
                violations.append(v)
        emax = spec_extra.get("edge_max_a") or {}
        if emax:
            for eid in sorted(emax):
                cap = emax[eid]
                er = rep_case["edges"][eid]
                cur = float(er["current_a"])
                ok = cur <= cap + 1e-12
                meta = edge_idx.get(eid) or {}
                chk = {"edge_id": eid, "primitive_id": er.get("original_id"), "side": meta.get("side"),
                       "limit_a": cap, "current_a": cur, "ok": ok}
                edge_checks.append(chk)
                if not ok:
                    violations.append({"type": "edge_current", "edge_id": eid, "primitive_id": er.get("original_id"),
                                       "side": meta.get("side"), "limit_a": cap, "current_a": cur, "excess_a": cur - cap})
        for v in violations:
            cur_violations.append(dict(v, case=cn))
        cur_out = {"checked": src_cap is not None or bool(emax), "source": src_check, "edges": edge_checks,
                   "violations": violations,
                   "basis": "外部已知上限（source_max_a / edge_max_a）；仅用于交集与当前工况核对，不代表热/载流签核"}

        case_fail = any(loads_out[l].get("status") == "FAIL" for l in model["loads"] if loads_out[l].get("enabled")) or bool(violations)
        case_verdicts[cn] = "FAIL" if case_fail else "PASS"
        cases_out[cn] = {"loads": loads_out, "on_interval": inv_out, "current_limits": cur_out,
                         "case_verdict": case_verdicts[cn], "total_current_a": total_i,
                         "source_window_v": [src_low, src_high]}

    engineering = "FAIL" if "FAIL" in case_verdicts.values() else "PASS"
    verdict = {"engineering": engineering, "exit_code": EXIT_ENGINEERING[engineering], "solver_status": "COMPUTED",
               "case_verdicts": case_verdicts, "failed_loads": failed_loads, "current_limit_violations": cur_violations,
               "note": "COMPUTED 仅表示给定模型与输入下计算完成；工程结论以本 verdict 为准，不以求解状态代替合格判定。"}
    notes = [
        "源端窗口 source_v 施加在源正负参考点之间；正线压降与回流地抬升按路径边各扣一次，不重复扣除已含损失。",
        "电阻仅平面铜/冻结模型电阻；不含焊盘扩散、过孔孔壁、连接器接触、导线及热效应；不构成整机签核。",
        "反求只在给定源窗口、负载电压范围、模型电阻与（若给出的）已知电流上限内成立；固定其他负载电流不变。",
        ("本次未给 source_max_a / edge_max_a：反求上限是仅电压约束的条件上限，不是安全载流值。" if not has_current_limits
         else "本次给出外部已知电流上限（source_max_a / edge_max_a）：仅纳入交集并核对当前工况；这些上限本身未经本工具验证，亦非热/载流签核。"),
        "关闭的负载不参与当前工况达标判定；target 目标负载按“开启”假设求可行区间；min_a=0 仅表示正电流可趋近 0。",
    ]
    res = {"schema": SCHEMA, "status": "COMPUTED", "solver_status": "COMPUTED", "provider": provider,
           "unit_system": {"internal": "SI (V, A, ohm)", "display": "CSV/摘要用 mV / A / mΩ 标注", "length_in": "mil"},
           "binding": binding, "spec": {"feedback": spec_norm["feedback"], "source_v": [src_low, src_high],
                                        "limits_v": windows, "vary": var,
                                        "source_max_a": spec_extra.get("source_max_a"),
                                        "edge_max_a": spec_extra.get("edge_max_a") if spec_extra.get("edge_max_a") is not None else None,
                                        "provenance": spec_extra.get("provenance")},
           "fixed_parameters": binding.get("parameters"),
           "cases": cases_out, "verdict": verdict,
           "engineering_summary": {"engineering": engineering, "exit_code": EXIT_ENGINEERING[engineering],
                                   "case_verdicts": case_verdicts, "failed_loads": failed_loads,
                                   "current_limit_violations": cur_violations, "undetermined_cases": undetermined_cases},
           "local_evidence": local_evidence, "notes": notes, "newbie_summary": None}
    res["newbie_summary"] = _newbie_summary(res)
    return res


def _base_assessment(status, binding, spec_extra=None, provider="v05_snapshot", errors=None, reasons=None, local_evidence=None):
    engineering = "INPUT_ERROR" if status == "INPUT_ERROR" else "UNDETERMINED"
    out = {"schema": SCHEMA, "status": status, "solver_status": ("ERROR" if status == "INPUT_ERROR" else "UNDETERMINED"),
           "provider": provider, "unit_system": {"internal": "SI (V, A, ohm)", "display": "CSV/摘要用 mV / A / mΩ 标注", "length_in": "mil"},
           "binding": binding, "spec": None, "fixed_parameters": None, "cases": {},
           "errors": list(errors or []), "reasons": list(reasons or []),
           "verdict": {"engineering": engineering, "exit_code": EXIT_ENGINEERING[engineering], "solver_status": status,
                       "case_verdicts": {}, "failed_loads": [], "current_limit_violations": [],
                       "note": "输入错误：请求未评估" if status == "INPUT_ERROR" else "未能判定：证据不足或超出模型边界，停止完整电压/反求"},
           "engineering_summary": {"engineering": engineering, "exit_code": EXIT_ENGINEERING[engineering],
                                   "case_verdicts": {}, "failed_loads": [], "current_limit_violations": [],
                                   "undetermined_cases": []},
           "local_evidence": local_evidence, "notes": [], "newbie_summary": None}
    return out


def _input_error_from_spec(errors, binding, spec_extra=None, provider="v05_snapshot", local_evidence=None):
    out = _base_assessment("INPUT_ERROR", binding, spec_extra, provider, errors=errors, local_evidence=local_evidence)
    if spec_extra:
        out["notes"].append("spec 校验失败：请按 36 号开工单补齐 source_v / limits_v / vary / feedback / provenance。")
    return out


def _undetermined(reason, binding, spec_extra, local_evidence, provider="v05_snapshot"):
    out = _base_assessment("UNDETERMINED", binding, spec_extra, provider, reasons=[reason], local_evidence=local_evidence)
    out["notes"].append("主分析/证据门禁未满足，停止完整电压判定与反求；local_evidence 保留 V0.5 可核实的局部结果。")
    return out


# ---------------------------------------------------------------------------
# V0.5 结果门禁与绑定
# ---------------------------------------------------------------------------
def _binding_from_result(result, spec_norm, spec_extra, spec_path=None, spec_sha256=None):
    inp = result.get("input") or {}
    meta = result.get("meta") or {}
    proj = inp.get("project") or {}
    pcb = inp.get("pcb") or {}
    ep = result.get("endpoints") or {}
    rad = result.get("radial_dc") or {}
    params = result.get("parameters") or {}
    b = {
        "provider": "v05_snapshot",
        "project": {"uuid": proj.get("uuid"), "friendlyName": proj.get("friendlyName"), "name": proj.get("name")},
        "pcb": {"uuid": pcb.get("uuid"), "name": pcb.get("name")},
        "snapshot_sha256": inp.get("snapshot_sha256") or meta.get("snapshot_sha256"),
        "config_sha256": meta.get("config_sha256"),
        "spec_sha256": spec_sha256, "spec_path": spec_path,
        "endpoints": {"source": {"positive": (ep.get("source_positive") or {}).get("ref"),
                                 "negative": (ep.get("source_negative") or {}).get("ref"),
                                 "positive_net": (result.get("config") or {}).get("positive_net"),
                                 "negative_net": (result.get("config") or {}).get("negative_net")},
                      "loads": {lid: {"positive": (d.get("positive") or {}).get("ref"), "negative": (d.get("negative") or {}).get("ref")}
                                for lid, d in (ep.get("loads") or {}).items()}},
        "units": {"source_v": "V", "limits_v": "V", "currents": "A", "edge_resistance": "ohm", "length": "mil"},
        "conditions": [{"name": c.get("name"), "currents_A": c.get("currents_A")} for c in (result.get("config") or {}).get("conditions") or []],
        "parameters": {"source": params.get("source"), "temperature_C": params.get("temperature_C"),
                       "copper_thickness_um": params.get("copper_thickness_um"),
                       "resistivity_ohm_m": params.get("resistivity_ohm_m"),
                       "sheet_resistance_mOhm_per_sq": params.get("sheet_resistance_mOhm_per_sq"),
                       "scope": params.get("scope")},
        "main_status": result.get("status"), "main_exit_code": result.get("exit_code"),
        "radial": {"executed": rad.get("executed"), "status": rad.get("status"),
                   "cross_check_ok": (rad.get("cross_check") or {}).get("ok"),
                   "vendor_sha256": rad.get("vendor_sha256")},
        "voltage36a_sha256": _sha256_file(V36A_FILE) if os.path.isfile(V36A_FILE) else None,
        "feedback": {"config_method": ((result.get("config") or {}).get("feedback") or {}).get("method"),
                     "spec_method": (spec_norm or {}).get("feedback") if spec_norm else None},
    }
    return b


def _local_evidence(result):
    ep = None
    try:
        rows = []
        for b in result.get("branch_rows") or []:
            rows.append({"side": b.get("side"), "class": b.get("class"), "served_loads": b.get("served_loads"),
                         "length_mil": b.get("length_mil"), "width_mil": b.get("width_mil"),
                         "resistance_mOhm": b.get("resistance_mOhm"), "copper_resistance_mOhm": b.get("copper_resistance_mOhm"),
                         "resistance_complete": b.get("resistance_complete"), "via_count": b.get("via_count"),
                         "unresolved": b.get("unresolved"),
                         "per_condition": {cn: {"current_A": pc.get("current_A"), "drop_mV": pc.get("drop_mV"),
                                                "loss_mW": pc.get("loss_mW"), "copper_drop_mV": pc.get("copper_drop_mV")}
                                           for cn, pc in (b.get("per_condition") or {}).items()}})
        loops = {}
        for cn, ci in (result.get("conditions") or {}).items():
            loops[cn] = {ld: {"enabled": li.get("enabled"), "complete": li.get("complete"),
                              "loop_drop_mV": li.get("loop_drop_mV"), "positive_side_drop_mV": li.get("positive_side_drop_mV"),
                              "negative_side_drop_mV": li.get("negative_side_drop_mV"),
                              "unresolved": li.get("unresolved"), "reason": li.get("reason")}
                         for ld, li in (ci.get("loops") or {}).items()}
        ep = {"main_status": result.get("status"), "main_exit_code": result.get("exit_code"),
              "errors": result.get("errors") or [], "limitations": result.get("limitations") or [],
              "missing": result.get("missing") or [], "warnings": result.get("warnings") or [],
              "branch_rows": rows, "loops": loops,
              "note": "主分析未满足 V0.6 完整求解前提；以上为 V0.5 已算出且可核实的局部结果，未据此给出负载端电压/反求结论。"}
    except Exception as exc:  # 局部证据构造应尽量不抛
        ep = {"main_status": result.get("status"), "main_exit_code": result.get("exit_code"),
              "errors": result.get("errors") or [], "note": "局部证据构造异常：%s" % exc}
    return ep


def _radial_report_consistent(stored, fresh):
    """比较存储报告与按同一 model 重新 solve 的报告（求解结果确定性校验）。"""
    if not isinstance(stored, dict) or not isinstance(fresh, dict):
        return "missing_report", None
    if stored.get("status") != fresh.get("status") or fresh.get("status") != "OK":
        return "status_mismatch:%r/%r" % (stored.get("status"), fresh.get("status")), None
    if (stored.get("unknown") or []) or (fresh.get("unknown") or []):
        return "unknown_edges_present", None
    if stored.get("paths") != fresh.get("paths"):
        return "paths_mismatch", None
    sc, fc = stored.get("cases") or {}, fresh.get("cases") or {}
    if set(sc) != set(fc):
        return "cases_mismatch", None
    maxdiff = 0.0
    for cn in fc:
        a, b = sc[cn], fc[cn]
        if set(a.get("edges") or {}) != set(b.get("edges") or {}):
            return "edge_set_mismatch:%s" % cn, None
        for eid, ea in a["edges"].items():
            eb = b["edges"][eid]
            for k in ("current_a", "drop_v", "loss_w", "r_ohm"):
                va, vb = ea.get(k), eb.get(k)
                if (va is None) != (vb is None):
                    return "edge_%s_%s_null_mismatch:%s" % (eid, k, cn), None
                if va is not None:
                    d = abs(float(va) - float(vb)); maxdiff = max(maxdiff, d)
                    if d > 1e-12:
                        return "edge_%s_%s_diff:%s" % (eid, k, cn), None
        if set(a.get("loads") or {}) != set(b.get("loads") or {}):
            return "load_set_mismatch:%s" % cn, None
        for ld, la in a["loads"].items():
            lb = b["loads"][ld]
            if bool(la.get("enabled")) != bool(lb.get("enabled")):
                return "load_enabled_mismatch:%s/%s" % (cn, ld), None
            va, vb = la.get("drop_v"), lb.get("drop_v")
            if (va is None) != (vb is None):
                return "load_drop_null_mismatch:%s/%s" % (cn, ld), None
            if va is not None:
                d = abs(float(va) - float(vb)); maxdiff = max(maxdiff, d)
                if d > 1e-12:
                    return "load_drop_diff:%s/%s" % (cn, ld), None
        if abs(float(a.get("known_loss_w") or 0.0) - float(b.get("known_loss_w") or 0.0)) > 1e-12:
            return "known_loss_diff:%s" % cn, None
    return None, maxdiff


def assess_v06(result, spec, spec_path=None, spec_sha256=None):
    """V0.5 分析结果（同一次）+ load spec → V0.6 评估。不访问 EDA；只读 result 与 36A/vendored radial_dc。"""
    rad = result.get("radial_dc") if isinstance(result, dict) else None
    model_avail = isinstance(rad, dict) and isinstance(rad.get("model"), dict)
    load_ids = set((rad.get("model") or {}).get("loads", {}).keys()) if model_avail else set((result.get("endpoints") or {}).get("loads", {}).keys()) if isinstance(result, dict) else None
    edge_ids = set(_model_edge_index(rad["model"]).keys()) if model_avail else None
    norm, extra, errors = validate_spec(spec, load_ids or None, edge_ids)
    binding = _binding_from_result(result if isinstance(result, dict) else {}, norm, extra, spec_path, spec_sha256)
    if errors:
        return _input_error_from_spec(errors, binding, extra, "v05_snapshot", _local_evidence(result if isinstance(result, dict) else {}))
    if not isinstance(result, dict):
        return _input_error_from_spec(["V0.5 分析结果不是对象"], binding, extra)
    st = result.get("status")
    if st == "input_error":
        return _input_error_from_spec(["V0.5 主分析输入错误：%s" % "; ".join(result.get("errors") or [])], binding, extra,
                                      "v05_snapshot", _local_evidence(result))
    local = _local_evidence(result)
    # 1) 主分析状态门禁：不得用 radial OK 覆盖主分析非 ok（冲突/缺项/未定/断路/不支持）
    if st != "ok":
        reasons = ["main_analysis_%s" % st]
        return _undetermined("; ".join(reasons + list(result.get("errors") or [])[:2]), binding, extra, local)
    # 2) 绑定与来源
    if not _nonempty_str(binding.get("snapshot_sha256")) or not _nonempty_str(binding.get("config_sha256")):
        return _undetermined("missing_provenance:snapshot/config_sha256（分析结果未绑定快照/配置指纹）", binding, extra, local)
    if not binding["project"].get("uuid") or not binding["pcb"].get("uuid"):
        return _undetermined("missing_provenance:project/pcb_uuid", binding, extra, local)
    if not _nonempty_str((result.get("parameters") or {}).get("source")):
        return _undetermined("missing_provenance:parameters.source（V0.5 配置未注明铜参数来源）", binding, extra, local)
    # 3) 反馈方式
    cfg_fb = ((result.get("config") or {}).get("feedback") or {}).get("method")
    spec_fb = norm["feedback"]
    if spec_fb not in FEEDBACK_SUPPORTED or cfg_fb not in FEEDBACK_SUPPORTED:
        return _undetermined("feedback_unsupported:cfg=%r,spec=%r（远端采样/未知反馈位置未建模，停止完整反求）" % (cfg_fb, spec_fb),
                             binding, extra, local)
    if spec_fb != cfg_fb:
        return _input_error_from_spec(["feedback 不一致：spec=%r 与 V0.5 配置 feedback.method=%r 不符" % (spec_fb, cfg_fb)],
                                      binding, extra, "v05_snapshot", local)
    # 4) radial 门禁、报告-模型绑定与交叉验证
    if not isinstance(rad, dict) or not rad.get("executed") or rad.get("status") != "OK" or rad.get("report") is None or not model_avail:
        return _undetermined("radial_gate_failed: radial_dc 未执行或非 OK", binding, extra, local)
    if (rad.get("cross_check") or {}).get("ok") is not True:
        return _undetermined("cross_check_failed: V0.5 交叉核对未通过", binding, extra, local)
    model = rad["model"]
    if model.get("complete") is not True or model.get("source_count") != 1:
        return _undetermined("model_incomplete: complete/source_count 不满足", binding, extra, local)
    try:
        dc = __import__("radial_adapter").load_radial_dc()
        fresh = dc.solve(copy.deepcopy(model))
    except Exception as exc:
        return _undetermined("radial_resolve_failed:%s" % exc, binding, extra, local)
    problem, maxdiff = _radial_report_consistent(rad.get("report"), fresh)
    if problem:
        return _undetermined("radial_report_mismatch:%s" % problem, binding, extra, local)
    binding["radial_report_recheck"] = {"status": fresh.get("status"), "max_abs_diff": maxdiff,
                                        "note": "按同一模型重新调用 radial_dc.solve 与存档报告逐项一致"}
    # 与 V0.5 主分析条件环路压降互核（再次确认使用同一次结果）
    try:
        for cn, fc in fresh["cases"].items():
            li = ((result.get("conditions") or {}).get(cn) or {}).get("loops") or {}
            for ld, lv in fc["loads"].items():
                if lv["enabled"]:
                    loop = (li.get(ld) or {}).get("loop_drop_mV")
                    if loop is None or abs(loop - lv["drop_v"] * 1000.0) > 1e-6:
                        return _undetermined("main_radial_mismatch:%s/%s" % (cn, ld), binding, extra, local)
    except Exception as exc:
        return _undetermined("main_radial_check_failed:%s" % exc, binding, extra, local)
    # 5) 36A evaluate
    try:
        vmod = _load_voltage36a()
        raw = vmod.evaluate(copy.deepcopy(fresh), copy.deepcopy(model), copy.deepcopy(norm))
    except Exception as exc:
        return _undetermined("voltage36a_exception:%s" % exc, binding, extra, local)
    return _interpret(raw, model, fresh, norm, extra, binding, local, "v05_snapshot")


def assess_model(model, spec, provider="analytic_model"):
    """直接用给定径向模型（36A 约定的 model）评估；用于解析样例/零共阻等非快照场景。"""
    if not isinstance(model, dict):
        return _input_error_from_spec(["model 不是对象"], {"provider": provider}, None, provider)
    loads = set((model.get("loads") or {}).keys())
    edges = set(_model_edge_index(model).keys())
    norm, extra, errors = validate_spec(spec, loads, edges)
    binding = {"provider": provider, "source_count": model.get("source_count"),
               "loads": sorted(loads), "edges": sorted(edges), "cases": sorted((model.get("cases") or {}).keys()),
               "units": {"voltage": "V", "current": "A", "resistance": "ohm"},
               "voltage36a_sha256": _sha256_file(V36A_FILE) if os.path.isfile(V36A_FILE) else None}
    if errors:
        return _input_error_from_spec(errors, binding, extra, provider)
    if norm["feedback"] not in FEEDBACK_SUPPORTED:
        return _undetermined("feedback_unsupported:%s（远端采样未建模）" % norm["feedback"], binding, extra, None, provider)
    if model.get("complete") is not True or model.get("source_count") != 1:
        return _undetermined("model_incomplete: complete/source_count 不满足", binding, extra, None, provider)
    # 独立的分析模型不经 V0.5 快照：仍检查所有边电阻已知（无 None）
    for side in ("pos", "neg"):
        for e in (model.get("edges") or {}).get(side) or []:
            if e.get("r_ohm") is None:
                return _undetermined("edge_resistance_unknown:%s" % e.get("id"), binding, extra, None, provider)
    try:
        dc = __import__("radial_adapter").load_radial_dc()
        report = dc.solve(copy.deepcopy(model))
        if report.get("status") != "OK":
            return _undetermined("radial_status_%s:%s" % (report.get("status"), report.get("reason")), binding, extra, None, provider)
        raw = _load_voltage36a().evaluate(report, copy.deepcopy(model), copy.deepcopy(norm))
    except Exception as exc:
        return _undetermined("evaluate_exception:%s" % exc, binding, extra, None, provider)
    return _interpret(raw, model, report, norm, extra, binding, None, provider)


# ---------------------------------------------------------------------------
# 文本摘要与 CSV 行（纯函数）
# ---------------------------------------------------------------------------
def _fmt_v(v):
    return "—" if v is None else "%.6f V" % v


def _fmt_mv(v):
    return "—" if v is None else "%+.3f mV" % v


def _fmt_a(v):
    return "—" if v is None else "%.6f A" % v


def _load_verdict_text(ld):
    if ld.get("status") == "OFF":
        return "关断（不判定）"
    if ld.get("status") == "PASS":
        worst = min(ld["margin_low_v"], ld["margin_high_v"])
        return "合格（最小余量 %+.3f mV）" % (worst * 1000.0)
    if ld["margin_low_v"] < 0:
        return "不合格：低于电压下限 %.3f mV" % (-ld["margin_low_v"] * 1000.0)
    return "不合格：高于电压上限 %.3f mV" % (-ld["margin_high_v"] * 1000.0)


def _newbie_summary(a):
    lines = []
    if a["status"] == "COMPUTED":
        prov = (a.get("spec") or {}).get("provenance") or {}
        sv = (a.get("spec") or {}).get("source_v") or [None, None]
        lines.append("源端参考电压 %.3f–%.3f V（%s）；电阻范围：%s；温度 %s°C；反馈：%s。" % (
            sv[0], sv[1], prov.get("source_v"), prov.get("resistance_scope"), prov.get("temperature_C"),
            (a.get("spec") or {}).get("feedback")))
        for cn, c in a["cases"].items():
            parts = []
            for lid, ld in c["loads"].items():
                if not ld.get("enabled"):
                    parts.append("%s 关断（不判定）" % lid)
                else:
                    lo, hi = ld["terminal_window_v"]
                    if abs(hi - lo) < 1e-12:
                        parts.append("%s 端 %.4f V，%s" % (lid, lo, _load_verdict_text(ld)))
                    else:
                        parts.append("%s 端 %.4f–%.4f V，%s" % (lid, lo, hi, _load_verdict_text(ld)))
            txt = "【%s】工程=%s：%s。" % (cn, c["case_verdict"], "；".join(parts))
            # 其他负载影响（指明哪些共用铜段）
            for lid, ld in c["loads"].items():
                if ld.get("enabled") and ld.get("other_loads_effect_v"):
                    effs = []
                    for o, v in ld["other_loads_effect_v"].items():
                        if v > 0:
                            segs = [s["edge_id"] + (("/" + s["primitive_id"]) if s.get("primitive_id") else "")
                                    for s in (ld.get("shared_segments") or []) if o in s["served_loads"]]
                            effs.append("%s 经共用铜 %s 使 %s 多掉压 %.3f mV" % (o, ",".join(segs) or "—", lid, v * 1000.0))
                    if effs:
                        txt += "；".join(effs) + "。"
            lines.append(txt)
            inv = c["on_interval"]
            tg = inv["target"]
            if inv["status"] == "NO_FEASIBLE_ON":
                lines.append("  只调 %s：当前 %.4g A，无可行正电流区间（约束冲突或固定负载/支路已超限），需先解决固定部分违规。"
                             % (tg, inv["now_a"]))
            elif inv["status"] == "NO_FINITE_BOUND":
                lo = inv["min_a"]
                lines.append("  只调 %s：当前 %.4g A，给定模型没有有限上限%s；这不代表可以无限供电，也不是安全载流值。"
                             % (tg, inv["now_a"], ("，且需至少 %.4f A 才满足下限" % lo) if (lo or 0) > 0 else ""))
            else:
                seg = "  只调 %s：当前 %.4g A，可行区间 [%.6f, %.6f] A（%s）" % (tg, inv["now_a"], inv["min_a"], inv["max_a"], inv["bound_label"])
                if inv["reduce_required_a"] and inv["reduce_required_a"] > 0:
                    seg += "；当前已超上限，至少减少 %.6f A 才到电压边界（此时余量为 0）" % inv["reduce_required_a"]
                elif inv["increase_available_a"] is not None:
                    seg += "；距上限还可增加 %.6f A" % inv["increase_available_a"]
                if inv["need_increase_to_min_a"] and inv["need_increase_to_min_a"] > 0:
                    seg += "；若开启/运行还需至少增至下限 %.6f A（距下限 +%.6f A）" % (inv["min_a"], inv["need_increase_to_min_a"])
                if inv["binding"]:
                    seg += "；先触限：%s" % ", ".join(inv["binding"])
                lines.append(seg + "。")
        ev = a.get("engineering_summary") or {}
        lines.append("工程汇总：%s（退出码 %d）；不合格负载 %d 个，当前电流上限违规 %d 项。" % (
            ev.get("engineering"), ev.get("exit_code", 2), len(ev.get("failed_loads") or []),
            len(ev.get("current_limit_violations") or [])))
    elif a["status"] == "UNDETERMINED":
        lines.append("未能完成完整电压/反求评估（UNDETERMINED，退出码 2）。")
        for r in a.get("reasons") or []:
            lines.append("  原因: " + str(r))
        le = a.get("local_evidence") or {}
        lines.append("  保留 V0.5 局部信息：主分析状态=%s，错误/限制=%s；分支聚合 %d 段；工况 %s。" % (
            le.get("main_status"), (le.get("errors") or le.get("limitations") or [])[:2],
            len(le.get("branch_rows") or []), sorted((le.get("loops") or {}).keys())))
    else:
        lines.append("输入错误（INPUT_ERROR，退出码 2）：请求未评估。")
        for e in a.get("errors") or []:
            lines.append("  问题: " + str(e))
    return "\n".join(lines)


def summarize_v06(a):
    out = []
    v = a.get("verdict") or {}
    label = {"COMPUTED": "COMPUTED", "UNDETERMINED": "UNDETERMINED", "INPUT_ERROR": "INPUT_ERROR"}.get(a.get("status"), a.get("status"))
    out.append("[V0.6 负载电压与电流反求] 求解状态=%s | 工程汇总=%s | 退出码=%s" % (
        label, v.get("engineering"), v.get("exit_code", EXIT_ENGINEERING.get(v.get("engineering"), 2))))
    if a.get("status") == "COMPUTED":
        b = a.get("binding") or {}
        out.append("绑定：project=%s pcb=%s | snapshot=%s | config=%s | spec=%s" % (
            (b.get("project") or {}).get("uuid"), (b.get("pcb") or {}).get("uuid"),
            (b.get("snapshot_sha256") or "—")[:16], (b.get("config_sha256") or "—")[:16], (b.get("spec_sha256") or "—")[:16]))
        for cn, c in a["cases"].items():
            out.append("工况 %s（工程=%s，总电流 %.6g A，源窗口 %s–%s V）：" % (
                cn, c["case_verdict"], c["total_current_a"], c["source_window_v"][0], c["source_window_v"][1]))
            for lid, ld in c["loads"].items():
                if not ld.get("enabled"):
                    extra = ""
                    if ld.get("target_assumed_on_status_at_current"):
                        extra = "（目标负载；开启可行性见反求）"
                    out.append("  %s: 关断，不判电压%s" % (lid, extra))
                    continue
                lo, hi = ld["terminal_window_v"]
                out.append("  %s: %s | 端电压 %s%s | 正线压降 %.3f mV，回流地抬升 %.3f mV，总压降 %.3f mV | 下限余量 %s，上限余量 %s%s" % (
                    lid, _load_verdict_text(ld),
                    ("%.6f V" % lo) if abs(hi - lo) < 1e-12 else ("%.6f–%.6f V" % (lo, hi)),
                    "" if abs(hi - lo) < 1e-12 else "",
                    ld["positive_drop_mv"], ld["return_rise_mv"], ld["drop_mv"],
                    _fmt_mv(ld["margin_low_mv"]), _fmt_mv(ld["margin_high_mv"]),
                    ("；其他负载影响: " + ", ".join("%s %.3f mV" % (o, x * 1000.0) for o, x in ld["other_loads_effect_v"].items()))
                    if ld["other_loads_effect_v"] else ""))
            inv = c["on_interval"]
            out.append("  反求 %s：状态=%s | min=%s max=%s | 当前=%s | 差上限=%s 距下限=%s | 可增=%s 需减=%s 需增至下限=%s | 触限=%s | 边限=%s" % (
                inv["target"], inv["status"], _fmt_a(inv["min_a"]), _fmt_a(inv["max_a"]), _fmt_a(inv["now_a"]),
                _fmt_a(inv["delta_to_max_a"]), _fmt_a(inv["delta_to_min_a"]), _fmt_a(inv["increase_available_a"]),
                _fmt_a(inv["reduce_required_a"]), _fmt_a(inv["need_increase_to_min_a"]),
                ",".join(inv["binding"]) or "—", ",".join(inv["lower_binding"]) or "—"))
            out.append("    约束: " + "；".join("%s(%s, z=%s)" % (x["tag"], x["op"], _fmt_a(x["value_a"])) for x in inv["constraints"]))
            cl = c["current_limits"]
            if cl["checked"]:
                out.append("    当前电流上限核对: %s" % ("全部合规" if not cl["violations"] else "违规 " + str(cl["violations"])))
            else:
                out.append("    当前电流上限：未提供 source_max_a / edge_max_a；上述反求上限仅为条件上限（非安全载流）")
        out.append("说明：")
        for n in a.get("notes") or []:
            out.append("  - " + n)
    out.append("新手摘要：")
    for ln in (a.get("newbie_summary") or "").splitlines() or _newbie_summary(a).splitlines():
        out.append("  " + ln)
    return "\n".join(out) + "\n"


def voltage_tables(a):
    """生成电压表/反求表/约束表/共用段表行（CSV 用）。"""
    load_rows, inv_rows, con_rows, shared_rows = [], [], [], []
    if a.get("status") != "COMPUTED":
        return load_rows, inv_rows, con_rows, shared_rows
    for cn, c in a["cases"].items():
        for lid, ld in c["loads"].items():
            if ld.get("enabled"):
                w = ld["terminal_window_v"]
                lo, hi = w
                disc = abs(hi - lo) < 1e-12
                oth = "; ".join("%s:+%.3fmV" % (o, v * 1000.0) for o, v in ld["other_loads_effect_v"].items())
                shr = "; ".join("%s(%s)" % (s["edge_id"], "+".join(s["served_loads"])) for s in ld["shared_segments"])
                load_rows.append([cn, lid, "是", ld["status"], "%.6f" % lo, "%.6f" % hi,
                                  "%.3f" % (ld["positive_drop_v"] * 1000.0), "%.3f" % (ld["return_rise_v"] * 1000.0),
                                  "%.3f" % (ld["drop_v"] * 1000.0), "%.3f" % (ld["margin_low_v"] * 1000.0),
                                  "%.3f" % (ld["margin_high_v"] * 1000.0), "%.9f" % ld["slope_ohm"], oth, shr, ""])
                for s in ld["shared_segments"]:
                    shared_rows.append([cn, lid, s["edge_id"], s.get("primitive_id") or "", s["side"], "",
                                        "" if s.get("length_mil") is None else "%.3f" % s["length_mil"],
                                        "" if s.get("width_mil") is None else "%.3f" % s["width_mil"],
                                        "%.6f" % s["r_ohm"], "+".join(s["served_loads"]), "%.6f" % s["current_a"],
                                        "%.6f" % (s["drop_v"] * 1000.0), s["class"]])
            else:
                note = "目标负载当前关断" if lid == c["on_interval"]["target"] else "关断"
                load_rows.append([cn, lid, "否", "OFF", "", "", "", "", "", "", "", "", "", "", note])
        inv = c["on_interval"]
        inv_rows.append([cn, inv["target"], "%.6f" % inv["now_a"], "是" if inv["target_current_enabled"] else "否",
                         inv["status"], inv["bound_basis"],
                         "" if inv["min_a"] is None else "%.9f" % inv["min_a"],
                         "" if inv["max_a"] is None else "%.9f" % inv["max_a"],
                         ",".join(inv["binding"]), ",".join(inv["lower_binding"]),
                         "" if inv["delta_to_max_a"] is None else "%.9f" % inv["delta_to_max_a"],
                         "" if inv["delta_to_min_a"] is None else "%.9f" % inv["delta_to_min_a"],
                         "" if inv["increase_available_a"] is None else "%.9f" % inv["increase_available_a"],
                         "" if inv["reduce_required_a"] is None else "%.9f" % inv["reduce_required_a"],
                         "" if inv["need_increase_to_min_a"] is None else "%.9f" % inv["need_increase_to_min_a"],
                         inv["note"]])
        for x in inv["constraints"]:
            con_rows.append([cn, inv["target"], x["tag"], x["kind"], x["op"],
                             "" if x["value_a"] is None else "%.9f" % x["value_a"],
                             x.get("load") or "", x.get("edge_id") or "", x.get("edge_primitive_id") or "", x["description"]])
    return load_rows, inv_rows, con_rows, shared_rows


V06_LOAD_HEADER = ["工况", "负载", "是否开启", "判定", "端电压低_V", "端电压高_V",
                   "正线压降_mV", "回流地抬升_mV", "总压降_mV", "下限余量_mV", "上限余量_mV", "目标斜率_Ohm",
                   "其他负载影响", "共用段", "备注"]
V06_INV_HEADER = ["工况", "目标负载", "当前电流_A", "当前是否开启", "区间状态", "边界依据", "最小可行电流_A", "最大可行电流_A",
                  "触限上限", "触限下限", "距上限差_A", "距下限差_A", "可增加_A", "需减少_A", "需增至下限_A", "说明"]
V06_CON_HEADER = ["工况", "目标负载", "标签", "类型", "操作", "数值_A", "关联负载", "关联边ID", "关联图元ID", "说明"]
V06_SHARED_HEADER = ["工况", "负载", "边ID", "图元ID", "侧", "层", "长_mil", "宽_mil", "电阻_Ohm", "服务负载", "电流_A",
                     "该段压降_mV", "类别"]
