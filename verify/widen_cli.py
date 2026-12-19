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
import widen_provenance as wprov  # noqa: E402
from v07_report import generator as report_gen  # noqa: E402

SCHEMA_PLAN = "voltreach.v08.plan.v1"
SCHEMA_APPLY = "voltreach.v08.apply.v1"
SCHEMA_DRILL = "voltreach.v08.drill.v1"
SCHEMA_WIDEN = "voltreach.v08.widen.v1"
ISOLATED_ROOT = os.path.realpath("C:/嘉立创/工程路径")
VENDOR_42A = os.path.join(HERE, "vendor", "width42a")
DEFAULT_WORK = os.path.join(REPO, ".tmp", "v08", "cli_work")
DEFAULT_REGISTRY = os.path.join(REPO, ".tmp", "v08", "session_registry.json")
DEFAULT_PROV_REGISTRY = os.path.join(REPO, ".tmp", "v081", "provenance_registry.json")
POUR_SCHEMA = "voltreach.v081.pour_evidence.v1"
POUR_MAX_AGE_S = 1800.0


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
# V0.8.1：铺铜采集证据 / 派生来源校验
# ---------------------------------------------------------------------------
def _outline_ids_from_snapshot(snap):
    return sorted(p["id"] for p in (snap.get("polylines") or [])
                  if p.get("layer") == 11 and isinstance(p.get("id"), str))


def collect_pour_evidence(cli, sid, project_file, project_uuid, pcb_uuid, snapshot_path, out_dir, name):
    """在指定 PCB 的当前会话只读采集铺铜/填充/区域/板框列表，并生成与基线快照绑定的证据 JSON。"""
    env = _invoke_file(cli, sid, os.path.join(HERE, "pcb_js", "readback_pours.js"),
                       {"projectUuid": project_uuid, "pcbUuid": pcb_uuid}, tag="pours")
    val = env.get("value") if isinstance(env, dict) else None
    write_json(os.path.join(out_dir, name + ".envelope.json"), env)
    if not isinstance(val, dict):
        val = {"schema": "voltreach.v081.pours_readback.v1", "ok": False, "executed": False,
               "errors": ["无有效返回：" + json.dumps(env, ensure_ascii=False)[:400]]}
    write_json(os.path.join(out_dir, name + ".json"), val)
    snap = load_json(snapshot_path)
    snap_sha = _sha256_file(snapshot_path)
    outline_snap = _outline_ids_from_snapshot(snap)
    outline_got = sorted(val.get("outline_ids") or [])
    reasons = []
    if val.get("ok") is not True:
        reasons.append({"code": "POUR_READBACK_NOT_OK", "detail": "铺铜只读采集未确认“可读且空/异常”：%s" % (val.get("errors") or [])[:3]})
    if val.get("executed") is not True:
        reasons.append({"code": "POUR_READBACK_NOT_EXECUTED", "detail": "铺铜只读采集未执行"})
    if val.get("copper_empty") is not True:
        reasons.append({"code": "POUR_NOT_EMPTY_OR_UNKNOWN", "detail": "copper_empty=%r（有铺铜/未采集均不得视为无铜）" % val.get("copper_empty")})
    if val.get("outline_readable") is not True or val.get("outline_count", 0) < 1:
        reasons.append({"code": "OUTLINE_NOT_READABLE", "detail": "板框列表不可读或为空"})
    if val.get("projectUuid") != project_uuid:
        reasons.append({"code": "PROJECT_UUID_MISMATCH", "detail": "采集工程 UUID %r 与目标 %r 不符" % (val.get("projectUuid"), project_uuid)})
    if val.get("pcbUuid") != pcb_uuid:
        reasons.append({"code": "PCB_UUID_MISMATCH", "detail": "采集 PCB UUID %r 与目标 %r 不符" % (val.get("pcbUuid"), pcb_uuid)})
    if outline_got != outline_snap:
        reasons.append({"code": "OUTLINE_IDS_MISMATCH", "detail": "采集板框 ID %s 与基线快照 %s 不符" % (outline_got, outline_snap)})
    ev = {
        "schema": POUR_SCHEMA, "captured_at": _now(), "captured_at_epoch": time.time(),
        "project_file": os.path.abspath(project_file), "project_uuid": project_uuid, "pcb_uuid": pcb_uuid,
        "baseline_snapshot_file": os.path.abspath(snapshot_path), "baseline_snapshot_sha256": snap_sha,
        "script": "verify/pcb_js/readback_pours.js",
        "script_sha256": _sha256_file(os.path.join(HERE, "pcb_js", "readback_pours.js")),
        "method": "只读 getAll：PCB_PrimitivePour(覆铜边框) / Poured(覆铜填充) / Fill(填充) / Region(禁止约束区域) / Polyline(layer 11 板框)，均须可读且计数为 0（板框≥1）",
        "verified_empty": not reasons, "reasons": reasons,
        "result_file": os.path.abspath(os.path.join(out_dir, name + ".json")),
        "copper_summary": {k: {kk: (v.get(kk) if kk != "ids" else (v.get("ids") or [])[:10]) for kk in ("readable", "count", "error")}
                           for k, v in ((val.get("copper") or {}).items() if isinstance(val.get("copper"), dict) else []) if k != "outline"},
        "outline_ids": outline_got,
    }
    return ev


