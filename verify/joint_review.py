"""VoltReach TPS54302 read-only review. Put next to verify/buck.py, power_tree.py."""
import argparse, json, re, math, hashlib, html
from pathlib import Path
import buck, power_tree

def require(test,why):
    if not test: raise ValueError(why)

def num(x,zero=False):
    require(type(x) in (int,float) and math.isfinite(x) and (x>=0 if zero else x>0),f'无效数值 {x!r}')
    return x

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def parse(text):
    """Protel2 as exported by JLCEDA Pro. Keep unconnected pins distinct."""
    text=text.replace('\r','')
    require('PROTEL NETLIST 2.0' in text,'需要 Protel2 网表')
    parts,nets={},{}
    for block in re.findall(r'(?ms)^\[\s*\n(.*?)^\]',text):
        fields=block.splitlines()
        ref=fields[fields.index('DESIGNATOR')+1].strip()
        require(ref and ref not in parts,'位号缺失或重复')
        parts[ref]=fields[fields.index('Value')+1].strip() if 'Value' in fields else ''
    for block in re.findall(r'(?ms)^\(\s*\n(.*?)^\)',text):
        net,*pins=block.strip().splitlines()
        for line in pins:
            ref,pin=line.split()[0].rsplit('-',1)
            key=ref+'.'+pin
            require(ref in parts and key not in nets,'未知或重复引脚 '+key)
            nets[key]=net.strip()
    require(parts and nets,'未识别元件或网络')
    return parts,nets

def units(value,kind):
    pat={'R':r'([\d.]+)\s*([kKM]?)\s*(?:Ω|ohm)?','L':r'([\d.]+)\s*([unpμµm]?)H','C':r'([\d.]+)\s*([unpμµm]?)F'}[kind]
    m=re.match('^'+pat+r'(?=\s|±|$)',value)
    require(m,'不能解析数值 '+value)
    x=num(float(m[1]))*{'':1,'k':1e3,'K':1e3,'M':1e6,'u':1e-6,'μ':1e-6,'µ':1e-6,'n':1e-9,'p':1e-12,'m':1e-3}[m[2]]
    t=re.search(r'±\s*([\d.]+)\s*%',value)
    tol=num(float(t[1]),True)/100 if t else None
    require(tol is None or tol<1,'公差超范围')
    return x,tol

def roles(parts,nets,cfg):
    u=cfg['controller']
    require(parts[u] in ('TPS54302DDCR','TPS54302DDCT','TPS54302'),'仅支持指定的 TPS54302 六脚降压电路')
    def pin(ref,i):return nets.get(ref+'.'+str(i))
    g,sw,vin,fb,en,boot=[pin(u,i) for i in range(1,7)]
    require(all((g,sw,vin,fb,boot)) and len({g,sw,vin,fb,boot})==5,'U 的必需引脚缺失或不同功能网被合并')
    require(en is None,'本版只核验 EN 有意悬空的结构，外部使能需另审')
    require(cfg.get('en_intentionally_open') is True,'请明确确认 EN 有意悬空')
    def find(kind,n1,n2):
        return [ref for ref in parts if ref.startswith(kind) and {pin(ref,1),pin(ref,2)}=={n1,n2}]
    def one(seq,label):
        require(len(seq)==1,label+' 未找到唯一器件，请复核接线与拓扑');return seq[0]
    l=one([ref for ref in parts if ref.startswith('L') and sw in (pin(ref,1),pin(ref,2))],'SW 输出电感')
    out=pin(l,2 if pin(l,1)==sw else 1)
    require(out and out not in (g,vin,fb,sw,boot),'电感输出网络无效')
    top=one(find('R',out,fb),'FB 上臂')
    bot=one(find('R',fb,g),'FB 下臂')
    ci,co=find('C',vin,g),find('C',out,g)
    require(ci and co,'输入或输出电容缺失，或未接至指定 GND')
    cb=one(find('C',boot,sw),'BOOT–SW 自举电容')
    require({key.split('.')[0] for key,v in nets.items() if v==fb}=={top,bot,u},'FB 有附加支路，需核实分压模型')
    require({key.split('.')[0] for key,v in nets.items() if v==boot}=={cb,u},'BOOT 有附加支路')
    def ref(r,n):return r+'.'+str(1 if pin(r,1)==n else 2)
    endpoints=cfg['loads']
    require(all(isinstance(j['id'],str) and j['id'].strip() for j in endpoints),'缺少负载名')
    require(len({j['positive'] for j in endpoints})==len(endpoints),'请区分各路负载正端')
    require(len(endpoints)==2 and len({j['id'] for j in endpoints})==2,'需要两个不同负载')
    for j in endpoints:
        require(j['id']!='__sense' and nets.get(j['positive'])==out and nets.get(j['negative'])==g,'负载极性或网络不符')
    return dict(u=u,l=l,rt=top,rb=bot,ci=ci,co=co,cb=cb,g=g,sw=sw,fb=fb,vin=vin,out=out,
        sense=ref(top,out),sense_g=ref(bot,g),power=ref(l,out),ground=u+'.1',
        input_pairs=[[ref(r,vin),ref(r,g)] for r in ci])

