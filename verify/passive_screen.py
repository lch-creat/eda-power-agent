"""Independent, read-only candidate screening. No substitution in the schematic."""
from html import escape
import json
import math
import re
from buck_select import positive


def targets(report):
    c=next(x for x in report['rows'] if x['model']==report['selected'])
    calc=c['calc']
    for key,center in [('khz_range','khz'),('fb_range_v','fb_v')]:
        if key in c:
            a,b,d=c[key]
            if not all(map(positive,(a,b,d))) or not a<=b<=d or b!=c[center]:
                raise ValueError('手册范围与典型值不一致')
    for key in ('cin_over_uf','cout_max_uf'):
        if key in c and not positive(c[key]):
            raise ValueError('电容范围无效')
    vi=report['vin_v'][1]
    vo=report['vout_v']
    i=report['amps']
    linear=c['family']=='fixed_ldo'
    ref=c.get('references',{}).get(f'{vo:g}',{})
    if ref and not (positive(ref['cout_uf']) and positive(ref['l_uh'])):
        raise ValueError('无效推荐值')
    out=dict(model=c['model'],vin_v=report['vin_v'],vout_v=vo,amps=i,
             type=c['family'],pages=c['pages'],doc=c['doc'],url=c['url'],sha=c.get('pdf_sha256'),
             enable=c['enable'],notes=c['notes'],reference=ref,
             cin_uf=calc['cin_uf'],cin_over_uf=c.get('cin_over_uf'),
             cout_uf=max(calc['cout_uf'],ref.get('cout_uf',0)),cout_max_uf=c.get('cout_max_uf'),
             source_cout_uf=calc['cout_uf'])
    if linear:
        out.update(dropout=c['dropout_v'],condition=c['dropout_condition'],loss=calc['loss_w'])
        return out
    f=c.get('khz_range')
    out.update(frequency=f,boot_nf=c['boot_nf'],l_typ=calc['l_uh'],en_high=c.get('en_rising_max_v'),
               en_limit=c.get('en_max_v'),l_required=calc['l_uh']*c['khz']/f[0] if f else None)
    if f:
        out['cin_uf']*=c['khz']/f[0]
        out['source_cout_uf']*=c['khz']/f[0]
        out['cout_uf']=max(out['source_cout_uf'],ref.get('cout_uf',0))
    # IEC E96 mantissas, adjacent decades. Keep the existing 10 kohm lower arm.
    series=[100,102,105,107,110,113,115,118,121,124,127,130,133,137,140,143,147,150,154,158,162,
            165,169,174,178,182,187,191,196,200,205,210,215,221,226,232,237,243,249,255,261,267,
            274,280,287,294,301,309,316,324,332,340,348,357,365,374,383,392,402,412,422,432,442,
            453,464,475,487,499,511,523,536,549,562,576,590,604,619,634,649,665,681,698,715,732,
            750,768,787,806,825,845,866,887,909,931,953,976]
    ideal=calc['top_k']
    decade=math.floor(math.log10(ideal))
    top=min((x*10.**d/100 for d in range(decade-1,decade+2) for x in series),key=lambda x:abs(x-ideal))
    out.update(top_k=top,typ_v=c['fb_v']*(1+top/10))
    if c.get('fb_range_v'):
        a,_,b=c['fb_range_v']
        out.update(fb_range=[a*(1+top*.999/10.01),b*(1+top*1.001/9.99)],fb_condition=c['fb_condition'])
    return out


