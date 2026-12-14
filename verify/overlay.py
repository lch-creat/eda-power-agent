#!/usr/bin/env python3
"""把 geo.json 画成一张可点开的叠加图（HTML + 内联 SVG）。

为什么要有这个
--------------
审计结论是「某坐标处有一段铜断了」，但人要看的是板子。坐标换算回 EDA 再逐个跳，
成本高且容易错（EDA 的 y 多半向下，本项目的 geo 是 y 向上、原点在板框左下角）。

这里直接把几何画出来：板框、铺铜、走线、焊盘、过孔，再把要说明的点标红。
看图能确认「是不是我看错了」，再回 EDA 核对具体网络。

用法
----
    python verify/overlay.py geo.json -o overlay.html \
        --focus +3.3V --mark 2086.6,1476.4:悬空尾 --mark 2070.8,885.8:悬空段

    --focus NET   该网络画成红色并压在最上层（可给多次）
    --mark x,y:标签  标一个点（坐标用 geo.json 的坐标，mil）
    --gain N      线宽视觉放大倍数（默认 4，只影响观感，不影响数据）
"""
import json
import sys


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").
            replace(">", "&gt;").replace('"', "&quot;"))


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    geo = json.load(open(args[0], encoding="utf-8"))
    out = args[0].rsplit(".", 1)[0] + ".html"
    if "-o" in argv:
        out = argv[argv.index("-o") + 1]
    focus, marks, gain = [], [], 4.0
    for i, a in enumerate(argv):
        if a == "--focus" and i + 1 < len(argv):
            focus.append(argv[i + 1])
        elif a == "--mark" and i + 1 < len(argv):
            spec = argv[i + 1]
            xy, _, label = spec.partition(":")
            x, y = [float(v) for v in xy.split(",")]
            marks.append((x, y, label or "标记"))
        elif a == "--gain" and i + 1 < len(argv):
            gain = float(argv[i + 1])

    W = geo["board"]["w"] or 1
    H = geo["board"]["h"] or 1
    focus = set(focus)

    def flip(points):
        """geo 是 y 向上，画到 SVG 要 y 向下。"""
        return [(x, H - y) for x, y in points]

    parts = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-40 -40 {W + 80:.0f} {H + 110:.0f}" '
        f'width="100%" style="max-width:{min(1100, (W + 80) * 0.5):.0f}px;background:#fbfbf9;'
        f'font-family:ui-sans-serif,system-ui,\'Segoe UI\',sans-serif">')

    # 板框
    poly = geo["outline"][0]["polygon"]
    pts = [(poly[i], poly[i + 1]) for i in range(0, len(poly) - 1, 2)]
    d = " ".join(f"{x:.1f},{H - y:.1f}" for x, y in pts)
    parts.append(f'<polygon points="{d}" fill="#ffffff" stroke="#333" stroke-width="3"/>')

    # 铺铜（同网络被切开的块用同一颜色族）
    for q in geo.get("pours") or []:
        pts = flip(q["pts"])
        col = "#d9534f" if q["net"] in focus else "#c9d8c5"
        op = "0.30" if q["net"] in focus else "0.28"
        d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        parts.append(f'<polygon points="{d}" fill="{col}" fill-opacity="{op}" stroke="{col}" '
                     f'stroke-opacity="0.5" stroke-width="1"/>')

    # 走线：焦点网络压在上面
    order = [t for t in geo["tracks"] if t["net"] not in focus] + \
            [t for t in geo["tracks"] if t["net"] in focus]
    for t in order:
        col = "#d9534f" if t["net"] in focus else "#8a8a7a"
        w = max(1.5, t["w"] * gain)
        parts.append(f'<line x1="{t["x1"]:.1f}" y1="{H - t["y1"]:.1f}" x2="{t["x2"]:.1f}" '
                     f'y2="{H - t["y2"]:.1f}" stroke="{col}" stroke-width="{w:.1f}" '
                     f'stroke-linecap="round"/>')

    # 过孔
    for v in geo.get("vias") or []:
        col = "#d9534f" if v["net"] in focus else "#555"
        parts.append(f'<circle cx="{v["x"]:.1f}" cy="{H - v["y"]:.1f}" r="{max(3, v["od"] * gain / 2):.1f}" '
                     f'fill="none" stroke="{col}" stroke-width="1.6"/>')

    # 焊盘
    for p in geo["pads"]:
        sh = p["shape"]
        w, h = sh[1], sh[2]
        col = "#d9534f" if p["net"] in focus else ("#e8c46a" if p["net"] else "#b9b9b9")
        if sh[0] == "ELLIPSE":
            parts.append(f'<ellipse cx="{p["x"]:.1f}" cy="{H - p["y"]:.1f}" '
                         f'rx="{max(2, w * 0.8):.1f}" ry="{max(2, h * 0.8):.1f}" '
                         f'fill="{col}" fill-opacity="0.55" stroke="{col}" stroke-width="1"/>')
        else:
            parts.append(f'<rect x="{p["x"] - w * 0.8:.1f}" y="{H - p["y"] - h * 0.8:.1f}" '
                         f'width="{max(4, w * 1.6):.1f}" height="{max(4, h * 1.6):.1f}" '
                         f'fill="{col}" fill-opacity="0.55" stroke="{col}" stroke-width="1"/>')

    # 标记点。标签要避让：先试右侧，再试左侧；纵向撞了就往下挪，
    # 否则两点挨得近（如「主铜侧」与「悬空尾」）会叠成一团。
    placed = []

    def overlap(box):
        for b in placed:
            if not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]):
                return True
        return False

    for x, y, label in sorted(marks, key=lambda m: -m[1]):
        cy = H - y
        parts.append(f'<circle cx="{x:.1f}" cy="{cy:.1f}" r="26" fill="none" stroke="#c1272d" '
                     f'stroke-width="4" stroke-dasharray="6 5"/>')
        wpx = 17 * len(label) + 40
        for dy in (0, 78, -78, 156, -156):
            right = x + 46 + wpx <= W + 30
            tx, anchor = (x + 46, "start") if right else (x - 46, "end")
            box = (tx if right else tx - wpx, cy - 40 + dy, tx + wpx if right else tx, cy + 46 + dy)
            if not overlap(box):
                break
        placed.append(box)
        # 白描边压底：标签可以压在铜上仍然看得清
        halo = ('style="paint-order:stroke" stroke="#fdfcf8" stroke-width="9" '
                'stroke-linejoin="round"')
        parts.append(f'<text x="{tx:.1f}" y="{cy - 12 + dy:.1f}" font-size="34" fill="#c1272d" '
                     f'{halo} text-anchor="{anchor}">{esc(label)}</text>')
        parts.append(f'<text x="{tx:.1f}" y="{cy + 28 + dy:.1f}" font-size="26" fill="#8a1418" '
                     f'{halo} text-anchor="{anchor}">({x:.1f}, {y:.1f})</text>')

    # 比例尺与说明
    bar = 500
    y0 = H + 25
    parts.append(f'<line x1="0" y1="{y0:.1f}" x2="{bar}" y2="{y0:.1f}" stroke="#333" stroke-width="4"/>')
    parts.append(f'<text x="0" y="{y0 + 34:.1f}" font-size="30" fill="#333">0</text>')
    parts.append(f'<text x="{bar}" y="{y0 + 34:.1f}" font-size="30" fill="#333" text-anchor="middle">{bar} mil</text>')
    parts.append(f'<text x="{W}" y="{y0 + 34:.1f}" font-size="28" fill="#666" text-anchor="end">'
                 f'板 {W:.0f} × {H:.0f} mil　线宽已放大 {gain:g} 倍，仅影响观感</text>')
    parts.append("</svg>")

    legend = "".join(
        f'<span class="k"><i style="background:#d9534f"></i>{esc(n)}</span>' for n in sorted(focus))
    html = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><title>几何叠加图 · {esc(args[0])}</title>