def bind(s,parts,nets,role):
    require(s['ok'] is True and s['errors']==[] and s['docReady'] is True,'不完整的 PCB 采集')
    require(len(s['pcbs'])==1 and s['pcbs'][0]['uuid']==s['pcb']['uuid'],'PCB 不唯一')
    cs=s['components']
    refs={v['designator']:v for v in cs}
    require(len(refs)==len(cs),'重复 PCB 位号')
    pads={}
    for p in s['pads']:
        owners=[c for c in cs if p['id'].startswith(c['id'])]
        require(len(owners)==1,'焊盘归属不唯一')
        k=owners[0]['designator']+'.'+str(p['padNumber'])
        require(k not in pads,'多焊盘映射未支持')
        pads[k]=p
    for key,n in nets.items():
        require(key in pads and pads[key]['net']==n,'网表与 PCB 不符 '+key)
    for k,p in pads.items():
        require((p.get('net') or '')==nets.get(k,''),'PCB 存在额外连接 '+k)
    for ref in [role[k] for k in ('u','rt','rb','l','cb')]+role['ci']+role['co']:
        require(refs[ref]['name']==parts[ref],'PCB 与原理图参数不一致 '+ref)
    require(role['u']+'.5' in pads,'缺少 EN 焊盘')
    return pads

def layout(s,r,pads):
    def xy(p):return pads[p]['x'],pads[p]['y']
    def tracks(n):return [l for l in s['lines'] if l['net']==n]
    def length(t):return math.hypot(t['x1']-t['x2'],t['y1']-t['y2'])
    def dist(a,b):
        return power_tree._seg_seg_dist(*[v[k] for v in (a,b) for k in ('x1','y1','x2','y2')])
    fb,sw=tracks(r['fb']),tracks(r['sw'])
    require(fb and sw,'缺少 FB 或 SW 走线')
    pairs=[(dist(a,b)-(a['width']+b['width'])/2,a['id'],b['id']) for a in fb for b in sw if a['layer']==b['layer']]
    close=min(pairs) if pairs else None
    rows=[]
    for p,n in r['input_pairs']:
        rows.append(dict(pin=p,vin_distance_mil=math.dist(xy(p),xy(r['u']+'.3')),gnd_distance_mil=math.dist(xy(n),xy(r['ground']))))
    return dict(input_caps=rows,fb_length_mil=sum(map(length,fb)),sw_length_mil=sum(map(length,sw)),
        sw_strip_mil2=sum(length(t)*num(t['width']) for t in sw),
        nearest_fb_sw_mil=close[0] if close else None,nearest_ids=list(close[1:]) if close else [],
        gnd_vias=sum(v['net']==r['g'] for v in s['vias']),basis='TI §7.4.1 p.21；走线长度合计，SW 条带面积不去交叠，不含焊盘。间距仅检查同层直线段。未判 EMI、过孔数量是否足够或开关回路面积。')

