"""Two independent regulated outputs sharing a linear resistive return plane."""
import argparse
import base64
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from copper_view import build
from plane_dc import require, trial
from return_dc import network


def validate(board, spec):
    def positive(x):
        return type(x) in (int,float) and math.isfinite(x) and x>0
    for k in ('scale','rho','copper_um','length_mm','plating_um'):
        require(positive(spec[k]),k)
    cov=board['liveCoverage']
    require(board['liveRead'] is True and len(board['pcbs'])==1 and
            board['pcb']['parentProjectUuid']==board['project']['uuid'] and
            board['pcbs'][0]['uuid']==board['pcb']['uuid'],'invalid capture identity')
    require(set(cov['unsupported'])<={'Pour','Poured'} and
            all(cov['counts'][k]==0 for k in ('Arc','Fill','Region')),'unmodeled board geometry')
    require(isinstance(spec['ground'],str) and spec['ground'].strip(),'ground name')
    rails=spec['rails']
    require(isinstance(rails,list) and isinstance(spec['lugs'],list) and len(rails)==2 and 2<=len(spec['lugs'])<=6,'two rails and 2 to 6 ground choices required')
    require(len({spec['ground'],*(r['net'] for r in rails)})==3,'distinct rails required')
    index={a['id']:a for a in board['pads']}
    require(len(index)==len(board['pads']),'ambiguous pads')
    used=set()
    def match(key,net):
        require(key not in used and key in index and net and index[key]['net']==net,'pad mismatch')
        used.add(key)
    for lug in spec['lugs']:
        match(lug,spec['ground'])
        require(index[lug]['layer']==12 and index[lug]['metallization'] is True,'ground lug')
    for r in rails:
        require(positive(r['source_v']) and r['source_v']<=100 and
                type(r['amps']) in (int,float) and 0<=r['amps']<=10,'scenario')
        require(isinstance(r['net'],str) and r['net'].strip(),'rail name')
        limits=r.get('limits_v')
        if limits is not None:
            require(isinstance(limits,list) and len(limits)==2 and all(positive(x) for x in limits)
                    and limits[0]<=limits[1]<=100,'limits_v')
        if r.get('max_a') is not None:
            require(positive(r['max_a']) and r['max_a']<=100,'max_a')
        match(r['positive'],r['net'])
        match(r['out'],r['net'])
        match(r['reference'],spec['ground'])
        require(index[r['reference']]['layer']==1 and index[r['out']]['metallization'] is True,
                'reference must be top; output hole must be plated')


def package_field(m,vec):
    # Quantization is display only. Preserve sign for vector superposition.
    peak=float(np.max(abs(vec)))
    require(peak>0,'empty field')
    signed=np.sign(vec)*np.sqrt(abs(vec)/peak)
    raw=np.where(m[None,:,:,:],128+np.rint(signed*127),0).astype('uint8')
    return dict(height=m.shape[1],width=m.shape[2],peak=peak,
                raw=base64.b64encode(raw.tobytes()).decode('ascii'))


def combine(ev,ports,export=False):
    basis=[]
    fields=[]
    for pair in ports:
        row,mask,vec,pot=ev(*pair,details=True)
        trans=[pot[a]-pot[b] for a,b in ports]
        require(abs(trans[len(basis)]-row['dissipation_mw'])<1e-6,'self response')
        item=dict(transfer=trans,top=row['top_contiguous'],source=row['source'],sink=row['sink'])
        if export:
            item.update(vias=row['vias'],field=package_field(mask,vec))
        basis.append(item)
        fields.append(vec)
    checks=[]
    count=len(ports)//2
    for i in range(count):
        for j in range(count,2*count):
            a,b=basis[i]['transfer'],basis[j]['transfer']
            mutual=a[j]
            require(abs(mutual-b[i])<1e-6 and mutual**2<=a[i]*b[j]+1e-7,'reciprocity or passivity')
            # Independent RHS, intentionally unequal currents.
            k=.73
            row,_,direct,pot=ev(*ports[i],additional=[(*ports[j],k)],details=True)
            err=max(abs(pot[c]-pot[d]-a[l]-k*b[l]) for l,(c,d) in enumerate(ports))
            vector_error=float(np.max(abs(direct-fields[i]-k*fields[j])))
            require(err<1e-6 and vector_error<1e-6,'superposition')
            require(abs(row['dissipation_mw']-(a[i]+2*k*mutual+k*k*b[j]))<1e-6,'combined loss')
            checks.append(dict(pair=[i,j],mutual=mutual,voltage_error_mv=err,
                               vector_error=vector_error,kcl=row['residual']))
    return basis,checks


