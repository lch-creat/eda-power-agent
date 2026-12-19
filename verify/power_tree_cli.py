#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.5 命令行入口：真实工程快照 + 端点/工况配置 → 双负载供电与回流树形网络报告。

用法
----
  python -B verify/power_tree_cli.py --snapshot SNAP.json --config CFG.json \
      [--load-spec SPEC.json] [--out-dir DIR] [--project-dir 隔离工程目录] [--text]

  --load-spec 给出 V0.6 负载电压与电流反求规格（source_v / limits_v / vary / feedback / provenance 及可选
  source_max_a / edge_max_a）：在 V0.5 结果上叠加 V0.6 评估；此时进程退出码按 V0.6 工程汇总：
  0=全部开启负载合格(PASS)、1=完成计算但有超限(FAIL)、2=输入错误或未能判定(INPUT_ERROR/UNDETERMINED)；
  COMPUTED 求解状态不等于工程合格，stdout 同时打印 V0.5 与 V0.6 两段摘要。

  --html [PATH] 由同一次分析输出的快照/树/正式判定生成单文件可交互 HTML 报告（复用 39A 界面，离线打开，
  无需网络或 Python 服务）：给出 PATH 写到该路径；只写 --html 不带 PATH 且同时有 --out-dir 时写
  <out-dir>/voltreach_report.html。是否带 --load-spec 均可（无 spec 时仅展示 V0.5 几何/损耗，不作电压判定）。
  HTML 不改变分析退出码；若报告写出失败则退出码为 2 并在 stderr 说明。

说明
----
  * 只读快照 JSON 与配置 JSON；分析器 power_tree.py 不读布局计划、手算 CSV 或任何固定坐标；
  * 若给出 --project-dir，会在分析前后各取一次目录清单（相对路径/大小/SHA256），证明只读未写工程；
  * 几何/网络抽取由 power_tree.py 完成；数值求解交给 33A radial_dc.py（verify/vendor/radial_dc），
    并与 power_tree 自带算术逐边/逐负载/逐工况交叉核对；不一致时状态降为 unknown（退出码 6）；
  * 不带 --load-spec 时退出码（V0.5）：0 ok / 2 input_error / 3 unsupported / 4 open / 5 partial / 6 unknown / 7 conflict。

输出文件（--out-dir 下）
----------------------
  result.json / summary.txt / branch_table.csv / edge_table.csv / conditions_summary.csv
  radial_model.json / radial_report.json（若径向求解器执行）
  voltage_report.json / voltage_summary.txt / voltage_load_table.csv / voltage_inverse_table.csv /
  voltage_constraints.csv / voltage_shared_segments.csv（若给出 --load-spec）
  voltreach_report.html 或 --html 指定路径（单文件离线交互报告）
  project_manifest_before.json / project_manifest_after.json（若给出 --project-dir）
  manifest.json（输入哈希、输出文件、只读结论、状态）
