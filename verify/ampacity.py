#!/usr/bin/env python3
"""A2 走线载流体检 —— IPC-2221 解析式核算。

用法:
    python verify/ampacity.py geo.json --current VBUS=1.0 --current VBAT=1.0
    python verify/ampacity.py geo.json --current VBUS=1.0 --dt 10 --oz 1
    python verify/ampacity.py geo.json --current VBUS=1.0 --inner

判定: 按 IPC-2221  I = k * dT^0.44 * A^0.725
    I  允许电流 (A)
    dT 允许温升 (degC)
    A  铜截面 (mil^2) = 线宽(mil) * 铜厚(mil); 1oz = 1.378 mil
    k  外层 0.048, 内层 0.024

退出码: 0 全部达标, 1 存在超标, 2 输入错误
"""
import json
import sys

K_OUTER = 0.048
K_INNER = 0.024
OZ_TO_MIL = 1.378


def required_width_mil(current, dt=10.0, oz=1.0, k=K_OUTER):
    """给定电流与允许温升，返回所需最小线宽 (mil)。"""
    area = (current / (k * dt ** 0.44)) ** (1.0 / 0.725)
    return area / (OZ_TO_MIL * oz)


def rise_c(current, width_mil, oz=1.0, k=K_OUTER):
    """给定电流与实际线宽，返回温升 (degC)。"""
    area = width_mil * OZ_TO_MIL * oz
    if area <= 0:
        return float("inf")
    return (current / (k * area ** 0.725)) ** (1.0 / 0.44)


# 1 oz 铜的方块电阻：rho=1.72e-8 ohm*m / t=34.8e-6 m = 4.94e-4 ohm/sq
SHEET_MOHM_PER_SQ = 0.494


def dc_resistance(length_mil, width_mil, oz=1.0):
    """一段铜的直流电阻 (mOhm)。

    载流够不够（温升）和压降够不够（电阻）是两件事。10 mil 跑 1 A
    温升只有 13 degC，看起来没问题，但 1.9 英寸长的同一条线是 96 mOhm，
    1 A 下压降 96 mV、损耗 96 mW。这两个数工程师都得看到。
    """
    if width_mil <= 0:
        return float("inf")
    return SHEET_MOHM_PER_SQ / oz * (length_mil / width_mil)


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    path = argv[1]
    currents = {}
    dt = 10.0
    oz = 1.0
    k = K_OUTER
    label = "outer"
    i = 2
    while i < len(argv):
        a = argv[i]
        if a == "--current" and i + 1 < len(argv):
            net, _, val = argv[i + 1].partition("=")
            if not _:
                print(f"bad --current: {argv[i + 1]}", file=sys.stderr)
                return 2
            currents[net] = float(val)
            i += 2
        elif a == "--dt" and i + 1 < len(argv):
            dt = float(argv[i + 1]); i += 2
        elif a == "--oz" and i + 1 < len(argv):
            oz = float(argv[i + 1]); i += 2
        elif a == "--inner":
            k = K_INNER; label = "inner"; i += 1
        else:
            print(f"unknown arg: {a}", file=sys.stderr)
            return 2

    with open(path, encoding="utf-8") as f:
        geo = json.load(f)
    tracks = geo.get("tracks", [])
    if not tracks:
        print("no tracks in geo file", file=sys.stderr)
        return 2

    if not currents:
        print("warning: no --current given, nothing to check", file=sys.stderr)
        return 2

    print(f"IPC-2221 {label} layer, oz={oz:g}, dT_target={dt:g}C")
    print(f"{'net':<10}{'segs':>6}{'min_w':>9}{'need':>9}{'max_dT':>9}{'fail':>7}")
    print("-" * 50)

    total_fail = 0
    details = []
    for net, cur in sorted(currents.items()):
        segs = [t for t in tracks if t.get("net") == net]
        if not segs:
            print(f"{net:<10}{'-':>6}{'no such net':>25}")
            continue
        need = required_width_mil(cur, dt, oz, k)
        widths = [t["w"] for t in segs]
        dts = [rise_c(cur, w, oz, k) for w in widths]
        fail = [t for t, w in zip(segs, widths) if w < need - 1e-9]
        total_fail += len(fail)
        print(f"{net:<10}{len(segs):>6}{min(widths):>9.1f}{need:>9.1f}{max(dts):>9.1f}{len(fail):>7}")
        for t in fail[:5]:
            details.append(
                f"  {net} w={t['w']:.0f}mil dT={rise_c(cur, t['w'], oz, k):.1f}C "
                f"({t['x1']:.0f},{t['y1']:.0f})-({t['x2']:.0f},{t['y2']:.0f}) layer={t['layer']}"
            )

    print()
    if total_fail:
        print(f"FAIL: {total_fail} segment(s) narrower than required")
        for d in details:
            print(d)
        if total_fail > len(details):
            print(f"  ... {total_fail - len(details)} more")
        return 1
    print("PASS: all checked nets within target")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
