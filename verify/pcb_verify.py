#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线复核 V0.4 PCB 回读快照（不启动 EDA，不写入工程）。

用法：
  python verify/pcb_verify.py --snapshot V0.4-证据/snapshots/pcb_snapshot_after_reopen.json \
      --out-dir OUT [--presave V0.4-证据/snapshots/pcb_snapshot_presave.json]
"""
import argparse, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import pcb_plan as pp
import pcb_compare as pc
import sch_gen as sg


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--presave", default=None)
    ap.add_argument("--plan", default=None)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args(argv)
    plan = json.load(open(args.plan, encoding="utf-8")) if args.plan else pp.build_plan()
    ok, geom = pp.offline_checks(plan)
    snap = json.load(open(args.snapshot, encoding="utf-8"))
    rep = pc.verify_snapshot(snap, plan)
    os.makedirs(args.out_dir, exist_ok=True)
    sg.write_json(os.path.join(args.out_dir, "pcb_verify_report.json"), rep)
    rc = 0 if (ok and rep["overall"]["ok"]) else 1
    print("计划离线几何:", "PASS" if ok else "FAIL")
    print("快照校验:", rep["overall"]["status"], "| 检查:", {k: v for k, v in rep["checks"].items()})
    for e in rep["errors"]:
        print("  ERR:", e)
    print("DRC:", rep["drc"]["verdict"], "state=%s total=%s failedItems=%s" % (
        rep["drc"]["state"], rep["drc"]["totalCount"], rep["drc"]["failedItems"]))
    if args.presave:
        pre = json.load(open(args.presave, encoding="utf-8"))
        cmp = pc.compare_snapshots(pre, snap, plan)
        sg.write_json(os.path.join(args.out_dir, "pcb_compare_report.json"), cmp)
        print("重开比较:", "PASS" if cmp["ok"] else "FAIL", cmp["checks"])
        if not cmp["ok"]:
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
