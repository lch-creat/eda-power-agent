"""Local nearest boundary witnesses, never a clearance verdict or a connectivity test."""
import math


def project(p,a,b):
    dx,dy = b[0]-a[0],b[1]-a[1]
    t = max(0,min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy or 1)))
    return a[0]+dx*t,a[1]+dy*t


def closest(a,b,c,d):
    ux,uy = b[0]-a[0],b[1]-a[1]
    vx,vy = d[0]-c[0],d[1]-c[1]
    dx,dy = c[0]-a[0],c[1]-a[1]
    det = ux*vy-uy*vx
    if det:
        t,s = (dx*vy-dy*vx)/det,(dx*uy-dy*ux)/det
        if 0<=t<=1 and 0<=s<=1:
            p = a[0]+t*ux,a[1]+t*uy
            return p,p
    pairs = [(a,project(a,c,d)),(b,project(b,c,d)),(project(c,a,b),c),(project(d,a,b),d)]
    return min(pairs,key=lambda pair:math.dist(*pair))


def segments(data,net):
    for i,r in enumerate(data.get('regions',[])):
        if r['net']==net:
            for ring in r['rings']:
                for a,b in zip(ring,ring[1:]+ring[:1]):
                    yield r['layer'],a,b,0,'填充轮廓',i
    for l in data['lines']:
        if l['net']==net:
            if type(l['width']) not in (int,float) or not math.isfinite(l['width']) or l['width']<=0:
                raise ValueError('走线宽度无效')
            yield l['layer'],(l['x1'],l['y1']),(l['x2'],l['y2']),l['width']/2,'走线',l['id']


def spacing(data,fb,sw):
    first,second = list(segments(data,fb)),list(segments(data,sw))
    if len(first)*len(second)>300000:
        return dict(reason='图元过多，暂停局部距离搜索')
    best = None
    for layer,a,b,r,kind,i in first:
        for other,c,d,s,kind2,j in second:
            if layer!=other or layer not in (1,2):
                continue
            p,q = closest(a,b,c,d)
            length = math.dist(p,q)
            gap = max(0,length-r-s)
            if best and best['mil']<=gap:
                continue
            u = [(y-x)/(length or 1) for x,y in zip(p,q)]
            if gap:
                p = [x+r*t for x,t in zip(p,u)]
                q = [y-s*t for y,t in zip(q,u)]
            else:
                p = q = [x+min(length,r)*t for x,t in zip(p,u)]
            best = dict(layer=layer,mil=gap,mm=gap*.0254,p=p,q=q,fb_kind=kind,sw_kind=kind2,fb_id=i,sw_id=j)
    return best or dict(reason='没有可比较的同层图元，需确认填充数据和走线')


def attach_spacing(data):
    for t,s in zip(data['stages'],data['review']['stages']):
        if s.get('upper'):
            s['spacing'] = spacing(data,s['fb'],t['switch'])
