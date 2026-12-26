"""Local EPRJ3 only. Read embedded layer-48 body outlines and screen top-side passives."""
from collections import defaultdict
import math
import json


def require(condition, message):
    if not condition:
        raise ValueError(message)


def bounds(points):
    x, y = zip(*points)
    return [min(x), min(y), max(x), max(y)]


def overlap(a, b):
    return all(a[i] <= b[i+2] and b[i] <= a[i+2] for i in (0, 1))


def pad_box(p):
    x, y = p['x'], p['y']
    kind, w, h = p['pad'][:3]
    require(kind in ('RECT', 'OVAL', 'ELLIPSE') and min(w, h) > 0, 'unsupported pad')
    a = math.radians(p['rotation'])
    c, s = abs(math.cos(a)), abs(math.sin(a))
    hole = p.get('hole') or 0
    if isinstance(hole, list):
        hole = max(hole[1:])
    u, v = max(w*c+h*s, hole)/2, max(w*s+h*c, hole)/2
    return [x-u, y-v, x+u, y+v]


def bodies(file, board, extra):
    polys, pads = defaultdict(list), defaultdict(list)
    fp = None
    for line in file.read_text(encoding='utf-8-sig').splitlines():
        if '||' not in line:
            continue
        h, value = line.split('||', 1)
        a = json.loads(h)
        if a['type'] == 'DOCHEAD':
            b = json.loads(value.rstrip('|'))
            fp = b['uuid'] if b.get('docType') == 'FOOTPRINT' else None
        elif fp and a['type'] in ('POLY', 'PAD', 'FILL'):
            b = json.loads(value.rstrip('|'))
            if a['type'] == 'PAD':
                pads[fp].append((str(b['num']), b['centerX'], b['centerY']))
            elif b['layerId'] == 48:
                path = b['path']
                if a['type']=='FILL':
                    require(b.get('fillStyle')=='SOLID' and len(path)==1, 'complex shape')
                    path=path[0]
                data = [x for x in path if x != 'L']
                require(len(data) >= 6 and len(data) % 2 == 0 and all(type(x) in (int,float) and math.isfinite(x) for x in data), 'unsupported shape')
                polys[fp].append(list(zip(data[::2], data[1::2])))
    refs = {p['ref']: p for p in extra['comp']}
    result = {}
    for c in board['components']:
        ref = c['designator']
        part = refs[ref]
        key = part['fp']['uuid']
        require(part['id'] == c['id'] and c['layer'] == 1 and abs(math.remainder(c['rotation'],90)) < 1e-9, 'top-side orthogonal only')
        require(len(polys[key]) == 1, 'missing or ambiguous shape '+ref)
        angle = math.radians(c['rotation'])
        co, si = round(math.cos(angle)), round(math.sin(angle))
        def xy(x, y):
            return c['x']+co*x-si*y, c['y']+si*x+co*y
        pts = [xy(x,y) for x,y in polys[key][0]]
        actual = [p for p in board['pads'] if board['owners'].get(p['id']) == ref]
        require(len(actual) == len(pads[key]) > 0, 'footprint pad count '+ref)
        remaining = actual.copy()
        for num, x, y in pads[key]:
            hits = [p for p in remaining if str(p['padNumber']) == num and max(abs(u-v) for u,v in zip(xy(x,y),(p['x'],p['y']))) <= .05001]
            require(len(hits) == 1, 'footprint pad position '+ref)
            remaining.remove(hits[0])
        result[ref] = dict(shape=pts, box=bounds(pts), lock=part['lock'], name=part['fp']['name'], uuid=key)
    require(len(result) == len(refs) == len(board['components']), 'duplicate ref')
    return result


def frame_box(frames):
    require(len(frames)==1, 'single board outline required')
    p=frames[0]
    if len(p) in (6,7) and p[0]=='R' and p[5]==0:
        return (*p[1:5],p[6] if len(p)==7 else 0)
    require(len(p)==11 and p[2]=='L', 'rectangular outline required')
    coords=p[:2]+p[3:]
    require(all(type(v) in (float,int) and math.isfinite(v) for v in coords),'outline coordinates')
    ps=list(zip(coords[::2],coords[1::2]))
    l,b,r,t=bounds(ps)
    require(l<r and b<t and ps[0]==ps[-1] and set(ps)=={(l,b),(l,t),(r,b),(r,t)}
            and all(a[0]==z[0] or a[1]==z[1] for a,z in zip(ps,ps[1:])), 'open or crossed outline')
    return l,t,r-l,t-b,0


