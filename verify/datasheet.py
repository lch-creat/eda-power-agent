"""Extract bounded TI table formats from local PDFs. No OCR, network or EDA."""
import hashlib
import io
import json
import re
from pathlib import Path

# Only editions checked against the rendered pin and limit tables.
EDITIONS = {
    'TLV755P': ('SBVS320D', 'tlv755p', 23, 25, 30),
    'TLV757P': ('SBVS322C', 'tlv757p', 22, 24, 27),
    'TPS54202H': ('SLVSDG7A', 'tps54202h', 17, 23, 23),
    'TPS54308': ('SLUSCV2B', 'tps54308', 18, 25, 25),
}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def one(text, pattern, label):
    rows = list(re.finditer(pattern, text, re.M))
    need(len(rows) == 1, label+' 缺失或不唯一')
    return rows[0].groups()


def normalize(s):
    return (s or '').replace('μ','µ').replace('−','-').replace('–','-')


def dropout(rows, output, amps):
    """Follow merged condition cells. Ignore DYD rows for DBV."""
    condition = ''
    matches = []
    for row in rows:
        if len(row) != 8:
            continue
        if row[2]:
            condition = re.sub(r'\s+', '', normalize(row[2]))
        found = re.fullmatch(r'IOUT=([\d.]+)(m?A),-40°C≤TJ≤\+125°C', condition)
        if not found or float(found[1])/(1000 if found[2]=='mA' else 1) != amps:
            continue
        band = re.fullmatch(r'([\d.]+)V ≤ VOUT < ([\d.]+)V', row[3] or '')
        if band and float(band[1]) <= output < float(band[2]):
            need(re.fullmatch('[0-9]+',row[4] or '') and not any(row[5:7]),'压差最大值列不明确')
            matches.append((int(row[4])/1000, row[3]))
    need(len(matches)==1,'无法定位 DBV 全温区压差')
    return matches[0]


def linear(get, rows, c, digits, order):
    p=c['pages']
    name=get(order)
    need('xx(x) is the nominal output voltage' in name and '28 = 2.8V' in name and
         '125 = 1.25V' in name,'订货编码说明发生变化')
    vo=int(digits)/10**(len(digits)-1)
    text=get(3)
    cols=one(text,r'^NAME ((?:[A-Z]{3} )*DBV(?: [A-Z]{3})*)$', '封装列')[0].split()
    index=cols.index('DBV')
    pins={}
    for fn, label in [('vin','IN'),('vout','OUT'),('gnd','GND'),('en','EN'),('nc','NC')]:
        cells=one(text,rf'^{label} ((?:(?:[0-9](?:, [0-9])?|—) ){{{len(cols)}}})(?:I|O|—) ',label)[0]
        pins[fn]=cells.replace(', ', ',').split()[index]
    need(set(pins.values())==set('12345') and 'No internal connection' in text,'DBV 引脚未核实')
    op=get(4).split('.3 Recommended Operating Conditions\n')[-1]
    lo,hi=map(float,one(op,r'^VIN Input voltage ([\d.]+) ([\d.]+) V$','工作范围'))
    current,unit=one(op,r'^IOUT Output current 0 ([\d.]+) (m?A)$','输出电流')
    amps=float(current)/(1000 if unit=='mA' else 1)
    en=float(one(op,r'^VEN Enable voltage 0 ([\d.]+) V$','EN 电压')[0])
    need(en>=hi,'EN 不能直接连接输入')
    cin=float(one(op,r'^CIN Input capacitor ([\d.]+) µF$','输入电容')[0])
    low,high=map(float,one(op,r'^COUT Output capacitor ([\d.]+) ([\d.]+) µF$','输出电容'))
    need('VDO Dropout voltage mV' in get(6),'压差单位未核实')
    drop,band=dropout(rows,vo,amps)
    p.update(vin_v=4,max_a=4,cin_uf=4,cout_uf=4,output_v=order,dropout_v=6,enable=4)
    c.update(family='fixed_ldo',vin_v=[lo,hi],max_a=amps,output_v=vo,enable='vin',cin_uf=cin,
             cout_uf=low,cout_max_uf=high,pins=pins,names=dict(vin='IN',vout='OUT'),
             dropout_v=drop,dropout_condition=f'DBV · {band} · {amps:g} A · −40 至 125 °C · 最大值',
             notes=f'输出电容 {low:g}–{high:g} µF。核对偏压下的有效容量、稳定性和散热。')


