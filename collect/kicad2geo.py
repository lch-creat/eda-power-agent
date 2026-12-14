#!/usr/bin/env python3
"""从 KiCad 的 .kicad_pcb 直接重建 geo.json —— 不打开 KiCad。

为什么要有这个
--------------
`eproj2geo.py` 只能读嘉立创 EDA 的 v1 工程（.epro / 备份 .zip）。
但开源硬件的主流格式是 KiCad，GitHub 上的开源电源板几乎全是 `.kicad_pcb`。
要证明这套东西是「通用的」而不是「只会看嘉立创的板」，采集层必须多一条腿。

.kicad_pcb 是 S 表达式纯文本，比 .epcb 好啃：网络名直接写在焊盘上，不靠外部映射表。

    (kicad_pcb (version …)
      (layers (0 F.Cu signal) (31 B.Cu signal) …)
      (net 0 "") (net 1 "VCC") …                     ← 网络号 → 网络名
      (segment (start x y) (end x y) (width w) (layer "F.Cu") (net 1))
      (via (at x y) (size d) (drill h) (layers "F.Cu" "B.Cu") (net 1))
      (zone (net 1) (net_name "VCC") (layer "F.Cu")
            (polygon (pts (xy …) …)) (filled_polygon (layer "F.Cu") (pts …)))
      (module Lib:Name (layer "F.Cu") (at x y [rot])
        (fp_text reference "R1" …)
        (pad "1" smd rect (at dx dy [rot]) (size w h) (layers "F.Cu" …) (net 1 "VCC"))))

层号约定（与 geo.json 其余部分一致）
------------------------------------
    1 = F.Cu（顶层）      2 = B.Cu（底层）
    3、4… = 内层（In1.Cu、In2.Cu…按 KiCad 层顺序）
    12 = 通孔焊盘，表示「贯穿所有铜层」

单位 mm → mil（×39.3701）；y 轴翻成向上，再整体平移让板框左下角落原点，
与 `eproj2geo.py` 输出同一套坐标，下游 bounds / connectivity / chain 不用改。

用法
----
    python collect/kicad2geo.py board.kicad_pcb -o geo.json
    python collect/kicad2geo.py board.kicad_pcb --info      # 只看有几层、几网
"""
import json
import math
import sys

MM2MIL = 39.3700787


# ---------------------------------------------------------------- S 表达式
def tokenize(s):
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in " \t\r\n":
            i += 1
        elif c == "(" or c == ")":
            yield c
            i += 1
        elif c == '"':
            j = i + 1
            buf = []
            while j < n:
                if s[j] == "\\" and j + 1 < n:
                    buf.append(s[j + 1])
                    j += 2
                elif s[j] == '"':
                    break
                else:
                    buf.append(s[j])
                    j += 1
            yield ("str", "".join(buf))
            i = j + 1
        else:
            j = i
            while j < n and s[j] not in ' \t\r\n()"':
                j += 1
            yield ("atom", s[i:j])
            i = j


def parse(s):
    """把整份文件解析成嵌套 list。顶层只有一个 (kicad_pcb …)。"""
    stack = [[]]
    for tok in tokenize(s):
        if tok == "(":
            stack.append([])
        elif tok == ")":
            node = stack.pop()
            stack[-1].append(node)
        else:
            kind, val = tok
            stack[-1].append(val)
    return stack[0][0]


def head(node):
    return node[0] if isinstance(node, list) and node and isinstance(node[0], str) else None


def kids(node, name):
    return [c for c in node[1:] if isinstance(c, list) and head(c) == name]


def kid(node, name):
    got = kids(node, name)
    return got[0] if got else None


def nums(node, skip=1):
    out = []
    for v in node[skip:]:
        if isinstance(v, list):
            break
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            continue
    return out


COPPER_TYPES = ("signal", "power", "mixed", "jumper")


