"""Offline DC screening. No EDA calls or implicit device substitutions."""
import json
import math
import re
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / 'design/buck_selection.json'


def positive(x):
    return type(x) in (int, float) and math.isfinite(x) and x > 0


def catalog(path=LIB):
    records = json.loads(path.read_bytes())
    seen = set()
    if not isinstance(records, list) or not records:
        raise ValueError('选型库为空')
    for c in records:
        if not isinstance(c['aliases'],list) or c.get('family')=='fixed_ldo':
            raise ValueError('Buck 卡片类型无效')
        c.pop('calc', None)
        for name in [c['model'], *c['aliases']]:
            if not re.fullmatch(r'[A-Z][A-Z0-9_.-]{1,46}', name) or name in seen:
                raise ValueError('型号重复或不合法')
            seen.add(name)
        low, high = c['vin_v']
        pins = c['pins']
        if not (all(map(positive, (low, high, c['max_a'], c['fb_v'], c['khz'], c.get('vout_max', high))))
                and low < high and set(pins) >= {'vin','gnd','sw','boot','fb'}
                and len(set(pins.values())) == len(pins) and all(re.fullmatch('[1-9][0-9]*|EP', x) for x in pins.values())
                and all(type(c['pages'][k]) is int and c['pages'][k] > 0
                        for k in ('vin_v','max_a','fb_v','khz','pins'))):
            raise ValueError('芯片参数、页码或引脚不完整')
        for k in ('doc','fb_condition','frequency','notes'):
            if not isinstance(c[k],str) or not c[k].strip():
                raise ValueError('缺失型号条件或来源')
        if not re.fullmatch(r'https://[A-Za-z0-9.-]+/[A-Za-z0-9_./%+-]+',c['datasheet']):
            raise ValueError('手册需要明确的 HTTPS 来源')
        c['url'] = c['datasheet']
    return records


def review_profiles():
    profiles = {}
    for c in catalog():
        p = c['pages']
        for name in [c['model'], *c['aliases']]:
            profiles[name] = dict(c['pins'], kind='Buck', vref=c['fb_v'], url=c['url'],
                                  note=f"{c['doc']} 引脚 p.{p['pins']} · FB p.{p['fb_v']} · {c['fb_condition']}")
    return profiles


def screen(lo, hi, vo, amps, model=None, path=LIB):
    if not all(map(positive, (lo, hi, vo, amps))) or lo > hi:
        raise ValueError('电压和电流应为正数，输入下限不得高于上限')
    rows = []
    selected = None
    for c in catalog(path):
        reasons = []
        if lo < c['vin_v'][0] or hi > c['vin_v'][1]:
            reasons.append('输入范围越界')
        if amps > c['max_a']:
            reasons.append('持续电流超额定')
        if vo >= lo:
            reasons.append('最低输入不足以降压')
        if vo <= c['fb_v'] or vo > c.get('vout_max', hi):
            reasons.append('超出双电阻分压或输出范围')
        c.update(reasons=reasons, margin_a=c['max_a']-amps,
                 template=c['model']=='TPS54302' and lo==hi==12 and vo==5 and .001<=amps<=3
                 and float(f'{amps:g}')==amps and not reasons)
        if not reasons:
            # Ideal CCM. At a fixed load D(1-D) peaks at 0.5 or the nearest endpoint.
            dmin, dmax = vo/hi, vo/lo
            d = min(dmax, max(dmin, .5))
            f = c['khz']*1000
            di = .30*amps
            calc = dict(top_k=10*(vo/c['fb_v']-1), bottom_k=10, ripple_a=di,
                        peak_a=amps+di/2, l_uh=1e6*vo*(1-dmin)/(f*di),
                        cin_uf=1e6*amps*d*(1-d)/(f*.4),
                        cout_uf=1e6*di/(8*f*.01*vo), duty_min=dmin, duty_max=dmax,
                        ton_ns=1e9*dmin/f)
            if not all(map(positive, calc.values())):
                raise ValueError('超出可计算范围')
            c['calc'] = calc
        if model and model.upper() in [c['model'], *c['aliases']]:
            selected = c['model']
        rows.append(c)
    if model and not selected:
        raise ValueError('未收录指定型号，停止出图')
    return dict(vin_v=[lo,hi], vout_v=vo, amps=amps, selected=selected, rows=rows,
                assumptions=dict(mode='ideal CCM', ripple_ratio=.30, input_pp_v=.4, output_pp_ratio=.01))