def buck(get,c,table):
    pins={}
    for fn in ('VIN','BOOT','GND','EN','SW','FB'):
        pins[fn.lower()]=one(get(3),rf'^{fn} ([1-6]) [IO-](?: |$)',fn)[0]
    need(set(pins.values())==set('123456'),'六脚映射不完整')
    boot=float(one(get(3),r'Connect a ([\d.]+)-?µF capacitor between BOOT and\nBOOT 6 O\nSW pins','自举电容')[0])
    state=one(get(3),r'^EN 5 I .*Float the EN pin to (enable|disable)\.', 'EN 默认状态')[0]
    op=get(4).split('.3 Recommended Operating Conditions\n')
    need(len(op)==2,'缺少建议工作条件')
    vin=list(map(float,one(op[1],r'^VIN ([\d.]+) ([\d.]+) V$','输入范围')))
    en=float(one(op[1],r'^V Input voltage range EN -0.1 ([\d.]+) V$','EN 工作电压')[0])
    amps=float(one(get(1),r'Input, ([\d.]+)-?A Output,','持续电流')[0])
    need('continuous output current' in get(1),'未确认持续电流')
    elec=get(5)
    fb=list(map(float,one(elec,r'^V Feedback Voltage V = 12 ?V ([\d.]+) ([\d.]+) ([\d.]+) V\nFB IN','反馈基准')))
    freq=list(map(float,one(elec,r'^F Cent(?:er|re) switching frequency (\d+) (\d+) (\d+) kHz','频率')))
    rising=float(one(elec,r'^V Rising [\d.]+ ([\d.]+) V\n\(EN_RISING\)\nEnable threshold','EN 上升门限')[0])
    need(all(0<a<b<d for a,b,d in (fb,freq)) and 0<rising<en,'极限值顺序异常')
    cin=float(one(get(14),r'ceramic capacitor over ([\d.]+) µF is recommended for the decoupling','输入陶瓷电容')[0])
    body=get(table).split('Recommended Component Values\n')
    need(len(body)==2 and body[1].startswith('V (V) L (µH) C (µF) R2 (kΩ) R3 (kΩ)'),'推荐值表不匹配')
    references={}
    for line in body[1].splitlines()[2:]:
        if not re.fullmatch(r'[\d.]+(?: [\d.]+){5,6}',line):
            break
        v,l,co,*_=map(float,line.split())
        need(v>0 and l>0 and co>0 and f'{v:g}' not in references,'推荐值行异常')
        references[f'{v:g}']=dict(l_uh=l,cout_uf=co)
    need(references,'推荐表为空')
    external=state=='disable'
    c['pages'].update(vin_v=4,max_a=1,fb_v=5,khz=5,enable=3,boot_nf=3,
                      en_max_v=4,en_rising_max_v=5,cin_over_uf=14,references=table)
    c.update(family='sync',vin_v=vin,max_a=amps,fb_v=fb[1],fb_range_v=fb,fb_condition='VIN = 12 V',
             khz=freq[1],khz_range=freq,frequency='中心频率典型值',pins=pins,
             enable='external' if external else 'float',en_max_v=en,en_rising_max_v=rising,
             boot_nf=boot*1000,cin_over_uf=cin,references=references,
             notes=('EN 悬空关断。J3 需外部逻辑驱动，禁止默认接输入。' if external else 'EN 悬空使能。')+
                   '复核最低导通时间、限流和环路。')


