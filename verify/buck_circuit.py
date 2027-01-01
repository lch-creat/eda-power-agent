"""Compile a bounded Buck profile into a model-independent circuit graph."""
from collections import defaultdict
from pathlib import Path
import csv
import json
import re

from buck_select import positive

CORE = {'vin','gnd','en','fb','sw','boot'}
FAMILIES = {'fixed_ldo':{'vin','gnd','en','nc','vout'},'sync':CORE,'async_ss':CORE|{'comp','ss'},'async_rt':CORE|{'comp','rt','ep'}}
NET = {'ep':'GND','en':None}
ROLES = {'J3':'外部使能输入','J1':'输入接口','J2':'输出接口','L1':'输出电感','C1':'输入去耦','C2':'自举',
         'C3':'输出滤波','R1':'分压上臂','R2':'分压下臂','D1':'外置续流 · A 接地，K 接 SW',
         'R3':'补偿电阻','C4':'串联补偿','C5':'软启动','R4':'频率设定'}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def check_chip(c):
    pins=c['pins']
    family=c['family']
    require(family in FAMILIES and set(pins)==FAMILIES[family], '拓扑、引脚或裸焊盘定义不匹配')
    require(len(set(pins.values()))==len(pins) and all(re.fullmatch('[1-9][0-9]?|EP',n) for n in pins.values()),'引脚重复或非法')
    require(isinstance(c['aliases'],list) and all(type(p) is int and p>0 for p in c['pages'].values()),'型号别名或页码错误')
    require(all(k==v.lower() or v.lower() not in pins for k,v in c.get('names',{}).items()),'引脚别名与功能冲突')
    require(not (set(c.get('names',{}))-set(pins)), '未知引脚别名')
    linear=family=='fixed_ldo'
    external=c.get('enable')=='external' and family=='sync'
    require(external or c.get('enable')==('vin' if linear else 'float'),'使能配置与拓扑不匹配')
    if external:
        require(positive(c.get('en_rising_max_v')) and positive(c.get('en_max_v')) and
                c['en_rising_max_v']<c['en_max_v'] and all(c['pages'].get(k) for k in ('enable','en_max_v','en_rising_max_v')),
                '缺少 EN 控制条件')
    if not linear: require(positive(c.get('boot_nf')) and positive(c['pages'].get('boot_nf')), '缺少自举容量或页码')
    if family=='async_rt':
        require(positive(c.get('rt_k')) and positive(c['pages'].get('rt_k')), '缺少与频率匹配的 RT 参数')
    names=c.get('names',{})
    require(set(names)<=set(pins) and all(re.fullmatch('[A-Za-z0-9_/-]{1,14}',n) for n in names.values()), '引脚别名无效')
    require(len({names.get(k,k).upper() for k in pins})==len(pins),'引脚名称存在歧义')
    require(isinstance(c['package'],str) and re.fullmatch('[A-Za-z0-9_.+()-]{2,100}',c['package']), '封装名称无效')
    dev=c.get('device')
    if dev is not None:
        require(dev['manufacturerId']==dev['name'] and dev['name'].startswith(c['model']) and dev['name'] in c['aliases'] and
                c['package']==dev['footprintName'] and re.fullmatch('C[0-9]+',dev['supplierId'])
                and all(re.fullmatch('[a-f0-9]{32}',dev[k]) for k in ('libraryUuid','uuid','symbolUuid','footprintUuid')),
                '型号、封装或嘉立创系统库标识不一致')


