"""Read-only ranking of widening hypotheses for complete single-source tree reports.
No EDA commands. Output is never permission to write. Python 3.9+.
"""
import hashlib,itertools,json,math,pathlib,sys

def require(condition,reason):
    if not condition:
        raise ValueError(reason)

def num(v,positive=False):
    require(type(v) in (float,int) and math.isfinite(v) and (v>0 if positive else v>=0),'invalid numeric field')
    return v

def rank(raw,r,policy):
    s=json.loads(raw.decode('utf-8-sig'))
    sha=hashlib.sha256(raw).hexdigest()
    a=r['voltage_assessment']; spec=a['spec']
    require(r['status']=='ok' and a['status']=='COMPUTED' and s['ok'] is True and s['errors']==[] and s['docReady'] is True,'incomplete analysis')
    require(spec['feedback']==r['config']['feedback']['method'] and spec['feedback'] in ['none','local_pad'],'feedback')
    for b in (r['input'],a['binding']):
        require(b['snapshot_sha256']==sha and all(s[k]['uuid'] and s[k]['uuid']==b[k]['uuid'] for k in ('project','pcb')),'snapshot mismatch')
    lo,hi=[num(x,True) for x in spec['source_v']]
    require(lo<=hi,'source window')
    margin=num(policy['reserve_mv'])
    sizes=sorted(set(num(v,True) for v in policy['widths_mil']))
    cap=num(policy['max_width_mil'],True)
    require(sizes and sizes[-1]<=cap and type(policy['max_edits']) is int and policy['max_edits'] in (1,2),'bad policy')
    lines={x['id']:x for x in s['lines']}
    require(len(lines)==len(s['lines']),'duplicate primitive')
    deny=set(policy['protected_ids'])
    require(deny<=lines.keys(),'unknown protected primitive')
    groups={}; ids=set()
    sheet=num(r['parameters']['sheet_resistance_mOhm_per_sq'],True)
    for tree in r['trees'].values():
        require(tree['status']=='ok','partial tree')
        for e in tree['edges']:
            require(e['kind']=='line' and e['resistance_complete'] is True,'unsupported object')
            uid=e['primitive_id'];l=lines[uid]
            require(e['id'] not in ids and e['layer']==l['layer'] and e['net']==l['net'] and e['width_mil']==num(l['width'],True),'edge mismatch')
            ids.add(e['id'])
            require(math.isclose(num(e['resistance_mOhm'],True),sheet*num(e['length_mil'],True)/l['width'],abs_tol=1e-7),'R mismatch')
            groups.setdefault(uid,[]).append(e)
    for uid,edges in groups.items():
        l=lines[uid]
        require(math.isclose(sum(e['length_mil'] for e in edges),math.hypot(l['x1']-l['x2'],l['y1']-l['y2']),abs_tol=1e-5),'partial primitive')
    cases={c['name']:c['currents_A'] for c in r['config']['conditions']}
    require(cases and set(cases)==set(a['cases']),'case mismatch')
    scenarios=[]
    for k,amps in cases.items():
        require(set(amps)==set(spec['limits_v']),'load mismatch')
        for v in amps.values():num(v)
        if spec.get('source_max_a') is not None:
            require(sum(amps.values())<=num(spec['source_max_a'])+1e-12,'source overloaded')
        caps=spec.get('edge_max_a') or {}
        require(set(caps)<=ids,'edge cap mismatch')
        for edges in groups.values():
            for e in edges:
                current=sum(amps[j] for j in e['served_loads'])
                if e['id'] in caps:require(current<=num(caps[e['id']])+1e-12,'edge overloaded')
        for j,i in amps.items():
            if i==0:continue
            terms={}
            for uid,edges in groups.items():
                terms[uid]=sum(e['resistance_mOhm']*sum(amps[h] for h in e['served_loads']) for e in edges if j in e['served_loads'])
            vmin,vmax=[num(v,True) for v in spec['limits_v'][j]]
            require(vmin<=vmax,'voltage window')
            ld=a['cases'][k]['loads'][j]
            require(ld['enabled'] and abs(sum(terms.values())-ld['drop_mv'])<1e-6,'baseline mismatch')
            scenarios.append((k,j,vmin,vmax,terms))
    require(scenarios,'no enabled loads')
    def assess(changes):
        rows=[]
        for k,j,vmin,vmax,terms in scenarios:
            drop=math.fsum(d*lines[uid]['width']/changes[uid] if uid in changes else d for uid,d in terms.items())
            low=lo-drop/1000;high=hi-drop/1000
            rows.append(dict(case=k,load=j,low_v=low,high_v=high,margin_mv=1000*min(low-vmin,vmax-high)))
        return min(t['margin_mv'] for t in rows),rows
    start,before=assess({})
    base=dict(snapshot_sha256=sha,project=s['project']['uuid'],pcb=s['pcb']['uuid'],before=before,
              required_margin_mv=margin,geometry_checked=False,write_authorized=False)
    if start>=margin-1e-8:return dict(base,status='NO_CHANGE',options=[])
    choices={}
    for uid in groups:
        l=lines[uid]
        if uid not in deny and l.get('locked') is False:
            opts=[x for x in sizes if x>l['width']]
            if opts:choices[uid]=opts
    n=sum(map(len,choices.values()))
    count=n+((n*n-sum(len(v)**2 for v in choices.values()))//2 if policy['max_edits']==2 else 0)
    require(count<=50000,'reduce candidate set')
    best=[];tested=0
    for size in range(1,policy['max_edits']+1):
        for us in itertools.combinations(sorted(choices),size):
            for widths in itertools.product(*(choices[u] for u in us)):
                tested+=1;worst,rows=assess(dict(zip(us,widths)))
                if worst<margin-1e-8:continue
                edits=[dict(id=u,edge_ids=[e['id'] for e in groups[u]],net=lines[u]['net'],layer=lines[u]['layer'],
                            was_mil=lines[u]['width'],target_mil=w) for u,w in zip(us,widths)]
                cost=sum((w-lines[u]['width'])*sum(e['length_mil'] for e in groups[u]) for u,w in zip(us,widths))
                best.append(dict(edits=edits,added_strip_mil2=cost,worst_margin_mv=worst,after=rows))
                best.sort(key=lambda x:(x['added_strip_mil2'],-x['worst_margin_mv']))
                del best[5:]
        if best:break
    return dict(base,status='PREVIEW_ONLY' if best else 'NO_MATCH_IN_GRID',tested=tested,options=best)

if __name__=='__main__':
    try:
        raw,r,p=[pathlib.Path(f).read_bytes() for f in sys.argv[1:]]
        result=rank(raw,json.loads(r),json.loads(p))
        print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError,OSError) as err:
        print(json.dumps(dict(status='BLOCKED',reason=str(err),write_authorized=False)))
        sys.exit(2)
