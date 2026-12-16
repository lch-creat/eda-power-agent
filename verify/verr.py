#!/usr/bin/env python3
"""统一的输入校验错误与「未能判定」输出。

约定
----
* 输入错误：向 stderr 打印
      ERROR [Vxx] 字段：原因
      建议：可执行的下一步
  并以退出码 2 结束。
* 证据不足（数据不足以完成判定）：向 stdout 打印
      UNDETERMINED 字段：原因
      建议：...
  同样以退出码 2 结束，但 report.py 会把它归为「证据不足」而不是「执行错误」。
* 退出码：0 全部达标 / 1 完成但存在超限 / 2 输入错误、证据不足或执行错误。

字段名使用命令行参数或 geo.json 里的字段名（如 `--current`、`--oz`、`pourData.complete`）。
本模块只做校验与格式化，不做业务判定。
"""
import json
import math
import sys

# 错误编号（文档与测试按编号断言，编号不要复用于别的含义）
E_FILE = "V01"        # 输入文件读取 / JSON 解析失败
E_ARG = "V02"         # 参数语法错误（如 --current 不是 网络=电流）
E_UNKNOWN_NET = "V03"  # 网络中不存在
E_NUMBER = "V04"      # 数值不是有限数（NaN / inf）或不是数字
E_NEG_CURRENT = "V05"  # 电流为负
E_DT = "V06"          # 温升目标非正
E_OZ = "V07"          # 铜厚非正
E_NO_TRACKS = "V08"   # 网络存在但没有走线（无可核算对象）
E_NO_CURRENT = "V09"  # 未给电流清单
E_ARG_VALUE = "V10"   # 参数缺值或未知参数
E_NETLIST = "V11"     # 网表 / 链路文件读取失败
E_OUTPUT = "V12"      # 输出文件写入失败

U_POUR_ONLY = "U01"   # 网络只有铺铜、无走线
U_NO_TRACK = "U02"    # 网络只有焊盘/过孔、无走线


class InputError(Exception):
    def __init__(self, code, field, reason, hint=""):
        super().__init__(reason)
        self.code = code
        self.field = field
        self.reason = reason
        self.hint = hint

    def text(self):
        lines = [f"ERROR [{self.code}] {self.field}：{self.reason}"]
        if self.hint:
            lines.append(f"建议：{self.hint}")
        return "\n".join(lines)


class Undetermined(Exception):
    """数据不足以判定（不是输入写错，也不是板子有缺陷）。"""

    def __init__(self, code, field, reason, hint=""):
        super().__init__(reason)
        self.code = code
        self.field = field
        self.reason = reason
        self.hint = hint

    def text(self):
        lines = [f"UNDETERMINED [{self.code}] {self.field}：{self.reason}"]
        if self.hint:
            lines.append(f"建议：{self.hint}")
        return "\n".join(lines)


def print_input_errors(errors, stream=None):
    stream = stream or sys.stderr
    if isinstance(errors, InputError):
        errors = [errors]
    for e in errors:
        print(e.text(), file=stream)


def print_undetermined(und, stream=None):
    stream = stream or sys.stdout
    if isinstance(und, Undetermined):
        und = [und]
    for u in und:
        print(u.text(), file=stream)


