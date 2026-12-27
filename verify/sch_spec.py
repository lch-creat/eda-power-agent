#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.3 原理图规格提取与计算闸门（结构化数据驱动，不依赖任何视觉/图片模型）。

职责边界
--------
* ``parse_request``：把自然语言请求（文本）解析成结构化规格字段；它只做确定性正则提取，
  无法确认时直接报错，不猜数值。Skill 面向纯文本模型：调用方把用户原话交给本模块即可。
* ``build_spec``：生成可编辑、可复用的规格 JSON（schema ``voltreach.sch.spec.v1``）。
  规格是后续「重算 → 闸门 → 原理图计划 → EDA 写入 → 回读比较」的唯一输入。
  无源器件是数学输入（不是厂商料号数据），规格中显式标记 ``production_bom = false``；
  原理图里对应器件一律保留「参数待选型」属性。
* ``build_buck_design``：从规格抽取 ``voltreach.buck.design.v1`` 设计输入，交给 V0.2.2
  计算引擎 ``verify/buck.py`` 的 ``analyze()``；本模块不复制任何计算公式。
* ``evaluate_gate``：读取计算引擎原始结果，按硬性额定超限 / 项目约束失败 / 原厂建议偏差 /
  证据不足四类给出闸门结论：
    - 硬性额定超限（limit_kind=device_rating 的 FAIL）或项目约束失败（其他非建议类 FAIL）
      → ``BLOCK``：在调用 EDA 写入之前拦截，零写入，保存拦截原因；
    - 仅证据不足（UNDETERMINED / NOT_APPLICABLE / missing_data）或原厂建议偏差
      → ``ALLOW_DRAFT``：只允许明确标记为「参数待选型」的草稿；
    - 请求范围内全部 PASS → ``ALLOW_DRAFT``（因无源器件是数学输入，仍按草稿标记）。
