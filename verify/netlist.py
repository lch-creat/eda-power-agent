#!/usr/bin/env python3
"""Protel / Altium NETLIST 2.0 解析。

用途：把「哪个引脚在哪个网络上」这件事从原理图侧取进来。
geo.json 只有位号+坐标，没有引脚归属、没有元件值；光靠 PCB 几何
无法判断某个焊盘是不是承载充电电流的那一条。网表补上这一层。

这不是 EDA 依赖：Protel 2.0 是纯文本，任何能导出网表的工具都能产出。

格式（节选）:
    [
    DESIGNATOR
    U3
    FOOTPRINT
    ESOP-8_...
    PARTTYPE
    TP4056
    ...
    ]

    (
    VBAT
    U3-5 TP4056-BAT Passive
    J2-2 PH2.0-2P-2 Passive
    )
"""
import re


def parse(path):
    """返回 {"comps": {位号: {footprint, parttype}}, "nets": {网络名: [(位号, 引脚)]}}"""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()

    comps = {}
    for blk in re.findall(r"\[\s*(DESIGNATOR\s*\n.*?)\n\*?\s*\]", text, re.S):
        fields = {}
        lines = [l.strip() for l in blk.splitlines() if l.strip()]
        i = 0
        while i < len(lines) - 1:
            if lines[i].isupper() and lines[i + 1]:
                fields.setdefault(lines[i], lines[i + 1])
                i += 2
            else:
                i += 1
        des = fields.get("DESIGNATOR")
        if des:
            comps[des] = {
                "footprint": fields.get("FOOTPRINT", ""),
                "parttype": fields.get("PARTTYPE", ""),
            }

    nets = {}
    for name, body in re.findall(r"\(\s*\n\s*([^\n()]+?)\s*\n(.*?)\n\)", text, re.S):
        name = name.strip()
        pins = []
        for line in body.splitlines():
            tok = line.split()
            if not tok or "-" not in tok[0]:
                continue
            des, _, pin = tok[0].rpartition("-")
            if des:
                pins.append((des, pin))
        if pins:
            nets[name] = pins
    return {"comps": comps, "nets": nets}


def net_of(nl, designator, pin):
    """查某引脚所在网络；找不到返回 None。"""
    for name, pins in nl["nets"].items():
        if (designator, pin) in pins:
            return name
    return None


def pins_of(nl, net):
    return nl["nets"].get(net, [])


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    nl = parse(argv[1])
    print(f"{len(nl['comps'])} components, {len(nl['nets'])} nets")
    for name, pins in nl["nets"].items():
        print(f"  {name:<12}{len(pins):>3}  " + " ".join(f"{d}.{p}" for d, p in pins))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv))
