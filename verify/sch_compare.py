#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.3 原理图网表比较器（结构化比较，不依赖网络名、视觉或截图）。

核心口径
--------
* 按「位号.脚号」归组实际连通集合（partition），与受控拓扑的期望集合比较；
  不依赖网络名字、导线数量或电源符号数量。
* 无极性两端器件（C1 C2 C3 C4 L1 R1 R2）允许同器件两端互换后再比较；
  IC（U1）与接口（J1 J2 J3）不允许换脚；上臂/下臂角色由期望集合确定，不因换名放宽。
* 比较失败时给出可定位的诊断：哪些期望网络被合并/拆分、哪个引脚缺失/多出/接错到哪个网络。
* ERC（SCH_Drc）是独立通道：无论是否通过都原样列出 error / warn 条目，不隐藏、不擅自放过。
* 还负责：保存前 vs 重开后两份快照的一致性、原理图属性与计算输入一致性、反例网表副本生成。
"""
from __future__ import annotations

import copy
import json
import re

# ---------------------------------------------------------------------------
# 网表视图
# ---------------------------------------------------------------------------
class NetlistView:
    """统一的网表投影：位号 -> 属性、位号.脚号 -> 网络键；输出端子（未连接）不计入网络分组。"""

    def __init__(self, source, pin_net=None, props=None, pin_names=None, net_names=None, raw=None):
        self.source = source
        self.pin_net = dict(pin_net or {})          # "R1.2" -> 网络键(str) 或 None
        self.props = dict(props or {})              # "R1" -> {属性: 值}
        self.pin_names = dict(pin_names or {})      # "U1.1" -> 符号引脚名
        self.net_names = dict(net_names or {})      # 网络键 -> 原始网络名
        self.raw = raw

    def pins(self):
        return set(self.pin_net)

    def components(self):
        return set(self.props)

    def groups(self):
        """返回 {网络键: frozenset(引脚)}，只含 >=2 个引脚的真实连接组；单点与 None 视为悬空。"""
        buckets = {}
        for pin, net in self.pin_net.items():
            if net is None or net == "":
                continue
            buckets.setdefault(net, set()).add(pin)
        return {k: frozenset(v) for k, v in buckets.items() if len(v) >= 2}

    def open_pins(self):
        grouped = set()
        for g in self.groups().values():
            grouped |= set(g)
        return frozenset(set(self.pin_net) - grouped)

    def signature(self):
        """与网络名无关的连通划分签名。"""
        return frozenset(self.groups().values())


def _clean_net_name(name):
    return (name or "").strip()


# ---------------------------------------------------------------------------
# Protel2 文本网表解析
# ---------------------------------------------------------------------------
def parse_protel2(text):
    """解析 EDA 导出的 Protel2 网表文本（含元件描述块 [ ... ] 与网络块 ( ... )）。"""
    if not isinstance(text, str):
        raise ValueError("Protel2 网表必须是字符串")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    pins = {}
    net_names = {}
    designators = set()
    i, n = 0, len(lines)
    net_seq = 0
    while i < n:
        s = lines[i].strip()
        if s == "[":
            # 元件块：读取到 "*" 后的 "]"；DESIGNATOR 后的下一行是位号
            i += 1
            des = None
            while i < n and lines[i].strip() != "]":
                if lines[i].strip() == "DESIGNATOR" and i + 1 < n:
                    des = lines[i + 1].strip()
                i += 1
            if des:
                designators.add(des)
            i += 1
            continue
        if s == "(":
            i += 1
            netname = None
            members = []
            while i < n and lines[i].strip() != ")":
                raw = lines[i].strip()
                if raw:
                    tok = raw.split()[0]
                    if netname is None:
                        netname = tok
                    else:
                        m = re.match(r"^([A-Za-z]+[0-9]+)-([0-9]+)$", tok)
                        if m:
                            des, pn = m.group(1), m.group(2)
                            if des in designators or not designators:
                                members.append("%s.%s" % (des, pn))
                                designators.add(des)
                i += 1
            i += 1
            key = _clean_net_name(netname)
            if key == "":
                net_seq += 1
                key = "__unnamed_%d" % net_seq
            net_names[key] = key
            for pin in members:
                pins[pin] = key
            continue
        i += 1
    # 元件块里出现但不在任何网络中的引脚在 Protel2 中本身不列出；由调用方与 JLCEDA 视图/计划合并校验。
    return NetlistView("protel2", pin_net=pins, props={d: {"Designator": d} for d in designators},
                       net_names=net_names, raw=text)


def parse_protel2_with_pinlist(text, all_pins):
    """Protel2 只列已连引脚；用计划引脚全集补齐悬空脚（赋 None），便于集合比较。"""
    view = parse_protel2(text)
    for p in all_pins:
        view.pin_net.setdefault(p, None)
    return view


# ---------------------------------------------------------------------------
# JLCEDA JSON 网表解析（含元件属性 pinInfoMap）
# ---------------------------------------------------------------------------
def parse_jlc(obj):
    if isinstance(obj, str):
        obj = json.loads(obj)
    if not isinstance(obj, dict) or "components" not in obj:
        raise ValueError("JLCEDA 网表 JSON 缺少 components")
    pins, props, pin_names, net_names = {}, {}, {}, {}
    net_seq = 0
    for key, comp in (obj.get("components") or {}).items():
        pr = dict(comp.get("props") or {})
        des = pr.get("Designator") or key
        props[des] = pr
        for pno, info in (comp.get("pinInfoMap") or {}).items():
            pin = "%s.%s" % (des, info.get("number") or pno)
            pin_names[pin] = info.get("name")
            net = _clean_net_name(info.get("net"))
            if net == "":
                pins[pin] = None
            else:
                pins[pin] = net
                net_names.setdefault(net, net)
    return NetlistView("jlc", pin_net=pins, props=props, pin_names=pin_names, net_names=net_names, raw=obj)


# ---------------------------------------------------------------------------
# 期望划分与比较
# ---------------------------------------------------------------------------
def expected_view_from_plan(plan):
    pin_net = {}
    net_names = {}
    for net, pins in plan["expected_nets"].items():
        net_names[net] = net
        for p in pins:
            pin_net[p] = net
    for p in plan["intentional_open"]:
        pin_net[p] = None
    return NetlistView("expected", pin_net=pin_net, net_names=net_names)


def _nonpolar_two_pin_swaps(view, nonpolar):
    """对实际视图中无极性两端器件的两个引脚生成可交换的引脚对。"""
    pairs = []
    for des in nonpolar:
        a, b = des + ".1", des + ".2"
        if a in view.pin_net and b in view.pin_net:
            pairs.append((a, b))
    return pairs


def _apply_swaps(pin_net, swaps, mask):
    out = dict(pin_net)
    for idx, (a, b) in enumerate(swaps):
        if mask & (1 << idx):
            out[a], out[b] = pin_net.get(b), pin_net.get(a)
    return out


def _partition_equal(pin_net, expected_pin_net):
    def groups(pn):
        buckets = {}
        for pin, net in pn.items():
            if net:
                buckets.setdefault(net, set()).add(pin)
        return frozenset(frozenset(v) for v in buckets.values() if len(v) >= 2), frozenset(
            p for p, n in pn.items() if not n)
    ga, oa = groups(pin_net)
    ge, oe = groups(expected_pin_net)
    return ga == ge and oa == oe, ga, oa, ge, oe


def _describe_mismatch(actual, expected):
    """比较 actual 与 expected 两个 NetlistView，返回可定位到网络与引脚的中文诊断列表。"""
    diags = []
    exp_groups = {k: set(v) for k, v in expected.groups().items()}
    act_groups = {k: set(v) for k, v in actual.groups().items()}
    exp_pin_net = {p: n for p, n in expected.pin_net.items() if n}
    act_pin_net = {p: n for p, n in actual.pin_net.items() if n}

    # 0) 引脚级错接：同一引脚期望网络与实际网络不同（最直接的定位）
    wrong = [p for p in sorted(set(exp_pin_net) & set(act_pin_net)) if exp_pin_net[p] != act_pin_net[p]]
    if wrong:
        diags.append("引脚错接 %d 个：%s" % (len(wrong), "；".join(
            "%s 期望在 %s，实际在 %s" % (p, exp_pin_net[p], act_pin_net[p]) for p in wrong)))

    # 1) 网络合并：一个实际网络包含多个期望网络的引脚
    for ak, aset in sorted(act_groups.items()):
        hit = []
        for ek, eset in sorted(exp_groups.items()):
            common = aset & eset
            if common:
                hit.append((ek, common))
        if len(hit) > 1:
            diags.append("网络被意外合并：实际网络 %s 同时包含 %s" % (
                actual.net_names.get(ak, ak),
                "；".join("%s 的引脚 %s" % (ek, sorted(c)) for ek, c in hit)))
            extra = aset - set().union(*[c for _, c in hit])
            if extra:
                diags.append("  合并网络 %s 还多出引脚 %s" % (actual.net_names.get(ak, ak), sorted(extra)))

    # 2) 逐个期望网络：缺失 / 多出 / 拆散
    for ek, eset in sorted(exp_groups.items()):
        act_sets = [aset for ak, aset in sorted(act_groups.items()) if aset & eset]
        if not act_sets:
            diags.append("期望网络 %s 的引脚 %s 在实际网表中全部悬空或不存在" % (ek, sorted(eset)))
            continue
        union = set().union(*act_sets)
        if len(act_sets) > 1:
            diags.append("期望网络 %s 被拆散到 %d 个实际网络：%s" % (
                ek, len(act_sets), [sorted(s & eset) for s in act_sets]))
        missing = eset - union
        if missing:
            diags.append("期望网络 %s 缺少引脚 %s（这些引脚实际状态：%s）" % (
                ek, sorted(missing),
                {p: (act_pin_net.get(p) or "悬空") for p in sorted(missing)}))
        extra = union - eset
        if extra:
            diags.append("期望网络 %s 多出引脚 %s（实际接在 %s）" % (
                ek, sorted(extra), {p: act_pin_net.get(p) for p in sorted(extra)}))

    # 3) 悬空脚期望与实际的差异
    exp_open, act_open = set(expected.open_pins()), set(actual.open_pins())
    unexpected_open = sorted(act_open - exp_open)
    unexpected_conn = sorted(exp_open - act_open)
    if unexpected_open:
        diags.append("意外悬空引脚（期望已连接）：%s" % unexpected_open)
    if unexpected_conn:
        diags.append("意外已连接引脚（期望有意悬空）：%s → %s" % (
            unexpected_conn, {p: act_pin_net.get(p) for p in unexpected_conn}))

    if not diags:
        diags.append("连通集合与期望不一致（未归入上述分类；期望 %s 实际 %s）" % (
            sorted(exp_pin_net.items()), sorted(act_pin_net.items())))
    return diags


def compare_view_to_plan(view, plan, allow_nonpolar_swap=True):
    """比较实际网表视图与计划期望拓扑。返回结构化报告 dict。"""
    expected = expected_view_from_plan(plan)
    all_expected_pins = set(expected.pin_net)
    report = {
        "source": view.source,
        "ok": False,
        "missing_pins_in_netlist": [],
        "extra_pins_in_netlist": [],
        "actual_groups": [],
        "nonpolar_swaps_used": [],
        "diagnostics": [],
    }
    actual_pins = set(view.pin_net)
    report["missing_pins_in_netlist"] = sorted(all_expected_pins - actual_pins)
    report["extra_pins_in_netlist"] = sorted(actual_pins - all_expected_pins)
    report["actual_groups"] = sorted(
        [sorted(v) for v in view.groups().values()], key=lambda g: (g[0] if g else ""))
    report["actual_net_names"] = {k: view.net_names.get(k, k) for k in view.groups()}
    report["actual_open_pins"] = sorted(view.open_pins())

    # 用计划引脚全集补齐 Protel2 中未列出的悬空脚（None）
    pin_net = {p: view.pin_net.get(p) for p in all_expected_pins if p in view.pin_net or p in all_expected_pins}
    # 若网表里出现计划之外的引脚，也纳入实际视图一起比较
    for p in actual_pins - all_expected_pins:
        pin_net[p] = view.pin_net.get(p)

    direct_ok, _, _, _, _ = _partition_equal(pin_net, expected.pin_net)
    used = []
    if direct_ok:
        report["ok"] = not report["missing_pins_in_netlist"] and not report["extra_pins_in_netlist"]
    elif allow_nonpolar_swap:
        pairs = _nonpolar_two_pin_swaps(view, plan.get("allow_pin_swap_only_if_nonpolar") or [])
        for mask in range(1, 1 << len(pairs)):
            cand = _apply_swaps(pin_net, pairs, mask)
            ok, _, _, _, _ = _partition_equal(cand, expected.pin_net)
            if ok:
                used = [list(pairs[i]) for i in range(len(pairs)) if mask & (1 << i)]
                report["ok"] = not report["missing_pins_in_netlist"] and not report["extra_pins_in_netlist"]
                break
        report["nonpolar_swaps_used"] = used

    if not report["ok"]:
        actual_view = NetlistView(view.source, pin_net=pin_net, props=view.props,
                                  pin_names=view.pin_names, net_names=view.net_names)
        if report["missing_pins_in_netlist"]:
            report["diagnostics"].append("网表缺少计划引脚：%s" % report["missing_pins_in_netlist"])
        if report["extra_pins_in_netlist"]:
            report["diagnostics"].append("网表出现计划之外引脚：%s" % report["extra_pins_in_netlist"])
        report["diagnostics"].extend(_describe_mismatch(actual_view, expected))
    else:
        report["diagnostics"] = []
    return report


def compare_views(a, b):
    """比较两份网表视图（例如保存前 vs 重开后）：连通划分与网络名集合都要一致。"""
    out = {"same_partition": False, "same_net_names": False, "diagnostics": []}
    if a.signature() == b.signature():
        out["same_partition"] = True
    else:
        out["diagnostics"].append("两份网表连通划分不同")
        out["diagnostics"].extend(_describe_mismatch(b, a))
    na = {(k, tuple(sorted(g))) for k, g in a.groups().items()}
    nb = {(k, tuple(sorted(g))) for k, g in b.groups().items()}
    # 网络名比较按「分组引脚 -> 网络名」的映射，不依赖内部键
    def name_map(v):
        return {tuple(sorted(g)): v.net_names.get(k, k) for k, g in v.groups().items()}
    out["same_net_names"] = name_map(a) == name_map(b)
    if not out["same_net_names"]:
        out["diagnostics"].append("两份网表的网络名不一致：%s vs %s" % (name_map(a), name_map(b)))
    if set(a.pin_net) != set(b.pin_net):
        out["same_partition"] = False
        out["diagnostics"].append("两份网表引脚集合不同：%s vs %s" % (
            sorted(set(a.pin_net) - set(b.pin_net)), sorted(set(b.pin_net) - set(a.pin_net))))
    out["ok"] = out["same_partition"] and out["same_net_names"] and set(a.pin_net) == set(b.pin_net)
    return out


# ---------------------------------------------------------------------------
# 原理图属性与计算输入一致性
# ---------------------------------------------------------------------------
def expected_values_from_spec(spec):
    """由计算输入数值生成原理图 Value 期望串（保证图-算同源）。"""
    bd = spec["buck_design"]
    p = bd["passives"]

    def ohm(v):
        if v >= 1000:
            s = ("%.4f" % (v / 1000.0)).rstrip("0").rstrip(".")
            return s + "kΩ"
        return ("%.4f" % v).rstrip("0").rstrip(".") + "Ω"

    def pct(t):
        s = ("%.4f" % (t * 100.0)).rstrip("0").rstrip(".")
        return "±" + s + "%"

    def uf(c, digits=4):
        return (("%." + str(digits) + "f") % (c * 1e6)).rstrip("0").rstrip(".") + "µF"

    rt = p["resistors"]["r_top"]; rb = p["resistors"]["r_bottom"]
    ind = p["inductor"]
    cin = p["input_capacitors"][0]
    cout = p["output_capacitors"][0]
    boot = (spec.get("schematic") or {}).get("bootstrap_capacitor") or {}
    vals = {
        "U1": "TPS54302DDCR",
        "J1": "A2541WV-2P", "J2": "A2541WV-2P", "J3": "A2541WV-2P",
        "R1": "%s %s" % (ohm(rt["value_ohm"]), pct(rt["tolerance"])),
        "R2": "%s %s" % (ohm(rb["value_ohm"]), pct(rb["tolerance"])),
        "L1": "%s %s" % (uf(ind["value_h"], 4).replace("µF", "µH"), pct(ind["tolerance"])),
        "C1": "%s %sV %s" % (uf(cin["capacitance_f"]), _numstr(cin["voltage_rating_v"]), cin.get("dielectric", "")),
        "C3": "%s %sV %s" % (uf(cout["capacitance_f"]), _numstr(cout["voltage_rating_v"]), cout.get("dielectric", "")),
        "C4": "%s %sV %s" % (uf(cout["capacitance_f"]), _numstr(cout["voltage_rating_v"]), cout.get("dielectric", "")),
        "C2": "%s %sV %s" % (uf(boot.get("capacitance_f", 1e-7)), _numstr(boot.get("voltage_rating_v", 50.0)),
                              boot.get("dielectric", "X7R")),
    }
    return {k: re.sub(r"\s+", " ", v).strip() for k, v in vals.items()}


def _numstr(x):
    x = float(x)
    return str(int(x)) if x == int(x) else ("%.4f" % x).rstrip("0").rstrip(".")


def check_attributes(jlc_view, plan, spec):
    """核对原理图属性（Value/参数待选型/真实料号字段）与计算输入一致。"""
    checks, errors = [], []
    expected_vals = expected_values_from_spec(spec)
    declared = (spec.get("schematic") or {}).get("component_values") or {}
    for des, v in expected_vals.items():
        if declared.get(des) != v:
            errors.append("规格 component_values[%s]=%r 与计算输入推导值 %r 不一致" % (des, declared.get(des), v))
    for comp in plan["components"]:
        des = comp["designator"]
        pr = jlc_view.props.get(des)
        if pr is None:
            errors.append("原理图网表缺少器件 %s 的属性" % des)
            continue
        item = {"designator": des, "real_part": comp["real_part"]}
        val = pr.get("Value")
        item["Value"] = val
        item["Value_expected"] = comp["value"]
        item["Value_ok"] = (val == comp["value"] == expected_vals[des])
        if not item["Value_ok"]:
            errors.append("%s 的 Value=%r，期望 %r（计算输入推导 %r）" % (des, val, comp["value"], expected_vals[des]))
        if comp["real_part"]:
            dev = None
            for key, dv in _DEVICE_FACTS.items():
                if dv["device_name"] == comp["device_name"]:
                    dev = dv
                    break
            item["Supplier Part"] = pr.get("Supplier Part")
            item["Manufacturer Part"] = pr.get("Manufacturer Part")
            item["LCSC Part Name"] = pr.get("LCSC Part Name")
            if dev:
                ok_sp = pr.get("Supplier Part") == dev["lcsc"]
                ok_mp = pr.get("Manufacturer Part") == dev["manufacturer_part"]
                item["real_part_fields_ok"] = bool(ok_sp and ok_mp)
                if not ok_sp:
                    errors.append("%s 的 Supplier Part=%r，期望 %r" % (des, pr.get("Supplier Part"), dev["lcsc"]))
                if not ok_mp:
                    errors.append("%s 的 Manufacturer Part=%r，期望 %r" % (des, pr.get("Manufacturer Part"), dev["manufacturer_part"]))
        else:
            # 占位/参数待选型器件：料号类属性不得残留系统库占位编号，必须为「参数待选型」
            sentinel = "参数待选型"
            fields = ["Part Status", "LCSC Part Name", "Supplier Part", "Manufacturer Part",
                      "Manufacturer", "Supplier", "Supplier Footprint", "JLCPCB Part Class"]
            got = {f: pr.get(f) for f in fields}
            item["placeholder_fields"] = got
            bad = {f: got[f] for f in fields if got.get(f) != sentinel}
            if bad:
                errors.append("%s 应保留「参数待选型」属性，但字段不符：%s" % (des, bad))
            desc = pr.get("Description") or ""
            if "参数待选型" not in desc or "非真实料号" not in desc:
                errors.append("%s 的 Description 未明确标注「参数待选型/非真实料号」：%r" % (des, desc))
            # 不应残留系统库占位料号
            leak = [f for f, v in pr.items() if isinstance(v, str) and re.search(r"^C99\d{6}$", v.strip())]
            if leak:
                errors.append("%s 的属性残留占位库料号字段：%s" % (des, leak))
        checks.append(item)
    # 引脚功能核对（U1 6 脚，来自手册 Table 4-1）
    pin_func = (spec.get("schematic") or {}).get("pin_functions") or {}
    u1_expected = pin_func.get("U1") or {}
    u1_pin_checks = {}
    for pn, fname in u1_expected.items():
        actual = jlc_view.pin_names.get("U1.%s" % pn)
        u1_pin_checks[pn] = {"expected": fname, "actual": actual, "ok": actual == fname}
        if actual != fname:
            errors.append("U1.%s 引脚功能名不符：原理图 %r，手册约定 %r" % (pn, actual, fname))
    return {"ok": not errors, "errors": errors, "component_checks": checks, "u1_pin_functions": u1_pin_checks}


#: 真实器件事实（仅用于属性核对，不参与拓扑生成）
_DEVICE_FACTS = {
    "TPS54302DDCR": {"device_name": "TPS54302DDCR", "lcsc": "C311983", "manufacturer_part": "TPS54302DDCR",
                     "manufacturer": "TI(德州仪器)"},
    "A2541WV-2P": {"device_name": "A2541WV-2P", "lcsc": "C3202445", "manufacturer_part": "A2541WV-2P",
                   "manufacturer": "CJT(长江连接器)"},
}


# ---------------------------------------------------------------------------
# ERC 汇总
# ---------------------------------------------------------------------------
def summarize_erc(verbose, bool_result=None):
    """把 SCH_Drc.check(verbose=true) 的原始条目按类型/规则汇总；不隐藏任何条目。"""
    entries = []
    by_type, by_rule = {}, {}
    if isinstance(verbose, list):
        for it in verbose:
            t = (it.get("type") if isinstance(it, dict) else None) or "unknown"
            r = (it.get("rule") if isinstance(it, dict) else None) or "unknown"
            by_type[t] = by_type.get(t, 0) + 1
            by_rule[r] = by_rule.get(r, 0) + 1
            entries.append(it)
    errs = by_type.get("fatalError", 0) + by_type.get("error", 0)
    warns = by_type.get("warn", 0) + by_type.get("warning", 0)
    return {
        "executed": isinstance(verbose, list),
        "entries": entries,
        "count": len(entries),
        "by_type": by_type,
        "by_rule": by_rule,
        "error_count": errs,
        "warn_count": warns,
        "boolean_gate": bool_result,
        "note": "ERC 原始条目逐项列于 entries；warning 也计入严格布尔门禁（strict=true 时仅 warning 亦为 false）。",
    }


# ---------------------------------------------------------------------------
# 反例：只在临时网表副本上操作（Protel2 文本）
# ---------------------------------------------------------------------------
def _protel_blocks(text):
    """把 Protel2 拆成（头部行列表, 网络块列表[{name,lines}], 尾部）。仅用于副本变异。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    head, blocks, tail = [], [], []
    i, n = 0, len(lines)
    state = "head"
    while i < n:
        s = lines[i].strip()
        if s == "(":
            i += 1
            blk = []
            while i < n and lines[i].strip() != ")":
                blk.append(lines[i])
                i += 1
            i += 1
            blocks.append(blk)
            state = "blocks"
            continue
        if state == "head":
            head.append(lines[i])
        else:
            tail.append(lines[i])
        i += 1
    parsed = []
    for blk in blocks:
        nonempty = [k for k, ln in enumerate(blk) if ln.strip()]
        if not nonempty:
            continue
        name = blk[nonempty[0]].split()[0]
        members = [blk[k] for k in nonempty[1:]]
        parsed.append({"name": name, "members": members})
    return head, parsed, tail


