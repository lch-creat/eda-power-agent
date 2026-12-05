#!/usr/bin/env python3
"""A4-b 几何合规体检 —— 铜皮越界与走线断头。

用法:
    python verify/bounds.py geo.json [--margin 0]

检查两项：
    1. 越界：焊盘、过孔、走线的外沿是否超出板框（默认要求完全在框内）
    2. 断头：走线端点是否落在焊盘/过孔/其它走线上

断头分两种语义，本工具统一报出，由人判断：
    - 死支 (spur)：另一端仍连在网络上，本端没有去处 —— 多余铜皮，
      电学上无害但会占面积、可能成为天线，属编辑遗留。
    - 悬空 (floating)：整段两端都没有去处 —— 真正孤立铜皮。

退出码: 0 通过, 1 有问题, 2 输入错误
"""
import math
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geom  # noqa: E402


def copper_extents(geo, margin):
    """返回所有铜对象的外沿与板框的越界记录。"""
    bb = geom.board_bbox(geo)
    x0, y0, x1, y1 = bb["x"] - margin, bb["y"] - margin, bb["x"] + bb["w"] + margin, bb["y"] + bb["h"] + margin
    bad = []

    for p in geo.get("pads", []):
        px0, px1, py0, py1 = geom.pad_box(p)
        if px0 < x0 or px1 > x1 or py0 < y0 or py1 > y1:
            bad.append({
                "kind": "pad", "name": p["n"], "net": p.get("net", ""),
                "x": round(p["x"], 1), "y": round(p["y"], 1),
                "over": round(max(x0 - px0, px1 - x1, y0 - py0, py1 - y1), 3),
            })

    for v in geo.get("vias", []):
        r = v["od"] / 2
        if v["x"] - r < x0 or v["x"] + r > x1 or v["y"] - r < y0 or v["y"] + r > y1:
            bad.append({"kind": "via", "name": v.get("net", ""), "net": v.get("net", ""),
                        "x": round(v["x"], 1), "y": round(v["y"], 1),
                        "over": round(max(x0 - (v["x"] - r), (v["x"] + r) - x1,
                                          y0 - (v["y"] - r), (v["y"] + r) - y1), 3)})

    for t in geo.get("tracks", []):
        hw = t["w"] / 2
        for ex, ey in ((t["x1"], t["y1"]), (t["x2"], t["y2"])):
            if ex - hw < x0 or ex + hw > x1 or ey - hw < y0 or ey + hw > y1:
                bad.append({"kind": "track", "name": t.get("net", ""), "net": t.get("net", ""),
                            "x": round(ex, 1), "y": round(ey, 1),
                            "over": round(max(x0 - (ex - hw), (ex + hw) - x1,
                                              y0 - (ey - hw), (ey + hw) - y1), 3)})
                break
    return bb, bad


def dangling_ends(geo):
    """走线端点未连接到任何对象，并给出该段长度以便判断是死支还是悬空。"""
    out = []
    for i, t in enumerate(geo.get("tracks", [])):
        seg = math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"])
        for tag, (x, y) in (("start", (t["x1"], t["y1"])), ("end", (t["x2"], t["y2"]))):
            if geom.hit_test(geo, x, y, skip_track=i) is None:
                out.append({"net": t.get("net", ""), "layer": t["layer"],
                            "x": round(x, 1), "y": round(y, 1), "end": tag,
                            "seg": round(seg, 1)})
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    margin = 0.0
    if "--margin" in argv:
        margin = float(argv[argv.index("--margin") + 1])

    geo = geom.load(argv[1])
    if not geo.get("pads"):
        print("no pads in geo file", file=sys.stderr)
        return 2

    bb, over = copper_extents(geo, margin)
    dang = dangling_ends(geo)

    print(f"board {bb['w']:.1f} x {bb['h']:.1f} mil   margin={margin:g} mil")
    print(f"tracks={len(geo.get('tracks', []))}  pads={len(geo.get('pads', []))}  vias={len(geo.get('vias', []))}")
    print()

    rc = 0
    if over:
        print(f"FAIL: {len(over)} copper item(s) outside board outline")
        for o in over[:12]:
            print(f"  {o['kind']:>5} {str(o['name']):<8} {o['net']:<10} at ({o['x']},{o['y']}) over {o['over']} mil")
        if len(over) > 12:
            print(f"  ... {len(over) - 12} more")
        rc = 1
    else:
        print("PASS: all copper inside board outline")

    if dang:
        total = sum(x["seg"] for x in dang)
        print(f"FAIL: {len(dang)} dangling track end(s), {total:.1f} mil of copper with no destination")
        for x in dang[:12]:
            print(f"  {x['net']:<10} layer={x['layer']} {x['end']:<5} at ({x['x']},{x['y']}) seg={x['seg']} mil")
        if len(dang) > 12:
            print(f"  ... {len(dang) - 12} more")
        rc = 1
    else:
        print("PASS: no dangling track ends")

    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
