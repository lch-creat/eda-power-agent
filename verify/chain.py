#!/usr/bin/env python3
"""A2b 分支级铜路径审计 —— 沿真实铜路径核载流，而不是按整网络。

为什么需要它
------------
按网络给定电流会把整网络的每一段都当成满载。GND 有 79 段、7481 mil，
但真正跑 1 A 的只有「8205A 的 S2 脚 → Type-C 的 GND 脚」这一条主干，
其余 17 个地焊盘只跑 mA 级。按整网络判会把它们一起判死，报出来的
欠宽段数是虚高的。反过来，如果按网络给一个偏小的电流，又会漏掉真正的
瓶颈段。正确问法是：

    这一条路径上，铜够不够过这个电流？

本脚本就是回答这个问法：给定网络、起点引脚、终点引脚、电流，
沿实际走线铜找路径，报路径长度、最窄处、欠宽累计长度、最坏温升。

用法
----
    python verify/chain.py geo.json --netlist x.net \
        --stage "VBUS:J1.A4B9>U3.4:1.0" [--stage ...] [--dt 10] [--oz 1]

    # 省略末尾的电流 = 不在给定电流下判，改为反查这条铜最多能过多少安
    python verify/chain.py geo.json --stage "GND:U5.6>J1.A1B12"

    python verify/chain.py geo.json --chain chain.json

chain.json 形如:
    {"stages": [
      {"name": "Type-C 输入 -> TP4056", "net": "VBUS",
       "from": "J1.A4B9", "to": "U3.4", "current": 1.0}
    ]}

判定档位（本脚本自定，不是 IPC 原文）
------------------------------------
    dT <= 10 C   PASS        IPC-2221 载流表常用的设计温升目标
    10 < dT <= 20 MARGINAL   超设计目标但未超基材长期可靠性余量
    dT > 20 C    FAIL        FR-4 长期温升经验上限区间

已知限制
--------
    * 只在走线铜上算，不把铺铜当导体 -> 对 GND 结论偏保守
    * 过孔只作跨层点，不核算过孔自身载流
    * 取最短路径；等长多路径时最坏情况可能更差
    * 电流由调用者给定，本脚本不推算

退出码: 0 全部 PASS/MARGINAL, 1 存在 FAIL, 2 输入错误
"""
import heapq
import json
import os
import sys

import ampacity
import geom
import netlist as nlmod

R = lambda v: round(v, 1)


def pin_pad(geo, designator, pin, comps):
    """位号+引脚名 -> 焊盘索引。

    先按「位号 + 脚号」精确找。早期版本只按脚号找、再取离器件中心最近的，
    对 L1 这种「封装原点在中间、两个脚隔 16 mm」的大电感会把脚判丢
    （离中心 669 mil > 400 mil 的门限），于是整条链路报「引脚未在 PCB 上定位」。
    """
    c = comps.get(designator)
    if c is None:
        return None
    pads = geo.get("pads", [])
    exact = [i for i, p in enumerate(pads)
             if p.get("n") == pin and (p.get("d") or p.get("des") or "") == designator]
    if len(exact) == 1:
        return exact[0]
    if exact:
        exact.sort(key=lambda i: (pads[i]["x"] - c["x"]) ** 2 + (pads[i]["y"] - c["y"]) ** 2)
        return exact[0]
    cand = [(i, p) for i, p in enumerate(pads) if p.get("n") == pin]
    if not cand:
        return None
    cand.sort(key=lambda ip: (ip[1]["x"] - c["x"]) ** 2 + (ip[1]["y"] - c["y"]) ** 2)
    i, p = cand[0]
    if ((p["x"] - c["x"]) ** 2 + (p["y"] - c["y"]) ** 2) ** 0.5 > 400:
        return None
    return i


