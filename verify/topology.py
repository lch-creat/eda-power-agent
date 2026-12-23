"""Infer candidate conversion stages from explicit pin ownership, never from voltages in net names."""
import base64
import math
import re
from collections import defaultdict


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validate_page(s):
    check(s['ok'] is True and s['schema']=='componentView' and all(s[k] for k in
          ('projectId','pcbId','pageId','schematicId','tabId','parts')), '原理图身份或器件缺失')
    img=base64.b64decode(s['png'],validate=True)
    check(img.startswith(b'\x89PNG\r\n\x1a\n') and len(img)<=6000000,'原图预览无效')
    region=s['region']
    for axis in 'XY':
        check(math.isfinite(region['min'+axis]) and math.isfinite(region['max'+axis]) and
              region['max'+axis]>region['min'+axis],'原图坐标范围无效')
    seen=set()
    for a in s['parts']:
        check(isinstance(a['ref'],str) and a['ref'] and a['ref'] not in seen,'重复或空位号')
        seen.add(a['ref'])
        check(isinstance(a['n'],dict) and a['n'] and all(isinstance(v,str) for v in a['n'].values()),'网络信息缺失')
        check(region['minX']<=a['x']<=region['maxX'] and region['minY']<=a['y']<=region['maxY'],'器件不在图页范围内')


def index_board(b,s=None):
    check(b['ok'] is True and b['docReady'] is True and b['errors']==[] and len(b['pcbs'])==1
          and b['project']['uuid']==b['pcb']['parentProjectUuid']
          and b['pcbs'][0]['uuid']==b['pcb']['uuid'],'需要单板、就绪且采集完整的工程')
    refs=[c['designator'] for c in b['components']]
    check(len(set(refs))==len(refs) and all(isinstance(x,str) and x for x in refs),'位号重复或缺失')
    parts={k:{} for k in refs}
    ids=set()
    locations=defaultdict(list)
    for p in b['pads']:
        pid=p['id']
        check(pid and pid not in ids,'焊盘 ID 重复')
        ids.add(pid)
        ref=b['owners'].get(pid)
        check(isinstance(p.get('net'),str),'焊盘缺少网络字段，未分配网络请使用空字符串')
        if ref is None:continue
        check(ref in parts and type(p['padNumber']) in (str,int),'焊盘归属或编号无效')
        pin=str(p['padNumber'])
        check(pin.strip(),'焊盘编号为空')
        sites=locations[ref,pin]
        if sites:
            for q in [*sites,p]:
                check(type(q.get('layer')) is int and q['layer']>0 and
                      all(type(q.get(axis)) in (int,float) and math.isfinite(q[axis]) for axis in ('x','y')),
                      ref+'.'+pin+' 多焊盘的位置或层缺失')
            check(all((q['x'],q['y'],q['layer'])!=(p['x'],p['y'],p['layer']) for q in sites),
                  ref+'.'+pin+' 多焊盘同层位置重合，无法区分')
        sites.append(p)
        if pin in parts[ref]:
            check(p['net'].strip() and p['net']==parts[ref][pin],ref+'.'+pin+' 重复脚号网络不一致或未分配')
        parts[ref][pin]=p['net'] or ''
    check(set(b['owners'])<=ids and all(parts.values()),'器件焊盘信息不完整')
    if s:
        validate_page(s)
        check((s['projectId'],s['pcbId'])==(b['project']['uuid'],b['pcb']['uuid']),'图纸与 PCB 身份不一致')
        check(parts=={a['ref']:a['n'] for a in s['parts']},'位号、引脚或网络不一致，请重新采集')
    return parts