def electrical(parts,r,cfg,chip):
    par=chip['parameters'];vin=num(cfg['vin_v'])
    require(chip['model'].upper()=='TPS54302','芯片库不匹配')
    top,tt=units(parts[r['rt']],'R');bottom,tb=units(parts[r['rb']],'R')
    L,lt=units(parts[r['l']],'L')
    checks=[]
    def item(ref,metric,margin,unit,evidence):
        checks.append(dict(ref=ref,metric=metric,margin=margin,unit=unit,
                           status='UNKNOWN' if margin is None else ('RISK' if margin<0 else 'BOUNDARY' if margin==0 else 'IN_RANGE'),evidence=evidence))
    vinrec=par['vin_recommended']
    item(r['u'],'输入工作范围',min(vin-vinrec['min'],vinrec['max']-vin),'V','TI §5.3 p.4')
    peak=cfg.get('vin_peak_v')
    if peak is not None:require(num(peak)>=vin,'输入峰值低于直流值')
    item(r['u'],'输入峰值距绝对最大值',None if peak is None else par['vin_abs_max']['max']-peak,'V','TI §5.1 p.4；非工作范围')
    if peak is not None:item(r['u'],'输入峰值距推荐上限',vinrec['max']-peak,'V','TI §5.3 p.4')
    v=par['vfb'];fb=None
    if tt is not None and tb is not None and vin==v['test_conditions']['vin_v']:
        fb=buck.feedback_voltage(v['min'],v['typ'],v['max'],top,bottom,tt,tb)
    low,high=map(num,cfg['load_window_v'])
    require(low<=5<=high and low<high,'本版负载窗口须包含 5 V')
    item(r['rt']+' / '+r['rb'],'源端下限预算（未扣 PCB）',1000*(fb['min_v']-low) if fb else None,'mV','TI §5.5 p.5；仅 VIN=12 V，忽略偏置电流和地偏移')
    item(r['rt']+' / '+r['rb'],'源端上限预算',1000*(high-fb['max_v']) if fb else None,'mV','TI §5.5 p.5；分压极限组合')
    cap={}
    for ref in r['ci']+r['co']+[r['cb']]:
        text=parts[ref];value,_=units(text,'C')
        rating=re.search(r'([\d.]+)\s*V\b',text)
        rv=num(float(rating[1])) if rating else None
        cap[ref]=dict(nominal_uf=value*1e6,rated_v=rv)
        if ref==r['cb']:
            item(ref,'BOOT–SW 标称 0.1 µF 核对',0.0 if math.isclose(value,1e-7) else -1,'','TI Table 4-1；数值匹配检查')
            checks[-1].update(status='MATCH' if math.isclose(value,1e-7) else 'REVIEW',margin=None)
            continue
        level=(peak if peak else vin) if ref in r['ci'] else (fb['max_v'] if fb else None)
        item(ref,'耐压差'+('（仅直流）' if ref in r['ci'] and not peak else ''),rv-level if rv and level else None,'V','网表标称；未含输出过冲')
    for group,label in [(r['ci'],'输入'),(r['co'],'输出')]:
        ev=cfg.get('effective_uf',{})
        vals=[num(ev[x]) for x in group if x in ev]
        minimum=10 if label=='输入' else 44
        verified=len(vals)==len(group) and bool(cfg.get('cap_evidence'))
        if label=='输入':verified=verified and all(re.search(r'\b(X[57]R|MLCC|C0G)\b',parts[x],re.I) for x in group)
        item(' / '.join(group),label+'有效容量参考差',sum(vals)-minimum if verified else None,'µF',
             'TI §7.2.3.1 p.15；陶瓷应 >10 µF' if label=='输入' else 'TI 表 7-2 p.18；5 V 时 44 µF 是设计起点，非绝对限值')
        if label=='输入' and verified and sum(vals)<=10:checks[-1]['status']='RISK'
    item(r['u'],'结温余量',None,'℃','需要损耗、环境温度与实际散热模型')
    bases={j['id']:num(j['current_a'],True) for j in cfg['loads']}
    target=cfg['vary'];current=bases[target];extra=num(cfg['add_a'],True)
    require(len(bases)==2 and cfg['nominal_v']==5,'仅支持 5 V 双负载')
    fs=par['fsw_hz'];limits=cfg.get('inductor',{})
    require(not limits or (limits.get('ref')==r['l'] and limits.get('source')),'电感额定数据缺来源或位号不符')
    states={}
    for key,step in [('now',0),('plan',extra)]:
        amps=dict(bases);amps[target]+=step;total=sum(amps.values())
        env=buck.inductor_envelope(vin,vin,5,L,lt,fs['min'],fs['max'],total) if lt!=None and vin>5 and total>0 else None
        ok=env and env.get('ccm_all_corners')
        cons=[dict(label='芯片持续电流',ref=r['u'],limit_a=par['iout_continuous_a']['value'],stress_a=total,source='TI §6.1 p.8')]
        for label,ref,limit,metric,source in [
          ('高侧峰值限流',r['u'],par['ilimit_high_peak_a']['min'],'il_peak_max_a','TI §5.5 p.5'),
          ('低侧谷值限流',r['u'],par['ilimit_low_valley_a']['min'],'il_valley_max_a','TI §5.5 p.5'),
          ('电感饱和',r['l'],limits.get('isat_a'),'il_peak_max_a',limits.get('source')),
          ('电感温升电流',r['l'],limits.get('irms_a'),'il_rms_max_a',limits.get('source'))]:
            cons.append(dict(label=label,ref=ref,limit_a=num(limit) if limit!=None else None,stress_a=env[metric] if ok else None,source=source))
        for k in cons:
            delta=k['limit_a']-k['stress_a'] if None not in (k['limit_a'],k['stress_a']) else None
            k.update(margin_a=delta,status='UNKNOWN' if delta==None else 'RISK' if delta<0 else 'BOUNDARY' if delta==0 else 'IN_RANGE')
        states[key]=dict(currents=amps,total_a=total,checks=cons,ccm=bool(ok))
    return dict(checks=checks,feedback=fb,capacitors=cap,states=states)

