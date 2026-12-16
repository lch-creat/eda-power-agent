#!/usr/bin/env python3
"""体检总入口 —— 一次跑完三项检查，输出汇总表（可选 JSON）。

用法:
    python verify/report.py geo.json --current VBUS=1.0 --current VBAT=1.0
    python verify/report.py geo.json --current VBUS=1.0 --json

    --current / --dt / --oz / --inner / --margin  原样透传给对应检查器
    --json                                        输出机器可读报告而非表格

判定等级（四个，不混用）:
    PASS          请求范围内全部达标
    FAIL          检查完成，但存在超限项
    UNDETERMINED  数据不足，未能完整判定（例如铺铜数据缺失/不完整）
    ERROR         输入错误或检查器执行失败

退出码: 0 全部 PASS；1 检查完成但有 FAIL（无 ERROR/UNDETERMINED）；
        2 输入错误、证据不足（UNDETERMINED）或执行错误（含混合情况时仍列出已知 FAIL）

设计说明:
    本脚本只负责编排与汇总，不做任何判定逻辑。任何一项检查的结论都由
    各自的脚本给出，避免同一个准则在两处实现而漂移。输入参数在启动子检查前
    先统一校验，保证四个入口（ampacity / entity / chain / report）错误口径一致。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from verr import (  # noqa: E402
    InputError, print_input_errors, load_json_file, finite_number, positive,
    parse_current_spec, parse_currents, check_net_has_tracks,
    E_ARG_VALUE, E_DT, E_OZ, E_NO_CURRENT, E_FILE,
)

# name, script, 该脚本接受的参数前缀
CHECKS = [
    ("connectivity", "connectivity.py", ()),
    ("ampacity", "ampacity.py", ("--current", "--dt", "--oz", "--inner")),
    ("bounds", "bounds.py", ("--margin",)),
]

STATUSES = ("PASS", "FAIL", "UNDETERMINED", "ERROR")


def case_currents(geo_path):
    """读 geo.json 同目录的 case.json，取该案例的电流清单（返回 [(net, raw)]）。

    电流必须随案例固化。本项目实际犯过这个错：只给了 VBUS/VBAT/B_NEG，
    漏掉承载同等回流的 GND，欠宽段数从 153 少报成 74。
    """
    p = os.path.join(os.path.dirname(os.path.abspath(geo_path)), "case.json")
    if not os.path.exists(p):
        return []
    spec = load_json_file(p, "case.json")
    cur = spec.get("currents") or {}
    if not isinstance(cur, dict):
        raise InputError(E_ARG_VALUE, "case.json.currents", "必须是 {网络: 电流(A)} 对象",
                         '改为形如 {"VBUS": 1.0} 的对象。')
    return [(str(k), str(v)) for k, v in cur.items()]


def split_args(argv):
    """把 argv 按检查器拆开：各取自己认识的那部分。"""
    geo = resolve_geo(argv[1])
    passthrough = {"--current": [], "--dt": None, "--oz": None, "--inner": False, "--margin": None}
    specs = []
    as_json = False
    i = 2
    while i < len(argv):
        a = argv[i]
        if a == "--json":
            as_json = True
            i += 1
        elif a == "--inner":
            passthrough["--inner"] = True
            i += 1
        elif a in ("--current", "--dt", "--oz", "--margin"):
            if i + 1 >= len(argv):
                raise InputError(E_ARG_VALUE, a, "参数后面缺少取值",
                                 {"--current": "示例：--current VBUS=1.0",
                                  "--dt": "示例：--dt 10",
                                  "--oz": "示例：--oz 1",
                                  "--margin": "示例：--margin 10"}[a])
            val = argv[i + 1]
            if a == "--current":
                specs.append(parse_current_spec(val))
                passthrough["--current"].append(val)
            else:
                passthrough[a] = val
            i += 2
        else:
            raise InputError(E_ARG_VALUE, "argv", f"未知参数：{a}",
                             "可用参数：--current 网络=电流 / --dt / --oz / --inner / --margin / --json。")
    if not passthrough["--current"]:
        for net, raw in case_currents(geo):
            specs.append((net, raw))
            passthrough["--current"].extend([f"{net}={raw}"])
    return geo, passthrough, as_json, specs


def run(script, geo, extra):
    cmd = [sys.executable, os.path.join(HERE, script), geo] + list(extra)
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def has_known_fail(out):
    """输出里是否已明确列出超限结论（如「FAIL: N segment(s)…」）。"""
    return any(line.startswith("FAIL:") for line in (out or "").splitlines())


def verdict(rc, out, err=""):
    """把子检查器的退出码 + 输出映射成四态。

    退出码 1 且零输出 = 检查器自己崩了，不能算「板上不合规」；
    退出码 2 且输出里带 UNDETERMINED = 数据不足，不是输入写错也不是板子坏。
    混合情况（既有已知 FAIL 又有未定项）整体仍是 UNDETERMINED 且退出 2，
    但 stdout 中保留已知 FAIL 明细，known_fail 字段同步标记，不丢失。
    """
    if rc == 0:
        return "PASS"
    if rc == 1 and out:
        return "FAIL"
    if rc == 2 and ("UNDETERMINED" in out or "UNDETERMINED" in err):
        return "UNDETERMINED"
    return "ERROR"


def resolve_geo(geo):
    """允许传案例目录：按 geo.json → geo-live.json 顺序取。"""
    if not os.path.isdir(geo):
        return geo
    for name in ("geo.json", "geo-live.json"):
        p = os.path.join(geo, name)
        if os.path.exists(p):
            return p
    return geo


def extra_for(passthrough, keys):
    extra = []
    for k in keys:
        if k == "--inner":
            if passthrough["--inner"]:
                extra.append("--inner")
            continue
        v = passthrough.get(k)
        if v is None:
            continue
        if k == "--current":
            for spec in passthrough["--current"]:
                extra.extend(["--current", spec])
        else:
            extra.extend([k, str(v)])
    return extra


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    try:
        geo, passthrough, as_json, specs = split_args(argv)
        geo = resolve_geo(geo)
        if not os.path.exists(geo):
            raise InputError(E_FILE, "geo", f"文件不存在：{geo}", "检查路径。")
        if os.path.isdir(geo):
            raise InputError(E_FILE, "geo", f"{geo} 是目录，且里面既没有 geo.json 也没有 geo-live.json",
                             "传入 geo.json 路径或包含 geo.json 的案例目录。")
        # 统一在入口校验参数：dt / oz / current（含网络存在性）
        if passthrough["--dt"] is not None:
            positive(passthrough["--dt"], "--dt", E_DT, "温升目标(°C)")
        if passthrough["--oz"] is not None:
            positive(passthrough["--oz"], "--oz", E_OZ, "铜厚(oz)")
        geo_data = load_json_file(geo, "geo")
        currents = parse_currents(specs, geo_data)
        if not currents:
            raise InputError(E_NO_CURRENT, "--current", "没有给任何电流（命令行与 case.json 都为空）",
                             "示例：--current VBUS=1.0，或在案例目录放 case.json。")
        # 网络存在但无走线：不在这里直接判，交给 ampacity 出 UNDETERMINED，保持单一口径
        _ = check_net_has_tracks
    except InputError as e:
        print_input_errors(e)
        return 2

    results = []
    for name, script, keys in CHECKS:
        extra = extra_for(passthrough, keys)
        rc, out, err = run(script, geo, extra)
        results.append({"check": name, "exit": rc, "verdict": verdict(rc, out, err),
                        "known_fail": has_known_fail(out),
                        "stdout": out, "stderr": err})

    if as_json:
        print(json.dumps({"geo": geo, "statuses": STATUSES,
                          "summary": {r["check"]: r["verdict"] for r in results},
                          "known_failures": [r["check"] for r in results if r["known_fail"]],
                          "results": results}, ensure_ascii=False, indent=2))
    else:
        print(f"geo: {geo}")
        print(f"{'check':<16}{'result':<14}")
        print("-" * 10 + "-" * 14)
        for r in results:
            print(f"{r['check']:<16}{r['verdict']:<14}")
        print()
        for r in results:
            print(f"── {r['check']} " + "─" * max(0, 40 - len(r["check"])))
            print(r["stdout"] or "(no output)")
            if r["verdict"] == "UNDETERMINED" and r["known_fail"]:
                print("[混合结果：已保留已知 FAIL/超限明细，同时存在 UNDETERMINED；整体退出 2]")
            if r["verdict"] in ("ERROR", "UNDETERMINED") and r["stderr"]:
                tail = r["stderr"].splitlines()[-1] if r["stderr"].splitlines() else ""
                tag = "检查器本身出错，不代表板子不合规" if r["verdict"] == "ERROR" else "数据不足，未能判定"
                print(f"[{tag}] {tail}")
            print()

    v = [r["verdict"] for r in results]
    if "ERROR" in v or "UNDETERMINED" in v:
        return 2
    return 1 if "FAIL" in v else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
