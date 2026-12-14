#!/usr/bin/env python3
"""从 .epro / 工程备份 .zip 直接重建 geo.json —— 不打开 EDA。

为什么要有这个
--------------
原采集链路是 `collect/dump_geo.js`，靠 EDA 会话里的 PCB_Primitive* API 取数据。
它有两个代价：必须在装了嘉立创 EDA 的机器上跑，且必须先在编辑器里打开工程。
结果是「想多跑一块板就得先开一次 EDA」，多案例论证的成本被卡在这里。

.epro 和 在线工程的备份 .zip 都是普通 zip，解开就是 eprj3 的平铺结构：

    project.json            项目索引（哪块 PCB、哪些图页）
    PCB/<id>.epcb           PCB 本体：走线、过孔、铺铜、器件、焊盘网络
    FOOTPRINT/<uuid>.efoo   封装定义：焊盘几何（局部坐标）
    SHEET/<id>/1.esch       原理图：网络与元件值
    SYMBOL/<uuid>.esym      符号

全部是行式 JSON 数组，一行一个对象，可以直接读。

.epcb 里的对象格式（本文档实测）
--------------------------------
    ["LINE",       id, grp, net,  layer, x1, y1, x2, y2, width, locked]
    ["ARC",        id, grp, net,  layer, x1, y1, x2, y2, ...]
    ["VIA",        id, grp, net,  rule, cx, cy, holeDiameter, viaDiameter, ...]
    ["POUR",       id, grp, net,  layer, width, name, order, path, pourType, ...]
    ["COMPONENT",  id, grp, layer, x, y, angle, attrs, locked]
    ["PAD_NET",    compId, padNum, net, footprintPadId]
    ["ATTR",       id, grp, parentId, layer, x, y, key, value, ...]
    ["POLY",       id, grp, net,  layer, width, path, ...]

封装的焊盘格式（.efoo）
----------------------
    ["PAD", id, grp, net, layer, num, x, y, ?, hole, defaultPad, specialPad, ...]
    hole        ["ROUND", d] 或 ["SLOT", w, h] 或 null
    defaultPad  ["RECT"|"ELLIPSE"|"OVAL", w, h, rot]

器件归到焊盘靠两张表拼：ATTR 里的 key="Footprint" 给封装 uuid，
key="Designator" 给位号；PAD_NET 给「哪个器件的哪个脚在哪个网络」。

用法
----
    python collect/eproj2geo.py 工程.epro -o geo.json
    python collect/eproj2geo.py 备份.zip --list      # 只列出内部的 PCB/图纸

已知限制
--------
    * ARC 用弦近似（本工具只需要端点连通性，弧的弯曲不影响判定）
    * 铺铜不进 geo.json —— 下游脚本本来就不把铺铜当导体
    * 丝印文字未导出
    * 坐标 y 轴方向靠「对象是否落在板框内」自动判定，不是硬编码。
      判定失败会报错退出，不会悄悄输出一份错位的几何。
"""
import json
import math
import os
import sys
import zipfile

MM2MIL = 39.3700787


def load_objs(text):
    """把行式 JSON 数组读成对象列表。非数组行（空行、注释）跳过。"""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("["):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, list) and obj and isinstance(obj[0], str):
            out.append(obj)
    return out


def path_points(path):
    """把 easyeda 的 path 数组展开成点列。支持 'L' 折线、'R' 矩形、'C' 圆。"""
    pts = []
    if not path:
        return pts
    if path and isinstance(path[0], list):
        for seg in path:
            pts.extend(path_points(seg))
        return pts
    if path[0] == "R" and len(path) >= 5:
        x, y, w, h = path[1], path[2], path[3], path[4]
        # 实测语义：左上角 (x, y)，向 +x / -y 方向展开
        pts = [(x, y), (x + w, y), (x + w, y - h), (x, y - h)]
        return pts
    i = 0
    while i + 1 < len(path):
        if isinstance(path[i], (int, float)) and isinstance(path[i + 1], (int, float)):
            pts.append((path[i], path[i + 1]))
            i += 2
        else:
            i += 1
    return pts


