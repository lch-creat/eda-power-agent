"""Read-only planar fill display and conservative local overlap witnesses (mil)."""
from math import atan2, acos, ceil, cos, sin, tan, hypot, radians, isfinite
import json
from pathlib import Path


def check(ok, why):
    if not ok:
        raise ValueError(why)


def number(v):
    check(type(v) in (int, float) and isfinite(v), 'invalid coordinate')
    return v


def trace(tokens, scale, tolerance=.05):
    """Flatten signed included-angle arcs; no implied straight replacement."""
    it = iter(tokens)
    def coord(v):
        return number(v)*scale
    try:
        pts = [(coord(next(it)), coord(next(it)))]
        for op in it:
            if op == 'ARC':
                angle = radians(number(next(it)))
                check(0 < abs(angle) < 6.2831853, 'invalid sweep')
                x,y = pts[-1]
                u,v = coord(next(it)),coord(next(it))
                t = .5/tan(angle/2)
                cx,cy = (x+u)/2-(v-y)*t,(y+v)/2+(u-x)*t
                radius = hypot(cx-x,cy-y)
                check(0 < radius < 1e10, 'degenerate arc')
                start = atan2(y-cy,x-cx)
                n = max(2,ceil(abs(angle)/(2*acos(max(0,1-tolerance/radius)))))
                check(n < 50000, 'excessive sweep')
                for k in range(1,n):
                    a = start+angle*k/n
                    pts.append((cx+radius*cos(a),cy+radius*sin(a)))
                pts.append((u,v))
            else:
                pts.append((coord(next(it) if op=='L' else op),coord(next(it))))
    except StopIteration:
        raise ValueError('truncated path') from None
    check(len(set(pts))>=3,'invalid polygon')
    return pts


def contains(point, rings, clearance=.2):
    x,y = point
    inside = False
    for ring in rings:
        a,b = ring[-1]
        for c,d in ring:
            if (b>y)!=(d>y) and x < a+(y-b)*(c-a)/(d-b):
                inside = not inside
            if min(a,c)-clearance <= x <= max(a,c)+clearance and min(b,d)-clearance <= y <= max(b,d)+clearance:
                dx,dy = c-a,d-b
                t = max(0,min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy or 1)))
                if hypot(x-a-t*dx,y-b-t*dy)<=clearance:
                    return False
            a,b = c,d
    return inside


def samples(obj, via):
    x,y = number(obj['x']),number(obj['y'])
    if via:
        outer,inner = number(obj['diameter']),number(obj['hole'])
        if obj.get('viaType')!=0 or not 0<inner<outer-.8:
            return []
        r = (outer+inner)/4
        return [(x+r*cos(radians(a)),y+r*sin(radians(a))) for a in range(0,360,30)]
    pad = obj['pad']
    if obj.get('hole') or pad[0]!='RECT' or obj['rotation']%90 or min(pad[1:3])<=1:
        return []
    w,h = pad[1:3] if obj['rotation']%180==0 else pad[2:0:-1]
    return [(x+w*i,y+h*j) for i in (0,.35,-.35) for j in (0,.35,-.35)]


def build(d, scale):
    check(number(scale)>0 and d['ok'] is True and d['docReady'] is True and d['errors']==[], 'capture')
    edges = {e['id']:e for e in d['borders']}
    counts = d['liveCoverage']['counts']
    check(len(edges)==len(d['borders'])==counts['Pour']==len(d['copper'])==counts['Poured']
          and set(edges)=={c['parent'] for c in d['copper']}, 'incomplete fill links')
    seen=set()
    result=[]
    anchors=0
    for c in d['copper']:
        e = edges[c['parent']]
        check(c['id'] not in seen and c['layer']==e['layer'] in (1,2) and e['net'] and c['items'],'fill identity')
        seen.add(c['id'])
        a=e['path']
        if a[0]=='R':
            check(a[5]==0,'rotated boundary')
            left,top,w,h=a[1:5]
            right,bottom=left+w,top-h
        else:
            xs,ys=zip(*trace(a,1))
            left,right,bottom,top=min(xs),max(xs),min(ys),max(ys)
        for i in c['items']:
            check(i['fill'] is True and number(i['width'])==0 and i['path'],'unsupported stroke')
            rings=[trace(r,scale) for r in i['path']]
            xy=[pt for r in rings for pt in r]
            check(all(left-.2<=x<=right+.2 and bottom-.2<=y<=top+.2 for x,y in xy),'fill outside border bbox')
            if a[0]!='R' and (max(x for x,y in xy)-min(x for x,y in xy))>.7*(right-left):
                anchors+=1
            result.append(dict(net=e['net'],layer=e['layer'],id=i['id'],parent=e['id'],rings=rings))
    check(anchors>=min(len(edges),3) and anchors>0,'scale unconfirmed')
    hits=[]
    skipped=[]
    for key in ('pads','vias'):
        for p in d[key]:
            via=key=='vias'
            pts=samples(p,via)
            if not pts:
                skipped.append(p['id'])
                continue
            for region in result:
                if not via and region['layer']!=p['layer']:
                    continue
                witness=next((q for q in pts if contains(q,region['rings'])),None)
                if witness:
                    hits.append(dict(id=p['id'],kind=key,net=p['net'],layer=region['layer'],
                                     same=p['net']==region['net'],fill=region['id'],parent=region['parent'],xy=witness))
    return dict(scale=scale,anchors=anchors,regions=result,hits=hits,skipped=skipped,scope='sampled_overlap_only')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('first',type=Path)
    parser.add_argument('second',type=Path)
    parser.add_argument('--scale',required=True,type=float)
    parser.add_argument('--out',required=True,type=Path)
    a=parser.parse_args()
    d=json.loads(a.first.read_bytes())
    check(a.first.resolve()!=a.second.resolve() and d==json.loads(a.second.read_bytes()),'need two matching captures')
    report=build(d,a.scale)
    report.update(project=d['project']['uuid'],pcb=d['pcb']['uuid'])
    with a.out.open('x',encoding='utf8') as f:
        json.dump(report,f,ensure_ascii=False,allow_nan=False)
    print('regions',len(report['regions']),'anchors',report['anchors'],'skipped',len(report['skipped']))
    for k in ('pads','vias'):
        print(k,len({h['id'] for h in report['hits'] if h['kind']==k and h['same']}))
    print('foreign', [h['id'] for h in report['hits'] if not h['same']][:20])