def build_graph(geo, net):
    """按网络建图：走线在 T 接点/焊盘/过孔处切段，过孔与通孔焊盘连通两面。

    返回 (adj, node_of_pad, sweeps)，sweeps 记录每段铜的 (端点, 宽度)。
    """
    tracks = [t for t in geo.get("tracks", []) if t.get("net") == net]
    pad_ids = [i for i, p in enumerate(geo.get("pads", [])) if p.get("net") == net]
    pads = [geo["pads"][i] for i in pad_ids]
    vias = [v for v in geo.get("vias", []) if v.get("net") == net]

    adj = {}

    def edge(a, b, w, seg=None):
        adj.setdefault(a, []).append((b, w, seg))
        adj.setdefault(b, []).append((a, w, seg))

    def attach(t):
        x1, y1, x2, y2 = t["x1"], t["y1"], t["x2"], t["y2"]
        L = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        pts = [(0.0, (R(x1), R(y1))), (1.0, (R(x2), R(y2)))]
        cand = []  # (锚点x, 锚点y, 命中判定)
        for j, p in enumerate(pads):
            if p["layer"] in (t["layer"], 12):
                box = geom.pad_box(p)
                ok = geom.seg_rect_dist(t, box) <= t["w"] / 2 + geom.TOL
                cand.append((p["x"], p["y"], ok, ("pad", pad_ids[j])))
        for j, v in enumerate(vias):
            ok = geom.seg_pt_dist(x1, y1, x2, y2, v["x"], v["y"]) <= t["w"] / 2 + v["od"] / 2 + geom.TOL
            cand.append((v["x"], v["y"], ok, ("via", j)))
        for o in tracks:
            if o is t or o["layer"] != t["layer"]:
                continue
            for ox, oy in ((o["x1"], o["y1"]), (o["x2"], o["y2"])):
                ok = geom.seg_pt_dist(x1, y1, x2, y2, ox, oy) <= t["w"] / 2 + o["w"] / 2 + geom.TOL
                cand.append((ox, oy, ok, None))
        for cx, cy, ok, owner in cand:
            if L == 0 or not ok:
                continue
            s = max(0.0, min(1.0, ((cx - x1) * (x2 - x1) + (cy - y1) * (y2 - y1)) / (L * L)))
            pt = (R(x1 + s * (x2 - x1)), R(y1 + s * (y2 - y1)))
            pts.append((s, pt))
            if owner:
                edge(owner, (t["layer"],) + pt, 0.0)
        pts.sort()
        out = []
        for s, pt in pts:
            if out and abs(out[-1][0] - s) < 1e-9:
                continue
            out.append((s, pt))
        return out, L

    for t in tracks:
        pts, L = attach(t)
        for a, b in zip(pts, pts[1:]):
            d = (b[0] - a[0]) * L
            if d <= 0:
                continue
            # 每个子段单独记，避免同一段走线被切多刀时长度重复累计
            seg = {"net": net, "layer": t["layer"], "w": t["w"], "len": d,
                   "x1": a[1][0], "y1": a[1][1], "x2": b[1][0], "y2": b[1][1],
                   "src_x1": t["x1"], "src_y1": t["y1"], "src_x2": t["x2"], "src_y2": t["y2"]}
            edge((t["layer"],) + a[1], (t["layer"],) + b[1], d, seg)

    for j, p in enumerate(pads):
        if p["layer"] == 12:
            edge(("pad", pad_ids[j]), (2, R(p["x"]), R(p["y"])), 0.0)
    for j, v in enumerate(vias):
        edge(("via", j), (1, R(v["x"]), R(v["y"])), 0.0)
        edge(("via", j), (2, R(v["x"]), R(v["y"])), 0.0)
    return adj, set(pad_ids), vias


def shortest(adj, src, dst):
    """Dijkstra，返回 (长度, 路径节点表, 经过的铜段表)。"""
    if src not in adj or dst not in adj:
        return None, None, None
    dist = {src: 0.0}
    prev = {}
    pq = [(0.0, id(src), src)]
    while pq:
        d, _, u = heapq.heappop(pq)
        if d > dist.get(u, 1e18) + 1e-9:
            continue
        if u == dst:
            break
        for v, w, seg in adj.get(u, []):
            nd = d + w
            if nd < dist.get(v, 1e18) - 1e-9:
                dist[v] = nd
                prev[v] = (u, seg)
                heapq.heappush(pq, (nd, id(v), v))
    if dst not in dist:
        return None, None, None
    path, segs, cur = [], [], dst
    while cur != src:
        u, seg = prev[cur]
        path.append(cur)
        if seg is not None:
            segs.append(seg)
        cur = u
    path.append(src)
    path.reverse()
    segs.reverse()
    return dist[dst], path, segs


