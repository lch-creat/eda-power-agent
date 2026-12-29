#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.3 原理图自动生成入口（结构化数据驱动；核心流程不依赖图片识别/视觉模型）。

流程
----
    请求文本 --(sch_spec.parse_request)--> 规格 spec.json
    spec.json --(sch_spec.build_buck_design + buck.analyze)--> 计算原始结果 analysis.json + 摘要
    analysis.json --(sch_spec.evaluate_gate)--> 闸门 gate.json
        硬性额定超限/项目约束失败 -> BLOCK：不调用 EDA、零写入，退出码 3
        其余 -> ALLOW_DRAFT：只允许「参数待选型」草稿
    spec.json --(sch_plan.build_plan + offline_checks)--> 布局/连线计划 plan.json（确定性几何检查）
    plan.json --(嘉立创 EDA CLI + Source API，JS 脚本)--> 新建隔离工程内放置器件/连线/NoConnect/标签/文字
    sch_SourcePin.getGeometry 实际回读引脚坐标 -> 按实际端点连线（不假设坐标）
    waitForPersistReady + waitForAllDocsConsistent -> 采集保存前快照 -> sch_Document.save()
    关闭自建 CLI 会话 -> open --path 重开 -> 采集重开后快照（验收基准）
    --(sch_compare)--> 连接集合比较（按位号.脚号；无极性两端器件允许互换）+ 属性核对 + ERC 汇总

命令
----
    python verify/sch_gen.py extract --out spec.json [--request "..."] [--vin-peak 31]
    python verify/sch_gen.py gate    --spec spec.json --out-dir DIR        # 只算不写；BLOCK 退出 3
    python verify/sch_gen.py plan    --spec spec.json --out-dir DIR        # 闸门 + 计划 + 几何检查
    python verify/sch_gen.py generate --spec spec.json --project <x.eprj3> --out-dir DIR
                                [--stage-dir ASCII_DIR] [--page P1] [--schematic Schematic1]
    python verify/sch_gen.py verify --plan plan.json --protel NET [--jlc JSON]
    python verify/sch_gen.py counterexamples --plan plan.json --protel NET --out-dir DIR

说明
----
* EDA 可执行文件路径取 ``--cli`` 或环境变量 ``LCEDA_PRO_EXE``，默认 ``D:/jlc/lceda-pro/lceda-pro.exe``。
* 只对「新建、隔离的测试工程」写入：write_page.js 会先核对工程 UUID 与空页状态，不覆盖任何已有内容；
  只关闭/清理本脚本打开或重开的 CLI 会话，不触碰既有用户工程、不推送、不上传云端。
* 截图/PNG 仅用于展示与人工美观复核，不参与任何判定。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import uuid
import subprocess
import sys
import time
import argparse as _argparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import buck  # noqa: E402
import sch_spec  # noqa: E402
import sch_plan  # noqa: E402
import sch_compare as sc  # noqa: E402

SCHEMA_REPORT = "voltreach.sch.verify.v1"
SCHEMA_COUNTEREXAMPLES = "voltreach.sch.counterexamples.v1"
SCHEMA_SESSIONS = "voltreach.sch.sessions.v1"
JS_DIR = os.path.join(HERE, "sch_js")
DEFAULT_CLI = "D:/jlc/lceda-pro/lceda-pro.exe"
REGISTRY_OWNER = "voltreach-v0.3"
RUN_MODES = ("acceptance", "visible", "background")
DEFAULT_REGISTRY = os.path.join(REPO, ".tmp", "v03_session_registry.json")

_STRIP_ENV = ("ELECTRON_RUN_AS_NODE", "NODE_OPTIONS", "LCEDA_RUN_AS_NODE")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text if text is not None else "")
    return path


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_manifest(root):
    """目录清单（相对路径 -> 大小/sha256），用于证明工程文件与基线一致/发生变化。"""
    root = os.path.abspath(root)
    out = {}
    for base, _dirs, files in os.walk(root):
        for fn in sorted(files):
            fp = os.path.join(base, fn)
            rel = os.path.relpath(fp, root).replace("\\", "/")
            out[rel] = {"size": os.path.getsize(fp), "sha256": sha256_file(fp)}
    return out


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def _norm_path(p):
    return (p or "").replace("\\", "/").rstrip("/").lower()


# ---------------------------------------------------------------------------
# EDA CLI 封装
# ---------------------------------------------------------------------------
class EdaCliError(RuntimeError):
    pass


