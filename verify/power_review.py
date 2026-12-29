"""Evidence-bound component and feedback review on topology.describe output."""
import json
import math
import re
from pathlib import Path

CAT = json.loads((Path(__file__).resolve().parents[1]/'design/review_catalog.json').read_bytes())
from buck_select import review_profiles
CAT['chips'].update(review_profiles())
SCALE = {'p':1e-12,'n':1e-9,'u':1e-6,'m':1e-3,'':1,'R':1,'k':1e3,'K':1e3,'M':1e6}


def value(kind, raw):
    if not isinstance(raw, str):
        return None
    s = raw.strip().replace('µ','u').replace('μ','u')
    pattern = {'R':r'(\d+(?:\.\d+)?)\s*([mRkKM]?)(?:Ω|ohms?)?',
               'C':r'(\d+(?:\.\d+)?)\s*([pnum]?)F',
               'L':r'(\d+(?:\.\d+)?)\s*([pnum]?)H'}[kind]
    a = re.fullmatch(pattern, s)
    if a:
        n = float(a[1])*SCALE[a[2]]
    elif kind == 'R' and (a := re.fullmatch(r'(\d+)([RKkM])(\d+)Ω?', s)):
        n = float(a[1]+'.'+a[3])*SCALE[a[2]]
    else:
        return None
    return n if math.isfinite(n) else None


def compare(ref, item):
    model = item.get('m') or ''
    raw = item.get('v') or ''
    entry = CAT['parts'].get(model, {})
    a, b = (value(ref[0], v) for v in (raw, entry.get('value')))
    state = 'unknown' if None in (a,b) else 'match' if math.isclose(a,b) else 'mismatch'
    return dict(ref=ref, model=model, label=raw, catalog=entry.get('value'), url=entry.get('url'),
                label_si=a, catalog_si=b, state=state)


def divider(net, stage, ground, parts, rows, extra):
    """Walk from FB to both rails. Any extra terminal at an internal node is ambiguous."""
    destinations = {stage['output'],ground}
    arms = {}
    seen = set()
    if not net or net in destinations | {stage['source'], stage['switch']}:
        return
    def terminals(n):
        return [r for r,p in parts.items() for x in p.values() if x == n]
    start = terminals(net)
    # An ideal feed-forward capacitor across the entire upper arm is open at DC.
    bypass=[r for r in start if r in rows and r.startswith('C') and len(parts[r])==2 and
            set(parts[r].values())=={net,stage['output']} and
            rows[r]['label_si'] is not None and rows[r]['label_si']>0]
    start=[r for r in start if r not in bypass]
    if len(start)!=3 or stage['chip'] not in start:
        return
    for first in (r for r in start if r!=stage['chip']):
        path, r, n = [], first, net
        while True:
            if r in seen or r not in rows or not r.startswith('R') or len(parts[r])!=2:
                return
            path.append(r)
            seen.add(r)
            other = set(parts[r].values())-{n,''}
            if len(other)!=1:
                return
            n = other.pop()
            if n in destinations:
                arms[n] = path
                break
            if n in (stage['source'],stage['switch']):
                return
            adjacent = terminals(n)
            if len(adjacent)!=2:
                return
            adjacent.remove(r)
            r = adjacent[0]
    internal = {v for r in seen for v in parts[r].values()} - destinations
    if set(arms)!=destinations or internal & extra:
        return
    return arms[stage['output']],arms[ground],sorted(bypass)


def estimate(upper, lower, rows, key, vref):
    vals = [rows[r][key] for r in upper+lower]
    if any(v is None or v <= 0 for v in vals):
        return
    hi,lo = sum(vals[:len(upper)]),sum(vals[len(upper):])
    volts = vref*(1+hi/lo)
    if all(map(math.isfinite,(hi,lo,volts))):
        return dict(upper_ohm=hi, lower_ohm=lo, volts=volts)


def review(board, topology, page):
    parts,ground = topology['parts'],topology['ground']
    items = {a['ref']:a for a in page['parts']} if page else {}
    rows = {r:compare(r,items.get(r,{})) for r in sorted(parts) if re.fullmatch('[RCL][0-9]+',r)}
    from loop_candidates import groups
    pads=groups(board)
    extra = {p['net'] for p in board['pads'] if p['id'] not in board['owners']}
    stages = []
    for t in topology['stages']:
        chip = t['chip']
        m = items.get(chip,{}).get('m')
        c = CAT['chips'].get(m) or topology.get('custom_roles',{}).get(chip)
        s = dict(chip=chip, model=m, distances=[], boot=[], state='缺少同版原理图' if not page else '芯片型号未收录')
        stages.append(s)
        if not c:
            continue
        pin = parts[chip]
        if c['kind']!=t['kind'] or any(pin.get(c[k])!=n for k,n in
                [('vin',t['source']),('gnd',ground),('sw',t['switch'])]) or c['fb'] not in pin:
            s['state']='功能脚与候选拓扑不符'
            continue
        fb = pin[c['fb']]
        s.update(source=c, fb=fb, state='反馈连接不唯一或不支持')
        def distance(tag, key, ref, net):
            aa=pads[chip,c[key]]
            bb=[p for k,n in parts[ref].items() if n==net for p in pads[ref,k]]
            if len(aa)!=1 or len(bb)!=1:
                s.setdefault('skipped_distances',[]).append(dict(tag=tag,ref=ref))
                return
            a,b=aa[0],bb[0]
            mm = math.hypot(a['x']-b['x'],a['y']-b['y'])*.0254
            s['distances'].append(dict(tag=tag,ref=ref,a=a['id'],b=b['id'],mm=mm,net=net))
        for r in t['cin']:
            if len(parts[r])==2 and set(parts[r].values())=={t['source'],ground}:
                distance('VIN 旁路','vin',r,t['source'])
                distance('地回路','gnd',r,ground)
        if 'boot' in c and pin.get(c['boot']) and pin[c['boot']]!=t['switch']:
            for r in rows:
                if r.startswith('C') and len(parts[r])==2 and set(parts[r].values())=={pin[c['boot']],t['switch']}:
                    s['boot'].append(r)
                    distance('自举 BOOT','boot',r,pin[c['boot']])
                    distance('自举 PH','sw',r,t['switch'])
        if 'boot_value' in c:
            expected = value('C',c['boot_value'])
            s['boot_check'] = {}
            for key in ('label_si','catalog_si'):
                values = [rows[r][key] for r in s['boot']]
                total = sum(values) if values and None not in values else None
                s['boot_check'][key] = dict(farads=total, matches=None if total is None else math.isclose(total,expected))
        arms = divider(fb,t,ground,parts,rows,extra)
        if not arms:
            continue
        hi,lo,bypass = arms
        if bypass:s['feedforward']=bypass
        for r in (hi[0],lo[0]):
            distance('反馈 FB','fb',r,fb)
        a,b = (estimate(hi,lo,rows,key,c['vref']) for key in ('label_si','catalog_si'))
        changed = None if not (a and b) else not math.isclose(a['volts'],b['volts'])
        s.update(state='已识别', upper=hi, lower=lo, label=a, catalog=b, changed=changed)
    return dict(components=rows, stages=stages, has_sheet=bool(page),
                scope='标称分压推算，未验证装配、容差、输入范围和稳压工况。距离为 PCB 焊盘中心平面直距。')
