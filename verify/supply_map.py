"""Evidence for direct rail relationships. No load or enable assumptions."""
from collections import defaultdict, deque
import re

# TI TLV755P Rev D, section 4, DBV only. Never match by family prefix.
FIXED = {
    'TLV75533PDBVR': dict(kind='LDO', vin='1', gnd='2', out='5', en='3',
                          pins={'1','2','3','4','5'}, nominal=3.3,
                          url='https://www.ti.com/lit/ds/symlink/tlv755p.pdf#page=3',
                          note='TI TLV755P Rev. D §4 · DBV')
}


def model_roles(sheet, custom):
    from power_review import CAT
    roles = dict(custom)
    for item in (sheet or {}).get('parts', []):
        model = item.get('m')
        if isinstance(model, str):
            known = FIXED.get(model) or CAT['chips'].get(model)
            if known:
                roles[item['ref']] = known
    return roles


def hierarchy(nodes):
    """Kahn traversal. Cycles, competing drivers and their descendants stay unranked."""
    drivers = defaultdict(list)
    consumers = defaultdict(list)
    for node in nodes:
        drivers[node['output']].append(node['chip'])
        consumers[node['source']].append(node['chip'])
    by_ref = {node['chip']:node for node in nodes}
    queue = deque()
    for node in nodes:
        node.update(depth=None, upstream=sorted(drivers[node['source']]),
                    downstream=sorted(consumers[node['output']]))
        if len(drivers[node['output']]) > 1:
            node['issues'].append('多个候选级连接同一输出，供电状态待核实')
        elif not node['upstream']:
            queue.append((node,1))
    while queue:
        node,level = queue.popleft()
        node['depth'] = level
        for ref in node['downstream']:
            child = by_ref[ref]
            if len(drivers[child['output']]) == 1:
                queue.append((child,level+1))
    for node in nodes:
        if node['depth'] is None and len(drivers[node['output']]) == 1:
            node['issues'].append('上游冲突或存在闭环，无法确定级次')
    return sorted(nodes,key=lambda n:(n['depth'] is None,n['depth'],n['source'],n['chip']))


def build(parts, result, roles):
    ground = result['ground']
    caps = defaultdict(list)
    for ref,p in sorted(parts.items()):
        if re.fullmatch('C[0-9]+',ref,re.I) and len(p)==2 and ground in p.values():
            for net in set(p.values())-{'',ground}:
                caps[net].append(ref)
    grouped = defaultdict(list)
    for stage in result['stages']:
        grouped[stage['chip']].append(stage)
    nodes, pending = [], []
    for ref in sorted(set(grouped)|set(roles)):
        c = roles.get(ref)
        p = parts[ref]
        issues = []
        origin = '连接推断' if not c else '本板自填' if c.get('custom') else '内置引脚'
        if c and c['kind']=='LDO':
            src,dest = p.get(c['vin']),p.get(c['out'])
            if (not src or not dest or p.get(c['gnd'])!=ground or
                len({src,dest,ground})!=3 or ('pins' in c and set(p)!=c['pins'])):
                pending.append(dict(chip=ref,reason='LDO 引脚集合、输入输出或参考地与档案不符'))
                continue
            en = p.get(c.get('en'))
            if not caps[src]:issues.append('未识别输入对地电容')
            if not caps[dest]:issues.append('未识别输出对地电容')
            if 'en' in c:
                issues.append('EN 接参考地，请核对关断状态' if en==ground else
                              'EN 网络 '+(en or '未连接')+'，使能状态未判定')
            else:issues.append('未核实使能状态')
            nodes.append(dict(chip=ref,kind='LDO',source=src,output=dest,
                              vin=c['vin'],out=c['out'],gnd=c['gnd'],note=c['note'],
                              nominal=c.get('nominal'),url=c.get('url'),cin=caps[src],cout=caps[dest],
                              origin=origin,issues=issues))
        elif len(grouped[ref])!=1:
            pending.append(dict(chip=ref,reason='未找到唯一匹配的开关转换级'))
        else:
            t=grouped[ref][0]
            if t['diode']:issues.append('需核对整流方向')
            nodes.append(dict(chip=ref,kind=t['kind'],source=t['source'],output=t['output'],
                              origin=origin,issues=issues,coil=t['coil'],switch=t['switch']))
    unknown=[]
    for ref,p in sorted(parts.items()):
        if ref in roles or ref in grouped or not re.fullmatch('(?:U|IC)[0-9]+',ref,re.I):
            continue
        nets=sorted(set(p.values()) & set(caps))
        if ground in p.values() and len(nets)>=2:
            unknown.append(dict(chip=ref,nets=nets))
    return dict(nodes=hierarchy(nodes),pending=pending,unknown=unknown)
