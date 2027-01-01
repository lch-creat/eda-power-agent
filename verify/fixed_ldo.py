"""Fixed-output LDO profiles use a voltage headroom screen, no Buck equations."""
import json
import re
from pathlib import Path
from html import escape
from buck_select import positive

DEFAULT=Path(__file__).resolve().parents[1]/'design/linear.json'


def resolve(model, profile):
    if not model:
        return None
    db=json.loads((profile or DEFAULT).read_bytes())
    rows=[c for c in db if c.get('family')=='fixed_ldo' and model.upper() in [c['model'],*c['aliases']]]
    if not rows:
        return None
    if len(rows)!=1 or (profile and len(db)!=1):
        raise ValueError('固定输出资料卡须为唯一记录')
    return rows[0]


def screen_linear(lo,hi,vo,amps,chip):
    if not all(map(positive,[lo,hi,vo,amps])) or lo>hi:
        raise ValueError('输入范围或负载无效')
    c=chip.copy()
    c.pop('calc',None)
    a,b=c['vin_v']
    if not (all(map(positive,[a,b,c['max_a'],c['output_v'],c['dropout_v'],c['cin_uf'],c['cout_uf']]))
            and a<b and all(re.fullmatch('[A-Z][A-Z0-9_.-]{1,46}',k) for k in [c['model'],*c['aliases']])
            and re.fullmatch(r'https://[A-Za-z0-9.-]+/[A-Za-z0-9_./%+-]+',c['datasheet'])
            and all(type(c['pages'][k]) is int and c['pages'][k]>0
                    for k in ('pins','max_a','vin_v','dropout_v','cin_uf','cout_uf','output_v'))):
        raise ValueError('LDO 资料卡数值、型号或页码错误')
    c.update(reasons=[],template=False,url=c['datasheet'],margin_a=c['max_a']-amps)
    gap=lo-vo
    if lo<a or hi>b:c['reasons'].append('输入范围越界')
    if vo!=c['output_v']:c['reasons'].append('固定输出型号不匹配')
    if amps>c['max_a']:c['reasons'].append('持续电流超额定')
    if gap<c['dropout_v']-1e-12:c['reasons'].append('按额定负载压差初筛余量不足')
    if not c['reasons']:
        c['calc']=dict(headroom_v=gap-c['dropout_v'],loss_w=(hi-vo)*amps,cin_uf=c['cin_uf'],cout_uf=c['cout_uf'])
    return dict(vin_v=[lo,hi],vout_v=vo,amps=amps,selected=c['model'],rows=[c],assumptions=dict(mode='fixed_ldo'))


def linear_page(report):
    c,=report['rows']
    x=c.get('calc')
    decision='、'.join(c['reasons']) if not x else (
        f"压差筛选余量 {1000*x['headroom_v']:.2f} mV · 负载相关最大耗散 {x['loss_w']:.4g} W")
    refs='　'.join(f'<a href="{c["url"]}#page={c["pages"][k]}">{s} p.{c["pages"][k]}</a>'
                   for k,s in [('pins','引脚'),('vin_v','工作条件'),('dropout_v','压差'),('output_v','订货型号')])
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>电之所至 · LDO</title><style>body{{margin:8vh auto;padding:22px;max-width:760px;background:#edf4f5;color:#193f49;font:16px/1.8 system-ui}}
main{{padding:26px;background:white;border-radius:16px}}a{{color:#097869}}</style>
电之所至　/　固定输出 LDO<h1>{c['model']} · {c['output_v']:g} V</h1>
<main><b>{decision}</b><p>输入 {report['vin_v'][0]:g}–{report['vin_v'][1]:g} V，目标 {report['vout_v']:g} V / {report['amps']:g} A。</p>
<p>压差余量 = 最低输入 − 标称输出 − {c['dropout_v']:g} V。{escape(c['dropout_condition'])}。用于保守初筛，未覆盖输出偏差和瞬态。</p>
<p>负载相关耗散 = (最高输入 − 输出) × 负载电流。未含静态电流，结温需结合实际散热条件计算。</p>
<p>输入、输出电容起点分别为 {c['cin_uf']:g}、{c['cout_uf']:g} µF。{escape(c['notes'])}</p>
{escape(c['doc'])}　{refs}</main></html>"""
