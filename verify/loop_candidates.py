"""Candidate commutation terminals, not paths or EMI predictions."""
from collections import defaultdict


def groups(board):
    index=defaultdict(list)
    for p in board['pads']:
        ref=board['owners'].get(p['id'])
        if ref is not None:index[ref,str(p['padNumber'])].append(p)
    return index


def loops(board,graph):
    parts=graph['parts']
    g=graph['ground']
    index=groups(board)
    result=[]
    for t,s in zip(graph['stages'],graph['review']['stages']):
        u=t['chip']
        c=s.get('source')
        if not c or sum(x['chip']==u for x in graph['stages'])!=1:
            result.append(dict(chip=u,reason='缺少匹配的功能脚或芯片对应多个转换级',choices=[]))
            continue
        buck=t['kind']=='Buck'
        rail=t['source'] if buck else t['output']
        sw=t['switch']
        caps=t['cin'] if buck else t['cout']
        rectifiers=sorted(r for r,p in parts.items() if r.upper().startswith('D') and
                          r[1:].isdigit() and len(p)==2 and set(p.values())=={sw,g}) if buck else [t['diode']]
        def endpoint(ref,net,role,key=None):
            keys=[key] if key else [k for k,v in parts[ref].items() if v==net]
            return dict(role=role,ref=ref,net=net,ids=[p['id'] for k in keys for p in index[ref,k]])
        choices=[]
        for cap in caps:
            terms=[endpoint(u,sw,'开关',c['sw']),endpoint(u,g,'芯片地',c['gnd']),
                   endpoint(cap,rail,'输入旁路' if buck else '输出旁路'),endpoint(cap,g,'电容地')]
            if buck:terms.append(endpoint(u,rail,'芯片输入',c['vin']))
            for d in rectifiers:
                terms.extend([endpoint(d,sw,'整流开关端'),endpoint(d,g if buck else rail,'整流另一端')])
            choices.append(dict(cap=cap,terms=terms))
        result.append(dict(chip=u,kind=t['kind'],choices=choices,diodes=rectifiers,
                           reason='未辨认外部续流管，请核对内部开关或其他续流路径' if not rectifiers else
                           '多个整流候选，需核对极性和实际通路' if len(rectifiers)>1 else '整流极性及开关状态待核实'))
    return result
