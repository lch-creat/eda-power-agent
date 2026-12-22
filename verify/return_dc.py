"""Return-path scenario, fill-only copper, optional explicit plated-via assumptions."""
import numpy as np
from scipy import ndimage,sparse

from plane_dc import require


def raster(overlay,net,layer,x,y):
    out=np.zeros((len(y),len(x)),bool)
    for region in overlay['regions']:
        if region['net']!=net or region['layer']!=layer:continue
        poly=np.zeros_like(out)
        for ring in region['rings']:
            a,b=ring[-1]
            for c,d in ring:
                if b!=d:
                    rows=np.flatnonzero((b>y)!=(d>y))
                    stops=np.searchsorted(x,a+(y[rows]-b)*(c-a)/(d-b))
                    for row,n in zip(rows,stops):poly[row,:n]^=True
                a,b=c,d
        out|=poly
    return out


def geometry(board,overlay,net,pitch):
    require(overlay['pcb']==board['pcb']['uuid'] and overlay['project']==board['project']['uuid'],'identity')
    require(2<=pitch<=6,'pitch')
    pts=np.array([q for r in overlay['regions'] if r['net']==net for ring in r['rings'] for q in ring])
    left,bottom=np.floor(pts.min(axis=0))-pitch
    right,top=np.ceil(pts.max(axis=0))+pitch
    require((right-left)*(top-bottom)/pitch**2<1200000,'size')
    x=np.arange(left+pitch/2,right,pitch)
    y=np.arange(top-pitch/2,bottom,-pitch)
    masks=np.stack([raster(overlay,net,l,x,y) for l in (1,2)])
    X,Y=np.meshgrid(x,y)
    for pad in board['pads']:
        if pad['net']!=net or pad['layer'] not in (1,2) or pad['hole']:continue
        kind,w,h,*extra=pad['pad']
        if pad['rotation']%90 or min(w,h)<=0:continue
        if pad['rotation']%180:w,h=h,w
        dx,dy=abs(X-pad['x']),abs(Y-pad['y'])
        if kind=='OVAL':
            r=min(w,h)/2
            shape=(np.maximum(dx-w/2+r,0)**2+np.maximum(dy-h/2+r,0)**2)<=r*r
        elif kind=='RECT' and not any(extra):shape=(dx<=w/2)&(dy<=h/2)
        else:continue
        masks[pad['layer']-1]|=shape
    holes=np.zeros_like(X,bool)
    for obj in board['pads']+board['vias']:
        h=obj.get('hole')
        if not h:continue
        if isinstance(h,list):
            if h[0]=='SLOT':
                # Enclosing disk; exclude copper rather than assuming slot orientation.
                diameter=sum(h[1:])
            else:
                require(h[0]=='ROUND','drill')
                diameter=h[1]
        else:diameter=h
        require(diameter>0,'drill size')
        holes|=(X-obj['x'])**2+(Y-obj['y'])**2<=(diameter/2)**2
    masks[:,holes]=False
    return masks,X,Y,dict(left=left,top=top,pitch=pitch)


def terminal(board,net,X,Y,mask,ref):
    p,=[a for a in board['pads'] if a['id']==ref and a['net']==net]
    u,v=X-p['x'],Y-p['y']
    if p['layer']==12 and p['hole'][0]=='ROUND':
        r=p['hole'][1]/2
        area=(u*u+v*v>r*r)&(u*u+v*v<=(r+10)**2)
    else:
        require(p['layer']==1 and not p['hole'] and p['pad'][0]=='RECT' and p['rotation']%90==0,'contact')
        w,h=p['pad'][1:3]
        if p['rotation']%180:w,h=h,w
        area=(abs(u)<=w/2)&(abs(v)<=h/2)
    require(np.count_nonzero(area & mask)>=4,'not enough copper')
    return area&mask,[p['x'],p['y']]

def barrel(diameter_mil, length_mm, plating_um, rho):
    require(all(np.isfinite(q) and q>0 for q in (diameter_mil,length_mm,plating_um,rho)),'barrel dimensions')
    t=plating_um*1e-6
    return rho*length_mm*1e-3/(np.pi*t*(diameter_mil*25.4e-6+t))