class EdaCli:
    def __init__(self, exe=None, work_dir=None):
        self.exe = os.path.abspath(exe or os.environ.get("LCEDA_PRO_EXE") or DEFAULT_CLI)
        if not os.path.isfile(self.exe):
            raise EdaCliError("找不到嘉立创 EDA 可执行文件：%s（可用 --cli 或 LCEDA_PRO_EXE 指定）" % self.exe)
        self.exe_dir = os.path.dirname(self.exe)
        self.work_dir = os.path.abspath(work_dir or os.path.join(REPO, ".tmp", "v03_cli"))
        os.makedirs(self.work_dir, exist_ok=True)
        self._code_seq = 0

    def _env(self):
        env = dict(os.environ)
        for k in _STRIP_ENV:
            env.pop(k, None)
        return env

    def run(self, args, timeout=180):
        cmd = [self.exe] + list(args)
        try:
            p = subprocess.run(cmd, cwd=self.exe_dir, env=self._env(), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": {"code": "CLI_TIMEOUT", "message": "命令超时：%s" % " ".join(args[:2])}}
        txt = (p.stdout or "") + ("\n" + p.stderr if p.stderr else "")
        # CLI 在最后输出一行 JSON 信封
        env = None
        for line in reversed(txt.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    env = json.loads(line)
                    break
                except Exception:
                    continue
        if env is None:
            env = {"ok": False, "error": {"code": "CLI_NO_JSON", "message": (txt or "")[-500:], "rc": p.returncode}}
        return env

    def doctor(self):
        return self.run(["doctor"], timeout=30)

    def mode(self):
        return self.run(["mode", "query"], timeout=30)

    def version(self):
        env = self.run(["--help"], timeout=30)
        # --help 不走 JSON 信封，这里返回原始 error.message 里的首行版本
        msg = ((env.get("error") or {}).get("message") or "").strip().splitlines()
        return msg[0] if msg else None

    def list_sessions(self):
        env = self.run(["session", "list"], timeout=30)
        if env.get("ok"):
            return env.get("value") or []
        return []

    def open_project(self, project_file, headless=False):
        args = ["open", "--path", project_file]
        if headless:
            args += ["--headless", "true"]
        return self.run(args, timeout=60)

    def close_session(self, sid, destroy=True):
        args = ["session", "close", "--session", str(sid)]
        if destroy:
            args += ["--destroy", "true"]
        return self.run(args, timeout=30)

    def invoke(self, sid, js_name, args=None, timeout_ms=180000):
        src = open(os.path.join(JS_DIR, js_name), "r", encoding="utf-8").read()
        payload = "const __ARGS__ = " + json.dumps(args or {}, ensure_ascii=True, separators=(",", ":")) + ";\n"
        self._code_seq += 1
        code_path = os.path.join(self.work_dir, "code_%d_%s.js" % (self._code_seq, os.path.splitext(js_name)[0]))
        with open(code_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(payload + src)
        env = self.run(["invoke", "--session", str(sid), "--code-file", code_path,
                        "--timeout", str(int(timeout_ms))], timeout=int(timeout_ms / 1000) + 30)
        return env, code_path


# ---------------------------------------------------------------------------
# 计算 + 闸门
# ---------------------------------------------------------------------------
def analyze_spec(spec):
    design = sch_spec.build_buck_design(spec)
    result = buck.analyze(design, base_dir=REPO)
    gate = sch_spec.evaluate_gate(result, spec)
    return design, result, gate


def emit_analysis(spec, design, result, gate, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    sch_spec.write_spec(spec, os.path.join(out_dir, "spec.json"))
    write_json(os.path.join(out_dir, "design.json"), design)
    write_json(os.path.join(out_dir, "analysis.json"), result)
    write_text(os.path.join(out_dir, "calc_summary.txt"), buck.format_summary(result))
    write_json(os.path.join(out_dir, "gate.json"), gate)
    lines = []
    lines.append("VoltReach V0.3 计算闸门（%s）" % _now())
    lines.append("引擎: %s %s | 状态: %s (exit %s, mixed=%s)" % (
        result.get("engine"), result.get("engine_version"), result.get("status"),
        result.get("exit_code"), result.get("mixed")))
    lines.append("闸门结论: %s（write_allowed=%s, draft_required=%s, production_bom=%s）" % (
        gate.get("decision"), gate.get("write_allowed"), gate.get("draft_required"), gate.get("production_bom")))
    for r in gate.get("reasons") or []:
        lines.append("  - " + r)
    lines.append("")
    lines.append(gate.get("policy") or "")
    write_text(os.path.join(out_dir, "gate_summary.txt"), "\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# 会话管理与归属登记
# ---------------------------------------------------------------------------
def _wait_for_state(cli, sid, timeout_s=25):
    """在指定会话里轮询工程状态，直到当前工程与图页就绪。"""
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout_s:
        env, _ = cli.invoke(sid, "project_state.js", {}, timeout_ms=30000)
        last = env
        val = (env.get("value") or {}) if env.get("ok") else {}
        if env.get("ok") and val.get("ok") and (val.get("project") or {}).get("uuid"):
            return env
        time.sleep(1.0)
    return last or {"ok": False, "error": {"code": "STATE_TIMEOUT"}}


def _session_matches_project(session, project_file):
    p = _norm_path(session.get("path"))
    return p in (_norm_path(project_file), _norm_path(os.path.dirname(project_file)))


class SessionRegistry:
    """本工具自行打开/保留的 EDA 会话归属登记（跨 CLI 调用持久化）。

    只有登记为 ``owner == REGISTRY_OWNER`` 的会话才允许由本工具自动关闭/销毁；
    用户手动打开的会话（session list 中 origin=user）或其它任务创建的会话一律只读借用、绝不关闭。
    """

    def __init__(self, path=None):
        self.path = os.path.abspath(path or os.environ.get("VOLTREACH_SESSION_REGISTRY") or DEFAULT_REGISTRY)
        self.data = {"schema": SCHEMA_SESSIONS, "sessions": {}}
        if os.path.isfile(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict) and isinstance(loaded.get("sessions"), dict):
                    self.data = loaded
                    self.data.setdefault("schema", SCHEMA_SESSIONS)
            except Exception:
                pass

    def save(self):
        write_json(self.path, self.data)

    def entry(self, sid):
        return self.data["sessions"].get(str(sid))

    def is_owned(self, sid):
        e = self.entry(sid)
        return bool(e and e.get("owner") == REGISTRY_OWNER)

    def register(self, sid, project_file, mode, headless, origin=None):
        self.data["sessions"][str(sid)] = {
            "owner": REGISTRY_OWNER, "project": _norm_path(project_file),
            "mode": mode, "headless": bool(headless), "origin_at_open": origin,
            "status": "alive", "registered_at": _now(),
        }
        self.save()

    def set_status(self, sid, status):
        e = self.entry(sid)
        if e:
            e["status"] = status
            e["updated_at"] = _now()
            self.save()


def _session_brief(s):
    return {"sessionId": s.get("sessionId"), "origin": s.get("origin"), "headless": s.get("headless"),
            "path": s.get("path"), "status": s.get("status")}


def _session_choice_error(mode, sess, registry):
    """显式与自动选择共用的写前校验；返回拒绝原因字符串，合格返回 None。"""
    sid = sess.get("sessionId")
    owned = registry.is_owned(sid)
    headless = bool(sess.get("headless"))
    if mode == "acceptance":
        if not owned:
            return ("acceptance 模式拒绝外部会话 %s（origin=%s）：程序禁止自动关闭/重开用户或其它任务的窗口；"
                    "请先手动关闭该窗口，或改用 --run-mode visible（只借用不关闭）。" % (
                        sid, sess.get("origin")))
    elif mode == "background":
        if not owned:
            return ("background 模式拒绝外部会话 %s（origin=%s）：后台模式只允许本程序创建并持有的 headless 会话。" % (
                sid, sess.get("origin")))
        if not headless:
            return ("background 模式只允许 headless 隐藏会话，会话 %s 为可见会话：程序不会自动关闭可见窗口，"
                    "请改用 visible/acceptance 或先手动关闭。" % sid)
    elif mode == "visible":
        if headless:
            return ("visible 模式只允许可见会话（headless=false），会话 %s 为隐藏会话：请改用 background，"
                    "或先关闭该隐藏会话。" % sid)
    else:
        return "未知运行模式 %r" % (mode,)
    return None


def acquire_session(cli, registry, project_file, mode, prefer_sid=None, timeout_s=30):
    """按运行模式选择/创建写会话；显式与自动走同一校验 ``_session_choice_error``。

    * acceptance：仅接受本程序持有的会话（显式指定的外部/其他任务会话拒绝）；
      无存活会话时新建可见窗口并登记。拒绝时零写入、零关闭。
    * background：仅接受本程序持有且 ``headless=true`` 的会话；外部会话、可见会话均拒绝。
    * visible：仅接受可见会话（headless=false）。优先复用本程序持有的可见会话，其次借用
      外部可见会话（**会写入目标隔离工程，不登记、不关闭**）；无可见会话时新建可见窗口并登记。
    * 所有分支：先按目标工程路径匹配存活会话；显式 ``prefer_sid`` 不合格（不在存活、
      工程不符、归属/模式不匹配）直接拒绝，不调用写入/保存/关闭。
    * 记录 ``opened_this_run`` 区分「本轮新建」与「历史登记/复用」：异常清理只允许自动关闭
      本轮由本程序新建的会话，复用上轮 kept_open 等历史会话绝不因异常被自动关闭。
    """
    headless_want = (mode == "background")
    all_sessions = cli.list_sessions()
    alive = [s for s in all_sessions
             if s.get("status") == "alive" and _session_matches_project(s, project_file)]
    chosen, reused = None, False

    if prefer_sid:
        hit = next((s for s in alive if str(s.get("sessionId")) == str(prefer_sid)), None)
        if hit is None:
            raise EdaCliError("--session %s 不是目标工程的存活会话（现有存活：%s）" % (
                prefer_sid, [_session_brief(s) for s in alive]))
        err = _session_choice_error(mode, hit, registry)
        if err:
            raise EdaCliError(err)
        chosen, reused = hit, True
    elif mode == "visible":
        visible_alive = [s for s in alive if not bool(s.get("headless"))]
        owned_visible = [s for s in visible_alive if registry.is_owned(s.get("sessionId"))]
        if owned_visible:
            chosen = owned_visible[0]
        elif visible_alive:
            chosen = visible_alive[0]        # 借用外部可见会话：只写不关、不登记
        elif alive:
            # 仅存在隐藏会话（headless）：visible 不得选用也不另开第二窗口，直接拒绝
            raise EdaCliError(_session_choice_error(mode, alive[0], registry) or
                              "visible 模式只允许可见会话，目标工程仅存在隐藏会话")
        if chosen is not None:
            reused = True
    elif mode == "acceptance":
        owned = [s for s in alive if registry.is_owned(s.get("sessionId"))]
        if owned:
            chosen, reused = owned[0], True
        elif alive:
            raise EdaCliError(_session_choice_error(mode, alive[0], registry) or
                              "acceptance 模式拒绝外部存活会话")
    else:  # background
        owned = [s for s in alive if registry.is_owned(s.get("sessionId"))]
        owned_headless = [s for s in owned if bool(s.get("headless"))]
        if owned_headless:
            chosen, reused = owned_headless[0], True
        elif alive:
            bad = next((s for s in alive if not registry.is_owned(s.get("sessionId"))), alive[0])
            raise EdaCliError(_session_choice_error(mode, bad, registry) or
                              "background 模式只允许 headless 隐藏会话")

    if chosen is not None:
        sid = chosen.get("sessionId")
        err = _session_choice_error(mode, chosen, registry)
        if err:
            raise EdaCliError(err)
        owned = registry.is_owned(sid)
        st_env = _wait_for_state(cli, sid, timeout_s=min(timeout_s, 20))
        val = (st_env.get("value") or {}) if st_env.get("ok") else {}
        if not (st_env.get("ok") and val.get("ok")):
            raise EdaCliError("存活会话 %s 状态探测失败：%s" % (sid, json.dumps(st_env, ensure_ascii=False)[:300]))
        rec = {
            "phase": "write", "sessionId": sid, "origin": chosen.get("origin"),
            "headless": bool(chosen.get("headless")), "owned_by_tool": owned,
            "opened_by_us": False, "opened_this_run": False, "reused": True,
            "closed_by_us": False, "kept_open": False,
            "will_write": True,
            "ownership_note": (
                "复用本程序此前登记的会话（非本轮新建）：本轮仅复用；异常清理绝不自动关闭历史会话"
                if owned else
                "借用外部会话（用户或其它任务）：将写入目标隔离工程；不登记、不关闭"),
        }
        return sid, rec, st_env

    # 新建会话（本轮由本程序持有）
    open_env = cli.open_project(project_file, headless=headless_want)
    if not open_env.get("ok"):
        raise EdaCliError("open 工程失败（mode=%s, headless=%s）：%s" % (
            mode, headless_want, json.dumps(open_env, ensure_ascii=False)[:400]))
    sid = (open_env.get("value") or {}).get("sessionId")
    if not sid:
        raise EdaCliError("open 未返回 sessionId：%s" % json.dumps(open_env, ensure_ascii=False)[:300])
    registry.register(sid, project_file, mode, headless_want,
                      origin=(open_env.get("value") or {}).get("origin") or "cli")
    time.sleep(3.0 if not headless_want else 2.0)
    st_env = _wait_for_state(cli, sid, timeout_s=timeout_s)
    rec = {
        "phase": "write", "sessionId": sid, "origin": (open_env.get("value") or {}).get("origin") or "cli",
        "headless": headless_want, "owned_by_tool": True, "opened_by_us": True,
        "opened_this_run": True, "reused": False, "closed_by_us": False, "kept_open": False,
        "will_write": True,
        "ownership_note": "本程序本轮自行创建的会话：仅本轮新建会话允许异常清理自动关闭，成功流程按模式关闭/保留",
    }
    return sid, rec, st_env


def close_owned_session(cli, registry, sid, phase, reason):
    """仅关闭登记为本程序持有的会话；外部会话直接跳过并返回记录（绝不调用 close）。"""
    if not registry.is_owned(sid):
        return {"phase": phase, "sessionId": sid, "closed_by_us": False, "owned_by_tool": False,
                "skipped": True, "reason": "非本程序创建的会话，禁止自动关闭：" + reason}
    env = cli.close_session(sid, destroy=True)
    ok = bool(env.get("ok"))
    if ok:
        registry.set_status(sid, "closed_by_program")
    return {"phase": phase, "sessionId": sid, "closed_by_us": ok, "owned_by_tool": True,
            "destroy": True, "reason": reason, "result": env}


def open_owned_session(cli, registry, project_file, mode, phase="reopen", timeout_s=40):
    """新建由本程序持有的会话（验收/后台模式在关闭写会话后重开用）。"""
    headless = (mode == "background")
    alive_external = [s for s in cli.list_sessions()
                      if s.get("status") == "alive" and _session_matches_project(s, project_file)
                      and not registry.is_owned(s.get("sessionId"))]
    if alive_external:
        raise EdaCliError("重开会话前发现目标工程存在非本程序会话 %s；禁止自动关闭/干扰外部会话" % (
            [_session_brief(s) for s in alive_external]))
    time.sleep(1.0)
    open_env = cli.open_project(project_file, headless=headless)
    if not open_env.get("ok"):
        raise EdaCliError("重开工程失败（mode=%s, headless=%s）：%s" % (
            mode, headless, json.dumps(open_env, ensure_ascii=False)[:400]))
    sid = (open_env.get("value") or {}).get("sessionId")
    if not sid:
        raise EdaCliError("重开未返回 sessionId：%s" % json.dumps(open_env, ensure_ascii=False)[:300])
    registry.register(sid, project_file, mode, headless,
                      origin=(open_env.get("value") or {}).get("origin") or "cli")
    time.sleep(3.0 if not headless else 2.0)
    st_env = _wait_for_state(cli, sid, timeout_s=timeout_s)
    rec = {
        "phase": phase, "sessionId": sid, "origin": (open_env.get("value") or {}).get("origin") or "cli",
        "headless": headless, "owned_by_tool": True, "opened_by_us": True,
        "opened_this_run": True, "reused": False, "closed_by_us": False, "kept_open": False,
        "ownership_note": "本程序本轮自行重开并创建的会话",
    }
    return sid, st_env, open_env, rec


# ---------------------------------------------------------------------------
# 采集结果处理
# ---------------------------------------------------------------------------
def _extract_snapshot_val(env):
    if not env.get("ok"):
        return None
    return env.get("value")


def _erc_from_snap(snap):
    dv = snap.get("drcVerbose")
    db = snap.get("drcBool")
    return sc.summarize_erc(dv if isinstance(dv, list) else None, db)


def _write_snapshot_artifacts(snap, out_dir, prefix, png_name=None, bom_name=None, stage_dir=None):
    """把一次采集的原始结果写入 out_dir；返回写入文件清单。"""
    files = {}
    if snap is None:
        return files
    p = os.path.join(out_dir, "%s.net" % prefix)
    write_text(p, snap.get("netProtel") or "")
    files["netlist"] = p
    p = os.path.join(out_dir, "%s.jlceda.json" % prefix)
    write_text(p, snap.get("netJlc") or "")
    files["netlist_jlc"] = p
    erc = _erc_from_snap(snap) if "drcVerbose" in snap else sc.summarize_erc(snap.get("preSave", {}).get("drcVerbose"))
    write_json(os.path.join(out_dir, "erc_%s.json" % prefix.replace("_", "")), {
        "schema": "voltreach.sch.erc.v1", "captured_at": _now(), "summary": erc,
        "raw_verbose": snap.get("drcVerbose"), "raw_bool": snap.get("drcBool"),
    })
    write_json(os.path.join(out_dir, "persist_%s.json" % prefix.replace("_", "")), {
        "persistState": snap.get("persistState"), "consistent": snap.get("consistent"),
    })
    write_json(os.path.join(out_dir, "components_%s.json" % prefix.replace("_", "")), snap.get("components") or {})
    # BOM / PNG 从 stage 复制（JS 落盘）
    if stage_dir:
        b = os.path.join(stage_dir, "bom_presave.csv" if prefix == "netlist_presave" else "bom_after_reopen.csv")
        if os.path.isfile(b):
            dst = os.path.join(out_dir, bom_name or ("%s.csv" % prefix))
            shutil.copyfile(b, dst)
            files["bom"] = dst
        png_src = os.path.join(stage_dir, "schematic_presave.png" if prefix == "netlist_presave" else "schematic_reopen.png")
        if os.path.isfile(png_src):
            dst = os.path.join(out_dir, png_name or ("%s.png" % prefix))
            shutil.copyfile(png_src, dst)
            files["png"] = dst
    return files


def _verify_capture(jlc_view, protel_text, plan, spec):
    """对一次采集做完整判定：两种网表比较 + 属性核对 + ERC。"""
    all_pins = ["%s.%s" % (c["designator"], n) for c in plan["components"] for n in c["expected_pins"]]
    pview = sc.parse_protel2_with_pinlist(protel_text, all_pins)
    r_protel = sc.compare_view_to_plan(pview, plan)
    r_jlc = sc.compare_view_to_plan(jlc_view, plan)
    attrs = sc.check_attributes(jlc_view, plan, spec)
    return {
        "protel": r_protel,
        "jlc": r_jlc,
        "attributes": attrs,
        "netlist_ok": bool(r_protel["ok"] and r_jlc["ok"]),
    }


def _check_readback_geometry(snap, plan):
    """核对重开后器件位置/旋转/镜像/引脚坐标回读与计划一致。"""
    errs = []
    comps = snap.get("components") or {}
    for c in plan["components"]:
        des = c["designator"]
        r = comps.get(des)
        if not isinstance(r, dict) or "x" not in r:
            errs.append("未回读到器件 %s" % des)
            continue
        if (r.get("x"), r.get("y"), int(r.get("rotation") or 0), bool(r.get("mirror"))) != (c["x"], c["y"], int(c["rotation"]) % 360, bool(c["mirror"])):
            errs.append("%s 位置/旋转/镜像不符：回读 (%s,%s,rot=%s,mirror=%s) 期望 (%s,%s,rot=%s,mirror=%s)" % (
                des, r.get("x"), r.get("y"), r.get("rotation"), r.get("mirror"), c["x"], c["y"], c["rotation"], c["mirror"]))
        pins = {str(p.get("pinNumber")): p for p in (r.get("pins") or [])}
        for num, exp in c["expected_pins"].items():
            p = pins.get(num)
            if not p:
                errs.append("%s 回读缺引脚 %s" % (des, num))
                continue
            if abs(p.get("x", 1e9) - exp["x"]) > 0.011 or abs(p.get("y", 1e9) - exp["y"]) > 0.011:
                errs.append("%s.%s 回读引脚坐标 (%s,%s) 与期望 (%s,%s) 不符" % (
                    des, num, p.get("x"), p.get("y"), exp["x"], exp["y"]))
            if str(p.get("pinName")) != str(exp["name"]):
                errs.append("%s.%s 回读引脚功能名 %r 与期望 %r 不符" % (des, num, p.get("pinName"), exp["name"]))
    return {"ok": not errs, "errors": errs}


# ---------------------------------------------------------------------------
# 子命令：extract / gate / plan
# ---------------------------------------------------------------------------
def cmd_extract(args):
    if args.request:
        text = args.request
    elif args.request_file:
        text = open(args.request_file, "r", encoding="utf-8").read()
    else:
        text = sch_spec.CANONICAL_REQUEST
    spec = sch_spec.build_spec(text, vin_peak_v=args.vin_peak,
                               meta_notes=(args.note or []))
    if args.r_top is not None:
        spec["buck_design"]["passives"]["resistors"]["r_top"]["value_ohm"] = float(args.r_top)
    if args.r_top_tol is not None:
        spec["buck_design"]["passives"]["resistors"]["r_top"]["tolerance"] = float(args.r_top_tol)
    if args.r_top is not None or args.r_top_tol is not None:
        # 规格被人工改写：重新绑定显示值（Value 串与计算输入同源）
        spec["schematic"].setdefault("component_values", {})
        spec["meta"]["notes"].append("变更用例：人工修改 buck_design.passives.resistors.r_top（value_ohm/tolerance）后由 verify/sch_spec.py 重算显示值。")
        rebind_component_values(spec)
    out = args.out or os.path.join(os.getcwd(), "spec.json")
    sch_spec.write_spec(spec, out)
    print("规格已写入: %s" % out)
    return 0


def rebind_component_values(spec):
    """按计算输入重新生成 schematic.component_values 中的无源器件值串（图-算同源）。"""
    vals = sc.expected_values_from_spec(spec)
    cv = spec.setdefault("schematic", {}).setdefault("component_values", {})
    for k, v in vals.items():
        cv[k] = v
    return cv


def cmd_gate(args):
    spec = sch_spec.load_spec(args.spec)
    out_dir = os.path.abspath(args.out_dir)
    design, result, gate = analyze_spec(spec)
    emit_analysis(spec, design, result, gate, out_dir)
    print("闸门: %s | buck=%s exit=%s | write_allowed=%s" % (
        gate["decision"], gate.get("buck_status"), gate.get("buck_exit_code"), gate.get("write_allowed")))
    for r in gate.get("reasons") or []:
        print("  -", r)
    return 0 if gate.get("write_allowed") else 3


def cmd_plan(args):
    spec = sch_spec.load_spec(args.spec)
    out_dir = os.path.abspath(args.out_dir)
    design, result, gate = analyze_spec(spec)
    emit_analysis(spec, design, result, gate, out_dir)
    if not gate.get("write_allowed"):
        print("闸门 BLOCK：不生成原理图计划（零写入）。原因：")
        for r in gate.get("reasons") or []:
            print("  -", r)
        return 3
    plan = sch_plan.build_plan(spec, gate, result)
    ok, geom = sch_plan.offline_checks(plan)
    write_json(os.path.join(out_dir, "plan.json"), plan)
    write_json(os.path.join(out_dir, "geometry_report.json"), geom)
    print("离线几何/连通性检查:", "PASS" if ok else "FAIL", "| 导线段 %d | 交叉 %s" % (
        geom.get("wire_count"), geom.get("crossings")))
    for e in geom.get("errors") or []:
        print("  ERR:", e)
    for w in geom.get("warnings") or []:
        print("  WARN:", w)
    return 0 if ok else 4


# ---------------------------------------------------------------------------
# 子命令：generate
# ---------------------------------------------------------------------------
def _capture_after_write(cli, sid, cap_args, out_dir, stage_dir, basis_tag):
    """在指定会话（重开或同一会话保存后）执行结构化采集；返回 (cenv, cval)。"""
    cenv, cval = None, None
    for attempt in range(1, 4):
        cenv, _ = cli.invoke(sid, "capture_page.js", cap_args, timeout_ms=180000)
        cval = _extract_snapshot_val(cenv)
        if cenv.get("ok") and isinstance(cval, dict) and cval.get("ok"):
            break
        print("[%s] %s 采集重试 attempt=%d env_ok=%s val=%s" % (
            _now(), basis_tag, attempt, cenv.get("ok"),
            json.dumps(cval, ensure_ascii=False)[:200] if isinstance(cval, dict) else cenv.get("error")))
        time.sleep(2.5)
    write_json(os.path.join(out_dir, "eda_reopen_capture_result.json" if basis_tag == "reopen"
                            else "eda_same_session_capture_result.json"), cenv)
    if not (cenv.get("ok") and isinstance(cval, dict) and cval.get("ok")):
        raise EdaCliError("采集失败（%s）：%s" % (
            basis_tag, json.dumps(cval if cval else cenv, ensure_ascii=False)[:400]))
    return cenv, cval


def cmd_generate(args):
    spec = sch_spec.load_spec(args.spec)
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    project_file = os.path.abspath(args.project)
    if not os.path.exists(project_file):
        print("工程文件不存在: %s" % project_file)
        return 2
    run_mode = getattr(args, "run_mode", None) or "acceptance"
    if run_mode not in RUN_MODES:
        print("未知 --run-mode %r（可选：%s）" % (run_mode, "/".join(RUN_MODES)))
        return 2
    keep_open_flag = bool(getattr(args, "keep_open", False))

    # 1) 计算 + 闸门（EDA 调用之前完成；BLOCK 时下面的 EDA 代码一行都不会执行）
    design, result, gate = analyze_spec(spec)
    emit_analysis(spec, design, result, gate, out_dir)
    print("计算状态: %s (exit %s) | 闸门: %s | 运行模式: %s" % (
        result.get("status"), result.get("exit_code"), gate["decision"], run_mode))
    if not gate.get("write_allowed"):
        for r in gate.get("reasons") or []:
            print("  -", r)
        print("已在写入前拦截：未调用 EDA，零写入。拦截原因已保存到 gate.json / gate_summary.txt")
        return 3

    # 2) 计划 + 离线确定性检查
    plan = sch_plan.build_plan(spec, gate, result)
    ok, geom = sch_plan.offline_checks(plan)
    write_json(os.path.join(out_dir, "plan.json"), plan)
    write_json(os.path.join(out_dir, "geometry_report.json"), geom)
    if not ok:
        print("离线几何检查失败，拒绝写入 EDA：")
        for e in geom.get("errors") or []:
            print("  ERR:", e)
        return 4

    # 3) 暂存目录（ASCII）——JS 只往这里写 PNG/BOM
    stage_root = os.path.join(os.path.abspath(args.stage_dir or os.path.join(REPO, ".tmp", "v03_stage")), uuid.uuid4().hex)
    pre_stage = os.path.join(stage_root, "pre")
    post_stage = os.path.join(stage_root, "post")
    for d in (pre_stage, post_stage):
        if os.path.exists(d):
            print("暂存目录已存在，请选择新的 --stage-dir")
            return 2
        os.makedirs(d, exist_ok=False)
    if not pre_stage.isascii():
        print("stage-dir 需为 ASCII 路径（EDA 落盘暂存）: %s" % stage_root)
        return 2

    run_log = {"started_at": _now(), "project_file": project_file, "out_dir": out_dir,
               "stage_root": stage_root, "run_mode": run_mode, "verification_basis": None,
               "sessions": [], "steps": []}

    def step(name, info=None, ok=None):
        run_log["steps"].append({"at": _now(), "step": name, "ok": ok, "info": info})
        print("[%s] %s%s" % (_now(), name, "" if info is None else " — " + str(info)[:220]))

    try:
        cli = EdaCli(args.cli)
    except EdaCliError as e:
        print("EDA CLI 不可用：%s" % e)
        write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return 5

    doc = cli.doctor()
    dv = (doc.get("value") or {}) if doc.get("ok") else {}
    run_log["eda"] = {"exe": cli.exe, "doctor": doc, "mode": cli.mode()}
    step("doctor", "connected=%s bridgeVersion=%s versionMatch=%s" % (
        dv.get("connected"), dv.get("bridgeVersion"), dv.get("versionMatch")))
    if not (doc.get("ok") and dv.get("connected")):
        print("EDA 未连接（doctor 未通过），记录原因并停止：%s" % json.dumps(doc, ensure_ascii=False)[:300])
        write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return 5

    project_before = tree_manifest(os.path.dirname(project_file))
    write_json(os.path.join(out_dir, "project_manifest_before.json"), project_before)

    registry = SessionRegistry(getattr(args, "registry", None))
    run_log["session_registry"] = registry.path
    sid = None                 # 当前持有（可能需在异常时清理）的本程序会话
    current_owned = False
    write_sess = None
    try:
        # 4) 按运行模式获取/复用会话并核对工程身份
        sid, write_sess, st_env = acquire_session(cli, registry, project_file, run_mode,
                                                  prefer_sid=getattr(args, "session", None))
        # 仅「本轮新建」的会话允许异常清理自动关闭；复用的历史登记/展示窗口不自动关闭
        current_owned = bool(write_sess.get("opened_this_run")) and bool(write_sess.get("owned_by_tool"))
        run_log["sessions"].append(write_sess)
        st = (st_env.get("value") or {}) if st_env.get("ok") else {}
        step("session", "mode=%s session=%s origin=%s headless=%s owned=%s reused=%s note=%s" % (
            run_mode, sid, write_sess.get("origin"), write_sess.get("headless"),
            write_sess.get("owned_by_tool"), write_sess.get("reused"), write_sess.get("ownership_note")))
        if not st.get("ok"):
            raise EdaCliError("工程状态探测失败：%s" % json.dumps(st_env, ensure_ascii=False)[:300])
        project_id = st["project"]["uuid"]
        pages = st.get("pages") or []
        page_name = args.page or (pages[0]["name"] if pages else None)
        if not page_name or not any(p["name"] == page_name for p in pages):
            raise EdaCliError("未找到目标图页 %r（现有：%s）" % (args.page, [p["name"] for p in pages]))
        schematic_name = args.schematic or "Schematic1"
        run_log["target"] = {"projectId": project_id, "schematicName": schematic_name, "pageName": page_name,
                             "editorVersion": st.get("editorVersion")}
        step("project", "uuid=%s page=%s editor=%s" % (project_id, page_name, st.get("editorVersion")))
        # 写入前再次核对工程身份（工程 UUID 与 target 一致；write_page.js 内部亦核对）
        if not project_id:
            raise EdaCliError("工程身份核对失败：缺少工程 UUID")
        write_sess["projectId_verified"] = project_id

        # 5) 写前保护：acceptance/background 会关闭写会话并重开；仅允许本轮新建会话，
        #    复用历史登记（尤其上轮 kept_open 展示窗口）前直接拒绝，零写入/零关闭。
        if run_mode != "visible" and not write_sess.get("opened_this_run"):
            raise EdaCliError(
                "写前校验：%s 模式需要由本程序本轮新建并关闭/重开的会话，但会话 %s 非本轮新建"
                "（历史登记/复用）。程序不会自动销毁历史或展示窗口；请手动关闭该窗口后重试，"
                "或改用 --run-mode visible（只借用不关闭）。" % (run_mode, sid))

        # 写入 + 保存前采集 + 保存（同一会话；凭官方一致性/落盘等待保证可靠）
        write_args = {
            "projectId": project_id, "schematicName": schematic_name, "pageName": page_name,
            "libraryUuid": plan["library_uuid"], "stageDir": pre_stage.replace("\\", "/") + "/",
            "components": plan["components"], "wires": plan["wires"], "wireTrails": plan["wire_trails"],
            "noConnects": plan["no_connects"], "netLabels": plan["net_labels"], "texts": plan["texts"],
        }
        wenv, wcode = cli.invoke(sid, "write_page.js", write_args, timeout_ms=240000)
        write_json(os.path.join(out_dir, "eda_write_result.json"), wenv)
        wval = _extract_snapshot_val(wenv)
        if not wenv.get("ok") or not isinstance(wval, dict):
            raise EdaCliError("写入调用失败（信封）：%s" % json.dumps(wenv, ensure_ascii=False)[:400])
        if not wval.get("ok"):
            step("write", "FAILED stage=%s errors=%s" % (wval.get("stage"), wval.get("errors")), ok=False)
            write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
            return 6
        step("write", "placed=%d trails=%d wires=%d labels=%d texts=%d nc=%d save=%s" % (
            len(wval.get("placed") or []), len(wval.get("trailsRealized") or []),
            len(wval.get("wiresRealized") or []),
            len(wval.get("netLabels") or []), len(wval.get("texts") or []),
            len(wval.get("noConnects") or []), (wval.get("save") or {}).get("ok")), ok=True)
        pre = wval["preSave"]
        _write_snapshot_artifacts(pre, out_dir, "netlist_presave", png_name="schematic_presave.png",
                                  bom_name="bom_presave.csv", stage_dir=pre_stage)
        write_json(os.path.join(out_dir, "eda_geometry_realized.json"), {
            "placed": wval.get("placed"), "pinGeometry": wval.get("pinGeometry"),
            "trailsRealized": wval.get("trailsRealized"), "wiresRealized": wval.get("wiresRealized"),
            "netLabels": wval.get("netLabels"),
            "texts": wval.get("texts"), "noConnects": wval.get("noConnects")})

        cap_args = {"projectId": project_id, "schematicName": schematic_name, "pageName": page_name,
                    "stageDir": post_stage.replace("\\", "/") + "/", "tag": "reopen", "wantPng": True,
                    "designators": [c["designator"] for c in plan["components"]]}
        if run_mode == "visible":
            # 可见交互模式：保持同一会话/窗口，不关闭不重开；凭 save 后 waitForAllDocsConsistent +
            # waitForPersistReady（capture_page.js 内部执行）读取并核对。
            verification_basis = "same_session_after_save"
            cenv, cval = _capture_after_write(cli, sid, cap_args, out_dir, post_stage, "same_session")
            _write_snapshot_artifacts(cval, out_dir, "netlist_after_reopen", png_name="schematic_full.png",
                                      bom_name="bom_after_reopen.csv", stage_dir=post_stage)
            write_sess["kept_open"] = True
            write_sess["kept_open_at"] = _now()
            registry.set_status(sid, "kept_open")
            step("same_session_capture", "session=%s 保持打开；保存后同会话采集 netlist=%d bytes bom=%s png=%s" % (
                sid, len(cval.get("netProtel") or ""), (cval.get("bom") or {}).get("saved"),
                (cval.get("png") or {}).get("saved")), ok=True)
            sid = None          # 保持打开，不纳入异常清理
            current_owned = False
        else:
            # 验收 / 后台模式：完成保存后关闭本程序持有的写会话 -> 重开新会话 -> 采集复验（不降标准）
            verification_basis = "reopen"
            if not registry.is_owned(sid) or not write_sess.get("opened_this_run"):
                raise EdaCliError("内部错误：%s 模式下的写会话 %s 不是本轮新建的本程序会话，拒绝关闭" % (run_mode, sid))
            close_rec = close_owned_session(cli, registry, sid, "write", "保存完成后按%s模式轮换会话" % run_mode)
            write_sess["closed_by_us"] = close_rec.get("closed_by_us")
            write_sess["close_result"] = close_rec
            run_log["sessions"].append({**close_rec, "phase": "close_write", "close_phase": close_rec.get("phase")})
            step("close_session", "session=%s closed_by_us=%s (owned) mode=%s" % (
                sid, close_rec.get("closed_by_us"), run_mode))
            sid = None
            current_owned = False
            new_sid, st2_env, open_env, reopen_rec = open_owned_session(
                cli, registry, project_file, run_mode, phase="reopen")
            sid = new_sid
            current_owned = True
            run_log["sessions"].append(reopen_rec)
            st2 = (st2_env.get("value") or {}) if st2_env.get("ok") else {}
            if not (st2.get("ok") and st2.get("project", {}).get("uuid") == project_id):
                raise EdaCliError("重开后工程状态异常：%s" % json.dumps(st2_env, ensure_ascii=False)[:300])
            step("reopen", "session=%s headless=%s project=%s pages=%s" % (
                sid, reopen_rec.get("headless"), project_id, [p["name"] for p in st2.get("pages") or []]), ok=True)
            cenv, cval = _capture_after_write(cli, sid, cap_args, out_dir, post_stage, "reopen")
            _write_snapshot_artifacts(cval, out_dir, "netlist_after_reopen", png_name="schematic_full.png",
                                      bom_name="bom_after_reopen.csv", stage_dir=post_stage)
            keep_this = keep_open_flag or (run_mode == "visible")
            if keep_this:
                reopen_rec["kept_open"] = True
                reopen_rec["kept_open_at"] = _now()
                registry.set_status(sid, "kept_open")
                step("reopen_capture", "session=%s 保持打开（--keep-open）；netlist=%d bytes bom=%s png=%s" % (
                    sid, len(cval.get("netProtel") or ""), (cval.get("bom") or {}).get("saved"),
                    (cval.get("png") or {}).get("saved")), ok=True)
                sid = None
                current_owned = False
            else:
                close_rec2 = close_owned_session(cli, registry, sid, "reopen", "复验采集完成，关闭本程序重开的会话")
                reopen_rec["closed_by_us"] = close_rec2.get("closed_by_us")
                reopen_rec["close_result"] = close_rec2
                run_log["sessions"].append({**close_rec2, "phase": "close_reopen", "close_phase": close_rec2.get("phase")})
                step("reopen_capture", "netlist=%d bytes bom=%s png=%s | session closed_by_us=%s" % (
                    len(cval.get("netProtel") or ""), (cval.get("bom") or {}).get("saved"),
                    (cval.get("png") or {}).get("saved"), close_rec2.get("closed_by_us")), ok=True)
                sid = None
                current_owned = False

        # 6) 判定（完整比较/属性/ERC 标准不变）
        pre_jlc = sc.parse_jlc(pre.get("netJlc") or "{}")
        pre_protel_text = pre.get("netProtel") or ""
        post_jlc = sc.parse_jlc(cval.get("netJlc") or "{}")
        post_protel_text = cval.get("netProtel") or ""
        all_pins = ["%s.%s" % (c["designator"], n) for c in plan["components"] for n in c["expected_pins"]]
        pre_protel_view = sc.parse_protel2_with_pinlist(pre_protel_text, all_pins)
        post_protel_view = sc.parse_protel2_with_pinlist(post_protel_text, all_pins)

        pre_check = _verify_capture(pre_jlc, pre_protel_text, plan, spec)
        post_check = _verify_capture(post_jlc, post_protel_text, plan, spec)
        consistency = {
            "pre_vs_post_jlc": sc.compare_views(pre_jlc, post_jlc),
            "pre_vs_post_protel": sc.compare_views(pre_protel_view, post_protel_view),
        }
        pre_erc = _erc_from_snap(pre)
        post_erc = _erc_from_snap(cval)
        pre_geom = _check_readback_geometry(pre, plan)
        post_geom = _check_readback_geometry({"components": cval.get("components")}, plan)

        overall_checks = {
            "gate_write_allowed": bool(gate.get("write_allowed")),
            "plan_offline_ok": bool(ok),
            "eda_write_ok": bool(wval.get("ok")),
            "save_ok": bool((wval.get("save") or {}).get("ok")),
            "presave_netlist_ok": pre_check["netlist_ok"],
            "post_verify_netlist_ok": post_check["netlist_ok"],
            "presave_attributes_ok": pre_check["attributes"]["ok"],
            "post_verify_attributes_ok": post_check["attributes"]["ok"],
            "presave_vs_post_ok": bool(consistency["pre_vs_post_jlc"]["ok"]
                                       and consistency["pre_vs_post_protel"]["ok"]),
            "presave_geometry_ok": pre_geom["ok"],
            "post_verify_geometry_ok": post_geom["ok"],
            "erc_executed": bool(post_erc["executed"] and pre_erc["executed"]),
            "erc_no_error": post_erc["error_count"] == 0,
        }
        overall_ok = all(overall_checks.values())
        post_phase = "after_reopen" if verification_basis == "reopen" else "after_save_same_session"
        report = {
            "schema": SCHEMA_REPORT,
            "generated_at": _now(),
            "topology": plan.get("topology"),
            "engine": {"name": buck.ENGINE_NAME, "version": buck.ENGINE_VERSION, "path": "verify/buck.py"},
            "eda": run_log.get("eda"),
            "target": run_log.get("target"),
            "run_mode": run_mode,
            "verification_basis": verification_basis,
            "post_verify_phase": post_phase,
            "session_management": {
                "run_mode": run_mode,
                "headless": bool(write_sess.get("headless")) if write_sess else False,
                "acceptance_reopen": verification_basis == "reopen",
                "registry": registry.path,
                "sessions": run_log["sessions"],
                "ownership_policy": "仅登记为本工具创建/持有的会话允许自动关闭；用户手动打开或其它任务创建的会话只借用、绝不自动关闭。",
                "same_session_waits": "同一会话内写后使用 sch_SourceDocument.waitForPersistReady 与 sch_Document.waitForAllDocsConsistent；保存后再等待后读取。",
            },
            "gate": gate,
            "plan_offline": geom,
            "presave": {
                "netlist_protel": pre_check["protel"],
                "netlist_jlc": pre_check["jlc"],
                "attributes": pre_check["attributes"],
                "geometry_readback": pre_geom,
                "erc": pre_erc,
                "bom": pre.get("bom"), "png": pre.get("png"),
                "save": wval.get("save"), "afterSave": wval.get("afterSave"),
            },
            "after_reopen": {
                "capture_basis": verification_basis,
                "netlist_protel": post_check["protel"],
                "netlist_jlc": post_check["jlc"],
                "attributes": post_check["attributes"],
                "geometry_readback": post_geom,
                "erc": post_erc,
                "bom": cval.get("bom"), "png": cval.get("png"),
                "editorVersion": cval.get("editorVersion"),
                "components_readback": cval.get("components"),
            },
            "consistency": consistency,
            "overall": {"ok": overall_ok, "checks": overall_checks},
            "notes": [
                ("以重开后采集的网表为准；保存前快照仅作一致性对照。" if verification_basis == "reopen"
                 else "本次为 visible 可见交互模式：保存后在同一会话内经官方一致性与落盘等待接口读取并核对（未关闭重开）；最终验收请用默认 acceptance 模式执行保存-关闭-重开复验。"),
                "连通性比较按位号.脚号归组，不依赖网络名；无极性两端器件允许同器件两端互换。",
                "所有无源器件为数学输入，属性保留「参数待选型」，本原理图为草稿，不构成可生产 BOM。",
                "ERC 原始条目见 erc_afterreopen.json；告警逐项列出，不隐藏。",
            ],
        }
        post_manifest = tree_manifest(os.path.dirname(project_file))
        write_json(os.path.join(out_dir, "project_manifest_after.json"), post_manifest)
        report["project_files_changed"] = {
            "files_added": sorted(set(post_manifest) - set(project_before)),
            "files_removed": sorted(set(project_before) - set(post_manifest)),
            "files_modified": sorted(k for k in set(post_manifest) & set(project_before)
                                     if post_manifest[k]["sha256"] != project_before[k]["sha256"]),
        }
        write_json(os.path.join(out_dir, "verify_report.json"), report)
        write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        _write_verification_summary(out_dir, report)
        print("\n=== 生成与自检结果 ===")
        for k, v in overall_checks.items():
            print("  %-30s %s" % (k, "OK" if v else "FAIL"))
        print("复验依据: %s | ERC: %d 条（error=%d, warn=%d）" % (
            verification_basis, post_erc["count"], post_erc["error_count"], post_erc["warn_count"]))
        print("会话归属: 写会话 owned=%s reused=%s；最终窗口保持打开=%s" % (
            write_sess.get("owned_by_tool"), write_sess.get("reused"),
            any(s.get("kept_open") for s in run_log["sessions"])))
        print("总体:", "PASS" if overall_ok else "FAIL")
        return 0 if overall_ok else 7
    except EdaCliError as e:
        print("EDA 流程错误：%s" % e)
        run_log["error"] = str(e)
        if sid and registry.is_owned(sid) and current_owned:
            try:
                rec = close_owned_session(cli, registry, sid, "error_cleanup", "异常退出，仅清理本程序持有的会话")
                run_log["sessions"].append({**rec, "phase": "error_cleanup", "close_phase": rec.get("phase")})
            except Exception:
                pass
        elif sid:
            run_log["sessions"].append({"phase": "error_cleanup", "sessionId": sid, "closed_by_us": False,
                                        "opened_this_run": False,
                                        "reason": "非本轮新建或外部/借用会话，异常时也不自动关闭"})
        write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return 8
    except Exception as e:  # 保留原始失败信息，不伪装通过
        import traceback
        traceback.print_exc()
        run_log["error"] = "%s: %s" % (type(e).__name__, e)
        if sid and registry.is_owned(sid) and current_owned:
            try:
                rec = close_owned_session(cli, registry, sid, "error_cleanup", "异常退出，仅清理本轮新建的本程序会话")
                run_log["sessions"].append({**rec, "phase": "error_cleanup", "close_phase": rec.get("phase")})
            except Exception:
                pass
        elif sid:
            run_log["sessions"].append({"phase": "error_cleanup", "sessionId": sid, "closed_by_us": False,
                                        "opened_this_run": False,
                                        "reason": "非本轮新建或外部/借用会话，异常时也不自动关闭"})
        write_json(os.path.join(out_dir, "run_manifest.json"), run_log)
        return 9


def _write_verification_summary(out_dir, report):
    lines = []
    basis = report.get("verification_basis") or "reopen"
    post_label = "after_reopen" if basis == "reopen" else "after_save_same_session"
    lines.append("VoltReach V0.3 原理图生成自检摘要（%s）" % report.get("generated_at"))
    lines.append("拓扑: %s | 引擎: %s %s" % (report.get("topology"), report.get("engine", {}).get("name"),
                                             report.get("engine", {}).get("version")))
    tgt = report.get("target") or {}
    lines.append("工程: %s | 图页: %s | 编辑器: %s" % (tgt.get("projectId"), tgt.get("pageName"), tgt.get("editorVersion")))
    lines.append("运行模式: %s | 复验依据: %s" % (report.get("run_mode"), basis))
    sm = report.get("session_management") or {}
    for s in sm.get("sessions") or []:
        if s.get("phase") in ("close_write", "close_reopen", "error_cleanup"):
            lines.append("  关闭[%s] %s closed_by_us=%s result_ok=%s" % (
                s.get("phase"), s.get("sessionId"), s.get("closed_by_us"),
                (s.get("result") or {}).get("ok") if isinstance(s.get("result"), dict) else None))
            continue
        if s.get("sessionId"):
            lines.append("  会话[%s] %s origin=%s headless=%s owned=%s opened_by_us=%s opened_this_run=%s reused=%s closed_by_us=%s kept_open=%s" % (
                s.get("phase"), s.get("sessionId"), s.get("origin"), s.get("headless"), s.get("owned_by_tool"),
                s.get("opened_by_us"), s.get("opened_this_run"), s.get("reused"), s.get("closed_by_us"),
                bool(s.get("kept_open"))))
    g = report.get("gate") or {}
    lines.append("计算闸门: %s | buck=%s exit=%s | write_allowed=%s | draft=%s" % (
        g.get("decision"), g.get("buck_status"), g.get("buck_exit_code"), g.get("write_allowed"), g.get("draft_required")))
    for phase, label in (("presave", "presave"), ("after_reopen", post_label)):
        ph = report.get(phase) or {}
        lines.append("")
        lines.append("[%s]" % label)
        for fmt in ("netlist_protel", "netlist_jlc"):
            r = ph.get(fmt) or {}
            lines.append("  %-14s %s | 实际网络分组: %s" % (fmt, "PASS" if r.get("ok") else "FAIL",
                                                         r.get("actual_groups")))
            for d in r.get("diagnostics") or []:
                lines.append("      - " + d)
        at = ph.get("attributes") or {}
        lines.append("  attributes     %s" % ("PASS" if at.get("ok") else "FAIL"))
        for e in at.get("errors") or []:
            lines.append("      - " + e)
        gr = ph.get("geometry_readback") or {}
        lines.append("  geometry       %s" % ("PASS" if gr.get("ok") else "FAIL"))
        for e in gr.get("errors") or []:
            lines.append("      - " + e)
        erc = ph.get("erc") or {}
        lines.append("  ERC            executed=%s count=%d error=%d warn=%d by_rule=%s" % (
            erc.get("executed"), erc.get("count", 0), erc.get("error_count", 0), erc.get("warn_count", 0), erc.get("by_rule")))
        for e in erc.get("entries") or []:
            lines.append("      - " + json.dumps(e, ensure_ascii=False))
    c = report.get("consistency") or {}
    lines.append("")
    lines.append("[consistency]")
    for k, v in c.items():
        lines.append("  %s: %s" % (k, "PASS" if v.get("ok") else "FAIL"))
        for d in v.get("diagnostics") or []:
            lines.append("      - " + d)
    ov = report.get("overall") or {}
    lines.append("")
    lines.append("[overall] %s" % ("PASS" if ov.get("ok") else "FAIL"))
    for k, v in (ov.get("checks") or {}).items():
        lines.append("  %-30s %s" % (k, "OK" if v else "FAIL"))
    ch = report.get("project_files_changed") or {}
    if ch:
        lines.append("")
        lines.append("[project files] added=%d removed=%d modified=%d" % (
            len(ch.get("files_added") or []), len(ch.get("files_removed") or []), len(ch.get("files_modified") or [])))
    write_text(os.path.join(out_dir, "verification_summary.txt"), "\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# 子命令：verify / counterexamples
# ---------------------------------------------------------------------------
def cmd_verify(args):
    plan = json.load(open(args.plan, "r", encoding="utf-8"))
    protel = open(args.protel, "r", encoding="utf-8").read()
    all_pins = ["%s.%s" % (c["designator"], n) for c in plan["components"] for n in c["expected_pins"]]
    pv = sc.parse_protel2_with_pinlist(protel, all_pins)
    rp = sc.compare_view_to_plan(pv, plan)
    print("Protel2:", "PASS" if rp["ok"] else "FAIL")
    for d in rp["diagnostics"]:
        print("  -", d)
    rc = 0 if rp["ok"] else 1
    if args.jlc:
        jv = sc.parse_jlc(open(args.jlc, "r", encoding="utf-8").read())
        rj = sc.compare_view_to_plan(jv, plan)
        print("JLCEDA:", "PASS" if rj["ok"] else "FAIL")
        for d in rj["diagnostics"]:
            print("  -", d)
        rc = rc or (0 if rj["ok"] else 1)
    return rc


def cmd_counterexamples(args):
    plan = json.load(open(args.plan, "r", encoding="utf-8"))
    protel = open(args.protel, "r", encoding="utf-8").read()
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    all_pins = ["%s.%s" % (c["designator"], n) for c in plan["components"] for n in c["expected_pins"]]
    baseline = sc.parse_protel2_with_pinlist(protel, all_pins)
    rb = sc.compare_view_to_plan(baseline, plan)
    cases = [
        {"id": "ce_swap_fb_sw", "op": "swap_pins", "kw": {"pin_a": "U1.4", "pin_b": "U1.2"},
         "expect_ok": False, "expect_keywords": ["U1.4", "U1.2", "FB", "SW"]},
        {"id": "ce_open_c2_one_end", "op": "open_pin", "kw": {"pin": "C2.2"},
         "expect_ok": False, "expect_keywords": ["C2.2", "SW"]},
        {"id": "ce_merge_vin_vout", "op": "merge_nets", "kw": {"net_a": "VIN", "net_b": "VOUT"},
         "expect_ok": False, "expect_keywords": ["VIN", "VOUT"]},
        {"id": "pos_rename_net_only", "op": "rename_net", "kw": {"old": "VIN", "new": "VIN_12V_RENAMED"},
         "expect_ok": True, "expect_keywords": []},
    ]
    results = []
    all_ok = bool(rb["ok"])
    for c in cases:
        mutated = sc.mutate_protel2_text(protel, c["op"], **c["kw"])
        path = os.path.join(out_dir, c["id"] + ".net")
        write_text(path, mutated)
        view = sc.parse_protel2_with_pinlist(mutated, all_pins)
        rep = sc.compare_view_to_plan(view, plan)
        diag_text = " | ".join(rep["diagnostics"])
        kw_ok = all(k in diag_text for k in c["expect_keywords"])
        ok = (rep["ok"] == c["expect_ok"]) and (kw_ok if not c["expect_ok"] else True)
        results.append({"id": c["id"], "op": c["op"], "kw": c["kw"], "file": path,
                        "expect_ok": c["expect_ok"], "actual_ok": rep["ok"], "ok": ok,
                        "keywords_ok": kw_ok, "diagnostics": rep["diagnostics"],
                        "actual_groups": rep.get("actual_groups"), "actual_open_pins": rep.get("actual_open_pins")})
        all_ok = all_ok and ok
        print("%-24s expect=%s actual=%s -> %s" % (c["id"], c["expect_ok"], rep["ok"], "OK" if ok else "FAIL"))
        for d in rep["diagnostics"][:4]:
            print("     -", d)
    out = {"schema": SCHEMA_COUNTEREXAMPLES, "generated_at": _now(), "plan": os.path.abspath(args.plan),
           "source_netlist": os.path.abspath(args.protel), "baseline_ok": rb["ok"],
           "note": "所有反例只在临时网表副本（本目录 *.net）上修改；原始工程、原始网表未改动。",
           "ok": all_ok, "cases": results}
    write_json(os.path.join(out_dir, "counterexamples.json"), out)
    print("反例自检:", "PASS" if all_ok else "FAIL")
    return 0 if all_ok else 1


def cmd_manifest(args):
    man = tree_manifest(args.dir)
    write_json(args.out, {"root": os.path.abspath(args.dir), "generated_at": _now(), "files": man})
    print("已写清单 %s（%d 个文件）" % (args.out, len(man)))
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser():
    p = argparse.ArgumentParser(description="VoltReach V0.3 TPS54302 原理图自动生成（结构化驱动）")
    sub = p.add_subparsers(dest="cmd", required=True)

    pe = sub.add_parser("extract", help="从请求文本提取规格（默认开工单首条请求）")
    pe.add_argument("--request", default=None)
    pe.add_argument("--request-file", default=None)
    pe.add_argument("--vin-peak", type=float, default=None, help="显式输入节点峰值 V（如 31 V 拒绝用例）")
    pe.add_argument("--r-top", type=float, default=None, help="变更用例：反馈上臂阻值 Ω")
    pe.add_argument("--r-top-tol", type=float, default=None, help="变更用例：反馈上臂公差（0.001 = ±0.1%%）")
    pe.add_argument("--note", action="append", default=[])
    pe.add_argument("--out", default=None)
    pe.set_defaults(func=cmd_extract)

    pg = sub.add_parser("gate", help="只做计算与闸门（不调用 EDA）；BLOCK 退出 3")
    pg.add_argument("--spec", required=True)
    pg.add_argument("--out-dir", required=True)
    pg.set_defaults(func=cmd_gate)

    pp = sub.add_parser("plan", help="计算闸门 + 计划 + 离线几何检查（不调用 EDA）")
    pp.add_argument("--spec", required=True)
    pp.add_argument("--out-dir", required=True)
    pp.set_defaults(func=cmd_plan)

    pgen = sub.add_parser("generate", help="完整流程：闸门→计划→EDA 写入→保存→重开→核对")
    pgen.add_argument("--spec", required=True)
    pgen.add_argument("--project", required=True, help="新建隔离工程的 .eprj3 文件路径")
    pgen.add_argument("--out-dir", required=True)
    pgen.add_argument("--stage-dir", default=None, help="EDA 落盘暂存目录（ASCII）")
    pgen.add_argument("--page", default=None)
    pgen.add_argument("--schematic", default=None)
    pgen.add_argument("--session", default=None, help="已打开的该工程 CLI 会话 id（可选；外部会话只借用不关闭）")
    pgen.add_argument("--run-mode", choices=list(RUN_MODES), default="acceptance",
                      help="运行模式：acceptance=保存后关闭重开复验（默认，最终验收用）；"
                           "visible=可见窗口同一会话连续完成并保持打开（开发调试/用户查看）；"
                           "background=官方 CLI headless 隐藏窗口运行并在重开后复验")
    pgen.add_argument("--keep-open", action="store_true",
                      help="acceptance/background 成功后保持重开的工程窗口打开供查看（visible 模式默认保持打开）")
    pgen.add_argument("--registry", default=None,
                      help="会话归属登记文件（默认 .tmp/v03_session_registry.json，可用 VOLTREACH_SESSION_REGISTRY 覆盖）")
    pgen.add_argument("--cli", default=None)
    pgen.set_defaults(func=cmd_generate)

    pv = sub.add_parser("verify", help="离线比较网表与计划")
    pv.add_argument("--plan", required=True)
    pv.add_argument("--protel", required=True)
    pv.add_argument("--jlc", default=None)
    pv.set_defaults(func=cmd_verify)

    pc = sub.add_parser("counterexamples", help="在临时网表副本上生成反例并核对比较器定位能力")
    pc.add_argument("--plan", required=True)
    pc.add_argument("--protel", required=True)
    pc.add_argument("--out-dir", required=True)
    pc.set_defaults(func=cmd_counterexamples)

    pm = sub.add_parser("manifest", help="输出目录清单（大小/sha256）")
    pm.add_argument("--dir", required=True)
    pm.add_argument("--out", required=True)
    pm.set_defaults(func=cmd_manifest)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