def check_template(report, spec):
    req, bd = spec['request'], spec['buck_design']
    chip = report['selected']
    st = bd['spec']
    if not (chip == req['chip_model'] == bd['chip']['model'] == 'TPS54302'
            and bd['chip']['library']=='design/chips/tps54302.json'
            and report['vin_v']==[st['input']['v_min'], st['input']['v_max']]==[12,12]
            and report['vout_v']==st['output']['v_nominal']==5
            and [report['amps']]==[x['current_a'] for x in st['loads']]):
        raise ValueError('选型与原理图规格不一致')
    c = next(x for x in report['rows'] if x['model']==chip)
    lib = json.loads((LIB.parent/'chips/tps54302.json').read_bytes())
    p = lib['parameters']
    vin = p['vin_recommended']
    if not (c['fb_v']==p['vfb']['typ'] and c['khz']*1000==p['fsw_hz']['typ']
            and c['max_a']==p['iout_continuous_a']['value'] and c['vin_v']==[vin['min'],vin['max']]
            and c['doc']==lib['document']['doc_number'] and c['model']==lib['model']):
        raise ValueError('选型库与出图芯片库不一致')
    parts = bd['passives']
    r = parts['resistors']
    top, bottom = (r[k]['value_ohm']/1000 for k in ('r_top','r_bottom'))
    def cap(side):
        return sum(x['effective_capacitance_f']*x['count'] for x in parts[side+'_capacitors'])*1e6
    report['draft'] = dict(model=chip, top_k=top, bottom_k=bottom,
                           nominal_v=c['fb_v']*(1+top/bottom), l_uh=parts['inductor']['value_h']*1e6,
                           cin_uf=cap('input'), cout_uf=cap('output'))


    ind = parts['inductor']
    fmin = p['fsw_hz']['min']
    lmin = ind['value_h']*(1-ind['tolerance'])
    vo = report['vout_v']
    slope = vo*(1-vo/report['vin_v'][1])
    ripple = slope/(fmin*lmin)
    ratio = ripple/report['amps']
    report['draft']['corner'] = dict(fmin_khz=fmin/1000, lmin_uh=lmin*1e6,
                                    ripple_a=ripple if ratio < 2 else None,
                                    ratio=ratio if ratio < 2 else None,
                                    nominal_uh_for_target=slope*1e6/(fmin*.3*report['amps']*(1-ind['tolerance']))
                                    if ratio < 2 else None)


def verify_plan(report, plan):
    c = next(x for x in report['rows'] if x['model']==report['selected'])
    chips = [x for x in plan['components'] if x['designator']=='U1']
    pins = {v:k.upper() for k,v in c['pins'].items()}
    if not (c['template'] and len(chips)==1 and plan['chip_pin_functions']==pins and
            all(chips[0][k]=='TPS54302DDCR' for k in ('value','device_name','library_device_key'))):
        raise ValueError('原理图 U1 料号或引脚与选型不符，停止出图')


NUM = r'(\d+(?:\.\d+)?)'
QUERY = re.compile(r'(?:帮我)?(?:选型|设计一个|画一个)?[：:]?' + NUM +
                   r'(?:V?[-~～至]' + NUM + r')?V(?:转|→)' + NUM +
                   r'V[，,、]?(?:持续)?输出' + NUM + r'(mA|A)的?(?:降压电源)?[。.]?', re.I)


def parse(text):
    m = QUERY.fullmatch(re.sub(r'\s+', '', text))
    if not m:
        raise ValueError('示例：选型 9-16V转5V输出2A。型号请用 --model 指定')
    a,b,v,i,u = m.groups()
    return float(a),float(b or a),float(v),float(i)/(1000 if u.lower()=='ma' else 1)
