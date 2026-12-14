#!/usr/bin/env python3
"""体检总入口 —— 一次跑完三项检查，输出汇总表（可选 JSON）。

用法:
    python verify/report.py geo.json --current VBUS=1.0 --current VBAT=1.0
    python verify/report.py geo.json --current VBUS=1.0 --json

    --current / --dt / --oz / --inner / --margin  原样透传给对应检查器
    --json                                        输出机器可读报告而非表格

退出码: 0 全部通过, 1 存在不通过项, 2 输入错误

设计说明:
    本脚本只负责编排与汇总，不做任何判定逻辑。任何一项检查的结论都由
    各自的脚本给出，避免同一个准则在两处实现而漂移。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# name, script, 该脚本接受的参数前缀
CHECKS = [
    ("connectivity", "connectivity.py", ()),
    ("ampacity", "ampacity.py", ("--current", "--dt", "--oz", "--inner")),
    ("bounds", "bounds.py", ("--margin",)),
]


def case_currents(geo_path):
    """读 geo.json 同目录的 case.json，取该案例的电流清单。

    电流必须随案例固化。本项目实际犯过这个错：只给了 VBUS/VBAT/B_NEG，
    漏掉承载同等回流的 GND，欠宽段数从 153 少报成 74。
    """
    p = os.path.join(os.path.dirname(os.path.abspath(geo_path)), "case.json")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        spec = json.load(f)
    out = []
    for net, cur in spec.get("currents", {}).items():
        out.extend(["--current", f"{net}={cur}"])
    return out


def split_args(argv):
    """把 argv 按检查器拆开：各取自己认识的那部分。"""
    geo = resolve_geo(argv[1])
    passthrough = {"--current": [], "--dt": [], "--oz": [], "--inner": [], "--margin": []}
    as_json = False
    i = 2
    while i < len(argv):
        a = argv[i]
        if a == "--json":
            as_json = True
            i += 1
        elif a == "--inner":
            passthrough["--inner"].append("--inner")
            i += 1
        elif a in passthrough and i + 1 < len(argv):
            passthrough[a].extend([a, argv[i + 1]])
            i += 2
        else:
            print(f"unknown arg: {a}", file=sys.stderr)
            sys.exit(2)
    if not passthrough["--current"]:
        passthrough["--current"] = case_currents(geo)
    return geo, passthrough, as_json


def run(script, geo, extra):
    cmd = [sys.executable, os.path.join(HERE, script), geo] + list(extra)
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def verdict(rc, out):
    """退出码 1 + 零输出 = 检查器自己崩了，不能算「板上不合规」。

    踩过的坑：`report.py cases/case1-555-lipo`（传目录）时三个检查器在
    open(dir) 处抛异常、退出码同为 1、stdout 为空 —— 汇总表三项齐刷刷
    FAIL，看上去像"这块板子全错"，其实一个数都没算。把"工具坏了"报成
    "板子坏了"，是这套工具最不能犯的错。
    """
    if rc == 0:
        return "PASS"
    if rc == 1 and out:
        return "FAIL"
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


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    geo, passthrough, as_json = split_args(argv)
    geo = resolve_geo(geo)
    if not os.path.exists(geo):
        print(f"no such file: {geo}", file=sys.stderr)
        return 2
    if os.path.isdir(geo):
        print(f"{geo} 是目录，且里面既没有 geo.json 也没有 geo-live.json", file=sys.stderr)
        return 2

    results = []
    for name, script, keys in CHECKS:
        extra = []
        for k in keys:
            extra.extend(passthrough.get(k, []))
        rc, out, err = run(script, geo, extra)
        results.append({"check": name, "exit": rc, "verdict": verdict(rc, out),
                        "stdout": out, "stderr": err})

    if any(r["exit"] == 2 for r in results):
        if as_json:
            print(json.dumps({"geo": geo, "results": results}, ensure_ascii=False, indent=2))
        else:
            print("input error, cannot produce a report", file=sys.stderr)
            for r in results:
                if r["exit"] == 2 and r["stderr"]:
                    print(f"  {r['check']}: {r['stderr']}", file=sys.stderr)
        return 2

    if as_json:
        print(json.dumps({"geo": geo,
                          "summary": {r["check"]: r["verdict"] for r in results},
                          "results": results}, ensure_ascii=False, indent=2))
    else:
        print(f"geo: {geo}")
        print(f"{'check':<16}{'result':<8}")
        print("-" * 26)
        for r in results:
            print(f"{r['check']:<16}{r['verdict']:<8}")
        print()
        for r in results:
            print(f"── {r['check']} " + "─" * max(0, 40 - len(r["check"])))
            print(r["stdout"] or "(no output)")
            if r["verdict"] == "ERROR" and r["stderr"]:
                print(f"[检查器本身出错，不代表板子不合规] {r['stderr'].splitlines()[-1]}")
            print()

    if any(r["verdict"] == "ERROR" for r in results):
        return 2
    return 0 if all(r["exit"] == 0 for r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
