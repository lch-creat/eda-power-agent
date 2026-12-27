#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.3 首版受控拓扑、A4 布局、连线规格与确定性几何检查。

数据驱动原则
------------
* 受控拓扑写在本模块：器件位号、引脚功能（按 TI TPS54302 手册 Table 4-1 / 21 号开工单第二节）、
  网络分组、无极性两端器件集合、库器件映射与占位属性。**不读取、不内嵌任何验收网表文件**
  （21-原理图独立验收网表.json 仅供独立验收端使用，本生成器从不打开它）。
* 引脚坐标不假设：plan 里给出「按库符号几何 + 旋转/镜像变换」算出的期望坐标，供离线几何检查；
  真正写入 EDA 时由 sch_gen 的 JS 通过 ``sch_SourcePin.getGeometry`` 回读实际坐标，
  实际与期望不一致即中止，并按实际坐标端点连线。
* 版面由确定性几何算法生成与核查：器件体包围盒不得重叠、导线不得穿过器件体、
  不同网络不得共线重叠或端点落在对方导线中部、每个网络按端点图连成单一连通分量。
  这些检查不需要截图或视觉模型；PNG 只用于最终美观度人工复核与比赛展示。
"""
from __future__ import annotations

import copy
import json
import math

SCHEMA_PLAN = "voltreach.sch.plan.v1"
TOPOLOGY_ID = "tps54302-ddc-enfloat-dual-load-v1"
SYSTEM_LIBRARY_UUID = "0819f05c4eef4c71ace90d822a990e87"

# ---------------------------------------------------------------------------
# 受控拓扑（首版接线约定，来源：TI TPS54302 手册 Table 4-1 p.3 + 21 号开工单第二节）
# ---------------------------------------------------------------------------
CHIP_PIN_FUNCTIONS = {"1": "GND", "2": "SW", "3": "VIN", "4": "FB", "5": "EN", "6": "BOOT"}

EXPECTED_NETS = {
    "VIN": ["J1.1", "C1.1", "U1.3"],
    "GND": ["J1.2", "C1.2", "U1.1", "R2.2", "C3.2", "C4.2", "J2.2", "J3.2"],
    "SW": ["U1.2", "C2.2", "L1.1"],
    "BOOT": ["C2.1", "U1.6"],
    "FB": ["R1.2", "R2.1", "U1.4"],
    "VOUT": ["L1.2", "C3.1", "C4.1", "R1.1", "J2.1", "J3.1"],
}
INTENTIONAL_OPEN = ["U1.5"]           # EN 悬空使能（手册允许），原理图保留 No-Connect 标记与文字说明
NONPOLAR_DESIG = ["C1", "C2", "C3", "C4", "L1", "R1", "R2"]   # 无极性两端器件：比较器允许同器件两端互换
DESIGNATORS = ["U1", "J1", "C1", "C2", "C3", "C4", "L1", "R1", "R2", "J2", "J3"]
NET_NAMES = ["VIN", "GND", "SW", "BOOT", "FB", "VOUT"]

#: 系统库器件档案（由本机 EDA LIB_Device.get / LIB_Symbol.getGeometry / LIB_Footprint.getGeometry 实测取得）
DEVICE_CATALOG = {
    "TPS54302DDCR": {
        "kind": "ic", "real_part": True,
        "device_name": "TPS54302DDCR", "device_uuid": "09d09adf261f49f397dcf1784d04fb9a",
        "symbol_name": "TPS54302DDCR_C311983", "symbol_uuid": "96aea168472a4efa825dc33250aae7b8",
        "footprint_name": "SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL", "footprint_uuid": "3c60dc918974420eb4105dc403eb98d3",
        "lcsc": "C311983", "manufacturer": "TI(德州仪器)", "manufacturer_part": "TPS54302DDCR",
        "supplier_footprint": "TSOT-23-6",
        "datasheet": "https://www.ti.com/cn/lit/ds/symlink/tps54302.pdf",
        "base_pins": {"1": ("GND", -50, 10), "2": ("SW", -50, 0), "3": ("VIN", -50, -10),
                      "4": ("FB", 50, -10), "5": ("EN", 50, 0), "6": ("BOOT", 50, 10)},
        "body_bbox": (-40.0, -20.0, 40.0, 20.0),
        "pads": {"1": (-37.4, -45.24), "2": (0.0, -45.24), "3": (37.4, -45.24),
                 "4": (37.4, 45.24), "5": (0.0, 45.24), "6": (-37.4, 45.24)},
    },
    "A2541WV-2P": {
        "kind": "header", "real_part": True,
        "device_name": "A2541WV-2P", "device_uuid": "446b2bf01d2440f190317e10e1da2b3b",
        "symbol_name": "A2541WV-2P_C3202445", "symbol_uuid": "81c275ffeed3416f81194fd89d7f5bb3",
        "footprint_name": "HDR-TH_2P-P2.54-V-M", "footprint_uuid": "dab68a6adbcd41feaaacbb580297e3ac",
        "lcsc": "C3202445", "manufacturer": "CJT(长江连接器)", "manufacturer_part": "A2541WV-2P",
        "supplier_footprint": "插件,P=2.54mm",
        "datasheet": "https://item.szlcsc.com/datasheet/A2541WV-2P/3764222.html",
        "base_pins": {"1": ("1", -20, 5), "2": ("2", -20, -5)},
        "body_bbox": (-10.0, -15.0, 10.0, 15.0),
        "pads": {"1": (-50.0, 0.0), "2": (50.0, 0.0)},
    },
    "贴片电阻ChipResistors": {
        "kind": "resistor_placeholder", "real_part": False,
        "device_name": "贴片电阻ChipResistors", "device_uuid": "631d7ed0c3024699be8538378f8927ab",
        "symbol_name": "贴片电阻CHIPRESISTORS", "symbol_uuid": "36b54ca42a524dfa9e2c2044c17b4376",
        "footprint_name": "R0603", "footprint_uuid": "50b4943912284dab97752312e589e9e2",
        "lcsc": None, "manufacturer": None, "manufacturer_part": None,
        "base_pins": {"1": ("1", -20, 0), "2": ("2", 20, 0)},
        "body_bbox": (-10.0, -5.0, 10.0, 5.0),
    },
    "0603贴片电容-D22040700184": {
        "kind": "capacitor_placeholder", "real_part": False,
        "device_name": "0603贴片电容-D22040700184", "device_uuid": "ffda9548c8be48a086a273a975055f90",
        "symbol_name": "0603贴片电容-D22040700184", "symbol_uuid": "4e03acc5872a456da325dcc1a369bd37",
        "footprint_name": "C0603", "footprint_uuid": "76d6c29a47804db487f8a92b2621751b",
        "lcsc": None, "manufacturer": None, "manufacturer_part": None,
        "base_pins": {"1": ("1", 20, 0), "2": ("2", -20, 0)},
        "body_bbox": (-10.5, -8.5, 10.5, 8.5),
    },
    "贴片电感": {
        "kind": "inductor_placeholder", "real_part": False,
        "device_name": "贴片电感", "device_uuid": "13366a3d663c4dfc8af93c7586ebc73d",
        "symbol_name": "贴片电感", "symbol_uuid": "ebe59094d17e48619416471f3b5f6c47",
        "footprint_name": "IND-SMD_L12.5-W12.5-LS13.7", "footprint_uuid": "4a3628d3dcdd4ea98a18c172df5cf37f",
        "lcsc": None, "manufacturer": None, "manufacturer_part": None,
        "base_pins": {"1": ("1", -20, 0), "2": ("2", 20, 0)},
        "body_bbox": (-17.0, -5.0, 17.0, 1.0),
    },
}

#: 位号 -> (库器件键, 器件类别, 取值/型号显示串, 角色说明)
COMPONENT_TABLE = {
    "U1": ("TPS54302DDCR", "ic", "TPS54302DDCR", "主控 IC（TPS54302 DDC，6 脚）"),
    "J1": ("A2541WV-2P", "header", "A2541WV-2P", "输入接口（1=VIN，2=GND）"),
    "C1": ("0603贴片电容-D22040700184", "capacitor", "22µF 35V X7R", "输入去耦电容（数学输入，参数待选型）"),
    "C2": ("0603贴片电容-D22040700184", "capacitor", "0.1µF 50V X7R", "BOOT-SW 自举电容（数学输入，参数待选型）"),
    "C3": ("0603贴片电容-D22040700184", "capacitor", "47µF 25V X7R", "输出电容 1（数学输入，参数待选型）"),
    "C4": ("0603贴片电容-D22040700184", "capacitor", "47µF 25V X7R", "输出电容 2（数学输入，参数待选型）"),
    "L1": ("贴片电感", "inductor", "15µH ±20%", "输出功率电感（数学输入，参数待选型）"),
    "R1": ("贴片电阻ChipResistors", "resistor", "73.9kΩ ±0.1%", "反馈分压上臂（数学输入，参数待选型）"),
    "R2": ("贴片电阻ChipResistors", "resistor", "10kΩ ±0.1%", "反馈分压下臂（数学输入，参数待选型）"),
    "J2": ("A2541WV-2P", "header", "A2541WV-2P", "输出负载接口 A（1=VOUT，2=GND）"),
    "J3": ("A2541WV-2P", "header", "A2541WV-2P", "输出负载接口 B（1=VOUT，2=GND）"),
}

#: A4 横向图页布局（坐标单位 10 mil，y 轴向上；图框内可用区约 x 45..1130, y 205..800）
PLACEMENT = {
    # designator: (x, y, rotation, mirror)
    "J1": (95, 565, 0, True),       # 输入接口在左，引脚朝右：1 上(VIN) 2 下(GND)；左移并与地线留距
    "C1": (370, 550, 90, False),    # 垂直：引脚 1 上(VIN) 2 下(GND)
    "U1": (600, 430, 0, False),     # 居中：左 1/2/3，右 4/5/6
    "C2": (715, 490, 270, False),   # 垂直：引脚 1 下(BOOT) 2 上(SW)；标注在右侧不被导线穿过
    "L1": (750, 540, 0, False),     # 水平：引脚 1 左(SW) 2 右(VOUT)
    "C3": (880, 520, 90, False),    # 垂直：引脚 1 上(VOUT) 2 下(GND)；与 R1/R2 值文本留距
    "C4": (960, 520, 90, False),    # 垂直：引脚 1 上(VOUT) 2 下(GND)；与 C3 值文本拉开
    "R1": (790, 350, 270, False),   # 垂直：引脚 1 上(VOUT) 2 下(FB)
    "R2": (790, 280, 270, False),   # 垂直：引脚 1 上(FB) 2 下(GND)
    "J2": (1095, 535, 0, False),    # 输出接口 A 在右上，引脚朝左：1 上(VOUT) 2 下(GND)
    "J3": (1095, 440, 0, False),    # 输出接口 B 在右下，引脚朝左：1 上(VOUT) 2 下(GND)
}


def _pin(des, num):
    return {"pin": [des, str(num)]}


def _pt(x, y):
    return {"pt": [x, y]}


#: 导线规格：每段为轴上直线段，端点要么是器件引脚（按实际回读坐标解析），要么是拐点/分叉点。
#: 所有 T 形分叉点都拆成共享端点，避免依赖「端点落在导线中段」的隐式连接。
WIRE_SPECS = [
    # ---- VIN：J1.1 -> C1.1 -> 折向右下到 U1.3 ----
    {"net": "VIN", "a": _pin("J1", 1), "b": _pin("C1", 1)},
    {"net": "VIN", "a": _pin("C1", 1), "b": _pt(440, 570)},
    {"net": "VIN", "a": _pt(440, 570), "b": _pt(440, 420)},
    {"net": "VIN", "a": _pt(440, 420), "b": _pin("U1", 3)},
    # ---- GND：J1.2/C1.2/U1.1 汇入底部地线 y=215，再向右到 C3/C4/R2 与 J2/J3 ----
    {"net": "GND", "a": _pin("J1", 2), "b": _pt(165, 560)},
    {"net": "GND", "a": _pt(165, 560), "b": _pt(165, 215)},
    {"net": "GND", "a": _pt(165, 215), "b": _pt(370, 215)},
    {"net": "GND", "a": _pin("C1", 2), "b": _pt(370, 215)},
    {"net": "GND", "a": _pt(370, 215), "b": _pt(500, 215)},
    {"net": "GND", "a": _pt(500, 215), "b": _pt(500, 440)},
    {"net": "GND", "a": _pt(500, 440), "b": _pin("U1", 1)},
    {"net": "GND", "a": _pt(500, 215), "b": _pt(790, 215)},
    {"net": "GND", "a": _pin("R2", 2), "b": _pt(790, 215)},
    {"net": "GND", "a": _pt(790, 215), "b": _pt(880, 215)},
    {"net": "GND", "a": _pin("C3", 2), "b": _pt(880, 215)},
    {"net": "GND", "a": _pt(880, 215), "b": _pt(960, 215)},
    {"net": "GND", "a": _pin("C4", 2), "b": _pt(960, 215)},
    {"net": "GND", "a": _pt(960, 215), "b": _pt(1060, 215)},
    {"net": "GND", "a": _pt(1060, 215), "b": _pt(1060, 435)},
    {"net": "GND", "a": _pt(1060, 435), "b": _pin("J3", 2)},
    {"net": "GND", "a": _pt(1060, 435), "b": _pt(1060, 530)},
    {"net": "GND", "a": _pt(1060, 530), "b": _pin("J2", 2)},
    # ---- SW：U1.2 左出折上 y=540 主路径直连 L1.1；C2.2 在 (690,540) 分叉经短折线接 C2 上脚 ----
    {"net": "SW", "a": _pin("U1", 2), "b": _pt(520, 430)},
    {"net": "SW", "a": _pt(520, 430), "b": _pt(520, 540)},
    {"net": "SW", "a": _pt(520, 540), "b": _pt(690, 540)},
    {"net": "SW", "a": _pt(690, 540), "b": _pt(690, 510)},
    {"net": "SW", "a": _pt(690, 510), "b": _pin("C2", 2)},
    {"net": "SW", "a": _pt(690, 540), "b": _pin("L1", 1)},
    # ---- BOOT：U1.6 右出折上到 C2 下脚 C2.1（缩短自举支路，走线在标注左侧不与文字相交） ----
    {"net": "BOOT", "a": _pin("U1", 6), "b": _pt(660, 440)},
    {"net": "BOOT", "a": _pt(660, 440), "b": _pt(660, 470)},
    {"net": "BOOT", "a": _pt(660, 470), "b": _pin("C2", 1)},
    # ---- FB：U1.4 下方绕到分压中点 (720,315)，再分别接 R1.2 / R2.1 ----
    {"net": "FB", "a": _pin("U1", 4), "b": _pt(680, 420)},
    {"net": "FB", "a": _pt(680, 420), "b": _pt(680, 315)},
    {"net": "FB", "a": _pt(680, 315), "b": _pt(720, 315)},
    {"net": "FB", "a": _pin("R1", 2), "b": _pt(720, 330)},
    {"net": "FB", "a": _pt(720, 330), "b": _pt(720, 315)},
    {"net": "FB", "a": _pin("R2", 1), "b": _pt(720, 300)},
    {"net": "FB", "a": _pt(720, 300), "b": _pt(720, 315)},
    # ---- VOUT：L1.2 -> 输出电容 C3/C4 -> R1.1 反馈上端 -> J2.1 / J3.1 ----
    {"net": "VOUT", "a": _pin("L1", 2), "b": _pt(790, 540)},
    {"net": "VOUT", "a": _pt(790, 540), "b": _pin("C3", 1)},
    {"net": "VOUT", "a": _pin("C3", 1), "b": _pin("C4", 1)},
    {"net": "VOUT", "a": _pin("C4", 1), "b": _pt(1040, 540)},
    {"net": "VOUT", "a": _pt(1040, 540), "b": _pin("J2", 1)},
    {"net": "VOUT", "a": _pin("R1", 1), "b": _pt(790, 540)},
    {"net": "VOUT", "a": _pt(1040, 540), "b": _pt(1040, 445)},
    {"net": "VOUT", "a": _pt(1040, 445), "b": _pin("J3", 1)},
]

#: 网络名由导线组 net 字段表达（Source API 会在该组首段中点绘制一次组级网络名），
#: 因此不再叠加独立的 NETLABEL 图元，避免同一网络名重复绘制；字段保留以支持可选标签。
NET_LABEL_SPECS = []

#: 导线折线（WIRE 组）的起止端点配对：树中两点间路径唯一，按这些配对把全部导线段
#: 不重不漏地分解为连续折线。每条折线一次 Wire.add，组级网络名绘制在其首段中点，
#: 因此配对起点决定网络名落点（选在空旷直段上，避免压住器件/值文本）。
TRAIL_PAIRS = {
    "VIN": [(_pin("J1", 1), _pin("U1", 3))],      # 标签 (242.5,570)
    "GND": [
        (_pin("C1", 2), _pin("J1", 2)),            # 首段 C1 地脚下行：标签 (370,372.5)
        (_pt(500, 215), _pt(370, 215)),            # 向左地线：标签 (435,215)
        (_pt(500, 215), _pin("U1", 1)),            # 上行到 U1.1：标签 (500,327.5)
        (_pt(500, 215), _pin("R2", 2)),            # 向右地线到 R2：标签 (645,215)
        (_pt(790, 215), _pt(880, 215)),            # 标签 (835,215)
        (_pin("C3", 2), _pt(960, 215)),            # C3 地脚下行 + 到 C4 支路：标签 (880,357.5)
        (_pin("C4", 2), _pin("J3", 2)),            # C4 下行 + 右侧地线 + J3：标签 (960,357.5)
        (_pt(1060, 435), _pin("J2", 2)),           # J2 地支路：标签 (1060,482.5)
    ],
    "SW": [
        (_pin("L1", 1), _pin("C2", 2)),            # 主路径东段经 (690,540) 分叉到 C2.2：标签 (710,540)
        (_pt(690, 540), _pin("U1", 2)),            # 主路径西段折回 U1.2：标签 (605,540)
    ],
    "BOOT": [(_pin("C2", 1), _pin("U1", 6))],      # 标签在首段 C2.1(715,470)->(660,470) 中点 (687.5,470)
    "FB": [
        (_pin("R1", 2), _pin("R2", 1)),            # 经左侧空心结点的短支：标签 (755,330)
        (_pin("U1", 4), _pt(720, 315)),            # 标签 (665,420)
    ],
    "VOUT": [
        (_pin("R1", 1), _pin("L1", 2)),            # 标签 (790,455) 竖排
        (_pt(790, 540), _pin("J2", 1)),            # 标签 (835,540)
        (_pt(1040, 540), _pin("J3", 1)),           # 标签 (1040,492.5) 竖排
    ],
}

TEXT_SPECS = [
    {"role": "title", "x": 70, "y": 772,
     "text": "TPS54302 12 V → 5 V 双负载原理图（V0.3 草稿；无源器件参数待选型）"},
    {"role": "en_no_connect_note", "x": 700, "y": 726,
     "text": "注：U1.5 EN 悬空使能（手册允许；有意未连接，不接 12 V）"},
]


def _load_annotation_texts(spec):
    """J2/J3 负载标注（从规格负载电流生成；标准双负载为 A 0.5 A / B 1.5 A）。"""
    loads = (spec.get("request") or {}).get("loads") or []
    if len(loads)==1:
        return [{"role":"load_a_label","x":1005,"y":590,"text":"J2 负载 %s %g A"%(loads[0]["id"],loads[0]["current_a"])},
                {"role":"load_b_label","x":1005,"y":382,"text":"J3 同网备用（未接负载）"}]
    if len(loads) < 2:
        return []
    def _fmt(v):
        return ("%g" % float(v))
    return [
        {"role": "load_a_label", "x": 1005, "y": 590,
         "text": "J2 负载 %s %s A" % (loads[0].get("id", "A"), _fmt(loads[0]["current_a"]))},
        {"role": "load_b_label", "x": 1005, "y": 382,
         "text": "J3 负载 %s %s A" % (loads[1].get("id", "B"), _fmt(loads[1]["current_a"]))},
    ]

#: 预期的平面交叉（不同网络导线在非端点处交叉、不连通；EDA 中无结点即不连接）。
#: U1 左侧 1/2/3 脚（GND/SW/VIN）同侧相邻：SW、GND 引出线各自必须跨过相邻引脚走线一次，
#: 两处交叉均在不同网络的导线内部，无共享端点；如实列为预期，并写入比较器报告。
EXPECTED_CROSSINGS = {("GND", "SW", (520, 440)), ("GND", "VIN", (500, 420)), ("GND", "VOUT", (1060, 445))}


# ---------------------------------------------------------------------------
# 几何变换与引脚期望坐标
# ---------------------------------------------------------------------------
def transform_point(x, y, rotation=0, mirror=False):
    """符号局部坐标 -> 图页相对坐标（先镜像 x，再逆时针旋转 rotation，最后平移到锚点）。"""
    if mirror:
        x = -x
    r = int(rotation) % 360
    if r == 90:
        x, y = -y, x
    elif r == 180:
        x, y = -x, -y
    elif r == 270:
        x, y = y, -x
    elif r != 0:
        if r % 90 != 0:
            raise ValueError("仅支持 90 度整数倍旋转：%r" % rotation)
        a = math.radians(r)
        x, y = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)
    return x, y


def expected_pins(designator, placement=None):
    """按库符号基础引脚与放置参数计算期望引脚坐标（离线检查用；EDA 写入以实际回读为准）。"""
    if placement is None:
        placement = PLACEMENT[designator]
    x, y, rot, mirror = placement
    dev_key = COMPONENT_TABLE[designator][0]
    base = DEVICE_CATALOG[dev_key]["base_pins"]
    out = {}
    for num in sorted(base, key=lambda s: int(s) if s.isdigit() else s):
        name, bx, by = base[num]
        dx, dy = transform_point(bx, by, rot, mirror)
        out[num] = {"x": x + dx, "y": y + dy, "name": name}
    return out


def bbox_world(designator, placement=None):
    if placement is None:
        placement = PLACEMENT[designator]
    x, y, rot, mirror = placement
    dev_key = COMPONENT_TABLE[designator][0]
    x0, y0, x1, y1 = DEVICE_CATALOG[dev_key]["body_bbox"]
    xs, ys = [], []
    for bx, by in ((x0, y0), (x0, y1), (x1, y0), (x1, y1)):
        dx, dy = transform_point(bx, by, rot, mirror)
        xs.append(x + dx)
        ys.append(y + dy)
    return (min(xs), min(ys), max(xs), max(ys))


# ---------------------------------------------------------------------------
# 构造计划
# ---------------------------------------------------------------------------
def placeholder_properties(value_text, description):
    """无源占位器件的属性覆盖：值保留数学输入串，料号类属性一律「参数待选型」。"""
    return {
        "Value": value_text,
        "Name": value_text,
        "Part Status": "参数待选型",
        "LCSC Part Name": "参数待选型",
        "Supplier Part": "参数待选型",
        "Manufacturer Part": "参数待选型",
        "Manufacturer": "参数待选型",
        "Supplier": "参数待选型",
        "Supplier Footprint": "参数待选型",
        "JLCPCB Part Class": "参数待选型",
        "Datasheet": "",
        "Description": description,
    }


def build_plan(spec, gate=None, analysis=None):
    """由规格构造原理图生成计划（纯数据；不访问 EDA、不访问文件）。"""
    if not isinstance(spec, dict) or spec.get("schema") != "voltreach.sch.spec.v1":
        raise ValueError("build_plan 需要 voltreach.sch.spec.v1 规格")
    if gate is not None and not gate.get("write_allowed"):
        raise ValueError("计算闸门未允许写入（decision=%s），禁止生成原理图计划" % gate.get("decision"))
    values = (spec.get("schematic") or {}).get("component_values") or {}
    comps = []
    for des in DESIGNATORS:
        lib_key, kind, value_default, role = COMPONENT_TABLE[des]
        dev = DEVICE_CATALOG[lib_key]
        px, py, rot, mirror = PLACEMENT[des]
        if des=='J3' and len(spec.get('request',{}).get('loads',[]))==1:
            role='备用输出接口（1=VOUT，2=GND）'
        value_text = values.get(des, value_default)
        if dev["real_part"]:
            props = {"Value": value_text, "Name": value_text}
            description = "系统库真实器件：LCSC %s，%s" % (dev["lcsc"], dev["manufacturer"])
        else:
            props = placeholder_properties(
                value_text,
                "V0.3 原理图草稿：%s；%s，非真实料号，不可用于生产 BOM" % (role, value_default),
            )
            description = "数学输入占位器件（参数待选型）"
        comps.append({
            "designator": des, "library_device_key": lib_key, "kind": kind,
            "device_name": dev["device_name"], "device_uuid": dev["device_uuid"],
            "symbol_name": dev["symbol_name"], "symbol_uuid": dev["symbol_uuid"],
            "footprint_name": dev["footprint_name"], "footprint_uuid": dev["footprint_uuid"],
            "lcsc": dev["lcsc"], "manufacturer": dev["manufacturer"],
            "real_part": dev["real_part"], "value": value_text, "role": role,
            "x": px, "y": py, "rotation": rot, "mirror": mirror,
            "properties": props, "description": description,
            "expected_pins": expected_pins(des),
            "body_bbox_world": list(bbox_world(des)),
        })
    plan = {
        "schema": SCHEMA_PLAN,
        "topology": TOPOLOGY_ID,
        "library_uuid": SYSTEM_LIBRARY_UUID,
        "draft": True,
        "production_bom": False,
        "chip_pin_functions": dict(CHIP_PIN_FUNCTIONS),
        "components": comps,
        "wires": copy.deepcopy(WIRE_SPECS),
        "wire_trails": build_wire_trails(),
        "net_labels": copy.deepcopy(NET_LABEL_SPECS),
        "texts": [dict(t,text=t['text'].replace('双负载原理图','单负载原理图') if len(spec.get('request',{}).get('loads',[]))==1 else t['text']) for t in TEXT_SPECS] + _load_annotation_texts(spec),
        "no_connects": [{"designator": "U1", "pinNumber": "5", "reason": "EN 悬空使能（手册允许，有意未连接）"}],
        "expected_nets": copy.deepcopy(EXPECTED_NETS),
        "intentional_open": list(INTENTIONAL_OPEN),
        "allow_pin_swap_only_if_nonpolar": list(NONPOLAR_DESIG),
        "expected_crossings": sorted([list(x) for x in
                                      [(a, b, list(pt)) for (a, b, pt) in EXPECTED_CROSSINGS]]),
        "spec_ref": {
            "request": (spec.get("request") or {}).get("request_text"),
            "gate_decision": (gate or {}).get("decision"),
            "buck_status": (gate or {}).get("buck_status"),
        },
    }
    return plan


# ---------------------------------------------------------------------------
# 解析端点与离线几何 / 连通性检查
# ---------------------------------------------------------------------------
def _ep_key(ep):
    if "pt" in ep:
        return ("pt", float(ep["pt"][0]), float(ep["pt"][1]))
    return ("pin", ep["pin"][0], str(ep["pin"][1]))


def build_wire_trails(wires=None, pairs=None):
    """把平面导线段分解为若干连续折线（每条折线一次 Wire.add 调用 -> 一个 WIRE 组）。

    支配原则：同一网络的每个 WIRE 组只在其首段中点绘制一次组级网络名。按 ``TRAIL_PAIRS``
    给出的奇数度端点配对，在树形网络（路径唯一）中取不重不漏的路径覆盖：
    与逐段写入完全相同的线段几何与共享端点，但显示的网络名数量由逐段 46 个降到每条折线 1 个，
    且每条网络名都落在指定的空旷直段上（当前布局共 17 条折线）。若某网络未给出配对或仍有剩余线段，则用确定性
    贪心从剩余端点续走，保证所有线段恰好覆盖一次（离线检查会再次核对）。
    """
    wires = WIRE_SPECS if wires is None else wires
    pairs = TRAIL_PAIRS if pairs is None else pairs
    by_net = {}
    for idx, w in enumerate(wires):
        by_net.setdefault(w["net"], []).append(idx)
    trails = []
    for net in NET_NAMES:
        idxs = by_net.get(net, [])
        if not idxs:
            continue
        edges, adj, ep_of = {}, {}, {}
        for i in idxs:
            w = wires[i]
            a, b = _ep_key(w["a"]), _ep_key(w["b"])
            edges[i] = (a, b)
            ep_of[a], ep_of[b] = w["a"], w["b"]
            adj.setdefault(a, []).append(i)
            adj.setdefault(b, []).append(i)
        used = set()

        def path_between(ka, kb):
            if ka not in adj or kb not in adj:
                raise ValueError("网络 %s 的折线配对端点不存在: %r -> %r" % (net, ka, kb))
            prev = {ka: None}
            queue = [ka]
            while queue:
                cur = queue.pop(0)
                if cur == kb:
                    break
                for ei in sorted(adj[cur]):
                    a, b = edges[ei]
                    nxt = b if a == cur else a
                    if nxt not in prev:
                        prev[nxt] = (cur, ei)
                        queue.append(nxt)
            if kb not in prev:
                raise ValueError("网络 %s 的折线配对端点不连通: %r -> %r" % (net, ka, kb))
            pts, eids, cur = [kb], [], kb
            while prev[cur] is not None:
                p, ei = prev[cur]
                eids.append(ei)
                cur = p
                pts.append(cur)
            pts.reverse()
            eids.reverse()
            return pts, eids

        for (s_ep, e_ep) in (pairs.get(net) or []):
            pts, eids = path_between(_ep_key(s_ep), _ep_key(e_ep))
            if not eids:
                raise ValueError("网络 %s 的折线配对起止相同: %r" % (net, _ep_key(s_ep)))
            dup = [ei for ei in eids if ei in used]
            if dup:
                raise ValueError("网络 %s 的折线配对与已用线段重叠: %r" % (net, dup))
            used.update(eids)
            trails.append({"net": net, "points": [ep_of[k] for k in pts], "wire_indices": eids})

        # 兜底：未配对/剩余线段按确定性贪心续走（正常不会触发）
        def has_unused(v):
            return any(i not in used for i in adj.get(v, []))

        while True:
            start_e = next((i for i in idxs if i not in used), None)
            if start_e is None:
                break
            cur = edges[start_e][0]
            pts, eids = [cur], []
            while True:
                cand = sorted(i for i in adj[cur] if i not in used)
                if not cand:
                    break
                i = cand[0]
                if len(pts) >= 2:
                    prev = pts[-2]
                    def straight(j):
                        a, b = edges[j]
                        nxt = b if a == cur else a
                        return (cur[0] == nxt[0] == prev[0]) or (cur[1] == nxt[1] == prev[1])
                    cand.sort(key=lambda j: (0 if straight(j) else 1, j))
                    i = cand[0]
                used.add(i)
                eids.append(i)
                a, b = edges[i]
                cur = b if a == cur else a
                pts.append(cur)
            trails.append({"net": net, "points": [ep_of[k] for k in pts], "wire_indices": eids})
    return trails


def resolve_endpoint(ep, plan):
    """把端点（pin 或 pt）解析成 (x, y, label)。优先使用 plan 中的 expected_pins（离线检查）。"""
    if "pt" in ep:
        x, y = ep["pt"]
        return (x, y, "pt(%s,%s)" % (x, y))
    des, num = ep["pin"]
    comp = next(c for c in plan["components"] if c["designator"] == des)
    p = comp["expected_pins"][str(num)]
    return (p["x"], p["y"], "%s.%s" % (des, num))


def resolved_wire_segments(plan):
    out = []
    for i, w in enumerate(plan["wires"]):
        ax, ay, al = resolve_endpoint(w["a"], plan)
        bx, by, bl = resolve_endpoint(w["b"], plan)
        out.append({
            "index": i, "net": w["net"],
            "a": [ax, ay], "b": [bx, by], "a_ref": al, "b_ref": bl,
        })
    return out


def _seg_orient(seg):
    (x1, y1), (x2, y2) = seg["a"], seg["b"]
    if x1 == x2 and y1 == y2:
        return "point"
    if x1 == x2:
        return "v"
    if y1 == y2:
        return "h"
    return "diag"


def _strictly_between(v, a, b):
    lo, hi = min(a, b), max(a, b)
    return lo < v < hi


def _seg_intersection(s1, s2):
    """返回 (kind, point)：kind ∈ none / touch_endpoint / overlap / cross / t_touch。"""
    ax1, ay1 = s1["a"]; ax2, ay2 = s1["b"]
    bx1, by1 = s2["a"]; bx2, by2 = s2["b"]
    o1, o2 = _seg_orient(s1), _seg_orient(s2)
    if o1 == "point" or o2 == "point":
        return ("none", None)
    if o1 == "h" and o2 == "h":
        if ay1 != by1:
            return ("none", None)
        lo1, hi1 = sorted((ax1, ax2)); lo2, hi2 = sorted((bx1, bx2))
        lo, hi = max(lo1, lo2), min(hi1, hi2)
        if hi < lo:
            return ("none", None)
        if hi > lo:
            # 共线重叠 >1 点为 overlap（不同网络不允许；同网也不允许重复铺线）
            return ("overlap", (lo, ay1))
        return ("touch_endpoint", (hi, ay1))
    if o1 == "v" and o2 == "v":
        if ax1 != bx1:
            return ("none", None)
        s1b = {"a": [ay1, 0], "b": [ay2, 0]}; s2b = {"a": [by1, 0], "b": [by2, 0]}
        k, p = _seg_intersection(s1b, s2b)
        return (k, (ax1, p[0]) if p else None)
    if o1 == "h" and o2 == "v":
        h, v = s1, s2
    elif o1 == "v" and o2 == "h":
        h, v = s2, s1
    else:
        return ("none", None)
    hx1, hy = h["a"]; hx2, _ = h["b"]
    vx, vy1 = v["a"]; _, vy2 = v["b"]
    if not (min(hx1, hx2) <= vx <= max(hx1, hx2) and min(vy1, vy2) <= hy <= max(vy1, vy2)):
        return ("none", None)
    on_h_end = vx in (hx1, hx2)
    on_v_end = hy in (vy1, vy2)
    if on_h_end and on_v_end:
        return ("touch_endpoint", (vx, hy))
    if on_h_end or on_v_end:
        return ("t_touch", (vx, hy))
    return ("cross", (vx, hy))


def _point_in_rect(px, py, rect, pad=0.0):
    return rect[0] - pad < px < rect[2] + pad and rect[1] - pad < py < rect[3] + pad


def _seg_hits_rect_interior(seg, rect):
    """轴对齐线段是否穿过矩形内部（含边界）。"""
    (x1, y1), (x2, y2) = seg["a"], seg["b"]
    lo_x, hi_x = sorted((x1, x2)); lo_y, hi_y = sorted((y1, y2))
    if hi_x < rect[0] or lo_x > rect[2] or hi_y < rect[1] or lo_y > rect[3]:
        return False
    return True


def offline_checks(plan):
    """确定性几何 / 连通性检查（不依赖 EDA、截图或视觉模型）。返回 (ok, report)。"""
    segs = resolved_wire_segments(plan)
    errors, warnings = [], []
    report = {"wire_count": len(segs)}

    # 1) 每段必须轴对齐、长度 > 0、端点在 5 单位网格
    for s in segs:
        if _seg_orient(s) not in ("h", "v"):
            errors.append("wire[%d] %s 非轴对齐或零长度: %s -> %s" % (s["index"], s["net"], s["a"], s["b"]))
        for p in (s["a"], s["b"]):
            if p[0] % 5 != 0 or p[1] % 5 != 0:
                errors.append("wire[%d] 端点 %s 不在 5 单位网格" % (s["index"], p))

    # 2) 器件体包围盒不得重叠，且不得越出图框可用区（A4：x 45..1130, y 205..800）
    comps = plan["components"]
    boxes = {c["designator"]: tuple(c["body_bbox_world"]) for c in comps}
    for i in range(len(comps)):
        for j in range(i + 1, len(comps)):
            a, b = boxes[comps[i]["designator"]], boxes[comps[j]["designator"]]
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                errors.append("器件体包围盒重叠: %s %s 与 %s %s" % (
                    comps[i]["designator"], a, comps[j]["designator"], b))
    for des, b in boxes.items():
        if not (45 <= b[0] and b[2] <= 1130 and 205 <= b[1] and b[3] <= 800):
            errors.append("器件 %s 体包围盒 %s 超出图框可用区 x[45,1130] y[205,800]" % (des, b))

    # 3) 导线不得穿过任何器件体包围盒
    for s in segs:
        for des, b in boxes.items():
            if _seg_hits_rect_interior(s, b):
                errors.append("导线 wire[%d] %s %s->%s 穿过器件 %s 体包围盒 %s" % (
                    s["index"], s["net"], s["a"], s["b"], des, b))

    # 4) 两两线段关系：同网允许共享端点（T 形分叉已拆分）；不允许共线重叠；
    #    不同网仅允许端点相触（同网）或内部交叉（cross，列为预期交叉），不允许其他接触
    crossings = set()
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            k, pt = _seg_intersection(segs[i], segs[j])
            if k == "none":
                continue
            same = segs[i]["net"] == segs[j]["net"]
            if k == "overlap":
                errors.append("导线共线重叠: wire[%d](%s) 与 wire[%d](%s) @ %s" % (
                    segs[i]["index"], segs[i]["net"], segs[j]["index"], segs[j]["net"], pt))
            elif k == "cross":
                if same:
                    errors.append("同网导线内部交叉未成结点: wire[%d] 与 wire[%d] (%s) @ %s" % (
                        segs[i]["index"], segs[j]["index"], segs[i]["net"], pt))
                else:
                    crossings.add(tuple(sorted((segs[i]["net"], segs[j]["net"]))) + (tuple(pt),))
            elif k == "t_touch":
                errors.append("导线端点落在另一导线中部（隐式 T 接，未拆分）: wire[%d](%s) 与 wire[%d](%s) @ %s" % (
                    segs[i]["index"], segs[i]["net"], segs[j]["index"], segs[j]["net"], pt))
            elif k == "touch_endpoint":
                if not same:
                    errors.append("不同网络导线端点相触: %s 与 %s @ %s" % (
                        segs[i]["net"], segs[j]["net"], pt))
    got_n = set(crossings)
    exp_n = {(a, b, tuple(pt)) for (a, b, pt) in (plan.get("expected_crossings") or [])}
    report["crossings"] = sorted([[a, b, list(pt)] for (a, b, pt) in sorted(got_n)])
    if got_n != exp_n:
        warnings.append("实际平面交叉集合 %s 与计划预期 %s 不一致" % (sorted(got_n), sorted(exp_n)))

    # 5) 无极性两端器件允许同器件两端互换；这里检查拓扑按引脚号精确成立：
    #    每个网络的引脚集合 == 预期；每个已连接引脚恰好出现在一个网络中；U1.5 无任何导线端点
    pin_to_net = {}
    for s in segs:
        for key in ("a", "b"):
            ep = plan["wires"][s["index"]][key]
            if "pin" in ep:
                pn = "%s.%s" % (ep["pin"][0], ep["pin"][1])
                if pn in pin_to_net and pin_to_net[pn] != s["net"]:
                    errors.append("引脚 %s 同时出现在不同网络 %s 与 %s" % (pn, pin_to_net[pn], s["net"]))
                pin_to_net[pn] = s["net"]
    all_pins = {"%s.%s" % (c["designator"], n) for c in comps for n in c["expected_pins"]}
    report["pin_count"] = len(all_pins)
    for net, pins in plan["expected_nets"].items():
        got_pins = sorted(p for p, n in pin_to_net.items() if n == net)
        if sorted(pins) != got_pins:
            errors.append("网络 %s 引脚集合不符: 计划 %s vs 规格 %s" % (net, got_pins, sorted(pins)))
    open_pins = sorted(p for p in all_pins if p not in pin_to_net)
    if open_pins != sorted(plan["intentional_open"]):
        errors.append("未连接引脚集合 %s 与有意悬空 %s 不一致" % (open_pins, plan["intentional_open"]))
    report["connected_pin_count"] = len(pin_to_net)
    report["open_pins"] = open_pins

    # 6) 每个网络按端点图必须连成单一连通分量（节点 = 坐标）
    for net in plan["expected_nets"]:
        nsegs = [s for s in segs if s["net"] == net]
        if not nsegs:
            errors.append("网络 %s 没有导线" % net)
            continue
        parent = {}
        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb
        for s in nsegs:
            union(tuple(s["a"]), tuple(s["b"]))
        pins_xy = []
        for c in comps:
            for num, p in c["expected_pins"].items():
                if "%s.%s" % (c["designator"], num) in plan["expected_nets"][net]:
                    pins_xy.append((c["designator"] + "." + num, (p["x"], p["y"])))
        roots = {find(xy) for _, xy in pins_xy}
        # 引脚必须落在所属网络的导线节点上
        all_nodes = set()
        for s in nsegs:
            all_nodes.add(tuple(s["a"])); all_nodes.add(tuple(s["b"]))
        for name, xy in pins_xy:
            if tuple(xy) not in all_nodes:
                errors.append("网络 %s 的引脚 %s @ %s 未落在任何导线段端点上" % (net, name, xy))
        if len(roots) != 1:
            errors.append("网络 %s 按端点图不连通：%d 个分量" % (net, len(roots)))

    # 7) 网络标签锚点必须落在所属网络的某条导线上（线上任意点）
    for lb in plan.get("net_labels") or []:
        x, y = lb["x"], lb["y"]
        on = False
        for s in segs:
            if s["net"] != lb["net"]:
                continue
            (x1, y1), (x2, y2) = s["a"], s["b"]
            if x1 == x2 == x and min(y1, y2) <= y <= max(y1, y2):
                on = True
            if y1 == y2 == y and min(x1, x2) <= x <= max(x1, x2):
                on = True
        if not on:
            errors.append("网络标签 %s @ (%s,%s) 未落在该网络导线上" % (lb["net"], x, y))

    # 8) 文字锚点不得落在器件体包围盒或导线的端点/线段上（粗筛：锚点不在 bbox 内）
    for t in plan.get("texts") or []:
        for des, b in boxes.items():
            if _point_in_rect(t["x"], t["y"], b):
                errors.append("文字锚点 (%s,%s) 落在器件 %s 体内" % (t["x"], t["y"], des))

    # 9) 折线（WIRE 组）必须恰好覆盖全部导线段（每段一次、端点连续）、同网同折线首段可见
    trails = plan.get("wire_trails") or []
    covered = {}
    trail_errors = []
    for ti, tr in enumerate(trails):
        pts = [resolve_endpoint(p, plan)[:2] for p in tr["points"]]
        if len(pts) < 2:
            trail_errors.append("折线[%d] %s 少于 2 个点" % (ti, tr["net"]))
            continue
        for a, b in zip(pts, pts[1:]):
            if (a[0] != b[0] and a[1] != b[1]) or a == b:
                trail_errors.append("折线[%d] %s 段非轴对齐或零长度 %s->%s" % (ti, tr["net"], a, b))
            key = (tr["net"],)+tuple(sorted([a, b]))
            covered[key] = covered.get(key, 0) + 1
    expected = {}
    for s in segs:
        key = (s["net"],) + tuple(sorted([tuple(s["a"]), tuple(s["b"])]))
        expected[key] = expected.get(key, 0) + 1
    if covered != expected:
        miss = {k: v for k, v in expected.items() if covered.get(k, 0) != v}
        extra = {k: v for k, v in covered.items() if expected.get(k, 0) != v}
        trail_errors.append("折线覆盖与导线段集合不一致：缺少/次数不符 %s；多出 %s" % (
            list(miss.items())[:5], list(extra.items())[:5]))
    errors.extend(trail_errors)
    report["trail_count"] = len(trails)
    report["trails"] = [{"net": t["net"], "points": t["points"]} for t in trails]
    report["trail_errors"] = trail_errors

    report["errors"] = errors
    report["warnings"] = warnings
    report["ok"] = not errors
    return (not errors), report


def plan_to_json(plan):
    return json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