def validate_pour_evidence_obj(ev, snap, snap_sha, now_epoch=None, max_age_s=POUR_MAX_AGE_S):
    reasons = []
    if not isinstance(ev, dict):
        return {"ok": False, "reasons": [{"code": "BAD_EVIDENCE", "detail": "证据不是对象"}], "summary": None}
    if ev.get("schema") != POUR_SCHEMA:
        reasons.append({"code": "BAD_SCHEMA", "detail": "证据 schema=%r" % ev.get("schema")})
    if ev.get("baseline_snapshot_sha256") != snap_sha:
        reasons.append({"code": "SNAPSHOT_BINDING", "detail": "证据绑定的基线快照哈希 %r 与当前基线 %r 不符" % (ev.get("baseline_snapshot_sha256"), snap_sha)})
    snap_pu = (snap.get("project") or {}).get("uuid")
    snap_pcb = (snap.get("pcb") or {}).get("uuid")
    if ev.get("project_uuid") != snap_pu:
        reasons.append({"code": "PROJECT_MISMATCH", "detail": "证据工程 UUID 与基线快照不符"})
    if ev.get("pcb_uuid") != snap_pcb:
        reasons.append({"code": "PCB_MISMATCH", "detail": "证据 PCB UUID 与基线快照不符"})
    if ev.get("verified_empty") is not True:
        reasons.append({"code": "NOT_VERIFIED_EMPTY", "detail": "证据未确认“接口可读且铺铜/填充为空”：%s" % (ev.get("reasons") or [])[:3]})
    script_path = os.path.join(HERE, "pcb_js", "readback_pours.js")
    if ev.get("script_sha256") != _sha256_file(script_path):
        reasons.append({"code": "SCRIPT_CHANGED", "detail": "采集脚本哈希与证据不一致"})
    if sorted(ev.get("outline_ids") or []) != _outline_ids_from_snapshot(snap):
        reasons.append({"code": "OUTLINE_MISMATCH", "detail": "证据板框 ID 与基线快照不一致"})
    now_e = time.time() if now_epoch is None else float(now_epoch)
    try:
        age = now_e - float(ev.get("captured_at_epoch"))
    except (TypeError, ValueError):
        age = None
    if age is None:
        reasons.append({"code": "BAD_TIMESTAMP", "detail": "证据缺少有效采集时间"})
    else:
        if age > max_age_s:
            reasons.append({"code": "STALE", "detail": "证据已过期：%.0f s > %.0f s" % (age, max_age_s)})
        if age < -300:
            reasons.append({"code": "FUTURE_TIMESTAMP", "detail": "证据采集时间在未来：%.0f s" % age})
    summary = {k: ev.get(k) for k in ("schema", "captured_at", "captured_at_epoch", "project_uuid", "pcb_uuid",
                                       "baseline_snapshot_sha256", "script_sha256", "verified_empty", "copper_summary", "outline_ids", "method")}
    summary["age_s"] = age
    return {"ok": not reasons, "reasons": reasons, "summary": summary}


def validate_pour_evidence_file(path, snap, snap_sha, now_epoch=None, max_age_s=POUR_MAX_AGE_S):
    if not os.path.isfile(path):
        return {"ok": False, "reasons": [{"code": "MISSING", "detail": "缺少铺铜采集证据：%s" % path}], "summary": None}
    try:
        ev = load_json(path)
    except Exception as exc:
        return {"ok": False, "reasons": [{"code": "UNREADABLE", "detail": str(exc)}], "summary": None}
    out = validate_pour_evidence_obj(ev, snap, snap_sha, now_epoch=now_epoch, max_age_s=max_age_s)
    out["summary"] = dict(out.get("summary") or {}, evidence_file=os.path.abspath(path))
    return out


