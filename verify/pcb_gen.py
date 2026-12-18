#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.4 原理图转 PCB 与供电/回流布线入口（嘉立创 EDA 官方 CLI + Extension API）。

子命令
------
    python verify/pcb_gen.py plan    --out-dir DIR
    python verify/pcb_gen.py generate --spec spec.json --project <隔离工程.eprj3> --out-dir DIR \
        --run-mode acceptance|visible|background [--session SID] [--reset] [--keep-open] [--registry FILE]

generate 流程（默认 acceptance，正式验收用；新建隔离空 PCB + 已由 V0.3.1 生成的原理图）
------------------------------------------------------------------------------
  1. 记录工程清单与同步前 PCB 快照（应 0 器件/0 焊盘）
  2. PCB_Document.importChanges 从原理图同步 -> 同步后快照 -> 核对 11 器件/26 焊盘/6 网/25 引脚 + U1.5 空
  3. 应用确定性布局/板框/显式铜段/通孔（pcb_plan；不使用铺铜/飞线/同名网络代替实铜）
  4. 保存前结构化快照（不执行 DRC，避免把未重算的缓存当作结论）
  5. 保存 -> 关闭本轮自建写会话 -> 重开新会话 -> 回读（器件/焊盘/走线/过孔/板框/飞线/DRC）
  6. 独立校验（布局/引脚-焊盘映射/物理连通/必做路径/DRC）与保存前-重开后比较 -> 报告
  7. 关闭本轮重开会话（--keep-open 时保留）

约束：只关闭本轮由本程序新建并登记的会话；不关闭用户/其它任务会话，不清理整批进程；
断连时只记录诊断，不重启客户端；核心判定不依赖图片识别。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import sch_gen as sg  # noqa: E402
import pcb_plan as pp  # noqa: E402
import pcb_compare as pc  # noqa: E402

PCB_JS_DIR = os.path.join(HERE, "pcb_js")
DEFAULT_CLI_WORK = os.path.join(REPO, ".tmp", "v04_cli")
RUN_MODES = ("acceptance", "visible", "background")


