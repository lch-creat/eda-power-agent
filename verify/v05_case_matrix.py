#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.5 离线自检矩阵：正例变异 / 反例 / V0.4.2 兼容性，一次跑完并输出证据。

不启动 EDA，不读手算 CSV；只读回读快照 JSON（真实采集）与配置 JSON。
每个案例都经 power_tree.analyze_snapshot → radial_adapter.run（33A radial_dc 交叉核对），
按期望状态校验，并把关键结果写入 case_matrix.json / case_matrix.md。

用法
----
  python -B verify/v05_case_matrix.py --snapshot tests/fixtures/v05_case_b_snapshot.json \
      --config tests/fixtures/v05_case_b_config.json --out-dir OUT \
      [--compat-snapshot tests/fixtures/v05_compat_v042_snapshot.json --compat-config tests/fixtures/v05_compat_v042_config.json]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import power_tree as pt  # noqa: E402
import radial_adapter as ra  # noqa: E402

L_P_COMMON = "93e1f086bcf1e3ba"
L_P_AV = "eefa31242f0b634a"
L_P_AH = "c7daf524591b1f00"
L_P_BV = "75f292a4abf7a7c1"
L_P_BH = "e4c7fd2d298189f4"
L_R_COMMON = "653ac4c0904ed1ae"
L_R_AV = "d513efc6c7aac9c9"
L_R_AH = "367f0d7d1d33ec3b"
L_R_BH = "98fadfac86941945"


