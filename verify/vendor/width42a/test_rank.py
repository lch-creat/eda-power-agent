"""Offline regression only. Argument = 02_案例B正式报告 directory."""
import pathlib,json,sys,copy,hashlib
from rank_width import rank
d=pathlib.Path(__file__).resolve().parent
c=pathlib.Path(sys.argv[1])
raw=(c/'snapshot.json').read_bytes()
r=json.loads((c/'result.json').read_bytes())
p=json.loads((d/'policy.json').read_bytes())
q=rank(raw,r,p)
assert q['status']=='PREVIEW_ONLY' and not q['write_authorized']
best=q['options'][0]
assert len(best['edits'])==2 and abs(best['worst_margin_mv']-6)<1e-8
assert rank(raw,r,dict(p,max_edits=1))['status']=='NO_MATCH_IN_GRID'
assert rank(raw,r,dict(p,protected_ids=[best['edits'][0]['id']]))['status']=='NO_MATCH_IN_GRID'
s=json.loads(raw);uid=best['edits'][0]['id']
next(l for l in s['lines'] if l['id']==uid)['locked']=True
locked=json.dumps(s).encode()
t=copy.deepcopy(r)
for b in [t['input'],t['voltage_assessment']['binding']]:b['snapshot_sha256']=hashlib.sha256(locked).hexdigest()
assert rank(locked,t,p)['status']=='NO_MATCH_IN_GRID'
for k in ('sha','cap','partial','limit'):
 t=copy.deepcopy(r)
 if k=='sha':t['input']['snapshot_sha256']='x'
 if k=='cap':t['voltage_assessment']['spec']['source_max_a']=1.8
 if k=='partial':t['status']='partial'
 if k=='limit':t['voltage_assessment']['spec']['edge_max_a']={'NE0005':1}
 try:rank(raw,t,p)
 except ValueError:continue
 raise AssertionError(k)
print("8 offline checks OK")