def layer_map(root):
    """KiCad 层 → geo 层号。顶层=1，底层=2，内层从 3 起。

    这里踩过两次坑，两种坑都必须覆盖：

    1. 层名可能被改（MPPT 那块板叫 Top / GND / 3V3 / Bottom），
       认不到 "F.Cu" 这三个字，只能靠 **顺序** 判：铜层里第一个是顶层、
       最后一个是底层、中间的是内层。
    2. 层号会随版本变。KiCad 5 里 B.Cu 是 31，KiCad 9 里是 2。
       所以层号只能当排序依据，不能当身份。
    """
    node = kid(root, "layers")
    entries = []
    if node:
        for c in node[1:]:
            if not isinstance(c, list) or len(c) < 2:
                continue
            try:
                idx = int(float(c[0]))
            except (TypeError, ValueError):
                continue
            name = c[1] if isinstance(c[1], str) else ""
            typ = c[2] if len(c) > 2 and isinstance(c[2], str) else ""
            if typ in COPPER_TYPES or name.endswith(".Cu"):
                entries.append((idx, name, typ))
    if not entries:
        return {"F.Cu": 1, "B.Cu": 2}, {0: 1, 31: 2}

    lm, idxs = {}, {}
    canonical = all(n.endswith(".Cu") for _, n, _ in entries)
    if canonical:
        order = [n for _, n, _ in sorted(entries)]          # 按层号排
        for name in order:
            lm[name] = 1 if name == "F.Cu" else (2 if name == "B.Cu" else None)
        inner = 3
        for name in order:
            if lm.get(name) is None:
                lm[name] = inner
                inner += 1
    else:
        order = sorted(entries)
        for k, (idx, name, _typ) in enumerate(order):
            lm[name] = 1 if k == 0 else (2 if k == len(order) - 1 else 3 + k - 1)
    for idx, name, _typ in entries:
        idxs[idx] = lm[name]
    return lm, idxs


# ---------------------------------------------------------------- 几何小工具
def rot(x, y, deg):
    if not deg:
        return x, y
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return x * ca - y * sa, x * sa + y * ca


