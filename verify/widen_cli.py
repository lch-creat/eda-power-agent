#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.8：隔离工程副本上的局部加宽（安全预检 / 执行 / 保存重开复验 / 回退演练 / 对比报告）。

严格遵循 42 号开工单：
  * 只接受路径位于允许的隔离根目录、名称含“隔离副本”的本轮新建工程；绝不写入案例 B 源工程或用户工程；
  * 预检默认只读（plan/apply 都先做空间预检），只有显式 `apply` 且在隔离副本上才调用 EDA 写入；
  * 只按原始图元 ID 局部加宽（`pcb_js/widen_local.js`），不使用整网加宽的 `act/widen.js`；
  * 电气候选排序直接调用 vendored 42A（`verify/vendor/width42a/rank_width.py`），不重写算法、不写死结果；
  * 失败时不自动回滚、不猜 ID 重写、不删除目录；回退验证用“修改前保留的基线副本”恢复到新的隔离目录后重读核对。

子命令
------
  baseline : 打开隔离副本 → 真实回读（含 DRC）→ V0.5–V0.7 分析 → 可选备份本轮基线与清单
  plan     : 读取基线快照/结果 → 导出真实约束 policy → 42A 排序 → 空间预检 → 计划（默认仅预演）
  apply    : 在隔离副本上先做实时预检，通过后按图元 ID 局部加宽 → 保存 → 关闭自建会话 → 重开回读
  drill    : 在可丢弃副本中写入第一段后注入测试异常 → 记录失败现场 → 基线恢复至新隔离副本并重读核对
  report   : 生成修改前后对比 JSON 与可交互 HTML（复用 V0.7 页面并加 V0.8 改板对比区）