def _load(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def _line(snap, lid):
    return next(l for l in snap["lines"] if l["id"] == lid)


def _pad(snap, pid):
    return next(p for p in snap["pads"] if p["id"] == pid)


def _add_line(snap, lid, net, layer, x1, y1, x2, y2, w):
    snap["lines"].append({"id": lid, "net": net, "layer": layer, "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                          "width": w, "locked": False})


def _add_via(snap, vid, net, x, y, hole=12, dia=24, vtype=0):
    v = {"id": vid, "net": net, "x": x, "y": y, "viaType": vtype, "locked": False}
    if hole is not None:
        v["hole"] = hole
    if dia is not None:
        v["diameter"] = dia
    snap["vias"].append(v)


def _via_b(snap, hole=12, dia=24, vtype=0):
    _line(snap, L_P_BV)["layer"] = 2
    _line(snap, L_P_BH)["layer"] = 2
    _add_via(snap, "via_t1", "VIN", 1050, 850, hole, dia, vtype)


def _loops(res):
    out = {}
    for cn, ci in (res.get("conditions") or {}).items():
        out[cn] = {}
        for ld, li in (ci.get("loops") or {}).items():
            out[cn][ld] = (None if li.get("loop_drop_mV") is None else round(li["loop_drop_mV"], 6)) \
                if li.get("enabled") else None
    return out


def build_cases():
    """返回 (name, group, note, expect_status, expect_exit, mutate, extra_assert)。"""
    cases = []

    def add(name, group, note, st, code, fn, extra=None):
        cases.append({"name": name, "group": group, "note": note, "expect_status": st, "expect_exit": code,
                      "mutate": fn, "extra": extra})

    # ---------------- 正例 / 不变量 ----------------
    add("base_real_snapshot", "正例", "真实案例 B 回读快照（3 器件/6 焊盘/10 走线/0 过孔）", "ok", 0, lambda s, c: None,
        {"loops": {"仅A": {"A": 42.5}, "仅B": {"B": 108.0}, "双开": {"A": 72.5, "B": 118.0}},
         "known_loss_mW": {"仅A": 21.25, "仅B": 162.0, "双开": 213.25}})
    add("width_p_common_40_to_20", "正例变异", "公共正线宽 40→20 mil：R 10→20 mΩ；双开 A 92.5 / B 138 mV；总损耗 253.25 mW", "ok", 0,
        lambda s, c: _line(s, L_P_COMMON).update({"width": 20.0}),
        {"loops": {"双开": {"A": 92.5, "B": 138.0}}, "known_loss_mW": {"双开": 253.25}})
    add("current_both_A1.0_B1.5", "正例变异", "双开工况 A 0.5→1.0 A（总 2.5 A）：A 115 mV / B 128 mV；总损耗 307 mW", "ok", 0,
        lambda s, c: next(cd for cd in c["conditions"] if cd["name"] == "双开").update({"currents_A": {"A": 1.0, "B": 1.5}}),
        {"loops": {"双开": {"A": 115.0, "B": 128.0}}, "known_loss_mW": {"双开": 307.0}})
    def _split(s, c):
        s["lines"] = [l for l in s["lines"] if l["id"] != L_P_COMMON]
        _add_line(s, "split_a", "VIN", 1, 250, 850, 650, 850, 40)
        _add_line(s, "split_b", "VIN", 1, 650, 850, 1050, 850, 40)
    add("split_segment", "不变量", "公共正线拆成两段（650,850 处）", "ok", 0, _split)
    def _reverse(s, c):
        for lid in (L_P_COMMON, L_P_AV, L_R_BH):
            l = _line(s, lid)
            l["x1"], l["y1"], l["x2"], l["y2"] = l["x2"], l["y2"], l["x1"], l["y1"]
    add("reverse_line_direction", "不变量", "3 条走线段起止点对调", "ok", 0, _reverse)
    def _rename_translate(s, c):
        ren = {"J1": "PWR_IN", "J2": "LOAD_A", "J3": "LOAD_B"}
        for comp in s["components"]:
            comp["designator"] = ren[comp["designator"]]
        for l in s["lines"]:
            l["x1"] += 5000; l["x2"] += 5000; l["y1"] -= 3000; l["y2"] -= 3000
        for p in s["pads"]:
            p["x"] += 5000; p["y"] -= 3000
        for comp in s["components"]:
            comp["x"] += 5000; comp["y"] -= 3000
        # 配置随位号改名（物理身份不变）
        c["sources"][0]["positive"] = "PWR_IN.2"; c["sources"][0]["negative"] = "PWR_IN.1"
        c["loads"][0]["positive"] = "LOAD_A.2"; c["loads"][0]["negative"] = "LOAD_A.1"
        c["loads"][1]["positive"] = "LOAD_B.2"; c["loads"][1]["negative"] = "LOAD_B.1"
    add("rename_designators_and_translate", "不变量", "位号 J1/J2/J3→PWR_IN/LOAD_A/LOAD_B 且全图平移 (+5000,-3000) mil", "ok", 0, _rename_translate)
    def _ids(s, c):
        for i, l in enumerate(s["lines"]):
            l["id"] = "W%03d" % i
        for ci, comp in enumerate(s["components"]):
            old = comp["id"]; new = "cmp%02d" % ci
            for p in s["pads"]:
                if p["id"].startswith(old):
                    p["id"] = new + p["id"][len(old):]
            comp["id"] = new
    add("change_primitive_ids", "不变量", "换走线/器件/焊盘图元 ID（保持焊盘归属前缀）", "ok", 0, _ids)
    add("sheet_only_partial", "正例变异", "仅给显式方阻 0.5 mΩ/sq：R/压降仍按方阻算出，但厚度/电阻率缺失 → partial", "partial", 5,
        lambda s, c: c.update({"parameters": {"source": "仅显式方阻 0.5 mΩ/sq（自检）", "sheet_resistance_mOhm_per_sq": 0.5}}),
        {"loops": {"双开": {"A": 72.5, "B": 118.0}}, "known_loss_mW": {"双开": 213.25}})
    add("missing_parameter_source_note", "正例变异", "缺 parameters.source：数值照常，missing/warnings 明确", "ok", 0,
        lambda s, c: c["parameters"].pop("source"))

    # ---------------- 反例 / 边界 ----------------
    add("cross_layer_without_via", "反例-断路", "B 支路水平段改层 2、同坐标但无过孔 → 不合并，正极树断路", "open", 4,
        lambda s, c: _line(s, L_P_BH).update({"layer": 2}))
    add("return_path_broken", "反例-断路", "删 A 回线竖段 → 负极树断路、A 负极不可达；正极树仍保留", "open", 4,
        lambda s, c: s["lines"].remove(_line(s, L_R_AV)))
    add("endpoint_loadA_pos_on_GND", "反例-端点误配", "负载 A 正端填成 GND 焊盘 J2.1", "input_error", 2,
        lambda s, c: c["loads"][0].update({"positive": "J2.1"}))
    add("endpoint_unknown_ref", "反例-端点未知", "源正端填不存在的 J9.2 → 提示人工确认", "input_error", 2,
        lambda s, c: c["sources"][0].update({"positive": "J9.2"}))
    add("pad_without_net", "反例-多义端点", "负载 A 正端焊盘无网络 → 无法判定归属，提示人工确认", "input_error", 2,
        lambda s, c: _pad(s, "72b24f93fbfa2d5de10").update({"net": ""}))
    add("parallel_duplicate_line", "反例-环路/并联", "复制 A 正支路竖段形成并联路径 → 拒绝定量，不按最短路/平均分流", "unsupported", 3,
        lambda s, c: _add_line(s, "p_a_v_dup", "VIN", 1, 1050, 850, 1050, 1350, 20))
    add("multi_source", "反例-多源", "配置两个源 → 仅支持单源，拒绝计算", "unsupported", 3,
        lambda s, c: c["sources"].append({"id": "SRC2", "positive": "J2.2", "negative": "J2.1"}))
    add("copper_pour_polygon", "反例-铺铜", "铜层（层 1）出现多边形铜（含仅边框）→ 未建模，拒绝定量", "unsupported", 3,
        lambda s, c: s["polylines"].append({"id": "pour_frame", "layer": 1, "polygon": [[100, 100], [200, 100], [200, 200], [100, 200], [100, 100]]}))
    add("missing_copper_thickness", "反例-缺厚度", "缺 copper_thickness_um：拓扑/电流保留，R/压降/损耗未核算", "partial", 5,
        lambda s, c: c["parameters"].pop("copper_thickness_um"),
        {"loops": {"双开": {"A": None, "B": None}}, "known_loss_mW": {"双开": 0.0}})
    add("missing_resistivity", "反例-缺电阻率", "缺 resistivity_ohm_m：同上", "partial", 5,
        lambda s, c: c["parameters"].pop("resistivity_ohm_m"),
        {"loops": {"双开": {"A": None, "B": None}}, "known_loss_mW": {"双开": 0.0}})
    add("via_branch_unknown_barrel", "反例-过孔孔壁未知", "B 支路经层 2 走线与 1 个 VIN 过孔回顶层：A 环路 72.5 mV 仍可确认，B 因孔壁未知不报压降", "partial", 5,
        lambda s, c: _via_b(s, 12, 24),
        {"loops": {"双开": {"A": 72.5, "B": None}}, "known_loss_mW": {"双开": 213.25}})
    add("via_missing_hole_diameter", "反例-过孔几何缺失", "过孔缺 hole/diameter：孔盘半径不可用，仅按中心点连接；状态 partial，已知平面铜照算", "partial", 5,
        lambda s, c: _via_b(s, None, None),
        {"loops": {"双开": {"A": 72.5, "B": None}}, "known_loss_mW": {"双开": 213.25}})
    add("via_non_through_type", "反例-非通孔过孔", "viaType=1（盲/埋孔语义未建模）不跨层 → B 支路开路", "open", 4,
        lambda s, c: _via_b(s, 12, 24, 1))
    add("conflict_track_track", "反例-异网冲突", "层 1 加一段 GND 走线穿过 VIN 公共段 → 报告冲突", "conflict", 7,
        lambda s, c: _add_line(s, "bad_gnd_l1", "GND", 1, 400, 800, 400, 900, 30))
    add("conflict_track_pad", "反例-异网冲突", "层 2 加 VIN 线压到 J2.1(GND, 金属化通孔) 焊盘 → 线-焊盘冲突", "conflict", 7,
        lambda s, c: _add_line(s, "bad_vin_l2", "VIN", 2, 1650, 1250, 1750, 1250, 20))
    add("conflict_pad_pad", "反例-异网冲突", "J3.2(VIN) 焊盘移到 J2.1(GND) 上 → 焊盘-焊盘冲突", "conflict", 7,
        lambda s, c: _pad(s, "ef7b8d1406fc368fe10").update({"x": 1750, "y": 1240}))
    add("snapshot_ok_false", "反例-采集不完整", "快照 ok=false", "input_error", 2, lambda s, c: s.update({"ok": False}))
    add("snapshot_errors_nonempty", "反例-采集不完整", "快照 errors=['boom']", "input_error", 2, lambda s, c: s.update({"errors": ["boom"]}))
    add("snapshot_two_pcbs", "反例-采集不完整", "快照 pcbs 列表含 2 块板", "input_error", 2,
        lambda s, c: s.update({"pcbs": s["pcbs"] + [dict(s["pcbs"][0], uuid="other")]}))
    add("config_not_object", "反例-输入错误", "配置不是 JSON 对象", "input_error", 2, lambda s, c: None)
    add("invalid_thickness_string", "反例-参数无效", "copper_thickness_um='35'（字符串）→ 按不完整报告", "partial", 5,
        lambda s, c: c["parameters"].update({"copper_thickness_um": "35"}),
        {"loops": {"双开": {"A": None, "B": None}}})
    return cases


def compat_cases(snap, cfg):
    def _noop(s, c):
        pass
    return [{"name": "compat_v042_archive_snapshot", "group": "兼容性复测",
             "note": "V0.4.2 归档隔离工程回读快照 + 显式参考点（源正 L1.2=VOUT 输出端 / 源负 J1.2=GND / 负载 J2、J3）；"
                     "VOUT 树 9 平面铜边完整；GND 树 27 边含 5 条未知孔壁过孔支路（不服务负载、电流 0）→ partial",
             "expect_status": "partial", "expect_exit": 5, "mutate": _noop, "extra": None}]


def summarize(res, expect_status, expect_exit, extra, checks):
    rd = res.get("radial_dc") or {}
    out = {
        "expect": {"status": expect_status, "exit_code": expect_exit},
        "observed": {"status": res.get("status"), "exit_code": res.get("exit_code"), "ok": res.get("ok")},
        "errors": (res.get("errors") or [])[:4],
        "warnings": (res.get("warnings") or [])[:4],
        "missing": res.get("missing") or [],
        "radial_dc": {"executed": rd.get("executed"), "status": rd.get("status"),
                      "cross_check_ok": (rd.get("cross_check") or {}).get("ok"),
                      "mismatch_count": len((rd.get("cross_check") or {}).get("mismatches") or []),
                      "vendor_sha256": rd.get("vendor_sha256")},
        "loops_mV": _loops(res),
        "known_loss_mW": {k: (None if v is None else round(v, 6)) for k, v in
                          ((c, (rd.get("conditions") or {}).get(c, {}).get("known_loss_mW")) for c in (res.get("conditions") or {}))},
        "conservation_ok": {c: ci.get("conservation_ok") for c, ci in (res.get("conditions") or {}).items()},
        "branch_rows": [{"side": b["side"], "class": b["class"], "length_mil": round(b["length_mil"], 3),
                         "width_mil": b["width_mil"], "resistance_mOhm": None if b["resistance_mOhm"] is None else round(b["resistance_mOhm"], 6),
                         "copper_resistance_mOhm": None if b["copper_resistance_mOhm"] is None else round(b["copper_resistance_mOhm"], 6),
                         "via_count": b["via_count"], "complete": b["resistance_complete"],
                         "unresolved": b.get("unresolved")}
                        for b in (res.get("branch_rows") or [])],
        "trees": {sd: {"status": (res.get("trees") or {}).get(sd, {}).get("status"),
                       "net": (res.get("trees") or {}).get(sd, {}).get("net"),
                       "graph": (res.get("trees") or {}).get(sd, {}).get("graph")}
                  for sd in ("positive", "negative") if (res.get("trees") or {}).get(sd)},
        "checks": checks,
    }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--compat-snapshot", default=None)
    ap.add_argument("--compat-config", default=None)
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    snap0, cfg0 = _load(args.snapshot), _load(args.config)
    groups = [("case_b", snap0, cfg0, build_cases())]
    if args.compat_snapshot and args.compat_config:
        groups.append(("compat_v042", _load(args.compat_snapshot), _load(args.compat_config),
                       compat_cases(_load(args.compat_snapshot), _load(args.compat_config))))
    os.makedirs(args.out_dir, exist_ok=True)
    all_out, failures = [], []
    for gname, s0, c0, cases in groups:
        for case in cases:
            s, c = copy.deepcopy(s0), copy.deepcopy(c0)
            if case["name"] == "config_not_object":
                c = []
            else:
                case["mutate"](s, c)
            res = pt.analyze_snapshot(s, c)
            rd = ra.run(res)
            res["radial_dc"] = rd
            checks = []
            checks.append(("status", res["status"] == case["expect_status"], "%s/%s" % (res["status"], case["expect_status"])))
            checks.append(("exit_code", res["exit_code"] == case["expect_exit"], "%s/%s" % (res["exit_code"], case["expect_exit"])))
            st = res["status"]
            if st in ("ok", "partial"):
                checks.append(("radial_executed", rd.get("executed") is True, str(rd.get("executed"))))
                checks.append(("radial_cross_check_ok", (rd.get("cross_check") or {}).get("ok") is True,
                               str((rd.get("cross_check") or {}).get("mismatches"))))
                checks.append(("radial_status_consistent",
                               (rd.get("status") == "PARTIAL") == any(
                                   e.get("resistance_mOhm") is None for sd in ("positive", "negative")
                                   for e in (res["trees"].get(sd, {}).get("edges") or [])), str(rd.get("status"))))
                checks.append(("conservation_ok", all(bool(v) for v in
                                                      (ci.get("conservation_ok") for ci in res["conditions"].values()) if v is not None),
                               str({k: ci.get("conservation_ok") for k, ci in res["conditions"].items()})))
                expect_partial = st == "partial"
                if gname == "case_b" and case["name"] in ("base_real_snapshot", "width_p_common_40_to_20", "current_both_A1.0_B1.5",
                                                           "split_segment", "reverse_line_direction",
                                                           "rename_designators_and_translate", "change_primitive_ids",
                                                           "missing_parameter_source_note"):
                    checks.append(("radial_status_OK", rd.get("status") == "OK", str(rd.get("status"))))
            else:
                checks.append(("radial_skipped", rd.get("executed") is False, str(rd.get("executed"))))
            extra = case.get("extra") or {}
            loops = _loops(res)
            for cn, ld_map in (extra.get("loops") or {}).items():
                for ld, exp_v in ld_map.items():
                    got = loops.get(cn, {}).get(ld, "missing")
                    ok = (got is None and exp_v is None) or (isinstance(got, (int, float)) and exp_v is not None and abs(got - exp_v) <= 1e-6)
                    checks.append(("loop:%s:%s" % (cn, ld), ok, "%s/%s" % (got, exp_v)))
            for cn, exp_v in (extra.get("known_loss_mW") or {}).items():
                got = (rd.get("conditions") or {}).get(cn, {}).get("known_loss_mW")
                ok = got is not None and abs(got - exp_v) <= 1e-6
                checks.append(("known_loss:%s" % cn, ok, "%s/%s" % (None if got is None else round(got, 6), exp_v)))
            # 不变量案例：物理签名必须与 base 一致
            if case["group"] == "不变量":
                pass  # 由下方与 base 的签名比对
            entry = {"group": gname, "case": case["name"], "set": case["group"], "note": case["note"]}
            entry.update(summarize(res, case["expect_status"], case["expect_exit"], extra, []))
            entry["signature"] = _signature(res)
            entry["checks"] = [{"name": n, "ok": bool(ok), "detail": d} for n, ok, d in checks]
            all_out.append(entry)
            bad = [c for c in entry["checks"] if not c["ok"]]
            if bad:
                failures.append((case["name"], bad))
            print("%-4s %-36s status=%-11s exit=%d radial=%s/%s checks=%d" % (
                "OK" if not bad else "FAIL", case["name"], res["status"], res["exit_code"],
                "skip" if not rd.get("executed") else rd.get("status"),
                "ok" if (rd.get("cross_check") or {}).get("ok") else "-", len(checks)))
    # 不变量比对
    base = next(e for e in all_out if e["case"] == "base_real_snapshot")
    for e in all_out:
        if e["set"] == "不变量":
            same = e["signature"] == base["signature"]
            e["checks"].append({"name": "invariant_vs_base", "ok": same, "detail": "physical signature equal"})
            if not same:
                failures.append((e["case"], [{"name": "invariant_vs_base"}]))
    # 写入
    with open(os.path.join(args.out_dir, "case_matrix.json"), "w", encoding="utf-8") as f:
        json.dump({"schema": "voltreach.v05.case_matrix.v1", "input_snapshot": os.path.basename(args.snapshot),
                   "input_config": os.path.basename(args.config), "cases": all_out}, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    lines = ["# V0.5 自检矩阵（正例变异 / 反例 / V0.4.2 兼容性）", "",
             "| # | 分类 | 案例 | 说明 | 期望 | 实际 | 退出码 | radial_dc | 交叉核对 | 检查 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for i, e in enumerate(all_out, 1):
        ok = all(c["ok"] for c in e["checks"])
        lines.append("| %d | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            i, e["group"] + "/" + e["set"], e["case"], e["note"],
            e["expect"]["status"], e["observed"]["status"], e["observed"]["exit_code"],
            "跳过" if not e["radial_dc"]["executed"] else e["radial_dc"]["status"],
            "通过" if e["radial_dc"]["cross_check_ok"] else "—",
            "%d/%d" % (sum(1 for c in e["checks"] if c["ok"]), len(e["checks"])) if ok else "**FAIL**"))
    lines += ["", "合计 %d 个案例；失败 %d 个。" % (len(all_out), len(failures)), ""]
    with open(os.path.join(args.out_dir, "case_matrix.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    if failures:
        print("FAILURES:", failures)
        return 1
    print("ALL %d CASES PASS" % len(all_out))
    return 0


def _signature(res):
    return {
        "branches": sorted(
            [b["side"], b["class"], round(b["length_mil"], 6), round(b["width_mil"] or 0.0, 6),
             None if b["resistance_mOhm"] is None else round(b["resistance_mOhm"], 9),
             [[c, round(pc["current_A"], 9), None if pc["drop_mV"] is None else round(pc["drop_mV"], 9),
               None if pc["loss_mW"] is None else round(pc["loss_mW"], 9)] for c, pc in b["per_condition"].items()]]
            for b in res.get("branch_rows") or []),
        "loops": {c: {ld: [li.get("enabled"), None if li.get("loop_drop_mV") is None else round(li["loop_drop_mV"], 9)]
                      for ld, li in ci["loops"].items()} for c, ci in (res.get("conditions") or {}).items()},
    }


if __name__ == "__main__":
    sys.exit(main())