def evaluate(t,parts):
    if not isinstance(parts,list) or not parts or len(parts)>2000:
        raise ValueError('候选清单应含 1–2000 行')
    result=[]
    seen=set()
    for x in parts:
        if not isinstance(x,dict) or x.get('kind') not in ('L','C') or not isinstance(x.get('mpn'),str) or not re.fullmatch(r'[A-Za-z0-9_.+/-]{1,96}',x['mpn']) or x['mpn'] in seen:
            raise ValueError('候选料号重复、缺失或类型错误')
        seen.add(x['mpn'])
        cap=x['kind']=='C'
        if not cap and t['type']=='fixed_ldo':
            raise ValueError('固定 LDO 不使用电感')
        allowed={'rated_v','bias_v','effective_min_uf','effective_max_uf','ceramic','nominal_uf'} if cap else {'nominal_uh','tol_pct','dcr_mohm','min_uh','isat_a','irms_a','at_a'}
        if x.keys()-allowed-{'kind','mpn','source'} or ('source' in x and not isinstance(x['source'],str)):
            raise ValueError('候选字段错误')
        for k in allowed & x.keys():
            if not (type(x[k]) is bool if k=='ceramic' else positive(x[k])):
                raise ValueError('候选值非法 '+k)
        if cap and x.get('effective_max_uf',math.inf)<x.get('effective_min_uf',0):
            raise ValueError('有效容量范围颠倒')
        for ref in (['C1','C3'] if cap else ['L1']):
            fail=[]
            missing=[]
            measures=[]
            if not x.get('source','').strip():
                missing.append('缺参数来源')
            if cap:
                if 'nominal_uf' in x:
                    measures.append(f"标称 {x['nominal_uf']:g} µF")
                vin=ref=='C1'
                volts=t['vin_v'][1] if vin else t['vout_v']
                lower=t['cin_uf' if vin else 'cout_uf']
                if 'rated_v' not in x:missing.append('缺额定电压')
                elif x['rated_v']<=volts:fail.append('直流耐压无余量')
                if x.get('ceramic') is False:fail.append('不符合本轮陶瓷电容筛选条件')
                elif 'ceramic' not in x:missing.append('介质未核对')
                if x.get('bias_v')!=volts:
                    missing.append(f'需要 {volts:g} V 偏压数据')
                else:
                    low=x.get('effective_min_uf')
                    if not low:missing.append('缺有效容量下限')
                    elif low<lower:fail.append('有效容量低于筛选目标')
                    if low and vin and t['cin_over_uf'] and low<=t['cin_over_uf']:
                        fail.append('未超过手册输入去耦建议值')
                    if not vin and t['type']=='fixed_ldo' and not t['cout_max_uf']:
                        missing.append('缺手册输出容量上限依据')
                    if not vin and t['cout_max_uf']:
                        if not x.get('effective_max_uf'):missing.append('缺有效容量上限')
                        elif x['effective_max_uf']>t['cout_max_uf']:fail.append('超过手册容量上限')
            else:
                if not t.get('l_required'):missing.append('缺开关频率下限')
                minimum=x.get('min_uh')
                if x.get('tol_pct',0)>=100:raise ValueError('电感公差无效')
                if not minimum:
                    missing.append('缺工作电流下的最小电感量')
                    if x.get('nominal_uh') and x.get('tol_pct'):
                        minimum=x['nominal_uh']*(1-x['tol_pct']/100)
                        measures.append(f'仅按零偏公差下限 {minimum:g} µH 试算')
                if t.get('l_required') and minimum:
                    delta=.30*t['amps']*t['l_required']/minimum
                    peak=t['amps']+delta/2
                    rms=math.hypot(t['amps'],delta/math.sqrt(12))
                    if not math.isfinite(rms) or not math.isfinite(peak):raise ValueError('电感计算超出范围')
                    if delta>=2*t['amps']:
                        missing.append('已超出 CCM 计算范围')
                    else:
                        measures.append(f'试算峰值 {peak:.4g} A，有效值 {rms:.4g} A')
                        if x.get('dcr_mohm'):
                            measures.append(f"绕组直流电阻损耗估算 {rms*rms*x['dcr_mohm']:.3g} mW")
                        if x.get('min_uh') and x.get('at_a',0)<peak:missing.append('最小电感量未覆盖峰值电流')
                        for key,threshold,msg in [('isat_a',peak,'饱和电流'),('irms_a',rms,'额定有效电流')]:
                            if not x.get(key):missing.append('缺'+msg)
                            elif x[key]<=threshold:fail.append(msg+'无余量')
                    if minimum<t['l_required']:fail.append('未达到 30% 纹波目标')
            result.append(dict(ref=ref,mpn=x['mpn'],source=x.get('source',''),fail=fail,missing=missing,
                               state='排除' if fail else '待补资料' if missing else '保留初筛',measures=measures))
    return result