def compile_circuit(r):
    c=next((x for x in r['rows'] if x['model']==r['selected']),None)
    require(c and not c['reasons'] and c.get('calc'),'未指定符合基本条件的型号')
    check_chip(c)
    calc=c['calc']
    parts=[]
    nets=defaultdict(list)
    def part(ref,value,labels,connections,kind,role=None):
        pins={k:dict(name=n,net=connections[k]) for k,n in labels.items()}
        for k,v in pins.items():
            if v['net']:
                nets[v['net']].append(ref+'.'+k)
        parts.append(dict(ref=ref,kind=kind,value=value,pins=pins,role=role or ROLES[ref]))
    def two(ref,value,a,b,labels=('1','2')):
        part(ref,value,dict(zip(('1','2'),labels)),{'1':a,'2':b},ref[0])
    pins=c['pins']
    device=c.get('device',{})
    linear=c['family']=='fixed_ldo'
    external=c['enable']=='external'
    routes={'en':'VIN','nc':None} if linear else {'en':'EN'} if external else NET
    part('U1',device.get('name',c['model']),
         {num:c.get('names',{}).get(fn,fn.upper()) for fn,num in pins.items()},
         {num:routes.get(fn,fn.upper()) for fn,num in pins.items()},'U',c['family'])
    two('J1','IN','VIN','GND',('+','-'))
    two('J2','OUT','VOUT','GND',('+','-'))
    two('C1',f">= {calc['cin_uf']:.6g} uF*", 'VIN','GND')
    if not linear: two('C2',f"{c['boot_nf']:g} nF",'BOOT','SW')
    if not linear: two('L1',f"{calc['l_uh']:.6g} uH*",'SW','VOUT')
    two('C3',f">= {calc['cout_uf']:.6g} uF*",'VOUT','GND')
    if not linear: two('R1',f"{calc['top_k']:.7g} k*",'VOUT','FB')
    if not linear: two('R2','10 k','FB','GND')
    if 'comp' in pins:
        two('D1','DIODE TBD','SW','GND',('K','A'))
        two('R3','TBD','COMP','COMP_RC')
        two('C4','TBD','COMP_RC','GND')
    if 'ss' in pins:
        two('C5','TBD','SS','GND')
    if 'rt' in pins:
        two('R4',f"{c['rt_k']:g} k",'RT','GND')
    if external:
        two('J3','CTRL','EN','GND',('EN','GND'))
    issues=['电感和分压为理想起点，须核对频率容差、限流、饱和、热与输出误差。',
            'C1、C3 为纹波下限，未按手册最低容量、直流偏压和瞬态要求选型。',
            '所有符号为本地逻辑符号，未绑定生产封装。先复核封装映射再同步 PCB。']
    if linear:
        issues=['确认实际封装与电容有效容量，核对压差、散热和启动，EN 按常开方式接输入。',c['notes']]
    if 'comp' in pins:
        issues.append('D1 尚未选型；R3、C4 仅给出补偿支路结构，须按实际 L、C、ESR 和环路目标设计。')
    if 'ss' in pins: issues.append('需按启动时间选择 C5。')
    if 'ep' in pins: issues.append('EP 表示接地散热焊盘；焊盘编号和 RT 频率仍需复核。')
    if external: issues.append('EN 悬空关断。由 J3.1 外部驱动，J3.2 接地，不可直接套用输入电压。')
    if not device: issues.append('未核对系统库条目。')
    if c['margin_a']==0: issues.append('电流已达额定值，零余量。')
    if not linear and '12 V' in c['fb_condition'] and r['vin_v']!=[12,12]:
        issues.append('反馈基准在 12 V 条件给出，当前仅为典型值外推。')
    require(all(len(v)>=2 for v in nets.values()),'存在单端网络')
    return dict(schema='voltreach.circuit.1',model=c['model'],family=c['family'],package=c['package'],
                source=dict(document=c['doc'],pages=c['pages'],url=c['url']),device=device,
                vin_v=r['vin_v'],vout_v=r['vout_v'],amps=r['amps'],parts=parts,nets=dict(nets),
                nc=[] if external else ['U1.'+pins['nc' if linear else 'en']],checks_pending=issues,production=False,pcb_verified=False)


def export(r,folder):
    from native_sheet import write, inspect, preview
    board=compile_circuit(r)
    project=write(board,folder)
    readback=inspect(project,board)
    for name,obj in [('circuit',board),('readback',readback)]:
        (folder/(name+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    with (folder/'parts.csv').open('x',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f)
        w.writerow(['位号','功能','理论起点或待定值','候选封装','候选编号','状态'])
        for part in board['parts']:
            ic=part['ref']=='U1'
            w.writerow([part['ref'],part['role'],part['value'],board['package'] if ic else '',
                        board['device'].get('supplierId','') if ic else '','待复核，不可采购'])
    preview(folder,board,readback)
    return dict(status='CIRCUIT_DRAFT',model=board['model'],parts=len(board['parts']),nets=len(board['nets']),
                scope='已生成独立原理图文件并离线回读。未执行 EDA 重开、ERC 或 PCB 布线。')
