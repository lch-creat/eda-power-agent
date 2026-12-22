"""Local DC trial on one planar conductor. Coordinates in mil, output normalized to 1 A."""
import math
import numpy as np
from scipy import ndimage, sparse
from scipy.sparse.linalg import spsolve


def require(condition, why):
    if not condition:
        raise ValueError(why)


def solve(mask, src, sink, pitch, rho, thickness_um):
    require(all(np.isfinite(v) and v > 0 for v in [pitch,rho,thickness_um]), 'material/grid')
    require(mask.dtype == src.dtype == sink.dtype == bool and mask.ndim==2 and
            mask.shape==src.shape==sink.shape and not np.any(src & sink), 'invalid masks')
    groups,_=ndimage.label(mask)
    labels=np.unique(groups[(src|sink)&mask])
    require(np.any(src&mask) and np.any(sink&mask) and len(labels)==1,'missing or disconnected contacts')
    active=groups==labels[0]
    ids=np.full(mask.shape,-1)
    ids[active]=np.arange(active.sum())
    u=[];v=[]
    for a,b in [(ids[:,:-1],ids[:,1:]),(ids[:-1],ids[1:])]:
        ok=(a>=0)&(b>=0)
        u.extend(a[ok]);v.extend(b[ok])
    u,v=np.array(u),np.array(v)
    n=int(active.sum())
    adj=sparse.csr_matrix((np.ones(len(u)),(u,v)),shape=(n,n))
    adj=adj+adj.T
    lap=sparse.diags(np.asarray(adj.sum(axis=1)).ravel())-adj
    fixed=(src|sink)[active]
    z=src[active].astype(float)
    if (~fixed).any():
        z[~fixed]=spsolve(lap[~fixed][:,~fixed],-(lap@z)[~fixed])
    flow=lap@z
    total=flow[src[active]].sum()
    require(np.isfinite(total) and total>0,'invalid transfer')
    balance=abs(flow[sink[active]].sum()/total+1)
    residual=np.max(abs(flow[~fixed]),initial=0)/total
    edge=(z[u]-z[v])/total
    sheet=rho/(thickness_um*1e-6)
    r=sheet/total
    loss=sheet*float(np.sum(edge**2))
    require(max(balance,residual,abs(loss/r-1))<1e-7,'current or power mismatch')
    # Average adjacent face currents for the displayed sheet current in A/mm.
    y,x=np.nonzero(active)
    j=[]
    for axis in (x,y):
        component=edge*(axis[v]-axis[u])
        j.append((np.bincount(u,component,minlength=n)+np.bincount(v,component,minlength=n))/(2*pitch*.0254))
    field=np.zeros((*mask.shape,2))
    field[active,0]=(1-z)*r*1e3
    field[active,1]=np.hypot(*j)
    return dict(r_mohm=r*1e3,loss_mw=loss*1e3,balance=balance,residual=residual,
                cells=n,ignored=int(mask.sum()-n)),active,field


def inside(X,Y,ring):
    require(len(ring)>=3 and np.isfinite(ring).all(),'bad ring')
    out=np.zeros_like(X,dtype=bool)
    a,b=ring[-1]
    for c,d in ring:
        if b!=d:
            out ^= ((Y>b)!=(Y>d)) & (X < a+(Y-b)*(c-a)/(d-b))
        a,b=c,d
    return out