"""
from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import power_tree as pt  # noqa: E402
import radial_adapter as ra  # noqa: E402
import sch_gen as sg  # noqa: E402
import volt_assess as va  # noqa: E402
from v07_report import generator as report_gen  # noqa: E402

CLASS_LABEL = {"common": "共用段"}


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _class_label(side, cls):
    if cls in CLASS_LABEL:
        return ("正极" if side == "positive" else "负极") + "共用段"
    if cls.startswith("branch:"):
        return ("正极" if side == "positive" else "负极") + cls.split(":", 1)[1] + "分支"
    if cls.startswith("shared:"):
        return "共享段(" + cls.split(":", 1)[1] + ")"
    return cls


def _num(v, nd=6):
    if v is None:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return ("%." + str(nd) + "f") % float(v)
    return str(v)


def _load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    return path


def _write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow(r)
    return path


def _result_files(res):
    """生成 CSV 行的纯函数（便于测试）。"""
    branch_rows, edge_rows, cond_rows = [], [], []
    rad = res.get("radial_dc") or {}
    for b in res.get("branch_rows") or []:
        for cn, pc in (b.get("per_condition") or {}).items():
            branch_rows.append([
                cn, b["side"], _class_label(b["side"], b["class"]), b["class"], "+".join(b.get("served_loads") or []),
                _num(b["length_mil"], 3), _num(b.get("width_mil"), 3), _num(b.get("resistance_mOhm"), 6),
                _num(b.get("copper_resistance_mOhm"), 6), "是" if b.get("resistance_complete") else "否",
                b.get("via_count"), _num(pc.get("current_A"), 6), _num(pc.get("drop_mV"), 6), _num(pc.get("loss_mW"), 6),
                _num(pc.get("copper_drop_mV"), 6), _num(pc.get("copper_loss_mW"), 6),
                b.get("unresolved") or "",
            ])
    for side in ("positive", "negative"):
        for e in (res.get("trees", {}).get(side, {}).get("edges") or []):
            for cn, pc in (e.get("per_condition") or {}).items():
                edge_rows.append([
                    cn, e["id"], side, e["kind"], e.get("primitive_id") or "", e.get("net") or "",
                    e.get("layer"), _num(e.get("x1"), 3), _num(e.get("y1"), 3), _num(e.get("x2"), 3), _num(e.get("y2"), 3),
                    _num(e.get("length_mil"), 3), _num(e.get("width_mil"), 3), _num(e.get("resistance_mOhm"), 6),
                    e.get("resistance_basis") or "", _num(pc.get("current_A"), 6), _num(pc.get("drop_mV"), 6),
                    _num(pc.get("loss_mW"), 6), "+".join(e.get("served_loads") or []), e.get("class") or "",
                    e["from"]["node"], e["to"]["node"],
                ])
    for cn, ci in (res.get("conditions") or {}).items():
        pc = (res.get("trees", {}).get("positive", {}).get("conditions", {}) or {}).get(cn) or {}
        nc = (res.get("trees", {}).get("negative", {}).get("conditions", {}) or {}).get(cn) or {}
        rc = (rad.get("conditions") or {}).get(cn) or {}
        for ld, li in (ci.get("loops") or {}).items():
            rl = (rc.get("loads") or {}).get(ld)
            cond_rows.append([
                cn, ld, "是" if li.get("enabled") else "否", _num(li.get("loop_drop_mV"), 6),
                _num(li.get("positive_side_drop_mV"), 6), _num(li.get("negative_side_drop_mV"), 6),
                "是" if li.get("complete") else "否", li.get("reason") or "", ";".join(li.get("unresolved") or []),
                _num(ci.get("total_source_current_A"), 6), _num(pc.get("root_adjacent_current_sum_A"), 6),
                _num(nc.get("root_adjacent_current_sum_A"), 6), "是" if ci.get("conservation_ok") else "否",
                rad.get("status") or "",
                _num(None if rl is None or rl.get("drop_v") is None else rl["drop_v"] * 1000.0, 6),
                _num(rc.get("known_loss_mW"), 6),
                "通过" if (rad.get("cross_check") or {}).get("ok") else ("跳过" if not rad.get("executed") else "未通过"),
            ])
    return branch_rows, edge_rows, cond_rows


BRANCH_HEADER = ["工况", "侧", "物理段", "类别代码", "下游负载", "长度_mil", "宽度_mil", "电阻_mOhm", "平面铜电阻_mOhm",
                 "电阻完整", "过孔数", "电流_A", "压降_mV", "损耗_mW", "平面铜压降_mV", "平面铜损耗_mW", "未核算原因"]
EDGE_HEADER = ["工况", "边ID", "侧", "类型", "图元ID", "网络", "层", "起点x", "起点y", "终点x", "终点y", "长_mil", "宽_mil",
               "电阻_mOhm", "电阻依据", "电流_A", "压降_mV", "损耗_mW", "下游负载", "类别", "起点节点", "终点节点"]
COND_HEADER = ["工况", "负载", "使能", "环路压降_mV", "正侧压降_mV", "负侧压降_mV", "完整", "电压未判原因", "未核算电阻项",
               "总电流_A", "正侧根相邻电流和_A", "负侧根相邻电流和_A", "根部电流守恒", "径向求解器状态",
               "径向环路压降_mV", "径向已知损耗合计_mW", "交叉核对"]


def run_pipeline(snapshot_path, config_path, project_dir=None, load_spec_path=None):
    """读取快照与配置 → power_tree 抽图 → radial_dc 求解/交叉核对 →（可选）V0.6 电压/反求评估 → (result, meta)。"""
    snap = _load_json(snapshot_path)
    cfg = _load_json(config_path)
    meta = {"snapshot_path": os.path.abspath(snapshot_path), "snapshot_sha256": _sha256(snapshot_path),
            "config_path": os.path.abspath(config_path), "config_sha256": _sha256(config_path), "source": "independent_snapshot"}
    ro = None
    before = None
    if project_dir:
        before = sg.tree_manifest(project_dir)
    result = pt.analyze_snapshot(snap, cfg, meta)
    rd = ra.run(result)
    result["radial_dc"] = rd
    if result.get("status") in ("ok", "partial") and (rd.get("cross_check") or {}).get("ok") is not True:
        reasons = [m for m in ((rd.get("cross_check") or {}).get("mismatches") or [])][:5]
        result["errors"].append("径向求解器 radial_dc 交叉核对未通过或未执行（%s）：%s" % (rd.get("reason"), reasons))
        result["status"] = "unknown"
        result["exit_code"] = pt.STATUS_EXIT["unknown"]
    result["ok"] = result["status"] == "ok"
    result["meta"] = {"snapshot_path": meta["snapshot_path"], "config_path": meta["config_path"],
                      "snapshot_sha256": meta["snapshot_sha256"], "config_sha256": meta["config_sha256"]}
    if project_dir:
        after = sg.tree_manifest(project_dir)
        changed = sorted(rel for rel in (set(before) | set(after)) if before.get(rel) != after.get(rel))
        ro = {"checked": True, "project_dir": os.path.abspath(project_dir), "unchanged": not changed,
              "files_before": len(before), "files_after": len(after), "changed": changed,
              "method": "分析前后各取目录清单（相对路径/大小/SHA256）比对"}
        result["read_only"] = ro
        if changed:
            result["warnings"].append("分析前后工程目录清单发生变化：%s" % changed[:10])
        result["_project_manifests"] = {"before": before, "after": after}
    if load_spec_path:
        spec_abs = os.path.abspath(load_spec_path)
        spec, spec_sha, spec_err = None, None, None
        try:
            spec = _load_json(load_spec_path)
            spec_sha = _sha256(load_spec_path)
        except Exception as exc:  # 非法 JSON/不可读 → 输入错误评估，不崩溃
            spec_err = "load spec 读取失败（%s）：%s" % (load_spec_path, exc)
        if spec_err:
            assessment = va._input_error_from_spec([spec_err], {"provider": "v05_snapshot", "spec_path": spec_abs},
                                                   None, "v05_snapshot")
        else:
            assessment = va.assess_v06(result, spec, spec_path=spec_abs, spec_sha256=spec_sha)
        result["voltage_assessment"] = assessment
        result["meta"]["spec_path"] = spec_abs
        result["meta"]["spec_sha256"] = spec_sha
    return result, meta


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="VoltReach V0.5 双负载供电与回流树形网络分析（真实 PCB 回读快照 + 33A radial_dc）")
    ap.add_argument("--snapshot", required=True, help="真实回读快照 JSON（readback_pcb.js 输出）")
    ap.add_argument("--config", required=True, help="端点/工况/参数配置 JSON（不读手算 CSV）")
    ap.add_argument("--out-dir", default=None, help="输出目录（写 result.json 及各表）")
    ap.add_argument("--project-dir", default=None, help="隔离工程目录（只读分析前后清单比对）")
    ap.add_argument("--load-spec", default=None, help="V0.6 负载电压与电流反求规格 JSON（可选；给出后进程退出码按 V0.6 工程汇总 0/1/2）")
    ap.add_argument("--html", nargs="?", const="AUTO", default=None, metavar="PATH",
                    help="生成可独立打开的交互式 HTML 报告（给出 PATH；或只写 --html 配合 --out-dir 写到 <out-dir>/voltreach_report.html）")
    ap.add_argument("--text", action="store_true", help="在标准输出打印中文摘要")
    args = ap.parse_args(argv)
    if args.html == "AUTO" and not args.out_dir:
        sys.stderr.write("--html 需要给出输出路径，或同时提供 --out-dir（写到 <out-dir>/voltreach_report.html）\n")
        return 2

    result, meta = run_pipeline(args.snapshot, args.config, args.project_dir, args.load_spec)
    manifests = result.pop("_project_manifests", None)
    written = []
    out_dir = args.out_dir
    html_target = None
    if args.html:
        html_target = os.path.join(out_dir, "voltreach_report.html") if args.html == "AUTO" else args.html
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        written.append(_write_json(os.path.join(out_dir, "result.json"), result))
        br, er, cr = _result_files(result)
        written.append(_write_csv(os.path.join(out_dir, "branch_table.csv"), BRANCH_HEADER, br))
        written.append(_write_csv(os.path.join(out_dir, "edge_table.csv"), EDGE_HEADER, er))
        written.append(_write_csv(os.path.join(out_dir, "conditions_summary.csv"), COND_HEADER, cr))
        rad = result.get("radial_dc") or {}
        if rad.get("model") is not None:
            written.append(_write_json(os.path.join(out_dir, "radial_model.json"), rad["model"]))
        if rad.get("report") is not None:
            written.append(_write_json(os.path.join(out_dir, "radial_report.json"), rad["report"]))
        if manifests:
            written.append(_write_json(os.path.join(out_dir, "project_manifest_before.json"), manifests["before"]))
            written.append(_write_json(os.path.join(out_dir, "project_manifest_after.json"), manifests["after"]))
        text = pt.summarize_text(result) + "\n"
        if result.get("read_only"):
            ro = result["read_only"]
            text += "只读核对：分析前后工程目录清单%s（%d → %d 个文件）\n" % (
                "一致，未写入工程" if ro["unchanged"] else "发生变化：%s" % ro["changed"], ro["files_before"], ro["files_after"])
        assessment = result.get("voltage_assessment")
        if assessment is not None:
            vtext = va.summarize_v06(assessment)
            written.append(_write_json(os.path.join(out_dir, "voltage_report.json"), assessment))
            vsp = os.path.join(out_dir, "voltage_summary.txt")
            with open(vsp, "w", encoding="utf-8") as f:
                f.write(vtext)
            written.append(vsp)
            lr, ir, cr, sr = va.voltage_tables(assessment)
            written.append(_write_csv(os.path.join(out_dir, "voltage_load_table.csv"), va.V06_LOAD_HEADER, lr))
            written.append(_write_csv(os.path.join(out_dir, "voltage_inverse_table.csv"), va.V06_INV_HEADER, ir))
            written.append(_write_csv(os.path.join(out_dir, "voltage_constraints.csv"), va.V06_CON_HEADER, cr))
            written.append(_write_csv(os.path.join(out_dir, "voltage_shared_segments.csv"), va.V06_SHARED_HEADER, sr))
            text += "\n" + vtext
        sp = os.path.join(out_dir, "summary.txt")
        with open(sp, "w", encoding="utf-8") as f:
            f.write(text)
        written.append(sp)
    html_info, html_error = None, None
    if args.html:
        try:
            snap_data = _load_json(args.snapshot)
            html_info = report_gen.write_report(html_target, result, snap_data,
                                                snapshot_sha256=meta.get("snapshot_sha256"),
                                                config_sha256=meta.get("config_sha256"),
                                                spec_sha256=(result.get("meta") or {}).get("spec_sha256"))
            if out_dir:
                written.append(html_info["path"])
        except Exception as exc:  # 报告写出失败需显式报错，不静默
            html_error = str(exc)
            sys.stderr.write("交互报告生成失败：%s\n" % html_error)
    if out_dir:
        manifest = {"generated_at": _now(), "tool": "power_tree_cli.py / power_tree %s + radial_adapter (+ volt_assess v06)" % pt.SCHEMA,
                    "inputs": meta, "status": result["status"], "exit_code": result["exit_code"],
                    "read_only": result.get("read_only"), "outputs": [{"file": os.path.basename(p), "size": os.path.getsize(p),
                                                                       "sha256": _sha256(p)} for p in written]}
        if assessment is not None:
            manifest["voltage_assessment"] = {"status": assessment.get("status"),
                                              "engineering": (assessment.get("verdict") or {}).get("engineering"),
                                              "exit_code": (assessment.get("verdict") or {}).get("exit_code"),
                                              "note": "带 --load-spec 时进程退出码取此 exit_code（0 PASS/1 FAIL/2 未定或输入错误）"}
        if html_info is not None:
            manifest["html_report"] = {"file": os.path.basename(html_info["path"]), "size": html_info["size"],
                                       "sha256": html_info["sha256"], "schema": report_gen.SCHEMA,
                                       "note": "单文件离线交互报告，不改变工程结论与退出码"}
        elif html_error is not None:
            manifest["html_report"] = {"status": "error", "error": html_error}
        _write_json(os.path.join(out_dir, "manifest.json"), manifest)
    if args.text or not out_dir:
        sys.stdout.write(pt.summarize_text(result) + "\n")
        if result.get("voltage_assessment") is not None:
            sys.stdout.write("\n" + va.summarize_v06(result["voltage_assessment"]))
    if html_error is not None:
        return 2
    if result.get("voltage_assessment") is not None:
        return int((result["voltage_assessment"].get("verdict") or {}).get("exit_code", 2))
    return int(result.get("exit_code", 2))


if __name__ == "__main__":
    sys.exit(main())