def route(s,r,cfg,el):
    # Zero-current probe on the divider. Do not assign load current to its stub.
    c=dict(sources=[dict(positive=r['power'],negative=r['ground'])],feedback={'method':'local_pad'},
        loads=[dict(id=j['id'],positive=j['positive'],negative=j['negative']) for j in cfg['loads']]+[dict(id='__sense',positive=r['sense'],negative=r['sense_g'])],
        conditions=[dict(name=k,currents_A=dict(t['currents'],__sense=0)) for k,t in el['states'].items()],
        parameters=cfg['copper'])
    require(cfg['copper'].get('source'),'铜参数缺少来源')
    report=power_tree.analyze_snapshot(s,c)
    result=dict(status=report['status'],reasons=report['errors'],conditions={},source=r['power'],reference=r['sense'])
    if cfg.get('explicit_copper_only') is not True:
        result['status']='unverified'
        result['reasons']=['未确认分析范围仅含显式铜线，跳过正线预算与电流反求']
        return result
    if report['status'] not in ('ok','partial') or not el['feedback']:return result
    if any(s.get(k) for k in ('pours','poured','fills','pourData')):return dict(result,status='unsupported',reasons=['存在未建模的铺铜信息'])
    tree=report['trees']['positive']
    if tree['status']!='ok':return result
    edges={e['id']:e for e in tree['edges']}
    paths=tree['paths'];sense=set(paths['__sense'])
    if any(edges[i]['kind']!='line' or not edges[i]['resistance_complete'] for path in paths.values() for i in path):return result
    budget=(el['feedback']['min_v']-cfg['load_window_v'][0])*1000
    for key,t in el['states'].items():
        amps=t['currents']
        def drop(e):return e['resistance_mOhm']*sum(amps.get(j,0) for j in e['served_loads'])
        info={}
        for k,i in amps.items():
            if not i:continue
            ids=set(paths[k])-sense;exclusive=sense-set(paths[k])
            if any(drop(edges[e])>1e-10 for e in exclusive):continue
            loss=sum(drop(edges[e]) for e in ids)
            info[k]=dict(positive_mv=loss,remaining_mv=budget-loss,edge_ids=sorted(ids),
                         primitive_ids=[edges[e]['primitive_id'] for e in sorted(ids)])
        result['conditions'][key]=info
    # Conditional first limit. No extrapolation to safety, thermal or complete return paths.
    k=cfg['vary'];base=el['states']['now'];amps=base['currents']
    fixed=sum(a for q,a in amps.items() if q!=k)
    rows=[]
    def upper(label,b,rate,why):
        if rate>0:
            rows.append(dict(label=label,limit_a=b/rate,basis=why))
        elif b<0:
            rows.append(dict(label=label,limit_a=-1,basis='固定项已经超出条件'))
    if base['ccm']:
        for item in base['checks']:
            limit=item['limit_a'];stress=item['stress_a']
            if limit is None or stress is None:continue
            if item['label']=='电感温升电流':
                rem=limit**2-max(0,stress**2-base['total_a']**2)
                b=math.sqrt(rem)-fixed if rem>=0 else -1
            else:b=limit-stress+amps[k]
            upper(item['label'],b,1,'标称输出 CCM 固定纹波情景')
    for j,i in amps.items():
        if i==0 and j!=k:continue
        ids=set(paths[j])-sense
        if any(any(n!='__sense' for n in edges[e]['served_loads']) for e in sense-set(paths[j])):continue
        coeff=sum(edges[e]['resistance_mOhm'] for e in ids if k in edges[e]['served_loads'])
        fixed_mv=sum(edges[e]['resistance_mOhm']*sum(amps[n] for n in edges[e]['served_loads'] if n not in (k,'__sense')) for e in ids)
        upper(j+' 正线预算',budget-fixed_mv,coeff,'仅正线、理想地参考、分压最坏角')
    if rows and all(j in result['conditions']['plan'] for j in amps):
        result['conditional_bounds']=sorted(rows,key=lambda row:row['limit_a'])
    result['feedback_only_ids']=[edges[e]['primitive_id'] for e in sorted(sense) if edges[e]['served_loads']==['__sense']]
    return result