def trial(board, overlay, net, source_id, hole_id, pitch, rho, thickness_um):
    require(overlay['scope']=='sampled_overlap_only' and overlay['pcb']==board['pcb']['uuid']
            and overlay['project']==board['project']['uuid'],'board identity')
    require(.5<=pitch<=4,'pitch')
    regions=[r for r in overlay['regions'] if r['net']==net and r['layer']==1]
    require(regions and all(r['rings'] for r in regions),'missing top fill')
    pads=[p for p in board['pads'] if p['net']==net]
    src,=[p for p in pads if p['id']==source_id and p['layer']==1 and p['pad'][0]=='RECT' and not p['hole']]
    dst,=[p for p in pads if p['id']==hole_id and p['layer']==12 and p['hole'] and p['hole'][0]=='ROUND']
    require(dst['hole'][1]>0,'drill')
    rects=[]
    for p in pads:
        if p['layer']!=1 or p['pad'][0]!='RECT' or p['hole']:continue
        require(p['rotation']%90==0 and min(p['pad'][1:3])>0 and not any(p['pad'][3:]),'unsupported pad')
        w,h=p['pad'][1:3]
        if p['rotation']%180:w,h=h,w
        rects.append((p,p['x']-w/2,p['y']-h/2,p['x']+w/2,p['y']+h/2))
    pts=np.array([q for r in regions for ring in r['rings'] for q in ring])
    lo=pts.min(axis=0);hi=pts.max(axis=0)
    for p,a,b,c,d in rects:
        if p==src or (c>=lo[0] and a<=hi[0] and d>=lo[1] and b<=hi[1]):
            lo=np.minimum(lo,[a,b]);hi=np.maximum(hi,[c,d])
    require(np.prod((hi-lo)/pitch+6)<250000,'grid too large')
    left,bottom=np.floor(lo)-2*pitch
    top=np.ceil(hi[1])+2*pitch
    X,Y=np.meshgrid(np.arange(left+pitch/2,hi[0]+pitch,pitch),np.arange(top-pitch/2,bottom,-pitch))
    copper=np.zeros(X.shape,bool)
    for region in regions:
        poly=np.zeros_like(copper)
        for ring in region['rings']:poly^=inside(X,Y,ring)
        copper|=poly
    start=np.zeros_like(copper)
    for p,a,b,c,d in rects:
        pad=(X>=a)&(X<c)&(Y>=b)&(Y<d)
        if p==src:
            require(np.any(pad&copper),'source does not overlap fill')
            start=pad
        copper|=pad
    for p in board['pads']+board['vias']:
        hole=p.get('hole')
        if not hole:continue
        if isinstance(hole,list):
            if hole[0]=='SLOT' and np.min(np.hypot(X-p['x'],Y-p['y']))>sum(hole[1:]):continue
            require(hole[0]=='ROUND','unsupported drill')
            hole=hole[1]
        require(hole>0,'invalid drill')
        copper&=(X-p['x'])**2+(Y-p['y'])**2>(hole/2)**2
    # Idealized contact on existing copper only; no fabricated annular pad.
    end=np.hypot(X-dst['x'],Y-dst['y'])<=dst['hole'][1]/2+6
    summary,active,field=solve(copper,start,end,pitch,rho,thickness_um)
    summary.update(left=left,top=top,pitch=pitch,source=[src['x'],src['y']],sink=[dst['x'],dst['y']],
                   sink_id=hole_id,net=net,source_id=source_id,contact_cells=int((end&active).sum()))
    return summary,active,field


if __name__=='__main__':
    import argparse,json
    from pathlib import Path
    from copper_view import build
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first',type=Path)
    parser.add_argument('second',type=Path)
    for field in ['net','source','sink']:
        parser.add_argument('--'+field,required=True)
    for field in ['scale','rho','thickness-um']:
        parser.add_argument('--'+field,required=True,type=float)
    args=parser.parse_args()
    try:
        board=json.loads(args.first.read_bytes())
        require(args.first.resolve()!=args.second.resolve() and
                board==json.loads(args.second.read_bytes()),'need two matching captures')
        overlay=build(board,args.scale)
        require(all(h['same'] for h in overlay['hits']),'foreign overlap')
        overlay.update(pcb=board['pcb']['uuid'],project=board['project']['uuid'])
        rows=[trial(board,overlay,args.net,args.source,args.sink,h,args.rho,args.thickness_um)[0]
              for h in (2,1,.75)]
        require(abs(rows[2]['r_mohm']/rows[1]['r_mohm']-1)<.05,'mesh sensitivity')
        print(json.dumps(dict(scope='TOP_FILL_TRIAL_ONLY',reference_a=1,rho=args.rho,
                              thickness_um=args.thickness_um,scale=args.scale,meshes=rows),allow_nan=False))
    except (ValueError,KeyError,TypeError,OSError,IndexError) as exc:
        parser.error(str(exc))
