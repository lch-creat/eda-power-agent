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
    --entity F    verify/entity.py --json 的产物：按段的温升给铜上色，并把每个网络
                  的「电流 / 最小宽 / 温升 / 余量」直接标在板上（这是把网络变成实体的那张图）
"""
import json
import sys

# 档位配色：与 entity.py 的 tier 一一对应
TIER_STYLE = {
    "OK":        ("#2f7d4f", "达标（ΔT ≤ 主门限）"),
    "MARGINAL":  ("#e08b2a", "临界（主门限 ~ 20 °C）"),
    "FAIL":      ("#c1272d", "不合格（> 20 °C）"),
    "NO_CURRENT": ("#9a9a92", "无电流数据（不判载流）"),
}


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
    ent, ent_path = None, None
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
        elif a == "--entity" and i + 1 < len(argv):
            ent_path = argv[i + 1]
    if ent_path:
        with open(ent_path, encoding="utf-8") as f:
            ent = json.load(f)

    # 段 → 温升档位。按 idx 对齐（entity.py 记了原始走线下标），
    # 不按坐标匹配：浮点相等靠不住，且反向线段会 miss。
    seg_tier = {}
    if ent:
        for s in ent.get("segments", []):
            seg_tier[s["idx"]] = s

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

    # 走线：焦点网络压在上面；给了 --entity 就按该段温升档位着色
    indexed = list(enumerate(geo["tracks"]))
    order = [p for p in indexed if p[1]["net"] not in focus] + \
            [p for p in indexed if p[1]["net"] in focus]
    for idx, t in order:
        if ent:
            tier = (seg_tier.get(idx) or {}).get("tier", "NO_CURRENT")
            col = TIER_STYLE[tier][0]
        else:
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

    # 实体标签：每个有电流的网络，挑它最长的一段，在中点写「电流 / 宽度 / 温升 / 余量」。
    # 这段字就是「抽象的网络 → 有物理尺寸和余量的实体」那一步的落点。
    if ent:
        # 字用深色 + 白描边：铜本身已经是档位色（橙/红/绿），
        # 同色字压在铜上读不出来 —— 实测第一版就是这么糊掉的。
        halo = ('style="paint-order:stroke" stroke="#ffffff" stroke-width="12" '
                'stroke-linejoin="round"')
        for n in ent.get("nets", []):
            if n.get("tier") == "NO_CURRENT" or not n.get("segs"):
                continue
            mine = [(idx, t) for idx, t in indexed if t["net"] == n["net"]]
            if not mine:
                continue
            idx, t = max(mine, key=lambda p: ((p[1]["x2"] - p[1]["x1"]) ** 2
                                              + (p[1]["y2"] - p[1]["y1"]) ** 2))
            mx = (t["x1"] + t["x2"]) / 2
            my = H - (t["y1"] + t["y2"]) / 2
            l1 = f'{n["net"]}　{n["current"]:.2f} A'
            l2 = (f'{n["min_w"]:.0f} mil → {(n["max_dt"] or 0):.1f} °C'
                  f'（余 {(n["dt_margin"] or 0):+.1f}）')
            wpx = max(len(l1), len(l2)) * 30
            box, tx, dy = None, mx, 0
            # 靠板顶的标签优先往下让：否则第一行会压在板框线上（实测 GND 就是）
            cands = (0, 96, -96, 192, -192) if my > 150 else (96, 0, 192, -96, -192)
            for d in cands:
                for side in (1, -1):
                    cand_x = mx + side * (46 + wpx / 2)
                    cand = (cand_x - wpx / 2, my - 44 + d, cand_x + wpx / 2, my + 50 + d)
                    if (cand[0] >= 0 and cand[2] <= W + 30 and cand[1] >= 0 and cand[3] <= H + 16
                            and not overlap(cand)):
                        box, tx, dy = cand, cand_x, d
                        break
                if box:
                    break
            if box is None:                     # 实在挤不下就叠上，但记进 placed 防止后续再撞
                cand_x = mx + 46 + wpx / 2
                box, tx, dy = (cand_x - wpx / 2, my - 44, cand_x + wpx / 2, my + 50), cand_x, 0
            placed.append(box)
            col = TIER_STYLE[n["tier"]][0]
            parts.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="6" fill="{col}" stroke="#fff" stroke-width="2"/>')
            parts.append(f'<text x="{tx:.1f}" y="{my - 14 + dy:.1f}" font-size="38" fill="#1d1d1b" '
                         f'font-weight="600" {halo} text-anchor="middle">{esc(l1)}</text>')
            parts.append(f'<text x="{tx:.1f}" y="{my + 30 + dy:.1f}" font-size="32" fill="{col}" '
                         f'font-weight="600" {halo} text-anchor="middle">{esc(l2)}</text>')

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

    if ent:
        legend = "".join(f'<span class="k"><i style="background:{c}"></i>{esc(txt)}</span>'
                         for c, txt in TIER_STYLE.values())
    else:
        legend = "".join(
            f'<span class="k"><i style="background:#d9534f"></i>{esc(n)}</span>' for n in sorted(focus))

    table = ""
    if ent:
        rows = []
        nets = [n for n in ent.get("nets", []) if n.get("tier") != "NO_CURRENT"]
        for n in sorted(nets, key=lambda x: (x.get("dt_margin") if x.get("dt_margin") is not None else 0)):
            rows.append(
                f'<tr><td><b>{esc(n["net"])}</b></td><td>{n["current"]:.2f}</td><td>{n["segs"]}</td>'
                f'<td>{n["len_mil"]:.0f}</td><td>{n["min_w"]:.0f}</td><td>{n["need"]:.1f}</td>'
                f'<td class="{"neg" if (n["width_margin"] or 0) < 0 else ""}">{(n["width_margin"] or 0):+.2f}</td>'
                f'<td>{(n["max_dt"] or 0):.1f}</td>'
                f'<td class="{"neg" if (n["dt_margin"] or 0) < 0 else ""}">{(n["dt_margin"] or 0):+.1f}</td>'
                f'<td>{(n["drop_mv"] or 0):.0f}</td>'
                f'<td><span class="tag t-{n["tier"]}">{n["tier"]}</span></td></tr>')
        table = (
            '<h2>网络实体表</h2>'
            '<p>每一行就是一条网络变成实体之后的全部物理量：多长、多宽、过多少电流、温升多少、还剩多少余量。'
            '「压降上界」是按该网络全部铜段串联求和的最坏情况，GND 这类网状汇聚网络实际并联，'
            '真实压降要按路径算（<code>verify/chain.py</code>）。</p>'
            '<table><thead><tr><th>网络</th><th>电流 A</th><th>段</th><th>长 mil</th><th>最小宽</th>'
            '<th>需宽</th><th>宽余 mil</th><th>温升 °C</th><th>温余 °C</th><th>压降上界 mV</th><th>档</th>'
            '</tr></thead><tbody>' + "".join(rows) + '</tbody></table>')

    title = "电源实体图" if ent else "几何叠加图"
    html = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><title>{title} · {esc(args[0])}</title>
<style>
 body{{margin:0;padding:20px 24px;background:#f4f4f2;color:#222;
      font-family:ui-sans-serif,system-ui,'Segoe UI','Microsoft YaHei',sans-serif}}
 h1{{font-size:17px;margin:0 0 4px;font-weight:600}}
 h2{{font-size:15px;margin:22px 0 6px;font-weight:600}}
 p{{font-size:13px;color:#555;margin:0 0 14px;line-height:1.7}}
 .k{{display:inline-flex;align-items:center;margin-right:16px;font-size:13px}}
 .k i{{width:11px;height:11px;border-radius:3px;margin-right:6px;display:inline-block}}
 .box{{background:#fff;border:1px solid #e2e2dd;border-radius:10px;padding:12px}}
 code{{background:#ececea;padding:1px 5px;border-radius:4px;font-size:12px}}
 table{{border-collapse:collapse;font-size:13px;background:#fff;border-radius:10px;overflow:hidden}}
 th,td{{padding:7px 11px;border-bottom:1px solid #ececea;text-align:right}}
 th{{background:#f0f0ec;font-weight:600;text-align:right}}
 td:first-child,th:first-child{{text-align:left}}
 .neg{{color:#c1272d;font-weight:600}}
 .tag{{padding:1px 7px;border-radius:4px;font-size:11px;color:#fff}}
 .t-OK{{background:#2f7d4f}} .t-MARGINAL{{background:#e08b2a}} .t-FAIL{{background:#c1272d}}
</style></head><body>
<h1>{title}</h1>
<p>坐标：<code>x</code> 向右、<code>y</code> 向上，原点在板框左下角，单位 mil —— 与 <code>geo.json</code> 一致。
嘉立创 EDA 里 y 多半朝下，换算 <code>y_EDA = 板高 − y_geo</code>（原点不同还要加上板框左下角的偏移）。</p>
<p>{legend}</p>
<div class="box">{"".join(parts)}</div>
{table}
</body></html>"""
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print("已写", out, "（%d 块铺铜 / %d 根走线 / %d 焊盘 / %d 过孔，重点标 %d 个）"
          % (len(geo.get("pours") or []), len(geo["tracks"]), len(geo["pads"]),
             len(geo.get("vias") or []), len(marks)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