def _render_protel_blocks(head, blocks, tail):
    out = list(head)
    for b in blocks:
        out.append("(")
        out.append(b["name"] + " ")
        out.extend(b["members"])
        out.append(")")
    out.extend(tail)
    return "\n".join(out)


def _member_pin(line):
    tok = line.strip().split()[0] if line.strip() else ""
    m = re.match(r"^([A-Za-z]+[0-9]+)-([0-9]+)$", tok)
    return "%s.%s" % (m.group(1), m.group(2)) if m else None


def mutate_protel2_text(text, op, **kw):
    """在 Protel2 文本的临时副本上制造反例（不修改任何真实工程或原始网表文件）。

    op:
      swap_pins   : kw pin_a, pin_b —— 交换两个引脚所在网络（如 U1.4 与 U1.2 交换 FB/SW）
      open_pin    : kw pin —— 把某引脚从网络块中移除（断开一端，成为悬空）
      merge_nets  : kw net_a, net_b —— 把 net_b 块并入 net_a（误合并两网络）
      rename_net  : kw old, new —— 仅改网络名，成员与连通不变（正例）
    """
    head, blocks, tail = _protel_blocks(text)
    if op == "rename_net":
        old, new = kw["old"], kw["new"]
        for b in blocks:
            if b["name"] == old:
                b["name"] = new
        return _render_protel_blocks(head, blocks, tail)
    if op == "merge_nets":
        na, nb = kw["net_a"], kw["net_b"]
        keep = next((b for b in blocks if b["name"] == na), None)
        drop = next((b for b in blocks if b["name"] == nb), None)
        if keep is None or drop is None:
            raise ValueError("merge_nets: 未找到网络块 %r/%r" % (na, nb))
        keep["members"].extend(drop["members"])
        blocks.remove(drop)
        return _render_protel_blocks(head, blocks, tail)
    if op == "swap_pins":
        pa, pb = kw["pin_a"], kw["pin_b"]
        loc = {}
        for bi, b in enumerate(blocks):
            for mi, ln in enumerate(b["members"]):
                p = _member_pin(ln)
                if p in (pa, pb):
                    loc[p] = (bi, mi)
        if len(loc) != 2:
            raise ValueError("swap_pins: 未找到引脚 %r/%r" % (pa, pb))
        (ba, ma), (bb, mb) = loc[pa], loc[pb]
        la = blocks[ba]["members"][ma]
        lb = blocks[bb]["members"][mb]
        blocks[ba]["members"][ma] = lb
        blocks[bb]["members"][mb] = la
        return _render_protel_blocks(head, blocks, tail)
    if op == "open_pin":
        pin = kw["pin"]
        found = False
        for b in blocks:
            for mi, ln in enumerate(b["members"]):
                if _member_pin(ln) == pin:
                    del b["members"][mi]
                    found = True
                    break
            if found:
                break
        if not found:
            raise ValueError("open_pin: 未找到引脚 %r" % pin)
        return _render_protel_blocks(head, blocks, tail)
    raise ValueError("未知反例操作：%r" % op)


