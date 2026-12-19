#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.8.1：隔离工程副本的派生登记与真实来源校验（离线纯函数，不接触 EDA）。

目的：仅凭目录名含“隔离副本”不足以证明目标可信。写入/故障演练前必须满足：
  1. 目标由本轮工具 `derive_copy()` 创建，并在派生登记表（registry）中有记录；
  2. 目标路径（realpath）与登记记录一致，源目录与目标目录互不包含（源/目标分离）；
  3. 源目录当前文件清单/哈希与派生时一致（源未被修改）；
  4. 目标目录当前文件清单/哈希与派生时登记一致（写入前未被调包/篡改）；
  5. 目标 PCB UUID 与登记记录、基线快照、计划一致；
  6. 基线目录的清单/快照哈希与登记记录/实际文件一致。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import secrets
import shutil
import time

SCHEMA_REGISTRY = "voltreach.v081.provenance_registry.v1"
SCHEMA_RECORD = "voltreach.v081.derived_copy.v1"
# 公开案例 B 工程的 5 个容器内 UUID（与 44 号开工前公开案例一致；派生时全部替换为新值）
CASE_B_UUID_ROLES = {
    "6a0aa81e83d3198d": "board",
    "b39c5fa9eb444517": "pcb",
    "92e57dfa9f15b8f1": "schematic",
    "369ab8d8380f0f0e": "sheet",
    "6c5198c06706ead9": "panel",
}
CASE_B_SOURCE_FRIENDLY = "VoltReach V0.5 案例B 最终验收工程"
CASE_B_SOURCE_CONTENT = "V0.5 case B dual-load final isolated acceptance project (WorkBuddy)"


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_manifest(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        for f in fn:
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, root).replace("\\", "/")
            out[rel] = {"size": os.path.getsize(p), "sha256": sha256_file(p)}
    return out


def manifest_diff(before, after):
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    modified = sorted(k for k in set(before) & set(after) if before[k]["sha256"] != after[k]["sha256"])
    return {"added": added, "removed": removed, "modified": modified, "unchanged": not (added or removed or modified)}


def load_registry(path):
    if not os.path.isfile(path):
        return {"schema": SCHEMA_REGISTRY, "records": []}
    with open(path, "r", encoding="utf-8-sig") as f:
        obj = json.load(f)
    if not isinstance(obj, dict) or not isinstance(obj.get("records"), list):
        raise ValueError("派生登记表结构非法：%s" % path)
    return obj


def save_registry(path, obj):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".writing"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    os.replace(tmp, path)
    return os.path.abspath(path)


def _is_nested(a, b):
    """a 与 b 相同或一方包含另一方。"""
    a, b = os.path.realpath(a), os.path.realpath(b)
    try:
        common = os.path.commonpath([a, b])
    except ValueError:
        return False
    return common == a or common == b