def network(board,overlay,net,pitch,rho,thickness,length,plating,contacts):
    require(np.isfinite(thickness) and thickness>0 and np.isfinite(rho) and rho>0,'material')
    m,X,Y,meta=geometry(board,overlay,net,pitch)
    sheet=rho/(thickness*1e-6)
    nodes=np.full(m.shape,-1,dtype=int)
    nodes[m]=np.arange(m.sum())
    groups=ndimage.label(m[0])[0]
    probes={}
    for ref in contacts:
        mask,xy=terminal(board,net,X,Y,m[0],ref)
        labels=np.unique(groups[mask])
        require(len(labels)==1,'split contact')
        probes[ref]=(mask,xy,int(labels[0]))
    links=[]
    used=set()
    barrels=list(board['vias'])
    for obj in board['pads']:
        if (obj['net']==net and obj['layer']==12 and obj['metallization'] is True
                and obj['hole'] and obj['hole'][0]=='ROUND'):
            hole=obj['hole'][1]
            barrels.append(dict(obj,hole=hole,diameter=hole+20,viaType=0))
    taken=np.zeros_like(X,bool)
    for v in barrels:
        if v['net']!=net:continue
        require(v['viaType']==0 and v['diameter']>v['hole']>0 and v['id'] not in used,'unsupported via')
        used.add(v['id'])
        dist=(X-v['x'])**2+(Y-v['y'])**2
        land=(dist<=(v['diameter']/2)**2)&(dist>(v['hole']/2)**2)
        ends=[a[land & (a>=0)] for a in nodes]
        if any(len(t)<2 for t in ends):continue
        require(not (taken&land).any(),'overlapping contacts')
        taken|=land
        # Equipotential contact on each face of the via, joined by finite barrel resistance.
        for a in nodes:a[land & (a>=0)]=a[land & (a>=0)][0]
        links.append((v,ends[0][0],ends[1][0],barrel(v['hole'],length,plating,rho)))
    probes={k:(np.unique(nodes[0][mask]),pt,g) for k,(mask,pt,g) in probes.items()}
    us=[];vs=[]
    for a,b in [(nodes[:,:,:-1],nodes[:,:,1:]),(nodes[:,:-1],nodes[:,1:])]:
        ok=(a>=0)&(b>=0)&(a!=b)
        us.append(a[ok]);vs.append(b[ok])
    u=np.concatenate([*us,np.array([a for _,a,_,_ in links],int)])
    v=np.concatenate([*vs,np.array([b for _,_,b,_ in links],int)])
    g=np.ones(len(u))/sheet
    if links:g[-len(links):]=[1/r for _,_,_,r in links]
    n=int(m.sum())
    adj=sparse.csr_matrix((g,(u,v)),shape=(n,n))
    adj=adj+adj.T
    _,labels=sparse.csgraph.connected_components(adj,directed=False)
    which=np.unique(np.concatenate([labels[ids] for ids,_,_ in probes.values()]))
    require(len(which)==1,'return not connected')
    keep=labels==which[0]
    keep[probes[contacts[0]][0][0]]=False
    lap=sparse.diags(np.asarray(adj.sum(axis=1)).ravel())-adj
    from scipy.sparse.linalg import factorized
    solve=factorized(lap[keep][:,keep].tocsc())
    def evaluate(start,end,*,additional=(),details=False):
        """Unit current at start/end plus signed (start,end,amps) excitations."""
        _,axy,ga=probes[start];_,bxy,gb=probes[end]
        inj=np.zeros(n)
        for positive,negative,current in [(start,end,1.),*additional]:
            a=probes[positive][0];b=probes[negative][0]
            require(not np.intersect1d(a,b).size,'overlapping terminals')
            require(np.isfinite(current),'current')
            inj[a]+=current/len(a)
            inj[b]-=current/len(b)
        z=np.zeros(n);z[keep]=solve(inj[keep])
        res=float(np.max(abs(lap@z-inj)))
        r=float(z@inj)
        loss=float(np.sum((z[u]-z[v])**2*g))
        require(r>0 and res<1e-7 and abs(loss/r-1)<1e-7,'current or power mismatch')

        vias=[dict(id=t['id'],x=t['x'],y=t['y'],amps=float((z[i]-z[j])/rv)) for t,i,j,rv in links]
        field=np.zeros(m.shape)
        components=[]
        for axis in (1,2):
            A,B=(nodes[:,:-1],nodes[:,1:]) if axis==1 else (nodes[:,:,:-1],nodes[:,:,1:])
            val=np.where((A>=0)&(B>=0),(z[A]-z[B])/sheet,0)
            arr=np.zeros_like(field)
            if axis==1:arr[:,:-1]+=val;arr[:,1:]+=val
            else:arr[:,:,:-1]+=val;arr[:,:,1:]+=val
            vec=arr/(2*pitch*.0254)
            if details:components.append(vec)
            field+=vec**2
        result=dict(**meta,r_mohm=r*1000,start=start,end=end,source=axy,sink=bxy,vias=vias,
                    top_contiguous=ga==gb,residual=res,power_error=abs(loss/r-1))
        if details:
            # Uniform terminal injection and its dual (mean contact voltage).
            potentials={ref:float(z[idx].mean()*1000) for ref,(idx,_,_) in probes.items()}
            result['dissipation_mw']=result.pop('r_mohm')
            return result,m,np.stack(components),potentials
        require(not additional,'use details for multiport excitations')
        return result,m,np.sqrt(field)
    return evaluate

if __name__=='__main__':
    import argparse,json
    from pathlib import Path
    from copper_view import build
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('first',type=Path)
    ap.add_argument('second',type=Path)
    for field in ['net','lug','reference']:
        ap.add_argument('--'+field,required=True)
    for field in ['scale','rho','thickness-um','length-mm','plating-um']:
        ap.add_argument('--'+field,type=float,required=True)
    a=ap.parse_args()
    try:
        b=json.loads(a.first.read_bytes())
        require(a.first.resolve()!=a.second.resolve() and b==json.loads(a.second.read_bytes()),'matching captures required')
        o=build(b,a.scale)
        require(all(h['same'] for h in o['hits']),'foreign contact')
        o.update(project=b['project']['uuid'],pcb=b['pcb']['uuid'])
        rows=[]
        for h in [6,5,4]:
            rows.append(network(b,o,a.net,h,a.rho,a.thickness_um,a.length_mm,a.plating_um,
                                [a.lug,a.reference])(a.lug,a.reference)[0])
        require(max(abs(r['r_mohm']/rows[-1]['r_mohm']-1) for r in rows)<.05,'grid sensitivity')
        print(json.dumps(dict(scope='RETURN_TRIAL_ONLY',current_a=1,meshes=rows,rho=a.rho,
                              length_mm=a.length_mm,plating_um=a.plating_um,thickness_um=a.thickness_um),
                         allow_nan=False))
    except (ValueError,KeyError,OSError,RuntimeError,IndexError,TypeError) as exc:
        ap.error(str(exc))
