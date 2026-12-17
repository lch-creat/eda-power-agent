#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 PCB 回读快照绘制板图（SVG/PNG）。仅用标准库生成 SVG；PNG 用本机 Chrome 无头渲染。
说明：该图由真实回读几何（焊盘/铜段/过孔/板框）确定性绘制，仅用于人工看图，不参与任何判定。"""
import argparse, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import pcb_compare as pc

COL_TOP = "#c0392b"
COL_BOT = "#1f6feb"
COL_PAD = "#d68910"
COL_TH = "#1e8449"
COL_VIA = "#34495e"
COL_OUT = "#111111"
COL_TXT = "#1b2631"


def _pad_dims(p):
    shp = p["pad"][0] if isinstance(p.get("pad"), list) and p["pad"] else "RECT"
    w = float(p["pad"][1]) if isinstance(p.get("pad"), list) and len(p["pad"]) > 2 else 0
    h = float(p["pad"][2]) if isinstance(p.get("pad"), list) and len(p["pad"]) > 2 else 0
    if pc.rot_norm(p.get("rotation", 0)) in (90, 270):
        w, h = h, w
    return shp, w, h


def build_svg(snap, title, highlight=None, legend=None):
    W = float((snap.get("stackup") or {}).get("totalThickness") or 63) * 0  # noqa
    outline = []
    for pl in snap.get("polylines") or []:
        if int(pl.get("layer") or 0) == 11:
            outline = pc.parse_polygon_points(pl.get("polygon"))
    if outline:
        xs = [p[0] for p in outline]; ys = [p[1] for p in outline]
        bx0, bx1, by0, by1 = min(xs), max(xs), min(ys), max(ys)
    else:
        bx0, bx1, by0, by1 = 0, 3000, 0, 1500
    scale = 0.46
    ml, mt, mr, mb = 50, 82, 50, 70
    iw = (bx1 - bx0) * scale; ih = (by1 - by0) * scale
    SW = int(iw + ml + mr); SH = int(ih + mt + mb)

    def X(x): return ml + (float(x) - bx0) * scale
    def Y(y): return mt + (by1 - float(y)) * scale

    out = []
    out.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" font-family="Microsoft YaHei, Segoe UI, Arial, sans-serif">' % (SW, SH, SW, SH))
    out.append('<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (SW, SH))
    out.append('<text x="%d" y="30" font-size="19" font-weight="700" fill="%s">%s</text>' % (ml, COL_TXT, title))
    # legend
    lx = ml
    ly = 52
    for item in (legend or []):
        col = item.get("color", "#000"); lab = item.get("label", "")
        out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="6" stroke-linecap="round"/>' % (lx, ly - 4, lx + 26, ly - 4, col))
        out.append('<text x="%d" y="%d" font-size="12" fill="%s">%s</text>' % (lx + 32, ly, COL_TXT, lab))
        lx += 44 + 12 * len(lab)
    # board fill & outline
    if outline:
        pts = " ".join("%.1f,%.1f" % (X(x), Y(y)) for x, y in outline)
        out.append('<polygon points="%s" fill="#fbfcfc" stroke="%s" stroke-width="2.5"/>' % (pts, COL_OUT))
    # components body bbox + designators
    comps = snap.get("components") or []
    pads = snap.get("pads") or []
    cid2des = {c["id"]: c["designator"] for c in comps}
    bbox = {}
    for p in pads:
        des = None
        for cid, d in cid2des.items():
            if str(p.get("id", "")).startswith(cid):
                des = d; break
        if not des:
            continue
        x, y = float(p["x"]), float(p["y"])
        r = max(float(p["pad"][1]), float(p["pad"][2])) / 2.0 if isinstance(p.get("pad"), list) else 20
        b = bbox.setdefault(des, [x - r, y - r, x + r, y + r])
        b[0] = min(b[0], x - r); b[1] = min(b[1], y - r); b[2] = max(b[2], x + r); b[3] = max(b[3], y + r)
    for des, b in bbox.items():
        m = 16
        out.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="none" stroke="#95a5a6" stroke-width="1" stroke-dasharray="4 3" rx="2"/>' % (
            X(b[0] - m), Y(b[3] + m), (b[2] - b[0] + 2 * m) * scale, (b[3] - b[1] + 2 * m) * scale))
    # tracks: bottom first, top second
    lines = snap.get("lines") or []
    ids_hi = set(highlight["common"]) if highlight and highlight.get("common") is not None else None
    de_emph = bool(highlight)
    for layer, col in ((2, COL_BOT), (1, COL_TOP)):
        for l in lines:
            if int(l.get("layer")) != layer:
                continue
            lid = l.get("id")
            hi = None
            if highlight:
                if lid in highlight.get("common", set()): hi = highlight["common_color"]
                elif lid in highlight.get("branch_j2", set()): hi = highlight["j2_color"]
                elif lid in highlight.get("branch_j3", set()): hi = highlight["j3_color"]
            lc = hi if hi else ("#cfd6dc" if de_emph else col)
            lw = max(1.3, float(l.get("width")) * scale)
            if hi:
                lw = max(4.5, float(l.get("width")) * scale)
            op = 0.95 if (not de_emph or hi) else 0.7
            out.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%.2f" stroke-linecap="round" opacity="%.2f"/>' % (
                X(l["x1"]), Y(l["y1"]), X(l["x2"]), Y(l["y2"]), lc, lw, op))
    # pads
    for p in pads:
        x, y = X(p["x"]), Y(p["y"])
        shp, w, h = _pad_dims(p)
        sw, sh = max(2, w * scale), max(2, h * scale)
        col = COL_TH if int(p.get("layer") or 1) == 12 else COL_PAD
        if shp.upper() == "ELLIPSE":
            out.append('<ellipse cx="%.1f" cy="%.1f" rx="%.1f" ry="%.1f" fill="%s" stroke="#7e5109" stroke-width="0.8"/>' % (x, y, sw / 2, sh / 2, col))
        else:
            out.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" stroke="#7e5109" stroke-width="0.8" rx="1"/>' % (x - sw / 2, y - sh / 2, sw, sh, col))
        if p.get("hole"):
            hr = float(p["hole"][1]) / 2.0 * scale
            out.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="#ffffff" stroke="#555" stroke-width="0.6"/>' % (x, y, hr))
    # vias
    for v in snap.get("vias") or []:
        r = float(v["diameter"]) / 2.0 * scale
        hr = float(v["hole"]) / 2.0 * scale
        out.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" stroke="#f1c40f" stroke-width="1.2"/>' % (X(v["x"]), Y(v["y"]), max(2.5, r), COL_VIA))
        out.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="#ffffff"/>' % (X(v["x"]), Y(v["y"]), max(1.0, hr)))
    # component labels
    for des, b in bbox.items():
        cx = X((b[0] + b[2]) / 2.0); cy = Y((b[1] + b[3]) / 2.0)
        out.append('<text x="%.1f" y="%.1f" font-size="13" font-weight="700" fill="#111" text-anchor="middle" stroke="#ffffff" stroke-width="3" paint-order="stroke">%s</text>' % (cx, cy, des))
    # footer notes
    out.append('<text x="%d" y="%d" font-size="11" fill="#566573">由真实回读几何确定性绘制（单位 mil；顶层红 / 底层蓝 / 贴片焊盘橙 / 通孔焊盘绿 / 过孔深灰+金边）；仅作人工看图，连接判定以网表/铜几何校验与 DRC 为准。</text>' % (ml, SH - 22))
    out.append('</svg>')
    return "\n".join(out)


CHROME_CANDIDATES = [
    r"C:/Program Files/Google/Chrome/Application/chrome.exe",
    r"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
]


def svg_to_png(svg, png_path, w, h):
    exe = next((p for p in CHROME_CANDIDATES if os.path.isfile(p)), None)
    if not exe:
        return False, "未找到 Chrome/Edge，跳过 PNG（保留 SVG）"
    tmpd = tempfile.mkdtemp(prefix="voltreach-render-")
    os.makedirs(tmpd, exist_ok=True)
    html = os.path.join(tmpd, "render.html")
    with open(html, "w", encoding="utf-8") as f:
        f.write("<html><head><meta charset='utf-8'><style>html,body{margin:0;padding:0;background:#fff}svg{display:block}</style></head><body>%s</body></html>" % svg)
    out_png = os.path.join(tmpd, "render.png")
    try:
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                        "--window-size=%d,%d" % (w, h), "--screenshot=" + out_png, "file:///" + html.replace("\\", "/")],
                       capture_output=True, timeout=90, check=False)
        if os.path.isfile(out_png):
            shutil.copyfile(out_png, png_path)
            return True, exe
    except Exception as e:
        return False, "渲染异常: %s" % e
    return False, "Chrome 未生成 PNG"


def render_all(snapshot_path, out_dir, report_path=None):
    os.makedirs(out_dir, exist_ok=True)
    snap = json.load(open(snapshot_path, encoding="utf-8"))
    base_legend = [{"color": COL_TOP, "label": "顶层铜(1)"}, {"color": COL_BOT, "label": "底层铜(2)"},
                   {"color": COL_PAD, "label": "贴片焊盘"}, {"color": COL_TH, "label": "通孔焊盘(12)"},
                   {"color": COL_VIA, "label": "过孔(12/24mil)"}]
    result = {}
    imgs = [("pcb_board", "VoltReach V0.4 PCB 板图（回读几何绘制）", None, base_legend)]
    if report_path and os.path.isfile(report_path):
        rep = json.load(open(report_path, encoding="utf-8"))
        paths = rep.get("paths") or {}
        vs = paths.get("vout_branch_structure")
        gs = paths.get("gnd_return_structure")
        if vs:
            imgs.append(("pcb_vout_branch",
                         "VOUT 分支：L1.2 → J2.1 / J3.1（绿=公共段 %.1f mil；橙=J2 分支 %.1f mil；紫=J3 分支 %.1f mil）" % (
                             vs["common_length_mil"], vs["branch_J2_length_mil"], vs["branch_J3_length_mil"]),
                         {"common": set(vs["common_segment_ids"]), "branch_j2": set(vs["branch_J2_segment_ids"]),
                          "branch_j3": set(vs["branch_J3_segment_ids"]),
                          "common_color": "#27ae60", "j2_color": "#e67e22", "j3_color": "#8e44ad"},
                         [{"color": "#27ae60", "label": "VOUT 公共段"}, {"color": "#e67e22", "label": "J2 分支"},
                          {"color": "#8e44ad", "label": "J3 分支"}, {"color": "#cfd6dc", "label": "其它铜/参考"}]))
        if gs:
            imgs.append(("pcb_gnd_return",
                         "GND 返回：J2.2 / J3.2 → 输出电容 C3.2/C4.2（绿=公共返回 %.1f mil；橙=J2 分支 %.1f mil；紫=J3 分支 %.1f mil）" % (
                             gs["common_length_mil"], gs["branch_J2_length_mil"], gs["branch_J3_length_mil"]),
                         {"common": set(gs["common_segment_ids"]), "branch_j2": set(gs["branch_J2_segment_ids"]),
                          "branch_j3": set(gs["branch_J3_segment_ids"]),
                          "common_color": "#27ae60", "j2_color": "#e67e22", "j3_color": "#8e44ad"},
                         [{"color": "#27ae60", "label": "GND 公共返回"}, {"color": "#e67e22", "label": "J2 返回分支"},
                          {"color": "#8e44ad", "label": "J3 返回分支"}, {"color": "#cfd6dc", "label": "其它铜/参考"}]))
    for name, title, hi, legend in imgs:
        svg = build_svg(snap, title, hi, legend)
        sp = os.path.join(out_dir, name + ".svg")
        open(sp, "w", encoding="utf-8", newline="\n").write(svg)
        import re
        w = int(re.search(r'width="(\d+)"', svg).group(1)); h = int(re.search(r'height="(\d+)"', svg).group(1))
        pp = os.path.join(out_dir, name + ".png")
        ok, msg = svg_to_png(svg, pp, w, h)
        result[name] = {"svg": sp, "png": pp if ok else None, "size": [w, h], "png_note": msg}
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--report", default=None)
    a = ap.parse_args()
    r = render_all(a.snapshot, a.out_dir, a.report)
    for k, v in r.items():
        print(k, v["size"], "svg=", bool(v["svg"]), "png=", bool(v["png"]), v.get("png_note"))