def write(report,folder,inventory):
    t=targets(report)
    parts=json.loads(inventory.read_bytes()) if inventory else []
    rows=evaluate(t,parts) if inventory else []
    t.update(candidates=rows,inputs=parts)
    (folder/'peripherals.json').write_text(json.dumps(t,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    e=escape
    notes=[]
    def item(ref,msg):
        notes.append('<article><b>'+ref+'</b><div>'+e(msg)+'</div></article>')
    if t['amps']==next(x['max_a'] for x in report['rows'] if x['model']==t['model']):
        item('额定边界','负载电流已达额定上限，零余量。')
    if 'loss' in t:
        item('U1',f"压差 {1000*t['dropout']:g} mV · {t['condition']}。负载耗散约 {t['loss']:.4g} W，另计静态电流和散热。")
    else:
        if t['enable']=='external':
            item('J3',f"1 脚 EN，2 脚 GND。上升门限最大 {t['en_high']:g} V，EN 推荐工作上限 {t['en_limit']:g} V。请另核逻辑电平、时序和裕量。")
        msg=f"典型频率下 {t['l_typ']:.4g} µH。"
        if t['l_required']:msg+=f"按最低频率 {t['frequency'][0]:g} kHz 与 30% 纹波目标，工作点有效电感至少 {t['l_required']:.4g} µH。"
        else:msg+='缺最低频率，暂不判定电感候选。'
        if t['reference']:msg+=f"手册参考 {t['reference']['l_uh']:g} µH。条件不同，须核实环路适用范围。"
        item('L1',msg)
        msg=f"建议试算 E96 上臂 {t['top_k']:.5g} kΩ、下臂 10 kΩ。典型 {t['typ_v']:.5g} V。"
        if 'fb_range' in t:msg+=f"两电阻各 ±0.1%，按 {t['fb_condition']} 的反馈极限为 {t['fb_range'][0]:.5g}–{t['fb_range'][1]:.5g} V，仅作该条件试算。"
        item('R1 / R2',msg)
        item('C2',f"自举 {t['boot_nf']:g} nF，核实介质与 BOOT 对 SW 的耐压。")
    item('C1',f"有效容量起点 {t['cin_uf']:.4g} µF。"+(f"另按手册建议筛选大于 {t['cin_over_uf']:g} µF 的陶瓷去耦。" if t['cin_over_uf'] else ''))
    item('C3',f"有效容量起点 {t['source_cout_uf']:.4g} µF。"+(f"手册参考 {t['reference']['cout_uf']:g} µF，初筛取较大值。" if t['reference'] else (f"手册上限 {t['cout_max_uf']:g} µF。" if t['cout_max_uf'] else '')))
    labels=dict(order='订货号',output_v='输出',vin_v='输入',max_a='负载',khz='频率',dropout_v='压差',
                pins='引脚',enable='使能',fb_v='反馈',cin_uf='输入容量',cout_uf='输出容量',boot_nf='自举',
                references='推荐表',en_max_v='使能上限',en_rising_max_v='使能门限',cin_over_uf='去耦')
    links=' · '.join(f'<a href="{e(t["url"])}#page={v}">{e(labels.get(k,k))} p.{v}</a>' for k,v in t['pages'].items())
    rendered=''.join('<tr>'+''.join('<td>'+e(v)+'</td>' for v in [r['ref'],r['mpn'],r['state'],'，'.join(r['fail']+r['missing']+r['measures']) or '已覆盖当前初筛项',r['source']])+'</tr>' for r in rows)
    table='<table><tr><th>位号</th><th>料号</th><th>结果</th><th>依据</th><th>来源</th></tr>'+rendered+'</table>' if rows else '没有导入候选清单。可通过 --inventory 提供本地器件参数。'
    page=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>外围选型 · {t['model']}</title><style>body{{background:#edf3f3;color:#143c47;font:16px/1.7 system-ui;max-width:980px;margin:4vh auto;padding:15px;overflow-wrap:anywhere}}
section,header{{border-radius:16px;background:white;padding:20px;margin:14px 0;overflow:auto}}header{{background:#123b46;color:white}}article{{display:grid;grid-template-columns:87px 1fr;padding:14px 0;border-bottom:1px solid #dee}}a,b{{color:#007367}}td,th{{text-align:left;border-bottom:1px solid #dde;padding:9px}}h1,h2{{margin:5px 0}}table{{min-width:640px}}</style>
<a href="index.html">← 工程入口</a>　<a href="peripherals.json">完整计算输入与结果</a>
<header>电之所至　 /　 外围初筛<h1>{t['model']}　{t['vout_v']:g} V · {t['amps']:g} A</h1>{e(t['notes'])}</header>
<section>{''.join(notes)}</section><section><h2>候选器件</h2>{table}<p>按单件筛选，未替换图纸参数。耐压只比直流工作点，未计尖峰和输出容差。未完成损耗、稳定性、瞬态、故障电流和温升验证。</p></section>
<section><h2>{e(t['doc'])} · 证据页</h2>{links}<p>PDF SHA-256　{e(t.get('sha') or '用户资料卡或内置参数')}</p>链接打开原厂在线版，版本变化时以本次输入为准。</section></html>"""
    (folder/'peripherals.html').write_text(page,encoding='utf8')