"""
from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import power_tree_cli as ptcli  # noqa: E402
import sch_gen as sg  # noqa: E402
import pcb_gen as pg  # noqa: E402
import widen_precheck as wp  # noqa: E402
import widen_diff as wd  # noqa: E402
from v07_report import generator as report_gen  # noqa: E402

SCHEMA_PLAN = "voltreach.v08.plan.v1"
SCHEMA_APPLY = "voltreach.v08.apply.v1"
SCHEMA_DRILL = "voltreach.v08.drill.v1"
SCHEMA_WIDEN = "voltreach.v08.widen.v1"
ISOLATED_ROOT = os.path.realpath("C:/嘉立创/工程路径")
VENDOR_42A = os.path.join(HERE, "vendor", "width42a")
DEFAULT_WORK = os.path.join(REPO, ".tmp", "v08", "cli_work")
DEFAULT_REGISTRY = os.path.join(REPO, ".tmp", "v08", "session_registry.json")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(path, obj):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    return os.path.abspath(path)


def tree_manifest(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        for f in fn:
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, root).replace("\\", "/")
            out[rel] = {"size": os.path.getsize(p), "sha256": _sha256_file(p)}
    return out


def manifest_diff(before, after):
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    modified = sorted(k for k in set(before) & set(after) if before[k]["sha256"] != after[k]["sha256"])
    return {"added": added, "removed": removed, "modified": modified, "unchanged": not (added or removed or modified)}


def assert_isolated_project(project):
    """只允许本轮新建的隔离副本（目录位于 C:/嘉立创/工程路径 且名称含“隔离副本”）。"""
    real = os.path.realpath(project)
    root = ISOLATED_ROOT + os.sep
    if not real.lower().startswith(root.lower()):
        raise ValueError("拒绝：目标不在允许的隔离根目录 %s 下：%s" % (ISOLATED_ROOT, real))
    if "隔离副本" not in real:
        raise ValueError("拒绝：目标路径名称不含“隔离副本”，不允许写入：%s" % real)
    if not real.lower().endswith(".eprj3"):
        raise ValueError("拒绝：目标不是 .eprj3 工程文件：%s" % real)
    if "案例b 最终验收工程" in real.lower() or "voltreach v0.5" in real.lower():
        raise ValueError("拒绝：目标疑似源工程/历史验收工程，不允许写入：%s" % real)
    if not os.path.isfile(real):
        raise ValueError("拒绝：工程文件不存在：%s" % real)
    return real


def _cli(work_dir=None):
    return sg.EdaCli(work_dir=work_dir or DEFAULT_WORK)


def _registry(path=None):
    return sg.SessionRegistry(path or DEFAULT_REGISTRY)


def _open_own(cli, registry, project_file, phase):
    sid, st_env, open_env, rec = sg.open_owned_session(cli, registry, project_file, "background", phase=phase)
    st = (st_env.get("value") or {}) if st_env.get("ok") else {}
    pu = (st.get("project") or {}).get("uuid")
    if not pu:
        raise RuntimeError("打开隔离副本后未取得工程 UUID：%s" % json.dumps(st_env, ensure_ascii=False)[:300])
    return sid, st, rec


def _readback(cli, sid, out_dir, name, project_uuid, pcb_uuid=None, skip_drc=False):
    return pg.readback_session(cli, sid, out_dir, name, timeout_ms=180000, skip_drc=skip_drc,
                               project_uuid=project_uuid, pcb_uuid=pcb_uuid)


def _invoke_file(cli, sid, js_path, args, timeout_ms=120000, tag="widen"):
    with open(js_path, "r", encoding="utf-8") as f:
        src = f.read()
    payload = "const __ARGS__ = " + json.dumps(args or {}, ensure_ascii=True, separators=(",", ":")) + ";\n"
    os.makedirs(cli.work_dir, exist_ok=True)
    code_path = os.path.join(cli.work_dir, "pcb_%s_%d_%s.js" % (tag, int(time.time() * 1000) % 1000000, os.path.splitext(os.path.basename(js_path))[0]))
    with open(code_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(payload + src)
    return cli.run(["invoke", "--session", str(sid), "--code-file", code_path, "--timeout", str(int(timeout_ms))],
                   timeout=int(timeout_ms / 1000.0) + 30)


def snapshot_core(snap, ignore_project=False):
    """快照中与几何/规则/结论有关的部分（去掉采集时间/会话等），用于基线-实时-恢复一致性比较。

    ignore_project=True 时忽略工程容器 UUID：实测嘉立创 EDA 会按工程打开路径重新分配工程 UUID
    （同一组文件复制到新目录后工程 UUID 改变，而 PCB UUID/图元/规则/文件哈希不变）。此时仍严格比较
    PCB UUID、图元、规则、网络、飞线、DRC 与文件 SHA-256。
    """
    def srt(x):
        return sorted(x or [], key=lambda v: json.dumps(v, ensure_ascii=False, sort_keys=True))

    def norm_comp(c):
        # footprint.libraryUuid 存放的是 EDA 按打开路径分配的工程容器 UUID，不属于板几何；保留其余器件字段
        c2 = copy.deepcopy(c)
        fp = c2.get("footprint")
        if isinstance(fp, dict):
            fp.pop("libraryUuid", None)
        return c2
    d = snap.get("drc") or {}
    out = {
        "project_uuid": (snap.get("project") or {}).get("uuid"), "pcb_uuid": (snap.get("pcb") or {}).get("uuid"),
        "ruleName": snap.get("ruleName"), "ruleConfig": snap.get("ruleConfig"), "net_names": sorted(snap.get("net_names") or []),
        "components": srt([norm_comp(c) for c in (snap.get("components") or [])]), "pads": srt(snap.get("pads")), "lines": srt(snap.get("lines")),
        "vias": srt(snap.get("vias")), "polylines": srt(snap.get("polylines")),
        "ratlines": srt(snap.get("ratlines")),
        "drc": {"executed": d.get("executed"), "state": d.get("state"), "totalCount": d.get("totalCount"),
                "failedItems": d.get("failedItems"), "violations": srt(d.get("violations"))},
    }
    if ignore_project:
        out.pop("project_uuid", None)
    return out


def snapshot_core_equal(a, b, ignore_project=False):
    ca, cb = snapshot_core(a, ignore_project), snapshot_core(b, ignore_project)
    diffs = [k for k in ca if ca[k] != cb.get(k)]
    return (not diffs), diffs


def analyze_to(snapshot_path, config_path, spec_path, out_dir, prefix):
    """在给定真实回读快照上运行 V0.5–V0.7 离线分析，写出 result_<prefix>.json（及可选 HTML 由调用方生成）。"""
    res, meta = ptcli.run_pipeline(snapshot_path, config_path, load_spec_path=spec_path)
    rp = os.path.join(out_dir, "result_%s.json" % prefix)
    write_json(rp, res)
    return res, meta, rp


# ---------------------------------------------------------------------------
# baseline
# ---------------------------------------------------------------------------
def cmd_baseline(args):
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    project = assert_isolated_project(args.project)
    project_dir = os.path.dirname(project)
    start_manifest = tree_manifest(project_dir)
    backup = None
    if args.backup_dir:
        bdir = os.path.abspath(args.backup_dir)
        if os.path.exists(bdir):
            raise SystemExit("备份目录已存在，拒绝覆盖（不删除旧目录）：%s" % bdir)
        shutil.copytree(project_dir, bdir)
        bman = tree_manifest(bdir)
        backup = {"dir": bdir, "manifest": bman, "manifest_file": write_json(os.path.join(out_dir, "baseline_backup_manifest.json"), bman),
                  "matches_start": manifest_diff(start_manifest, bman)["unchanged"]}
        if not backup["matches_start"]:
            raise SystemExit("备份清单与改动前工程清单不一致，停止：%s" % bdir)
    cli = _cli(args.cli_work)
    registry = _registry(args.registry)
    sid, st, rec = _open_own(cli, registry, project, "baseline")
    pu = st["project"]["uuid"]
    try:
        snap = _readback(cli, sid, out_dir, "snapshot_baseline.json", pu, None, skip_drc=False)
        pcb_uuid = snap["pcb"]["uuid"]
        close_rec = sg.close_owned_session(cli, registry, sid, "baseline_done", "基线与分析采集完成，关闭本轮自建会话")
    except Exception:
        sg.close_owned_session(cli, registry, sid, "baseline_error", "基线采集异常，仅关闭本轮自建会话")
        raise
    snap_path = os.path.join(out_dir, "snapshot_baseline.json")
    snap_sha = _sha256_file(snap_path)
    res, meta, res_path = analyze_to(snap_path, args.config, args.spec, out_dir, "baseline")
    html_info = None
    if args.html:
        html_info = report_gen.write_report(args.html, res, snap, snapshot_sha256=snap_sha,
                                            config_sha256=meta.get("config_sha256"), spec_sha256=(res.get("meta") or {}).get("spec_sha256"))
    after_manifest = tree_manifest(project_dir)
    ro = manifest_diff(start_manifest, after_manifest)
    summary = {
        "schema": "voltreach.v08.baseline.v1", "generated_at": _now(), "project_file": project,
        "project_uuid": pu, "pcb_uuid": pcb_uuid,
        "snapshot": {"file": snap_path, "sha256": snap_sha, "ok": snap.get("ok"), "drc": {k: (snap.get("drc") or {}).get(k) for k in ("executed", "state", "totalCount", "failedItems")},
                     "ratlines": len(snap.get("ratlines") or []), "lines": len(snap.get("lines") or []), "pads": len(snap.get("pads") or []),
                     "components": len(snap.get("components") or []), "polylines": len(snap.get("polylines") or []), "vias": len(snap.get("vias") or [])},
        "analysis": {"result_file": res_path, "status": res.get("status"), "exit_code": res.get("exit_code"),
                     "voltage_status": (res.get("voltage_assessment") or {}).get("status"),
                     "engineering": ((res.get("voltage_assessment") or {}).get("verdict") or {}).get("engineering"),
                     "case_verdicts": ((res.get("voltage_assessment") or {}).get("verdict") or {}).get("case_verdicts")},
        "html": html_info, "backup": backup, "project_read_only_during_baseline": ro,
        "session_close": {"closed_by_us": close_rec.get("closed_by_us")},
    }
    write_json(os.path.join(out_dir, "baseline_summary.json"), summary)
    print(json.dumps(summary, ensure_ascii=False, indent=1)[:1800])
    ok = bool(snap.get("ok") and snap.get("docReady") and snap.get("drc", {}).get("executed") and ro["unchanged"])
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# plan（预演，默认零写入）
# ---------------------------------------------------------------------------
def run_vendor_rank(snapshot_path, result_path, policy_path, python_exe=None, out_path=None):
    """调用 vendored 42A rank_width.py（原字节）；返回 (rank_obj, stdout, stderr, rc)。"""
    exe = python_exe or sys.executable
    script = os.path.join(VENDOR_42A, "rank_width.py")
    if not os.path.isfile(script):
        raise RuntimeError("缺少 vendored 42A 脚本：%s" % script)
    p = subprocess.run([exe, "-B", script, snapshot_path, result_path, policy_path],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    try:
        obj = json.loads(p.stdout)
    except Exception:
        obj = {"status": "BLOCKED", "reason": "42A 输出非 JSON：%s" % (p.stdout[-300:] + p.stderr[-300:]), "write_authorized": False}
    if out_path:
        write_json(out_path, obj)
    return obj, p.stdout, p.stderr, p.returncode


def build_plan(baseline_dir, policy_path, constraints_path=None, copper_um=35.0, python_exe=None, out_dir=None):
    snap_path = os.path.join(baseline_dir, "snapshot_baseline.json")
    res_path = os.path.join(baseline_dir, "result_baseline.json")
    base_sum = load_json(os.path.join(baseline_dir, "baseline_summary.json")) if os.path.isfile(os.path.join(baseline_dir, "baseline_summary.json")) else {}
    snap = load_json(snap_path)
    result = load_json(res_path)
    policy_in = load_json(policy_path)
    extra = load_json(constraints_path) if constraints_path else {}
    out_dir = os.path.abspath(out_dir or baseline_dir)
    os.makedirs(out_dir, exist_ok=True)
    pol, cons = wp.derive_policy(snap, policy_in, extra)
    pol_path = write_json(os.path.join(out_dir, "policy_resolved.json"), pol)
    rank, rank_stdout, rank_stderr, rank_rc = run_vendor_rank(snap_path, res_path, pol_path, python_exe,
                                                              os.path.join(out_dir, "rank_output.json"))
    plan = {
        "schema": SCHEMA_PLAN, "generated_at": _now(),
        "project_file": base_sum.get("project_file"), "project_uuid": (snap.get("project") or {}).get("uuid"),
        "pcb_uuid": (snap.get("pcb") or {}).get("uuid"), "snapshot_sha256": _sha256_file(snap_path),
        "baseline_dir": os.path.abspath(baseline_dir),
        "policy_resolved": pol, "constraints": cons, "copper_thickness_um": copper_um,
        "rank": {"status": rank.get("status"), "reason": rank.get("reason"), "tested": rank.get("tested"),
                 "options_count": len(rank.get("options") or []), "rc": rank_rc,
                 "output_file": os.path.join(out_dir, "rank_output.json"),
                 "before": rank.get("before"), "required_margin_mv": rank.get("required_margin_mv"),
                 "geometry_checked": rank.get("geometry_checked"), "write_authorized": rank.get("write_authorized")},
        "write_authorized": False, "requires_explicit_apply": True,
    }
    if rank.get("status") != "PREVIEW_ONLY" or not (rank.get("options") or []):
        plan["status"] = "NO_RANK_CANDIDATE" if rank.get("status") != "BLOCKED" else "BLOCKED"
        plan["reason"] = "42A 未给出可行候选（status=%s%s），零写入" % (rank.get("status"), "；" + str(rank.get("reason")) if rank.get("reason") else "")
        plan["precheck"] = None
        plan["accepted_edits"] = []
    else:
        option = rank["options"][0]
        raw_edits = [{"id": e["id"], "net": e["net"], "layer": e["layer"], "from_mil": e["was_mil"], "target_mil": e["target_mil"],
                      "edge_ids": e.get("edge_ids") or []} for e in option["edits"]]
        pre = wp.precheck(snap, raw_edits, {"policy": pol, "copper_thickness_um": copper_um,
                                             "widths_mil": policy_in.get("widths_mil"), "max_width_mil": policy_in.get("max_width_mil"),
                                             "protected_ids": extra.get("protected_ids"), "keepout_regions": extra.get("keepout_regions")})
        write_json(os.path.join(out_dir, "precheck.json"), pre)
        plan["precheck"] = {"status": pre["status"], "all_accepted": pre["all_accepted"], "accepted_count": pre["accepted_count"],
                            "refused_count": pre["refused_count"], "file": os.path.join(out_dir, "precheck.json")}
        plan["accepted_edits"] = [{"id": r["edit"]["id"], "net": r["edit"]["net"], "layer": r["edit"]["layer"],
                                   "from_mil": r["edit"]["from_mil"], "target_mil": r["edit"]["target_mil"],
                                   "edge_ids": r["edit"]["edge_ids"]} for r in pre["edits"] if r["decision"] == "ACCEPT"]
        plan["rank_selected"] = {"option_index": 0, "added_strip_mil2": option.get("added_strip_mil2"),
                                 "worst_margin_mv": option.get("worst_margin_mv"), "after": option.get("after"),
                                 "edits": option.get("edits")}
        if pre["status"] == "PRECHECK_PASS":
            plan["status"] = "PLAN_READY_PREVIEW_ONLY"
            plan["reason"] = "42A 候选通过离线空间预检；默认仅预演，未写入任何工程"
        else:
            plan["status"] = "PRECHECK_REJECT"
            plan["reason"] = "42A 候选未通过空间预检（%d 项拒绝），零写入" % pre["refused_count"]
    write_json(os.path.join(out_dir, "plan.json"), plan)
    return plan


def cmd_plan(args):
    plan = build_plan(args.baseline_dir, args.policy, args.constraints, args.copper_um, args.python, args.out_dir)
    print(json.dumps({"status": plan.get("status"), "reason": plan.get("reason"),
                      "rank": plan.get("rank"), "precheck": plan.get("precheck"),
                      "accepted_edits": plan.get("accepted_edits")}, ensure_ascii=False, indent=1))
    return 0 if plan.get("status") == "PLAN_READY_PREVIEW_ONLY" else 3


# ---------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------
def _plan_edits_for_js(edits):
    return [{"id": e["id"], "net": e["net"], "layer": e["layer"], "from": float(e["from_mil"]), "target": float(e["target_mil"])}
            for e in edits]


def cmd_apply(args):
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    plan = load_json(args.plan)
    project = assert_isolated_project(args.project)
    if plan.get("project_uuid") and plan.get("project_file"):
        if os.path.realpath(project).lower() != os.path.realpath(plan["project_file"]).lower():
            raise SystemExit("拒绝：--project 与计划记录的目标工程不一致")
    edits = plan.get("accepted_edits") or []
    if not edits:
        rep = {"schema": SCHEMA_APPLY, "status": "REFUSED_NO_EDITS", "zero_write": True, "ok": False,
               "reason": "计划没有通过预检的编辑项（status=%s），零写入" % plan.get("status")}
        write_json(os.path.join(out_dir, "apply_result.json"), rep)
        print(json.dumps(rep, ensure_ascii=False))
        return 3
    if plan.get("status") not in ("PLAN_READY_PREVIEW_ONLY", "MANUAL_ATTEMPT"):
        rep = {"schema": SCHEMA_APPLY, "status": "REFUSED_PLAN_STATUS", "zero_write": True, "ok": False,
               "reason": "计划状态 %s 不允许应用（需 PLAN_READY_PREVIEW_ONLY 或显式 MANUAL_ATTEMPT）" % plan.get("status")}
        write_json(os.path.join(out_dir, "apply_result.json"), rep)
        print(json.dumps(rep, ensure_ascii=False))
        return 3

    cli = _cli(args.cli_work)
    registry = _registry(args.registry)
    sid, st, rec = _open_own(cli, registry, project, "apply")
    pu = st["project"]["uuid"]
    if pu != plan.get("project_uuid"):
        raise SystemExit("拒绝：实时工程 UUID %s 与计划 %s 不符，零写入" % (pu, plan.get("project_uuid")))
    base_snap = load_json(os.path.join(args.baseline_dir, "snapshot_baseline.json")) if args.baseline_dir else None
    try:
        live_pre = _readback(cli, sid, out_dir, "snapshot_preapply_live.json", pu, plan.get("pcb_uuid"), skip_drc=False)
        same, diffs = (snapshot_core_equal(base_snap, live_pre) if base_snap else (True, []))
        pol = plan.get("policy_resolved") or {}
        extra = {"protected_ids": (plan.get("constraints") or {}).get("protected_input_ids") or [],
                 "keepout_regions": [{"name": k["name"], "rect": None, "x1": k["rect"][0], "y1": k["rect"][1], "x2": k["rect"][2], "y2": k["rect"][3], "layer": k.get("layer")}
                                     for k in ((plan.get("constraints") or {}).get("keepout_regions") or [])]}
        # 用原始约束重新提取（避免重复项）；这里直接传 keepout_regions 原样
        extra["keepout_regions"] = [{"name": k["name"], "x1": k["rect"][0], "y1": k["rect"][1], "x2": k["rect"][2], "y2": k["rect"][3],
                                     "layer": k.get("layer")} for k in ((plan.get("constraints") or {}).get("keepout_regions") or [])]
        base_policy = {k: pol.get(k) for k in ("reserve_mv", "widths_mil", "max_width_mil", "max_edits")}
        live_policy = {"reserve_mv": 0, "widths_mil": plan.get("policy_resolved", {}).get("widths_mil"),
                       "max_width_mil": plan.get("policy_resolved", {}).get("max_width_mil"), "max_edits": plan.get("policy_resolved", {}).get("max_edits"),
                       "protected_ids": []}
        # 实时预检使用计划记录的真实约束（禁改区/锁定/外部 protected）而非重新空置
        _pol_live, _ = wp.derive_policy(live_pre, live_policy, extra)
        live_precheck = wp.precheck(live_pre, [{"id": e["id"], "net": e["net"], "layer": e["layer"], "from_mil": e["from_mil"], "target_mil": e["target_mil"]} for e in edits],
                                    {"policy": _pol_live, "copper_thickness_um": plan.get("copper_thickness_um", 35.0),
                                     "widths_mil": _pol_live.get("widths_mil"), "max_width_mil": _pol_live.get("max_width_mil"),
                                     "protected_ids": extra.get("protected_ids"), "keepout_regions": extra.get("keepout_regions")})
        write_json(os.path.join(out_dir, "precheck_live.json"), live_precheck)
        if not same:
            rep = {"schema": SCHEMA_APPLY, "status": "REFUSED_BASELINE_MISMATCH", "zero_write": True, "ok": False,
                   "reason": "实时回读与基线快照几何/规则不一致（差异键：%s），零写入" % diffs, "diff_keys": diffs}
            write_json(os.path.join(out_dir, "apply_result.json"), rep)
            sg.close_owned_session(cli, registry, sid, "apply_refused", "预检拒绝，零写入关闭自建会话")
            print(json.dumps(rep, ensure_ascii=False))
            return 3
        if not live_precheck.get("all_accepted"):
            rep = {"schema": SCHEMA_APPLY, "status": "REFUSED_PRECHECK", "zero_write": True, "ok": False,
                   "reason": "实时空间预检拒绝，未调用任何写入接口", "precheck_live": os.path.join(out_dir, "precheck_live.json"),
                   "edits": live_precheck.get("edits")}
            write_json(os.path.join(out_dir, "apply_result.json"), rep)
            sg.close_owned_session(cli, registry, sid, "apply_refused", "预检拒绝，零写入关闭自建会话")
            print(json.dumps({"status": rep["status"], "reason": rep["reason"]}, ensure_ascii=False))
            return 3
        # 已通过实时预检 → 调用局部加宽脚本
        js_args = {"projectUuid": pu, "pcbUuid": plan.get("pcb_uuid") or live_pre["pcb"]["uuid"],
                   "edits": _plan_edits_for_js(edits), "maxWidthMil": plan.get("policy_resolved", {}).get("max_width_mil")}
        if args.inject_fail_at_edit:
            js_args["injectFailAtEdit"] = int(args.inject_fail_at_edit)
        env = _invoke_file(cli, sid, os.path.join(HERE, "pcb_js", "widen_local.js"), js_args, tag="widen")
        val = env.get("value") if isinstance(env, dict) else None
        write_json(os.path.join(out_dir, "apply_invoke.json"), env)
        if not (env.get("ok") and isinstance(val, dict) and val.get("ok") and not val.get("injected_failure")):
            # 失败：不保存、不自动回滚；回读失败现场（只读）
            scene = None
            try:
                scene = _readback(cli, sid, out_dir, "snapshot_failure_scene.json", pu, plan.get("pcb_uuid"), skip_drc=False)
            except Exception as exc:
                scene = {"error": str(exc)}
            rep = {"schema": SCHEMA_APPLY, "status": "INJECTED_FAULT" if (isinstance(val, dict) and val.get("injected_failure")) else "APPLY_FAILED",
                   "ok": False, "zero_write": bool(isinstance(val, dict) and val.get("zero_write")), "simulated_fault": bool(isinstance(val, dict) and val.get("simulated_fault")),
                   "reason": (val or {}).get("reason") if isinstance(val, dict) else json.dumps(env, ensure_ascii=False)[:300],
                   "invoke_result": val, "failure_scene_snapshot_saved": bool(isinstance(scene, dict) and scene.get("ok")),
                   "saved": False, "rollback_performed": False,
                   "note": "失败后未保存工程、未自动回滚；如为注入异常，仅为模拟故障，不是真实 DRC/电气触发"}
            write_json(os.path.join(out_dir, "apply_result.json"), rep)
            sg.close_owned_session(cli, registry, sid, "apply_failed", "写入失败/注入异常后关闭自建会话（不保存）")
            print(json.dumps({"status": rep["status"], "reason": rep["reason"]}, ensure_ascii=False))
            return 5
        # 保存 → 关闭本会话 → 重开 → 回读（含 DRC）
        saved = pg.save_pcb(cli, sid, plan.get("pcb_uuid") or live_pre["pcb"]["uuid"], out_dir, project_uuid=pu)
        write_json(os.path.join(out_dir, "apply_save.json"), saved)
        close_rec = sg.close_owned_session(cli, registry, sid, "apply_written", "保存完成后关闭本轮自建写会话")
        sid = None
        sid2, st2, rec2 = _open_own(cli, registry, project, "apply_reopen")
        try:
            snap_after = _readback(cli, sid2, out_dir, "snapshot_after.json", pu, plan.get("pcb_uuid") or live_pre["pcb"]["uuid"], skip_drc=False)
        finally:
            close_rec2 = sg.close_owned_session(cli, registry, sid2, "apply_reopen_done", "重开回读完成后关闭自建会话")
        after_path = os.path.join(out_dir, "snapshot_after.json")
        snap_after = load_json(after_path)
        res_after, meta_after, res_after_path = analyze_to(after_path, args.config, args.spec, out_dir, "after")
        rep = {"schema": SCHEMA_APPLY, "status": "APPLIED_AND_REOPENED", "ok": True, "zero_write": False,
               "project_file": project, "project_uuid": pu, "pcb_uuid": snap_after["pcb"]["uuid"],
               "edits": edits, "invoke_result": val, "saved": {"saved": saved.get("saved")},
               "sessions": {"write_closed_by_us": close_rec.get("closed_by_us"), "reopen_closed_by_us": close_rec2.get("closed_by_us")},
               "snapshot_after": {"file": after_path, "sha256": _sha256_file(after_path),
                                  "drc": {k: (snap_after.get("drc") or {}).get(k) for k in ("executed", "state", "totalCount", "failedItems")},
                                  "ratlines": len(snap_after.get("ratlines") or [])},
               "result_after": {"file": res_after_path, "status": res_after.get("status"),
                                "engineering": ((res_after.get("voltage_assessment") or {}).get("verdict") or {}).get("engineering"),
                                "case_verdicts": ((res_after.get("voltage_assessment") or {}).get("verdict") or {}).get("case_verdicts")}}
        write_json(os.path.join(out_dir, "apply_result.json"), rep)
        print(json.dumps({k: rep[k] for k in ("status", "ok", "saved", "snapshot_after", "result_after")}, ensure_ascii=False, indent=1))
        return 0
    except Exception:
        if sid:
            try:
                sg.close_owned_session(cli, registry, sid, "apply_error", "apply 异常，关闭本轮自建会话")
            except Exception:
                pass
        raise


# ---------------------------------------------------------------------------
# drill（可丢弃副本：已写第一段后注入测试异常 → 基线恢复到新隔离副本 → 重读核对）
# ---------------------------------------------------------------------------
def cmd_drill(args):
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    plan = load_json(args.plan)
    project = assert_isolated_project(args.project)
    edits = plan.get("accepted_edits") or []
    if len(edits) < 2:
        raise SystemExit("drill 需要计划含至少 2 项编辑（第 1 段写入后对第 2 段注入异常）")
    backup_dir = os.path.abspath(args.baseline_backup)
    restore_dir = os.path.abspath(args.restore_dir)
    if os.path.exists(restore_dir):
        raise SystemExit("恢复目标目录已存在，拒绝覆盖/删除：%s" % restore_dir)
    base_manifest = load_json(args.baseline_manifest)
    base_snap = load_json(os.path.join(args.baseline_dir, "snapshot_baseline.json"))
    base_res = load_json(os.path.join(args.baseline_dir, "result_baseline.json"))
    pu_base = plan["project_uuid"]
    pcb = plan["pcb_uuid"]
    cli = _cli(args.cli_work)
    registry = _registry(args.registry)
    report = {"schema": SCHEMA_DRILL, "generated_at": _now(),
              "note": "可丢弃副本故障演练：注入模拟异常，非真实 DRC/电气违规；恢复用修改前保留的基线副本文件级恢复到新隔离目录。"
                      "工程容器 UUID 由 EDA 按打开路径重新分配（已记录映射）；PCB UUID、图元、规则、DRC 与文件 SHA-256 严格比较",
              "project_file": project, "restore_dir": restore_dir,
              "identity_map": {"plan_project_uuid": pu_base, "plan_pcb_uuid": pcb}}

    # Step 1/2：合法写入第 1 段 → 保存 → 回读确认；再对第 2 段注入失败
    sid, st, rec = _open_own(cli, registry, project, "drill")
    try:
        pu = st["project"]["uuid"]
        pre = _readback(cli, sid, out_dir, "snapshot_drill_pre.json", pu, None, skip_drc=False)
        pcb_live = pre["pcb"]["uuid"]
        report["identity_map"].update({"drill_project_uuid": pu, "drill_pcb_uuid": pcb_live})
        if pcb_live != pcb:
            raise SystemExit("演练副本 PCB UUID 与基线不一致：%s vs %s" % (pcb_live, pcb))
        same, diffs = snapshot_core_equal(base_snap, pre, ignore_project=True)
        if not same:
            raise SystemExit("演练副本实时回读与基线不一致：%s" % diffs)
        edit0 = edits[0]
        js_args = {"projectUuid": pu, "pcbUuid": pcb_live, "edits": _plan_edits_for_js([edit0]),
                   "maxWidthMil": plan.get("policy_resolved", {}).get("max_width_mil")}
        env0 = _invoke_file(cli, sid, os.path.join(HERE, "pcb_js", "widen_local.js"), js_args, tag="drill1")
        val0 = env0.get("value") or {}
        write_json(os.path.join(out_dir, "drill_step1_apply.json"), env0)
        if not (env0.get("ok") and val0.get("ok")):
            raise SystemExit("演练第 1 段合法写入失败：%s" % json.dumps(env0, ensure_ascii=False)[:300])
        saved = pg.save_pcb(cli, sid, pcb_live, out_dir, project_uuid=pu)
        write_json(os.path.join(out_dir, "drill_step1_save.json"), saved)
        if not saved.get("saved"):
            raise SystemExit("演练第 1 段保存失败")
        snap_step1 = _readback(cli, sid, out_dir, "snapshot_drill_step1_saved.json", pu, pcb_live, skip_drc=False)
        # Step 2：对第 2 段注入测试异常（在写入前停止，不保存）
        edit1 = edits[1]
        js_args2 = {"projectUuid": pu, "pcbUuid": pcb_live, "edits": _plan_edits_for_js([edit1]),
                    "maxWidthMil": plan.get("policy_resolved", {}).get("max_width_mil"), "injectFailAtEdit": 1}
        env1 = _invoke_file(cli, sid, os.path.join(HERE, "pcb_js", "widen_local.js"), js_args2, tag="drill2")
        val1 = env1.get("value") or {}
        write_json(os.path.join(out_dir, "drill_step2_injected_failure.json"), env1)
        snap_fail = _readback(cli, sid, out_dir, "snapshot_failure_scene.json", pu, pcb_live, skip_drc=False)
        close_rec = sg.close_owned_session(cli, registry, sid, "drill_failure_scene", "失败现场采集完成，关闭演练自建会话")
        sid = None
    finally:
        if sid:
            try:
                sg.close_owned_session(cli, registry, sid, "drill_error", "演练异常，关闭自建会话")
            except Exception:
                pass
    lines_s1 = {l["id"]: l for l in snap_step1.get("lines") or []}
    lines_fail = {l["id"]: l for l in snap_fail.get("lines") or []}
    scene = {
        "step1_edit": edit0, "step1_saved": bool(saved.get("saved")),
        "step1_line_width": (lines_s1.get(edit0["id"]) or {}).get("width"),
        "step2_edit": edit1,
        "injected_failure": bool(val1.get("injected_failure")), "simulated_fault": bool(val1.get("simulated_fault")),
        "step2_attempts": val1.get("attempts"), "step2_zero_write": bool(val1.get("zero_write")),
        "step2_reason": val1.get("reason"),
        "failure_scene_line_after_step1_width": (lines_fail.get(edit0["id"]) or {}).get("width"),
        "failure_scene_line_after_step2_width": (lines_fail.get(edit1["id"]) or {}).get("width"),
        "failure_scene_drc": {k: (snap_fail.get("drc") or {}).get(k) for k in ("executed", "state", "totalCount", "failedItems")},
        "failure_scene_snapshot": os.path.join(out_dir, "snapshot_failure_scene.json"),
        "failure_scene_lines": [{"id": l["id"], "net": l["net"], "layer": l["layer"], "width": l["width"]} for l in snap_fail.get("lines") or []],
        "disk_manifest_after_legit_edit": tree_manifest(os.path.dirname(project)),
    }
    report["failure_scene"] = scene

    # Step 3：用保留的基线备份文件级恢复到新隔离目录，核对逐字节一致
    shutil.copytree(backup_dir, restore_dir)
    restored_manifest = tree_manifest(restore_dir)
    man_cmp = manifest_diff(base_manifest, restored_manifest)
    project_in_restore = None
    for rel in restored_manifest:
        if rel.lower().endswith(".eprj3") and "/" not in rel:
            project_in_restore = os.path.join(restore_dir, rel)
            break
    if not project_in_restore:
        raise SystemExit("恢复目录中找不到根 .eprj3")
    report["restore"] = {"source_backup_dir": backup_dir, "restore_dir": restore_dir, "project_file": project_in_restore,
                         "files_compared": len(base_manifest), "manifest_diff": man_cmp, "files_identical_to_baseline_backup": man_cmp["unchanged"],
                         "method": "shutil.copytree(基线备份目录 → 新隔离目录，路径不存在才写；不删除旧目录)；逐文件 SHA-256 对照基线清单"}

    # Step 4：在新的隔离副本重开并回读（含 DRC），核对几何/规则/DRC 与基线一致
    sid2, st2, rec2 = _open_own(cli, registry, project_in_restore, "drill_restore")
    try:
        pu_rest = st2["project"]["uuid"]
        snap_restored = _readback(cli, sid2, out_dir, "snapshot_restored.json", pu_rest, None, skip_drc=False)
        close_rec2 = sg.close_owned_session(cli, registry, sid2, "drill_restore_done", "恢复副本重读完成后关闭自建会话")
        sid2 = None
    finally:
        if sid2:
            try:
                sg.close_owned_session(cli, registry, sid2, "drill_restore_error", "恢复副本重读异常，关闭自建会话")
            except Exception:
                pass
    snap_restored = load_json(os.path.join(out_dir, "snapshot_restored.json"))
    report["identity_map"].update({"restore_project_uuid": pu_rest,
                                   "restore_pcb_uuid": (snap_restored.get("pcb") or {}).get("uuid"),
                                   "pcb_uuid_equal_baseline": (snap_restored.get("pcb") or {}).get("uuid") == (base_snap.get("pcb") or {}).get("uuid")})
    same, diffs = snapshot_core_equal(base_snap, snap_restored, ignore_project=True)
    res_restored, meta_r, res_r_path = analyze_to(os.path.join(out_dir, "snapshot_restored.json"), args.config, args.spec, out_dir, "restored")
    restored_ok = bool(man_cmp["unchanged"] and same and report["identity_map"]["pcb_uuid_equal_baseline"])
    report["restore"]["readback"] = {
        "ok": snap_restored.get("ok"), "docReady": snap_restored.get("docReady"),
        "project_uuid_baseline": (base_snap.get("project") or {}).get("uuid"),
        "project_uuid_restored": (snap_restored.get("project") or {}).get("uuid"),
        "pcb_uuid_baseline": (base_snap.get("pcb") or {}).get("uuid"),
        "pcb_uuid_restored": (snap_restored.get("pcb") or {}).get("uuid"),
        "identity_note": "工程容器 UUID 由 EDA 按打开路径重新分配（副本→恢复目录均不同）；PCB UUID、图元、规则、DRC 与文件哈希严格核对",
        "snapshot_file": os.path.join(out_dir, "snapshot_restored.json"),
        "snapshot_sha256": _sha256_file(os.path.join(out_dir, "snapshot_restored.json")),
        "drc": {k: (snap_restored.get("drc") or {}).get(k) for k in ("executed", "state", "totalCount", "failedItems")},
        "ratlines": len(snap_restored.get("ratlines") or []),
        "core_equal_baseline": same, "core_diff_keys": diffs,
        "lines": [{"id": l["id"], "net": l["net"], "layer": l["layer"], "width": l["width"], "locked": l["locked"]} for l in snap_restored.get("lines") or []],
        "analysis_result_file": res_r_path,
        "analysis_engineering": ((res_restored.get("voltage_assessment") or {}).get("verdict") or {}).get("engineering"),
        "restored_verified": restored_ok,
        "note": "逐字节文件一致 + PCB UUID 一致 + 重开回读几何/规则/DRC 与基线一致才标 restored_verified=true；未核实即标未恢复，不猜 ID 重写",
    }
    report["restored_verified"] = restored_ok
    write_json(os.path.join(out_dir, "drill_report.json"), report)
    print(json.dumps({"restored_verified": restored_ok, "files_identical": man_cmp["unchanged"],
                      "core_equal": same, "failure_scene": {k: scene[k] for k in ("injected_failure", "simulated_fault", "step2_zero_write", "step1_line_width", "failure_scene_line_after_step2_width", "failure_scene_drc")}},
                     ensure_ascii=False, indent=1))
    return 0 if restored_ok else 6


# ---------------------------------------------------------------------------
# report（修改前后对比 JSON + 可交互 HTML）
# ---------------------------------------------------------------------------
def summarize_precheck(pre):
    if not pre:
        return None
    out = {"schema": pre.get("schema"), "status": pre.get("status"), "all_accepted": pre.get("all_accepted"),
           "accepted_count": pre.get("accepted_count"), "refused_count": pre.get("refused_count"),
           "write_authorized": pre.get("write_authorized"),
           "constraints": {k: pre["constraints"].get(k) for k in ("locked_ids", "keepout_regions", "keepout_intersecting_ids", "protected_ids", "counts", "copper_pour_note")} if pre.get("constraints") else None,
           "rules": pre.get("rules_basis"),
           "edits": [{"edit": r["edit"], "decision": r["decision"],
                      "reasons": r["reasons"],
                      "min_gap_mil": (r.get("geometry") or {}).get("min_gap_mil"),
                      "nearest": (r.get("geometry") or {}).get("nearest"),
                      "board": (r.get("geometry") or {}).get("board"),
                      "copper_pours_checked": (r.get("geometry") or {}).get("copper_pours_checked")} for r in pre.get("edits") or []]}
    return out


def cmd_report(args):
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    bdir, adir = os.path.abspath(args.baseline_dir), os.path.abspath(args.after_dir)
    snap_b = load_json(os.path.join(bdir, "snapshot_baseline.json"))
    res_b = load_json(os.path.join(bdir, "result_baseline.json"))
    snap_a = load_json(os.path.join(adir, "snapshot_after.json"))
    res_a = load_json(os.path.join(adir, "result_after.json"))
    plan = load_json(args.plan) if args.plan else {}
    pre = load_json(args.precheck) if args.precheck else None
    apply_res = load_json(args.apply) if args.apply else None
    drill = load_json(args.drill) if args.drill else None
    planned = [e["id"] for e in (plan.get("accepted_edits") or [])]
    diff = wd.compare(snap_b, snap_a, res_b, res_a, expected_edit_ids=planned if planned else None)
    widen = {
        "schema": SCHEMA_WIDEN, "generated_at": _now(),
        "mode": "isolated_copy_local_widen", "not_a_badge_of_board_signoff": True,
        "project_file": plan.get("project_file"), "project_uuid": plan.get("project_uuid"), "pcb_uuid": plan.get("pcb_uuid"),
        "plan_status": plan.get("status"), "plan_reason": plan.get("reason"),
        "rank": plan.get("rank"), "rank_selected": plan.get("rank_selected"), "constraints": plan.get("constraints"),
        "precheck": summarize_precheck(pre),
        "apply": {k: (apply_res or {}).get(k) for k in ("status", "ok", "zero_write", "saved", "sessions", "snapshot_after", "result_after")} if apply_res else None,
        "applied_edits": (apply_res or {}).get("edits"),
        "drill": ({"restored_verified": drill.get("restored_verified"), "restore": {k: drill.get("restore", {}).get(k) for k in ("restore_dir", "files_compared", "files_identical_to_baseline_backup", "readback")},
                   "failure_scene": {k: (drill.get("failure_scene") or {}).get(k) for k in ("injected_failure", "simulated_fault", "step2_zero_write", "step1_saved", "failure_scene_drc", "step2_reason")}} if drill else None),
        "diff": diff,
    }
    diff_path = write_json(os.path.join(out_dir, "diff_report.json"), diff)
    widen_path = write_json(os.path.join(out_dir, "widen_payload.json"), widen)
    html_info = None
    if args.html:
        sn_a_path = os.path.join(adir, "snapshot_after.json")
        meta = res_a.get("meta") or {}
        html_info = report_gen.write_report(args.html, res_a, snap_a, snapshot_sha256=_sha256_file(sn_a_path),
                                            config_sha256=meta.get("config_sha256"), spec_sha256=meta.get("spec_sha256"),
                                            widen=widen)
    summary = {"schema": "voltreach.v08.report.v1", "generated_at": _now(), "diff_file": diff_path,
               "widen_payload": widen_path, "html": html_info, "diff_ok": diff.get("ok"),
               "checks": diff.get("checks")}
    write_json(os.path.join(out_dir, "report_summary.json"), summary)
    print(json.dumps({"diff_ok": diff.get("ok"), "checks": diff.get("checks"), "html": html_info}, ensure_ascii=False, indent=1))
    return 0 if diff.get("ok") else 7


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="VoltReach V0.8 副本局部加宽 / 预检 / 回退 / 对比报告")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_common(p):
        p.add_argument("--cli-work", default=DEFAULT_WORK, help="EDA CLI 临时脚本目录（默认仓库 .tmp/v08/cli_work）")
        p.add_argument("--registry", default=DEFAULT_REGISTRY, help="本工具会话归属登记文件")

    b = sub.add_parser("baseline", help="隔离副本基线回读 + V0.5–V0.7 分析")
    b.add_argument("--project", required=True)
    b.add_argument("--config", required=True)
    b.add_argument("--spec", required=True)
    b.add_argument("--out-dir", required=True)
    b.add_argument("--backup-dir", default=None, help="修改前把整个隔离副本目录完整备份到此新目录（不存在才写）")
    b.add_argument("--html", default=None)
    add_common(b)

    p = sub.add_parser("plan", help="42A 排序 + 空间预检（默认仅预演，零写入）")
    p.add_argument("--baseline-dir", required=True)
    p.add_argument("--policy", default=os.path.join(VENDOR_42A, "policy.json"))
    p.add_argument("--constraints", default=None)
    p.add_argument("--copper-um", type=float, default=35.0)
    p.add_argument("--python", default=None, help="运行 vendored 42A 的 Python 解释器")
    p.add_argument("--out-dir", default=None)

    a = sub.add_parser("apply", help="在隔离副本上预检并执行局部加宽 → 保存 → 重开回读")
    a.add_argument("--plan", required=True)
    a.add_argument("--project", required=True)
    a.add_argument("--baseline-dir", required=True)
    a.add_argument("--config", required=True)
    a.add_argument("--spec", required=True)
    a.add_argument("--out-dir", required=True)
    a.add_argument("--inject-fail-at-edit", type=int, default=None, help="测试钩子：第 N 项写入前注入模拟异常（非 DRC）")
    add_common(a)

    d = sub.add_parser("drill", help="可丢弃副本：写入第一段后注入异常 → 基线恢复到新隔离副本 → 重读核对")
    d.add_argument("--plan", required=True)
    d.add_argument("--project", required=True)
    d.add_argument("--baseline-dir", required=True)
    d.add_argument("--baseline-backup", required=True)
    d.add_argument("--baseline-manifest", required=True)
    d.add_argument("--restore-dir", required=True)
    d.add_argument("--config", required=True)
    d.add_argument("--spec", required=True)
    d.add_argument("--out-dir", required=True)
    add_common(d)

    r = sub.add_parser("report", help="修改前后对比 JSON + 可交互 HTML")
    r.add_argument("--baseline-dir", required=True)
    r.add_argument("--after-dir", required=True)
    r.add_argument("--plan", default=None)
    r.add_argument("--precheck", default=None)
    r.add_argument("--apply", default=None)
    r.add_argument("--drill", default=None)
    r.add_argument("--html", default=None)
    r.add_argument("--out-dir", required=True)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "baseline":
            return cmd_baseline(args)
        if args.cmd == "plan":
            return cmd_plan(args)
        if args.cmd == "apply":
            return cmd_apply(args)
        if args.cmd == "drill":
            return cmd_drill(args)
        if args.cmd == "report":
            return cmd_report(args)
    except ValueError as exc:
        sys.stderr.write("拒绝/错误：%s\n" % exc)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