def provenance_gate(project, prov_registry, baseline_dir=None, plan=None, backup_manifest=None, expected_pcb_uuid=None):
    prov = wprov.provenance_check(project, prov_registry,
                                  expected_pcb_uuid=(expected_pcb_uuid if expected_pcb_uuid is not None else (plan or {}).get("pcb_uuid")))
    if not prov.get("ok"):
        return {"ok": False, "stage": "provenance", "reasons": prov.get("reasons") or [], "provenance": prov, "baseline_link": None}
    if baseline_dir is None:
        return {"ok": True, "stage": "provenance", "reasons": [], "provenance": prov, "baseline_link": None}
    link = wprov.link_baseline(prov, project, baseline_dir, plan=plan, baseline_backup_manifest_path=backup_manifest)
    if not link.get("ok"):
        return {"ok": False, "stage": "provenance_baseline", "reasons": link.get("reasons") or [], "provenance": prov, "baseline_link": link}
    return {"ok": True, "stage": "provenance", "reasons": [], "provenance": prov, "baseline_link": link}


def _provenance_public(gate):
    if not gate:
        return None
    p = gate.get("provenance") or {}
    return {"ok": gate.get("ok"), "stage": gate.get("stage"), "reasons": gate.get("reasons"),
            "record": p.get("record"), "checks": p.get("checks"), "baseline_link": gate.get("baseline_link")}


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
        snap_path = os.path.join(out_dir, "snapshot_baseline.json")
        pour_ev = collect_pour_evidence(cli, sid, project, pu, pcb_uuid, snap_path, out_dir, "pour_check_baseline")
        write_json(os.path.join(out_dir, "pour_evidence.json"), pour_ev)
        close_rec = sg.close_owned_session(cli, registry, sid, "baseline_done", "基线与铺铜只读采集完成，关闭本轮自建会话")
    except Exception:
        sg.close_owned_session(cli, registry, sid, "baseline_error", "基线采集异常，仅关闭本轮自建会话")
        raise
    snap_sha = _sha256_file(snap_path)
    prov_soft = wprov.provenance_check(project, args.prov_registry, expected_pcb_uuid=pcb_uuid) if getattr(args, "prov_registry", None) else None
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
        "pour_check": {"verified_empty": bool(pour_ev.get("verified_empty")), "reasons": pour_ev.get("reasons"),
                       "evidence_file": os.path.join(out_dir, "pour_evidence.json"),
                       "copper_summary": pour_ev.get("copper_summary"), "outline_ids": pour_ev.get("outline_ids")},
        "provenance": {"ok": bool(prov_soft.get("ok")) if prov_soft else None,
                       "code": prov_soft.get("code") if prov_soft else None,
                       "reasons": prov_soft.get("reasons") if prov_soft else None,
                       "record": prov_soft.get("record") if prov_soft else None},
        "session_close": {"closed_by_us": close_rec.get("closed_by_us")},
    }
    write_json(os.path.join(out_dir, "baseline_summary.json"), summary)
    print(json.dumps(summary, ensure_ascii=False, indent=1)[:1800])
    ok = bool(snap.get("ok") and snap.get("docReady") and snap.get("drc", {}).get("executed") and ro["unchanged"]
              and pour_ev.get("verified_empty"))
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
    # V0.8.1：铺铜只读证据绑定校验（离线预览仍显示候选，但没有证据/过期/非空一律不授予写入资格）
    snap_sha = _sha256_file(snap_path)
    pour_check = validate_pour_evidence_file(os.path.join(baseline_dir, "pour_evidence.json"), snap, snap_sha)
    plan["pour_verification"] = {"verified_empty": bool(pour_check.get("ok")), "reasons": pour_check.get("reasons"),
                                 "evidence": pour_check.get("summary")}
    we_reasons = list(pour_check.get("reasons") or [])
    if plan.get("status") != "PLAN_READY_PREVIEW_ONLY":
        we_reasons.append({"code": "PLAN_NOT_READY", "detail": "计划状态 %s 不可写入" % plan.get("status")})
    plan["write_eligibility"] = {
        "eligible": plan.get("status") == "PLAN_READY_PREVIEW_ONLY" and bool(pour_check.get("ok")),
        "offline_candidate_display_only": plan.get("status") == "PLAN_READY_PREVIEW_ONLY" and not bool(pour_check.get("ok")),
        "pour_evidence_verified": bool(pour_check.get("ok")),
        "reasons": we_reasons,
        "note": "写入资格仅是必要条件：实际 apply 还会重新校验派生来源、实时回读与实时铺铜只读采集，任一不满足即零写入",
    }
    write_json(os.path.join(out_dir, "plan.json"), plan)
    return plan