def inspect_input(s,r,cfg,layout_result):
    conf=dict(sources=[dict(positive=r['u']+'.3',negative=r['ground'])],feedback={'method':'none'},
        loads=[dict(id=p,positive=p,negative=n) for p,n in r['input_pairs']],
        conditions=[dict(name='geometry',currents_A={p:0 for p,n in r['input_pairs']})],
        parameters=cfg['copper'])
    graph=power_tree.analyze_snapshot(s,conf)
    layout_result['input_status']=graph['status']
    if cfg.get('explicit_copper_only') is not True or graph['status'] not in ('ok','partial') or any(s.get(k) for k in ('pours','poured','fills','pourData')):return
    for row in layout_result['input_caps']:
        for side in ('positive','negative'):
            tree=graph['trees'][side]
            if tree['status']!='ok':continue
            edges=[e for e in tree['edges'] if e['id'] in tree['paths'][row['pin']]]
            row[side]=dict(mil=sum(e['length_mil'] for e in edges if e['kind']=='line'),
                vias=sum(e['kind']=='via' for e in edges),ids=sorted(set(e['primitive_id'] for e in edges)))

def board_svg(s,r,l,path):
    def fmt(v):return str(round(num(v,True),4))
    def point(x,y):return f"{float(x):.5f} {-float(y):.5f}"
    def coord(p,k):return float(p[k])
    ls=s['lines']
    xs=[coord(t,k) for t in ls for k in ('x1','x2')];ys=[coord(t,k) for t in ls for k in ('y1','y2')]
    left=min(xs)-140;top=-max(ys)-200;w=max(xs)-left+140;h=-min(ys)-top+150
    pick={'输入正线':set(),'输入回流':set(),'FB':set(),'SW':set()}
    for p in l['input_caps']:
        for side,key in [('positive','输入正线'),('negative','输入回流')]:
            pick[key].update(p.get(side,{}).get('ids',[]))
    for line in ls:
        for n in ['fb','sw']:
            if line['net']==r[n]:pick[n.upper()].add(line['id'])
    for j,item in path.get('conditions',{}).get('plan',{}).items():
        pick['正线 '+j]=set(item['primitive_ids'])
    picks=[(k,v) for k,v in pick.items() if v]
    out=['<div class="picks">']
    for i,(k,v) in enumerate(picks):out.append(f'<button data-view="{i}">{html.escape(k)}</button>')
    out.append(f'</div><svg class="map" viewBox="{left} {top} {w} {h}" xmlns="http://www.w3.org/2000/svg">')
    for t in ls:
        keys=' '.join(str(i) for i,(_,v) in enumerate(picks) if t['id'] in v)
        d=point(t['x1'],t['y1'])+' L '+point(t['x2'],t['y2'])
        title=html.escape(f"{t['net']} · L{t['layer']} · {t['id']} · {t['width']} mil")
        out.append(f'<path data-keys="{keys}" d="M {d}" stroke="#4e6c7a" stroke-linecap="round" stroke-width="{fmt(t["width"])}"><title>{title}</title></path>')
    for p in s['pads']+s['vias']:
        x,y=coord(p,'x'),-coord(p,'y')
        if 'pad' in p:
            shape,pw,ph=p['pad'][:3];ang=-float(p.get('rotation',0))
            out.append(f'<rect x="{x-pw/2}" y="{y-ph/2}" width="{fmt(pw)}" height="{fmt(ph)}" rx="{0 if shape=="RECT" else min(pw,ph)/2}" transform="rotate({ang} {x} {y})" fill="#ffda94" fill-opacity=".78"/>')
        else:out.append(f'<circle cx="{x}" cy="{y}" r="{fmt(p["diameter"]/2)}" fill="#eee" stroke="#141c2c" stroke-width="4"/>')
    for c in s['components']:
        ref=html.escape(c['designator'])
        out.append(f'<text text-anchor="middle" x="{coord(c,"x")}" y="{-coord(c,"y")-86}" font-size="35" fill="white" stroke="#102f42" stroke-width="9" paint-order="stroke">{ref}</text>')
    out.append("""</svg><small>顶视叠层 · 坐标取自 PCB 快照。黄色为焊盘，白点为过孔。悬停走线看层与 ID。此图不还原铺铜和器件外框。</small>
<style>.map{width:100%;background:#102f42;border-radius:12px}.picks{display:flex;gap:7px;flex-wrap:wrap;margin:10px 0}button{cursor:pointer;background:#ebf4f5;color:#183e4a;padding:8px 14px;border:0;border-radius:7px}button.active{background:#017267;color:white}.map text,.map rect,.map circle{pointer-events:none}</style>
<script>let btn=[...document.querySelectorAll('button[data-view]')];for(let b of btn)b.onclick=()=>{for(let z of btn)z.classList.toggle('active',z===b);for(let p of document.querySelectorAll('[data-keys]'))p.setAttribute('stroke',p.dataset.keys.split(' ').includes(b.dataset.view)?'#ff874d':'#4e6c7a')};(btn.find(b=>b.textContent==='输入回流')||btn[0])?.click()</script>""")
    return ''.join(out)