def load_json_file(path, field="geo"):
    """读 JSON；失败一律转成带字段与原因的 InputError。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise InputError(E_FILE, field, f"文件不存在：{path}", "检查路径，或在仓库根目录下运行。")
    except IsADirectoryError:
        raise InputError(E_FILE, field, f"这是目录不是文件：{path}", "传入 geo.json 路径，或传入案例目录由 report.py 解析。")
    except json.JSONDecodeError as e:
        raise InputError(E_FILE, field, f"不是合法 JSON：{path}（第 {e.lineno} 行第 {e.colno} 列）",
                         "重新导出该文件，或确认它不是空文件 / 被截断。")
    except OSError as e:
        raise InputError(E_FILE, field, f"无法读取：{path}（{e.strerror or e}）", "检查文件权限与路径。")
    if not isinstance(data, dict):
        raise InputError(E_FILE, field, f"顶层必须是 JSON 对象：{path}", "传入 geo.json，而不是列表或标量。")
    return data


def finite_number(raw, field, hint="示例：--dt 10"):
    """把原始参数转成有限 float；错就抛 InputError（字段 + 原因）。"""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        raise InputError(E_ARG, field, f"必须是数值，收到 {raw!r}", hint)
    if not math.isfinite(v):
        raise InputError(E_NUMBER, field, f"必须是有限数，收到 {raw!r}（nan / inf 不能参与判定）",
                         "给出有限实数，例如 10。")
    return v


def positive(raw, field, code, what):
    v = finite_number(raw, field)
    if v <= 0:
        raise InputError(code, field, f"{what}必须大于 0，收到 {v:g}", f"改为大于 0 的数，例如 {1 if code == E_OZ else 10}。")
    return v


def parse_current_spec(spec):
    """解析 `网络=电流`；返回 (net, raw_value)。语法错误抛 InputError。"""
    if not isinstance(spec, str) or "=" not in spec:
        raise InputError(E_ARG, "--current", f"格式应为 网络=电流(A)，收到 {spec!r}",
                         "示例：--current VBUS=1.0")
    net, _, raw = spec.partition("=")
    net = net.strip()
    if not net:
        raise InputError(E_ARG, "--current", f"网络名为空：{spec!r}", "示例：--current VBUS=1.0")
    return net, raw


def parse_currents(specs, geo=None):
    """把 [(net, raw)] 转成 {net: A}，并校验有限、非负、网络存在。

    geo 不为 None 时同时检查网络是否存在。校验全部收集后再抛：一次把所有坏参数列出来。
    """
    values = {}
    errors = []
    names = net_names(geo) if geo is not None else None
    for net, raw in specs:
        if names is not None and net not in names:
            errors.append(InputError(
                E_UNKNOWN_NET, "--current",
                f"未知网络 {net!r}（geo 中不存在该网络的走线、焊盘、过孔或铺铜）",
                "检查网络名大小写；先导出网络清单（tracks/pads 的 net 字段）再重试。"))
        try:
            v = finite_number(raw, "--current", "示例：--current VBUS=1.0")
            if v < 0:
                raise InputError(E_NEG_CURRENT, "--current",
                                 f"网络 {net} 的电流为负：{v:g} A",
                                 "电流大小取非负值；方向请在 stage 的 from→to 上表达。")
        except InputError as e:
            errors.append(e)
            continue
        values[net] = v
    if errors:
        raise MultiInputError(errors)
    return values


class MultiInputError(InputError):
    """一次汇报多条输入错误。"""

    def __init__(self, errors):
        self.errors = list(errors)
        first = self.errors[0]
        super().__init__(first.code, first.field,
                         "；".join(f"[{e.code}] {e.field}：{e.reason}" for e in self.errors),
                         first.hint)

    def text(self):
        return "\n".join(e.text() for e in self.errors)


def net_names(geo):
    names = set()
    for key in ("tracks", "pads", "vias", "pours"):
        for item in geo.get(key) or []:
            if isinstance(item, dict) and item.get("net"):
                names.add(item["net"])
    return names


def check_net_has_tracks(geo, net, field):
    """网络存在但没有任何走线时，返回 Undetermined；正常返回 None。"""
    tracks = geo.get("tracks") or []
    if any(t.get("net") == net for t in tracks):
        return None
    pads = [p for p in (geo.get("pads") or []) if p.get("net") == net]
    vias = [v for v in (geo.get("vias") or []) if v.get("net") == net]
    pours = [q for q in (geo.get("pours") or []) if q.get("net") == net]
    if pours:
        return Undetermined(U_POUR_ONLY, field,
                            f"网络 {net} 只有铺铜记录、没有走线，无法逐段核算",
                            "铺铜载流不在 V0.1 范围内；保留该网络的连通性问题，压降/载流待后续版本。")
    if pads or vias:
        return Undetermined(U_NO_TRACK, field,
                            f"网络 {net} 只有焊盘/过孔、没有走线，无法逐段核算",
                            "确认该网络是否本就没有布线；若无走线则本项不适用。")
    return Undetermined(U_NO_TRACK, field, f"网络 {net} 没有任何铜元素", "检查 geo 是否完整导出。")
