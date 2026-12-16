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

输入校验: 未知网络、NaN/inf、负电流、非正铜厚/温升目标、空值都报
  `ERROR [编号] 字段：原因` + `建议：...` 并退出 2（不计算、不打印 PASS）。
  0 A 明示为无负载，正常参与输出。

退出码: 0 全部达标, 1 存在超目标段, 2 输入错误 / 证据不足
"""
import sys

from verr import (
    InputError, MultiInputError, print_input_errors, print_undetermined,
    load_json_file, finite_number, positive, parse_current_spec, parse_currents,
    check_net_has_tracks, E_ARG_VALUE, E_DT, E_OZ, E_NO_CURRENT,
)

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


def parse_command_line(argv):
    """解析命令行，返回 (geo_path, [(net, raw)], dt_raw, oz_raw, inner)。"""
    path = argv[1]
    specs = []
    dt_raw, oz_raw, inner = "10", "1", False
    i = 2
    while i < len(argv):
        a = argv[i]
        if a == "--current":
            if i + 1 >= len(argv):
                raise InputError(E_ARG_VALUE, "--current", "参数后面缺少 网络=电流",
                                 "示例：--current VBUS=1.0")
            specs.append(parse_current_spec(argv[i + 1]))
            i += 2
        elif a == "--dt":
            if i + 1 >= len(argv):
                raise InputError(E_ARG_VALUE, "--dt", "参数后面缺少温升目标(°C)", "示例：--dt 10")
            dt_raw = argv[i + 1]
            i += 2
        elif a == "--oz":
            if i + 1 >= len(argv):
                raise InputError(E_ARG_VALUE, "--oz", "参数后面缺少铜厚(oz)", "示例：--oz 1")
            oz_raw = argv[i + 1]
            i += 2
        elif a == "--inner":
            inner = True
            i += 1
        else:
            raise InputError(E_ARG_VALUE, "argv", f"未知参数：{a}",
                             "可用参数：--current 网络=电流 / --dt / --oz / --inner。")
    return path, specs, dt_raw, oz_raw, inner


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    try:
        geo_path, specs, dt_raw, oz_raw, inner = parse_command_line(argv)
        dt = positive(dt_raw, "--dt", E_DT, "温升目标(°C)")
        oz = positive(oz_raw, "--oz", E_OZ, "铜厚(oz)")
        geo = load_json_file(geo_path, "geo")
        currents = parse_currents(specs, geo)
        if not currents:
            raise InputError(E_NO_CURRENT, "--current", "没有给任何电流",
                             "示例：--current VBUS=1.0，或在案例目录放 case.json 由 report.py 注入。")
        # 先分类：有走线的网络可评估；只有铺铜/焊盘/过孔的网络证据不足。
        # 未定项不能让我们提前退出而丢掉可评估网络里已经发现的超限结果。
        eval_nets, unds = [], []
        for net in sorted(currents):
            u = check_net_has_tracks(geo, net, f"--current {net}")
            if u:
                unds.append(u)
            else:
                eval_nets.append(net)
    except InputError as e:
        print_input_errors(e)
        return 2

    k = K_INNER if inner else K_OUTER
    label = "inner" if inner else "outer"
    tracks = geo.get("tracks") or []

    print(f"IPC-2221 {label} layer, oz={oz:g}, dT_target={dt:g}C")
    print(f"{'net':<10}{'segs':>6}{'min_w':>9}{'need':>9}{'max_dT':>9}{'fail':>7}")
    print("-" * 50)

    total_fail = 0
    zero_load = []
    details = []
    for net in eval_nets:
        cur = currents[net]
        segs = [t for t in tracks if t.get("net") == net]
        if cur == 0:
            zero_load.append(net)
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
    if zero_load:
        print(f"无负载网络（0 A，仅列几何，不判载流）：{'、'.join(zero_load)}")
    over = total_fail > 0
    if over:
        print(f"FAIL: {total_fail} segment(s) narrower than required")
        for d in details:
            print(d)
        if total_fail > len(details):
            print(f"  ... {total_fail - len(details)} more")
    if unds:
        print_undetermined(unds)
        if over:
            print(f"注：上列 {total_fail} 段超限来自 {len(eval_nets)} 个可评估网络；"
                  f"另有 {len(unds)} 个网络未定，整体退出 2（已知超限不因未定项而消失）。")
        return 2
    if over:
        return 1
    if len(zero_load) == len(eval_nets):
        print("无负载: 给定网络电流均为 0 A，仅列几何，未判载流是否达标（0 A 表示无负载）")
        return 0
    print("PASS: all checked nets within target")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
