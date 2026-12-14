#!/usr/bin/env python3
"""把网络变成实体 —— 每个网络一条可测量的档案：多长、多宽、过多少电流、还剩多少余量。

为什么要有这个
--------------
`ampacity.py` 只回答「够不够」，输出 `FAIL 153 段`。但工程师脑子里要的不是那个字，
而是一个具体的东西：**GND 这条铜，从这颗电容到那个过孔，长 1290 mil、宽 10 mil、
上面流着 1 A，温升 13.2 °C，离 10 °C 准则差 3.2 °C，压降 48 mV。**

`GND` 三个字母本身没有物理量。这个脚本把三个量合成到一条记录上：
几何（长度 / 宽度 / 层）、电流（来自 case.json 的回路电流）、余量（温升与宽度还差多少）。

输出同时给人和给图：表格给人看，`--json` 给 `overlay.py` 着色，`segments` 逐段带温升。

用法
----
    python verify/entity.py geo.json --current GND=1.0 --current VBUS=1.0
    python verify/entity.py geo.json            # 同目录有 case.json 时自动取电流
    python verify/entity.py geo.json --json entity.json --dt 10 --oz 1

退出码: 0 全部有余量, 1 存在超出主门限的实体, 2 输入错误
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ampacity import required_width_mil, rise_c, dc_resistance, SHEET_MOHM_PER_SQ  # noqa: E402

TIER_DT = 20.0  # 第二档门限：≤10 达标、≤20 临界、>20 不合格


def load_currents(path, geo_path, cli):
    cur = dict(cli)
    if cur:
        return cur
    p = os.path.join(os.path.dirname(os.path.abspath(geo_path)), "case.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f).get("currents", {}) or {}
    return {}


def tier_of(dt, dt_ok, has_current):
    if not has_current:
        return "NO_CURRENT"
    if dt <= dt_ok + 1e-9:
        return "OK"
    if dt <= TIER_DT + 1e-9:
        return "MARGINAL"
    return "FAIL"


def build(geo, currents, dt_ok, oz, inner):
    k = 0.024 if inner else 0.048
    tracks = geo.get("tracks") or []
    vias = geo.get("vias") or []
    by_net = {}
    for idx, t in enumerate(tracks):
        by_net.setdefault(t.get("net") or "", []).append((idx, t))

    names = sorted(set(by_net) | set(currents))
    nets, segments = [], []
    for name in names:
        segs = by_net.get(name, [])
        i = currents.get(name)
        has = i is not None
        widths = [s["w"] for _, s in segs] or [0.0]
        length = 0.0
        res = 0.0
        dts = []
        for idx, s in segs:
            L = ((s["x2"] - s["x1"]) ** 2 + (s["y2"] - s["y1"]) ** 2) ** 0.5
            length += L
            res += dc_resistance(L, s["w"], oz) if s["w"] > 0 else float("inf")
            d = rise_c(i, s["w"], oz, k) if (has and s["w"] > 0) else 0.0
            dts.append(d)
            segments.append({
                "idx": idx,
                "net": name, "x1": s["x1"], "y1": s["y1"], "x2": s["x2"], "y2": s["y2"],
                "w": s["w"], "layer": s.get("layer"),
                "len": round(L, 1),
                # 该段自己的压降：段与段之间可以直接比（同一网络同一电流），
                # 「这 80 段里哪几段吃掉了大部分压降」只能逐段看才看得出来。
                "drop": (round(i * dc_resistance(L, s["w"], oz), 2)
                         if (has and s["w"] > 0) else None),
                "dt": round(d, 2) if has else None,
                "tier": tier_of(d, dt_ok, has),
            })
        max_dt = max(dts) if (has and dts) else None
        need = required_width_mil(i, dt_ok, oz, k) if has else None
        # 最窄的那一段：网络级结论必须落在「一段具体的铜」上，
        # 不能落在「整个网络」上 —— 电流走导线，不走网络名。
        narrow = None
        if segs:
            iw, st = min(segs, key=lambda p: (p[1]["w"], -((p[1]["x2"] - p[1]["x1"]) ** 2
                                                           + (p[1]["y2"] - p[1]["y1"]) ** 2)))
            L = ((st["x2"] - st["x1"]) ** 2 + (st["y2"] - st["y1"]) ** 2) ** 0.5
            narrow = {"x1": st["x1"], "y1": st["y1"], "x2": st["x2"], "y2": st["y2"],
                      "w": st["w"], "len": round(L, 1),
                      "idx": iw}
        longest = max((((s["x2"] - s["x1"]) ** 2 + (s["y2"] - s["y1"]) ** 2) ** 0.5
                       for _, s in segs), default=0.0)
        nets.append({
            "net": name,
            "current": i,
            "segs": len(segs),
            # 下面三个是「把该网络所有段加起来」的合成量，**没有物理意义**：
            # 没有电流流经全部 7480 mil。留着只为核对，一律不许当结论用。
            "sum_len_mil": round(length, 1),
            "sum_r_mohm": round(res, 2) if res != float("inf") else None,
            "sum_drop_mv": round(i * res, 2) if (has and i is not None and res != float("inf")) else None,
            "narrowest": narrow,
            "longest_seg_mil": round(longest, 1),
            "min_w": min(widths),
            "max_w": max(widths),
            "max_dt": round(max_dt, 2) if max_dt is not None else None,
            "need": round(need, 2) if need else None,
            "width_margin": round(min(widths) - need, 2) if need else None,
            "dt_margin": round(dt_ok - max_dt, 2) if max_dt is not None else None,
            "tier": tier_of(max_dt or 0.0, dt_ok, has),
            "layers": sorted({s.get("layer") for _, s in segs if s.get("layer") is not None}),
            "vias": len([v for v in vias if v.get("net") == name]),
            "nets_of_pours": len([q for q in (geo.get("pours") or []) if q.get("net") == name]),
        })
    return {"dt_ok": dt_ok, "oz": oz, "inner": bool(inner), "nets": nets, "segments": segments}


def report(ent, geo):
    nets = ent["nets"]
    cur = [n for n in nets if n["tier"] != "NO_CURRENT"]
    print(f"实体清单 · IPC-2221 {'内层' if ent['inner'] else '外层'} / {ent['oz']:g} oz / "
          f"主门限 ΔT={ent['dt_ok']:g}°C（临界档 ≤{TIER_DT:g}°C）")
    print("板 %.0f × %.0f mil，%d 网络、%d 段铜"
          % (geo["board"]["w"], geo["board"]["h"], len(nets), len(geo.get("tracks") or [])))
    print()
    print("电流走的是「段」，不是「网络」：下表每行给的是该网络里**最窄的那一段**，")
    print("不是全网平均 —— 平均会把瓶颈抹平。全网络的长度之和没有物理意义，一律不进表。")
    print()
    hdr = (f"{'网络':<10}{'电流':>6}{'段':>4}{'最窄':>6}{'需宽':>7}{'宽余':>7}"
           f"{'温升':>7}{'温余':>7}{'最长段':>8}{'档':>9}   最窄段位置")
    print(hdr)
    print("-" * (len(hdr) + 14))
    for n in sorted(cur, key=lambda x: (x["dt_margin"] if x["dt_margin"] is not None else 0)):
        nr = n["narrowest"] or {}
        pos = f"({nr.get('x1', 0):.0f},{nr.get('y1', 0):.0f}) 长 {nr.get('len', 0):.0f} mil" if nr else "-"
        print(f"{n['net']:<10}{n['current']:>6.2f}{n['segs']:>4}{n['min_w']:>6.1f}"
              f"{(n['need'] or 0):>7.1f}{(n['width_margin'] or 0):>7.2f}"
              f"{(n['max_dt'] or 0):>7.1f}{(n['dt_margin'] or 0):>7.1f}"
              f"{n['longest_seg_mil']:>8.0f}{n['tier']:>9}   {pos}")
    print("\n要「这条回路压降多少」，用 verify/chain.py 按引脚走真实路径 —— 串联相加的才是压降。")
    print("把整个网络的段加起来（本表不列）会高估：案例 1 的 GND 上界 370 mV，真实路径 95 mV/路。")
    rest = [n for n in nets if n["tier"] == "NO_CURRENT" and n["segs"]]
    if rest:
        print(f"\n未给电流的网络 {len(rest)} 个（不判载流）："
              + "、".join(n["net"] or "(空)" for n in rest[:12])
              + ("…" if len(rest) > 12 else ""))
    worst = [n for n in cur if n["tier"] == "FAIL"]
    marg = [n for n in cur if n["tier"] == "MARGINAL"]
    print()
    if worst:
        print(f"FAIL: {len(worst)} 个网络温升超过 {TIER_DT:g}°C —— "
              + "、".join(n["net"] for n in worst))
    if marg:
        print(f"MARGINAL: {len(marg)} 个网络在 {ent['dt_ok']:g}~{TIER_DT:g}°C 之间 —— "
              + "、".join(f"{n['net']}({n['max_dt']:.1f}°C, 宽距 {n['width_margin']:+.2f} mil)" for n in marg))
    if not worst and not marg:
        print("PASS: 所有给定电流的网络均在主门限内")
    return 1 if worst else 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    # 不能用「非 -- 开头就是位置参数」的取法：--json 的取值也是非 -- 开头的文件名，
    # 会被一起收进来当成第二个 geo 路径（实测直接 unknown arg）。
    geo_path = argv[1]
    with open(geo_path, encoding="utf-8") as f:
        geo = json.load(f)

    dt_ok, oz, inner, json_out = 10.0, 1.0, False, None
    cli = {}
    i = 2
    while i < len(argv):
        a = argv[i]
        if a == "--current" and i + 1 < len(argv):
            net, _, val = argv[i + 1].partition("=")
            if not _:
                print(f"bad --current: {argv[i + 1]}", file=sys.stderr)
                return 2
            cli[net] = float(val); i += 2
        elif a == "--dt" and i + 1 < len(argv):
            dt_ok = float(argv[i + 1]); i += 2
        elif a == "--oz" and i + 1 < len(argv):
            oz = float(argv[i + 1]); i += 2
        elif a == "--inner":
            inner = True; i += 1
        elif a == "--json" and i + 1 < len(argv):
            json_out = argv[i + 1]; i += 2
        else:
            print(f"unknown arg: {a}", file=sys.stderr)
            return 2

    currents = load_currents(geo_path, geo_path, cli)
    if not currents:
        print("没有电流清单：命令行没给 --current，同目录也没有 case.json", file=sys.stderr)
        return 2

    ent = build(geo, currents, dt_ok, oz, inner)
    rc = report(ent, geo)
    if json_out:
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(ent, f, ensure_ascii=False, indent=1)
        print(f"\n已写 {json_out}（{len(ent['segments'])} 段带温升，供 overlay.py --entity 着色）")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
