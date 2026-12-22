"""Offline board intake. Map confirmed nets to terminals, then use the existing solver."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

import power_tree as pt
import power_tree_cli as cli


def check(ok, message):
    if not ok:
        raise ValueError(message)


def inventory(snap):
    errors, _ = pt.validate_snapshot(snap)
    check(not errors, ' / '.join(errors))
    for collection, fields in [('components', ('id', 'designator')), ('pads', ('id',))]:
        for field in fields:
            values = [item.get(field) for item in snap[collection]]
            check(values and all(isinstance(v, str) and v.strip() for v in values)
                  and len(values) == len(set(values)), f'{collection} 的 {field} 缺失或重复')
    for pad in snap['pads']:
        check(type(pad.get('padNumber')) in (str, int) and str(pad['padNumber']).strip(),
              '缺少焊盘号')
        check(isinstance(pad.get('net'), (str, type(None))), '网络名格式错误')
    pads, issues = pt.build_pad_map(snap)
    check(not any(issues.values()), '焊盘重复、坐标无效或归属不明，无法唯一映射')
    by_part = {}
    for ref, pad in sorted(pads.items()):
        if pad['net']:
            by_part.setdefault(pad['designator'], {}).setdefault(pad['net'], []).append(ref)
    check(by_part, '没有带网络的焊盘')
    return by_part


def endpoint(parts, rails, selector):
    if '/' in selector:
        refs = selector.split('/')
        check(len(refs) == 2, '显式端点格式为 正焊盘/负焊盘')
        for ref, net in zip(refs, rails):
            check(any(ref in nets.get(net, []) for nets in parts.values()),
                  f'{ref} 不在 {net}，请检查极性和位号')
    else:
        refs = []
        for net in rails:
            options = parts.get(selector, {}).get(net, [])
            check(len(options) == 1, f'{selector} 的 {net} 候选 {options}，请指定正焊盘/负焊盘')
            refs.append(options[0])
    return dict(positive=refs[0], negative=refs[1])


def current(text):
    found = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)(mA|A)', text)
    check(found, '电流需要明确单位，例如 500mA 或 1.5A')
    value = float(found[1]) / (1000 if found[2] == 'mA' else 1)
    check(math.isfinite(value) and value > 0, '开启电流须为有限正数')
    return value


def window(values):
    lo, hi = map(float, values)
    check(0 < lo <= hi and math.isfinite(hi), '电压范围须为有限正数且从低到高')
    return [lo, hi]


def configure(snap, parts, a):
    check(a.explicit_only, '需确认相关网络仅含显式走线，不能漏算铺铜或平面')
    check(not any(snap.get(k) for k in ('pours','poured','fills','regions','pourData','copperAreas')),
          '有铜面或铺铜信息，快捷分析不支持')
    check(len(a.load) == 2, '快捷入口需要两路负载')
    check(a.rails[0] != a.rails[1], '正负网络不能相同')
    source = endpoint(parts, a.rails, a.source)
    currents, loads = {}, []
    for label, selector, amps in a.load:
        check(re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,31}', label)
              and label not in currents and label not in ('constructor','prototype','toString'),
              '负载名须唯一，以英文字母开头，例如 A、B')
        loads.append(dict(id=label, **endpoint(parts, a.rails, selector)))
        currents[label] = current(amps)
    for key in ('positive', 'negative'):
        check(len({port[key] for port in [source] + loads}) == 3, '源与两路负载不可重复使用同一焊盘')
    check(a.vary in currents, '扩容目标须为已指定的负载名')
    thickness, rho, temp = map(float, a.copper)
    check(all(map(math.isfinite, (thickness, rho, temp))) and min(thickness, rho) > 0
          and temp > -273.15, '铜参数无效')
    note = '用户指定的平面铜假设，电阻率须对应所填温度，不自动修正温度'
    conditions = [dict(name='仅'+k, currents_A={j: v if j == k else 0 for j,v in currents.items()})
                  for k in currents]
    conditions.append(dict(name='双开', currents_A=currents))
    if getattr(a, 'add', None) is not None:
        trial = currents.copy()
        trial[a.vary] += current(a.add)
        check(math.isfinite(trial[a.vary]) and trial[a.vary] > currents[a.vary], '增量超出可计算范围')
        conditions.append(dict(name='增载后', currents_A=trial))
    cfg = dict(sources=[source], loads=loads, feedback=dict(method=a.feedback),
               conditions=conditions, parameters=dict(source=note, temperature_C=temp,
               copper_thickness_um=thickness, resistivity_ohm_m=rho))
    spec = dict(feedback=a.feedback, source_v=window(a.volts), vary=a.vary,
                limits_v={k: window(a.limits) for k in currents},
                provenance=dict(source_v=dict(kind='explicit_assumption', detail='用户指定的源端电压窗口'),
                                feedback_location=a.feedback, conditions='恒流，分别开启及同时开启',
                                temperature_C=temp, resistance_scope=note))
    if a.source_max is not None:
        spec['source_max_a'] = current(a.source_max)
    return cfg, spec


def main(argv=None):
    parser = argparse.ArgumentParser(description='电之所至 · 从回读快照核对端点和工况')
    modes = parser.add_subparsers(dest='mode', required=True)
    scan = modes.add_parser('scan', help='只列端点，不判断极性或源端')
    run = modes.add_parser('run', help='按确认的网络和两路恒流负载生成报告')
    for sub in (scan, run):
        sub.add_argument('snapshot', type=Path)
    scan.add_argument('--net', help='按单个网络筛选位号')
    run.add_argument('--add', help='双开基础上给目标支路增加电流，如 1A')
    run.add_argument('--rails', nargs=2, required=True, metavar=('正网','负网'))
    run.add_argument('--source', required=True, help='位号或正焊盘/负焊盘')
    run.add_argument('--load', nargs=3, required=True, action='append', metavar=('名称','端点','电流'))
    run.add_argument('--vary', required=True)
    run.add_argument('--feedback', required=True, choices=['none','local_pad'])
    run.add_argument('--volts', nargs=2, required=True, help='源端电压下上限 V')
    run.add_argument('--limits', nargs=2, required=True, help='两路共用负载窗口 V')
    run.add_argument('--copper', nargs=3, required=True, metavar=('厚度um','电阻率Ωm','温度℃'))
    run.add_argument('--source-max', help='已知源总电流上限，单位 A 或 mA')
    run.add_argument('--explicit-only', action='store_true', help='明确确认该网络无隐含平面/铺铜')
    run.add_argument('--out', type=Path, required=True)
    a = parser.parse_args(argv)
    try:
        raw = a.snapshot.read_bytes()
        snap = json.loads(raw.decode('utf-8-sig'))
        check(len(snap.get('pcbs', [])) == 1 or a.mode == 'scan', '多板或缺少板卡信息，不能求解')
        parts = inventory(snap)
        if a.mode == 'scan':
            result = {k: v for k,v in parts.items() if not a.net or a.net in v}
            check(result, '找不到指定网络')
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        cfg, spec = configure(snap, parts, a)
        check(raw == a.snapshot.read_bytes(), '快照已改变，请重新扫描')
        a.out.mkdir(parents=True, exist_ok=False)
        paths = [a.out / 'config.json', a.out / 'load_spec.json']
        for path, data in zip(paths, (cfg, spec)):
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
        rc = cli.main(['--snapshot', str(a.snapshot), '--config', str(paths[0]),
                       '--load-spec', str(paths[1]), '--out-dir', str(a.out), '--html'])
        html = a.out / 'voltreach_report.html'
        summary = a.out / 'voltage_summary.txt'
        if summary.is_file():
            text = summary.read_text(encoding='utf-8-sig')
            print(text.split('新手摘要：')[-1].strip())
        if html.is_file():
            print(html)
        return rc
    except FileExistsError:
        print('输出目录已存在，请选择新目录。', file=sys.stderr)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, IndexError) as exc:
        print('未完成分析，请检查输入。', exc, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