def screen(board, shapes, moves, exclusions=(), margin=0):
    """Conservative union of body and land envelopes, all offsets in mil."""
    require(type(margin) in (int,float) and math.isfinite(margin) and margin >= 0, 'margin')
    require(moves and set(moves) <= set(shapes), 'missing ref')
    frames = [v['polygon'] for v in board['polylines'] if v['layer'] == 11]
    x,y,w,h,r=frame_box(frames)
    require(all(type(n) in (int,float) and math.isfinite(n) for n in (x,y,w,h,r))
            and min(w,h)>0 and 0 <= r*2 <= min(w,h), 'radius')
    def inside(u,v):
        return x <= u <= x+w and y-h <= v <= y and math.hypot(max(0,x+r-u,u-x-w+r), max(0,y-h+r-v,v-y+r)) <= r+1e-7
    boxes = {k:v['box'][:] for k,v in shapes.items()}
    for p in board['pads']:
        ref = board['owners'].get(p['id'])
        b = pad_box(p)
        if ref is None:
            boxes['pad/'+p['id']] = b
        else:
            a = boxes[ref]
            boxes[ref] = bounds([a[:2],a[2:],b[:2],b[2:]])
    for v in board['vias']:
        radius = v['diameter']/2
        boxes['via/'+v['id']] = [v['x']-radius,v['y']-radius,v['x']+radius,v['y']+radius]
    for i,b in enumerate(exclusions):
        require(len(b)==4 and all(type(n) in (int,float) and math.isfinite(n) for n in b) and b[0]<b[2] and b[1]<b[3], 'invalid keepout')
        boxes['keepout/'+str(i)] = b
    issues = set()
    for ref, move in moves.items():
        require(len(move)==2 and all(type(n) in (int,float) and math.isfinite(n) for n in move) and 0 < math.hypot(*move) <= 20, 'invalid displacement')
        if shapes[ref]['lock'] is not False:
            issues.add(ref+' locked')
        boxes[ref] = [v+move[i%2] for i,v in enumerate(boxes[ref])]
    for ref in moves:
        b = [n-margin if i<2 else n+margin for i,n in enumerate(boxes[ref])]
        if not all(inside(u,v) for u in (b[0],b[2]) for v in (b[1],b[3])):
            issues.add(ref+' outline')
        for k,a in boxes.items():
            if k!=ref and overlap(b,a):
                issues.add(ref+' vs '+k)
    return sorted(issues)


def clean(extra):
    d, w = extra['d'], extra['w']
    zero = lambda n: type(n) is int and n == 0
    return (d.get('state')=='passed' and zero(d.get('totalCount')) and zero(d.get('failedItems'))
            and d.get('violations') == [] and len(d.get('groups') or [])>=8 and len({g.get('name') for g in d['groups']})==len(d['groups']) and all(zero(g.get('count')) for g in d['groups'])
            and zero(w.get('total')) and w.get('hasMore') is False and w.get('items')==[])


def same_fields(p,q):
    # Reopening can round -90.00000000000001 to -90 on the moved component.
    data={**q,'x':p['x'],'y':p['y']}
    if 'rotation' in p and 'rotation' in q and all(type(v) in (int,float) for v in [p['rotation'],q['rotation']]):
        if abs(q['rotation']-p['rotation'])<1e-9:
            data['rotation']=p['rotation']
    return data==p


def check_change(before, after, moves):
    for k in ('lines','vias','owners','polylines','borders'):
        require(before[k]==after[k], 'unexpected change '+k)
    require(before['pcb']['uuid']==after['pcb']['uuid'], 'PCB identity')
    for k in ('components','pads'):
        items = {p['id']:p for p in after[k]}
        require(len(items)==len(after[k])==len(before[k]), k+' count')
        for p in before[k]:
            ref = p['designator'] if k=='components' else before['owners'].get(p['id'])
            dx,dy = moves.get(ref,(0,0))
            q = items[p['id']]
            require(abs(q['x']-p['x']-dx)<.001 and abs(q['y']-p['y']-dy)<.001
                    and same_fields(p,q), 'unexpected '+k+' '+p['id'])