<style>
 body{{margin:0;padding:20px 24px;background:#f4f4f2;color:#222;
      font-family:ui-sans-serif,system-ui,'Segoe UI','Microsoft YaHei',sans-serif}}
 h1{{font-size:17px;margin:0 0 4px;font-weight:600}}
 p{{font-size:13px;color:#555;margin:0 0 14px;line-height:1.7}}
 .k{{display:inline-flex;align-items:center;margin-right:16px;font-size:13px}}
 .k i{{width:11px;height:11px;border-radius:3px;margin-right:6px;display:inline-block}}
 .box{{background:#fff;border:1px solid #e2e2dd;border-radius:10px;padding:12px}}
 code{{background:#ececea;padding:1px 5px;border-radius:4px;font-size:12px}}
</style></head><body>
<h1>几何叠加图</h1>
<p>坐标：<code>x</code> 向右、<code>y</code> 向上，原点在板框左下角，单位 mil —— 与 <code>geo.json</code> 一致。
嘉立创 EDA 里 y 多半朝下，换算 <code>y_EDA = 板高 − y_geo</code>（原点不同还要加上板框左下角的偏移）。</p>
<p>{legend}</p>
<div class="box">{"".join(parts)}</div>
</body></html>"""
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print("已写", out, "（%d 块铺铜 / %d 根走线 / %d 焊盘 / %d 过孔，重点标 %d 个）"
          % (len(geo.get("pours") or []), len(geo["tracks"]), len(geo["pads"]),
             len(geo.get("vias") or []), len(marks)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