def cmd_plan(args):
    plan = build_plan(args.baseline_dir, args.policy, args.constraints, args.copper_um, args.python, args.out_dir)
    print(json.dumps({"status": plan.get("status"), "reason": plan.get("reason"),
                      "rank": plan.get("rank"), "precheck": plan.get("precheck"),
                      "pour_verification": plan.get("pour_verification"),
                      "write_eligibility": plan.get("write_eligibility"),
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
    # V0.8.1：写入前先做派生来源/基线绑定校验（无派生登记或错配则零写入，不打开会话、不接触 EDA）
    pgate = provenance_gate(project, args.prov_registry, baseline_dir=args.baseline_dir, plan=plan,
                            expected_pcb_uuid=plan.get("pcb_uuid"))
    if not pgate.get("ok"):
        rep = {"schema": SCHEMA_APPLY, "status": "REFUSED_PROVENANCE", "ok": False, "zero_write": True,
               "reason": "派生来源/基线绑定校验拒绝，未打开会话、未调用任何写入接口",
               "reasons": pgate.get("reasons"), "provenance": _provenance_public(pgate)}
        write_json(os.path.join(out_dir, "apply_result.json"), rep)
        print(json.dumps({"status": rep["status"], "reason": rep["reason"], "reasons": pgate.get("reasons")}, ensure_ascii=False))
        return 3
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
        # V0.8.1：铺铜采集门禁——基线证据（绑定基线快照/时间有效）+ 本次实时只读采集，两者都要“可读且空”
        base_snap_path = os.path.join(args.baseline_dir, "snapshot_baseline.json")
        base_pour = validate_pour_evidence_file(os.path.join(args.baseline_dir, "pour_evidence.json"), base_snap, _sha256_file(base_snap_path))
        live_pour_ev = collect_pour_evidence(cli, sid, project, pu, live_pre["pcb"]["uuid"], base_snap_path, out_dir, "pour_live_check")
        write_json(os.path.join(out_dir, "pour_live_evidence.json"), live_pour_ev)
        live_pour = validate_pour_evidence_obj(live_pour_ev, base_snap, _sha256_file(base_snap_path))
        pour_gate_ok = bool(base_pour.get("ok") and live_pour.get("ok"))
        write_json(os.path.join(out_dir, "pour_gate.json"), {"ok": pour_gate_ok, "baseline_evidence": base_pour, "live": live_pour,
                                                             "note": "区分“确认无铺铜（接口可读且各列表为空）”与“未采集/异常/过期”；任一不满足禁止写入"})
        if not pour_gate_ok:
            rep = {"schema": SCHEMA_APPLY, "status": "REFUSED_POUR_UNVERIFIED", "zero_write": True, "ok": False,
                   "reason": "铺铜采集证据不足/过期/非空/未确认，未调用任何写入接口",
                   "pour_gate": {"baseline_ok": base_pour.get("ok"), "baseline_reasons": base_pour.get("reasons"),
                                 "live_ok": live_pour.get("ok"), "live_reasons": live_pour.get("reasons")},
                   "provenance": _provenance_public(pgate)}
            write_json(os.path.join(out_dir, "apply_result.json"), rep)
            sg.close_owned_session(cli, registry, sid, "apply_refused", "铺铜门禁拒绝，零写入关闭自建会话")
            print(json.dumps({"status": rep["status"], "reason": rep["reason"], "pour_gate": rep["pour_gate"]}, ensure_ascii=False))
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
               "write_counts": {"planned": len(edits), "modify_attempts": val.get("attempts"), "modify_applied": len(val.get("applied") or []),
                                "saved": bool(saved.get("saved"))},
               "provenance": _provenance_public(pgate),
               "pour_gate": {"ok": pour_gate_ok, "baseline_ok": base_pour.get("ok"), "live_ok": live_pour.get("ok"),
                             "evidence_file": os.path.join(out_dir, "pour_live_evidence.json")},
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
    # V0.8.1：故障演练同样必须先通过派生来源/基线绑定校验
    pgate = provenance_gate(project, args.prov_registry, baseline_dir=args.baseline_dir, plan=plan,
                            backup_manifest=args.baseline_manifest, expected_pcb_uuid=plan.get("pcb_uuid"))
    if not pgate.get("ok"):
        rep = {"schema": SCHEMA_DRILL, "generated_at": _now(), "status": "REFUSED_PROVENANCE", "refused": True,
               "zero_write": True, "reasons": pgate.get("reasons"), "provenance": _provenance_public(pgate),
               "note": "派生来源/基线清单校验拒绝，未打开会话、未写入"}
        write_json(os.path.join(out_dir, "drill_report.json"), rep)
        print(json.dumps({"status": rep["status"], "reasons": pgate.get("reasons")}, ensure_ascii=False))
        return 3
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
              "provenance": _provenance_public(pgate),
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
        # V0.8.1：演练写入前同样做铺铜门禁（基线证据 + 实时只读采集），未确认即不写
        base_snap_path = os.path.join(args.baseline_dir, "snapshot_baseline.json")
        base_pour = validate_pour_evidence_file(os.path.join(args.baseline_dir, "pour_evidence.json"), base_snap, _sha256_file(base_snap_path))
        live_pour_ev = collect_pour_evidence(cli, sid, project, pu, pcb_live, base_snap_path, out_dir, "pour_live_check")
        write_json(os.path.join(out_dir, "pour_live_evidence.json"), live_pour_ev)
        live_pour = validate_pour_evidence_obj(live_pour_ev, base_snap, _sha256_file(base_snap_path))
        pour_gate = {"ok": bool(base_pour.get("ok") and live_pour.get("ok")), "baseline_evidence": base_pour, "live": live_pour}
        write_json(os.path.join(out_dir, "pour_gate.json"), pour_gate)
        report["pour_gate"] = {"ok": pour_gate["ok"], "baseline_ok": base_pour.get("ok"), "live_ok": live_pour.get("ok"),
                               "evidence_file": os.path.join(out_dir, "pour_live_evidence.json")}
        if not pour_gate["ok"]:
            report["status"] = "REFUSED_POUR_UNVERIFIED"; report["refused"] = True; report["zero_write"] = True
            write_json(os.path.join(out_dir, "drill_report.json"), report)
            sg.close_owned_session(cli, registry, sid, "drill_refused", "铺铜门禁拒绝，零写入关闭自建会话")
            sid = None
            print(json.dumps({"status": report["status"], "pour_gate": report["pour_gate"]}, ensure_ascii=False))
            return 3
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
        "step1_modify_attempts": val0.get("attempts"), "step1_modify_applied": len(val0.get("applied") or []),
        "step1_save_count": 1 if saved.get("saved") else 0,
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
# derive（V0.8.1：从公开源工程只读派生隔离副本并登记来源）
# ---------------------------------------------------------------------------
def cmd_derive(args):
    rec = wprov.derive_copy(args.source, args.name, args.root, args.prov_registry)
    out = {"schema": "voltreach.v081.derive.v1", "created_at": rec["created_at"], "id": rec["id"],
           "friendly": rec["friendly"], "copy_dir": rec["copy_dir"], "project_file": rec["project_file"],
           "source_dir": rec["source_dir"], "pcb_uuid": rec["pcb_uuid"], "uuid_map": rec["uuid_map"],
           "files": rec["copy_file_count"], "provenance_registry": os.path.abspath(args.prov_registry),
           "note": "源工程只读并已核对派生前后哈希一致；派生记录写入本轮登记表；不覆盖已存在目录"}
    if args.out:
        write_json(args.out, out)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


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
        p.add_argument("--prov-registry", default=DEFAULT_PROV_REGISTRY, help="V0.8.1 派生副本来源登记表（默认仓库 .tmp/v081/provenance_registry.json）")

    b = sub.add_parser("baseline", help="隔离副本基线回读 + V0.5–V0.7 分析")
    b.add_argument("--project", required=True)
    b.add_argument("--config", required=True)
    b.add_argument("--spec", required=True)
    b.add_argument("--out-dir", required=True)
    b.add_argument("--backup-dir", default=None, help="修改前把整个隔离副本目录完整备份到此新目录（不存在才写）")
    b.add_argument("--html", default=None)
    add_common(b)

    dv = sub.add_parser("derive", help="V0.8.1：从公开源工程只读派生隔离副本并登记来源（写入登记表）")
    dv.add_argument("--source", required=True, help="公开源工程目录（只读）")
    dv.add_argument("--name", required=True, help="新副本名称（必须含“隔离副本”）")
    dv.add_argument("--root", default="C:/嘉立创/工程路径", help="隔离根目录")
    dv.add_argument("--prov-registry", default=DEFAULT_PROV_REGISTRY, help="派生登记表路径")
    dv.add_argument("--out", default=None, help="把派生记录摘要写到该 JSON")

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
        if args.cmd == "derive":
            return cmd_derive(args)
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