def infer(parts,ground,roles=None):
    check(isinstance(ground,str) and ground and any(ground in p.values() for p in parts.values()),'未找到参考地，请指定 --ground')
    nets={k:set(p.values())-{'',ground} for k,p in parts.items()}
    def kind(ref):
        return re.match('[A-Za-z]+',ref)[0].upper() if re.match('[A-Za-z]+',ref) else ''
    caps=defaultdict(list)
    chips=[]
    diodes=[]
    for ref,pins in parts.items():
        k=kind(ref)
        if k=='C' and len(pins)==2 and ground in pins.values() and len(nets[ref])==1:
            caps[next(iter(nets[ref]))].append(ref)
        if k in ('U','IC') and ground in pins.values():chips.append(ref)
        if k=='D' and len(pins)==2 and len(nets[ref])==2:diodes.append(ref)
    stages=[]
    unresolved=[]
    for coil in sorted(k for k in parts if kind(k)=='L'):
        matches=[]
        if len(parts[coil])==len(nets[coil])==2:
            for sw in sorted(nets[coil]):
                rail,=nets[coil]-{sw}
                if not caps.get(rail) or caps.get(sw):continue
                for u in sorted(chips):
                    if sw not in nets[u]:continue
                    # IC input and L share the same bypassed net; rectifier to another bypassed net.
                    if rail in nets[u]:
                        for diode in diodes:
                            if sw not in nets[diode]:continue
                            dest,=nets[diode]-{sw}
                            if dest!=rail and caps.get(dest):
                                matches.append(('Boost',u,rail,sw,dest,diode))
                    else:
                        for src in sorted(nets[u]-{sw}):
                            if caps.get(src):
                                matches.append(('Buck',u,src,sw,rail,None))
        # Reject contradicting known pin maps even when only one guess exists.
        raw_count=len(matches)
        def compatible(m):
            c=(roles or {}).get(m[1])
            if not c:return True
            p=parts[m[1]]
            return (m[0]==c['kind'] and p.get(c['vin'])==m[2] and p.get(c['sw'])==m[3]
                    and ('gnd' not in c or p.get(c['gnd'])==ground))
        matches=[m for m in matches if compatible(m)]
        if len(matches)!=1:
            reason=('多个转换路径符合连接特征' if matches else '与已知功能脚不符' if raw_count else
                    '电感需有两个独立的非地网络' if len(parts[coil])!=2 or len(nets[coil])!=2 else
                    '未找到完整的芯片、电感和对地电容组合')
            unresolved.append(dict(coil=coil,count=len(matches),reason=reason))
            continue
        mode,u,src,sw,dest,diode=matches[0]
        stages.append(dict(kind=mode,chip=u,coil=coil,diode=diode,source=src,switch=sw,output=dest,
                           cin=sorted(caps[src]),cout=sorted(caps[dest])))
    # Flag possible switches and alternate feeds without assuming contact state or diode polarity.
    rails={n for t in stages for n in (t['source'],t['output'])}
    links=[dict(ref=ref,nets=sorted(ns)) for ref,ns in nets.items()
           if kind(ref) in ('SW','D','Q') and len(ns)==2 and ns & rails and ns<=set(caps)]
    return dict(stages=stages,links=links,unresolved=unresolved,ground=ground)


def describe(board,ground,sheet=None,profile=None):
    parts=index_board(board,sheet)
    from chip_profiles import resolve
    roles=resolve(profile,board,sheet,parts,ground)
    from supply_map import model_roles, build
    maps=model_roles(sheet,roles)
    result=infer(parts,ground,maps)
    result['supply']=build(parts,result,maps)
    for ref,c in roles.items():
        if c['kind']=='LDO':continue
        stages=[t for t in result['stages'] if t['chip']==ref]
        check(len(stages)==1,ref+' 的电感和输入输出无法唯一匹配，不能套用配置')
        t=stages[0]
        check((t['kind'],t['source'],t['switch'])==(c['kind'],parts[ref][c['vin']],parts[ref][c['sw']])
              and parts[ref][c['fb']]!=t['output'],ref+' 的引脚与转换路径不一致')
    if roles:result['custom_roles']=roles
    pads=board['pads']
    for stage in result['stages']:
        output=stage['output']
        stage['positive']=[p['id'] for p in pads if p['net']==output and
            board['owners'].get(p['id'])==(stage['diode'] or stage['coil'])]
        stage['references']=[p['id'] for p in pads if p['net']==ground and board['owners'].get(p['id']) in stage['cout']]
        stage['taps']=[p['id'] for p in pads if p['net']==output and p['id'] not in board['owners'] and
                       p['layer']==12 and p.get('metallization') is True]
    result['lugs']=[p['id'] for p in sorted(pads,key=lambda q:(-q['y'],q['x']))
                    if p['net']==ground and p['id'] not in board['owners'] and p['layer']==12
                    and p.get('metallization') is True and (p.get('hole') or [None])[0]=='ROUND']
    from loop_candidates import groups
    result['multi_pads']=[dict(ref=r,pin=k,net=parts[r][k],ids=[p['id'] for p in group])
                          for (r,k),group in groups(board).items() if len(group)>1]
    result['parts']=parts
    return result