"""
from __future__ import annotations

import copy
import json
import os
import re

SCHEMA_SPEC = "voltreach.sch.spec.v1"
SCHEMA_GATE = "voltreach.sch.gate.v1"

#: 开工单给出的首条用户请求（文本）
CANONICAL_REQUEST = (
    "用 12 V 输入，给两个 5 V 负载供电，A 持续 0.5 A，B 持续 1.5 A，可能同时工作。"
    "请用 TPS54302 生成嘉立创可编辑原理图"
)

#: 输出窗口：项目默认 ±3%（与 14/21 号资料一致，属项目约束，非器件额定）
OUTPUT_WINDOW_REL = 0.03

#: 芯片库与手册来源（引用信息，不是器件数值）
_DS = "Texas Instruments TPS54302 datasheet, SLVSDG6C (MAY 2016 - REVISED MARCH 2026)"
_DS_URL = "https://www.ti.com/lit/ds/symlink/tps54302.pdf"


class SpecError(ValueError):
    """规格解析 / 校验错误（文本化错误信息，不中断技能对话）。"""


def _num(text):
    v = float(text)
    return int(v) if v == int(v) else v


# ---------------------------------------------------------------------------
# 1) 自然语言请求 -> 结构化字段（确定性解析）
# ---------------------------------------------------------------------------
_RE_VIN = re.compile(r"用\s*(\d+(?:\.\d+)?)\s*V\s*输入")
_RE_VOUT = re.compile(r"(\d+(?:\.\d+)?)\s*V\s*(?:负载供电|输出)")
_RE_CHIP = re.compile(r"(TPS54302|TPS5430\d[A-Z]*|TPS\d{5}[A-Z]*)")
_RE_LOAD = re.compile(r"([A-Za-z][A-Za-z0-9_]{0,7})\s*(?:持续|持续电流|额定|负载)?\s*(\d+(?:\.\d+)?)\s*A(?![A-Za-z0-9])")
_RE_BOTH = re.compile(r"可能同时工作|可能同时带载|可同时工作|同时工作")


def parse_request(text):
    """把文本请求解析为字段字典；解析失败抛 SpecError（不猜测、不默认数值）。

    支持的首版句式（示例）：
      ``用 12 V 输入，给两个 5 V 负载供电，A 持续 0.5 A，B 持续 1.5 A，可能同时工作。请用 TPS54302 生成嘉立创可编辑原理图``
    """
    if not isinstance(text, str) or not text.strip():
        raise SpecError("请求文本为空")
    m_in = _RE_VIN.search(text)
    if not m_in:
        raise SpecError("未找到输入电压（期望“用 <数值> V 输入”）")
    m_out = _RE_VOUT.search(text)
    if not m_out:
        raise SpecError("未找到输出电压（期望“<数值> V 负载供电/输出”）")
    m_chip = _RE_CHIP.search(text)
    if not m_chip:
        raise SpecError("未找到芯片型号（首版支持 TPS54302）")
    chip = m_chip.group(1)
    if chip != "TPS54302":
        raise SpecError("首版受控拓扑仅支持 TPS54302，收到 %r" % chip)

    loads = []
    for m in _RE_LOAD.finditer(text):
        lid, cur = m.group(1), _num(m.group(2))
        # 过滤非负载标记（如芯片型号中的数字不会被 _RE_LOAD 匹配，因为要求字母开头且后接数值 A）
        if cur <= 0:
            raise SpecError("负载 %s 电流必须 > 0 A" % lid)
        if any(x["id"] == lid for x in loads):
            raise SpecError("负载标识重复：%s" % lid)
        loads.append({"id": lid, "current_a": cur})
    if not loads:
        raise SpecError("未找到负载电流（期望“A 持续 0.5 A”这类描述）")
    m_out_num = _num(m_out.group(1))
    vin = _num(m_in.group(1))
    if vin <= 0 or m_out_num <= 0:
        raise SpecError("输入/输出电压必须为正数")
    return {
        "request_text": text.strip(),
        "chip_model": chip,
        "vin_nominal_v": vin,
        "vout_nominal_v": m_out_num,
        "loads": loads,
        "may_operate_simultaneously": bool(_RE_BOTH.search(text)),
    }


# ---------------------------------------------------------------------------
# 2) 规格 JSON（唯一可编辑输入）
# ---------------------------------------------------------------------------
def _sources(parsed):
    return [
        {
            "item": "芯片电气特性（VIN 范围、VFB、fSW、限流）",
            "document": _DS,
            "url": _DS_URL,
            "locator": (
                "5.3 Recommended Operating Conditions p.4；5.5 Electrical Characteristics p.5"
                "（VFB VIN=12V；fSW 290/400/510 kHz；I(LIM_HS) 4/5/6 A；I(LIM_LS) 3.1/4/5.5 A；I(SKIP) 500 mA typ）"
            ),
        },
        {
            "item": "应用设计：分压、输入电容、输出电容、电感、Table 7-2",
            "document": _DS,
            "url": _DS_URL,
            "locator": (
                "6.3.7-6.3.8 p.11；7.2.3.1 p.15（陶瓷去耦 >10 µF、耐压须大于最大输入电压）；"
                "7.2.3.5.1 p.16（电感选择）；7.2.3.5.2 p.17（输出电容，须考虑 aging/温度/DC bias 降额）；"
                "Table 7-2 p.18（5 V 输出推荐 L 10 µH、COUT 44 µF）"
            ),
        },
        {
            "item": "引脚定义（DDC 封装）",
            "document": _DS,
            "url": _DS_URL + "#page=3",
            "locator": "Pin Configuration and Functions, Table 4-1 p.3：1 GND、2 SW、3 VIN、4 FB、5 EN、6 BOOT",
        },
        {
            "item": "无源器件数值（数学输入）",
            "locator": (
                "数学测试输入，不是厂商料号数据，不构成推荐备料；"
                "有效容量/饱和电流等为数学假设值，真实器件须按厂家数据手册复核后重算"
            ),
        },
        {
            "item": "用户请求与项目约束",
            "locator": (
                "21-V0.3原理图开工单.md 第二节（首版接线约定）；"
                "输出窗口默认 ±3% 为项目约束（沿用 V0.2 示例口径）"
            ),
        },
    ]


def build_spec(request_text=CANONICAL_REQUEST, *, vin_peak_v=None, meta_notes=None):
    """由请求文本构造首版 TPS54302 规格（数学输入、草稿用途）。

    参数
    ----
    request_text : 用户原话（默认开工单首条请求）。
    vin_peak_v   : 可选，显式输入节点峰值（V）；用于 31 V 峰值拒绝用例等独立验证。
    meta_notes   : 追加到规格说明的字符串列表。
    """
    parsed = parse_request(request_text)
    vin = parsed["vin_nominal_v"]
    vout = parsed["vout_nominal_v"]
    if parsed["chip_model"] != "TPS54302":
        raise SpecError("首版受控拓扑仅支持 TPS54302")
    # 首版受控拓扑对输出 5 V 的 TPS54302DDC 参考设计备注；其他输出电压不在首版范围。
    if abs(vout - 5.0) > 1e-9:
        raise SpecError("首版受控拓扑按 5 V 输出标定（Table 7-2 / 分压示例），收到 %s V" % vout)

    v_min = round(vout * (1.0 - OUTPUT_WINDOW_REL), 6)
    v_max = round(vout * (1.0 + OUTPUT_WINDOW_REL), 6)
    load_ids = [l["id"] for l in parsed["loads"]]
    loads = [
        {
            "id": l["id"],
            "current_a": l["current_a"],
            "v_min": v_min,
            "v_max": v_max,
            "note": "持续负载电流；输出窗口 %s-%s V（%s V ±%d%%，项目约束）"
                    % (v_min, v_max, _num(vout), int(round(OUTPUT_WINDOW_REL * 100))),
        }
        for l in parsed["loads"]
    ]

    input_spec = {"v_min": vin, "v_max": vin, "delta_vin_pp_v": 0.4}
    if vin_peak_v is not None:
        input_spec["vin_peak_v"] = float(vin_peak_v)

    cases = []
    for l in parsed["loads"]:
        cases.append({"id": "%s_only" % l["id"], "loads": [l["id"]]})
    if len(loads)>1:
        cases.append({"id": "both", "loads": load_ids})

    notes = [
        "规格由 verify/sch_spec.py 从请求原文确定性提取；所有无源器件为数学输入（非真实料号），"
        "原理图中保留「参数待选型」，本规格不构成可生产 BOM。",
        "输入 12 V 按规格给出的单一工作点 v_min=v_max=12 V（与 VFB 的 VIN=12 V 测试条件一致）；"
        "delta_vin_pp_v=0.4 V 为手册 Table 7-1 口径的输入纹波数学假设，未给瞬态/振铃尖峰；"
        "需要校核瞬态峰值时显式给出 buck_design.spec.input.vin_peak_v。",
        "电感 15 µH ±20%（饱和 4.5 A、温升 4.2 A）为数学假设；10 µH ±20% 在 0.5 A 轻载最坏角会进入 DCM，"
        "故首版选 15 µH 使三组工况在最坏角保持 CCM（结论以计算引擎结果为准）。",
        "输入电容 22 µF/35 V X7R（有效 15 µF）、输出电容 2×47 µF/25 V X7R（各有效 30 µF）为数学假设；"
        "有效容量用于满足手册 7.2.3.1（>10 µF 陶瓷去耦）与 Table 7-2 推荐起点（44 µF）筛查，"
        "选型后必须用厂家 DC bias/温度曲线复核并重算。",
        "C2 自举电容 0.1 µF 陶瓷接 BOOT-SW（手册 Table 4-1 / 应用图），不参与 V0.2.2 计算引擎。",
        "EN 按手册允许悬空使能：原理图保留 U1.5 有意未连接（No-Connect + 文字说明），不接 12 V。",
        "本引擎不覆盖环路稳定性、瞬态、EMI、热设计；计算通过只代表请求范围内解析核对通过。",
    ]
    label=' + '.join('%s %g A'%(item['id'],item['current_a']) for item in loads)
    name=f'TPS54302 {vin:g} V 转 {vout:g} V（{label}）'
    if len(loads)==1:
        notes[2]='电感 15 µH ±20%、饱和 4.5 A、温升 4.2 A 为试算假设，实际选型需重新核算。'
    if meta_notes:
        notes.extend(str(x) for x in meta_notes)

    return {
        "schema": SCHEMA_SPEC,
        "meta": {
            "name": name+" 原理图草稿规格",
            "topology": "tps54302-ddc-enfloat-dual-load-v1",
            "draft": True,
            "production_bom": False,
            "notes": notes,
        },
        "request": parsed,
        "buck_design": {
            "meta": {
                "name": name+" 计算输入（数学输入，不表示推荐备料）",
                "notes": [
                    "由 voltreach.sch.spec.v1 的 buck_design 段原样构造为 voltreach.buck.design.v1，交给 verify/buck.py。",
                    "输入纹波 0.4 V 峰峰值为数学假设；无源器件为数学输入，不是厂商料号数据。",
                ],
            },
            "spec": {
                "input": input_spec,
                "output": {"v_nominal": vout},
                "loads": loads,
                "checks": ["feedback", "inductor", "capacitors"],
            },
            "chip": {"library": "design/chips/tps54302.json", "model": "TPS54302"},
            "passives": {
                "resistors": {
                    "r_top": {"value_ohm": 73900.0, "tolerance": 0.001},
                    "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.001},
                },
                "inductor": {
                    "part": "参数待选型（数学输入 15 µH ±20%）",
                    "value_h": 1.5e-5,
                    "tolerance": 0.2,
                    "saturation_current_a": 4.5,
                    "temp_rise_current_a": 4.2,
                },
                "input_capacitors": [
                    {
                        "part": "参数待选型（数学输入 22 µF/35 V X7R）",
                        "capacitance_f": 2.2e-5,
                        "voltage_rating_v": 35.0,
                        "count": 1,
                        "dielectric": "X7R",
                        "effective_capacitance_f": 1.5e-5,
                    }
                ],
                "output_capacitors": [
                    {
                        "part": "参数待选型（数学输入 47 µF/25 V X7R）",
                        "capacitance_f": 4.7e-5,
                        "voltage_rating_v": 25.0,
                        "count": 2,
                        "dielectric": "X7R",
                        "effective_capacitance_f": 3.0e-5,
                    }
                ],
            },
            "cases": cases,
            "sources": _sources(parsed),
        },
        "schematic": {
            "topology": "tps54302-ddc-enfloat-dual-load-v1",
            "chip_model": "TPS54302",
            "package": "DDC",
            "pin_functions": {
                "U1": {"1": "GND", "2": "SW", "3": "VIN", "4": "FB", "5": "EN", "6": "BOOT"}
            },
            "en_mode": "float",
            "bootstrap_capacitor": {
                "designator": "C2", "capacitance_f": 1.0e-7, "dielectric": "X7R",
                "voltage_rating_v": 50.0, "connects": ["BOOT", "SW"],
            },
            "component_values": {
                "U1": "TPS54302DDCR",
                "J1": "A2541WV-2P", "J2": "A2541WV-2P", "J3": "A2541WV-2P",
                "C1": "22µF 35V X7R",
                "C2": "0.1µF 50V X7R",
                "C3": "47µF 25V X7R", "C4": "47µF 25V X7R",
                "L1": "15µH ±20%",
                "R1": "73.9kΩ ±0.1%",
                "R2": "10kΩ ±0.1%",
            },
            "connector_convention": {"J1": "输入 1=VIN 2=GND", "J2": "输出 1=VOUT 2=GND", "J3": "输出 1=VOUT 2=GND"},
        },
    }


def build_buck_design(spec):
    """spec(voltreach.sch.spec.v1) -> buck 设计输入字典(voltreach.buck.design.v1)。"""
    if not isinstance(spec, dict) or spec.get("schema") != SCHEMA_SPEC:
        raise SpecError("规格 schema 必须为 %s" % SCHEMA_SPEC)
    bd = copy.deepcopy(spec.get("buck_design"))
    if not isinstance(bd, dict):
        raise SpecError("规格缺少 buck_design 段")
    return {
        "schema": "voltreach.buck.design.v1",
        "meta": bd.get("meta") or {},
        "spec": bd.get("spec"),
        "chip": bd.get("chip"),
        "passives": bd.get("passives"),
        "cases": bd.get("cases"),
        "sources": bd.get("sources") or [],
    }


# ---------------------------------------------------------------------------
# 3) 计算闸门
# ---------------------------------------------------------------------------
_PASS = "PASS"
_FAIL = "FAIL"
_UNDET = "UNDETERMINED"
_NA = "NOT_APPLICABLE"
_LIMIT_DEVICE = "device_rating"
_LIMIT_RECOMMEND = "reference_recommendation"

GATE_POLICY = (
    "写入前闸门：硬性额定超限（limit_kind=device_rating 的 FAIL，含输入绝对最大/推荐范围、"
    "输出电流额定、反馈输出窗口等）与项目约束失败一律 BLOCK（不调用 EDA、零写入，保存拦截原因）；"
    "仅原厂建议偏差（reference_recommendation）或证据不足（UNDETERMINED/NOT_APPLICABLE/missing_data）"
    "且无硬性/约束失败时 ALLOW_DRAFT（器件一律保留「参数待选型」并显式标记草稿）；"
    "请求范围内全部 PASS 也只表示解析核对通过，不改变数学输入草稿的标记。"
)


def _walk_leaves(node, inherited_kind=None, path="checks", acc=None):
    """收集所有带 status 的叶子（检查项 item / 工况 case）及继承的 limit_kind。"""
    if acc is None:
        acc = []
    if isinstance(node, dict):
        kind = node.get("limit_kind", inherited_kind)
        status = node.get("status")
        is_leaf = ("id" in node or "case_id" in node) and isinstance(status, str)
        if is_leaf:
            acc.append({
                "path": path,
                "id": node.get("id") or node.get("case_id"),
                "status": status,
                "limit_kind": kind,
                "note": node.get("note") or node.get("reason"),
            })
        for k, v in node.items():
            if k in ("recommendation",):
                continue
            _walk_leaves(v, kind, path + "/" + k, acc)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _walk_leaves(v, inherited_kind, path + "[%d]" % i, acc)
    return acc


def evaluate_gate(result, spec=None):
    """把 buck.analyze 的结果转成写入闸门结论（结构化、可审计）。"""
    if not isinstance(result, dict) or "checks" not in result:
        return {
            "schema": SCHEMA_GATE, "decision": "BLOCK", "write_allowed": False,
            "reasons": ["计算引擎未返回有效结果，禁止写入"], "policy": GATE_POLICY,
        }
    leaves = _walk_leaves(result.get("checks", {}))
    hard, constraint, rec_fail, undetermined, na = [], [], [], [], []
    for it in leaves:
        st, kind = it["status"], it["limit_kind"]
        if st == _FAIL:
            if kind == _LIMIT_DEVICE:
                hard.append(it)
            elif kind == _LIMIT_RECOMMEND:
                rec_fail.append(it)
            else:
                constraint.append(it)
        elif st == _UNDET:
            undetermined.append(it)
        elif st == _NA:
            na.append(it)
    missing = list(result.get("missing_data") or [])
    known_failures = list(result.get("known_failures") or [])
    rec_engine = list(result.get("recommendation_failures") or [])

    reasons = []
    write_allowed = not hard and not constraint and result.get("status") != "ERROR"
    if hard:
        reasons.append("硬性额定超限 %d 项，禁止写入：%s" % (
            len(hard), "; ".join("%s [%s]" % (x["path"], x["id"]) for x in hard[:6])))
    if constraint:
        reasons.append("项目约束失败 %d 项，禁止写入：%s" % (
            len(constraint), "; ".join("%s [%s]" % (x["path"], x["id"]) for x in constraint[:6])))
    if result.get("status") == "ERROR":
        reasons.append("计算输入错误（ERROR），禁止写入")
    if rec_fail or rec_engine:
        reasons.append("原厂参考建议偏差 %d 项（非器件额定超限，草稿中逐项标注）：%s" % (
            len(rec_fail), "; ".join("%s [%s]" % (x["path"], x["id"]) for x in rec_fail[:6])))
    if undetermined:
        reasons.append("证据不足/未定 %d 项（只允许明确标记草稿）：%s" % (
            len(undetermined), "; ".join("%s [%s]" % (x["path"], x["id"]) for x in undetermined[:6])))
    if na:
        reasons.append("模型不适用工况 %d 项（只允许明确标记草稿）：%s" % (
            len(na), "; ".join("%s [%s]" % (x["path"], x["id"]) for x in na[:6])))
    if missing:
        reasons.append("缺少数据字段 %d 项：%s" % (
            len(missing), "; ".join("%s.%s" % (m.get("check"), m.get("field")) for m in missing[:6])))

    if write_allowed:
        decision = "ALLOW_DRAFT"
        reasons.insert(0, "计算闸门允许写入：请求范围内未发现硬性额定超限或项目约束失败；"
                          "因无源器件为数学输入，只能作为「参数待选型」草稿生成。")
    else:
        decision = "BLOCK"
    return {
        "schema": SCHEMA_GATE,
        "decision": decision,
        "write_allowed": bool(write_allowed),
        "draft_required": True,
        "production_bom": False,
        "buck_status": result.get("status"),
        "buck_exit_code": result.get("exit_code"),
        "buck_mixed": bool(result.get("mixed")),
        "known_fail": bool(result.get("known_fail")),
        "requested_checks": (result.get("scope") or {}).get("requested_checks"),
        "hard_failures": hard,
        "constraint_failures": constraint,
        "recommendation_failures": rec_fail,
        "undetermined": undetermined,
        "not_applicable": na,
        "missing_data": missing,
        "engine_known_failures": known_failures,
        "engine_recommendation_failures": rec_engine,
        "reasons": reasons,
        "policy": GATE_POLICY,
    }


def load_spec(path):
    with open(path, "r", encoding="utf-8") as f:
        spec = json.load(f)
    if not isinstance(spec, dict) or spec.get("schema") != SCHEMA_SPEC:
        raise SpecError("文件 %s 不是 %s 规格" % (path, SCHEMA_SPEC))
    return spec


def write_spec(spec, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path