def audit(geo, comps, stage, dt_target, oz, bands):
    net = stage["net"]
    adj, pad_ids, vias = build_graph(geo, net)
    a = pin_pad(geo, stage["from"].split(".")[0], stage["from"].split(".")[1], comps)
    b = pin_pad(geo, stage["to"].split(".")[0], stage["to"].split(".")[1], comps)
    res = {"stage": stage, "net": net, "ok": True}
    if a is None or b is None:
        res.update(ok=False, err="引脚未在 PCB 上定位到焊盘")
        return res
    if a not in pad_ids or b not in pad_ids:
        res.update(ok=False, err="引脚不在该网络上")
        return res

    length, path, segs = shortest(adj, ("pad", a), ("pad", b))
    if length is None:
        has_pour = any(q.get("net") == net for q in geo.get("pours") or [])
        res.update(ok=False, err=(
            "该网络有铺铜，两端可能只经铺铜相连 —— 路径审计不覆盖铺铜，请用 connectivity.py"
            if has_pour else
            "该网络没有铺铜，两端在铜上确实断开了（真实断网）"))
        return res

    limit_mode = stage.get("limit") or stage.get("current") is None
    cur = max_current_mil_width(min(s["w"] for s in segs), dt_target, oz) if limit_mode \
        else float(stage["current"])
    need = ampacity.required_width_mil(cur, dt_target, oz) if not limit_mode else min(s["w"] for s in segs)
    ws = [s["w"] for s in segs]
    minw = min(ws) if ws else 0.0
    worst = ampacity.rise_c(cur, minw, oz) if minw else float("inf")
    under = [] if limit_mode else [s for s in segs if s["w"] < need - 1e-9]
    under_len = sum(s["len"] for s in under)
    narrowest = min(segs, key=lambda s: s["w"]) if segs else None
    r_mohm = sum(ampacity.dc_resistance(s["len"], s["w"], oz) for s in segs)
    nvia = sum(1 for n in path if isinstance(n[0], str) and n[0] == "via")
    layers = sorted({s["layer"] for s in segs})
    lo, hi = bands
    if limit_mode:
        worst = dt_target
        verdict = "上限 %0.2f A" % cur
    else:
        verdict = "PASS" if worst <= lo else ("MARGINAL" if worst <= hi else "FAIL")
    res.update(length=length, minw=minw, need=need, worst=worst, verdict=verdict, limit_mode=limit_mode,
               nvia=nvia, layers=layers, under_n=len(under), under_len=under_len,
               narrowest=narrowest, r_mohm=r_mohm, i=cur, path=path, segs=segs)
    return res


def max_current_mil_width(width_mil, dt=10.0, oz=1.0, k=ampacity.K_OUTER):
    """给定线宽与允许温升，反解这条铜最多能过多少安。"""
    area = width_mil * ampacity.OZ_TO_MIL * oz
    return k * dt ** 0.44 * area ** 0.725


