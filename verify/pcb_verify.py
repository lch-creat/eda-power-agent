#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线复核 V0.4/V0.4.1 PCB 回读快照（不启动 EDA，不写入工程）。

用法：
  python verify/pcb_verify.py --snapshot snapshot_03_after_reopen.json \
      --presave snapshot_02_presave.json --out-dir OUT

退出码：0 = 计划/快照（及可选比较）全部通过；1 = 任一判定失败或证据不足；2 = 输入文件不可读。
新增判定字段（V0.4.1）：capture.ok / geometry.ok / board_outline.closed|edges_ok /
drc.groups_consistent / drc.verdict='inconsistent' / checks.capture_ok|geometry_valid。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import pcb_plan as pp  # noqa: E402
import pcb_compare as pc  # noqa: E402
import sch_gen as sg  # noqa: E402


def _load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser(description="V0.4.1 离线复核 PCB 回读快照")
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--presave", default=None)
    ap.add_argument("--plan", default=None)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args(argv)
    try:
        plan = _load(args.plan) if args.plan else pp.build_plan()
        snap = _load(args.snapshot)
        pre = _load(args.presave) if args.presave else None
    except (OSError, ValueError) as e:
        print("输入不可读：%s" % e)
        return 2
    ok, geom = pp.offline_checks(plan)
    rep = pc.verify_snapshot(snap, plan, drc_required=True)
    os.makedirs(args.out_dir, exist_ok=True)
    sg.write_json(os.path.join(args.out_dir, "pcb_verify_report.json"), rep)
    rc = 0 if (ok and rep["overall"]["ok"]) else 1
    print("计划离线几何:", "PASS" if ok else "FAIL")
    print("采集完整:", "PASS" if rep["capture"]["ok"] else "FAIL",
          "| 几何合法:", "PASS" if rep["geometry"]["ok"] else "FAIL",
          "| 身份: project=%s pcb=%s" % (rep["project"].get("uuid"), rep["pcb"].get("uuid")))
    print("快照校验:", rep["overall"]["status"], "| 检查:", {k: v for k, v in rep["checks"].items()})
    for e in rep["errors"]:
        print("  ERR:", e)
    for e in rep["drc"].get("consistency_errors") or []:
        print("  DRC矛盾:", e)
    d = rep["drc"]
    print("DRC: %s | executed=%s state=%s total=%s failedItems=%s groups_consistent=%s groups_total=%s" % (
        d["verdict"], d["executed"], d["state"], d["totalCount"], d["failedItems"],
        d.get("groups_consistent"), d.get("groups_total")))
    if not d.get("clean_zero_violations"):
        print("  注：%s" % d.get("note"))
    if pre is not None:
        cmp = pc.compare_snapshots(pre, snap, plan)
        sg.write_json(os.path.join(args.out_dir, "pcb_compare_report.json"), cmp)
        print("重开比较:", "PASS" if cmp["ok"] else "FAIL", cmp["checks"])
        for e in cmp["errors"]:
            print("  CMP-ERR:", e)
        if not cmp["ok"]:
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
