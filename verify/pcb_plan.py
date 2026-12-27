#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.4 原理图转 PCB 的确定性布局与显式铜段计划（纯数据，不访问 EDA）。

设计依据
--------
* 芯片手册 TPS54302（SLVSDG6C，2026-03）§7.4 Layout Guidelines / 图 7-16：
  VIN/GND 宽走线；输入/输出电容尽量靠近器件；SW 走线尽量短而宽；反馈采样单独从
  VOUT 引出到上反馈电阻；反馈地单独（Kelvin）回 GND；反馈回路远离高压开关走线。
* 本计划只使用显式直线铜段与通孔（不铺铜、不用同名网络替代实铜）。
* 坐标单位 mil（1 mil = 0.001 inch），层 1=顶层铜、2=底层铜、11=板框。
* 所有封装为临时占位封装（原理图同步得到的系统库占位），不是已选型生产封装。
"""
from __future__ import annotations

import copy
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import sch_plan  # noqa: E402
import sch_spec  # noqa: E402

SCHEMA_PLAN = "voltreach.pcb.plan.v1"
UNITS = "mil"
LAYER_TOP = 1
LAYER_BOTTOM = 2
LAYER_BOARD_OUTLINE = 11
LAYER_MULTI = 12

BOARD = {
    "width": 3000.0,
    "height": 1500.0,
    "outline_width": 10.0,
    "outline": [[0.0, 0.0], [3000.0, 0.0], [3000.0, 1500.0], [0.0, 1500.0]],
    "assumption": "临时板框 3000 x 1500 mil（76.2 x 38.1 mm），仅为本草稿布线边界；需按结构与散热需求重定",
}

#: 临时占位封装（与 V0.3.1 同步得到的系统库封装一致；非生产选型）
PACKAGE_ASSUMPTION = {
    "U1": "SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL（TPS54302DDCR 系统库封装）",
    "C1": "C0603 占位（系统库 0603贴片电容-D22040700184；参数待选型）",
    "C2": "C0603 占位（同上；参数待选型）",
    "C3": "C0603 占位（同上；参数待选型）",
    "C4": "C0603 占位（同上；参数待选型）",
    "L1": "IND-SMD_L12.5-W12.5-LS13.7 占位（贴片电感；参数待选型）",
    "R1": "R0603 占位（贴片电阻占位；参数待选型）",
    "R2": "R0603 占位（贴片电阻占位；参数待选型）",
    "J1": "HDR-TH_2P-P2.54-V-M（A2541WV-2P 系统库封装）",
    "J2": "HDR-TH_2P-P2.54-V-M（A2541WV-2P 系统库封装）",
    "J3": "HDR-TH_2P-P2.54-V-M（A2541WV-2P 系统库封装）",
}

#: 同步后的实际占位封装名（用于核对，不改封装）
EXPECTED_FOOTPRINTS = {
    "U1": "SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL",
    "C1": "C0603", "C2": "C0603", "C3": "C0603", "C4": "C0603",
    "L1": "IND-SMD_L12.5-W12.5-LS13.7",
    "R1": "R0603", "R2": "R0603",
    "J1": "HDR-TH_2P-P2.54-V-M", "J2": "HDR-TH_2P-P2.54-V-M", "J3": "HDR-TH_2P-P2.54-V-M",
}

#: 布局：designator -> {x, y, rotation(逆时针 0/90/180/270), note}
#: 布局围绕 TI 布局指南：U1 居中；C1 紧贴 VIN/GND；C2 跨 BOOT 与 SW；L1/输出电容
#: 沿右侧功率流；R1/R2 反馈分压置于上方、远离 SW 铜段；J1 左入、J2/J3 右出。
PLACEMENT = {
    "J1": {"x": 280.0, "y": 700.0, "rotation": 0, "note": "输入接口：1=VIN(左)、2=GND(右)"},
    "C1": {"x": 1045.0, "y": 750.0, "rotation": 270, "note": "输入去耦，紧贴 U1.3 VIN 与 U1.1 GND；竖向"},
    "U1": {"x": 1000.0, "y": 900.0, "rotation": 0, "note": "主控 TPS54302；下排 1=GND 2=SW 3=VIN，上排 6=BOOT 5=EN 4=FB"},
    "C2": {"x": 880.0, "y": 860.0, "rotation": 270, "note": "BOOT-SW 自举电容，竖向，紧靠 U1.6 与 SW 支路"},
    "L1": {"x": 1450.0, "y": 680.0, "rotation": 0, "note": "功率电感：1=SW(左) 2=VOUT(右)"},
    "C3": {"x": 1850.0, "y": 652.4, "rotation": 270, "note": "输出电容 1，竖向：1=VOUT(上) 2=GND(下)；GND 经通孔到底层返回"},
    "C4": {"x": 2010.0, "y": 652.4, "rotation": 270, "note": "输出电容 2，竖向：1=VOUT(上) 2=GND(下)；GND 经通孔到底层返回"},
    "R1": {"x": 1150.0, "y": 1080.0, "rotation": 270, "note": "反馈上臂：1=VOUT(上) 2=FB(下)；VOUT 采样单独引线"},
    "R2": {"x": 1150.0, "y": 950.0, "rotation": 270, "note": "反馈下臂：1=FB(上) 2=GND(下)；GND 独立通孔到底层返回"},
    "J2": {"x": 2680.0, "y": 1150.0, "rotation": 90, "note": "负载 A 输出接口：1=VOUT(下) 2=GND(上)"},
    "J3": {"x": 2680.0, "y": 500.0, "rotation": 90, "note": "负载 B 输出接口：1=VOUT(下) 2=GND(上)"},
}

#: 占位封装焊盘相对坐标（rot=0，相对器件原点，mil）与尺寸（w,h,形状,层,孔径）
#: 由 V0.4 同步后 pcb_PrimitivePad 实际回读整理；旋转按标准逆时针 90° 变换。
PAD_CATALOG = {
    "U1": {
        "1": {"offset": (-37.4, -45.2), "size": (20.9, 42.2), "shape": "RECT", "layer": 1, "hole": None},
        "2": {"offset": (0.0, -45.2), "size": (20.9, 42.2), "shape": "RECT", "layer": 1, "hole": None},
        "3": {"offset": (37.4, -45.2), "size": (20.9, 42.2), "shape": "RECT", "layer": 1, "hole": None},
        "4": {"offset": (37.4, 45.2), "size": (20.9, 42.2), "shape": "RECT", "layer": 1, "hole": None},
        "5": {"offset": (0.0, 45.2), "size": (20.9, 42.2), "shape": "RECT", "layer": 1, "hole": None},
        "6": {"offset": (-37.4, 45.2), "size": (20.9, 42.2), "shape": "RECT", "layer": 1, "hole": None},
    },
    "C1": {"1": {"offset": (-27.6, 0.0), "size": (31.5, 35.4), "shape": "RECT", "layer": 1, "hole": None},
           "2": {"offset": (27.6, 0.0), "size": (31.5, 35.4), "shape": "RECT", "layer": 1, "hole": None}},
    "C2": {"1": {"offset": (-27.6, 0.0), "size": (31.5, 35.4), "shape": "RECT", "layer": 1, "hole": None},
           "2": {"offset": (27.6, 0.0), "size": (31.5, 35.4), "shape": "RECT", "layer": 1, "hole": None}},
    "C3": {"1": {"offset": (-27.6, 0.0), "size": (31.5, 35.4), "shape": "RECT", "layer": 1, "hole": None},
           "2": {"offset": (27.6, 0.0), "size": (31.5, 35.4), "shape": "RECT", "layer": 1, "hole": None}},
    "C4": {"1": {"offset": (-27.6, 0.0), "size": (31.5, 35.4), "shape": "RECT", "layer": 1, "hole": None},
           "2": {"offset": (27.6, 0.0), "size": (31.5, 35.4), "shape": "RECT", "layer": 1, "hole": None}},
    "R1": {"1": {"offset": (-29.7, 0.0), "size": (31.8, 34.0), "shape": "RECT", "layer": 1, "hole": None},
           "2": {"offset": (29.7, 0.0), "size": (31.8, 34.0), "shape": "RECT", "layer": 1, "hole": None}},
    "R2": {"1": {"offset": (-29.7, 0.0), "size": (31.8, 34.0), "shape": "RECT", "layer": 1, "hole": None},
           "2": {"offset": (29.7, 0.0), "size": (31.8, 34.0), "shape": "RECT", "layer": 1, "hole": None}},
    "L1": {"1": {"offset": (-224.4, 0.0), "size": (141.7, 196.9), "shape": "RECT", "layer": 1, "hole": None},
           "2": {"offset": (224.4, 0.0), "size": (141.7, 196.9), "shape": "RECT", "layer": 1, "hole": None}},
    "J1": {"1": {"offset": (-50.0, 0.0), "size": (78.7, 78.7), "shape": "RECT", "layer": 12, "hole": ("ROUND", 47.244)},
           "2": {"offset": (50.0, 0.0), "size": (78.7, 78.7), "shape": "ELLIPSE", "layer": 12, "hole": ("ROUND", 47.244)}},
    "J2": {"1": {"offset": (-50.0, 0.0), "size": (78.7, 78.7), "shape": "RECT", "layer": 12, "hole": ("ROUND", 47.244)},
           "2": {"offset": (50.0, 0.0), "size": (78.7, 78.7), "shape": "ELLIPSE", "layer": 12, "hole": ("ROUND", 47.244)}},
    "J3": {"1": {"offset": (-50.0, 0.0), "size": (78.7, 78.7), "shape": "RECT", "layer": 12, "hole": ("ROUND", 47.244)},
           "2": {"offset": (50.0, 0.0), "size": (78.7, 78.7), "shape": "ELLIPSE", "layer": 12, "hole": ("ROUND", 47.244)}},
}

WIDTH_POWER = 30.0     # VIN/SW/VOUT/GND 显式铜段（mil）；草稿值，未经最终载流签核
WIDTH_SIGNAL = 12.0    # BOOT/FB/VOUT 采样（mil）
WIDTH_BOOT_SW = 20.0   # C2 自举支路（SW 小电流分支；主 SW 仍为 30 mil）
VIA_HOLE = 12.0        # 通孔孔径 12 mil（0.305 mm）
VIA_DIAMETER = 24.0    # 通孔外径 24 mil（0.610 mm）
MIN_CLEARANCE_TRACK = 4.0   # 同层走线间距设计下限（规则约 4.02 mil）
MIN_CLEARANCE_PAD = 6.0     # 走线/过孔到异网焊盘设计下限（规则约 5.98 mil）

#: 网络 -> 引脚集合（与 V0.3.1 原理图/21 号固定引脚集合一致，仅作期望表；不从图片推断）
EXPECTED_PIN_NETS = {
    "VIN": ["J1.1", "C1.1", "U1.3"],
    "GND": ["J1.2", "C1.2", "U1.1", "R2.2", "C3.2", "C4.2", "J2.2", "J3.2"],
    "SW": ["C2.2", "L1.1", "U1.2"],
    "BOOT": ["C2.1", "U1.6"],
    "FB": ["R1.2", "R2.1", "U1.4"],
    "VOUT": ["L1.2", "C3.1", "C4.1", "R1.1", "J2.1", "J3.1"],
}
INTENTIONAL_OPEN_PINS = ["U1.5"]


def transform_point(x, y, rotation=0):
    """局部坐标 -> 世界坐标（逆时针 90° 整数倍旋转；与 EDA 实测一致）。"""
    r = int(round(rotation)) % 360
    if r == 0:
        return x, y
    if r == 90:
        return -y, x
    if r == 180:
        return -x, -y
    if r == 270:
        return y, -x
    raise ValueError("仅支持 90 度整数倍旋转：%r" % rotation)


def pad_world(des, pin, placements=None):
    placements = placements or PLACEMENT
    p = placements[des]
    base = PAD_CATALOG[des][pin]
    dx, dy = transform_point(base["offset"][0], base["offset"][1], p["rotation"])
    return {"designator": des, "pin": str(pin), "x": p["x"] + dx, "y": p["y"] + dy,
            "layer": base["layer"], "shape": base["shape"], "size": list(base["size"]),
            "rotation": int(p["rotation"]) % 360,
            "hole": list(base["hole"]) if base["hole"] else None}


def expected_pads(placements=None):
    out = []
    for des in sorted(PLACEMENT):
        for pin in sorted(PAD_CATALOG[des], key=lambda s: int(s)):
            w = pad_world(des, pin, placements)
            w["net"] = pin_net(des + "." + pin)
            out.append(w)
    return out


_PIN_NET = {p: n for n, pins in EXPECTED_PIN_NETS.items() for p in pins}


def pin_net(pin_ref):
    if pin_ref in _PIN_NET:
        return _PIN_NET[pin_ref]
    if pin_ref in INTENTIONAL_OPEN_PINS:
        return None
    raise KeyError(pin_ref)


def _pin(ref):
    des, pin = ref.split(".")
    return pad_world(des, pin)


def _P(ref):
    p = _pin(ref)
    return (p["x"], p["y"])


#: 显式直线铜段：id / net / layer / width / from / to / group
#: 所有拐点/T 接点均拆到共享端点；不使用铺铜/飞线/同名网络替代实铜。
def _track(tid, net, layer, width, a, b, group):
    return {"id": tid, "net": net, "layer": int(layer), "width": float(width),
            "x1": float(a[0]), "y1": float(a[1]), "x2": float(b[0]), "y2": float(b[1]),
            "group": group}


def build_tracks():
    t = []
    # ---------------- 顶层：VIN（30 mil）
    t += [
        _track("vin1", "VIN", 1, WIDTH_POWER, _P("J1.1"), (230.0, 765.0), "VIN_J1_to_C1_U1"),
        _track("vin2", "VIN", 1, WIDTH_POWER, (230.0, 765.0), (965.0, 765.0), "VIN_J1_to_C1_U1"),
        _track("vin_b", "VIN", 2, WIDTH_POWER, (965.0, 765.0), (1085.0, 765.0), "VIN_under_SW_jumper"),
        _track("vin3", "VIN", 1, WIDTH_POWER, (1085.0, 765.0), (1085.0, 777.6), "VIN_J1_to_C1_U1"),
        _track("vin4", "VIN", 1, WIDTH_POWER, (1085.0, 777.6), (1045.0, 777.6), "VIN_J1_to_C1_U1"),
        _track("vin5", "VIN", 1, WIDTH_POWER, (1045.0, 777.6), (1045.0, 854.8), "VIN_J1_to_C1_U1"),
        _track("vin6", "VIN", 1, WIDTH_POWER, (1045.0, 854.8), _P("U1.3"), "VIN_J1_to_C1_U1"),
    ]
    # ---------------- 顶层：GND 局部引脚到通孔
    t += [
        _track("gnd_t_u1", "GND", 1, WIDTH_POWER, _P("U1.1"), (930.0, 854.8), "GND_U1_to_via"),
        _track("gnd_t_c1", "GND", 1, WIDTH_POWER, _P("C1.2"), (1090.0, 722.4), "GND_C1_to_via"),
        _track("gnd_t_r2", "GND", 1, WIDTH_SIGNAL, _P("R2.2"), (1150.0, 860.0), "GND_R2_to_via"),
        _track("gnd_t_c3", "GND", 1, WIDTH_POWER, _P("C3.2"), (1850.0, 530.0), "GND_C3_to_via"),
        _track("gnd_t_c4", "GND", 1, WIDTH_POWER, _P("C4.2"), (2010.0, 530.0), "GND_C4_to_via"),
    ]
    # ---------------- 顶层：SW（U1.2 - L1.1 短直连 + C2.2 支路）
    t += [
        _track("sw1", "SW", 1, WIDTH_POWER, _P("U1.2"), (1000.0, 806.0), "SW_U1_to_L1"),
        _track("sw2", "SW", 1, WIDTH_POWER, (1000.0, 806.0), (1000.0, 680.0), "SW_U1_to_L1"),
        _track("sw3", "SW", 1, WIDTH_POWER, (1000.0, 680.0), _P("L1.1"), "SW_U1_to_L1"),
        _track("sw4", "SW", 1, WIDTH_BOOT_SW, (1000.0, 806.0), (880.0, 806.0), "SW_C2_branch"),
        _track("sw5", "SW", 1, WIDTH_BOOT_SW, (880.0, 806.0), _P("C2.2"), "SW_C2_branch"),
    ]
    # ---------------- 顶层：BOOT（12 mil）
    t += [
        _track("boot1", "BOOT", 1, WIDTH_SIGNAL, _P("U1.6"), (880.0, 945.2), "BOOT_U1_C2"),
        _track("boot2", "BOOT", 1, WIDTH_SIGNAL, (880.0, 945.2), _P("C2.1"), "BOOT_U1_C2"),
    ]
    # ---------------- 顶层：FB（12 mil，VFB 节点短小）
    t += [
        _track("fb1", "FB", 1, WIDTH_SIGNAL, _P("R1.2"), (1150.0, 1015.0), "FB_R1_R2_U1"),
        _track("fb2", "FB", 1, WIDTH_SIGNAL, _P("R2.1"), (1150.0, 1015.0), "FB_R1_R2_U1"),
        _track("fb3", "FB", 1, WIDTH_SIGNAL, (1150.0, 1015.0), (1085.0, 1015.0), "FB_R1_R2_U1"),
        _track("fb4", "FB", 1, WIDTH_SIGNAL, (1085.0, 1015.0), (1085.0, 945.2), "FB_R1_R2_U1"),
        _track("fb5", "FB", 1, WIDTH_SIGNAL, (1085.0, 945.2), _P("U1.4"), "FB_R1_R2_U1"),
    ]
    # ---------------- 顶层：VOUT 主干与 J2/J3 分支（30 mil）
    t += [
        _track("vout1", "VOUT", 1, WIDTH_POWER, _P("L1.2"), _P("C3.1"), "VOUT_common_L1_C3_C4"),
        _track("vout2", "VOUT", 1, WIDTH_POWER, _P("C3.1"), _P("C4.1"), "VOUT_common_L1_C3_C4"),
        _track("vout3", "VOUT", 1, WIDTH_POWER, _P("C4.1"), (2400.0, 680.0), "VOUT_common_L1_C3_C4"),
        _track("vout4", "VOUT", 1, WIDTH_POWER, (2400.0, 680.0), (2400.0, 1100.0), "VOUT_branch_J2"),
        _track("vout5", "VOUT", 1, WIDTH_POWER, (2400.0, 1100.0), _P("J2.1"), "VOUT_branch_J2"),
        _track("vout6", "VOUT", 1, WIDTH_POWER, (2400.0, 680.0), (2400.0, 450.0), "VOUT_branch_J3"),
        _track("vout7", "VOUT", 1, WIDTH_POWER, (2400.0, 450.0), _P("J3.1"), "VOUT_branch_J3"),
    ]
    # ---------------- 顶层：VOUT 独立采样线到 R1.1（12 mil，单独路径）
    t += [
        _track("vout_s1", "VOUT", 1, WIDTH_SIGNAL, _P("C4.1"), (2010.0, 1120.0), "VOUT_sense_to_R1"),
        _track("vout_s2", "VOUT", 1, WIDTH_SIGNAL, (2010.0, 1120.0), (1150.0, 1120.0), "VOUT_sense_to_R1"),
        _track("vout_s3", "VOUT", 1, WIDTH_SIGNAL, (1150.0, 1120.0), _P("R1.1"), "VOUT_sense_to_R1"),
    ]
    # ---------------- 底层：GND 返回总线（30 mil，显式铜段 + 通孔）
    # 主干沿 y=350 避开 J3 通孔焊盘，右侧 x=2850 竖干分别引出 J3.2 / J2.2 独立支路
    t += [
        _track("gnd_b_j1", "GND", 2, WIDTH_POWER, _P("J1.2"), (330.0, 350.0), "GND_return_J1"),
        _track("gnd_b_u1_stub", "GND", 2, WIDTH_POWER, (940.0, 854.8), (930.0, 854.8), "GND_return_U1"),
        _track("gnd_b_u1", "GND", 2, WIDTH_POWER, (930.0, 854.8), (930.0, 350.0), "GND_return_U1"),
        _track("gnd_b_c1", "GND", 2, WIDTH_POWER, (1090.0, 722.4), (1090.0, 350.0), "GND_return_C1"),
        _track("gnd_b_r2", "GND", 2, WIDTH_POWER, (1150.0, 860.0), (1150.0, 350.0), "GND_return_R2"),
        _track("gnd_b_c3", "GND", 2, WIDTH_POWER, (1850.0, 530.0), (1850.0, 350.0), "GND_return_C3"),
        _track("gnd_b_c4", "GND", 2, WIDTH_POWER, (2010.0, 530.0), (2010.0, 350.0), "GND_return_C4"),
        _track("gnd_b_trunk1", "GND", 2, WIDTH_POWER, (330.0, 350.0), (930.0, 350.0), "GND_return_trunk"),
        _track("gnd_b_trunk2", "GND", 2, WIDTH_POWER, (930.0, 350.0), (1090.0, 350.0), "GND_return_trunk"),
        _track("gnd_b_trunk3", "GND", 2, WIDTH_POWER, (1090.0, 350.0), (1150.0, 350.0), "GND_return_trunk"),
        _track("gnd_b_trunk4", "GND", 2, WIDTH_POWER, (1150.0, 350.0), (1850.0, 350.0), "GND_return_trunk"),
        _track("gnd_b_trunk5", "GND", 2, WIDTH_POWER, (1850.0, 350.0), (2010.0, 350.0), "GND_return_trunk"),
        _track("gnd_b_trunk6", "GND", 2, WIDTH_POWER, (2010.0, 350.0), (2850.0, 350.0), "GND_return_trunk"),
        _track("gnd_b_riser1", "GND", 2, WIDTH_POWER, (2850.0, 350.0), (2850.0, 550.0), "GND_return_riser"),
        _track("gnd_b_riser2", "GND", 2, WIDTH_POWER, (2850.0, 550.0), (2850.0, 1200.0), "GND_return_riser"),
        _track("gnd_b_j3", "GND", 2, WIDTH_POWER, (2850.0, 550.0), _P("J3.2"), "GND_return_J3_branch"),
        _track("gnd_b_j2", "GND", 2, WIDTH_POWER, (2850.0, 1200.0), _P("J2.2"), "GND_return_J2_branch"),
    ]
    return t


def build_vias():
    rows = [
        ("vgnd_u1", "GND", (940.0, 854.8), "GND_U1_C1_to_bottom"),
        ("vgnd_c1", "GND", (1090.0, 722.4), "GND_C1_to_bottom"),
        ("vgnd_r2", "GND", (1150.0, 860.0), "GND_R2_to_bottom"),
        ("vgnd_c3", "GND", (1850.0, 530.0), "GND_C3_to_bottom"),
        ("vgnd_c4", "GND", (2010.0, 530.0), "GND_C4_to_bottom"),
        ("vvin1", "VIN", (965.0, 765.0), "VIN_under_SW_jumper"),
        ("vvin2", "VIN", (1085.0, 765.0), "VIN_under_SW_jumper"),
    ]
    return [{"id": vid, "net": net, "x": x, "y": y, "hole": VIA_HOLE, "diameter": VIA_DIAMETER,
             "via_type": 0, "group": group} for vid, net, (x, y), group in rows]


def build_plan(spec=None):
    spec = spec or sch_spec.build_spec()
    design, result, gate = None, None, None
    # 期望引脚网络表与 V0.3.1 计划一致性核对（只取拓扑表，不重新生成原理图）
    sch = sch_plan.build_plan(spec, gate or {"write_allowed": True, "decision": "ALLOW_DRAFT",
                                             "buck_status": "PASS", "buck_exit_code": 0,
                                             "draft_required": True, "hard_failures": [],
                                             "reasons": []}, result)
    sch_net = {n: sorted(v) for n, v in (sch.get("expected_nets") or {}).items()}
    exp_net = {n: sorted(v) for n, v in EXPECTED_PIN_NETS.items()}
    pin_table_matches_sch = (sch_net == exp_net)
    tracks = build_tracks()
    vias = build_vias()
    plan = {
        "schema": SCHEMA_PLAN,
        "units": UNITS,
        "meta": {
            "topology": "tps54302-ddc-enfloat-dual-load-v1",
            "title": "VoltReach V0.4 TPS54302 12V->5V 双输出接口 PCB 草稿（显式铜段 + 通孔）",
            "draft": True,
            "production_bom": False,
            "package_note": "原理图同步所得临时占位封装；无源器件参数待选型，非生产封装/BOM",
            "design_guideline": "TI TPS54302 datasheet SLVSDG6C §7.4 Layout Guidelines & Figure 7-16",
            "pin_table_matches_sch_v031": bool(pin_table_matches_sch),
            "sch_expected_nets": sch_net,
        },
        "board": copy.deepcopy(BOARD),
        "placement": copy.deepcopy(PLACEMENT),
        "package_assumption": copy.deepcopy(PACKAGE_ASSUMPTION),
        "expected_footprints": copy.deepcopy(EXPECTED_FOOTPRINTS),
        "expected_pin_nets": copy.deepcopy(EXPECTED_PIN_NETS),
        "intentional_open_pins": list(INTENTIONAL_OPEN_PINS),
        "expected_pads": expected_pads(),
        "tracks": tracks,
        "vias": vias,
        "assumptions": {
            "units": UNITS,
            "copper_layers": 2,
            "stackup_expected": "Top 1.379 mil (~1 oz) / FR4 ~59.45 mil / Bottom 1.378 mil (~1 oz)",
            "track_width_power_mil": WIDTH_POWER,
            "track_width_signal_mil": WIDTH_SIGNAL,
            "via_hole_mil": VIA_HOLE,
            "via_diameter_mil": VIA_DIAMETER,
            "min_track_clearance_mil": MIN_CLEARANCE_TRACK,
            "min_track_pad_clearance_mil": MIN_CLEARANCE_PAD,
            "no_ground_plane_or_pour": True,
            "widths_are_draft_not_current_signoff": True,
        },
    }
    return plan


# ---------------------------------------------------------------------------
# 离线确定性检查
# ---------------------------------------------------------------------------
def _seg_hit(a, b, c, d, eps=1e-6):
    """两线段是否相交（含端点/共线重叠）。"""
    def cross(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    def on(p, q, r):
        return min(p[0], q[0]) - eps <= r[0] <= max(p[0], q[0]) + eps and min(p[1], q[1]) - eps <= r[1] <= max(p[1], q[1]) + eps
    d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and ((d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)):
        return True
    if abs(d1) <= eps and on(c, d, a):
        return True
    if abs(d2) <= eps and on(c, d, b):
        return True
    if abs(d3) <= eps and on(a, b, c):
        return True
    if abs(d4) <= eps and on(a, b, d):
        return True
    return False


def _pt_seg_dist(p, a, b):
    vx, vy = b[0] - a[0], b[1] - a[1]
    wx, wy = p[0] - a[0], p[1] - a[1]
    L2 = vx * vx + vy * vy
    if L2 <= 1e-12:
        return math.hypot(wx, wy)
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / L2))
    return math.hypot(p[0] - (a[0] + t * vx), p[1] - (a[1] + t * vy))


def _seg_seg_dist(a, b, c, d):
    if _seg_hit(a, b, c, d):
        return 0.0
    return min(_pt_seg_dist(a, c, d), _pt_seg_dist(b, c, d),
               _pt_seg_dist(c, a, b), _pt_seg_dist(d, a, b))


def offline_checks(plan):
    errors, warnings = [], []
    tracks = plan.get("tracks") or []
    vias = plan.get("vias") or []
    pads = plan.get("expected_pads") or []
    nets = plan.get("expected_pin_nets") or {}
    if not plan.get("meta", {}).get("pin_table_matches_sch_v031", False):
        errors.append("期望引脚网络表与 V0.3.1 原理图计划不一致")
    # 1) 引脚/焊盘映射完整性
    if len(pads) != 26:
        errors.append("焊盘数 %d != 26" % len(pads))
    if len(plan.get("placement") or {}) != 11:
        errors.append("器件数 != 11")
    seen = {}
    for p in pads:
        key = p["designator"] + "." + p["pin"]
        if key in seen:
            errors.append("重复焊盘键 %s" % key)
        seen[key] = p
        want = sch_plan_pin_net(key)
        if want != p.get("net"):
            errors.append("%s 网络不符：计划 %s 期望 %s" % (key, p.get("net"), want))
    for n, pins in nets.items():
        for ref in pins:
            if ref not in seen:
                errors.append("缺少期望引脚焊盘 %s" % ref)
    if sorted(INTENTIONAL_OPEN_PINS) != ["U1.5"] or seen.get("U1.5", {}).get("net") is not None:
        errors.append("U1.5 有意悬空映射异常")
    # 2) 板框包络
    W, H = plan["board"]["width"], plan["board"]["height"]
    for p in pads:
        r = max(p["size"]) / 2.0
        if p["x"] - r < 0 or p["x"] + r > W or p["y"] - r < 0 or p["y"] + r > H:
            errors.append("焊盘 %s%s 超出板框" % (p["designator"], p["pin"]))
    # 3) 铜段合法性 & 同层异网不相交/间距
    tid = set()
    for tr in tracks:
        if tr["id"] in tid:
            errors.append("重复铜段 id %s" % tr["id"])
        tid.add(tr["id"])
        if tr["net"] not in nets:
            errors.append("铜段 %s 网络未知 %s" % (tr["id"], tr["net"]))
        if tr["layer"] not in (1, 2):
            errors.append("铜段 %s 层异常 %s" % (tr["id"], tr["layer"]))
        if tr["width"] <= 0:
            errors.append("铜段 %s 线宽非正" % tr["id"])
        if abs(tr["x1"] - tr["x2"]) > 1e-9 and abs(tr["y1"] - tr["y2"]) > 1e-9:
            errors.append("铜段 %s 非水平/垂直（计划要求轴对齐）" % tr["id"])
        if abs(tr["x1"] - tr["x2"]) <= 1e-9 and abs(tr["y1"] - tr["y2"]) <= 1e-9:
            errors.append("铜段 %s 长度为零" % tr["id"])
    for i in range(len(tracks)):
        a = tracks[i]
        for j in range(i + 1, len(tracks)):
            b = tracks[j]
            if a["layer"] != b["layer"] or a["net"] == b["net"]:
                continue
            d = _seg_seg_dist((a["x1"], a["y1"]), (a["x2"], a["y2"]), (b["x1"], b["y1"]), (b["x2"], b["y2"]))
            need = MIN_CLEARANCE_TRACK + (a["width"] + b["width"]) / 2.0
            if d < need - 1e-6:
                errors.append("同层异网间距不足 %s/%s：中心距 %.2f < %.2f" % (a["id"], b["id"], d, need))
    # 4) 通孔检查
    vid = set()
    for v in vias:
        if v["id"] in vid:
            errors.append("重复过孔 id %s" % v["id"])
        vid.add(v["id"])
        if v["net"] not in nets:
            errors.append("过孔 %s 网络未知" % v["id"])
        if not (v["hole"] > 0 and v["diameter"] > v["hole"]):
            errors.append("过孔 %s 孔径/外径非法" % v["id"])
        if v["x"] < 0 or v["x"] > W or v["y"] < 0 or v["y"] > H:
            errors.append("过孔 %s 超出板框" % v["id"])
    # 5) 同层异网焊盘-铜段/过孔间距（按焊盘轴对齐包围盒保守核对）
    for tr in tracks:
        for p in pads:
            if p["net"] == tr["net"]:
                continue
            # 仅保守检查与轨道同层或通孔焊盘（TH 层 12 贯穿所有铜层）
            if p["layer"] != 12 and p["layer"] != tr["layer"]:
                continue
            # 旋转后的焊盘包围盒
            w, h = p["size"]
            if int(p["rotation"]) % 180 == 90:
                w, h = h, w
            xmin, xmax = p["x"] - w / 2.0, p["x"] + w / 2.0
            ymin, ymax = p["y"] - h / 2.0, p["y"] + h / 2.0
            a = (tr["x1"], tr["y1"]); b = (tr["x2"], tr["y2"])
            # 线段到矩形距离
            if xmin <= a[0] <= xmax and ymin <= a[1] <= ymax:
                d = 0.0
            else:
                # 采样线段端点/到四边距离下界
                d = min(_seg_seg_dist(a, b, (xmin, ymin), (xmax, ymin)),
                        _seg_seg_dist(a, b, (xmax, ymin), (xmax, ymax)),
                        _seg_seg_dist(a, b, (xmax, ymax), (xmin, ymax)),
                        _seg_seg_dist(a, b, (xmin, ymax), (xmin, ymin)))
            need = tr["width"] / 2.0 + MIN_CLEARANCE_PAD
            if d < need - 1e-6:
                # 椭圆焊盘按外接矩形保守，降级为警告（精确间距以 EDA DRC 为准）
                msg = "铜段 %s(%s) 距 %s%s 焊盘包围盒 %.2f < %.2f" % (
                    tr["id"], tr["net"], p["designator"], p["pin"], d, need)
                if p["shape"] == "ELLIPSE" or p["layer"] == 12:
                    warnings.append(msg)
                else:
                    errors.append(msg)
    # 6) 计划内铜段/通孔连通性（按几何接触构图，不依赖网络名）
    graph = _plan_graph(pads, tracks, vias)
    comp = _components(graph)
    node_comp = {}
    for ci, nodes in enumerate(comp):
        for n in nodes:
            node_comp[n] = ci
    # 焊盘键 -> 铜段/焊盘节点 id
    pad_node = {}
    for p in pads:
        key = p["designator"] + "." + p["pin"]
        pad_node[key] = "PAD:" + key
    for n, pins in nets.items():
        cs = {node_comp.get("PAD:" + r) for r in pins}
        if None in cs:
            errors.append("网络 %s 存在未接入几何图的引脚" % n)
        elif len(cs) != 1:
            errors.append("网络 %s 计划铜段未连成一体（%d 个连通块）" % (n, len(cs)))
        # 每个同网铜段/过孔都要挂在主连通块上
        for tr in tracks:
            if tr["net"] == n and node_comp.get("T:" + tr["id"]) != next(iter(cs)):
                errors.append("铜段 %s 未连通到网络 %s 主体" % (tr["id"], n))
        for v in vias:
            if v["net"] == n and node_comp.get("V:" + v["id"]) != next(iter(cs)):
                errors.append("过孔 %s 未连通到网络 %s 主体" % (v["id"], n))
    # 7) 必做路径（VOUT L1.2->J2.1/J3.1；GND 返回 J2.2/J3.2->C3.2/C4.2）
    required = [
        ("VOUT", "L1.2", "J2.1", "L1.2->J2.1"),
        ("VOUT", "L1.2", "J3.1", "L1.2->J3.1"),
        ("GND", "J2.2", "C3.2", "J2.2->C3.2"),
        ("GND", "J2.2", "C4.2", "J2.2->C4.2"),
        ("GND", "J3.2", "C3.2", "J3.2->C3.2"),
        ("GND", "J3.2", "C4.2", "J3.2->C4.2"),
    ]
    req_ok = {}
    for net, a, b, label in required:
        okp = node_comp.get("PAD:" + a) is not None and node_comp.get("PAD:" + a) == node_comp.get("PAD:" + b) \
              and pad_node[a] in nodes_of_net(pads, net) and pad_node[b] in nodes_of_net(pads, net)
        req_ok[label] = bool(okp)
        if not okp:
            errors.append("必做路径未连通：%s" % label)
    geom = {
        "wire_count": len(tracks), "top_tracks": sum(1 for t in tracks if t["layer"] == 1),
        "bottom_tracks": sum(1 for t in tracks if t["layer"] == 2),
        "via_count": len(vias), "pad_count": len(pads), "component_count": len(plan["placement"]),
        "net_count": len(nets), "pin_count": 25, "intentional_open": list(INTENTIONAL_OPEN_PINS),
        "required_paths": req_ok, "ok": not errors, "errors": errors, "warnings": warnings,
    }
    return geom["ok"], geom


def sch_plan_pin_net(key):
    if key in _PIN_NET:
        return _PIN_NET[key]
    if key in INTENTIONAL_OPEN_PINS:
        return None
    raise KeyError(key)


def nodes_of_net(pads, net):
    return {"PAD:%s.%s" % (p["designator"], p["pin"]) for p in pads if p.get("net") == net}


# ---------------------------------------------------------------------------
# 计划内几何连通图（用于离线自检与反例；实际 EDA 回读在 pcb_compare 中另构图）
# ---------------------------------------------------------------------------
def _segment_point_distance_ok(p, tr, extra=0.0):
    """点 p 是否落在铜段（含线宽半宽）内。"""
    d = _pt_seg_dist(p, (tr["x1"], tr["y1"]), (tr["x2"], tr["y2"]))
    return d <= tr["width"] / 2.0 + extra


def _pad_contains_point(pad, pt, extra=0.0):
    w, h = pad["size"]
    if int(pad.get("rotation", 0)) % 180 == 90:
        w, h = h, w
    dx, dy = pt[0] - pad["x"], pt[1] - pad["y"]
    if pad["shape"] == "ELLIPSE":
        rx, ry = w / 2.0 + extra, h / 2.0 + extra
        if rx <= 0 or ry <= 0:
            return False
        return (dx / rx) ** 2 + (dy / ry) ** 2 <= 1.0
    return abs(dx) <= w / 2.0 + extra and abs(dy) <= h / 2.0 + extra


def _plan_graph(pads, tracks, vias):
    """按铜几何接触构图：端点相触、轨道穿过焊盘/过孔、同网同层接触。"""
    g = {}
    def add(a, b):
        g.setdefault(a, set()).add(b)
        g.setdefault(b, set()).add(a)
    nodes = []
    for p in pads:
        nid = "PAD:%s.%s" % (p["designator"], p["pin"])
        nodes.append((nid, p))
    for v in vias:
        nodes.append(("V:" + v["id"], v))
    for t in tracks:
        nid = "T:" + t["id"]
        g.setdefault(nid, set())
        a = (t["x1"], t["y1"]); b = (t["x2"], t["y2"])
        # 焊盘/过孔（同网或通孔焊盘）
        for p in pads:
            same = (p.get("net") == t["net"])
            through_ok = (p.get("layer") == 12)  # 贯穿通孔焊盘各铜层皆可能接触，但异网不容许接触
            if not same and not through_ok:
                continue
            # 若异网且几何相交，离线检查已单独报错；这里只在同网时连边
            if not same:
                continue
            pc = (p["x"], p["y"])
            # 轨道端点落在焊盘内，或轨道穿过焊盘中心附近（焊盘作为节点整体）
            if _pad_contains_point(p, a, 0.001) or _pad_contains_point(p, b, 0.001) \
               or _pt_seg_dist(pc, a, b) <= max(p["size"]) / 2.0 + t["width"] / 2.0:
                # 保守：仅当端点命中焊盘或轨道穿过焊盘中心方圆（同网）；精确接触由实际回读/DRC 复核
                if _pad_contains_point(p, a, 0.001) or _pad_contains_point(p, b, 0.001) \
                   or _pt_seg_dist(pc, a, b) <= min(p["size"]) / 2.0 + t["width"] / 2.0:
                    add(nid, "PAD:%s.%s" % (p["designator"], p["pin"]))
        for v in vias:
            if v["net"] != t["net"]:
                continue
            if _pt_seg_dist((v["x"], v["y"]), a, b) <= t["width"] / 2.0 + 0.001:
                add(nid, "V:" + v["id"])
        # 同层同网铜段：端点/交叉/重叠接触
        for u in tracks:
            if u is t or u["net"] != t["net"] or u["layer"] != t["layer"]:
                continue
            if t["id"] < u["id"]:
                c = (u["x1"], u["y1"]); d = (u["x2"], u["y2"])
                if _seg_hit(a, b, c, d) or _pt_seg_dist(c, a, b) <= t["width"] / 2 + u["width"] / 2 \
                   or _pt_seg_dist(a, c, d) <= t["width"] / 2 + u["width"] / 2:
                    add(nid, "T:" + u["id"])
    return g


def _components(g):
    seen = set(); comps = []
    for n in g:
        if n in seen:
            continue
        stack = [n]; cur = []
        seen.add(n)
        while stack:
            x = stack.pop(); cur.append(x)
            for y in g.get(x, ()):
                if y not in seen:
                    seen.add(y); stack.append(y)
        comps.append(cur)
    return comps


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="生成 V0.4 PCB 布局/走线计划并离线自检")
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    plan = build_plan()
    ok, geom = offline_checks(plan)
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "pcb_plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
        f.write("\n")
    with open(os.path.join(args.out_dir, "pcb_geometry_report.json"), "w", encoding="utf-8") as f:
        json.dump(geom, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print("PCB 离线检查:", "PASS" if ok else "FAIL", "| 铜段 %d (顶层 %d/底层 %d) | 通孔 %d | 焊盘 %d" % (
        geom["wire_count"], geom["top_tracks"], geom["bottom_tracks"], geom["via_count"], geom["pad_count"]))
    for e in geom["errors"]:
        print("  ERR:", e)
    for w in geom["warnings"]:
        print("  WARN:", w)
    sys.exit(0 if ok else 1)