def rot(px, py, deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return px * c - py * s, px * s + py * c


def pad_shape(default_pad, abs_angle):
    """封装焊盘 -> geo 的 [type, w, h, rot]。转角是 90 的奇数倍时交换宽高，
    让下游的包围盒判定直接用，不必再考虑旋转。"""
    if not default_pad:
        return ["RECT", 0.0, 0.0, 0]
    t = default_pad[0]
    w = float(default_pad[1]) if len(default_pad) > 1 else 0.0
    h = float(default_pad[2]) if len(default_pad) > 2 else 0.0
    if t == "RECT":
        a = round(abs_angle) % 180
        if 45 < a < 135:
            w, h = h, w
    return [t, w, h, 0]


def pick(members, prefix, hint=None):
    cand = [m for m in members if m.startswith(prefix) and not m.endswith("/")]
    if not cand:
        return None
    if hint:
        for c in cand:
            if hint in c:
                return c
    return sorted(cand)[0]


def build(epro_path, pcb_hint=None):
    z = zipfile.ZipFile(epro_path)
    names = z.namelist()
    pcb_member = pick(names, "PCB/", pcb_hint)
    if not pcb_member:
        raise SystemExit("压缩包里没有 PCB/ 成员，可能不是 .epro/工程备份")

    objs = load_objs(z.read(pcb_member).decode("utf-8", "replace"))

    comps = [o for o in objs if o[0] == "COMPONENT"]
    attrs = [o for o in objs if o[0] == "ATTR"]
    pad_nets = [o for o in objs if o[0] == "PAD_NET"]
    lines = [o for o in objs if o[0] == "LINE"]
    arcs = [o for o in objs if o[0] == "ARC"]
    vias = [o for o in objs if o[0] == "VIA"]
    polys = [o for o in objs if o[0] == "POLY"]
    pours = [o for o in objs if o[0] == "POUR"]

    fp_of, des_of = {}, {}
    for a in attrs:
        if len(a) < 9:
            continue
        if a[7] == "Footprint":
            fp_of[a[3]] = a[8]
        elif a[7] == "Designator":
            des_of[a[3]] = a[8]

    fp_cache = {}

    def footprint_pads(uuid):
        if uuid in fp_cache:
            return fp_cache[uuid]
        member = "FOOTPRINT/%s.efoo" % uuid
        if member not in z.namelist():
            fp_cache[uuid] = []
            return []
        pads = [o for o in load_objs(z.read(member).decode("utf-8", "replace")) if o[0] == "PAD"]
        fp_cache[uuid] = pads
        return pads

    pads_out, comps_out = [], []
    for c in comps:
        cid, layer, cx, cy, ang = c[1], c[2 + 1], c[4], c[5], c[6]
        des = des_of.get(cid)
        if des:
            comps_out.append({"d": des, "x": cx, "y": cy, "rot": ang})
        fpu = fp_of.get(cid)
        if not fpu:
            continue
        netmap = {}
        for pn in pad_nets:
            if len(pn) >= 4 and pn[1] == cid:
                netmap[str(pn[2])] = pn[3]
        for p in footprint_pads(fpu):
            if len(p) < 11:
                continue
            num, px, py, hole, dpad = p[5], p[6], p[7], p[9], p[10]
            rx, ry = rot(px, py, ang)
            shape = pad_shape(dpad, ang + (p[14] if len(p) > 14 and isinstance(p[14], (int, float)) else 0))
            h = None
            if isinstance(hole, list) and len(hole) >= 2:
                h = [hole[0]] + [float(v) for v in hole[1:] if isinstance(v, (int, float))]
            pads_out.append({
                "d": des or "",
                "n": str(num),
                "x": cx + rx,
                "y": cy + ry,
                "net": netmap.get(str(num), "") or "",
                "layer": p[4],
                "shape": shape,
                "hole": h,
            })

    tracks = []
    for o in lines:
        if len(o) < 10:
            continue
        tracks.append({"net": o[3] or "", "layer": o[4], "x1": o[5], "y1": o[6],
                       "x2": o[7], "y2": o[8], "w": o[9]})
    for o in arcs:
        if len(o) < 10:
            continue
        tracks.append({"net": o[3] or "", "layer": o[4], "x1": o[5], "y1": o[6],
                       "x2": o[7], "y2": o[8], "w": o[10] if len(o) > 10 else 10})

    vias_out = []
    for o in vias:
        if len(o) < 9:
            continue
        vias_out.append({"x": o[5], "y": o[6], "od": o[8], "net": o[3] or "",
                         "hole": o[7]})

    pours_out = []
    for o in pours:
        if len(o) < 8:
            continue
        pts = path_points(o[8])
        if len(pts) >= 3:
            pours_out.append({"net": o[3] or "", "layer": o[4],
                              "pts": [[p[0], p[1]] for p in pts]})

    outline = None
    for o in polys:
        if o[4] == 11:
            pts = path_points(o[6])
            if pts:
                outline = {"polygon": [v for xy in pts + pts[:1] for v in xy]}
                break

    # y 轴方向：.epcb 的走线/器件用 y 向下（负值），板框/铺铜用 y 向上。
    # 不硬编码，按「对象是否落在板框内」判一次。
    def bbox(pts):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    if outline:
        ox = [outline["polygon"][i] for i in range(0, len(outline["polygon"]), 2)]
        oy = [outline["polygon"][i + 1] for i in range(0, len(outline["polygon"]), 2)]
        allpts = [(t["x1"], t["y1"]) for t in tracks] + [(t["x2"], t["y2"]) for t in tracks]
        allpts += [(p["x"], p["y"]) for p in pads_out]
        if not allpts:
            allpts = [(0, 0)]
        x0, y0, x1, y1 = bbox(allpts)
        inside_asis = (x0 >= min(ox) - 50 and x1 <= max(ox) + 50
                       and y0 >= min(oy) - 50 and y1 <= max(oy) + 50)
        inside_flip = (x0 >= min(ox) - 50 and x1 <= max(ox) + 50
                       and -y1 >= min(oy) - 50 and -y0 <= max(oy) + 50)
        if not inside_asis and inside_flip:
            flip = True
        elif inside_asis:
            flip = False
        else:
            raise SystemExit(
                "坐标方向判定失败：%d 个对象既不在板框内、翻转后也不在板框内。\n"
                "板框 x[%.0f,%.0f] y[%.0f,%.0f]，对象 x[%.0f,%.0f] y[%.0f,%.0f]"
                % (len(allpts), min(ox), max(ox), min(oy), max(oy), x0, x1, y0, y1))
    else:
        flip = False

    if flip:
        for t in tracks:
            t["y1"] = -t["y1"]
            t["y2"] = -t["y2"]
        for p in pads_out:
            p["y"] = -p["y"]
        for v in vias_out:
            v["y"] = -v["y"]
        for c in comps_out:
            c["y"] = -c["y"]
        for q in pours_out:
            q["pts"] = [[x, -y] for x, y in q["pts"]]
        if outline:
            outline["polygon"] = [(-v if i % 2 else v)
                                  for i, v in enumerate(outline["polygon"])]

    # 统一平移，让板框左下角落在原点 —— 与 EDA 导出的 geo.json 同一套坐标
    if outline:
        ox = [outline["polygon"][i] for i in range(0, len(outline["polygon"]), 2)]
        oy = [outline["polygon"][i + 1] for i in range(0, len(outline["polygon"]), 2)]
        dx, dy = min(ox), min(oy)
        if dx or dy:
            outline["polygon"] = [v - (dx if i % 2 == 0 else dy)
                                  for i, v in enumerate(outline["polygon"])]
            for t in tracks:
                t["x1"] -= dx; t["x2"] -= dx; t["y1"] -= dy; t["y2"] -= dy
            for p in pads_out:
                p["x"] -= dx; p["y"] -= dy
            for v in vias_out:
                v["x"] -= dx; v["y"] -= dy
            for c in comps_out:
                c["x"] -= dx; c["y"] -= dy
            for q in pours_out:
                q["pts"] = [[x - dx, y - dy] for x, y in q["pts"]]

    geo = {
        "board": {"w": 0.0, "h": 0.0},
        "outline": [outline] if outline else [],
        "nPads": len(pads_out), "pads": pads_out,
        "nTracks": len(tracks), "tracks": tracks,
        "nVias": len(vias_out), "vias": vias_out,
        "strs": [],
        "comps": comps_out,
        "pours": pours_out,
    }
    if outline:
        ox = [outline["polygon"][i] for i in range(0, len(outline["polygon"]), 2)]
        oy = [outline["polygon"][i + 1] for i in range(0, len(outline["polygon"]), 2)]
        geo["board"] = {"w": max(ox) - min(ox), "h": max(oy) - min(oy)}
    return geo


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    src = argv[1]
    out = None
    listing = False
    pcb_hint = None
    i = 2
    while i < len(argv):
        a = argv[i]
        if a == "-o" and i + 1 < len(argv):
            out = argv[i + 1]; i += 2
        elif a == "--list":
            listing = True; i += 1
        elif a == "--pcb" and i + 1 < len(argv):
            pcb_hint = argv[i + 1]; i += 2
        else:
            print("unknown arg: %s" % a, file=sys.stderr)
            return 2
    if not os.path.exists(src):
        print("no such file: %s" % src, file=sys.stderr)
        return 2

    if listing:
        z = zipfile.ZipFile(src)
        for n in z.namelist():
            if n.endswith("/"):
                continue
            print("%8d  %s" % (z.getinfo(n).file_size, n))
        return 0

    geo = build(src, pcb_hint)
    text = json.dumps(geo, ensure_ascii=False)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        b = geo["board"]
        print("%d pads / %d tracks / %d vias / %d comps / board %.1f x %.1f mil -> %s"
              % (geo["nPads"], geo["nTracks"], geo["nVias"], len(geo["comps"]),
                 b["w"], b["h"], out))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
