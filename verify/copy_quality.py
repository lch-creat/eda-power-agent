"""Compare matched electrical endpoints across a frozen and reopened local PCB."""
from collections import defaultdict
from math import dist
from pathlib import Path
import hashlib
import json
from copy_review import require
from route_grid import review_routes
from review_spacing import spacing


def context(board, folder):
    from copy_center import board_stamp
    from workbench import data_for
    raw=(folder/'first.json').read_bytes()
    source=json.loads(raw)
    require(source==json.loads((folder/'second.json').read_bytes()),'两份原始快照不一致')
    require(board_stamp(source)==board_stamp(board),'原始快照与改前板图不匹配')
    for field in ('borders','copper'):
        require(source.get(field)==board.get(field),'铺铜来源不匹配')
    spec=json.loads((folder/'conditions.json').read_bytes())
    require(spec['snapshot_sha256']==hashlib.sha256(raw).hexdigest(),'工况与原始快照不匹配')
    page=json.loads((folder/'sheet.json').read_bytes())
    return data_for(source,spec['ground'],page),spec['scale']


def links(board,moves,graph):
    pairs=[]
    gaps=[]
    if not graph:
        # Conservative fallback without the original matched schematic.
        for p in board['pads']:
            ref=board['owners'].get(p['id'],'')
            if ref not in moves or p['net'] not in ('FB','VIN','BOOT','SW'):
                continue
            pins=[q for q in board['pads'] if q['net']==p['net'] and
                  (board['owners'].get(q['id']) or '').startswith('U')]
            if len(pins)==1:
                chip=board['owners'][pins[0]['id']]
                pairs.append(dict(chip=chip,ref=ref,net=p['net'],a=pins[0]['id'],b=p['id'],tag='同名网络 '+p['net']))
                if p['net']=='FB' and any(q['net']=='SW' and board['owners'].get(q['id'])==chip for q in board['pads']):
                    gaps.append((chip,'FB','SW'))
        return pairs,gaps
    active=set()
    for s,t in zip(graph['review']['stages'],graph['stages']):
        require(s['chip']==t['chip'],'供电级不对应')
        chosen=[z for z in s.get('distances',[]) if z['ref'] in moves]
        if not chosen and not set(moves).intersection(t.get('cout',[])+t.get('cin',[])):
            continue
        active.add(s['chip'])
        for z in chosen:
            pairs.append(dict(z,chip=s['chip']))
        if s.get('upper') and s.get('fb') and t.get('switch'):
            gaps.append((s['chip'],s['fb'],t['switch']))
    for loop in graph['loops']:
        chip=loop['chip']
        if chip not in active:
            continue
        for choice in loop.get('choices',[]):
            nets=defaultdict(list)
            for term in choice['terms']:
                nets[term['net']].append(term)
            for net,ends in nets.items():
                if len(ends)==2 and all(len(e['ids'])==1 for e in ends):
                    a,b=ends
                    pairs.append(dict(chip=chip,ref=choice['cap'],tag='换流候选 · '+a['ref']+' → '+b['ref'],
                                      net=net,a=a['ids'][0],b=b['ids'][0],loop=True))
    return pairs,gaps


def direction(before,after):
    if not before or not after or any(not x.get('via_agree') for x in (before,after)):
        return '待核实'
    if before['vias']!=after['vias']:
        return '换层变化'
    diffs=[after[k]-before[k] for k in ('mm','check_mm')]
    if max(map(abs,diffs))<1e-7:
        return '网格等长'
    # Require both grids to agree beyond one coarser grid step.
    if max(diffs)<-5*.0254:
        return '估算缩短'
    if min(diffs)>5*.0254:
        return '估算变长'
    return '变化不确定'


def analyze(a,b,moves,capture=None):
    graph,scale=context(a,Path(capture)) if capture else (None,None)
    pairs,gaps=links(a,moves,graph)
    notes=[]
    if not graph:
        notes.append('未载入同版原理图，仅展示同名网络的唯一芯片端点。请先确认引脚功能。')
    if not pairs:
        notes.append('未找到可配对的移动端点，无法判断布局收益。')
    out=[]
    for board in (a,b):
        pads={p['id']:p for p in board['pads']}
        for p in pairs:
            require(all(pads[i]['net']==p['net'] for i in (p['a'],p['b'])),'端点网络变化')
        d=dict(board,review=dict(stages=[dict(distances=pairs)]),regions=[])
        usable=True
        if board['copper']:
            if scale is None:
                usable=False
                notes.append('铜面比例未核对，不对路径或净距下结论。')
            else:
                from copper_view import build
                d['regions']=build(board,scale)['regions']
        result=review_routes(d) if usable else dict(paths=[])
        if result.get('reason') and not result['paths']:
            notes.append(result['reason'])
        paths={(r['net'],r['a'],r['b']):r for r in result['paths'] if 'mm' in r}
        points={i:[p['x'],p['y']] for i,p in pads.items()}
        clear={chip:spacing(d,f,s) for chip,f,s in gaps} if usable else {}
        out.append((paths,points,clear))
    rows=[]
    for p in pairs:
        sides=[]
        for paths,pts,_ in out:
            pa,pb=pts[p['a']],pts[p['b']]
            r=paths.get((p['net'],p['a'],p['b']))
            sides.append(dict(direct=dist(pa,pb)*.0254,ends=[pa,pb],route=r))
        rows.append(dict(ref=p['ref'],chip=p['chip'],tag=p['tag'],net=p['net'],loop=p.get('loop',False),
                         sides=sides,status=direction(*[s['route'] for s in sides])))
    for chip,_,_ in gaps:
        sides=[c.get(chip,{}) for _,_,c in out]
        if not all('mm' in x for x in sides):
            notes.append(chip+' 反馈与开关铜间距未能核实。')
            continue
        diff=sides[1]['mm']-sides[0]['mm']
        rows.append(dict(chip=chip,ref='',tag='FB / SW 同层最近铜边',net='FB ↔ SW',
                         gap=True,status='净距不变' if abs(diff)<1e-7 else ('净距减小' if diff<0 else '净距增大'),
                         sides=[dict(direct=x['mm'],ends=[x['p'],x['q']],layer=x['layer']) for x in sides]))
    return dict(rows=rows,notes=list(dict.fromkeys(notes)),matched=bool(graph))