def run(text,s,cfg,chip):
    parts,nets=parse(text)
    role=roles(parts,nets,cfg)
    el=electrical(parts,role,cfg,chip)
    report=dict(schema='voltreach.joint_review.v1',controller=role['u'],role=role,parts=parts,config=cfg,electrical=el,
        status='REVIEW_REQUIRED',release_authorized=False)
    if s is not None:
        pads=bind(s,parts,nets,role)
        report['layout']=layout(s,role,pads)
        report['path']=route(s,role,cfg,el)
        inspect_input(s,role,cfg,report['layout'])
    return report

def render(d,s=None):
    esc=lambda x:html.escape(str(x))
    def fmt(x,n=3):return '待核实' if x==None else f'{x:.{n}f}'
    def table(head,rows):
        return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+esc(k)+'</th>' for k in head)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'
    tags=dict(IN_RANGE='条件内',UNKNOWN='待核实',RISK='风险',BOUNDARY='零余量',MATCH='匹配',REVIEW='复核')
    el=d['electrical'];c=d['config'];r=d['role'];states=el['states'];fb=el['feedback']
    out=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>电之所至 · 联合审查</title>
<style>body{margin:0;background:#eef4f5;color:#173848;font:15px/1.7 "Microsoft YaHei",sans-serif}header{background:#102f42;color:white;padding:18px 5%}header b{color:#6de2cd}main{max-width:1070px;margin:20px auto;padding:0 16px}section{padding:19px 23px;background:white;border:1px solid #d9e6ea;border-radius:14px;margin:15px 0}h1,h2,p{margin:4px 0 10px}h1{font-size:25px}h2{font-size:18px}.hint{background:#fff3de;color:#813f13;padding:12px;border-radius:8px}.scroll{overflow:auto}table{width:100%;font-size:14px;border-collapse:collapse;white-space:nowrap}td,th{border-bottom:1px solid #e3ebef;padding:8px;text-align:left}th{background:#edf6f7}strong,a{color:#037a70}small{color:#556f82}details{margin:10px 0}summary{cursor:pointer}td{font-variant-numeric:tabular-nums}</style>
<header><b>电之所至　VoltReach</b>　 /　 原理图 · 器件 · PCB　联合审查</header><main>''']
    out.append('<h1>给 '+esc(c['vary'])+' 再增加 '+fmt(c['add_a']*1000,0)+' mA，哪些约束需要先处理？</h1>')
    bounds=d.get('path',{}).get('conditional_bounds',[])
    if bounds:
        first=bounds[0];target=esc(c['vary'])
        val=first['limit_a']
        note='当前固定项下无正电流解' if val<=0 else '条件上界 '+fmt(val,4)+' A'
        out.append('<section><h2>先看限制 · '+esc(first['label'])+'</h2><p class="hint">在列出的简化条件下，'+target+' 的'+note+'。当前 '+fmt(states['now']['currents'][c['vary']])+' A，计划 '+fmt(states['plan']['currents'][c['vary']])+' A。未做整机放行，不能把此上界当作可用电流。</p>')
        out.append('<details><summary>展开已核算条件，按上界从小到大排列</summary>'+table(['约束','目标负载条件上界 A','计算范围'],[[v['label'],fmt(v['limit_a'],4) if v['limit_a']>0 else '无正电流解',v['basis']] for v in bounds])+'</details></section>')
    out.append('<p>'+esc(r['u'])+' · TPS54302　输入 '+fmt(c['vin_v'],2)+' V　输出目标 5 V　负载窗口 '+esc(c['load_window_v'])+' V</p>')
    if s is not None:
        out.append('<section><h2>优先复核 · 输入旁路与信号路径</h2>')
        for p in d['layout']['input_caps']:
            if 'negative' in p:
                n=p['negative']
                out.append('<p>'+esc(p['pin'].split('.')[0])+' 地端与芯片 GND 中心距 '+fmt(p['gnd_distance_mil'],1)+' mil。沿已采集的显式铜线，回流路径平面长度 <strong>'+fmt(n['mil'],1)+' mil</strong>，经过 '+str(n['vias'])+' 个过孔。检查能否缩短返回路径；若另有地平面须重新评估。</p>')
        out.append(board_svg(s,r,d['layout'],d['path'])+'</section>')
    out.append('<section><h2>01　变更前后</h2>')
    out.append(table(['限制项','位号','现有应力 A','变更后 A','限值 A','变更后差值 A','结论'],[[q['label'],q['ref'],fmt(p['stress_a']),fmt(q['stress_a']),fmt(q['limit_a']),fmt(q['margin_a']),tags[q['status']]] for p,q in zip(states['now']['checks'],states['plan']['checks'])]))
    out.append('<small>5 V 标称 CCM 模型，峰值、谷值和 RMS 分别取频率及电感公差角点。电感限值来源：'+esc(c.get('inductor',{}).get('source','未提供，未核算'))+'。芯片限流属于保护参数，不代表持续能力。</small></section>')
    out.append('<section><h2>02　反馈预算与负载路径</h2>')
    if fb:
        out.append('<p>仅考虑基准与分压公差，源端窗口 <strong>'+fmt(fb['min_v'],5)+' – '+fmt(fb['max_v'],5)+' V</strong>，可用于压降的下限预算为 <strong>'+fmt((fb['min_v']-c['load_window_v'][0])*1000)+' mV</strong>。</p>')
    else:out.append('<p>反馈数据未覆盖当前工况或公差缺失，不给源端窗口。</p>')
    path=d.get('path',{})
    if any(path.get('conditions',{}).values()):
        rows=[]
        for label,items in path['conditions'].items():
            for k,x in items.items():
                rows.append(['现有' if label=='now' else '变更后',k,fmt(states[label]['currents'][k]),fmt(x['positive_mv']),fmt(x['remaining_mv']),'超预算' if x['remaining_mv']<0 else '还需核对回流'])
        out.append(table(['工况','负载','电流 A','采样点后正线 mV','扣正线后剩余 mV','条件判断'],rows))
        out.append('<p class="hint">仅为局部预算。假设分压取样线不承载负载电流，忽略地偏移和偏置。未合入回流、孔壁、连接器、温升和瞬态，不给整机通过结论。负余量说明该假设下仅正线就已用尽预算。</p>')
    else:out.append('<p class="hint">未取得完整的正线预算依据，不给整机结论。</p>')
    out.append('<small>供电起点 '+esc(r['power'])+'，地参考 '+esc(r['ground'])+'，分压取样 '+esc(r['sense'])+' / '+esc(r['sense_g'])+'。'+esc(path.get('reasons','无 PCB 快照'))+'</small></section>')
    out.append('<section><h2>03　原理图与手册核对</h2><p>已核对 U1 六脚拓扑、EN 悬空约定、输入输出电容、BOOT–SW 支路和反馈分压。'.replace('U1',esc(r['u']))+(' 已逐脚对照 PCB。' if 'layout' in d else '')+'</p>')
    out.append(table(['位号','检查','余量','结果','依据'],[[x['ref'],x['metric'],fmt(x['margin'])+' '+x['unit'] if x['margin']!=None else '—',tags[x['status']],x['evidence']] for x in el['checks']]))
    out.append('<details><summary>展开实际器件参数</summary>'+table(['位号','网表 Value'],sorted(d['parts'].items()))+'</details></section>')
    if 'layout' in d:
        l=d['layout']
        out.append('<section><h2>04　布局复核 · 待人工确认</h2>'+table(['输入电容脚','至 VIN 中心距 mil','地端至 GND 中心距 mil'],[[p['pin'],fmt(p['vin_distance_mil']),fmt(p['gnd_distance_mil'])] for p in l['input_caps']]))
        out.append('<p>FB 走线合计 '+fmt(l['fb_length_mil'])+' mil；SW 走线合计 '+fmt(l['sw_length_mil'])+' mil，条带面积 '+fmt(l['sw_strip_mil2'])+' mil²。FB 与 SW 同层最小线边间距 '+fmt(l['nearest_fb_sw_mil'])+' mil。</p><p>优先复核输入旁路的地回路、分压下端的回流与 FB 屏蔽。最近走线 ID：'+esc(l['nearest_ids'])+'</p><small>'+esc(l['basis'])+'</small></section>')
    out.append('<p>来源　<a href="https://www.ti.com/lit/ds/symlink/tps54302.pdf">TI TPS54302 SLVSDG6C</a>　§5.3、§5.5、§6.1、§7.2、§7.4</p><p>所有结果为指定条件下的计算。禁止将示例无源参数用于生产签核。只读分析，未写入 EDA。</p></main></html>')
    return ''.join(out)

def main():
    ap=argparse.ArgumentParser()
    for k in ('net','config','out','pcb'):
        ap.add_argument('--'+k,required=k!='pcb')
    default_chip=Path(__file__).resolve().parents[1]/'design/chips/tps54302.json'
    ap.add_argument('--chip', default=str(default_chip),help='TPS54302 参数库 JSON')
    a=ap.parse_args();output=Path(a.out)
    try:
        output.mkdir(parents=True,exist_ok=False)
    except OSError as exc:
        ap.error(f'需要可创建的新输出目录，已有目录不会覆盖。{exc}')
    try:
        s=read(a.pcb) if a.pcb else None
        d=run(Path(a.net).read_text(encoding='utf-8-sig'),s,read(a.config),read(a.chip))
        d['sha256']={k:digest(v) for k,v in vars(a).items() if k!='out' and v}
        (output/'review.html').write_text(render(d,s),encoding='utf8')
    except (ValueError,TypeError,KeyError,IndexError,ArithmeticError,AttributeError,OSError) as exc:
        d=dict(status='BLOCKED',reason=str(exc),release_authorized=False)
    (output/'review.json').write_text(json.dumps(d,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
    print(d['status'],d.get('reason',''))
    return 2 if d['status']=='BLOCKED' else 0
if __name__=='__main__':raise SystemExit(main())