def arc_points(start, mid, end, seg=8):
    """三点圆弧离散成折线。KiCad 的 track/Edge.Cuts 弧只给三点。"""
    (x1, y1), (x2, y2), (x3, y3) = start, mid, end
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-9:
        return [start, end]
    ux = ((x1 ** 2 + y1 ** 2) * (y2 - y3) + (x2 ** 2 + y2 ** 2) * (y3 - y1)
          + (x3 ** 2 + y3 ** 2) * (y1 - y2)) / d
    uy = ((x1 ** 2 + y1 ** 2) * (x3 - x2) + (x2 ** 2 + y2 ** 2) * (x1 - x3)
          + (x3 ** 2 + y3 ** 2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1 = math.atan2(y1 - uy, x1 - ux)
    am = math.atan2(y2 - uy, x2 - ux)
    a3 = math.atan2(y3 - uy, x3 - ux)
    # 走哪一边：mid 在 start→end 的哪一侧
    def norm(a):
        while a < 0:
            a += 2 * math.pi
        return a
    d3 = norm(a3 - a1)
    dm = norm(am - a1)
    sweep = d3 if dm <= d3 else d3 - 2 * math.pi
    pts = []
    for k in range(seg + 1):
        a = a1 + sweep * k / seg
        pts.append((ux + r * math.cos(a), uy + r * math.sin(a)))
    return pts


def arc_center_sweep(center, startpt, sweep_deg, seg=8):
    """KiCad 5 的弧只有「圆心 + 弧起点 + 扫角」，没有中点。"""
    cx, cy = center
    sx, sy = startpt
    r = math.hypot(sx - cx, sy - cy)
    a0 = math.atan2(sy - cy, sx - cx)
    pts = []
    for k in range(seg + 1):
        a = a0 + math.radians(sweep_deg) * k / seg
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def arc_from(node, seg=8):
    """统一取圆弧折线：KiCad 6+ 给 start/mid/end，KiCad 5 给 圆心/起点/扫角。"""
    s, m, e = kid(node, "start"), kid(node, "mid"), kid(node, "end")
    if s and m and e:
        return arc_points(tuple(nums(s)), tuple(nums(m)), tuple(nums(e)), seg)
    ang = kid(node, "angle")
    if s and e and ang:
        v = nums(ang)
        if v:
            return arc_center_sweep(tuple(nums(s)), tuple(nums(e)), v[0], seg)
    return None


def chain_loop(segs, tol=0.05):
    """把一堆线段首尾相接拼成闭合环，返回点数最多的那个环。"""
    key = lambda p: (round(p[0] / tol), round(p[1] / tol))
    adj = {}
    for a, b in segs:
        adj.setdefault(key(a), []).append((a, b))
        adj.setdefault(key(b), []).append((b, a))
    best = []
    used = set()
    for start_k in list(adj):
        if len(adj[start_k]) != 2:
            continue
        loop, cur, prev = [], start_k, None
        while True:
            nxt = None
            for a, b in adj[cur]:
                if (key(a), key(b)) in used:
                    continue
                nxt = b
                used.add((key(a), key(b)))
                used.add((key(b), key(a)))
                break
            if nxt is None:
                break
            loop.append(nxt)
            cur = key(nxt)
            if cur == start_k:
                break
        if len(loop) > len(best):
            best = loop
    return best


# ---------------------------------------------------------------- 主流程
def load(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return parse(f.read())


def board_outline(root, lm):
    """从 Edge.Cuts 上收集线段，拼成板框。拼不出来就退回所有铜的包围盒。"""
    segs = []
    for node in root[1:]:
        h = head(node)
        if not h or not h.startswith("gr_"):
            continue
        lay = kid(node, "layer")
        if not lay or len(lay) < 2 or lay[1] != "Edge.Cuts":
            continue
        if h == "gr_line":
            s, e = kid(node, "start"), kid(node, "end")
            if s and e:
                segs.append((tuple(nums(s)), tuple(nums(e))))
        elif h == "gr_rect":
            s, e = kid(node, "start"), kid(node, "end")
            if s and e:
                (x1, y1), (x2, y2) = nums(s), nums(e)
                corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
                segs += [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
        elif h == "gr_arc":
            pts = arc_from(node)
            if pts:
                segs += [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        elif h == "gr_circle":
            c, e = kid(node, "center"), kid(node, "end")
            if c and e:
                cx, cy = nums(c)
                ex, ey = nums(e)
                r = math.hypot(ex - cx, ey - cy)
                pts = [(cx + r * math.cos(2 * math.pi * k / 24),
                        cy + r * math.sin(2 * math.pi * k / 24)) for k in range(24)]
                segs += [(pts[i], pts[(i + 1) % 24]) for i in range(24)]
    loop = chain_loop(segs)
    return loop


def convert(root, want_info=False):
    lm, _idx = layer_map(root)
    nets = {}
    for node in kids(root, "net"):
        v = nums(node)
        if len(v) >= 1 and len(node) >= 3:
            nets[int(v[0])] = node[2]

    info = {"layers": lm, "nets": len(nets), "modules": 0, "pads": 0,
            "segments": 0, "arcs": 0, "vias": 0, "zones": 0}

    # ---- 板框（先按 mm 原样收集，最后统一翻 y）
    outline_pts = board_outline(root, lm)

    pads_out, comps_out = [], []

    def add_pad(mod, pad, mpos, mrot):
        num = pad[1] if len(pad) > 1 and not isinstance(pad[1], list) else ""
        at = kid(pad, "at")
        if not at:
            return
        v = nums(at)
        px, py = (v + [0, 0])[:2]
        prot = v[2] if len(v) > 2 else 0.0
        # KiCad 的角度是「屏幕上逆时针」，而它的坐标是 y 向下。
        # 换算到数学坐标系（y 向上）时方向相反，所以这里取负角。
        rx, ry = rot(px, py, -mrot)
        x, y = mpos[0] + rx, mpos[1] + ry
        size = kid(pad, "size")
        sw, sh = (nums(size) + [0, 0])[:2] if size else (0, 0)
        drill = kid(pad, "drill")
        hole = None
        if drill:
            dv = nums(drill)
            if dv:
                hole = ["ROUND", dv[0]]
        shape = (pad[2] if len(pad) > 2 and isinstance(pad[2], str) else "rect").lower()
        absang = (mrot + prot) % 360
        w, h = sw, sh
        if shape in ("rect", "roundrect", "oval") and 45 < absang % 180 < 135:
            w, h = sh, sw
        lay_node = kid(pad, "layers")
        lnames = [c for c in (lay_node[1:] if lay_node else []) if isinstance(c, str)]
        # "*.Cu" 表示所有铜层（KiCad 6+ 的通孔焊盘就这么写）
        if hole or "*.Cu" in lnames:
            layer = 12
        else:
            cu = [ln for ln in lnames if ln in lm]
            layer = lm[cu[0]] if cu else 1
        net = kid(pad, "net")
        netname = ""
        if net:
            if len(net) >= 3:
                netname = net[2]
            elif len(net) >= 2:
                try:
                    netname = nets.get(int(float(net[1])), "")
                except (TypeError, ValueError):
                    netname = ""
        shp = "ELLIPSE" if shape == "circle" else ("OVAL" if shape == "oval" else "RECT")
        pads_out.append({
            "d": mod.get("ref", ""), "n": str(num), "x": x, "y": y,
            "net": netname or "", "layer": layer,
            "shape": [shp, w, h, 0], "hole": hole,
        })
        info["pads"] += 1

    for mod in root[1:]:
        h = head(mod)
        if h not in ("module", "footprint"):
            continue
        at = kid(mod, "at")
        if not at:
            continue
        v = nums(at)
        mx, my = (v + [0, 0])[:2]
        mrot = v[2] if len(v) > 2 else 0.0
        ref = ""
        for t in kids(mod, "fp_text"):          # KiCad 5： (fp_text reference "R1" …)
            if len(t) > 2 and t[1] == "reference":
                ref = t[2]
                break
        if not ref:                              # KiCad 6+： (property "Reference" "R1" …)
            for t in kids(mod, "property"):
                if len(t) > 2 and t[1] == "Reference":
                    ref = t[2]
                    break
        if ref and not ref.startswith("#"):
            comps_out.append({"d": ref, "x": mx, "y": my, "rot": mrot})
        info["modules"] += 1
        for pad in kids(mod, "pad"):
            add_pad({"ref": ref}, pad, (mx, my), mrot)

    tracks = []
    for node in root[1:]:
        h = head(node)
        if h == "segment":
            lay, net = kid(node, "layer"), kid(node, "net")
            s, e, w = kid(node, "start"), kid(node, "end"), kid(node, "width")
            if not (lay and s and e):
                continue
            lname = lay[1] if len(lay) > 1 else ""
            if lname not in lm:
                continue
            nv = nums(net) if net else []
            tracks.append({
                "net": nets.get(int(nv[0]), "") if nv else "",
                "layer": lm[lname],
                "x1": nums(s)[0], "y1": nums(s)[1],
                "x2": nums(e)[0], "y2": nums(e)[1],
                "w": nums(w)[0] if w else 0.25,
            })
            info["segments"] += 1
        elif h == "arc":
            lay, net = kid(node, "layer"), kid(node, "net")
            s, e = kid(node, "start"), kid(node, "end")
            w = kid(node, "width")
            if not (lay and s and e):
                continue
            lname = lay[1] if len(lay) > 1 else ""
            if lname not in lm:
                continue
            pts = arc_from(node)
            if not pts:
                continue
            nv = nums(net) if net else []
            nname = nets.get(int(nv[0]), "") if nv else ""
            ww = nums(w)[0] if w else 0.25
            for i in range(len(pts) - 1):
                tracks.append({"net": nname, "layer": lm[lname],
                               "x1": pts[i][0], "y1": pts[i][1],
                               "x2": pts[i + 1][0], "y2": pts[i + 1][1], "w": ww})
            info["arcs"] += 1

    vias_out = []
    for node in kids(root, "via"):
        at, size, drill, net = kid(node, "at"), kid(node, "size"), kid(node, "drill"), kid(node, "net")
        if not at:
            continue
        v = nums(at)
        nv = nums(net) if net else []
        vias_out.append({
            "x": v[0], "y": v[1],
            "od": nums(size)[0] if size else 0.6,
            "hole": nums(drill)[0] if drill else 0.3,
            "net": nets.get(int(nv[0]), "") if nv else "",
        })
        info["vias"] += 1

    pours_out = []
    for zone in kids(root, "zone"):
        nm = kid(zone, "net_name")
        nn = nm[1] if nm and len(nm) > 1 else ""
        if not nn:                                  # 少数 zone 只给网络号
            nid = kid(zone, "net")
            if nid and len(nid) > 1:
                try:
                    nn = nets.get(int(float(nid[1])), "")
                except (TypeError, ValueError):
                    nn = ""
        zlay = kid(zone, "layer")
        zname = zlay[1] if zlay and len(zlay) > 1 else None
        # 多层的 zone 用 (layers "F.Cu" "B.Cu") 写；也有 zone 两层都不写、
        # 只在 filled_polygon 上带层（BMS 的 /CHG+ /PACK+ 就是这种）。
        multi = [c for c in (kid(zone, "layers") or [])[1:] if isinstance(c, str)]
        names = [zname] if zname in lm else [n for n in multi if n in lm]
        if not names:
            names = [None]                          # 交给 filled_polygon 自己给
        filled = kids(zone, "filled_polygon")
        for fp in (filled or [zone]):
            flay = kid(fp, "layer")
            lname = flay[1] if flay and len(flay) > 1 and flay[1] in lm else None
            pts_node = kid(fp, "polygon") or kid(fp, "pts")
            if pts_node is not None and head(pts_node) == "polygon":
                pts_node = kid(pts_node, "pts")
            if pts_node is None:
                continue
            xy = [(nums(p)[0], nums(p)[1]) for p in kids(pts_node, "xy") if len(nums(p)) >= 2]
            if len(xy) < 3:
                continue
            for lay_name in ([lname] if lname else names):
                if lay_name in lm:
                    pours_out.append({"net": nn, "layer": lm[lay_name], "pts": xy})
        info["zones"] += 1

    return {"outline": outline_pts, "pads": pads_out, "comps": comps_out,
            "tracks": tracks, "vias": vias_out, "pours": pours_out, "info": info,
            "layers": lm}


def finalize(res):
    """mm → mil，y 翻成向上，平移板框左下角到原点。"""
    def sc(v):
        return v * MM2MIL

    for p in res["pads"]:
        p["x"], p["y"] = sc(p["x"]), sc(p["y"])
        p["shape"] = [p["shape"][0], sc(p["shape"][1]), sc(p["shape"][2]), p["shape"][3]]
        if p["hole"]:
            p["hole"] = [p["hole"][0]] + [sc(v) for v in p["hole"][1:]]
    for t in res["tracks"]:
        t["x1"], t["y1"], t["x2"], t["y2"], t["w"] = (
            sc(t["x1"]), sc(t["y1"]), sc(t["x2"]), sc(t["y2"]), sc(t["w"]))
    for v in res["vias"]:
        v["x"], v["y"], v["od"], v["hole"] = sc(v["x"]), sc(v["y"]), sc(v["od"]), sc(v["hole"])
    for c in res["comps"]:
        c["x"], c["y"] = sc(c["x"]), sc(c["y"])
    for q in res["pours"]:
        q["pts"] = [[sc(x), sc(y)] for x, y in q["pts"]]
    outline = [[sc(x), sc(y)] for x, y in res["outline"]]

    # KiCad 的 y 向下，这里翻成向上
    for p in res["pads"]:
        p["y"] = -p["y"]
    for t in res["tracks"]:
        t["y1"], t["y2"] = -t["y1"], -t["y2"]
    for v in res["vias"]:
        v["y"] = -v["y"]
    for c in res["comps"]:
        c["y"] = -c["y"]
    for q in res["pours"]:
        q["pts"] = [[x, -y] for x, y in q["pts"]]
    outline = [[x, -y] for x, y in outline]

    if not outline:
        pts = [(t["x1"], t["y1"]) for t in res["tracks"]] + [(p["x"], p["y"]) for p in res["pads"]]
        if not pts:
            raise SystemExit("板框和铜都没有，读不出东西")
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        outline = [[min(xs), min(ys)], [max(xs), min(ys)],
                   [max(xs), max(ys)], [min(xs), max(ys)]]

    xs = [p[0] for p in outline]
    ys = [p[1] for p in outline]
    dx, dy = min(xs), min(ys)
    for p in res["pads"]:
        p["x"] -= dx; p["y"] -= dy
    for t in res["tracks"]:
        t["x1"] -= dx; t["x2"] -= dx; t["y1"] -= dy; t["y2"] -= dy
    for v in res["vias"]:
        v["x"] -= dx; v["y"] -= dy
    for c in res["comps"]:
        c["x"] -= dx; c["y"] -= dy
    for q in res["pours"]:
        q["pts"] = [[x - dx, y - dy] for x, y in q["pts"]]
    outline = [[x - dx, y - dy] for x, y in outline]

    xs = [p[0] for p in outline]
    ys = [p[1] for p in outline]
    return {
        "board": {"w": max(xs) - min(xs), "h": max(ys) - min(ys)},
        "outline": [{"polygon": [v for xy in outline + outline[:1] for v in xy]}],
        "nLayers": len(res["layers"]),
        "layers": {str(v): k for k, v in res["layers"].items()},
        "nPads": len(res["pads"]), "pads": res["pads"],
        "nTracks": len(res["tracks"]), "tracks": res["tracks"],
        "nVias": len(res["vias"]), "vias": res["vias"],
        "strs": [],
        "comps": res["comps"],
        "pours": res["pours"],
    }


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("-")]
    if not args:
        print(__doc__)
        return 2
    path = args[0]
    out = None
    if "-o" in argv:
        out = argv[argv.index("-o") + 1]
    root = load(path)
    if head(root) != "kicad_pcb":
        print("这不是 kicad_pcb 文件（顶层不是 kicad_pcb）", file=sys.stderr)
        return 2
    res = convert(root)
    geo = finalize(res)
    i = res["info"]
    print("板 %.1f x %.1f mil（%.1f x %.1f mm）  铜层 %d"
          % (geo["board"]["w"], geo["board"]["h"],
             geo["board"]["w"] / MM2MIL, geo["board"]["h"] / MM2MIL, geo["nLayers"]))
    print("器件 %d / 焊盘 %d / 走线 %d / 过孔 %d / 铺铜 %d / 网络 %d"
          % (len(geo["comps"]), len(geo["pads"]), len(geo["tracks"]),
             len(geo["vias"]), len(geo["pours"]), i["nets"]))
    print("层：", ", ".join("%s→%s" % (k, v) for k, v in sorted(geo["layers"].items())))
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(geo, f, ensure_ascii=False, indent=1)
        print("已写", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