def analyze(board,spec):
    validate(board,spec)
    o=build(board,spec['scale'])
    require(all(h['same'] for h in o['hits']),'foreign contact')
    o.update(project=board['project']['uuid'],pcb=board['pcb']['uuid'])
    rails=spec['rails']
    forward=[]
    for r in rails:
        values=[trial(board,o,r['net'],r['positive'],r['out'],h,spec['rho'],spec['copper_um'])[0]['r_mohm']
                for h in (2,1,.75)]
        require(max(abs(x/values[1]-1) for x in values)<.05,'forward sensitivity')
        forward.append(values)
    ports=[(g,r['reference']) for r in rails for g in spec['lugs']]
    contacts=spec['lugs']+[r['reference'] for r in rails]
    meshes=[]
    for h in (6,5,4):
        ev=network(board,o,spec['ground'],h,spec['rho'],spec['copper_um'],spec['length_mm'],
                   spec['plating_um'],contacts)
        basis,checks=combine(ev,ports,h==4)
        meshes.append(dict(pitch=h,checks=checks,matrix=[b['transfer'] for b in basis]))
        del ev
    for i in range(len(ports)):
        require(max(abs(mesh['matrix'][i][i]/basis[i]['transfer'][i]-1)
                    for mesh in meshes)<.05,'return sensitivity')
    clean={k:spec[k] for k in ('scale','rho','copper_um','length_mm','plating_um','ground','lugs')}
    clean['rails']=[{k:r[k] for k in ('net','positive','reference','out','source_v','amps','limits_v','max_a') if k in r} for r in rails]
    return dict(scope='DUAL_DC_TRIAL',spec=clean,forward=forward,meshes=meshes,basis=basis,
                origin=geometry_origin(o,spec['ground']))


def geometry_origin(o,net):
    pts=np.array([q for r in o['regions'] if r['net']==net for ring in r['rings'] for q in ring])
    return [float(np.floor(pts[:,0].min())-4),float(np.ceil(pts[:,1].max())+4)]


def budget(forward, matrix, rails, choices, vary, windows, caps):
    """Voltages at the two load ports and the feasible on-interval in amperes."""
    require(vary in (0,1) and len(choices)==2 and all(type(x) is int and 0<=x<len(matrix)//2 for x in choices),'selectors')
    indices=[choices[0],choices[1]+len(matrix)//2]
    lo,hi=0.,math.inf
    constraints=[]
    rows=[]
    feasible=True
    for k,rail in enumerate(rails):
        i,j=indices[k],indices[1-k]
        self_r=matrix[i][i]+forward[k][1]
        cross=matrix[i][j]
        own=rail['amps']*self_r
        other=rails[1-k]['amps']*cross
        terminal=rail['source_v']-(own+other)/1000
        rows.append(dict(terminal_v=terminal,own_mv=own,change_mv=-other))
        lim=windows[k]
        if lim is not None:
            lower,upper=lim
            require(0<lower<=upper<=100,'limits')
            fixed,coef=(other,self_r) if k==vary else (own,cross)
            zero=rail['source_v']*1000-fixed
            for sign,value,tag in [(1,lower,'min_v'),(-1,upper,'max_v')]:
                a=coef*sign
                b=(zero-value*1000)*sign
                if abs(a)<1e-12:
                    if b < -1e-9:feasible=False
                    continue
                bound=b/a
                if a>0:
                    hi=min(hi,bound)
                    constraints.append((bound,[k,tag]))
                else:lo=max(lo,bound)
        if caps[k] is not None:
            require(0<caps[k]<=100,'current limit')
            if k==vary:
                hi=min(hi,caps[k])
                constraints.append((caps[k],[k,'amps']))
            elif rail['amps']>caps[k]:feasible=False
    feasible=feasible and hi>=lo-1e-10 and hi>=0
    now=rails[vary]['amps']
    valid=feasible and lo-1e-10<=now<=hi+1e-10
    if rails[1-vary]['amps']==0:
        return dict(rows=rows,status='OTHER_OFF',additional_a=None)
    if any(x is None for x in windows):
        return dict(rows=rows,status='WINDOWS_REQUIRED',additional_a=None)
    return dict(rows=rows,status='CONDITIONAL',feasible=feasible,inside=valid,
                minimum_a=lo if feasible else None,maximum_a=hi if feasible and math.isfinite(hi) else None,
                additional_a=max(0,hi-now) if valid and math.isfinite(hi) else None,
                binding=[label for bound,label in constraints if feasible and abs(hi-bound)<1e-9])


def scenarios(result):
    rails=result['spec']['rails']
    limits=[r.get('limits_v') for r in rails]
    caps=[r.get('max_a') for r in rails]
    count=len(result['spec']['lugs'])
    return [dict(lugs=[result['spec']['lugs'][i] for i in pair],
                 targets=[budget(result['forward'],result['meshes'][-1]['matrix'],rails,pair,t,limits,caps)
                          for t in range(2)]) for pair in ((a,b) for a in range(count) for b in range(count))]


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ['first','second','config','out']:
        ap.add_argument(k,type=Path)
    a=ap.parse_args()
    try:
        raw=a.first.read_bytes()
        b=json.loads(raw)
        require(a.first.resolve()!=a.second.resolve() and b==json.loads(a.second.read_bytes()),'capture mismatch')
        cfg=json.loads(a.config.read_bytes())
        require(cfg.get('snapshot_sha256')==hashlib.sha256(raw).hexdigest(),
                'snapshot changed; confirm endpoints and conditions again')
        result=analyze(b,cfg)
        result['snapshot_sha256']=hashlib.sha256(raw).hexdigest()
        result['cases']=scenarios(result)
        from dual_report import standalone
        report=standalone(result)

        html=a.out.with_suffix('.html')
        require(a.out.suffix.lower()=='.json' and not html.exists(),'choose new json and html paths')
        with a.out.open('x',encoding='utf8') as f:
            json.dump(result,f,allow_nan=False)
        with html.open('x',encoding='utf8') as f:
            f.write(report)
        print(json.dumps(result['cases']))
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError,OSError,IndexError,RuntimeError) as e:
        ap.error(str(e))


if __name__=='__main__':
    main()