# ---------------------------------------------------------------------------
# JS invoke helpers
# ---------------------------------------------------------------------------
def invoke_js(cli, sid, js_name, args=None, timeout_ms=180000, tag="pcb"):
    src_path = os.path.join(PCB_JS_DIR, js_name)
    with open(src_path, "r", encoding="utf-8") as f:
        src = f.read()
    payload = "const __ARGS__ = " + json.dumps(args or {}, ensure_ascii=True, separators=(",", ":")) + ";\n"
    os.makedirs(cli.work_dir, exist_ok=True)
    code_path = os.path.join(cli.work_dir, "pcb_%s_%d_%s.js" % (tag, int(time.time() * 1000) % 1000000, os.path.splitext(js_name)[0]))
    with open(code_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(payload + src)
    env = cli.run(["invoke", "--session", str(sid), "--code-file", code_path,
                   "--timeout", str(int(timeout_ms))], timeout=int(timeout_ms / 1000.0) + 30)
    return env, code_path


def _val(env):
    return env.get("value") if isinstance(env, dict) else None


def apply_plan_session(cli, sid, plan, project_uuid, pcb_uuid, save=True, out_dir=None, timeout_ms=240000):
    """应用布局/板框/铜段/过孔；V0.4.1 要求明确 projectUuid+pcbUuid（禁止回退首板、禁止破坏性重置）。"""
    if not project_uuid or not pcb_uuid:
        raise sg.EdaCliError("apply_plan_session 需要明确的 projectUuid 与 pcbUuid，拒绝回退首板")
    args = {
        "projectUuid": project_uuid,
        "pcbUuid": pcb_uuid,
        "placements": {k: {"x": v["x"], "y": v["y"], "rotation": v["rotation"]} for k, v in plan["placement"].items()},
        "outline": plan["board"]["outline"],
        "outlineWidth": plan["board"]["outline_width"],
        "tracks": plan["tracks"],
        "vias": plan["vias"],
        "reset": False,  # V0.4.1：--reset 已停用，永不删除既有对象
        "save": bool(save),
    }
    env, _ = invoke_js(cli, sid, "apply_plan.js", args, timeout_ms=timeout_ms, tag="apply")
    if out_dir:
        sg.write_json(os.path.join(out_dir, "pcb_apply_result.json"), env)
    v = _val(env)
    if not env.get("ok") or not isinstance(v, dict) or not v.get("ok"):
        raise sg.EdaCliError("PCB 应用失败：%s" % json.dumps(env, ensure_ascii=False)[:500])
    if v.get("projectUuid") != project_uuid or v.get("pcbUuid") != pcb_uuid:
        raise sg.EdaCliError("PCB 应用返回的目标身份不一致：project=%r pcb=%r（期望 %r/%r）" % (
            v.get("projectUuid"), v.get("pcbUuid"), project_uuid, pcb_uuid))
    return v


def readback_session(cli, sid, out_dir=None, name="pcb_snapshot.json", timeout_ms=120000, skip_drc=False,
                     project_uuid=None, pcb_uuid=None):
    args = {"skipDrc": bool(skip_drc), "projectUuid": project_uuid, "pcbUuid": pcb_uuid}
    env, _ = invoke_js(cli, sid, "readback_pcb.js", args, timeout_ms=timeout_ms, tag="read")
    v = _val(env)
    if out_dir and name:
        sg.write_json(os.path.join(out_dir, "_" + name + ".envelope.json"), env)
    if not env.get("ok") or not isinstance(v, dict):
        raise sg.EdaCliError("PCB 回读失败：%s" % json.dumps(env, ensure_ascii=False)[:500])
    if not v.get("ok"):
        raise sg.EdaCliError("PCB 回读业务失败：%s" % json.dumps(v.get("errors"), ensure_ascii=False)[:300])
    got_proj = (v.get("project") or {}).get("uuid")
    got_pcb = (v.get("pcb") or {}).get("uuid")
    if project_uuid and got_proj != project_uuid:
        raise sg.EdaCliError("PCB 回读工程身份不符：%r vs %r" % (got_proj, project_uuid))
    if pcb_uuid and got_pcb != pcb_uuid:
        raise sg.EdaCliError("PCB 回读目标 PCB 身份不符：%r vs %r" % (got_pcb, pcb_uuid))
    if out_dir and name:
        sg.write_json(os.path.join(out_dir, name), v)
    return v


def sync_project(cli, sid, project_uuid, pcb_uuid, out_dir):
    if not project_uuid or not pcb_uuid:
        raise sg.EdaCliError("sync_project 需要明确的 projectUuid 与 pcbUuid")
    env, _ = invoke_js(cli, sid, "sync_pcb.js", {"projectUuid": project_uuid, "pcbUuid": pcb_uuid},
                       timeout_ms=120000, tag="sync")
    if out_dir:
        sg.write_json(os.path.join(out_dir, "pcb_sync_result.json"), env)
    v = _val(env)
    if not env.get("ok") or not isinstance(v, dict) or not v.get("ok"):
        detail = ""
        if isinstance(v, dict):
            detail = " | stage=%s imported=%r import_attempted=%r write_attempted=%r save_attempted=%r saved=%r rollback_performed=%r partial_write_possible=%r reason=%r" % (
                v.get("stage"), v.get("imported"), v.get("import_attempted"), v.get("write_attempted"),
                v.get("save_attempted"), v.get("saved"), v.get("rollback_performed"),
                v.get("partial_write_possible"), v.get("reason"))
        raise sg.EdaCliError("PCB 同步失败（不得继续后续布局/保存）%s：%s" % (
            detail, json.dumps(v if isinstance(v, dict) else env, ensure_ascii=False)[:400]))
    if v.get("projectUuid") != project_uuid or v.get("pcbUuid") != pcb_uuid:
        raise sg.EdaCliError("PCB 同步返回的目标身份不一致：project=%r pcb=%r" % (v.get("projectUuid"), v.get("pcbUuid")))
    return v


def save_pcb(cli, sid, pcb_uuid, out_dir=None, project_uuid=None):
    if not project_uuid or not pcb_uuid:
        raise sg.EdaCliError("save_pcb 需要明确的 projectUuid 与 pcbUuid")
    env, _ = invoke_js(cli, sid, "save_pcb.js", {"projectUuid": project_uuid, "pcbUuid": pcb_uuid}, timeout_ms=60000, tag="save")
    if out_dir:
        sg.write_json(os.path.join(out_dir, "pcb_save_result.json"), env)
    v = _val(env)
    if not env.get("ok") or not isinstance(v, dict) or not v.get("ok") or v.get("saved") is not True:
        detail = ""
        if isinstance(v, dict):
            detail = " | stage=%s saved=%r save_attempted=%r rollback_performed=%r reason=%r" % (
                v.get("stage"), v.get("saved"), v.get("save_attempted"), v.get("rollback_performed"), v.get("reason"))
        raise sg.EdaCliError("PCB 保存失败（不得继续重开/校验）%s：%s" % (
            detail, json.dumps(v if isinstance(v, dict) else env, ensure_ascii=False)[:400]))
    if v.get("projectUuid") != project_uuid or v.get("pcbUuid") != pcb_uuid:
        raise sg.EdaCliError("PCB 保存返回的目标身份不一致：project=%r pcb=%r" % (v.get("projectUuid"), v.get("pcbUuid")))
    return v


class FlowStop(Exception):
    def __init__(self, code, message, stage="flow_stop", details=None):
        super().__init__(message)
        self.code = int(code)
        self.stage = stage
        self.details = details or {}


def _write_summary(out_dir, rep, sync_rep, cmp_rep, run_log):
    lines = []
    lines.append("VoltReach V0.4.1 原理图转 PCB 与供电/回流布线自检摘要（%s）" % sg._now())
    lines.append("工程: %s | PCB: %s | 单元: mil | 运行模式: %s" % (
        (rep.get("project") or {}).get("friendlyName"), (rep.get("pcb") or {}).get("name"),
        run_log.get("run_mode")))
    if sync_rep:
        c = sync_rep.get("counts") or {}
        lines.append("同步: %s | 器件 %s→%s | 焊盘 %s→%s | 网络 %s | 21号引脚集合一致=%s | 多焊盘映射=%s" % (
            "PASS" if sync_rep.get("ok") else "FAIL",
            (c.get("before") or {}).get("components"), (c.get("after") or {}).get("components"),
            (c.get("before") or {}).get("pads"), (c.get("after") or {}).get("pads"),
            sync_rep.get("net_groups"), sync_rep.get("nets_match_21"), sync_rep.get("multi_pad_mapping")))
    lines.append("布局: %s | 焊盘映射(26): %s | 板框: %s" % (
        "PASS" if rep["checks"]["layout_ok"] else "FAIL",
        "PASS" if rep["checks"]["pin_pad_mapping_ok"] else "FAIL",
        "PASS" if rep["checks"]["board_outline_ok"] else "FAIL"))
    cop = rep.get("copper") or {}
    lines.append("实际铜: 线段 %d（%s）/ 过孔 %d | 物理连通: %s | 异网冲突: %d" % (
        cop.get("line_count", 0), cop.get("lines_by_layer"), cop.get("via_count", 0),
        "PASS" if rep["checks"]["physical_connectivity_ok"] else "FAIL", len(cop.get("conflicts") or [])))
    lines.append("必做路径: %s | %s" % ("PASS" if rep["checks"]["required_paths_ok"] else "FAIL",
                                        rep.get("required_paths", {}).get("checks")))
    p = rep.get("paths") or {}
    if p.get("vout_branch_structure"):
        s = p["vout_branch_structure"]
        lines.append("  VOUT 公共段 %.1f mil / J2 分支 %.1f mil / J3 分支 %.1f mil" % (
            s["common_length_mil"], s["branch_J2_length_mil"], s["branch_J3_length_mil"]))
    if p.get("gnd_return_structure"):
        s = p["gnd_return_structure"]
        lines.append("  GND 返回(至 C3.2) 公共段 %.1f mil / J2 分支 %.1f mil / J3 分支 %.1f mil" % (
            s["common_length_mil"], s["branch_J2_length_mil"], s["branch_J3_length_mil"]))
    r = rep.get("ratlines") or {}
    lines.append("飞线: %s 条%s" % (r.get("count"), "" if r.get("ok") else "（未清零/不可读）"))
    d = rep.get("drc") or {}
    if not (rep.get("overall") or {}).get("drc_required", True):
        lines.append("DRC: 未检查（调试/预保存口径 drc_required=false，不判定零违规）| executed=%s state=%s" % (
            d.get("executed"), d.get("state")))
    else:
        lines.append("DRC: %s | executed=%s state=%s totalCount=%s failedItems=%s | groups_consistent=%s" % (
            d.get("verdict"), d.get("executed"), d.get("state"), d.get("totalCount"), d.get("failedItems"),
            d.get("groups_consistent")))
    if cmp_rep:
        lines.append("保存前/重开后比较: %s | %s" % ("PASS" if cmp_rep.get("ok") else "FAIL", cmp_rep.get("checks")))
        li = (cmp_rep.get("details") or {}).get("lines") or {}
        lines.append("  线段: 保存前 %s -> 重开后 %s；同 ID %s；同 ID 几何变化 %s；重开新增/消失 ID %s/%s" % (
            li.get("pre_count"), li.get("post_count"), li.get("same_ids"), li.get("same_ids_but_geometry_changed"),
            li.get("post_ids_new_after_reopen"), li.get("pre_ids_absent_after_reopen")))
    lines.append("总体: %s" % rep["overall"]["status"])
    sg.write_text(os.path.join(out_dir, "verification_summary.txt"), "\n".join(lines) + "\n")


def cmd_generate(args):
    plan = pp.build_plan()
    ok, geom = pp.offline_checks(plan)
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    if getattr(args, "reset", False):
        msg = "--reset 在 V0.4.1 已停用：破坏性重置/删除既有板框与铜对象不得绕过写入前保护；请使用新建隔离空工程"
        ref = {"code": 12, "stage": "reset_disabled", "message": msg}
        rl = {"schema": "voltreach.pcb.run.v1", "started_at": sg._now(), "project_file": os.path.abspath(args.project),
              "out_dir": out_dir, "run_mode": args.run_mode, "steps": [], "sessions": [], "errors": [msg],
              "refusal": ref, "overall": "REFUSED"}
        sg.write_json(os.path.join(out_dir, "run_manifest.json"), rl)
        print("拒绝写入：%s" % msg)
        return 12
    sg.write_json(os.path.join(out_dir, "pcb_plan.json"), plan)
    sg.write_json(os.path.join(out_dir, "pcb_geometry_report.json"), geom)
    if not ok:
        print("PCB 离线几何检查失败，拒绝写入：")
        for e in geom["errors"]:
            print("  ERR:", e)
        return 4
    project_file = os.path.abspath(args.project)
    if not os.path.exists(project_file):
        print("工程文件不存在：%s" % project_file)
        return 2
    run_mode = args.run_mode
    project_dir = os.path.dirname(project_file)
    print("PCB 离线检查: PASS | 铜段 %d (顶%d/底%d) | 通孔 %d | 焊盘 %d | 运行模式: %s" % (
        geom["wire_count"], geom["top_tracks"], geom["bottom_tracks"], geom["via_count"], geom["pad_count"], run_mode))

    run_log = {"schema": "voltreach.pcb.run.v1", "started_at": sg._now(), "project_file": project_file,
               "out_dir": out_dir, "run_mode": run_mode, "steps": [], "sessions": [], "errors": []}

    def step(name, info=None, ok=None):
        run_log["steps"].append({"at": sg._now(), "step": name, "ok": ok, "info": info})
        print("[%s] %s%s" % (sg._now(), name, "" if info is None else " — " + str(info)[:260]))

    try:
        cli = sg.EdaCli(work_dir=DEFAULT_CLI_WORK)
    except sg.EdaCliError as e:
        print("EDA CLI 不可用：%s" % e)
        run_log["errors"].append(str(e))
        sg.write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return 5
    doc = cli.doctor()
    dv = (doc.get("value") or {}) if doc.get("ok") else {}
    run_log["eda"] = {"exe": cli.exe, "doctor": doc, "mode": cli.mode()}
    step("doctor", "connected=%s bridgeVersion=%s versionMatch=%s" % (
        dv.get("connected"), dv.get("bridgeVersion"), dv.get("versionMatch")))
    if not (doc.get("ok") and dv.get("connected")):
        print("EDA 未连接（doctor 未通过）：仅记录诊断并退出，不重启/不结束进程")
        sg.write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return 5

    registry = sg.SessionRegistry(getattr(args, "registry", None))
    run_log["registry"] = registry.path
    project_before = sg.tree_manifest(project_dir)
    sg.write_json(os.path.join(out_dir, "project_manifest_before.json"), project_before)
    sid = None
    current_owned = False
    write_sess = None
    try:
        sid, write_sess, st_env = sg.acquire_session(cli, registry, project_file, run_mode,
                                                      prefer_sid=getattr(args, "session", None))
        current_owned = bool(write_sess.get("opened_this_run")) and bool(write_sess.get("owned_by_tool"))
        run_log["sessions"].append(write_sess)
        step("session", "mode=%s session=%s origin=%s headless=%s owned=%s reused=%s opened_this_run=%s" % (
            run_mode, sid, write_sess.get("origin"), write_sess.get("headless"), write_sess.get("owned_by_tool"),
            write_sess.get("reused"), write_sess.get("opened_this_run")))
        # ---- V0.4.1 写入前会话保护（在同步/布局/保存等任何可能写入之前）----
        owned_ok = bool(write_sess.get("owned_by_tool")) and bool(registry.is_owned(sid))
        is_new = bool(write_sess.get("opened_this_run"))
        current_owned = bool(owned_ok and is_new)
        if run_mode in ("acceptance", "background"):
            if not (owned_ok and is_new):
                raise FlowStop(10, "写入前保护拒绝：%s 模式要求本轮新建且归属工具的会话；当前会话 %s "
                                   "(owned_by_tool=%s, owned_in_registry=%s, opened_this_run=%s, reused=%s) "
                                   "历史/外部会话不写、不关" % (
                                       run_mode, sid, write_sess.get("owned_by_tool"), bool(registry.is_owned(sid)),
                                       is_new, write_sess.get("reused")),
                               stage="session_guard",
                               details={"owned_by_tool": owned_ok, "opened_this_run": is_new,
                                        "reused": write_sess.get("reused"), "origin": write_sess.get("origin")})
        elif run_mode == "visible":
            if not getattr(args, "isolated_debug_target", False):
                raise FlowStop(11, "写入前保护拒绝：visible 模式写入必须显式 --isolated-debug-target 声明隔离调试目标，"
                                   "禁止自动接管用户/其它工程", stage="visible_target_guard",
                               details={"isolated_debug_target": False})
            if not owned_ok:
                raise FlowStop(10, "写入前保护拒绝：visible 模式仅允许本程序持有(owned)的隔离调试会话，"
                                   "外部会话不写、不关：%s" % sid, stage="session_guard",
                               details={"owned_by_tool": owned_ok, "origin": write_sess.get("origin")})
        st = (st_env.get("value") or {}) if st_env.get("ok") else {}
        if not (st.get("ok") and st.get("project", {}).get("uuid")):
            raise sg.EdaCliError("工程状态探测失败：%s" % json.dumps(st_env, ensure_ascii=False)[:300])
        project_uuid = st["project"]["uuid"]
        pages = st.get("pages") or []
        if not pages:
            raise sg.EdaCliError("工程中没有原理图图页（请先运行 V0.3.1 原理图生成）")
        run_log["target"] = {"projectId": project_uuid, "friendlyName": st.get("project", {}).get("friendlyName"),
                             "page": pages[0].get("name"), "editorVersion": st.get("editorVersion")}

        # 1) 同步前只读快照 + 目标唯一/身份一致/空目标/采集完整门禁（不通过则零写入停止）
        snap_sync_before = readback_session(cli, sid, out_dir, "snapshot_00_sync_before.json", timeout_ms=90000,
                                            skip_drc=True, project_uuid=project_uuid)
        pcb_uuid = (snap_sync_before.get("pcb") or {}).get("uuid")
        step("sync_before", "components=%d pads=%d lines=%d vias=%d polys=%d pcb=%s" % (
            len(snap_sync_before.get("components") or []), len(snap_sync_before.get("pads") or []),
            len(snap_sync_before.get("lines") or []), len(snap_sync_before.get("vias") or []),
            len(snap_sync_before.get("polylines") or []), pcb_uuid))
        target = pc.validate_empty_target(snap_sync_before, plan, project_uuid=project_uuid)
        sg.write_json(os.path.join(out_dir, "target_precheck.json"), target)
        step("target_precheck", "ok=%s pcb=%s pcbs=%s empty=%s counts=%s" % (
            target["ok"], target["pcb_uuid"], target["pcb_count"], target["empty"], target["counts"]), ok=target["ok"])
        if not target["ok"]:
            raise FlowStop(13, "同步前目标校验拒绝（不唯一/身份不符/非空/采集不完整）：%s" % "；".join(target["errors"]),
                           stage="target_precheck", details=target)
        run_log["target"]["pcbId"] = pcb_uuid
        run_log["target"]["pcbCount"] = target["pcb_count"]

        # 2) 原理图 -> PCB 同步（固定 projectUuid + pcbUuid；失败立即停止，不布局不保存）
        try:
            sres = sync_project(cli, sid, project_uuid, pcb_uuid, out_dir)
        except sg.EdaCliError as e:
            run_log["step_failure"] = {"stage": "sync", "message": str(e), "rollback_performed": False,
                                       "partial_write_possible": True}
            raise
        if not isinstance(sres, dict) or sres.get("ok") is not True:
            raise FlowStop(6, "PCB 同步返回失败，停止后续布局/保存：%s" % json.dumps(sres, ensure_ascii=False)[:400],
                           stage="sync_failed", details=sres if isinstance(sres, dict) else {})
        step("sync", "stage=%s imported=%s saved=%s comps=%s pads=%s" % (
            sres.get("stage"), sres.get("imported"), sres.get("saved"), sres.get("componentCount"), sres.get("padCount")))
        time.sleep(0.6)
        snap_sync_after = readback_session(cli, sid, out_dir, "snapshot_01_sync_after.json", timeout_ms=90000,
                                           skip_drc=True, project_uuid=project_uuid, pcb_uuid=pcb_uuid)
        sync_rep = pc.verify_sync(snap_sync_before, snap_sync_after, plan,
                                  meta={"editor": {"editorVersion": st.get("editorVersion"),
                                                   "bridgeVersion": dv.get("bridgeVersion")}})
        sg.write_json(os.path.join(out_dir, "sync_report.json"), sync_rep)
        step("sync_verify", "ok=%s comps=%d pads=%d nets=%s multi_pad=%s" % (
            sync_rep["ok"], len(snap_sync_after.get("components") or []), len(snap_sync_after.get("pads") or []),
            sync_rep.get("net_groups"), sync_rep.get("multi_pad_mapping")), ok=sync_rep["ok"])
        if not sync_rep["ok"]:
            raise FlowStop(6, "同步核对失败（缺件/错网/封装或映射异常），停止布线并保留诊断：%s" % sync_rep["errors"][:4])

        # 3) 布局 + 板框 + 显式铜段 + 通孔（先不保存）
        app = apply_plan_session(cli, sid, plan, project_uuid, pcb_uuid, save=False, out_dir=out_dir)
        step("apply", "placed=%d tracks_created=%d vias_created=%d outline=%s" % (
            len(app.get("placed") or []), len(app.get("tracksCreated") or []),
            len(app.get("viasCreated") or []), app.get("outlineCreated")))
        time.sleep(0.6)

        # 4) 保存前快照（不执行 DRC，避免把未重算缓存当结论）
        snap_presave = readback_session(cli, sid, out_dir, "snapshot_02_presave.json", timeout_ms=90000,
                                        skip_drc=True, project_uuid=project_uuid, pcb_uuid=pcb_uuid)
        step("presave_snapshot", "comps=%d pads=%d lines=%d vias=%d polys=%d drc=%s" % (
            len(snap_presave.get("components") or []), len(snap_presave.get("pads") or []),
            len(snap_presave.get("lines") or []), len(snap_presave.get("vias") or []),
            len(snap_presave.get("polylines") or []), (snap_presave.get("drc") or {}).get("verdict", "skipped")))

        # 5) 保存（失败立即停止，不重开不复验）
        try:
            sv = save_pcb(cli, sid, pcb_uuid, out_dir, project_uuid=project_uuid)
        except sg.EdaCliError as e:
            run_log["step_failure"] = {"stage": "save", "message": str(e), "rollback_performed": False}
            raise
        if not isinstance(sv, dict) or sv.get("saved") is not True:
            raise FlowStop(6, "PCB 保存未确认成功，停止后续重开/校验：%s" % json.dumps(sv, ensure_ascii=False)[:400],
                           stage="save_failed", details=sv if isinstance(sv, dict) else {})
        manifest_save = sg.tree_manifest(project_dir)
        sg.write_json(os.path.join(out_dir, "project_manifest_after_save.json"), manifest_save)
        step("save", "saved=%s docReady=%s pcb_file_changed=%s" % (
            sv.get("saved"), sv.get("docReady"),
            manifest_save.get("pcb/pcb1.epcb2", {}).get("sha256") != project_before.get("pcb/pcb1.epcb2", {}).get("sha256")))

        if run_mode == "visible":
            # 可见调试口径：不关闭会话、保持窗口打开；DRC 不在此模式宣称（需保存-关闭-重开复验）
            snap_post = readback_session(cli, sid, out_dir, "snapshot_after_save_same_session.json", timeout_ms=90000,
                                         skip_drc=True, project_uuid=project_uuid, pcb_uuid=pcb_uuid)
            ver = pc.verify_snapshot(snap_post, plan, drc_required=False)
            cmp = pc.compare_snapshots(snap_presave, snap_post, plan)
            sg.write_json(os.path.join(out_dir, "verify_report.json"), ver)
            sg.write_json(os.path.join(out_dir, "compare_report.json"), cmp)
            write_sess["kept_open"] = True
            write_sess["kept_open_at"] = sg._now()
            registry.set_status(sid, "kept_open")
            step("visible_capture", "session=%s 保持打开；总体=%s（DRC 未在本模式判定）" % (sid, ver["overall"]["status"]))
            sid = None
            current_owned = False
            overall_ok = ver["overall"]["ok"] and cmp["ok"]
            _write_summary(out_dir, ver, sync_rep, cmp, run_log)
            run_log["overall"] = "PASS" if overall_ok else "FAIL"
            sg.write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
            print("总体:", run_log["overall"])
            return 0 if overall_ok else 7

        # 6) acceptance / background：关闭本轮自建写会话 -> 重开 -> 采集(含 DRC) -> 校验
        if not registry.is_owned(sid) or not write_sess.get("opened_this_run"):
            raise sg.EdaCliError("内部保护：写会话 %s 非本轮新建的 owned 会话，拒绝关闭" % sid)
        crec = sg.close_owned_session(cli, registry, sid, "write", "保存完成后按%s模式轮换会话" % run_mode)
        write_sess["closed_by_us"] = crec.get("closed_by_us")
        write_sess["close_result"] = crec
        run_log["sessions"].append({**crec, "phase": "close_write", "close_phase": crec.get("phase")})
        step("close_write", "session=%s closed_by_us=%s" % (sid, crec.get("closed_by_us")))
        sid = None
        current_owned = False
        new_sid, st2_env, open_env, reopen_rec = sg.open_owned_session(cli, registry, project_file, run_mode, phase="reopen")
        sid = new_sid
        current_owned = True
        run_log["sessions"].append(reopen_rec)
        st2 = (st2_env.get("value") or {}) if st2_env.get("ok") else {}
        if not (st2.get("ok") and st2.get("project", {}).get("uuid") == project_uuid):
            raise sg.EdaCliError("重开后工程状态异常：%s" % json.dumps(st2_env, ensure_ascii=False)[:300])
        step("reopen", "session=%s headless=%s project=%s" % (sid, reopen_rec.get("headless"), project_uuid))
        time.sleep(0.4)

        snap_post = readback_session(cli, sid, out_dir, "snapshot_03_after_reopen.json", timeout_ms=120000,
                                     skip_drc=False, project_uuid=project_uuid, pcb_uuid=pcb_uuid)
        step("readback_after_reopen", "comps=%d pads=%d lines=%d vias=%d polys=%d ratlines=%s drc=%s/%s" % (
            len(snap_post.get("components") or []), len(snap_post.get("pads") or []),
            len(snap_post.get("lines") or []), len(snap_post.get("vias") or []),
            len(snap_post.get("polylines") or []), len(snap_post.get("ratlines") or []),
            (snap_post.get("drc") or {}).get("state"), (snap_post.get("drc") or {}).get("totalCount")))

        ver = pc.verify_snapshot(snap_post, plan, drc_required=True)
        cmp = pc.compare_snapshots(snap_presave, snap_post, plan)
        sg.write_json(os.path.join(out_dir, "verify_report.json"), ver)
        sg.write_json(os.path.join(out_dir, "compare_report.json"), cmp)
        manifest_after = sg.tree_manifest(project_dir)
        sg.write_json(os.path.join(out_dir, "project_manifest_after.json"), manifest_after)
        added = sorted(set(manifest_after) - set(project_before))
        removed = sorted(set(project_before) - set(manifest_after))
        modified = sorted(k for k in set(manifest_after) & set(project_before)
                          if manifest_after[k]["sha256"] != project_before[k]["sha256"])
        run_log["project_files_changed"] = {"added": added, "removed": removed, "modified": modified}

        if getattr(args, "keep_open", False):
            reopen_rec["kept_open"] = True
            registry.set_status(sid, "kept_open")
            step("keep_open", "重开会话 %s 保持打开（--keep-open）" % sid)
            sid = None
            current_owned = False
        else:
            crec2 = sg.close_owned_session(cli, registry, sid, "reopen", "复验采集完成，关闭本程序重开的会话")
            reopen_rec["closed_by_us"] = crec2.get("closed_by_us")
            reopen_rec["close_result"] = crec2
            run_log["sessions"].append({**crec2, "phase": "close_reopen", "close_phase": crec2.get("phase")})
            step("close_reopen", "session=%s closed_by_us=%s" % (sid, crec2.get("closed_by_us")))
            sid = None
            current_owned = False

        overall_ok = bool(ver["overall"]["ok"] and cmp["ok"])
        run_log["overall"] = "PASS" if overall_ok else "FAIL"
        run_log["verify_overall"] = ver["overall"]
        run_log["compare_ok"] = cmp["ok"]
        _write_summary(out_dir, ver, sync_rep, cmp, run_log)
        sg.write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        print("\n=== V0.4 PCB 生成与自检结果 ===")
        for k, v in (ver.get("checks") or {}).items():
            print("  %-30s %s" % (k, "OK" if v else "FAIL"))
        print("  同步核对: %s | 重开比较: %s" % ("OK" if sync_rep["ok"] else "FAIL", "OK" if cmp["ok"] else "FAIL"))
        print("  DRC: %s (state=%s totalCount=%s failedItems=%s)" % (
            ver["drc"]["verdict"], ver["drc"]["state"], ver["drc"]["totalCount"], ver["drc"]["failedItems"]))
        print("总体:", run_log["overall"])
        return 0 if overall_ok else 7

    except FlowStop as e:
        print("流程停止：%s" % e)
        run_log["errors"].append(str(e))
        run_log["refusal"] = {"code": e.code, "stage": getattr(e, "stage", "flow_stop"),
                              "message": str(e), "details": getattr(e, "details", {})}
        run_log["overall"] = "REFUSED"
        if sid and registry.is_owned(sid) and current_owned:
            try:
                rec = sg.close_owned_session(cli, registry, sid, "error_cleanup", "流程停止，仅清理本轮自建 owned 会话")
                run_log["sessions"].append({**rec, "phase": "error_cleanup", "close_phase": rec.get("phase")})
            except Exception:
                pass
        sg.write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return e.code
    except sg.EdaCliError as e:
        print("EDA 流程错误：%s" % e)
        run_log["errors"].append(str(e))
        if sid and registry.is_owned(sid) and current_owned:
            try:
                rec = sg.close_owned_session(cli, registry, sid, "error_cleanup", "异常退出，仅清理本轮自建 owned 会话")
                run_log["sessions"].append({**rec, "phase": "error_cleanup", "close_phase": rec.get("phase")})
            except Exception:
                pass
        elif sid:
            run_log["sessions"].append({"phase": "error_cleanup", "sessionId": sid, "closed_by_us": False,
                                        "opened_this_run": False, "reason": "非本轮新建/非 owned 会话，不自动关闭"})
        sg.write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return 8
    except Exception as e:
        import traceback
        traceback.print_exc()
        run_log["errors"].append("%s: %s" % (type(e).__name__, e))
        if sid and registry.is_owned(sid) and current_owned:
            try:
                rec = sg.close_owned_session(cli, registry, sid, "error_cleanup", "异常退出，仅清理本轮自建 owned 会话")
                run_log["sessions"].append({**rec, "phase": "error_cleanup", "close_phase": rec.get("phase")})
            except Exception:
                pass
        sg.write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return 9


def main(argv=None):
    ap = argparse.ArgumentParser(description="VoltReach V0.4 PCB 同步/布局/布线/验收")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="离线生成计划并几何检查")
    p.add_argument("--out-dir", required=True)
    g = sub.add_parser("generate", help="完整 V0.4 流程（同步->布局布线->保存->重开->校验）")
    g.add_argument("--spec", default=None, help="规格（遗留参数，计划固定取自 V0.3.1 受控拓扑）")
    g.add_argument("--project", required=True)
    g.add_argument("--out-dir", required=True)
    g.add_argument("--run-mode", choices=list(RUN_MODES), default="acceptance")
    g.add_argument("--session", default=None)
    g.add_argument("--registry", default=None)
    g.add_argument("--reset", action="store_true", help="已停用（V0.4.1）：传入即拒绝，禁止破坏性重置")
    g.add_argument("--isolated-debug-target", action="store_true",
                   help="visible 写入必填：显式声明目标为本工具专用的隔离调试空工程")
    g.add_argument("--keep-open", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "plan":
        plan = pp.build_plan()
        ok, geom = pp.offline_checks(plan)
        sg.write_json(os.path.join(args.out_dir, "pcb_plan.json"), plan)
        sg.write_json(os.path.join(args.out_dir, "pcb_geometry_report.json"), geom)
        print("PCB 离线检查:", "PASS" if ok else "FAIL", "| 铜段 %d (顶%d/底%d) | 通孔 %d | 焊盘 %d" % (
            geom["wire_count"], geom["top_tracks"], geom["bottom_tracks"], geom["via_count"], geom["pad_count"]))
        for e in geom["errors"]:
            print("  ERR:", e)
        for w in geom["warnings"]:
            print("  WARN:", w)
        return 0 if ok else 1
    if args.cmd == "generate":
        return cmd_generate(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