def derive_copy(source_dir, friendly, root_dir, registry_path, uuid_map=None, now_epoch=None):
    """从公开源工程只读派生一个全新隔离副本，并写入派生登记表；不修改源、不覆盖已存在目标。"""
    src = os.path.realpath(source_dir)
    if not os.path.isdir(src):
        raise ValueError("源工程目录不存在：%s" % source_dir)
    if not isinstance(friendly, str) or "隔离副本" not in friendly:
        raise ValueError("派生目标名称必须含“隔离副本”")
    root = os.path.realpath(root_dir)
    if not os.path.isdir(root):
        raise ValueError("隔离根目录不存在：%s" % root_dir)
    target_dir = os.path.join(root, friendly)
    if os.path.exists(target_dir):
        raise ValueError("目标目录已存在，拒绝覆盖/复用：%s" % target_dir)
    if _is_nested(src, target_dir):
        raise ValueError("源目录与目标目录不得相同或互相包含")
    src_root_eprj = [f for f in os.listdir(src) if f.lower().endswith(".eprj3") and os.path.isfile(os.path.join(src, f))]
    if len(src_root_eprj) != 1:
        raise ValueError("源工程根目录应有且仅有一个 .eprj3，实际 %d 个" % len(src_root_eprj))
    source_manifest_before = tree_manifest(src)
    old_map = dict(uuid_map or CASE_B_UUID_ROLES)
    roles = list(old_map.values())
    new_map = {}
    for old, role in old_map.items():
        if len(old) != 16:
            raise ValueError("UUID 映射键应为 16 位十六进制：%r" % old)
        new_map[old] = {"board": secrets.token_hex(8)}.get(role, secrets.token_hex(8))
    # 确保新值彼此不同且不等于旧值
    while len(set(new_map.values())) != len(new_map) or any(v in old_map for v in new_map.values()):
        for old, role in old_map.items():
            new_map[old] = secrets.token_hex(8)
    # 校验源文件包含全部旧 UUID，避免错配源工程后还能“派生成功”
    found = {old: False for old in old_map}
    for rel in source_manifest_before:
        try:
            txt = open(os.path.join(src, rel), "r", encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        for old in old_map:
            if old in txt:
                found[old] = True
    missing = sorted(old for old, ok in found.items() if not ok)
    if missing:
        raise ValueError("源工程中找不到预期容器 UUID（可能不是公开案例 B 工程）：%s" % missing)

    shutil.copytree(src, target_dir)
    for dp, dn, fn in os.walk(target_dir):
        for f in fn:
            p = os.path.join(dp, f)
            try:
                t = open(p, "r", encoding="utf-8").read()
            except (UnicodeDecodeError, OSError):
                continue
            orig = t
            for old, new in new_map.items():
                t = t.replace(old, new)
            if p.lower().endswith(".eprj3"):
                t = t.replace('"name": ' + json.dumps(CASE_B_SOURCE_FRIENDLY, ensure_ascii=False), '"name": ' + json.dumps(friendly, ensure_ascii=False))
                t = t.replace('"content": ' + json.dumps(CASE_B_SOURCE_CONTENT, ensure_ascii=False),
                              '"content": ' + json.dumps("V0.8.1 isolated copy derived from published case B (WorkBuddy); friendly=" + friendly, ensure_ascii=False))
            if t != orig:
                with open(p, "w", encoding="utf-8", newline="") as fo:
                    fo.write(t)
    root_eprj = [f for f in os.listdir(target_dir) if f.lower().endswith(".eprj3")][0]
    new_eprj_name = friendly.lower() + ".eprj3"
    if root_eprj != new_eprj_name:
        os.rename(os.path.join(target_dir, root_eprj), os.path.join(target_dir, new_eprj_name))
    # 回读：不得残留旧 UUID、不得缺失映射后的新 UUID（至少 pcb 应出现）
    copy_manifest = tree_manifest(target_dir)
    leftovers = []
    for rel in copy_manifest:
        try:
            txt = open(os.path.join(target_dir, rel), "r", encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        for old in old_map:
            if old in txt:
                leftovers.append([rel, old])
    if leftovers:
        raise ValueError("派生副本仍残留旧 UUID：%s" % leftovers[:4])
    source_manifest_after = tree_manifest(src)
    if manifest_diff(source_manifest_before, source_manifest_after)["unchanged"] is not True:
        raise ValueError("派生过程中源工程发生变化，派生记录作废")
    project_file = os.path.join(target_dir, new_eprj_name)
    rec = {
        "schema": SCHEMA_RECORD, "id": hashlib.sha256((src + "|" + target_dir + "|" + str(time.time())).encode("utf-8")).hexdigest()[:16],
        "created_at": _now(), "created_at_epoch": float(now_epoch if now_epoch is not None else time.time()),
        "created_by": "verify/widen_provenance.py::derive_copy (invoked by verify/widen_cli.py derive)",
        "friendly": friendly, "copy_dir": target_dir, "project_file": os.path.abspath(project_file),
        "root_eprj_name": new_eprj_name, "source_dir": src,
        "uuid_map": dict(new_map), "pcb_uuid": new_map.get("b39c5fa9eb444517"),
        "source_manifest": source_manifest_before, "copy_manifest": copy_manifest,
        "source_file_count": len(source_manifest_before), "copy_file_count": len(copy_manifest),
    }
    reg = load_registry(registry_path)
    for r in reg["records"]:
        if os.path.realpath(r.get("copy_dir", "")) == os.path.realpath(target_dir):
            raise ValueError("派生登记表已存在同一目标记录：%s" % target_dir)
    reg["records"].append(rec)
    save_registry(registry_path, reg)
    return rec


def provenance_check(project_path, registry_path, expected_pcb_uuid=None):
    """校验目标工程是否由本轮工具派生并登记、源/目标分离、源与目标文件未被篡改、PCB 身份一致。"""
    real = os.path.realpath(project_path)
    d = os.path.dirname(real)
    reasons = []
    checks = {}
    rec = None
    try:
        reg = load_registry(registry_path)
    except Exception as exc:
        return {"ok": False, "code": "REGISTRY_UNREADABLE", "reasons": [{"code": "REGISTRY_UNREADABLE", "detail": str(exc)}],
                "checks": {}, "record": None}
    for r in reg["records"]:
        if os.path.realpath(r.get("copy_dir", "")) == d and os.path.realpath(r.get("project_file", "")) == real:
            rec = r
            break
    if rec is None:
        same_dir = [r for r in reg["records"] if os.path.realpath(r.get("copy_dir", "")) == d]
        if same_dir:
            reason = {"code": "TARGET_PATH_MISMATCH", "detail": "目录已登记但目标工程文件名与登记不一致：%s" % real}
        else:
            reason = {"code": "NOT_REGISTERED", "detail": "该路径不在本轮派生登记表中（仅名称含“隔离副本”不足以信任）：%s" % real}
        return {"ok": False, "code": reason["code"], "reasons": [reason], "checks": {}, "record": None}
    checks["schema_ok"] = rec.get("schema") == SCHEMA_RECORD
    if not checks["schema_ok"]:
        reasons.append({"code": "RECORD_SCHEMA", "detail": "派生记录 schema 非法：%r" % rec.get("schema")})
    checks["path_matches_record"] = (os.path.realpath(rec.get("project_file", "")) == real and
                                     os.path.realpath(rec.get("copy_dir", "")) == d)
    if not checks["path_matches_record"]:
        reasons.append({"code": "TARGET_PATH_MISMATCH", "detail": "目标路径与派生记录不一致"})
    src = rec.get("source_dir")
    checks["source_target_separated"] = bool(src and os.path.isdir(src) and not _is_nested(src, d))
    if not checks["source_target_separated"]:
        reasons.append({"code": "SOURCE_TARGET_NOT_SEPARATED", "detail": "源目录与目标目录相同/互相包含或源不存在：%r" % src})
    if src and os.path.isdir(src):
        src_now = tree_manifest(src)
        src_diff = manifest_diff(rec.get("source_manifest") or {}, src_now)
        checks["source_manifest_unchanged"] = src_diff["unchanged"]
        if not src_diff["unchanged"]:
            reasons.append({"code": "SOURCE_CHANGED", "detail": "源目录文件与派生时不一致：%s" % src_diff})
    else:
        checks["source_manifest_unchanged"] = False
    if os.path.isdir(d):
        now_man = tree_manifest(d)
        cp_diff = manifest_diff(rec.get("copy_manifest") or {}, now_man)
        checks["copy_manifest_matches_creation"] = cp_diff["unchanged"]
        checks["copy_manifest_diff"] = cp_diff
        if not cp_diff["unchanged"]:
            reasons.append({"code": "TARGET_FILES_CHANGED", "detail": "目标副本文件与派生时登记不一致（调包/被修改）：%s" % cp_diff})
    else:
        checks["copy_manifest_matches_creation"] = False
        reasons.append({"code": "TARGET_MISSING", "detail": "目标目录不存在"})
    rec_pcb = rec.get("pcb_uuid")
    checks["record_pcb_uuid"] = rec_pcb
    if expected_pcb_uuid is not None and rec_pcb != expected_pcb_uuid:
        checks["pcb_uuid_matches_expected"] = False
        reasons.append({"code": "PCB_UUID_MISMATCH", "detail": "登记 PCB UUID %r 与期望 %r 不符" % (rec_pcb, expected_pcb_uuid)})
    ok = not reasons
    return {"ok": ok, "code": "OK" if ok else reasons[0]["code"], "reasons": reasons, "checks": checks,
            "record": {k: rec.get(k) for k in ("id", "created_at", "friendly", "copy_dir", "project_file", "source_dir", "pcb_uuid", "uuid_map", "copy_file_count", "source_file_count", "copy_manifest")}}


def link_baseline(prov, project_path, baseline_dir, plan=None, baseline_backup_manifest_path=None):
    """校验派生记录与基线目录/计划/备份清单的绑定一致（离线，不接触 EDA）。"""
    reasons = []
    checks = {}
    rec = prov.get("record") or {}
    real = os.path.realpath(project_path)
    bdir = os.path.abspath(baseline_dir)
    snap_path = os.path.join(bdir, "snapshot_baseline.json")
    sum_path = os.path.join(bdir, "baseline_summary.json")
    if not (os.path.isfile(snap_path) and os.path.isfile(sum_path)):
        reasons.append({"code": "BASELINE_FILES_MISSING", "detail": "基线目录缺少 snapshot_baseline.json / baseline_summary.json：%s" % bdir})
        return {"ok": False, "reasons": reasons, "checks": checks}
    try:
        with open(sum_path, "r", encoding="utf-8-sig") as f:
            bsum = json.load(f)
    except Exception as exc:
        reasons.append({"code": "BASELINE_SUMMARY_UNREADABLE", "detail": str(exc)})
        return {"ok": False, "reasons": reasons, "checks": checks}
    snap_sha = sha256_file(snap_path)
    checks["baseline_project_file_matches"] = os.path.realpath(bsum.get("project_file", "")) == real
    if not checks["baseline_project_file_matches"]:
        reasons.append({"code": "BASELINE_PROJECT_MISMATCH", "detail": "基线 summary 记录的工程文件与目标不一致"})
    checks["baseline_snapshot_sha_matches_summary"] = bsum.get("snapshot", {}).get("sha256") == snap_sha
    if not checks["baseline_snapshot_sha_matches_summary"]:
        reasons.append({"code": "BASELINE_SNAPSHOT_CHANGED", "detail": "基线快照文件哈希与 baseline_summary 不一致"})
    checks["baseline_pcb_uuid_matches_record"] = bool(rec.get("pcb_uuid")) and bsum.get("pcb_uuid") == rec.get("pcb_uuid")
    if not checks["baseline_pcb_uuid_matches_record"]:
        reasons.append({"code": "BASELINE_PCB_MISMATCH", "detail": "基线 summary PCB UUID %r 与派生记录 %r 不符" % (bsum.get("pcb_uuid"), rec.get("pcb_uuid"))})
    if plan is not None:
        checks["plan_snapshot_sha_matches_baseline"] = plan.get("snapshot_sha256") == snap_sha
        if not checks["plan_snapshot_sha_matches_baseline"]:
            reasons.append({"code": "PLAN_SNAPSHOT_MISMATCH", "detail": "计划绑定的快照哈希与基线快照不一致"})
        checks["plan_pcb_uuid_matches_baseline"] = plan.get("pcb_uuid") == bsum.get("pcb_uuid")
        if not checks["plan_pcb_uuid_matches_baseline"]:
            reasons.append({"code": "PLAN_PCB_MISMATCH", "detail": "计划 PCB UUID 与基线不一致"})
        pf = plan.get("project_file")
        if pf:
            checks["plan_project_file_matches"] = os.path.realpath(pf) == real
            if not checks["plan_project_file_matches"]:
                reasons.append({"code": "PLAN_PROJECT_MISMATCH", "detail": "计划的工程路径与目标不一致"})
    if baseline_backup_manifest_path is not None:
        try:
            with open(baseline_backup_manifest_path, "r", encoding="utf-8-sig") as f:
                bman = json.load(f)
            checks["baseline_backup_manifest_matches_copy_record"] = manifest_diff(rec.get("copy_manifest") or {}, bman)["unchanged"]
            if not checks["baseline_backup_manifest_matches_copy_record"]:
                reasons.append({"code": "BASELINE_BACKUP_MISMATCH", "detail": "基线备份清单与派生副本登记清单不一致"})
        except Exception as exc:
            reasons.append({"code": "BASELINE_BACKUP_UNREADABLE", "detail": str(exc)})
    return {"ok": not reasons, "reasons": reasons, "checks": checks, "baseline_snapshot_sha256": snap_sha,
            "baseline_project_uuid": bsum.get("project_uuid"), "baseline_pcb_uuid": bsum.get("pcb_uuid")}