def fmt(r, dt_target):
    st = r["stage"]
    head = f'{st.get("name") or (st["from"] + " -> " + st["to"])}'
    if not r["ok"]:
        return f'[{r["net"]}] {head}\n  未通过: {r["err"]}'
    cur_txt = "载流上限反查" if r.get("limit_mode") else ("%g A" % st["current"])
    lines = [
        f'[{r["net"]}] {head}   {st["from"]} -> {st["to"]}   {cur_txt}',
        f'  路径长 {r["length"]:.0f} mil   层 {"+".join("T" if l == 1 else "B" for l in r["layers"])}   过孔 {r["nvia"]}',
        (f'  最窄 {r["minw"]:.1f} mil / 要求 {r["need"]:.2f} mil (dT<={dt_target:g}C)   最坏温升 {r["worst"]:.1f} C'
         if not r.get("limit_mode") else
         f'  最窄 {r["minw"]:.1f} mil -> 该铜最多过 {r["i"]:.2f} A (dT<= {dt_target:g}C)'),
        f'  直流电阻 {r["r_mohm"]:.1f} mOhm   压降 {r["r_mohm"] * r["i"]:.0f} mV   损耗 {r["r_mohm"] * r["i"] ** 2:.0f} mW',
    ]
    if r.get("limit_mode"):
        pass                       # 上限反查没有「给定电流」可判宽窄
    elif r["under_n"]:
        lines.append(f'  欠宽 {r["under_n"]} 段，累计 {r["under_len"]:.0f} mil'
                     f'（占路径 {100 * r["under_len"] / r["length"]:.0f}%）')
    else:
        lines.append("  全程满足要求")
    lines.append(f'  判定 {r["verdict"]}')
    return "\n".join(lines)


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    geo_path = argv[1]
    nl_path = None
    chain_path = None
    stages = []
    dt_target, oz, bands = 10.0, 1.0, (10.0, 20.0)
    i = 2
    while i < len(argv):
        a = argv[i]
        if a == "--netlist" and i + 1 < len(argv):
            nl_path = argv[i + 1]; i += 2
        elif a == "--chain" and i + 1 < len(argv):
            chain_path = argv[i + 1]; i += 2
        elif a == "--stage" and i + 1 < len(argv):
            spec = argv[i + 1]
            name = None
            if "|" in spec:
                name, spec = spec.split("|", 1)
            # 末尾的 ":1.0" 是电流；没有这一段就是上限反查模式
            head_tail = spec.rsplit(":", 1)
            if len(head_tail) == 2:
                try:
                    float(head_tail[1]); body, cur = head_tail[0], head_tail[1]
                except ValueError:
                    body, cur = spec, ""
            else:
                body, cur = spec, ""
            net, _, ends = body.partition(":")
            f, _, t = ends.partition(">")
            st = {"name": name, "net": net, "from": f, "to": t}
            if cur.strip():
                st["current"] = float(cur)
            else:
                st["limit"] = True     # 省略电流 = 反查这条铜的载流上限
            stages.append(st)
            i += 2
        elif a == "--dt" and i + 1 < len(argv):
            dt_target = float(argv[i + 1]); bands = (dt_target, 2 * dt_target); i += 2
        elif a == "--oz" and i + 1 < len(argv):
            oz = float(argv[i + 1]); i += 2
        else:
            print(f"unknown arg: {a}", file=sys.stderr)
            return 2
    if chain_path:
        with open(chain_path, encoding="utf-8") as f:
            stages.extend(json.load(f).get("stages", []))
    if not stages:
        print("no stage given", file=sys.stderr)
        return 2

    geo = geom.load(geo_path)
    comps = {c["d"]: c for c in geo.get("comps", [])}

    if nl_path is None:
        # 默认取 geo.json 同目录的 netlist.net，仓库里每个案例都自带一份
        guess = os.path.join(os.path.dirname(os.path.abspath(geo_path)), "netlist.net")
        if os.path.exists(guess):
            nl_path = guess

    if nl_path:
        nl = nlmod.parse(nl_path)
        for s in stages:
            for side in ("from", "to"):
                d, _, pin = s[side].partition(".")
                want = nlmod.net_of(nl, d, pin)
                if want and want != s["net"]:
                    print(f'  注意: 网表里 {d}.{pin} 属于 {want}，链路声明的是 {s["net"]}',
                          file=sys.stderr)

    print(f"分支级载流审计  oz={oz:g}  dT 目标 {dt_target:g}C"
          f"  （PASS<= {bands[0]:g} / MARGINAL<= {bands[1]:g} / FAIL> {bands[1]:g}）")
    print("-" * 64)
    bad = 0
    for s in stages:
        r = audit(geo, comps, s, dt_target, oz, bands)
        print(fmt(r, dt_target))
        print()
        if not r["ok"] or r["verdict"] == "FAIL":
            bad += 1
    if bad:
        print(f"FAIL: {bad} 条链路判定不通过")
        return 1
    print("PASS: 所有链路判定通过")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