def extract(path, model):
    import pdfplumber
    model=model.upper()
    ldo=re.fullmatch(r'(TLV75[57])(\d{2,3})PDBVR',model)
    family=ldo[1]+'P' if ldo else model.removesuffix('DDCR')
    need(re.fullmatch(r'[A-Z][A-Z0-9_.-]{1,46}',model),'订货号格式不合法')
    need(0<path.stat().st_size<=32*1024**2,'PDF 大小超出范围')
    raw=path.read_bytes()
    need(raw.startswith(b'%PDF-'),'输入不是 PDF')
    if family not in EDITIONS or not (ldo or model.endswith('DDCR')):
        return page_index(raw,model)
    doc,slug,table,start,end=EDITIONS[family]
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        need(start<=len(pdf.pages)<=150,'手册页数不符')
        cache={}
        def get(n):
            if n not in cache:
                cache[n]=normalize(pdf.pages[n-1].extract_text(x_tolerance=1,y_tolerance=3))
            return cache[n]
        for n in (3,4,6,table) if ldo else (3,4,5,14,table):
            need(get(n).startswith(family+'\n') and re.search(r'\b'+doc+r'\b',get(n)),f'第 {n} 页型号或手册版本未覆盖')
        need(get(1).startswith(family+' '),'首页型号不符')
        package='DBV' if ldo else 'DDC'
        pattern='SOT-23 (DBV) | 5' if ldo else 'THIN (DDC) | 6'
        matches=[]
        for n in range(start,min(end,len(pdf.pages))+1):
            for row in re.findall('^'+model+r' Active Production [^\n]+(?:\nTHIN [^\n]+)?',get(n),re.M):
                if pattern in row:
                    matches.append(n)
        need(len(matches)==1,'未找到唯一在产订货号与封装')
        c=dict(model=model[:-4],aliases=[model],doc=doc,package=package,
               datasheet=f'https://www.ti.com/lit/ds/symlink/{slug}.pdf',pages=dict(pins=3,order=matches[0]))
        if ldo:
            linear(get,pdf.pages[5].extract_table() or [],c,ldo[2],table)
        else:
            buck(get,c,table)
    c['pdf_sha256']=hashlib.sha256(raw).hexdigest()
    return c


def page_index(raw, model):
    """Return locations, never infer a device or values from keyword hits."""
    import pypdfium2
    patterns={
        '封装与引脚':r'pin\s*(configuration|description|function|assignment|connection|out)|引脚|管脚',
        '推荐工作条件':r'recommended operating|operating conditions|推荐工作',
        '绝对极限（不得作为工作值）':r'absolute maximum|绝对最大',
        '电气特性':r'electrical characteristics|电气特性',
        '压差':r'drop[\s-]*out voltage|压差',
        '控制与反馈':r'enable pin|feedback voltage|使能|反馈电压',
        '外围与应用':r'typical application|application circuit|capacitor selection|inductor selection|典型应用|应用电路',
        '订货与封装':r'order codes?|ordering|package information|订购|订货',
    }
    found={'型号文本':[],'型号前缀':[]}
    found.update({k:[] for k in patterns})
    with pypdfium2.PdfDocument(raw) as pdf:
        need(0<len(pdf)<=150,'手册页数超出范围')
        for n,page in enumerate(pdf,1):
            layer=page.get_textpage()
            text=layer.get_text_bounded()
            layer.close()
            page.close()
            if re.search(r'(?<![A-Z0-9])'+re.escape(model)+r'(?![A-Z0-9])',text.upper()):
                found['型号文本'].append(n)
            elif re.search(r'(?<![A-Z0-9])'+re.escape(model)+r'[A-Z0-9]',text.upper()):
                found['型号前缀'].append(n)
            for k,pattern in patterns.items():
                if re.search(pattern,text,re.I):
                    found[k].append(n)
    need(found['型号文本'] or found['型号前缀'],'手册文本中未定位指定型号，请核对完整订货号和文本层')
    return dict(mode='review',model=model,pages=found,pdf_sha256=hashlib.sha256(raw).hexdigest())


def index_result(data, folder):
    (folder/'evidence.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    rows=''.join('<tr><th>'+k+'</th><td>'+('、'.join(map(str,pages)) or '未检出')+'</td></tr>'
                 for k,pages in data['pages'].items())
    html=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>资料定位</title><style>body{{background:#f3f8f7;color:#193740;max-width:790px;margin:5vh auto;padding:20px;font:16px/1.7 system-ui;overflow-wrap:anywhere}}
table{{background:white;width:100%}}td,th{{border-bottom:1px solid #ddd;padding:10px;text-align:left}}</style>
电之所至　/　手册复核<h1>{data['model']} · 待核对</h1>
以下为文本关键词命中的 PDF 页码，从 1 开始。型号前缀可能属于其他后缀版本。请先核对订货行与封装，再检查引脚、额定条件和外围结构。
<table>{rows}</table><p>未生成电路，未调用 EDA。扫描页和表格图片可能漏检。</p>PDF SHA-256　{data['pdf_sha256']}</html>"""
    (folder/'evidence.html').write_text(html,encoding='utf8')
    return dict(status='NEEDS_INPUT',evidence='evidence.html',model=data['model'],
                scope='当前资料须人工复核。只定位手册页码，未生成图纸或写入 EDA。')
