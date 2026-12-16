#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach Buck 电源专业计算与核验引擎（V0.2.2）。

定位
----
只做「解析计算 + 数据手册限值对照」：不调用 EDA、模型或实测数据即可运行。

约定
----
* 计算代码与芯片参数库分离：芯片数值全部来自 design/chips/*.json
  （schema = voltreach.buck.chip.v1），本文件不含任何具体芯片的数值常数。
* 内部统一 SI 单位：V / A / ohm / F / H / Hz。
* 判定只用数据手册的 MIN/MAX（保证限值）；TYP 只用于标称或提示，不当保证。
  手册只在 VIN = 12 V 条件下给出的限值（如 VFB），不得外推为全输入范围保证：
  输入范围完全不含测试条件点时，外推数值只作风险提示，不计入已证实 FAIL。
* V0.2.2 判定要点（在 V0.2.1 基础上定向补修）：
  - 额定连续输出电流按每个工况求和后与额定值比较，采用「不超过（≤）额定值」口径：
    等于额定值为零余量边界（PASS，提示热设计待验证），超过才 FAIL；缺该参数时未定，不默认合格；
    低于或等于额定不代表通过温升/热设计；保护限流阈值（I(LIM_HS)/I(LIM_LS)）判据不变。
  - 输入节点峰值（显式 vin_peak_v 优先，其次 VINmax + ΔVIN/2）在源端工况中独立核对芯片
    绝对最大额定输入电压；超过绝对最大值列为硬性失败（即使未请求电容检查也核对）。
    未给峰值时只说明直流筛查范围，不凭空制造峰值/瞬态值。
  - 输出电容耐压：输入范围完整覆盖 VFB 测试条件时用可证实源端最高电压；部分覆盖（包含
    12 V 条件点但未全覆盖）时保留该点源端上界的最坏组合风险，其余范围未定；
    完全不含 12 V 时只作参考外推初筛。
  - 电容介质分类采用规范化词表：否定（如 non-ceramic / not ceramic）、冲突标注、
    unknown 等未确认情形不计作陶瓷；电解等归为非陶瓷。
  - 原厂建议值（陶瓷去耦 > 10 µF、Table 7-2 推荐起点）与器件额定超限分开标注
    （limit_kind = reference_recommendation / device_rating），等号按原厂文本口径处理。
  - 同一检查模块内 FAIL 与未定项并存时，模块与整体均为 UNDETERMINED、退出 2、mixed=true，
    同时保留已知 FAIL 证据；仅统计请求范围内的必需项（可选说明/未给数据的走线测量不参与）。
* 输入 JSON 拆成五段：spec（用户规格）、chip（芯片数据引用）、passives（无源器件）、
  cases（工况）、sources（来源）。

命令行
------
    python verify/buck.py DESIGN.json [--json OUT.json] [--quiet]
    python verify/buck.py --point --vin 16 --vout 5 --l 8e-6 --fs 290e3 --iout 2 [--json OUT.json]

状态与退出码（沿用 V0.1.1 report.py 的口径）
--------------------------------------------
    PASS          请求范围内全部达标                               退出码 0
    FAIL          有超限项且没有未定项                             退出码 1
    UNDETERMINED  证据不足 / 模型不适用；或 FAIL 与未定项混合
                  （mixed=true，已知 FAIL 明细保留在 known_failures）  退出码 2
    ERROR         输入错误，不进入计算                             退出码 2
    NOT_APPLICABLE 仅用于子项：模型不适用于该工况（零负载、DCM 等），归入未定类。

可复用 Python 函数（均为纯计算，不读文件、不依赖任何芯片库）
------------------------------------------------------------
    feedback_voltage(vfb_min_v, vfb_typ_v, vfb_max_v, r_top_ohm, r_bottom_ohm, tol_top, tol_bottom)
    voltage_budget(source_v_min, source_v_max, required_v_min, allowed_v_max, actual_trace_drop_v=None)
    ccm_point(vin_v, vout_v, inductance_h, fsw_hz, iout_a)
    inductor_envelope(vin_min_v, vin_max_v, vout_v, inductance_h, tolerance, fsw_min_hz, fsw_max_hz, iout_a)
    load_chip_library(path, model=None)
    analyze(design_dict, base_dir=None) / analyze_file(path)
    format_summary(result) / format_point_summary(point_result)
"""
from __future__ import annotations

import json
import math
import os
import re
import sys

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
SCHEMA_DESIGN = "voltreach.buck.design.v1"
SCHEMA_CHIP = "voltreach.buck.chip.v1"
SCHEMA_RESULT = "voltreach.buck.result.v1"
SCHEMA_POINT = "voltreach.buck.ccm_point.v1"
ENGINE_NAME = "verify/buck.py"
ENGINE_VERSION = "0.2.2"

ALL_CHECKS = ("feedback", "inductor", "capacitors")
PASS = "PASS"
FAIL = "FAIL"
UNDETERMINED = "UNDETERMINED"
NOT_APPLICABLE = "NOT_APPLICABLE"
ERROR = "ERROR"

#: 相对公差上限：> 50% 视为不合理输入（0.1 表示 ±10%）
MAX_TOLERANCE = 0.5

# 错误编号（文档与测试按编号断言，编号不复用）
E_FILE = "B01"        # 输入文件读取 / JSON 解析失败
E_SHAPE = "B02"       # 结构或类型错误（缺字段、类型不符、未知检查项、引用不存在等）
E_BOOL = "B03"        # 布尔值冒充数值
E_NONFINITE = "B04"   # 非有限数（NaN / Infinity）
E_NEGATIVE = "B05"    # 不允许的负值
E_NONPOSITIVE = "B06" # 必须大于 0 却 <= 0（如 L = 0、R = 0）
E_RANGE = "B07"       # 区间颠倒（min > max）或大小关系不成立
E_TOLERANCE = "B08"   # 不合理公差（< 0 或 > MAX_TOLERANCE）
E_CHIP = "B09"        # 芯片参数库加载 / 校验失败
E_CASE = "B10"        # 工况约束（vin_v / fsw_hz）超出规格或芯片范围
E_ARG = "B11"         # 命令行参数错误

USAGE = (
    "用法:\n"
    "  python verify/buck.py DESIGN.json [--json OUT.json] [--quiet]\n"
    "  python verify/buck.py --point --vin 16 --vout 5 --l 8e-6 --fs 290e3 --iout 2 [--json OUT.json]\n"
    "    设计 JSON 的 schema 为 voltreach.buck.design.v1；参数与示例见 design/README.md。"
)


# ---------------------------------------------------------------------------
# 输入错误
# ---------------------------------------------------------------------------
class BuckInputError(Exception):
    """输入校验错误（可携带多条）。退出码 2，不进入计算。"""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(e["reason"] for e in errors))

    @classmethod
    def one(cls, code, field, reason, hint=""):
        return cls([{"code": code, "field": field, "reason": reason, "hint": hint}])

    def lines(self):
        out = []
        for e in self.errors:
            out.append(f"ERROR [{e['code']}] {e['field']}：{e['reason']}")
            if e.get("hint"):
                out.append(f"建议：{e['hint']}")
        return out


class _Errors:
    def __init__(self):
        self.items = []

    def add(self, code, field, reason, hint=""):
        self.items.append({"code": code, "field": field, "reason": reason, "hint": hint})

    def raise_if_any(self):
        if self.items:
            raise BuckInputError(self.items)


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _reject_constant(name):
    raise ValueError(name)


def load_json_file(path, field="input"):
    """严格读取 JSON 文件：拒绝 NaN / Infinity 字面量。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        raise BuckInputError.one(E_FILE, field, f"文件不存在：{path}", "检查路径是否正确。")
    except OSError as exc:
        raise BuckInputError.one(E_FILE, field, f"文件读取失败：{exc}", "检查路径与文件权限。")
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except ValueError as exc:
        if str(exc) in ("NaN", "Infinity", "-Infinity"):
            raise BuckInputError.one(E_NONFINITE, field,
                                     f"JSON 中出现非有限常量 {exc}，不允许", "数值必须是有限数字。")
        raise BuckInputError.one(E_FILE, field, f"JSON 解析失败：{exc}", "修正 JSON 语法后重试。")


def _num(errs, obj, key, field, *, kind="positive", required=True, default=None):
    """读取一个数值字段并校验。返回 float；缺失且非必填时返回 default；出错返回 None。

    kind: "positive" (>0) / "nonneg" (>=0) / "tolerance" ([0, MAX_TOLERANCE])
    """
    if not isinstance(obj, dict):
        errs.add(E_SHAPE, field, "所在对象必须是 JSON 对象", "检查输入 JSON 结构。")
        return None
    if key not in obj or obj[key] is None:
        if required:
            errs.add(E_SHAPE, field, "缺少必填字段", "补上该字段（数值，内部统一 SI 单位）。")
        return default
    val = obj[key]
    if isinstance(val, bool):
        errs.add(E_BOOL, field, f"布尔值 {val!r} 不能冒充数值", "改为有限数值。")
        return None
    if not _is_number(val):
        errs.add(E_SHAPE, field, f"必须是数值，实际为 {type(val).__name__}", "改为有限数值。")
        return None
    f = float(val)
    if not math.isfinite(f):
        errs.add(E_NONFINITE, field, f"数值必须是有限数，实际为 {val!r}",
                 "改为有限数值（不允许 NaN / Infinity）。")
        return None
    if kind == "tolerance":
        if f < 0 or f > MAX_TOLERANCE:
            errs.add(E_TOLERANCE, field,
                     f"公差 {f} 不合理：必须在 [0, {MAX_TOLERANCE}] 内（0.1 表示 ±10%）",
                     "按器件规格填写相对公差，例如 0.001 表示 ±0.1%。")
            return None
    elif kind == "positive":
        if f > 0:
            return f
        if f == 0:
            errs.add(E_NONPOSITIVE, field, f"必须大于 0，实际为 {val!r}", "改为严格大于 0 的数值。")
        else:
            errs.add(E_NEGATIVE, field, f"不允许负值：{val!r}", "改为严格大于 0 的数值。")
        return None
    elif kind == "nonneg":
        if f < 0:
            errs.add(E_NEGATIVE, field, f"不允许负值：{val!r}", "改为 ≥ 0 的数值。")
            return None
    return f


# ---------------------------------------------------------------------------
# 纯计算函数（不读文件、不含任何芯片数值）
# ---------------------------------------------------------------------------
def _require_finite(name, value):
    if isinstance(value, bool) or not _is_number(value) or not math.isfinite(float(value)):
        raise BuckInputError.one(E_SHAPE, name, f"必须是有限数值，实际 {value!r}", "检查调用参数。")


def _require_positive(name, value):
    _require_finite(name, value)
    if float(value) <= 0:
        raise BuckInputError.one(E_NONPOSITIVE, name, f"必须大于 0，实际 {value!r}", "检查调用参数。")


def _require_tolerance(name, value):
    _require_finite(name, value)
    if not (0.0 <= float(value) <= MAX_TOLERANCE):
        raise BuckInputError.one(E_TOLERANCE, name,
                                 f"公差 {value!r} 必须在 [0, {MAX_TOLERANCE}] 内", "检查调用参数。")


def feedback_voltage(vfb_min_v, vfb_typ_v, vfb_max_v, r_top_ohm, r_bottom_ohm, tol_top, tol_bottom):
    """常规反馈分压电路的标称输出与基准/电阻极限组合（纯函数）。

    VOUT = VFB * (1 + R_top / R_bottom)
      下限组合：VFB_min * (1 + R_top*(1-tol_top) / (R_bottom*(1+tol_bottom)))
      上限组合：VFB_max * (1 + R_top*(1+tol_top) / (R_bottom*(1-tol_bottom)))

    只用传入的参数（通常 VFB 取数据手册保证限值），不读取任何芯片库；
    不决定这些限值在什么输入电压条件下有效（由调用方按手册条件判定）。
    """
    for n, v in (("vfb_min_v", vfb_min_v), ("vfb_typ_v", vfb_typ_v), ("vfb_max_v", vfb_max_v),
                 ("r_top_ohm", r_top_ohm), ("r_bottom_ohm", r_bottom_ohm)):
        _require_positive(n, v)
    _require_tolerance("tol_top", tol_top)
    _require_tolerance("tol_bottom", tol_bottom)
    vfb_min_v, vfb_typ_v, vfb_max_v = float(vfb_min_v), float(vfb_typ_v), float(vfb_max_v)
    r_top_ohm, r_bottom_ohm = float(r_top_ohm), float(r_bottom_ohm)
    tol_top, tol_bottom = float(tol_top), float(tol_bottom)
    if not (vfb_min_v <= vfb_typ_v <= vfb_max_v):
        raise BuckInputError.one(E_RANGE, "vfb", "VFB 限值次序应为 min <= typ <= max", "检查调用参数。")
    r_top_min = r_top_ohm * (1.0 - tol_top)
    r_top_max = r_top_ohm * (1.0 + tol_top)
    r_bot_min = r_bottom_ohm * (1.0 - tol_bottom)
    r_bot_max = r_bottom_ohm * (1.0 + tol_bottom)
    ratio_nominal = r_top_ohm / r_bottom_ohm
    ratio_min = r_top_min / r_bot_max
    ratio_max = r_top_max / r_bot_min
    return {
        "formula": "VOUT = VFB * (1 + R_top / R_bottom)",
        "vfb_v": {"min": vfb_min_v, "typ": vfb_typ_v, "max": vfb_max_v},
        "r_top_ohm": {"nominal": r_top_ohm, "tolerance": tol_top, "min": r_top_min, "max": r_top_max},
        "r_bottom_ohm": {"nominal": r_bottom_ohm, "tolerance": tol_bottom, "min": r_bot_min, "max": r_bot_max},
        "ratio": {"nominal": ratio_nominal, "min": ratio_min, "max": ratio_max},
        "nominal_v": vfb_typ_v * (1.0 + ratio_nominal),
        "min_v": vfb_min_v * (1.0 + ratio_min),
        "max_v": vfb_max_v * (1.0 + ratio_max),
    }


def voltage_budget(source_v_min, source_v_max, required_v_min, allowed_v_max, actual_trace_drop_v=None):
    """电压余量 / 走线压降预算（纯函数）。

    下限余量 = 源端最低值 - 负载要求下限；上限余量 = 允许最高值 - 源端最高值。
    源端范围已包含反馈基准与分压电阻的全部误差；actual_trace_drop_v 是独立的
    实际走线压降，给出时 remaining_after_trace_v = 下限余量 - 实际走线压降，
    只相减一次，不重复扣除同一误差。上限侧不扣走线压降（压降只会降低负载端电压）。
    """
    for n, v in (("source_v_min", source_v_min), ("source_v_max", source_v_max),
                 ("required_v_min", required_v_min), ("allowed_v_max", allowed_v_max)):
        _require_positive(n, v)
    _require_finite("source_v_min", source_v_min)
    if float(source_v_min) > float(source_v_max):
        raise BuckInputError.one(E_RANGE, "source_v_min",
                                 f"源端最低 {source_v_min} 大于源端最高 {source_v_max}", "检查调用参数。")
    if float(required_v_min) > float(allowed_v_max):
        raise BuckInputError.one(E_RANGE, "required_v_min",
                                 f"负载要求下限 {required_v_min} 大于允许最高 {allowed_v_max}", "检查调用参数。")
    drop = None
    if actual_trace_drop_v is not None:
        _require_finite("actual_trace_drop_v", actual_trace_drop_v)
        if float(actual_trace_drop_v) < 0:
            raise BuckInputError.one(E_NEGATIVE, "actual_trace_drop_v",
                                     f"不允许负值：{actual_trace_drop_v!r}", "改为 ≥ 0 的数值。")
        drop = float(actual_trace_drop_v)
    lower = float(source_v_min) - float(required_v_min)
    upper = float(allowed_v_max) - float(source_v_max)
    remaining = None if drop is None else (lower - drop)
    return {
        "lower_margin_v": lower,
        "upper_margin_v": upper,
        "lower_budget_v": lower,
        "upper_budget_v": upper,
        "actual_trace_drop_v": drop,
        "remaining_after_trace_v": remaining,
        "lower_ok": lower >= 0.0,
        "upper_ok": upper >= 0.0,
        "trace_ok": None if drop is None else (remaining >= 0.0),
        "source_range_negative_margin": (lower < 0.0) or (upper < 0.0),
        "note": ("下限余量即走线压降预算；它与源端电压范围来自同一误差集合，"
                 "实际走线压降只在此处相减一次，不重复扣除；上限侧不扣走线压降。"),
    }


def ccm_point(vin_v, vout_v, inductance_h, fsw_hz, iout_a):
    """理想 CCM 单点估算（纯函数，只验证公式）。

    D = VOUT / VIN
    ΔIL = VOUT * (VIN - VOUT) / (VIN * L * fSW)
    IL_peak = IOUT + ΔIL / 2
    IL_valley = IOUT - ΔIL / 2
    IL_rms = sqrt(IOUT^2 + ΔIL^2 / 12)

    限制：
      * 零负载（IOUT = 0）：不套用 CCM 模型，applicable = False，数值字段为 None。
      * 谷值 <= 0：处于 DCM/CCM 边界或不满足 CCM，applicable = False（数值仍给出以说明边界）。
      * VIN <= VOUT：Buck 降压公式不适用，applicable = False。
    """
    for n, v in (("vin_v", vin_v), ("vout_v", vout_v), ("inductance_h", inductance_h), ("fsw_hz", fsw_hz)):
        _require_positive(n, v)
    _require_finite("iout_a", iout_a)
    if float(iout_a) < 0:
        raise BuckInputError.one(E_NEGATIVE, "iout_a", f"不允许负值：{iout_a!r}", "改为 ≥ 0 的数值。")
    vin_v, vout_v = float(vin_v), float(vout_v)
    inductance_h, fsw_hz, iout_a = float(inductance_h), float(fsw_hz), float(iout_a)
    out = {
        "vin_v": vin_v, "vout_v": vout_v, "inductance_h": inductance_h, "fsw_hz": fsw_hz, "iout_a": iout_a,
        "applicable": False, "applicable_reason": None, "applicability_note": "",
        "duty": None, "delta_il_a": None, "il_peak_a": None, "il_valley_a": None, "il_rms_a": None,
    }
    if iout_a == 0.0:
        out["applicable_reason"] = "zero_load"
        out["applicability_note"] = ("零负载：不套用满载 CCM 模型（器件进入脉冲跳跃/DCM），"
                                     "不计算 D、纹波、峰值、谷值、RMS。")
        return out
    if vin_v <= vout_v:
        out["applicable_reason"] = "vin_not_above_vout"
        out["applicability_note"] = ("输入电压不高于输出电压：Buck（降压）拓扑的理想 CCM 公式不适用"
                                     "（D >= 1，压差/100% 占空比区未建模）。")
        return out
    duty = vout_v / vin_v
    delta = vout_v * (vin_v - vout_v) / (vin_v * inductance_h * fsw_hz)
    peak = iout_a + delta / 2.0
    valley = iout_a - delta / 2.0
    rms = math.sqrt(iout_a * iout_a + (delta * delta) / 12.0)
    out.update({"duty": duty, "delta_il_a": delta, "il_peak_a": peak,
                "il_valley_a": valley, "il_rms_a": rms})
    if valley <= 0.0:
        out["applicable"] = False
        out["applicable_reason"] = "dcm_or_boundary"
        out["applicability_note"] = ("谷值电流 <= 0：该点处于 DCM/CCM 边界或不满足 CCM，"
                                     "CCM 线性纹波公式不适用；数值仅用于说明边界。")
    else:
        out["applicable"] = True
    return out


def inductor_envelope(vin_min_v, vin_max_v, vout_v, inductance_h, tolerance, fsw_min_hz, fsw_max_hz, iout_a):
    """在最坏角点包络上估算电感电流（纯函数）。

    角点（ΔIL 对 VIN 单调增、对 fSW 与 L 单调减）：
      最大纹波角 = (VIN 上限, fSW 下限, L*(1-tolerance))
      最小纹波角 = (VIN 下限, fSW 上限, L*(1+tolerance))
    峰值最大、谷值最低取自最大纹波角；谷值最高（低侧限流对照用）取自最小纹波角——
    不使用最大纹波去推最高谷值。RMS 最大取自最大纹波角。
    """
    for n, v in (("vin_min_v", vin_min_v), ("vin_max_v", vin_max_v), ("vout_v", vout_v),
                 ("inductance_h", inductance_h), ("fsw_min_hz", fsw_min_hz), ("fsw_max_hz", fsw_max_hz)):
        _require_positive(n, v)
    _require_tolerance("tolerance", tolerance)
    _require_finite("iout_a", iout_a)
    if float(iout_a) < 0:
        raise BuckInputError.one(E_NEGATIVE, "iout_a", f"不允许负值：{iout_a!r}", "改为 ≥ 0 的数值。")
    vin_min_v, vin_max_v = float(vin_min_v), float(vin_max_v)
    vout_v, inductance_h = float(vout_v), float(inductance_h)
    tolerance = float(tolerance)
    fsw_min_hz, fsw_max_hz, iout_a = float(fsw_min_hz), float(fsw_max_hz), float(iout_a)
    if vin_min_v > vin_max_v:
        raise BuckInputError.one(E_RANGE, "vin_min_v",
                                 f"输入电压区间颠倒：{vin_min_v} > {vin_max_v}", "检查调用参数。")
    if fsw_min_hz > fsw_max_hz:
        raise BuckInputError.one(E_RANGE, "fsw_min_hz",
                                 f"开关频率区间颠倒：{fsw_min_hz} > {fsw_max_hz}", "检查调用参数。")
    l_min = inductance_h * (1.0 - tolerance)
    l_max = inductance_h * (1.0 + tolerance)
    out = {
        "applicable": False, "zero_load": False, "reason": None,
        "vin_range_v": [vin_min_v, vin_max_v], "fsw_range_hz": [fsw_min_hz, fsw_max_hz],
        "inductance_h": {"nominal": inductance_h, "tolerance": tolerance, "min": l_min, "max": l_max},
    }
    if iout_a == 0.0:
        out.update({"reason": "zero_load", "zero_load": True,
                    "note": "零负载：不套用 CCM 模型。"})
        return out
    if vin_min_v <= vout_v:
        out.update({"reason": "vin_not_above_vout",
                    "note": "输入电压下限不高于输出电压：Buck 理想 CCM 公式不适用。"})
        return out
    c_max = ccm_point(vin_max_v, vout_v, l_min, fsw_min_hz, iout_a)
    c_min = ccm_point(vin_min_v, vout_v, l_max, fsw_max_hz, iout_a)
    delta_max = c_max["delta_il_a"]
    delta_min = c_min["delta_il_a"]
    peak_max = iout_a + delta_max / 2.0
    peak_min = iout_a + delta_min / 2.0
    valley_at_max_ripple = iout_a - delta_max / 2.0
    valley_max = iout_a - delta_min / 2.0
    rms_max = math.sqrt(iout_a * iout_a + (delta_max * delta_max) / 12.0)
    out.update({
        "applicable": True,
        "corners": {
            "max_ripple": {"vin_v": vin_max_v, "fsw_hz": fsw_min_hz, "inductance_h": l_min, "delta_il_a": delta_max},
            "min_ripple": {"vin_v": vin_min_v, "fsw_hz": fsw_max_hz, "inductance_h": l_max, "delta_il_a": delta_min},
        },
        "duty": {"min": vout_v / vin_max_v, "max": vout_v / vin_min_v},
        "delta_il_max_a": delta_max,
        "delta_il_min_a": delta_min,
        "il_peak_max_a": peak_max,
        "il_peak_min_a": peak_min,
        "il_valley_min_a": valley_at_max_ripple,
        "il_valley_max_a": valley_max,
        "il_rms_max_a": rms_max,
        "ccm_all_corners": valley_at_max_ripple > 0.0,
        "note": ("峰值最大/谷值最低/RMS 最大取自最大纹波角（VIN 上限、fSW 下限、L 下限）；"
                 "谷值最高取自最小纹波角（VIN 下限、fSW 上限、L 上限），不用最大纹波推最高谷值。"),
    })
    return out


# ---------------------------------------------------------------------------
# 芯片参数库（与计算分离）
# ---------------------------------------------------------------------------
def validate_chip(data, field="chip.library"):
    """校验芯片参数库结构；不含任何芯片数值硬编码。返回原对象。"""
    if not isinstance(data, dict):
        raise BuckInputError.one(E_CHIP, field, "芯片参数库必须是 JSON 对象",
                                 "使用 schema 为 voltreach.buck.chip.v1 的参数库。")
    if data.get("schema") != SCHEMA_CHIP:
        raise BuckInputError.one(E_CHIP, field + ".schema",
                                 f"schema 必须为 {SCHEMA_CHIP}，实际为 {data.get('schema')!r}",
                                 "确认加载的是芯片参数库而不是设计输入。")
    params = data.get("parameters")
    if not isinstance(params, dict):
        raise BuckInputError.one(E_CHIP, field + ".parameters", "缺少 parameters 对象", "按参数库模板补齐。")
    errs = _Errors()

    def need_param(name, keys, ordered=False):
        p = params.get(name)
        if not isinstance(p, dict):
            errs.add(E_CHIP, f"{field}.parameters.{name}", "缺少该参数对象",
                     "按数据手册补齐（含来源页与测试条件）。")
            return
        for k in keys:
            v = p.get(k)
            if v is None:
                errs.add(E_CHIP, f"{field}.parameters.{name}.{k}", "缺少该限值（null）",
                         "补齐数据手册给出的限值；手册未给时不要编造。")
            elif not _is_number(v) or not math.isfinite(float(v)):
                errs.add(E_CHIP, f"{field}.parameters.{name}.{k}",
                         f"必须为有限数值，实际 {v!r}", "修正参数库。")
        if ordered:
            vals = [p.get(k) for k in keys]
            if all(_is_number(x) and math.isfinite(float(x)) for x in vals):
                if not (float(vals[0]) <= float(vals[1]) <= float(vals[2])):
                    errs.add(E_CHIP, f"{field}.parameters.{name}",
                             "限值次序应满足 min <= typ <= max", "核对数据手册的 MIN/TYP/MAX 列。")

    need_param("vfb", ("min", "typ", "max"), ordered=True)
    need_param("vin_recommended", ("min", "max"))
    need_param("fsw_hz", ("min", "typ", "max"), ordered=True)
    need_param("ilimit_high_peak_a", ("min", "typ", "max"), ordered=True)
    need_param("ilimit_low_valley_a", ("min", "typ", "max"), ordered=True)
    vr = params.get("vin_recommended")
    if isinstance(vr, dict) and all(_is_number(vr.get(k)) for k in ("min", "max")):
        if float(vr["min"]) > float(vr["max"]):
            errs.add(E_CHIP, f"{field}.parameters.vin_recommended", "min 大于 max", "核对数据手册。")
    vfb = params.get("vfb")
    if isinstance(vfb, dict):
        tc = vfb.get("test_conditions")
        rng = tc.get("applies_over_vin_range_v") if isinstance(tc, dict) else None
        if not (isinstance(rng, list) and len(rng) == 2
                and all(_is_number(x) and math.isfinite(float(x)) for x in rng)
                and float(rng[0]) <= float(rng[1])):
            errs.add(E_CHIP, f"{field}.parameters.vfb.test_conditions.applies_over_vin_range_v",
                     "vfb 必须声明测试条件适用的输入电压范围 [min, max]",
                     "按数据手册 VFB 行的测试条件填写；只在单点给出时写 [12, 12]。")
    skip = params.get("pulse_skip_peak_threshold_a")
    if skip is not None:
        if not isinstance(skip, dict):
            errs.add(E_CHIP, f"{field}.parameters.pulse_skip_peak_threshold_a", "必须是对象", "修正参数库。")
        else:
            for k in ("min", "typ", "max"):
                v = skip.get(k)
                if v is not None and (not _is_number(v) or not math.isfinite(float(v))):
                    errs.add(E_CHIP, f"{field}.parameters.pulse_skip_peak_threshold_a.{k}",
                             f"必须为有限数值或 null，实际 {v!r}", "修正参数库；手册未给时写 null。")
    # 额定连续输出电流（可选：缺该字段时加载不报错，但判定必须未定、不得默认合格）
    iout_p = params.get("iout_continuous_a")
    if iout_p is not None:
        if not isinstance(iout_p, dict):
            errs.add(E_CHIP, f"{field}.parameters.iout_continuous_a", "必须是对象",
                     "包含 value / unit / section / notes 的额定连续输出电流条目。")
        else:
            val = iout_p.get("value")
            if val is None or isinstance(val, bool) or not _is_number(val) or not math.isfinite(float(val)) or float(val) <= 0:
                errs.add(E_CHIP, f"{field}.parameters.iout_continuous_a.value",
                         f"额定连续输出电流必须是有限正数，实际 {val!r}", "按数据手册填写额定值。")
            if iout_p.get("unit") != "A":
                errs.add(E_CHIP, f"{field}.parameters.iout_continuous_a.unit",
                         f"单位必须为 \"A\"（内部统一 SI），实际 {iout_p.get('unit')!r}", "填 \"A\"。")
            notes = iout_p.get("notes")
            if not (isinstance(notes, list) and notes and all(isinstance(x, str) and x.strip() for x in notes)):
                errs.add(E_CHIP, f"{field}.parameters.iout_continuous_a.notes",
                         "必须提供非空的适用说明 notes（字符串数组）", "写明额定值的适用范围与口径。")
            sec = iout_p.get("section")
            if not (isinstance(sec, str) and sec.strip()):
                errs.add(E_CHIP, f"{field}.parameters.iout_continuous_a.section",
                         "必须提供来源章节 section", "写明手册章节与页码。")
    # 应用建议条目（若存在）：比较口径与介质条件仅允许文档化的取值
    recs = data.get("application_recommendations")
    if isinstance(recs, dict):
        dec = recs.get("input_decoupling")
        if isinstance(dec, dict):
            comp = dec.get("comparator")
            if comp is not None and comp not in ("gt", "ge"):
                errs.add(E_CHIP, f"{field}.application_recommendations.input_decoupling.comparator",
                         f"comparator 只允许 \"gt\" 或 \"ge\"，实际 {comp!r}", "按原厂措辞 over 写 \"gt\"。")
            rc = dec.get("requires_ceramic")
            if rc is not None and not isinstance(rc, bool):
                errs.add(E_CHIP, f"{field}.application_recommendations.input_decoupling.requires_ceramic",
                         f"requires_ceramic 必须是布尔值，实际 {rc!r}", "修正参数库。")
    errs.raise_if_any()
    return data


def load_chip_library(path, model=None, field="chip.library"):
    """读取并校验芯片参数库；model 给出时必须与库中 model 一致。"""
    data = load_json_file(path, field)
    validate_chip(data, field)
    if model is not None and str(model).strip() != "":
        got = str(data.get("model", ""))
        if got.strip().lower() != str(model).strip().lower():
            raise BuckInputError.one(E_CHIP, field + ".model",
                                     f"型号不一致：输入要求 {model!r}，参数库为 {got!r}",
                                     "让 chip.model 与参数库 model 一致。")
    data = dict(data)
    data["_resolved_path"] = os.path.abspath(path)
    return data


def _resolve_library_path(lib, base_dir):
    lib = os.path.expanduser(str(lib))
    if os.path.isabs(lib):
        return lib
    candidates = []
    if base_dir:
        candidates.append(os.path.join(base_dir, lib))
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(repo_root, lib))
    candidates.append(os.path.abspath(lib))
    for c in candidates:
        if os.path.exists(c):
            return os.path.abspath(c)
    return os.path.abspath(candidates[0])


# ---------------------------------------------------------------------------
# 设计输入校验
# ---------------------------------------------------------------------------
def _validate_design(design, base_dir=None):
    """校验设计输入并返回规范化上下文；任何输入错误都以 BuckInputError 抛出。"""
    if not isinstance(design, dict):
        raise BuckInputError.one(E_SHAPE, "design", "设计输入必须是 JSON 对象",
                                 "顶层包含 spec / chip / passives / cases / sources。")
    if design.get("schema") != SCHEMA_DESIGN:
        raise BuckInputError.one(E_SHAPE, "schema",
                                 f"schema 必须为 {SCHEMA_DESIGN}，实际为 {design.get('schema')!r}",
                                 f"在设计 JSON 顶层写 \"schema\": \"{SCHEMA_DESIGN}\"。")

    # ---- spec（用户规格）----
    errs = _Errors()
    spec_in = design.get("spec")
    if not isinstance(spec_in, dict):
        errs.add(E_SHAPE, "spec", "缺少 spec 对象（用户规格）", "补齐输入电压范围、输出标称、负载等规格。")
        errs.raise_if_any()
    inp = spec_in.get("input")
    vin_min = vin_max = None
    delta_vin_pp = None
    vin_peak_v = None
    if not isinstance(inp, dict):
        errs.add(E_SHAPE, "spec.input", "缺少输入电压范围对象 {v_min, v_max}",
                 "例如 {\"v_min\": 9, \"v_max\": 16}。")
    else:
        vin_min = _num(errs, inp, "v_min", "spec.input.v_min", kind="positive")
        vin_max = _num(errs, inp, "v_max", "spec.input.v_max", kind="positive")
        if vin_min is not None and vin_max is not None and vin_min > vin_max:
            errs.add(E_RANGE, "spec.input", f"输入电压区间颠倒：v_min {vin_min} > v_max {vin_max}",
                     "交换或修正 v_min / v_max。")
        delta_vin_pp = _num(errs, inp, "delta_vin_pp_v", "spec.input.delta_vin_pp_v",
                            kind="nonneg", required=False)
        vin_peak_v = _num(errs, inp, "vin_peak_v", "spec.input.vin_peak_v",
                          kind="positive", required=False)
        if vin_peak_v is not None and vin_max is not None and vin_peak_v < vin_max - 1e-12:
            errs.add(E_RANGE, "spec.input.vin_peak_v",
                     f"实际输入峰值 {vin_peak_v} V 不能低于直流上限 v_max {vin_max} V",
                     "实际峰值应 >= v_max；若只想给纹波请改用 delta_vin_pp_v。")
    vout = None
    outp = spec_in.get("output")
    if outp is not None:
        if not isinstance(outp, dict):
            errs.add(E_SHAPE, "spec.output", "output 必须是对象（如 {\"v_nominal\": 5}）", "修正结构。")
        else:
            vout = _num(errs, outp, "v_nominal", "spec.output.v_nominal", kind="positive", required=False)
    loads_in = spec_in.get("loads")
    loads = []
    if not isinstance(loads_in, list) or len(loads_in) == 0:
        errs.add(E_SHAPE, "spec.loads", "loads 必须是非空数组",
                 "至少给出一个负载 {id, current_a, v_min, v_max}。")
    else:
        seen = set()
        for i, ld in enumerate(loads_in):
            f = f"spec.loads[{i}]"
            if not isinstance(ld, dict):
                errs.add(E_SHAPE, f, "负载必须是对象", "包含 id / current_a / v_min / v_max。")
                continue
            lid = ld.get("id")
            if not isinstance(lid, str) or not lid.strip():
                errs.add(E_SHAPE, f + ".id", "负载 id 必须是非空字符串", "例如 \"A\"。")
                lid = None
            elif lid in seen:
                errs.add(E_SHAPE, f + ".id", f"负载 id 重复：{lid!r}", "每个负载使用唯一 id。")
            else:
                seen.add(lid)
            cur = _num(errs, ld, "current_a", f + ".current_a", kind="nonneg")
            peak = _num(errs, ld, "peak_current_a", f + ".peak_current_a", kind="nonneg", required=False)
            if cur is not None and peak is not None and peak < cur:
                errs.add(E_RANGE, f + ".peak_current_a", f"峰值电流 {peak} 小于持续电流 {cur}",
                         "峰值电流应 >= 持续电流；没有峰值数据请省略该字段。")
            vmin = _num(errs, ld, "v_min", f + ".v_min", kind="positive")
            vmax = _num(errs, ld, "v_max", f + ".v_max", kind="positive")
            if vmin is not None and vmax is not None and vmin > vmax:
                errs.add(E_RANGE, f, f"负载电压窗口颠倒：v_min {vmin} > v_max {vmax}", "修正 v_min / v_max。")
            loads.append({"index": i, "id": lid, "current_a": cur, "peak_current_a": peak,
                          "v_min": vmin, "v_max": vmax})
    drop = None
    trace_note = None
    tr = spec_in.get("trace")
    if tr is not None:
        if not isinstance(tr, dict):
            errs.add(E_SHAPE, "spec.trace", "trace 必须是对象（如 {\"drop_v\": 0.01}）", "修正结构。")
        else:
            drop = _num(errs, tr, "drop_v", "spec.trace.drop_v", kind="nonneg", required=False)
            if tr.get("note") is not None and not isinstance(tr.get("note"), str):
                errs.add(E_SHAPE, "spec.trace.note", "note 必须是字符串", "修正类型。")
            trace_note = tr.get("note")
    checks = list(ALL_CHECKS)
    checks_defaulted = True
    checks_in = spec_in.get("checks")
    if checks_in is not None:
        if not isinstance(checks_in, list) or len(checks_in) == 0:
            errs.add(E_SHAPE, "spec.checks", "checks 必须是非空数组（可省略表示全部）",
                     "取值 feedback / inductor / capacitors 的子集。")
        else:
            bad = [c for c in checks_in if not isinstance(c, str) or c not in ALL_CHECKS]
            if bad:
                errs.add(E_SHAPE, "spec.checks", f"未知检查项：{bad!r}",
                         f"只允许 {list(ALL_CHECKS)} 的子集。")
            elif len(set(checks_in)) != len(checks_in):
                errs.add(E_SHAPE, "spec.checks", "检查项重复", "去重。")
            else:
                checks = [c for c in ALL_CHECKS if c in checks_in]
                checks_defaulted = False
    errs.raise_if_any()

    # ---- chip（芯片数据引用）----
    chip_in = design.get("chip")
    if not isinstance(chip_in, dict):
        raise BuckInputError.one(E_SHAPE, "chip",
                                 "缺少 chip 对象（{\"library\": \"芯片参数库路径\", \"model\": \"芯片型号\"}）",
                                 "芯片数据与计算代码分离，用 library 指向参数库 JSON。")
    lib = chip_in.get("library")
    if not isinstance(lib, str) or not lib.strip():
        raise BuckInputError.one(E_SHAPE, "chip.library", "chip.library 必须是非空字符串路径",
                                 "例如 \"design/chips/<型号>.json\"，相对设计文件或仓库根目录，或绝对路径。")
    model = chip_in.get("model")
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise BuckInputError.one(E_SHAPE, "chip.model", "chip.model 若提供必须是非空字符串",
                                 "删除该字段或填正确型号。")
    chip = load_chip_library(_resolve_library_path(lib, base_dir), model)

    # ---- passives（无源器件）----
    errs = _Errors()
    pas_in = design.get("passives")
    if not isinstance(pas_in, dict):
        raise BuckInputError.one(E_SHAPE, "passives",
                                 "缺少 passives 对象（无源器件；没有数据时写 {}）",
                                 "补齐或写成 {}，缺失项会标为证据不足。")
    resistors = {}
    res_in = pas_in.get("resistors")
    if res_in is not None:
        if not isinstance(res_in, dict):
            errs.add(E_SHAPE, "passives.resistors",
                     "resistors 必须是对象 {r_top:{...}, r_bottom:{...}}", "修正结构。")
        else:
            for role in ("r_top", "r_bottom"):
                ent = res_in.get(role)
                f = f"passives.resistors.{role}"
                if ent is None:
                    continue
                if not isinstance(ent, dict):
                    errs.add(E_SHAPE, f, "必须是对象 {value_ohm, tolerance}", "修正结构。")
                    continue
                val = _num(errs, ent, "value_ohm", f + ".value_ohm", kind="positive")
                tol = _num(errs, ent, "tolerance", f + ".tolerance", kind="tolerance", required=False)
                part = ent.get("part")
                if part is not None and not isinstance(part, str):
                    errs.add(E_SHAPE, f + ".part", "part 必须是字符串", "修正类型。")
                resistors[role] = {"value_ohm": val, "tolerance": tol, "part": part}
    inductor = None
    ind_in = pas_in.get("inductor")
    if ind_in is not None:
        if not isinstance(ind_in, dict):
            errs.add(E_SHAPE, "passives.inductor", "inductor 必须是对象", "包含 value_h / tolerance 等。")
        else:
            f = "passives.inductor"
            lval = _num(errs, ind_in, "value_h", f + ".value_h", kind="positive")
            ltol = _num(errs, ind_in, "tolerance", f + ".tolerance", kind="tolerance", required=False)
            sat = _num(errs, ind_in, "saturation_current_a", f + ".saturation_current_a",
                       kind="positive", required=False)
            tr_ = _num(errs, ind_in, "temp_rise_current_a", f + ".temp_rise_current_a",
                       kind="positive", required=False)
            part = ind_in.get("part")
            if part is not None and not isinstance(part, str):
                errs.add(E_SHAPE, f + ".part", "part 必须是字符串", "修正类型。")
            inductor = {"value_h": lval, "tolerance": ltol, "saturation_current_a": sat,
                        "temp_rise_current_a": tr_, "part": part}

    def read_caps(key):
        raw = pas_in.get(key)
        out = []
        if raw is None:
            return out
        if not isinstance(raw, list):
            errs.add(E_SHAPE, f"passives.{key}", "电容必须是数组（每颗一个对象）", "修正结构。")
            return out
        for j, cap in enumerate(raw):
            f = f"passives.{key}[{j}]"
            if not isinstance(cap, dict):
                errs.add(E_SHAPE, f, "电容条目必须是对象", "包含 capacitance_f / voltage_rating_v 等。")
                continue
            cval = _num(errs, cap, "capacitance_f", f + ".capacitance_f", kind="positive")
            ctol = _num(errs, cap, "tolerance", f + ".tolerance", kind="tolerance", required=False)
            vrat = _num(errs, cap, "voltage_rating_v", f + ".voltage_rating_v", kind="positive")
            count = cap.get("count", 1)
            if count is None:
                count = 1
            if isinstance(count, bool) or not isinstance(count, int) or count < 1:
                errs.add(E_SHAPE, f + ".count", f"count 必须是 >= 1 的整数，实际 {count!r}",
                         "改为整数，例如 2。")
                count = None
            eff = _num(errs, cap, "effective_capacitance_f", f + ".effective_capacitance_f",
                       kind="positive", required=False)
            if eff is not None and cval is not None:
                upper = cval * (1.0 + (ctol if ctol is not None else 0.0))
                if eff > upper * (1.0 + 1e-9):
                    errs.add(E_SHAPE, f + ".effective_capacitance_f",
                             f"有效容量 {eff} 超过标称上限 {upper}（标称 {cval}，公差 {ctol}）：数据自相矛盾",
                             "核对有效容量与标称值；有效容量应不大于标称上限。")
            esr = _num(errs, cap, "esr_ohm", f + ".esr_ohm", kind="nonneg", required=False)
            ripple = _num(errs, cap, "ripple_current_rating_a", f + ".ripple_current_rating_a",
                          kind="positive", required=False)
            part = cap.get("part")
            if part is not None and not isinstance(part, str):
                errs.add(E_SHAPE, f + ".part", "part 必须是字符串", "修正类型。")
            dielectric = cap.get("dielectric")
            if dielectric is not None and (not isinstance(dielectric, str) or not dielectric.strip()):
                errs.add(E_SHAPE, f + ".dielectric",
                         "dielectric 若提供必须是非空字符串（如 ceramic / X7R / electrolytic）",
                         "删除该字段或填写介质类型；未确认介质时如实省略。")
            out.append({"index": j, "part": part, "capacitance_f": cval, "tolerance": ctol,
                        "voltage_rating_v": vrat, "count": count, "effective_capacitance_f": eff,
                        "esr_ohm": esr, "ripple_current_rating_a": ripple,
                        "dielectric": dielectric})
        return out

    input_caps = read_caps("input_capacitors")
    output_caps = read_caps("output_capacitors")
    errs.raise_if_any()

    # ---- cases（工况）----
    errs = _Errors()
    load_ids = [l["id"] for l in loads]
    fsw_param = chip["parameters"]["fsw_hz"]
    cases = []
    cases_in = design.get("cases")
    if cases_in is None:
        n = len(loads)
        for mask in range(1, 1 << n):
            ids = [loads[i]["id"] for i in range(n) if mask & (1 << i)]
            cases.append({"id": "+".join(ids), "loads": ids, "vin_v": None, "fsw_hz": None})
    elif not isinstance(cases_in, list) or len(cases_in) == 0:
        errs.add(E_SHAPE, "cases", "cases 必须是非空数组（可省略以自动生成单开与同时组合）", "修正结构。")
    else:
        seen_ids = set()
        for i, cs in enumerate(cases_in):
            f = f"cases[{i}]"
            if not isinstance(cs, dict):
                errs.add(E_SHAPE, f, "工况必须是对象 {id, loads:[...]}", "修正结构。")
                continue
            cid = cs.get("id")
            if not isinstance(cid, str) or not cid.strip():
                errs.add(E_SHAPE, f + ".id", "工况 id 必须是非空字符串", "例如 \"both\"。")
                cid = None
            elif cid in seen_ids:
                errs.add(E_SHAPE, f + ".id", f"工况 id 重复：{cid!r}", "使用唯一 id。")
            else:
                seen_ids.add(cid)
            lds = cs.get("loads")
            if not isinstance(lds, list) or len(lds) == 0:
                errs.add(E_SHAPE, f + ".loads", "loads 必须是非空负载 id 数组", "例如 [\"A\", \"B\"]。")
                lds = []
            elif any(not isinstance(x, str) for x in lds):
                errs.add(E_SHAPE, f + ".loads", "loads 元素必须是负载 id 字符串", "修正类型。")
                lds = []
            else:
                unknown = [x for x in lds if x not in load_ids]
                if unknown:
                    errs.add(E_SHAPE, f + ".loads", f"引用了未定义的负载：{unknown}",
                             f"可用负载：{load_ids}。")
                if len(set(lds)) != len(lds):
                    errs.add(E_SHAPE, f + ".loads", "同一工况内负载重复", "每个负载至多出现一次。")
            vin_v = _num(errs, cs, "vin_v", f + ".vin_v", kind="positive", required=False)
            if vin_v is not None and vin_min is not None and vin_max is not None:
                if not (vin_min - 1e-12 <= vin_v <= vin_max + 1e-12):
                    errs.add(E_CASE, f + ".vin_v",
                             f"工况固定输入电压 {vin_v} V 不在规格输入范围 [{vin_min}, {vin_max}] V 内",
                             "改为范围内的值，或删除 vin_v 以扫描全输入范围。")
            fsw_v = _num(errs, cs, "fsw_hz", f + ".fsw_hz", kind="positive", required=False)
            if fsw_v is not None and not (fsw_param["min"] - 1e-6 <= fsw_v <= fsw_param["max"] + 1e-6):
                errs.add(E_CASE, f + ".fsw_hz",
                         f"工况固定开关频率 {fsw_v} Hz 不在芯片手册范围 [{fsw_param['min']}, {fsw_param['max']}] Hz 内",
                         "改为手册范围内的值，或删除 fsw_hz 以扫描全范围。")
            cases.append({"id": cid, "loads": list(lds), "vin_v": vin_v, "fsw_hz": fsw_v})

    # ---- sources / meta ----
    sources = design.get("sources")
    if sources is None:
        sources = []
    elif not isinstance(sources, list):
        errs.add(E_SHAPE, "sources", "sources 必须是数组（记录输入数据来源）", "修正结构。")
        sources = []
    else:
        for i, s in enumerate(sources):
            if not isinstance(s, (dict, str)):
                errs.add(E_SHAPE, f"sources[{i}]", "来源条目必须是对象或字符串", "修正类型。")
    meta = design.get("meta")
    if meta is not None and not isinstance(meta, dict):
        errs.add(E_SHAPE, "meta", "meta 必须是对象（可省略）", "修正结构。")
        meta = None
    errs.raise_if_any()

    return {
        "design_meta": meta or {},
        "spec": {
            "input": {"v_min": vin_min, "v_max": vin_max,
                      "delta_vin_pp_v": delta_vin_pp, "vin_peak_v": vin_peak_v},
            "output": {"v_nominal": vout},
            "loads": loads,
            "trace": {"drop_v": drop, "note": trace_note},
        },
        "chip": chip,
        "passives": {"resistors": resistors, "inductor": inductor,
                     "input_capacitors": input_caps, "output_capacitors": output_caps},
        "cases": cases,
        "checks": checks,
        "checks_defaulted": checks_defaulted,
        "sources": sources,
    }


# ---------------------------------------------------------------------------
# 检查项
# ---------------------------------------------------------------------------
def _verdict(statuses):
    """把一组子项状态汇总为 (status, mixed)，口径与 V0.1.1 report.py 一致。

    - 仅 FAIL（没有未定/不适用）→ FAIL
    - FAIL 与未定/不适用并存 → UNDETERMINED（mixed=True），已知 FAIL 证据保留在明细中
    - 无 FAIL 但有未定/不适用 → UNDETERMINED（全为 NOT_APPLICABLE 时为 NOT_APPLICABLE）
    - 全部 PASS → PASS
    """
    ss = list(statuses)
    if not ss:
        return UNDETERMINED, False
    fails = [s for s in ss if s == FAIL]
    und = [s for s in ss if s in (UNDETERMINED, NOT_APPLICABLE)]
    if fails and und:
        return UNDETERMINED, True
    if fails:
        return FAIL, False
    if und:
        if all(s == NOT_APPLICABLE for s in ss):
            return NOT_APPLICABLE, False
        return UNDETERMINED, False
    return PASS, False


def _combine(statuses):
    """合并子项状态（单状态返回）；FAIL+未定的混合由 _verdict 归入 UNDETERMINED。"""
    return _verdict(statuses)[0]


def _check_operating(ctx):
    spec = ctx["spec"]
    chip = ctx["chip"]
    params = chip["parameters"]
    vin = spec["input"]
    vout = spec["output"]["v_nominal"]
    vr = params["vin_recommended"]
    items = []
    missing = []
    ok = (vin["v_min"] >= vr["min"]) and (vin["v_max"] <= vr["max"])
    if ok:
        items.append({
            "id": "input_voltage_range", "status": PASS,
            "value": {"v_min": vin["v_min"], "v_max": vin["v_max"]}, "unit": "V",
            "limit": {"min": vr["min"], "max": vr["max"]},
            "source": {"section": vr.get("section"), "page": vr.get("page")},
            "limit_kind": "device_rating",
            "note": f"输入范围在推荐工作条件 {vr['min']}–{vr['max']} V 内。",
        })
    else:
        absmax = params.get("vin_abs_max") or {}
        beyond_abs = False
        if absmax.get("max") is not None and vin["v_max"] > absmax["max"]:
            beyond_abs = True
        if absmax.get("min") is not None and vin["v_min"] < absmax["min"]:
            beyond_abs = True
        if beyond_abs:
            note = (f"输入范围超出绝对最大额定（{absmax.get('min')}–{absmax.get('max')} V，5.1 p.4）："
                    "可能造成永久损坏，不能按本芯片设计。")
        else:
            note = (f"输入范围超出推荐工作条件 {vr['min']}–{vr['max']} V（5.3 p.4）："
                    "器件不保证正常工作，不能按本芯片作达标结论。")
        items.append({
            "id": "input_voltage_range", "status": FAIL,
            "value": {"v_min": vin["v_min"], "v_max": vin["v_max"]}, "unit": "V",
            "limit": {"min": vr["min"], "max": vr["max"]},
            "source": {"section": vr.get("section"), "page": vr.get("page")},
            "limit_kind": "device_rating",
            "note": note,
        })
    # ---- 输入节点峰值与芯片绝对最大额定输入电压（独立于直流推荐范围；所有检查组合均核对）----
    peak_info = _input_max_voltage(ctx)
    absmax = params.get("vin_abs_max") or {}
    abs_max_v = absmax.get("max")
    vin_peak_value = None
    if peak_info["screening_only"]:
        items.append({
            "id": "input_voltage_peak", "status": UNDETERMINED,
            "participates_in_verdict": False,
            "screening_only": True,
            "value_v": {"vin_max_dc_v": peak_info["vin_max_dc_v"],
                        "delta_vin_pp_v": None, "vin_peak_v": None,
                        "basis": peak_info["basis"]},
            "limit_kind": "device_rating",
            "note": ("未提供 spec.input.delta_vin_pp_v 或 spec.input.vin_peak_v：仅按直流 VINmax "
                     "核对推荐工作范围（见 input_voltage_range），不凭空制造输入峰值/瞬态值；"
                     f"芯片绝对最大额定输入电压上限 {abs_max_v} V（5.1 p.4）未做峰值核对。"),
        })
    elif abs_max_v is None:
        missing.append("chip.parameters.vin_abs_max.max")
        items.append({
            "id": "input_voltage_peak", "status": UNDETERMINED,
            "value_v": {"peak_v": peak_info["max_voltage_v"], "basis": peak_info["basis"]},
            "limit_kind": "device_rating",
            "note": ("已算出输入峰值，但芯片参数库缺少 vin_abs_max.max，无法核对绝对最大额定输入电压，按未定处理。"),
        })
    else:
        abs_max_v = float(abs_max_v)
        vin_peak_value = peak_info["max_voltage_v"]
        basis_txt = ("显式输入峰值 spec.input.vin_peak_v" if peak_info["basis"] == "user_peak"
                     else "VINmax + ΔVIN/2")
        base_v = {
            "peak_v": vin_peak_value, "vin_max_dc_v": peak_info["vin_max_dc_v"],
            "delta_vin_pp_v": peak_info["delta_vin_pp_v"],
            "vin_peak_input_v": peak_info["vin_peak_v"],
            "basis": peak_info["basis"], "absolute_max_v": abs_max_v,
        }
        src_abs = {"section": absmax.get("section"), "page": absmax.get("page")}
        if vin_peak_value > abs_max_v + 1e-12:
            items.append({
                "id": "input_voltage_peak", "status": FAIL,
                "severity": "hard_failure",
                "value_v": base_v, "unit": "V",
                "limit": {"max": abs_max_v},
                "source": src_abs, "limit_kind": "device_rating",
                "note": (f"输入节点峰值 {vin_peak_value:.6f} V（{basis_txt}；直流上限 "
                         f"{peak_info['vin_max_dc_v']} V）超过芯片绝对最大额定输入电压上限 "
                         f"{abs_max_v} V（5.1 Absolute Maximum Ratings p.4）：硬性失败，可能造成永久损坏；"
                         "即使输入电容耐压足够也不能证明芯片可承受。"
                         "适用于所有工况；请降低输入峰值或改用满足绝对最大额定的器件。"),
            })
        elif vin_peak_value > float(vr["max"]) + 1e-12:
            items.append({
                "id": "input_voltage_peak", "status": FAIL,
                "severity": "recommended_exceeded",
                "value_v": base_v, "unit": "V",
                "limit": {"max": abs_max_v, "recommended_max": vr["max"]},
                "source": src_abs, "limit_kind": "device_rating",
                "note": (f"输入节点峰值 {vin_peak_value:.6f} V（{basis_txt}）未超过绝对最大额定上限 "
                         f"{abs_max_v} V，但超过推荐工作范围上限 {vr['max']} V（5.3 p.4）："
                         "器件不保证正常工作，不能按推荐工作条件作达标结论（非永久损坏硬性超限）。"),
            })
        else:
            items.append({
                "id": "input_voltage_peak", "status": PASS,
                "value_v": base_v, "unit": "V",
                "limit": {"max": abs_max_v, "recommended_max": vr["max"]},
                "source": src_abs, "limit_kind": "device_rating",
                "note": (f"输入节点峰值 {vin_peak_value:.6f} V（{basis_txt}）未超过绝对最大额定上限 "
                         f"{abs_max_v} V，也未超过推荐工作范围上限 {vr['max']} V；"
                         "绝对最大额定核对与直流推荐区间核对分开记录。"),
            })
    if vout is not None:
        head_ok = vin["v_min"] > vout
        items.append({
            "id": "topology_headroom", "status": PASS if head_ok else FAIL,
            "value_v": {"vin_min": vin["v_min"], "vout_nominal": vout},
            "limit_kind": "device_rating",
            "note": (f"输入下限 {vin['v_min']} V > 输出标称 {vout} V：Buck 降压拓扑有占空比余量。"
                     if head_ok else
                     f"输入下限 {vin['v_min']} V 不高于输出标称 {vout} V：Buck 为降压拓扑，"
                     "无法在全输入范围维持稳压（压差/100% 占空比区未建模）。"),
        })

    # ---- 额定连续输出电流（与高/低侧保护限流阈值分开核对）----
    p_cur = params.get("iout_continuous_a")
    rated = p_cur.get("value") if isinstance(p_cur, dict) else None
    if not _is_number(rated) or not math.isfinite(float(rated)) or float(rated) <= 0:
        missing.append("chip.parameters.iout_continuous_a.value")
        items.append({
            "id": "continuous_output_current", "status": UNDETERMINED,
            "value_a": None, "limit_a": None, "margin_a": None, "unit": "A",
            "limit_kind": "device_rating",
            "note": ("芯片参数库缺少额定连续输出电流（parameters.iout_continuous_a.value）或该值无效："
                     "无法核对持续负载电流，按未定处理（缺资料不默认合格）。"),
        })
    else:
        rated = float(rated)
        loads_by_id = {l["id"]: l for l in spec["loads"]}
        src = {"section": p_cur.get("section"), "page": p_cur.get("page")}
        for cs in ctx["cases"]:
            lds = [loads_by_id[x] for x in cs["loads"]]
            sustained = sum(l["current_a"] for l in lds)
            margin = rated - sustained
            ok_c = margin >= -1e-12
            at_limit = abs(margin) <= 1e-9
            if ok_c and at_limit:
                detail = (f"= 额定连续输出电流 {rated} A：已达额定上限，零余量，热设计待验证"
                          "（未超出芯片额定能力，不等同于超出芯片能力）。")
            elif ok_c:
                detail = (f"< 额定连续输出电流 {rated} A；未超出芯片额定能力，"
                          "不代表已通过温升/热设计核查。")
            else:
                detail = (f"超过额定连续输出电流 {rated} A：超出芯片额定持续输出能力。")
            items.append({
                "id": "continuous_output_current", "case_id": cs["id"],
                "loads": list(cs["loads"]),
                "status": PASS if ok_c else FAIL,
                "value_a": sustained, "limit_a": rated, "margin_a": margin, "unit": "A",
                "source": src, "limit_kind": "device_rating",
                "note": (
                    f"工况 {cs['id']}（负载 {'+'.join(cs['loads'])}）持续电流合计 {sustained:.6f} A "
                    + detail
                    + "判定口径为不超过额定值（≤）；按单个工况求和，不同工况中互斥的负载不相加；"
                    "低于或等于额定值均不代表已通过温升/热设计核查；"
                    "高侧峰值限流与低侧谷值限流（I(LIM_HS)/I(LIM_LS)）另见电感与电流检查，不替代本项。"
                ),
            })
    status, mixed = _verdict([it["status"] for it in items
                               if it.get("participates_in_verdict", True)])
    out = {"status": status, "mixed": mixed, "items": items, "missing_data": missing}
    if vin_peak_value is not None:
        out["input_peak_v"] = vin_peak_value
    if isinstance(p_cur, dict) and _is_number(p_cur.get("value")):
        out["continuous_output_current_limit"] = {
            "value_a": float(p_cur["value"]), "unit": p_cur.get("unit"),
            "section": p_cur.get("section"), "page": p_cur.get("page"),
            "comparator": "less_or_equal",
            "note": ("额定连续输出电流是独立于保护限流阈值的器件额定能力；按工况持续电流求和核对，"
                     "不超过（≤）额定值判定为未超限；3.00 A 等于额定值为零余量边界，"
                     "不标为超出芯片能力；如需工程降额应另列独立策略，不改变手册规格。"),
        }
    return out


def _check_feedback(ctx, chip):
    spec = ctx["spec"]
    resistors = ctx["passives"]["resistors"]
    loads = spec["loads"]
    vin = spec["input"]
    vfb = chip["parameters"]["vfb"]
    tc = vfb.get("test_conditions") or {}
    cov_rng = tc.get("applies_over_vin_range_v") or [None, None]
    rt = resistors.get("r_top")
    rb = resistors.get("r_bottom")
    missing = []
    if not rt or rt.get("value_ohm") is None:
        missing.append("passives.resistors.r_top.value_ohm")
    elif rt.get("tolerance") is None:
        missing.append("passives.resistors.r_top.tolerance")
    if not rb or rb.get("value_ohm") is None:
        missing.append("passives.resistors.r_bottom.value_ohm")
    elif rb.get("tolerance") is None:
        missing.append("passives.resistors.r_bottom.tolerance")
    required_min = max(l["v_min"] for l in loads)
    allowed_max = min(l["v_max"] for l in loads)
    base = {
        "formula": "VOUT = VFB * (1 + R_top / R_bottom)",
        "vfb": {
            "min_v": vfb["min"], "typ_v": vfb["typ"], "max_v": vfb["max"], "unit": "V",
            "source": {"section": vfb.get("section"), "page": vfb.get("page")},
            "test_conditions": tc,
            "guarantee_vin_range_v": [cov_rng[0], cov_rng[1]],
            "typical_not_guaranteed": f"{vfb['typ']} V 为典型值；判定只用 min/max 保证限值。",
        },
        "required_window_v": {"min": required_min, "max": allowed_max},
        "input_range_v": {"min": vin["v_min"], "max": vin["v_max"]},
        "missing_data": missing,
    }
    if missing:
        base.update({
            "status": UNDETERMINED,
            "mixed": False,
            "items": [{"id": "feedback_data", "status": UNDETERMINED,
                       "note": "缺少分压电阻数据：" + "、".join(missing)}],
            "note": "缺少分压电阻值或公差，无法计算反馈输出电压范围。",
            "nominal_v": None, "min_v": None, "max_v": None, "range_v": None,
            "lower_margin_v": None, "upper_margin_v": None,
            "lower_margin_mv": None, "upper_margin_mv": None,
            "per_load": [], "risk": None, "risk_note": "",
            "vfb_condition_covered": None, "vfb_condition_evidence": None,
            "voltage": None, "trace_budget": None,
        })
        return base

    fv = feedback_voltage(vfb["min"], vfb["typ"], vfb["max"],
                          rt["value_ohm"], rb["value_ohm"], rt["tolerance"], rb["tolerance"])
    drop = spec["trace"]["drop_v"]
    budget = voltage_budget(fv["min_v"], fv["max_v"], required_min, allowed_max, drop)
    lower, upper = budget["lower_margin_v"], budget["upper_margin_v"]
    has_range = cov_rng[0] is not None and cov_rng[1] is not None
    covered = (has_range
               and vin["v_min"] >= cov_rng[0] - 1e-12 and vin["v_max"] <= cov_rng[1] + 1e-12)
    intersects = (has_range
                  and not (vin["v_max"] < cov_rng[0] - 1e-12 or vin["v_min"] > cov_rng[1] + 1e-12))
    extrapolated_only = not intersects
    trace_neg = drop is not None and budget["remaining_after_trace_v"] < 0
    negative_present = (lower < 0) or (upper < 0) or trace_neg
    risk = {
        "source_lower_risk": lower < 0,
        "source_upper_risk": upper < 0,
        "both_sides": (lower < 0 and upper < 0),
        "source_error_exceeds_load_window": (lower < 0 or upper < 0),
        "negative_margin_present": negative_present,
        "evidence_confirmed": bool(intersects),
        "extrapolated_only": extrapolated_only,
    }
    per_load = []
    for l in loads:
        lm = fv["min_v"] - l["v_min"]
        um = l["v_max"] - fv["max_v"]
        if lm >= 0 and um >= 0:
            pl_status = PASS
        else:
            pl_status = FAIL if intersects else UNDETERMINED
        per_load.append({
            "id": l["id"], "required_v_min": l["v_min"], "required_v_max": l["v_max"],
            "lower_margin_v": lm, "upper_margin_v": um,
            "lower_margin_mv": lm * 1000.0, "upper_margin_mv": um * 1000.0,
            "status": pl_status,
            "evidence": "guaranteed_vfb_test_condition" if intersects else "extrapolation_only",
        })
    trace_note = spec["trace"].get("note")
    if drop is not None:
        rem = budget["remaining_after_trace_v"]
        if rem >= 0:
            trace_status = PASS
        else:
            trace_status = FAIL if intersects else UNDETERMINED
    else:
        trace_status = UNDETERMINED
    trace_budget = {
        "lower_budget_v": lower, "upper_budget_v": upper,
        "lower_budget_mv": lower * 1000.0, "upper_budget_mv": upper * 1000.0,
        "actual_trace_drop_v": drop,
        "remaining_after_trace_v": budget["remaining_after_trace_v"],
        "remaining_after_trace_mv": (None if budget["remaining_after_trace_v"] is None
                                     else budget["remaining_after_trace_v"] * 1000.0),
        "status": trace_status,
        "participates_in_verdict": drop is not None,
        "note": ("下限余量（源端最低 − 负载要求下限）即走线压降预算；它已包含 VFB 与分压电阻的全部误差"
                 "（同一误差集合，不重复扣除）。"
                 + ("实际走线压降是独立物理量，仅在此处相减一次：剩余 = 下限预算 − 实际压降；"
                    "上限侧不扣走线压降（压降只会降低负载端电压）。" if drop is not None else
                    "未提供 spec.trace.drop_v：只报告预算数值，不比较实际走线损耗；该项不参与整体判定。"
                    "上限侧不扣走线压降（压降只会降低负载端电压）。")),
        "input_note": trace_note,
    }
    items = []
    if covered:
        cov_item = {
            "id": "vfb_condition_coverage", "status": PASS,
            "note": (f"输入范围 {vin['v_min']}–{vin['v_max']} V 在 VFB 保证条件 "
                     f"{cov_rng[0]}–{cov_rng[1]} V 内。"),
        }
    elif extrapolated_only:
        cov_item = {
            "id": "vfb_condition_coverage", "status": UNDETERMINED,
            "note": (f"VFB 限值 {vfb['min']}/{vfb['typ']}/{vfb['max']} V 的测试条件为 "
                     f"{tc.get('text', 'VIN = 12V')}（5.5 节 p.{vfb.get('page')}）；"
                     f"当前输入范围 {vin['v_min']}–{vin['v_max']} V 完全不含该测试条件范围 "
                     f"{cov_rng[0]}–{cov_rng[1]} V。上述极限数值只是参考外推，不能当作全输入范围的保证限值，"
                     "也不能据此记为已证实失败；需向原厂确认该输入范围的 VFB 限值，或改用保证条件覆盖本输入的器件。"),
        }
    else:
        cov_item = {
            "id": "vfb_condition_coverage", "status": UNDETERMINED,
            "note": (f"VFB 限值 {vfb['min']}/{vfb['typ']}/{vfb['max']} V 的测试条件为 "
                     f"{tc.get('text', 'VIN = 12V')}（5.5 节 p.{vfb.get('page')}）；"
                     f"当前输入范围 {vin['v_min']}–{vin['v_max']} V 未完全覆盖该条件"
                     f"（仅 {cov_rng[0]}–{cov_rng[1]} V 区间可作保证证据，其余输入范围仍为未定，需向原厂确认）。"),
        }
    items.append(cov_item)
    if lower >= 0:
        items.append({
            "id": "lower_margin", "status": PASS,
            "value_v": lower, "value_mv": lower * 1000.0, "limit_kind": "device_rating",
            "note": (f"源端最低 {fv['min_v']:.6f} V − 负载要求下限 {required_min} V = {lower * 1000:+.3f} mV。"),
        })
    elif intersects:
        items.append({
            "id": "lower_margin", "status": FAIL,
            "value_v": lower, "value_mv": lower * 1000.0, "limit_kind": "device_rating",
            "evidence": "guaranteed_vfb_test_condition",
            "note": (f"源端最低 {fv['min_v']:.6f} V − 负载要求下限 {required_min} V = {lower * 1000:+.3f} mV。"
                     " 源端最低已低于负载要求下限：源端误差超标，加宽 PCB 走线不能解决。"),
        })
    else:
        items.append({
            "id": "lower_margin", "status": UNDETERMINED,
            "value_v": lower, "value_mv": lower * 1000.0, "limit_kind": "device_rating",
            "evidence": "extrapolation_only",
            "note": (f"外推参考（未定、非已证实失败）：按 VFB 测试条件限值外推，源端最低 {fv['min_v']:.6f} V − "
                     f"负载要求下限 {required_min} V = {lower * 1000:+.3f} mV；当前输入范围 "
                     f"{vin['v_min']}–{vin['v_max']} V 完全不含 VFB 测试条件范围，保留数值与风险提示，"
                     "但不作为已证实 FAIL。源端误差超标不能靠加宽 PCB 走线解决。"),
        })
    if upper >= 0:
        items.append({
            "id": "upper_margin", "status": PASS,
            "value_v": upper, "value_mv": upper * 1000.0, "limit_kind": "device_rating",
            "note": (f"允许最高 {allowed_max} V − 源端最高 {fv['max_v']:.6f} V = {upper * 1000:+.3f} mV。"),
        })
    elif intersects:
        items.append({
            "id": "upper_margin", "status": FAIL,
            "value_v": upper, "value_mv": upper * 1000.0, "limit_kind": "device_rating",
            "evidence": "guaranteed_vfb_test_condition",
            "note": (f"允许最高 {allowed_max} V − 源端最高 {fv['max_v']:.6f} V = {upper * 1000:+.3f} mV。"
                     " 源端最高已超过负载允许最高值：源端误差超标，需收紧电阻公差、基准误差或调整分压比；"
                     "加宽走线不能解决。"),
        })
    else:
        items.append({
            "id": "upper_margin", "status": UNDETERMINED,
            "value_v": upper, "value_mv": upper * 1000.0, "limit_kind": "device_rating",
            "evidence": "extrapolation_only",
            "note": (f"外推参考（未定、非已证实失败）：允许最高 {allowed_max} V − 源端最高 {fv['max_v']:.6f} V = "
                     f"{upper * 1000:+.3f} mV；当前输入范围 {vin['v_min']}–{vin['v_max']} V 完全不含 VFB 测试条件范围，"
                     "保留数值与风险提示，但不作为已证实 FAIL。源端误差超标需收紧电阻公差、基准误差或调整分压比；"
                     "加宽走线不能解决。"),
        })
    if drop is not None:
        rem = budget["remaining_after_trace_v"]
        if rem >= 0:
            items.append({
                "id": "trace_budget", "status": PASS,
                "value_v": rem, "value_mv": rem * 1000.0, "limit_kind": "device_rating",
                "note": (f"下限预算 {lower * 1000:+.3f} mV − 实际走线压降 {drop * 1000:.3f} mV = "
                         f"{rem * 1000:+.3f} mV。"),
            })
        elif intersects:
            items.append({
                "id": "trace_budget", "status": FAIL,
                "value_v": rem, "value_mv": rem * 1000.0, "limit_kind": "device_rating",
                "evidence": "guaranteed_vfb_test_condition",
                "note": (f"下限预算 {lower * 1000:+.3f} mV − 实际走线压降 {drop * 1000:.3f} mV = "
                         f"{rem * 1000:+.3f} mV。 源端误差未超窗口，但走线预算不足以覆盖实际压降。"),
            })
        else:
            items.append({
                "id": "trace_budget", "status": UNDETERMINED,
                "value_v": rem, "value_mv": rem * 1000.0, "limit_kind": "device_rating",
                "evidence": "extrapolation_only",
                "note": (f"外推参考（未定、非已证实失败）：下限预算 {lower * 1000:+.3f} mV − 实际走线压降 "
                         f"{drop * 1000:.3f} mV = {rem * 1000:+.3f} mV；基于外推的 VFB 条件限值，"
                         "不作为已证实 FAIL。"),
            })
    else:
        items.append({
            "id": "trace_budget", "status": UNDETERMINED, "value_v": None, "value_mv": None,
            "participates_in_verdict": False,
            "note": "未提供实际走线压降，仅报告预算，不参与整体判定。",
        })
    participating = [it["status"] for it in items if it.get("participates_in_verdict", True)]
    status, mixed = _verdict(participating)
    risk_base = ""
    if risk["both_sides"]:
        risk_base = ("上限与下限两侧均超出：源端误差已超标，不能靠加宽 PCB 走线解决；"
                     "需收紧电阻公差、基准误差或重新选择分压比。")
    elif risk["source_lower_risk"]:
        risk_base = "下限侧超出：源端最低电压低于负载要求下限，属于源端误差问题，加宽走线不能解决。"
    elif risk["source_upper_risk"]:
        risk_base = "上限侧超出：源端最高电压高于负载允许最高值，属于源端误差问题，需调整分压比或公差。"
    elif trace_neg:
        risk_base = ("源端误差在负载窗口内，但下限预算不足以覆盖实际走线压降："
                     "需降低走线电阻（加宽/缩短/换层）或收紧源端误差。")
    if negative_present and extrapolated_only:
        risk_note = ("外推风险提示（输入范围完全不含 VFB 测试条件点；状态未定，不记作已证实失败）："
                     + risk_base + " 需向原厂确认该输入范围的 VFB 限值，或改用保证条件覆盖本输入的器件。")
    elif negative_present and intersects and not covered:
        risk_note = (risk_base + " 注：VFB 测试条件覆盖的 "
                     f"{cov_rng[0]}–{cov_rng[1]} V 点可独立证明不满足设计保证；"
                     "输入范围其余未覆盖部分仍为未定，需向原厂确认。")
    else:
        risk_note = risk_base
    base.update({
        "status": status,
        "mixed": mixed,
        "voltage": fv,
        "nominal_v": fv["nominal_v"], "min_v": fv["min_v"], "max_v": fv["max_v"],
        "range_v": [fv["min_v"], fv["max_v"]],
        "lower_margin_v": lower, "upper_margin_v": upper,
        "lower_margin_mv": lower * 1000.0, "upper_margin_mv": upper * 1000.0,
        "vfb_condition_covered": covered,
        "vfb_condition_evidence": {
            "guarantee_vin_range_v": [cov_rng[0], cov_rng[1]],
            "intersects_guarantee_range": bool(intersects),
            "extrapolated_only": extrapolated_only,
        },
        "per_load": per_load,
        "risk": risk,
        "risk_note": risk_note,
        "trace_budget": trace_budget,
        "items": items,
    })
    return base


def _check_inductor(ctx, chip):
    spec = ctx["spec"]
    ind = ctx["passives"]["inductor"]
    params = chip["parameters"]
    vout = spec["output"]["v_nominal"]
    missing = []
    if vout is None:
        missing.append("spec.output.v_nominal")
    if not ind:
        missing.append("passives.inductor")
    else:
        if ind.get("value_h") is None:
            missing.append("passives.inductor.value_h")
        elif ind.get("tolerance") is None:
            missing.append("passives.inductor.tolerance")
    base = {
        "assumptions": ("理想 CCM：恒定电感、忽略开关损耗与死区；D = VOUT/VIN；"
                        "ΔIL = VOUT*(VIN−VOUT)/(VIN*L*fSW)；IL_rms = sqrt(IOUT^2 + ΔIL^2/12)。"
                        "只用输入数值与数据手册限值计算，不调用 EDA/模型。"),
        "missing_data": missing,
    }
    if missing:
        base.update({
            "status": UNDETERMINED, "mixed": False, "cases": [], "inductor": None, "limits": None,
            "items": [{"id": "inductor_data", "status": UNDETERMINED,
                       "note": "缺少电感计算所需数据：" + "、".join(missing)}],
            "note": "缺少输出标称或电感值/公差，无法计算。",
        })
        return base
    fsw_p = params["fsw_hz"]
    sat = ind.get("saturation_current_a")
    tr_rating = ind.get("temp_rise_current_a")
    ilim_hs = params["ilimit_high_peak_a"]
    ilim_ls = params["ilimit_low_valley_a"]
    skip_p = params.get("pulse_skip_peak_threshold_a") or {}
    skip_typ = skip_p.get("typ")
    loads_by_id = {l["id"]: l for l in spec["loads"]}
    case_results = []
    for cs in ctx["cases"]:
        lds = [loads_by_id[x] for x in cs["loads"]]
        iout = sum(l["current_a"] for l in lds)
        if all(l["peak_current_a"] is not None for l in lds):
            peak_sum = sum(l["peak_current_a"] for l in lds)
            peak_note = "各负载峰值之和；峰值另列，不用于稳态 CCM 公式。"
        else:
            peak_sum = None
            peak_note = "未提供各负载峰值电流，仅列持续电流。"
        vin_rng = ([cs["vin_v"], cs["vin_v"]] if cs["vin_v"] is not None
                   else [spec["input"]["v_min"], spec["input"]["v_max"]])
        fsw_rng = ([cs["fsw_hz"], cs["fsw_hz"]] if cs["fsw_hz"] is not None
                   else [fsw_p["min"], fsw_p["max"]])
        case_out = {
            "case_id": cs["id"], "loads": list(cs["loads"]),
            "iout_a": iout, "sustained_current_a": iout,
            "peak_load_current_a": peak_sum, "peak_load_current_note": peak_note,
            "vin_range_v": vin_rng, "fsw_range_hz": fsw_rng, "vout_v": vout,
            "missing_data": [],
        }
        if iout == 0:
            case_out.update({
                "status": NOT_APPLICABLE, "items": [],
                "note": "零负载：按规范不套用满载 CCM 模型；不算 D、纹波、峰值、谷值、RMS，也不做限值对照。",
            })
            case_results.append(case_out)
            continue
        if vin_rng[0] <= vout:
            case_out.update({
                "status": NOT_APPLICABLE, "items": [],
                "note": (f"输入电压下限 {vin_rng[0]} V 不高于输出标称 {vout} V："
                         "Buck 理想 CCM 公式不适用（压差/100% 占空比区未建模）。"),
            })
            case_results.append(case_out)
            continue
        env = inductor_envelope(vin_rng[0], vin_rng[1], vout, ind["value_h"], ind["tolerance"],
                                fsw_rng[0], fsw_rng[1], iout)
        case_out.update(env)
        case_out.pop("applicable", None)
        case_out.pop("zero_load", None)
        case_out.pop("reason", None)
        case_out.pop("applicable_reason", None)
        case_out["vin_range_v"] = vin_rng
        case_out["fsw_range_hz"] = fsw_rng
        if not env.get("ccm_all_corners", False):
            mr = env["corners"]["max_ripple"]
            case_out.update({
                "status": NOT_APPLICABLE, "items": [],
                "ccm_note": (f"最大纹波角（VIN {mr['vin_v']} V, fSW {mr['fsw_hz'] / 1000.0:.3f} kHz, L {mr['inductance_h'] * 1e6:.3f} µH）"
                             f"谷值电流 {env['il_valley_min_a']:.6f} A ≤ 0：该角不满足 CCM（可能进入 DCM/脉冲跳跃）。"
                             "CCM 公式不适用于此工况，不做饱和/温升/限流达标判定（DCM 模型不在本轮范围）。"),
                "note": (f"不满足 CCM（最大纹波角谷值 {env['il_valley_min_a']:.6f} A ≤ 0），模型不适用；"
                         "数值仅用于说明边界，不用于限值判定。"),
            })
            case_results.append(case_out)
            continue
        items = []
        items.append({
            "id": "ccm_validity", "status": PASS,
            "note": (f"全包络（VIN {vin_rng[0]}–{vin_rng[1]} V × fSW {fsw_rng[0]/1000:.3f}–{fsw_rng[1]/1000:.3f} kHz × "
                     f"L {env['inductance_h']['min']*1e6:.3f}–{env['inductance_h']['max']*1e6:.3f} µH）"
                     f"最大纹波角谷值 {env['il_valley_min_a']:.6f} A > 0：满足 CCM 假设。"),
        })

        def limit_item(item_id, value, limit, src, pass_note, fail_note, missing_note):
            if limit is None:
                return {"id": item_id, "status": UNDETERMINED, "value_a": value, "limit_a": None,
                        "margin_a": None, "unit": "A", "source": src,
                        "note": missing_note, "missing_data": True}
            margin = limit - value
            ok = value < limit
            return {"id": item_id, "status": PASS if ok else FAIL,
                    "value_a": value, "limit_a": limit, "margin_a": margin, "unit": "A", "source": src,
                    "note": (pass_note if ok else fail_note)
                            + f" 余量 {margin:+.6f} A（判定要求：严格小于该限值，等于限值也算不满足）。"}

        items.append(limit_item(
            "inductor_saturation", env["il_peak_max_a"], sat,
            "电感厂家规格 passives.inductor.saturation_current_a",
            f"峰值最大 {env['il_peak_max_a']:.6f} A（最大纹波角）< 饱和电流 {sat} A。",
            f"峰值最大 {env['il_peak_max_a']:.6f} A（最大纹波角）达到或超过饱和电流额定 {sat} A："
            "电感可能饱和、峰值电流失控。",
            "未提供 passives.inductor.saturation_current_a：饱和电流未核对（不虚构额定值）。",
        ))
        items.append(limit_item(
            "inductor_temp_rise", env["il_rms_max_a"], tr_rating,
            "电感厂家规格 passives.inductor.temp_rise_current_a",
            f"RMS 最大 {env['il_rms_max_a']:.6f} A（最大纹波角）< 额定温升电流 {tr_rating} A。",
            f"RMS 最大 {env['il_rms_max_a']:.6f} A（最大纹波角）达到或超过额定温升电流 {tr_rating} A："
            "电感温升可能超规格。",
            "未提供 passives.inductor.temp_rise_current_a：额定温升电流未核对（不虚构额定值）。",
        ))
        items.append(limit_item(
            "chip_high_side_peak_limit", env["il_peak_max_a"], ilim_hs["min"],
            f"芯片手册 5.5 p.5 I(LIM_HS) MIN = {ilim_hs['min']} A（典型 {ilim_hs['typ']} A、最大 {ilim_hs['max']} A 不作保证）",
            f"峰值最大 {env['il_peak_max_a']:.6f} A < 高侧逐周期限流最小保证值 {ilim_hs['min']} A。",
            f"峰值最大 {env['il_peak_max_a']:.6f} A（最大纹波角）达到或超过高侧逐周期限流最小保证值 {ilim_hs['min']} A："
            "最差器件可能提前限流，无法保证输出该负载电流。",
            "芯片参数库缺少 I(LIM_HS) 最小值。",
        ))
        items.append(limit_item(
            "chip_low_side_valley_limit", env["il_valley_max_a"], ilim_ls["min"],
            f"芯片手册 5.5 p.5 I(LIM_LS) MIN = {ilim_ls['min']} A；6.3.11.2 p.12（谷值超低侧源出限流时高侧不导通）",
            f"谷值最高 {env['il_valley_max_a']:.6f} A（最小纹波角，不用最大纹波外推）< 低侧源出限流最小保证值 {ilim_ls['min']} A。",
            f"谷值最高 {env['il_valley_max_a']:.6f} A（最小纹波角，不用最大纹波外推）达到或超过低侧源出限流最小保证值 {ilim_ls['min']} A："
            "低侧限流可能触发（谷值超过低侧源出限流时高侧不导通）。",
            "芯片参数库缺少 I(LIM_LS) 最小值。",
        ))
        if skip_typ is not None:
            peak_min = env["il_peak_min_a"]
            concern = peak_min < skip_typ
            items.append({
                "id": "pulse_skip_advisory",
                "status": UNDETERMINED if concern else PASS,
                "value_a": peak_min, "typical_threshold_a": skip_typ,
                "note": (
                    (f"峰值最小 {peak_min:.6f} A < I(SKIP) 典型阈值 {skip_typ} A：轻载角可能进入脉冲跳跃，"
                     "CCM 模型在该角可能不成立；该阈值手册只给典型值且 Not production tested，不能作保证限值。"
                     if concern else
                     f"峰值最小 {peak_min:.6f} A ≥ I(SKIP) 典型阈值 {skip_typ} A：本包络内预计不进入脉冲跳跃"
                     "（典型阈值，非保证）。")
                ),
            })
        statuses = [it["status"] for it in items]
        cstatus, cmixed = _verdict(statuses)
        case_out["status"] = cstatus
        case_out["mixed"] = cmixed
        case_out["items"] = items
        case_out["missing_data"] = [it["id"] for it in items if it.get("missing_data")]
        case_results.append(case_out)

    missing_extra = []
    for c in case_results:
        for it in c.get("items", []):
            if it.get("missing_data"):
                if it["id"] == "inductor_saturation":
                    missing_extra.append("passives.inductor.saturation_current_a")
                elif it["id"] == "inductor_temp_rise":
                    missing_extra.append("passives.inductor.temp_rise_current_a")
    ind_status, ind_mixed = _verdict([c["status"] for c in case_results])
    ind_mixed = ind_mixed or any(c.get("mixed") for c in case_results)
    base.update({
        "missing_data": missing + _dedupe(missing_extra),
        "status": ind_status,
        "mixed": ind_mixed,
        "inductor": {
            "value_h": ind["value_h"], "tolerance": ind["tolerance"],
            "l_min_h": ind["value_h"] * (1.0 - ind["tolerance"]),
            "l_max_h": ind["value_h"] * (1.0 + ind["tolerance"]),
            "saturation_current_a": sat, "temp_rise_current_a": tr_rating, "part": ind.get("part"),
        },
        "limits": {
            "fsw_hz": {"min": fsw_p["min"], "typ": fsw_p["typ"], "max": fsw_p["max"], "unit": "Hz"},
            "ilimit_high_peak_a": {"min": ilim_hs["min"], "typ": ilim_hs["typ"], "max": ilim_hs["max"],
                                   "unit": "A", "used": "min（保证限值）"},
            "ilimit_low_valley_a": {"min": ilim_ls["min"], "typ": ilim_ls["typ"], "max": ilim_ls["max"],
                                    "unit": "A", "used": "min（保证限值）"},
            "pulse_skip_peak_threshold_a": ({"min": skip_p.get("min"), "typ": skip_p.get("typ"),
                                             "max": skip_p.get("max"), "unit": "A",
                                             "used": "typ（仅作轻载提示，不作保证判定）"}
                                            if skip_p else None),
        },
        "cases": case_results,
        "items": [],
        "temperature_and_transient": ("未覆盖：电感饱和/温升随温度降额、开关频率展频调制、"
                                     "负载瞬态响应（手册未给数值或本引擎不建模）。"),
    })
    return base


def _find_table_row(table, vout):
    rows = table.get("rows") if isinstance(table, dict) else None
    if not isinstance(rows, list):
        return None
    for r in rows:
        if not isinstance(r, dict):
            continue
        v = r.get("vout_v")
        if _is_number(v) and abs(float(v) - vout) <= 1e-9 + 1e-6 * abs(vout):
            return r
    return None


def _fmt_uf(farad):
    return f"{farad * 1e6:.6g} µF"


def _fmt_khz(hz):
    return f"{hz / 1000.0:.3f} kHz"


_CERAMIC_DIELECTRIC_TOKENS = (
    "ceramic", "mlcc", "x7r", "x5r", "x6s", "x6t", "x7s", "x7t",
    "x8r", "x8l", "c0g", "cog", "np0", "y5v", "z5u",
)
_OTHER_DIELECTRIC_TOKENS = (
    "electrolytic", "aluminum", "aluminium", "polymer", "tantalum",
    "film", "polyester", "polypropylene", "mkp", "mkt", "pet", "pp",
)


_UNKNOWN_DIELECTRIC_TOKENS = (
    "unknown", "unspecified", "unconfirmed", "undetermined", "ambiguous",
    "tbd", "missing", "pending", "none", "n/a",
)
_DIELECTRIC_NEGATION_WORDS = ("non", "not", "no", "without")
_DIELECTRIC_ARTICLES = ("a", "an", "the", "any", "is", "are", "be")


def _classify_dielectric(dielectric):
    """把电容介质归类为 'ceramic' / 'other' / None（未声明、未知、冲突或无法识别）。

    V0.2.2：按规范化后的完整词元匹配，不做子串命中——
      * 否定描述（non-ceramic / not ceramic / ceramic-free / without ceramic）不算陶瓷；
        明确否定陶瓷且无其他冲突时归为 "other"（非陶瓷），不得当作陶瓷正例。
      * 同时出现陶瓷与非陶瓷标注（如 X7R/electrolytic）视为冲突 → None（未定）。
      * unknown / unspecified / 无法识别词元 → None（未定）。
      * 否定非陶瓷描述（如 not electrolytic）无法推出陶瓷 → None。
    """
    if not isinstance(dielectric, str) or not dielectric.strip():
        return None
    raw = dielectric.strip().lower()
    if "?" in raw or "n/a" in raw:
        return None
    norm = re.sub(r"[^a-z0-9]+", " ", raw).strip()
    tokens = norm.split()
    if not tokens:
        return None
    # 连写否定/后缀：nonceramic → non ceramic；ceramicfree → ceramic free
    expanded = []
    for t in tokens:
        if t.startswith("non") and (t[3:] in _CERAMIC_DIELECTRIC_TOKENS
                                    or t[3:] in _OTHER_DIELECTRIC_TOKENS):
            expanded.extend(["non", t[3:]])
        elif t.endswith("free") and t[:-4] in _CERAMIC_DIELECTRIC_TOKENS:
            expanded.extend([t[:-4], "free"])
        else:
            expanded.append(t)
    tokens = expanded
    if any(t in _UNKNOWN_DIELECTRIC_TOKENS for t in tokens) or "not specified" in norm:
        return None
    ceramic_idx = [i for i, t in enumerate(tokens) if t in _CERAMIC_DIELECTRIC_TOKENS]
    other_idx = [i for i, t in enumerate(tokens) if t in _OTHER_DIELECTRIC_TOKENS]
    negated = set()
    for i, tok in enumerate(tokens):
        if tok in _DIELECTRIC_NEGATION_WORDS or tok == "free":
            j = i + 1
            if tok == "free" and j < len(tokens) and tokens[j] == "of":
                j += 1
            while j < len(tokens) and tokens[j] in _DIELECTRIC_ARTICLES:
                j += 1
            if j < len(tokens) and (tokens[j] in _CERAMIC_DIELECTRIC_TOKENS
                                    or tokens[j] in _OTHER_DIELECTRIC_TOKENS):
                negated.add(j)
            elif tok == "free" and i > 0 and tokens[i - 1] in _CERAMIC_DIELECTRIC_TOKENS:
                negated.add(i - 1)
        # "ceramic free"（无连字符）：free 紧跟在陶瓷词后
        if tok == "free" and i > 0 and tokens[i - 1] in _CERAMIC_DIELECTRIC_TOKENS:
            negated.add(i - 1)
    pos_cer = [i for i in ceramic_idx if i not in negated]
    neg_cer = [i for i in ceramic_idx if i in negated]
    pos_other = [i for i in other_idx if i not in negated]
    neg_other = [i for i in other_idx if i in negated]
    # 陶瓷与非陶瓷同时出现、否定与肯定陶瓷并存 → 冲突，未定
    if (pos_cer and pos_other) or (pos_cer and neg_cer):
        return None
    if neg_cer:
        # 明确“非陶瓷/不是陶瓷”：归为非陶瓷（若同时有 positive other 也仍是 other）
        return "other"
    if pos_cer:
        return "ceramic"
    if pos_other:
        return "other"
    if neg_other:
        return None
    return None


def _cap_brief(c):
    return {
        "index": c["index"], "part": c.get("part"),
        "capacitance_f": c["capacitance_f"], "tolerance": c.get("tolerance"),
        "voltage_rating_v": c["voltage_rating_v"], "count": c["count"],
        "effective_capacitance_f": c.get("effective_capacitance_f"),
        "esr_ohm": c.get("esr_ohm"), "ripple_current_rating_a": c.get("ripple_current_rating_a"),
        "dielectric": c.get("dielectric"),
        "dielectric_class": _classify_dielectric(c.get("dielectric")),
    }


def _input_max_voltage(ctx):
    """输入电容实际最大电压口径（手册 7.2.3.1 p.15：VINmax + ΔVIN/2）。

    返回 dict：
      basis = "user_peak"（已给实际峰值，不重复叠加纹波）
            / "vin_max_plus_half_delta"（给定直流 VINmax 与峰峰纹波）
            / "dc_screening_only"（纹波/峰值未知，仅直流初筛）
      screening_only: True 表示完整含纹波峰值未验证，不能判 PASS。
    """
    inp = ctx["spec"]["input"]
    vin_max = inp["v_max"]
    delta = inp.get("delta_vin_pp_v")
    user_peak = inp.get("vin_peak_v")
    if user_peak is not None:
        return {
            "basis": "user_peak", "screening_only": False,
            "vin_max_dc_v": vin_max, "delta_vin_pp_v": delta,
            "vin_peak_v": user_peak, "max_voltage_v": user_peak,
            "note": ("已提供 spec.input.vin_peak_v（实际输入峰值上界）：直接采用该峰值，"
                     "不重复叠加 ΔVIN/2。"),
        }
    if delta is not None:
        peak = vin_max + delta / 2.0
        return {
            "basis": "vin_max_plus_half_delta", "screening_only": False,
            "vin_max_dc_v": vin_max, "delta_vin_pp_v": delta,
            "vin_peak_v": None, "max_voltage_v": peak,
            "note": ("由直流 VINmax 与峰峰纹波按手册 7.2.3.1 p.15 取 "
                     "VINmax + ΔVIN/2 作为实际最大输入电压。"),
        }
    return {
        "basis": "dc_screening_only", "screening_only": True,
        "vin_max_dc_v": vin_max, "delta_vin_pp_v": None,
        "vin_peak_v": None, "max_voltage_v": vin_max,
        "note": ("未提供 spec.input.delta_vin_pp_v 或 spec.input.vin_peak_v："
                 "仅按直流 VINmax 初筛，完整含纹波峰值 VINmax + ΔVIN/2 未验证。"),
    }


def _feedback_output_bounds(ctx, chip):
    """输出电容耐压所用的源端最高电压上界（反馈分压与 VFB 保证限值）。

    只有输入范围覆盖 VFB 测试条件（guarantee_vin_range_v）且分压数据完整时，
    usable=True，才能把 max_v 当作可证实的源端最高电压；否则只能按标称电压初筛。
    输出电容位于本地输出端（源端）口径，不扣除负载走线压降。
    """
    spec = ctx["spec"]
    resistors = ctx["passives"]["resistors"]
    vfb = chip["parameters"]["vfb"]
    tc = vfb.get("test_conditions") or {}
    cov_rng = tc.get("applies_over_vin_range_v") or [None, None]
    rt = resistors.get("r_top")
    rb = resistors.get("r_bottom")
    missing = []
    if not rt or rt.get("value_ohm") is None:
        missing.append("passives.resistors.r_top.value_ohm")
    elif rt.get("tolerance") is None:
        missing.append("passives.resistors.r_top.tolerance")
    if not rb or rb.get("value_ohm") is None:
        missing.append("passives.resistors.r_bottom.value_ohm")
    elif rb.get("tolerance") is None:
        missing.append("passives.resistors.r_bottom.tolerance")
    vin = spec["input"]
    has_range = cov_rng[0] is not None and cov_rng[1] is not None
    covered = (has_range
               and vin["v_min"] >= cov_rng[0] - 1e-12 and vin["v_max"] <= cov_rng[1] + 1e-12)
    intersects = (has_range
                  and not (vin["v_max"] < cov_rng[0] - 1e-12 or vin["v_min"] > cov_rng[1] + 1e-12))
    out = {
        "usable": False, "max_v": None, "min_v": None, "nominal_v": None,
        "condition_covered": covered, "intersects_guarantee_range": intersects,
        "guarantee_vin_range_v": [cov_rng[0], cov_rng[1]],
        "point_max_v": None, "point_min_v": None,
        "missing_data": missing, "reason": None, "note": "",
    }
    if missing:
        out["reason"] = "缺少反馈分压电阻数据：" + "、".join(missing)
        out["note"] = "无完整反馈分压数据，无法计算可证实的源端最高电压上界。"
        return out
    fv = feedback_voltage(vfb["min"], vfb["typ"], vfb["max"],
                          rt["value_ohm"], rb["value_ohm"], rt["tolerance"], rb["tolerance"])
    out.update({"min_v": fv["min_v"], "nominal_v": fv["nominal_v"], "max_v": fv["max_v"]})
    if not covered:
        if intersects:
            out["point_max_v"] = fv["max_v"]
            out["point_min_v"] = fv["min_v"]
            out["reason"] = (f"输入范围 {vin['v_min']}–{vin['v_max']} V 包含但未完全覆盖 VFB 测试条件 "
                             f"{tc.get('text', 'VIN = 12V')} 的适用范围 {cov_rng[0]}–{cov_rng[1]} V："
                             f"{cov_rng[0]}–{cov_rng[1]} V 条件点可用最坏组合上界 {fv['max_v']:.6f} V 核对，"
                             "范围其余部分仅为外推、未定")
            out["note"] = out["reason"]
        else:
            out["reason"] = (f"输入范围 {vin['v_min']}–{vin['v_max']} V 完全不含 VFB 测试条件 "
                             f"{tc.get('text', 'VIN = 12V')} 的适用范围 {cov_rng[0]}–{cov_rng[1]} V："
                             "反馈限值仅为外推参考，不能当作可证实的源端最高电压")
            out["note"] = out["reason"]
        return out
    out["usable"] = True
    out["point_max_v"] = fv["max_v"]
    out["point_min_v"] = fv["min_v"]
    out["note"] = (f"输入范围覆盖 VFB 测试条件，采用反馈分压与 VFB 保证限值算出的源端最高电压上界 "
                   f"{fv['max_v']:.6f} V（输出电容位于本地输出端，不扣除负载走线压降）。")
    return out


def _check_capacitors(ctx, chip):
    spec = ctx["spec"]
    pas = ctx["passives"]
    recs = chip.get("application_recommendations") or {}
    vin_max = spec["input"]["v_max"]
    vout = spec["output"]["v_nominal"]
    in_caps = pas["input_capacitors"]
    out_caps = pas["output_capacitors"]
    items = []
    missing = []

    def cap_total(caps, key):
        return sum(float(c[key]) * int(c["count"]) for c in caps)

    # ---- 输入电容：耐压（直流 VINmax 与含纹波峰值分开）----
    cap_in_info = _input_max_voltage(ctx)
    if not in_caps:
        items.append({"id": "input_voltage_rating", "status": UNDETERMINED,
                      "limit_kind": "device_rating",
                      "note": "未提供输入电容 passives.input_capacitors。"})
        missing.append("passives.input_capacitors")
    else:
        min_rating = min(c["voltage_rating_v"] for c in in_caps)
        vin_max = cap_in_info["vin_max_dc_v"]
        if cap_in_info["screening_only"]:
            bad_dc = [c for c in in_caps if c["voltage_rating_v"] <= vin_max]
            if bad_dc:
                items.append({
                    "id": "input_voltage_rating", "status": FAIL,
                    "limit_kind": "device_rating",
                    "value_v": {"vin_max_dc": vin_max, "min_voltage_rating": min_rating,
                                "basis": cap_in_info["basis"]},
                    "unit": "V",
                    "note": (f"输入电容额定电压必须大于最大输入电压（7.2.3.1 p.15）：最小耐压 {min_rating} V "
                             f"≤ VINmax（直流上限）{vin_max} V（不满足的条目索引：{[c['index'] for c in bad_dc]}）；"
                             "直流上限已不满足，保留为已知欠压额定失败。"
                             f"另：{cap_in_info['note']}"),
                })
            else:
                items.append({
                    "id": "input_voltage_rating", "status": UNDETERMINED,
                    "limit_kind": "device_rating",
                    "value_v": {"vin_max_dc": vin_max, "min_voltage_rating": min_rating,
                                "dc_margin_v": min_rating - vin_max, "basis": cap_in_info["basis"]},
                    "unit": "V",
                    "note": (f"最小耐压 {min_rating} V > 直流 VINmax {vin_max} V，直流初筛通过；"
                             "但完整工作电压上界（含输入纹波峰值）未验证，不能判 PASS。"
                             f"{cap_in_info['note']} 请补充 spec.input.delta_vin_pp_v（峰峰纹波）"
                             "或 spec.input.vin_peak_v（实际峰值）。"),
                })
        else:
            limit_v = cap_in_info["max_voltage_v"]
            bad = [c for c in in_caps if c["voltage_rating_v"] <= limit_v]
            basis_txt = ("实际输入峰值 spec.input.vin_peak_v" if cap_in_info["basis"] == "user_peak"
                         else "VINmax + ΔVIN/2")
            basis_note = cap_in_info["note"]
            extra_detail = ""
            if cap_in_info["delta_vin_pp_v"] is not None and cap_in_info["basis"] == "vin_max_plus_half_delta":
                extra_detail = f" = {vin_max} V + {cap_in_info['delta_vin_pp_v'] / 2.0} V"
            if bad:
                items.append({
                    "id": "input_voltage_rating", "status": FAIL,
                    "limit_kind": "device_rating",
                    "value_v": {"working_upper_v": limit_v, "vin_max_dc": vin_max,
                                "min_voltage_rating": min_rating, "basis": cap_in_info["basis"],
                                "margin_v": min_rating - limit_v},
                    "unit": "V",
                    "note": (f"输入电容额定电压必须大于实际最大输入电压（7.2.3.1 p.15）：最小耐压 {min_rating} V "
                             f"≤ 工作电压上界 {limit_v} V（{basis_txt}{extra_detail}）；"
                             f"不满足的条目索引：{[c['index'] for c in bad]}。{basis_note}"),
                })
            else:
                items.append({
                    "id": "input_voltage_rating", "status": PASS,
                    "limit_kind": "device_rating",
                    "value_v": {"working_upper_v": limit_v, "vin_max_dc": vin_max,
                                "min_voltage_rating": min_rating, "basis": cap_in_info["basis"],
                                "margin_v": min_rating - limit_v},
                    "unit": "V",
                    "note": (f"最小耐压 {min_rating} V > 工作电压上界 {limit_v} V（{basis_txt}{extra_detail}）；"
                             f"手册 7.2.3.1 (p.15) 要求电容额定电压必须大于最大输入电压。{basis_note}"),
                })

    # ---- 输入电容：陶瓷去耦原厂建议（严格大于 10 µF；区分陶瓷与其他介质）----
    rec_in = recs.get("input_decoupling") if isinstance(recs, dict) else None
    min_f = rec_in.get("ceramic_min_farad") if isinstance(rec_in, dict) else None
    if not in_caps:
        items.append({"id": "input_effective_capacitance", "status": UNDETERMINED,
                      "limit_kind": "reference_recommendation",
                      "note": "未提供输入电容 passives.input_capacitors。"})
    elif not _is_number(min_f) or float(min_f) <= 0:
        items.append({"id": "input_effective_capacitance", "status": UNDETERMINED,
                      "limit_kind": "reference_recommendation",
                      "note": "芯片参数库缺少 application_recommendations.input_decoupling.ceramic_min_farad。"})
        missing.append("chip.application_recommendations.input_decoupling.ceramic_min_farad")
    else:
        min_f = float(min_f)
        comparator = rec_in.get("comparator")
        if comparator not in ("gt", "ge"):
            comparator = "gt"
        strict = comparator == "gt"
        req_cer = rec_in.get("requires_ceramic")
        requires_ceramic = True if req_cer is None else bool(req_cer)
        cmp_txt = ">" if strict else "≥"

        def meets(val):
            return val > min_f if strict else val >= min_f

        def dcls(c):
            return _classify_dielectric(c.get("dielectric"))

        ceramic = [c for c in in_caps if dcls(c) == "ceramic"]
        other = [c for c in in_caps if dcls(c) == "other"]
        unknown = [c for c in in_caps if dcls(c) is None]

        def nom(cs):
            return cap_total(cs, "capacitance_f")

        def eff(cs):
            if any(c.get("effective_capacitance_f") is None for c in cs):
                return None
            return cap_total(cs, "effective_capacitance_f")

        total_nom = nom(in_caps)
        total_eff = eff(in_caps)
        ceramic_nom = nom(ceramic)
        ceramic_eff = eff(ceramic)
        other_nom = nom(other)
        unknown_nom = nom(unknown)
        ceramic_missing = [c for c in ceramic if c.get("effective_capacitance_f") is None]
        missing_eff_all = [c for c in in_caps if c.get("effective_capacitance_f") is None]
        for c in missing_eff_all:
            pf = f"passives.input_capacitors[{c['index']}].effective_capacitance_f"
            if pf not in missing:
                missing.append(pf)
        dielectric_brief = {
            "ceramic_indices": [c["index"] for c in ceramic],
            "other_dielectric_indices": [c["index"] for c in other],
            "unknown_dielectric_indices": [c["index"] for c in unknown],
            "ceramic_nominal_total_f": ceramic_nom,
            "other_nominal_total_f": other_nom,
            "unknown_nominal_total_f": unknown_nom,
            "ceramic_effective_total_f": ceramic_eff if ceramic else None,
        }
        value_f = total_eff if total_eff is not None else total_nom
        common = {
            "limit_kind": "reference_recommendation",
            "recommendation": {
                "section": rec_in.get("section"), "page": rec_in.get("page"),
                "statement": rec_in.get("statement"), "ceramic_min_farad": min_f,
                "comparator": comparator, "requires_ceramic": requires_ceramic,
                "category": "reference_recommendation",
            },
            "nominal_total_f": total_nom, "limit_f": min_f,
            "value_f": value_f, "effective_total_f": total_eff,
            "dielectric_breakdown": dielectric_brief,
            "unit": "F",
        }
        unknown_txt = ""
        if unknown:
            unknown_txt = ("；介质未确认的电容索引："
                           + str([c["index"] for c in unknown])
                           + "（未声明 dielectric 或无法识别，不能确认属于陶瓷去耦）")
        if requires_ceramic:
            if ceramic and not ceramic_missing and ceramic_eff is not None and meets(ceramic_eff):
                items.append({
                    "id": "input_effective_capacitance", "status": PASS,
                    "note": (f"已确认陶瓷介质的有效容量合计 {_fmt_uf(ceramic_eff)} {cmp_txt} "
                             f"原厂陶瓷去耦建议 {_fmt_uf(min_f)}（7.2.3.1 p.15）；有效值取输入数据，"
                             "本引擎不外推直流偏压/温度/老化折减。"), **common,
                })
            elif (not meets(total_nom)) or (not unknown and not meets(ceramic_nom)):
                if not meets(total_nom):
                    detail = (f"标称合计 {_fmt_uf(total_nom)} 未超过原厂陶瓷去耦建议 {cmp_txt} {_fmt_uf(min_f)}"
                              "（7.2.3.1 p.15）；即使全部按陶瓷计，以有效容量计只会更低"
                              "（直流偏压/温度/老化折减后）。")
                else:
                    detail = (f"已确认陶瓷介质的标称合计 {_fmt_uf(ceramic_nom)} 未超过原厂陶瓷去耦建议 "
                              f"{cmp_txt} {_fmt_uf(min_f)}（7.2.3.1 p.15）；以有效容量计只会更低。")
                items.append({
                    "id": "input_effective_capacitance", "status": FAIL,
                    "note": (detail
                             + (f" 其他非陶瓷介质标称合计 {_fmt_uf(other_nom)} 不计入陶瓷去耦建议。" if other else "")
                             + unknown_txt
                             + " 该项属于原厂参考建议不满足（reference_recommendation），"
                               "不等同于器件额定超限或电路失效。"),
                    **common,
                })
            elif not unknown and not ceramic_missing:
                items.append({
                    "id": "input_effective_capacitance", "status": FAIL,
                    "note": (f"已确认陶瓷介质的有效容量合计 {_fmt_uf(ceramic_eff)} 未满足原厂陶瓷去耦建议 "
                             f"{cmp_txt} {_fmt_uf(min_f)}（7.2.3.1 p.15）"
                             + (f"；其他非陶瓷介质标称合计 {_fmt_uf(other_nom)} 不等同于陶瓷去耦、不计入该建议"
                                if other else "")
                             + "。该项属于原厂参考建议不满足（reference_recommendation），"
                               "不等同于器件额定超限或电路失效。"),
                    **common,
                })
            else:
                reasons = []
                if unknown:
                    reasons.append("存在介质未确认的输入电容（索引 "
                                   + str([c["index"] for c in unknown])
                                   + "），不能确认达到陶瓷去耦建议")
                if ceramic_missing:
                    reasons.append("已确认陶瓷电容缺少工作电压下有效容量（索引 "
                                   + str([c["index"] for c in ceramic_missing])
                                   + "），按规范不虚构降额比例")
                if not reasons:
                    reasons.append("陶瓷去耦有效容量未确认")
                for c in unknown:
                    pf = f"passives.input_capacitors[{c['index']}].dielectric"
                    if pf not in missing:
                        missing.append(pf)
                items.append({
                    "id": "input_effective_capacitance", "status": UNDETERMINED,
                    "note": (f"标称合计 {_fmt_uf(total_nom)}（原厂陶瓷去耦建议 {cmp_txt} {_fmt_uf(min_f)}，"
                             "7.2.3.1 p.15）；" + "；".join(reasons) + "。该项未定，不按达标处理。"),
                    "missing_data": [f"passives.input_capacitors[{c['index']}].dielectric"
                                     for c in unknown]
                                    + [f"passives.input_capacitors[{c['index']}].effective_capacitance_f"
                                       for c in ceramic_missing],
                    **common,
                })
        else:
            if total_eff is not None and meets(total_eff):
                items.append({
                    "id": "input_effective_capacitance", "status": PASS,
                    "note": (f"有效容量合计 {_fmt_uf(total_eff)} {cmp_txt} 原厂建议 {_fmt_uf(min_f)}"
                             "（7.2.3.1 p.15；有效值取输入数据，本引擎不外推）。"), **common,
                })
            elif not meets(total_nom):
                items.append({
                    "id": "input_effective_capacitance", "status": FAIL,
                    "note": (f"标称合计 {_fmt_uf(total_nom)} 已低于原厂建议 {_fmt_uf(min_f)}"
                             "（7.2.3.1 p.15）；折减后有效容量只会更低。该项属于原厂参考建议不满足，"
                             "不等同于器件额定超限或电路失效。"), **common,
                })
            elif total_eff is None:
                items.append({
                    "id": "input_effective_capacitance", "status": UNDETERMINED,
                    "note": (f"标称合计 {_fmt_uf(total_nom)} 不低，但缺工作电压下有效容量；"
                             "按规范不虚构降额比例，该项未定。"), **common,
                })
            else:
                items.append({
                    "id": "input_effective_capacitance", "status": FAIL,
                    "note": (f"有效容量合计 {_fmt_uf(total_eff)} 未满足原厂建议 {_fmt_uf(min_f)}"
                             "（7.2.3.1 p.15）；该项属于原厂参考建议不满足，"
                             "不等同于器件额定超限或电路失效。"), **common,
                })

    # ---- 输出电容 ----
    if not out_caps:
        items.append({"id": "output_voltage_rating", "status": UNDETERMINED,
                      "note": "未提供输出电容 passives.output_capacitors。"})
        items.append({"id": "output_recommended_capacitance", "status": UNDETERMINED,
                      "note": "未提供输出电容 passives.output_capacitors。"})
        if not out_caps:
            missing.append("passives.output_capacitors")
    else:
        if vout is None:
            items.append({"id": "output_voltage_rating", "status": UNDETERMINED,
                          "note": "缺少 spec.output.v_nominal，无法确定输出电容工作电压。"})
            items.append({"id": "output_recommended_capacitance", "status": UNDETERMINED,
                          "note": "缺少 spec.output.v_nominal，无法查手册 Table 7-2 的推荐输出电容。"})
            missing.append("spec.output.v_nominal")
        else:
            fb_bounds = _feedback_output_bounds(ctx, chip)
            min_rating = min(c["voltage_rating_v"] for c in out_caps)
            if fb_bounds["usable"]:
                working = fb_bounds["max_v"]
                bad = [c for c in out_caps if c["voltage_rating_v"] <= working]
                if bad:
                    items.append({
                        "id": "output_voltage_rating", "status": FAIL,
                        "limit_kind": "device_rating",
                        "value_v": {"working_upper_v": working, "vout_nominal": vout,
                                    "min_voltage_rating": min_rating, "margin_v": min_rating - working,
                                    "basis": "feedback_source_max",
                                    "feedback_min_v": fb_bounds["min_v"],
                                    "feedback_max_v": fb_bounds["max_v"]},
                        "unit": "V",
                        "note": (f"输出电容在本地输出端：采用可证实的源端最高电压上界 {working:.6f} V"
                                 "（输入范围覆盖 VFB 测试条件；反馈分压与 VFB 保证限值算得，不扣除负载走线压降）；"
                                 f"最小耐压 {min_rating} V ≤ {working:.6f} V，额定不足（不满足的条目索引："
                                 f"{[c['index'] for c in bad]}）。"),
                    })
                else:
                    items.append({
                        "id": "output_voltage_rating", "status": PASS,
                        "limit_kind": "device_rating",
                        "value_v": {"working_upper_v": working, "vout_nominal": vout,
                                    "min_voltage_rating": min_rating, "margin_v": min_rating - working,
                                    "basis": "feedback_source_max",
                                    "feedback_min_v": fb_bounds["min_v"],
                                    "feedback_max_v": fb_bounds["max_v"]},
                        "unit": "V",
                        "note": (f"最小耐压 {min_rating} V > 可证实的源端最高电压上界 {working:.6f} V"
                                 "（输入范围覆盖 VFB 测试条件；输出电容在本地输出端，不扣除负载走线压降）。"),
                    })
            elif fb_bounds.get("intersects_guarantee_range") and fb_bounds.get("point_max_v") is not None:
                # 输入范围部分覆盖：包含 VFB 测试条件点（12 V）但不完全覆盖。
                point_v = fb_bounds["point_max_v"]
                point_vin = fb_bounds["guarantee_vin_range_v"]
                bad_point = [c for c in out_caps if c["voltage_rating_v"] <= point_v]
                if bad_point:
                    items.append({
                        "id": "output_voltage_rating", "status": FAIL,
                        "limit_kind": "device_rating",
                        "value_v": {"working_upper_at_guarantee_point_v": point_v,
                                    "guarantee_vin_v": point_vin,
                                    "vout_nominal": vout,
                                    "min_voltage_rating": min_rating,
                                    "margin_v": min_rating - point_v,
                                    "basis": "vfb_test_condition_point",
                                    "feedback_min_v": fb_bounds["min_v"],
                                    "feedback_max_v": fb_bounds["max_v"]},
                        "unit": "V",
                        "note": (f"输入范围 {spec['input']['v_min']}–{spec['input']['v_max']} V 包含 "
                                 f"VFB 测试条件点 {point_vin[0]} V（5.5 节 p.5）：按该点最坏组合（VFB 上限与"
                                 f"分压公差）算得源端上界 {point_v:.6f} V（本地稳压输出节点，不扣除负载走线"
                                 f"压降）；最小耐压 {min_rating} V ≤ {point_v:.6f} V，确定不足"
                                 f"（不满足的条目索引：{[c['index'] for c in bad_point]}）。"
                                 "这是 12 V 条件点的最坏组合风险，不代表实物必然出现此电压；"
                                 "输入范围其余部分未覆盖、仍未定，不能当作全范围保证。"),
                    })
                    items.append({
                        "id": "output_voltage_rating_coverage", "status": UNDETERMINED,
                        "limit_kind": "device_rating",
                        "value_v": {"input_range_v": [spec["input"]["v_min"], spec["input"]["v_max"]],
                                    "guarantee_vin_range_v": point_vin,
                                    "point_checked_vin_v": point_vin[0],
                                    "basis": "partial_vfb_condition_coverage"},
                        "unit": "V",
                        "note": (f"输入范围 {spec['input']['v_min']}–{spec['input']['v_max']} V 仅部分覆盖 "
                                 f"VFB 测试条件 {point_vin[0]}–{point_vin[1]} V：仅 {point_vin[0]} V 条件点可作"
                                 "保证证据；范围其余部分的源端最高电压未证实，按未定处理。"),
                    })
                else:
                    items.append({
                        "id": "output_voltage_rating", "status": UNDETERMINED,
                        "limit_kind": "device_rating",
                        "value_v": {"working_upper_at_guarantee_point_v": point_v,
                                    "guarantee_vin_v": point_vin,
                                    "vout_nominal": vout,
                                    "min_voltage_rating": min_rating,
                                    "screened_margin_at_point_v": min_rating - point_v,
                                    "basis": "partial_vfb_condition_coverage",
                                    "feedback_min_v": fb_bounds["min_v"],
                                    "feedback_max_v": fb_bounds["max_v"]},
                        "unit": "V",
                        "note": (f"输入范围 {spec['input']['v_min']}–{spec['input']['v_max']} V 包含 12 V "
                                 f"VFB 测试条件点：该点最坏组合源端上界为 {point_v:.6f} V（本地稳压输出节点，"
                                 f"不扣走线压降），最小耐压 {min_rating} V > {point_v:.6f} V；"
                                 "但输入范围其余部分未覆盖、源端最高电压未证实，"
                                 "不能把局部条件点通过当作全范围保证，因此不能判 PASS。"
                                 f"原因：{fb_bounds['reason']}。"),
                    })
            else:
                for m in fb_bounds.get("missing_data") or []:
                    if m not in missing:
                        missing.append(m)
                bad = [c for c in out_caps if c["voltage_rating_v"] <= vout]
                if bad:
                    items.append({
                        "id": "output_voltage_rating", "status": FAIL,
                        "limit_kind": "device_rating",
                        "value_v": {"vout_nominal": vout, "min_voltage_rating": min_rating,
                                    "basis": "nominal_screening",
                                    "margin_v": min_rating - vout},
                        "unit": "V",
                        "note": (f"输出电容耐压 {min_rating} V ≤ 输出电压标称 {vout} V：仅按标称初筛即已确定不足"
                                 f"（不满足的条目索引：{[c['index'] for c in bad]}）；源端实际最高不低于标称，"
                                 "保留为已知耐压不足 FAIL。"
                                 f" 实际最高电压仍未证实：{fb_bounds['reason']}。"),
                    })
                else:
                    items.append({
                        "id": "output_voltage_rating", "status": UNDETERMINED,
                        "limit_kind": "device_rating",
                        "value_v": {"vout_nominal": vout, "min_voltage_rating": min_rating,
                                    "basis": ("extrapolation_reference"
                                              if (not fb_bounds.get("intersects_guarantee_range")
                                                  and not fb_bounds.get("missing_data"))
                                              else "nominal_screening"),
                                    "screened_margin_v": min_rating - vout},
                        "unit": "V",
                        "note": (f"仅按标称输出电压 {vout} V 初筛：最小耐压 {min_rating} V > {vout} V；"
                                 "但源端实际最高电压未证实，不能把负载允许上限当作器件实际最高电压，"
                                 "因此不能判 PASS。"
                                 + ("输入范围完全不含 VFB 测试条件点，12 V 点限值仅作参考外推，不记作已知失败。"
                                    if not fb_bounds.get("intersects_guarantee_range") else "")
                                 + f"原因：{fb_bounds['reason']}。提供完整分压数据且输入范围覆盖 VFB 测试条件后，"
                                 "可按可证实的源端最高电压核对。"),
                    })
            table = recs.get("output_table") if isinstance(recs, dict) else None
            row = _find_table_row(table, vout)
            if row is None:
                items.append({"id": "output_recommended_capacitance", "status": UNDETERMINED,
                              "note": (f"手册 Table 7-2 (p.18) 未列出 {vout} V 输出的推荐 COUT（仅覆盖 "
                                       "1.8/2.5/3.3/5/12 V），不推定该值。")})
                missing.append("chip.application_recommendations.output_table(匹配 vout)")
            else:
                required = float(row["cout_f"])
                nominal_total = cap_total(out_caps, "capacitance_f")
                unknown_eff = [c for c in out_caps if c.get("effective_capacitance_f") is None]
                common = {
                    "limit_kind": "reference_recommendation",
                    "screening": {
                        "strategy": "effective_capacitance_vs_table_7_2",
                        "category": "reference_recommendation",
                        "note": ("按有效容量对照 Table 7-2 推荐起点只作为项目筛查策略；"
                                 "不满足推荐起点不等同于器件额定超限，也不能据此直接声称电路失效；"
                                 "完整设计需按 7.2.3.5.2 Eq 11–13 与实测确认。"),
                    },
                    "recommendation": {
                        "section": table.get("section") if isinstance(table, dict) else None,
                        "page": table.get("page") if isinstance(table, dict) else None,
                        "conditions": table.get("conditions") if isinstance(table, dict) else None,
                        "category": (table.get("category") if isinstance(table, dict) else None)
                                    or "reference_recommendation",
                        "table_vout_v": row.get("vout_v"), "table_cout_f": required,
                    },
                    "nominal_total_f": nominal_total, "unit": "F",
                }
                if unknown_eff:
                    for c in unknown_eff:
                        missing.append(f"passives.output_capacitors[{c['index']}].effective_capacitance_f")
                    if nominal_total < required:
                        items.append({"id": "output_recommended_capacitance", "status": FAIL,
                                      "value_f": nominal_total, "limit_f": required,
                                      "note": (f"标称合计 {_fmt_uf(nominal_total)} 已低于手册 Table 7-2 对 "
                                               f"{row['vout_v']} V 输出的推荐 COUT {_fmt_uf(required)}（p.18）；"
                                               "以有效容量计只会更低。该项为参考建议不满足（项目筛查策略），"
                                               "不等同于器件额定超限或电路失效。"), **common})
                    else:
                        items.append({"id": "output_recommended_capacitance", "status": UNDETERMINED,
                                      "value_f": nominal_total, "limit_f": required, "effective_total_f": None,
                                      "note": (f"标称合计 {_fmt_uf(nominal_total)} ≥ 手册 Table 7-2 对 "
                                               f"{row['vout_v']} V 输出的推荐 COUT {_fmt_uf(required)}"
                                               "（p.18，典型推荐起点），但缺工作电压下有效容量（手册 7.2.3.5.2 p.17 "
                                               "要求另行考虑 aging、temperature、DC bias 额外降额）；"
                                               "不虚构降额比例，该项未定。"), **common,
                                      "missing_data": [f"passives.output_capacitors[{c['index']}].effective_capacitance_f"
                                                       for c in unknown_eff]})
                else:
                    eff_total = cap_total(out_caps, "effective_capacitance_f")
                    ok = eff_total >= required
                    items.append({"id": "output_recommended_capacitance", "status": PASS if ok else FAIL,
                                  "value_f": eff_total, "limit_f": required, "effective_total_f": eff_total,
                                  "note": ((f"有效容量合计 {_fmt_uf(eff_total)} ≥ 手册 Table 7-2 对 {row['vout_v']} V 输出的"
                                            f"推荐 COUT {_fmt_uf(required)}（p.18，典型推荐起点，项目筛查策略；"
                                            "有效值取输入数据，本引擎不外推 aging/温度/DC bias）。")
                                           if ok else
                                           (f"有效容量合计 {_fmt_uf(eff_total)} < 手册 Table 7-2 对 {row['vout_v']} V 输出的"
                                            f"推荐 COUT {_fmt_uf(required)}（p.18，典型推荐起点，项目筛查策略）；"
                                            "该项为参考建议不满足，不等同于器件额定超限，"
                                            "也不能据此直接声称电路失效；请按 Eq 11–13 与实测确认。")), **common})

    status, mixed = _verdict([it["status"] for it in items])
    return {
        "status": status,
        "mixed": mixed,
        "items": items,
        "input_capacitors": [_cap_brief(c) for c in in_caps],
        "output_capacitors": [_cap_brief(c) for c in out_caps],
        "missing_data": missing,
        "input_max_voltage_basis": {
            "basis": cap_in_info["basis"],
            "screening_only": cap_in_info["screening_only"],
            "max_voltage_v": cap_in_info["max_voltage_v"],
            "vin_max_dc_v": cap_in_info["vin_max_dc_v"],
            "delta_vin_pp_v": cap_in_info["delta_vin_pp_v"],
            "note": cap_in_info["note"],
        },
        "not_checked": [
            "BOOT–SW 0.1 µF 陶瓷自举电容（手册 7.2.3.2 p.15 要求，本引擎只核对输入/输出电容）",
            "输入纹波电压 ΔVIN 的求解（Eq 4）与输入电容 RMS 纹波电流（Eq 5）；仅采用输入的 ΔVIN/峰值或直流初筛",
            "输出纹波/ESR 限值（Eq 11–13）与环路稳定性、交越频率（Eq 14）、前馈电容（Eq 16）",
        ],
        "no_promise": "本项只核对给定数据与数据手册推荐范围/条件，不承诺环路稳定性、EMI、瞬态或实物性能。",
    }


# ---------------------------------------------------------------------------
# 汇总结论
# ---------------------------------------------------------------------------
def _overall(statuses):
    """返回 (整体状态, 退出码, mixed)。与 V0.1.1 report.py 同口径：FAIL 与未定项混合 → UNDETERMINED、退出 2、mixed=True。"""
    fails = [s for s in statuses if s == FAIL]
    und = [s for s in statuses if s in (UNDETERMINED, NOT_APPLICABLE)]
    if not fails and not und:
        return PASS, 0, False
    if fails and not und:
        return FAIL, 1, False
    if not fails:
        return UNDETERMINED, 2, False
    return UNDETERMINED, 2, True


def _failure_label(node):
    label = node.get("id")
    if node.get("case_id") is not None:
        label = f"{label}[{node['case_id']}]" if label else str(node["case_id"])
    return label


def _collect_failures(node, path="checks"):
    out = []
    if isinstance(node, dict):
        if node.get("status") == FAIL:
            label = _failure_label(node)
            out.append(f"{path}:{label}" if label and str(label) not in path else path)
        for k, v in node.items():
            if isinstance(v, (dict, list)):
                out.extend(_collect_failures(v, f"{path}.{k}"))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, (dict, list)):
                out.extend(_collect_failures(v, f"{path}[{i}]"))
    return out


def _collect_failures_by_kind(node, kind, path="checks"):
    """按 limit_kind 收集 FAIL 路径（例如区分参考建议不满足与器件额定超限）。"""
    out = []
    if isinstance(node, dict):
        if node.get("status") == FAIL and node.get("limit_kind") == kind:
            label = _failure_label(node)
            out.append(f"{path}:{label}" if label and str(label) not in path else path)
        for k, v in node.items():
            if isinstance(v, (dict, list)):
                out.extend(_collect_failures_by_kind(v, kind, f"{path}.{k}"))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, (dict, list)):
                out.extend(_collect_failures_by_kind(v, kind, f"{path}[{i}]"))
    return out


def _leaf_verdict_statuses(checks, requested):
    """汇总参与结论的最底层必需项状态（同组 FAIL+未定不会被折叠丢失；可选/未请求项不计入）。"""
    out = [it["status"] for it in checks["operating_conditions"]["items"]
           if it.get("participates_in_verdict", True)]
    for cname in requested:
        chk = checks[cname]
        if cname == "feedback":
            out += [it["status"] for it in chk["items"] if it.get("participates_in_verdict", True)]
        elif cname == "inductor":
            if chk.get("cases"):
                for c in chk["cases"]:
                    if c["status"] == NOT_APPLICABLE or not c.get("items"):
                        out.append(c["status"])
                    else:
                        out += [it["status"] for it in c["items"]]
            else:
                out += [it["status"] for it in chk.get("items", [])]
        elif cname == "capacitors":
            out += [it["status"] for it in chk["items"] if it.get("participates_in_verdict", True)]
        else:
            out.append(chk["status"])
    return out


def _dedupe(seq):
    seen = set()
    out = []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


NOT_COVERED_ENGINE = [
    "开关频率展频调制的具体参数手册未给出数值；纹波/电流计算不含展频效应。",
    "环路稳定性、负载瞬态响应、输出纹波目标（Eq 11–14）与 EMI：不计算、不承诺。",
    "温度与老化降额：只使用输入数据中给出的有效值，不外推。",
    "额定连续输出电流核对只覆盖持续负载电流是否超额定（≤ 额定值），不覆盖温升、散热或热设计；热性能需另行设计并实测验证。",
    "输入节点峰值只按显式 spec.input.vin_peak_v 或 VINmax + ΔVIN/2 核对绝对最大额定输入电压；未提供峰值时不推测瞬态/振铃尖峰。",
    "实物性能（效率、热、EMI、瞬态）需实测，不以本计算代替。",
    "BOOT–SW 0.1 µF 自举电容、输入纹波 ΔVIN 求解与输入电容 RMS 纹波电流未核对/未计算。",
]


def analyze(design, base_dir=None):
    """对设计输入字典执行所请求的计算与核验，返回机器可读结果字典（不抛输入错误以外的异常）。"""
    ctx = _validate_design(design, base_dir)
    chip = ctx["chip"]
    params = chip["parameters"]
    spec = ctx["spec"]
    loads_by_id = {l["id"]: l for l in spec["loads"]}
    checks = {}
    checks["operating_conditions"] = _check_operating(ctx)
    if "feedback" in ctx["checks"]:
        checks["feedback"] = _check_feedback(ctx, chip)
    if "inductor" in ctx["checks"]:
        checks["inductor"] = _check_inductor(ctx, chip)
    if "capacitors" in ctx["checks"]:
        checks["capacitors"] = _check_capacitors(ctx, chip)
    verdict_statuses = _leaf_verdict_statuses(checks, ctx["checks"])
    overall, rc, mixed = _overall(verdict_statuses)
    failures = _dedupe(_collect_failures(checks))
    recommendation_failures = _dedupe(_collect_failures_by_kind(checks, "reference_recommendation"))
    missing_data = []
    for cname in ["operating_conditions"] + list(ctx["checks"]):
        for m in checks[cname].get("missing_data") or []:
            missing_data.append({"check": cname, "field": m})
    notes = []
    if not ctx["sources"]:
        notes.append("输入未提供 sources（来源记录）；芯片参数来源见 chip.document 与各检查项 source 字段。")
    notes.append("摘要/展示数值可舍入；本 JSON 中所有数值为未舍入的 IEEE-754 双精度结果。")
    notes.append("本引擎只做解析计算与数据手册限值核对，不运行 EDA、模型或实物测量；"
                 "不承诺环路稳定性、EMI、热性能或实物性能。")
    if ctx["checks_defaulted"]:
        notes.append("spec.checks 未指定：默认运行 feedback / inductor / capacitors 全部检查。")

    cases_summary = []
    for c in ctx["cases"]:
        lds = [loads_by_id[x] for x in c["loads"]]
        peak = sum(l["peak_current_a"] for l in lds) if all(l["peak_current_a"] is not None for l in lds) else None
        cases_summary.append({
            "id": c["id"], "loads": list(c["loads"]),
            "vin_v": c["vin_v"], "fsw_hz": c["fsw_hz"],
            "vin_range_v": ([c["vin_v"], c["vin_v"]] if c["vin_v"] is not None
                            else [spec["input"]["v_min"], spec["input"]["v_max"]]),
            "fsw_range_hz": ([c["fsw_hz"], c["fsw_hz"]] if c["fsw_hz"] is not None
                             else [params["fsw_hz"]["min"], params["fsw_hz"]["max"]]),
            "sustained_current_a": sum(l["current_a"] for l in lds),
            "peak_current_a": peak,
            "loads_detail": [{"id": l["id"], "current_a": l["current_a"],
                              "peak_current_a": l["peak_current_a"],
                              "v_min": l["v_min"], "v_max": l["v_max"]} for l in lds],
        })

    result = {
        "schema": SCHEMA_RESULT,
        "engine": ENGINE_NAME,
        "engine_version": ENGINE_VERSION,
        "status": overall,
        "exit_code": rc,
        "mixed": mixed,
        "known_fail": bool(failures),
        "known_failures": failures,
        "recommendation_failures": recommendation_failures,
        "unit_system": "SI (V, A, ohm, F, H, Hz)；数值未舍入",
        "design": {"schema": SCHEMA_DESIGN, "meta": ctx["design_meta"]},
        "chip": {
            "model": chip.get("model"), "manufacturer": chip.get("manufacturer"),
            "document": chip.get("document"), "library_path": chip.get("_resolved_path"),
        },
        "scope": {
            "requested_checks": list(ctx["checks"]),
            "checks_defaulted": ctx["checks_defaulted"],
            "note": "只对 requested_checks 内的检查项做达标判定；未请求项不计算、不参与结论（operating_conditions 始终核对）。",
        },
        "inputs": {
            "spec": {
                "input": {"v_min": spec["input"]["v_min"], "v_max": spec["input"]["v_max"],
                          "delta_vin_pp_v": spec["input"]["delta_vin_pp_v"],
                          "vin_peak_v": spec["input"]["vin_peak_v"]},
                "output": {"v_nominal": spec["output"]["v_nominal"]},
                "trace": {"drop_v": spec["trace"]["drop_v"], "note": spec["trace"].get("note")},
                "loads": [{"id": l["id"], "current_a": l["current_a"], "peak_current_a": l["peak_current_a"],
                           "v_min": l["v_min"], "v_max": l["v_max"]} for l in spec["loads"]],
            },
        },
        "cases": cases_summary,
        "checks": checks,
        "missing_data": missing_data,
        "not_covered": NOT_COVERED_ENGINE + list(chip.get("not_covered_by_datasheet") or []),
        "notes": notes,
        "sources": ctx["sources"],
    }
    return result


def analyze_file(path):
    """读取设计 JSON 文件并执行 analyze（芯片库相对路径按设计文件所在目录解析）。"""
    design = load_json_file(path, "design")
    return analyze(design, base_dir=os.path.dirname(os.path.abspath(path)))


# ---------------------------------------------------------------------------
# 可读摘要
# ---------------------------------------------------------------------------
def format_summary(result):
    """把 analyze() 的结果格式化为中文可读摘要（展示值舍入；判定以未舍入值为准）。"""
    if result.get("status") == ERROR:
        lines = ["VoltReach Buck 计算与核验：输入错误（ERROR，退出码 2）"]
        for e in result.get("errors", []):
            lines.append(f"ERROR [{e['code']}] {e['field']}：{e['reason']}")
            if e.get("hint"):
                lines.append(f"建议：{e['hint']}")
        return "\n".join(lines)
    L = []
    chip = result["chip"]
    doc = chip.get("document") or {}
    L.append(f"VoltReach Buck 计算与核验 · {chip.get('model')}"
             f"（{doc.get('doc_number')}，{doc.get('revision')}）")
    meta = (result.get("design") or {}).get("meta") or {}
    name = meta.get("name") or "（未命名）"
    scope = result["scope"]
    L.append(f"设计：{name}    请求检查：{', '.join(scope['requested_checks'])}"
             + ("（未指定，默认全部）" if scope.get("checks_defaulted") else ""))
    L.append("单位：SI（V, A, ohm, F, H, Hz）；摘要展示值已舍入，机器 JSON 保留未舍入值")
    spec = result["inputs"]["spec"]
    inp = spec["input"]
    vout = spec["output"].get("v_nominal")
    L.append(f"输入：VIN {inp['v_min']}–{inp['v_max']} V → VOUT 标称 {vout if vout is not None else '未提供'} V")
    L.append("")

    # ---- 源端工况 ----
    op = result["checks"]["operating_conditions"]
    L.append(f"[源端工况] {op['status']}" + ("（混合：含未定项，已知 FAIL 保留）" if op.get("mixed") else ""))
    for it in op["items"]:
        label = it["id"] + (f"[{it['case_id']}]" if it.get("case_id") else "")
        L.append(f"  {label}：{it['status']} — {it['note']}")
    L.append("")

    # ---- 负载工况 ----
    L.append("[负载工况] 持续电流汇总（峰值另列）")
    for cs in result["cases"]:
        peak_txt = f"峰值 {cs['peak_current_a']:.6f} A" if cs["peak_current_a"] is not None else "峰值 未提供"
        pins = []
        if cs.get("vin_v") is not None:
            pins.append(f"固定 VIN {cs['vin_v']} V")
        if cs.get("fsw_hz") is not None:
            pins.append(f"固定 fSW {cs['fsw_hz'] / 1000.0:.3f} kHz")
        pin_txt = ("（" + "，".join(pins) + "）") if pins else ""
        L.append(f"  {cs['id']}：负载 {'+'.join(cs['loads'])} → 持续 {cs['sustained_current_a']:.6f} A；{peak_txt}{pin_txt}")
    L.append("")

    checks = result["checks"]

    # ---- 反馈分压 ----
    if "feedback" in checks:
        fb = checks["feedback"]
        L.append(f"[反馈分压] {fb['status']}")
        L.append(f"  模型：{fb['formula']}")
        if fb.get("missing_data"):
            L.append("  缺失数据：" + "、".join(fb["missing_data"]))
            L.append("  " + fb.get("note", ""))
        elif fb.get("nominal_v") is not None:
            v = fb["voltage"]
            r, rb = v["r_top_ohm"], v["r_bottom_ohm"]
            L.append(f"  分压：R_top {r['nominal'] / 1000:.3f} kΩ ±{r['tolerance'] * 100:.3f}%；"
                     f"R_bottom {rb['nominal'] / 1000:.3f} kΩ ±{rb['tolerance'] * 100:.3f}%")
            L.append(f"  VFB {v['vfb_v']['min']:.3f}/{v['vfb_v']['typ']:.3f}/{v['vfb_v']['max']:.3f} V"
                     f"（min/typ/max；5.5 节 p.{fb['vfb']['source']['page']}，测试条件 {fb['vfb']['test_conditions'].get('text', 'VIN = 12V')}）")
            L.append(f"  VOUT 标称 {fb['nominal_v']:.6f} V（VFB 典型值 × 分压比）；"
                     f"仅基准与分压误差的极限 {fb['min_v']:.6f} ~ {fb['max_v']:.6f} V")
            w = fb["required_window_v"]
            L.append(f"  负载窗口 {w['min']:.6f} ~ {w['max']:.6f} V → 下限余量 {fb['lower_margin_mv']:+.3f} mV；"
                     f"上限余量 {fb['upper_margin_mv']:+.3f} mV")
            tb = fb["trace_budget"]
            if tb["actual_trace_drop_v"] is not None:
                L.append(f"  走线预算：下限侧预算 {tb['lower_budget_mv']:+.3f} mV；实际走线压降 "
                         f"{tb['actual_trace_drop_v'] * 1000:.3f} mV → 剩余 {tb['remaining_after_trace_mv']:+.3f} mV"
                         f"（{tb['status']}）；上限侧不扣走线压降")
            else:
                L.append(f"  走线预算：下限侧预算 {tb['lower_budget_mv']:+.3f} mV（未提供实际走线压降，仅报告预算，"
                         "不比较实际损耗）；上限侧不扣走线压降")
            if not fb["vfb_condition_covered"]:
                extra = ""
                if (fb.get("vfb_condition_evidence") or {}).get("extrapolated_only"):
                    extra = "；输入范围完全不含测试条件点，负余量仅为外推风险提示，不记作已证实失败"
                L.append(f"  ⚠ VFB 条件：限值测试条件为 {fb['vfb']['test_conditions'].get('text', 'VIN = 12V')}，"
                         f"当前输入范围 {fb['input_range_v']['min']}–{fb['input_range_v']['max']} V 未覆盖 → "
                         f"上述极限仅为参考外推，不作全范围保证{extra}")
            if fb.get("risk_note"):
                L.append("  ⚠ " + fb["risk_note"])
        L.append("")

    # ---- 电感与电流 ----
    if "inductor" in checks:
        ind = checks["inductor"]
        L.append(f"[电感与电流] {ind['status']}")
        if ind.get("missing_data"):
            L.append("  缺失数据：" + "、".join(ind["missing_data"]))
        if ind.get("inductor"):
            ip = ind["inductor"]
            sat = ip["saturation_current_a"]
            tr_ = ip["temp_rise_current_a"]
            L.append(f"  电感：L {ip['value_h'] * 1e6:.6f} µH ±{ip['tolerance'] * 100:.3f}%"
                     f"（{ip['l_min_h'] * 1e6:.3f}–{ip['l_max_h'] * 1e6:.3f} µH）；"
                     f"饱和电流 {sat if sat is not None else '未提供'} A；"
                     f"额定温升电流 {tr_ if tr_ is not None else '未提供'} A；VOUT {vout} V")
            lim = ind["limits"]
            L.append(f"  芯片范围：fSW {lim['fsw_hz']['min'] / 1000:.1f}–{lim['fsw_hz']['max'] / 1000:.1f} kHz；"
                     f"I(LIM_HS) min {lim['ilimit_high_peak_a']['min']} A；I(LIM_LS) min {lim['ilimit_low_valley_a']['min']} A；"
                     f"I(SKIP) typ {lim['pulse_skip_peak_threshold_a']['typ'] if lim.get('pulse_skip_peak_threshold_a') else '—'} A")
            L.append(f"  假设：{ind['assumptions']}")
            for c in ind["cases"]:
                hdr = (f"  工况 {c['case_id']}（持续 {c['iout_a']:.6f} A；VIN {c['vin_range_v'][0]}–{c['vin_range_v'][1]} V；"
                       f"fSW {c['fsw_range_hz'][0] / 1000:.1f}–{c['fsw_range_hz'][1] / 1000:.1f} kHz）：{c['status']}")
                L.append(hdr)
                if c.get("corners"):
                    mr, mn = c["corners"]["max_ripple"], c["corners"]["min_ripple"]
                    L.append(f"    D {c['duty']['min']:.6f}–{c['duty']['max']:.6f}；"
                             f"ΔIL {c['delta_il_min_a']:.6f}–{c['delta_il_max_a']:.6f} A")
                    L.append(f"    最大纹波角（VIN {mr['vin_v']} V, fSW {mr['fsw_hz'] / 1000.0:.3f} kHz, L {mr['inductance_h'] * 1e6:.3f} µH）："
                             f"峰值最大 {c['il_peak_max_a']:.6f} A、谷值最低 {c['il_valley_min_a']:.6f} A")
                    L.append(f"    最小纹波角（VIN {mn['vin_v']} V, fSW {mn['fsw_hz'] / 1000.0:.3f} kHz, L {mn['inductance_h'] * 1e6:.3f} µH）："
                             f"峰值最小 {c['il_peak_min_a']:.6f} A、谷值最高 {c['il_valley_max_a']:.6f} A；RMS 最大 {c['il_rms_max_a']:.6f} A")
                if c["status"] == NOT_APPLICABLE:
                    L.append("    → " + c.get("note", ""))
                for it in c.get("items", []):
                    L.append(f"    - {it['id']}：{it['status']} — {it.get('note', '')}")
        L.append("")

    # ---- 电容 ----
    if "capacitors" in checks:
        cap = checks["capacitors"]
        L.append(f"[输入/输出电容] {cap['status']}" + ("（混合：含未定项，已知 FAIL 保留）" if cap.get("mixed") else ""))

        def _cap_txt(c):
            diel = f"，介质 {c['dielectric']}" if c.get("dielectric") else "，介质未确认"
            eff_txt = (f"{c['effective_capacitance_f'] * 1e6:.3f} µF"
                       if c["effective_capacitance_f"] is not None else "未提供")
            return (f"[{c['index']}] {c['capacitance_f'] * 1e6:.3f} µF/{c['voltage_rating_v']:.1f} V ×{c['count']}"
                    f"（有效容量 {eff_txt}{diel}）")

        if cap["input_capacitors"]:
            L.append("  输入电容：" + "；".join(_cap_txt(c) for c in cap["input_capacitors"]))
        else:
            L.append("  输入电容：未提供")
        if cap["output_capacitors"]:
            L.append("  输出电容：" + "；".join(_cap_txt(c) for c in cap["output_capacitors"]))
        else:
            L.append("  输出电容：未提供")
        for it in cap["items"]:
            L.append(f"  - {it['id']}：{it['status']} — {it['note']}")
        L.append("")

    # ---- 缺失 / 未覆盖 / 结论 ----
    if result.get("missing_data"):
        L.append("[缺失数据]")
        for m in result["missing_data"]:
            L.append(f"  {m['check']}: {m['field']}")
        L.append("")
    L.append("[未覆盖] 展频调制、环路稳定性/EMI/瞬态、温度与老化降额、实物性能等（完整清单见机器 JSON not_covered）。")
    L.append("")
    st = result["status"]
    rc = result["exit_code"]
    if result.get("mixed"):
        L.append(f"[结论] 混合结果：存在已知 FAIL（{'; '.join(result['known_failures'])}），同时存在未定/不适用项 → "
                 f"整体 {st}（退出码 {rc}）；已知 FAIL 明细已保留，不因未定项丢失。")
    elif st == FAIL:
        L.append(f"[结论] FAIL（退出码 {rc}）；已知 FAIL：{'; '.join(result['known_failures'])}")
    elif st == PASS:
        L.append(f"[结论] PASS（退出码 {rc}）：请求范围内全部达标。")
    else:
        L.append(f"[结论] UNDETERMINED（退出码 {rc}）：请求范围内存在证据不足或模型不适用项，不作达标结论。")
    if result.get("recommendation_failures"):
        L.append("  参考建议不满足项（limit_kind=reference_recommendation；不等同于器件额定超限，"
                 "亦不能据此直接声称电路失效）：" + "; ".join(result["recommendation_failures"]))
    return "\n".join(L)


def format_point_summary(res):
    L = [f"[CCM 单点] VIN {res['vin_v']} V → VOUT {res['vout_v']} V；L {res['inductance_h'] * 1e6:.6f} µH；"
         f"fSW {res['fsw_hz'] / 1000:.6f} kHz；IOUT {res['iout_a']:.6f} A"]
    if res.get("duty") is not None:
        L.append(f"  D = {res['duty']:.6f}；ΔIL = {res['delta_il_a']:.6f} A；"
                 f"峰值 = {res['il_peak_a']:.6f} A；谷值 = {res['il_valley_a']:.6f} A；RMS = {res['il_rms_a']:.6f} A")
    if res["applicable"]:
        L.append("  适用性：适用（谷值 > 0，处于 CCM）。仅公式计算，不做任何限值判定。")
    else:
        L.append(f"  适用性：不适用 — {res['applicability_note']}")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------
def _write_json(path, obj):
    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        return True
    except (OSError, ValueError) as exc:
        print(f"ERROR [{E_FILE}] --json：输出文件写入失败：{exc}", file=sys.stderr)
        return False


def _parse_cli_float(name, text):
    try:
        v = float(text)
    except (TypeError, ValueError):
        raise BuckInputError.one(E_ARG, name, f"参数值不是数值：{text!r}", f"示例：{name} 12")
    if not math.isfinite(v):
        raise BuckInputError.one(E_NONFINITE, name, f"数值必须是有限数，实际 {text!r}", "改为有限数值。")
    return v


def _run_point(args, json_out, quiet):
    needed = ("--vin", "--vout", "--l", "--fs", "--iout")
    vals = {}
    i = 0
    while i < len(args):
        a = args[i]
        if a in needed:
            if i + 1 >= len(args):
                raise BuckInputError.one(E_ARG, a, "参数后面缺少取值", f"示例：{a} 10")
            vals[a] = _parse_cli_float(a, args[i + 1])
            i += 2
        else:
            raise BuckInputError.one(E_ARG, "argv", f"未知参数：{a}",
                                     "单点模式用法：--point --vin 16 --vout 5 --l 8e-6 --fs 290e3 --iout 2 [--json OUT.json]")
    miss = [k for k in needed if k not in vals]
    if miss:
        raise BuckInputError.one(E_ARG, "argv", f"单点模式缺少参数：{' '.join(miss)}",
                                 "需要 --vin --vout --l --fs --iout 五个参数（SI 单位）。")
    try:
        res = ccm_point(vals["--vin"], vals["--vout"], vals["--l"], vals["--fs"], vals["--iout"])
    except BuckInputError as exc:
        raise BuckInputError(exc.errors)
    payload = {
        "schema": SCHEMA_POINT, "engine": ENGINE_NAME, "engine_version": ENGINE_VERSION,
        "unit_system": "SI (V, A, ohm, F, H, Hz)；数值未舍入",
        "applicable": res["applicable"], "exit_code": 0 if res["applicable"] else 2,
        "result": res,
        "note": "该模式只按理想 CCM 公式计算给定单点，不读取参数库、不做任何限值判定。",
    }
    if json_out and not _write_json(json_out, payload):
        return 2
    if not quiet:
        print(format_point_summary(res))
    return payload["exit_code"]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    if argv[0] in ("-h", "--help"):
        print(USAGE)
        return 0
    point_mode = False
    if argv[0] == "--point":
        point_mode = True
        argv = argv[1:]
    json_out = None
    quiet = False
    rest = []
    i = 0
    try:
        while i < len(argv):
            a = argv[i]
            if a == "--json":
                if i + 1 >= len(argv):
                    raise BuckInputError.one(E_ARG, "--json", "参数后面缺少输出文件路径", "示例：--json out.json")
                json_out = argv[i + 1]
                i += 2
            elif a == "--quiet":
                quiet = True
                i += 1
            elif a.startswith("--") and not point_mode:
                raise BuckInputError.one(E_ARG, "argv", f"未知参数：{a}",
                                         "可用：DESIGN.json [--json OUT.json] [--quiet]；单点：--point --vin ...")
            else:
                rest.append(a)
                i += 1
        if point_mode:
            return _run_point(rest, json_out, quiet)
        if len(rest) != 1:
            raise BuckInputError.one(E_ARG, "argv",
                                     "需要且只接受一个设计 JSON 文件路径" if rest else "缺少设计 JSON 文件路径",
                                     "用法：python verify/buck.py DESIGN.json [--json OUT.json] [--quiet]")
        design_path = rest[0]
        try:
            result = analyze_file(design_path)
        except BuckInputError:
            raise
        if json_out and not _write_json(json_out, result):
            return 2
        if not quiet:
            print(format_summary(result))
        return result["exit_code"]
    except BuckInputError as exc:
        for line in exc.lines():
            print(line, file=sys.stderr)
        if json_out:
            _write_json(json_out, {
                "schema": SCHEMA_RESULT, "engine": ENGINE_NAME, "engine_version": ENGINE_VERSION,
                "status": ERROR, "exit_code": 2, "errors": exc.errors,
            })
        return 2


if __name__ == "__main__":
    sys.exit(main())