# ---------------------------------------------------------------------------
# 小型自检（python verify/sch_compare.py <plan.json> <protel.net> [<jlc.json>]）
# ---------------------------------------------------------------------------
def _main(argv):
    import os
    import sys
    if len(argv) < 3:
        print("用法: python verify/sch_compare.py PLAN.json PROTEL.net [JLCEDA.json]")
        return 2
    plan = json.load(open(argv[1], "r", encoding="utf-8"))
    protel_text = open(argv[2], "r", encoding="utf-8").read()
    all_pins = ["%s.%s" % (c["designator"], n) for c in plan["components"] for n in c["expected_pins"]]
    pv = parse_protel2_with_pinlist(protel_text, all_pins)
    rp = compare_view_to_plan(pv, plan)
    print("Protel2 比较:", "PASS" if rp["ok"] else "FAIL")
    for d in rp["diagnostics"]:
        print("  -", d)
    rc = 0 if rp["ok"] else 1
    if len(argv) > 3 and os.path.exists(argv[3]):
        jview = parse_jlc(open(argv[3], "r", encoding="utf-8").read())
        rj = compare_view_to_plan(jview, plan)
        print("JLCEDA 比较:", "PASS" if rj["ok"] else "FAIL")
        for d in rj["diagnostics"]:
            print("  -", d)
        rc = rc or (0 if rj["ok"] else 1)
    return rc


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv))
