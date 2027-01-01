"""Optional native library binding, never accepts an existing path or session."""
import json
import shutil
import time
from pathlib import Path
from zipfile import ZipFile

import sch_plan
from local_design import create_local, local_mode, call, require, manifest
from native_sheet import position
from sch_compare import parse_protel2

HERE=Path(__file__).resolve().parent


def placements(board):
    slots={'J3':(370,520),'U1':(1100,900),'C1':(840,900),'C2':(1160,1120),'L1':(1680,950),
           'D1':(1350,700),'C3':(2130,930),'J1':(370,900),'J2':(2500,910),
           'R1':(1200,425),'R2':(915,425),'R3':(670,650),'C4':(670,410),'C5':(420,470),
           'R4':(420,470)}
    if board['family']=='fixed_ldo':
        slots.update(C3=(1330,900),J2=(1670,900))
    output=[]
    for i,c in enumerate(board['parts']):
        kind=c['kind']
        dev=c['value'] if kind=='U' else 'SS510' if kind=='D' else sch_plan.COMPONENT_TABLE[kind+'1'][0]
        value=dev if kind in ('J','U') else c['value']
        props=({'Name':value,'Value':value} if kind in ('J','U') else
               sch_plan.placeholder_properties(value,'草稿候选，复核电气和尺寸后替换'))
        x,y=position(i)
        output.append(dict(c,libraryName=dev,x=x,y=y,properties=props))
    return output,{c['ref']:slots[c['ref']] for c in board['parts']}


def check_schematic(board,out):
    require(isinstance(out,dict) and not out.get('error'),'建图失败 '+str(out.get('error','')))
    view=parse_protel2(out['protel'])
    expected={pin:net for net,pins in board['nets'].items() for pin in pins}
    require(view.pin_net==expected,'实际引脚网络不符，停止同步')
    require(view.components()=={c['ref'] for c in board['parts']},'位号不符')
    text=out['protel'].replace('\r','')
    require('DESIGNATOR\nU1\nFOOTPRINT\n'+board['package']+'\nPARTTYPE\n'+board['device']['name']+'\n' in text,
            'U1 实际料号或封装不符')
    require(isinstance(out['erc'],list) and all(x['type']=='warn' for x in out['erc']),'ERC 未执行或有错误')
    return dict(nets=len(board['nets']),pins=len(expected),erc=[x['rule'] for x in out['erc']])


def check_pcb(board,pcb,slots):
    require(pcb.get('ok') is True,'PCB 回读失败 '+str(pcb.get('error','')))
    positions={c['ref']:(c['x'],c['y']) for c in pcb['parts']}
    require(len(positions)==len(pcb['parts']) and positions.keys()==slots.keys()
            and all(abs(positions[k][i]-slots[k][i])<1e-6 for k in slots for i in (0,1)),'PCB 布局位置不符')
    target={c['ref']+'.'+n:(p['net'] or '') for c in board['parts'] for n,p in c['pins'].items()}
    actual={}
    for pad in pcb['pads']:
        owner,=[c['ref'] for c in pcb['parts'] if pad['id'].startswith(c['id'])]
        key=owner+'.'+str(pad['number'])
        require(key not in actual,'同号多焊盘尚需复核')
        actual[key]=pad['net']
    require(actual==target,'PCB 焊盘网络与原理图不符')
    return dict(thermal_vias=pcb['thermal_vias'],pads=len(actual),components=len(positions),routed=False)


def generate(board,out):
    driver=shutil.which('lceda-pro')
    require(driver,'缺少 lceda-pro')
    dev=board['device']
    require(dev and dev.get('libraryUuid')==sch_plan.SYSTEM_LIBRARY_UUID,'未核对系统库，停止绑定')
    parts,slots=placements(board)
    exe=lambda *args:call(driver,*args)
    project=create_local(driver,'VoltReach-'+board['model'])
    state=out/'library'
    state.mkdir()
    def session(action):
        local_mode(driver)
        old={s['sessionId'] for s in exe('session','list')}
        sid=exe('open','--path',project.as_posix(),'--headless','true')['sessionId']
        require(sid and sid not in old,'不是新会话')
        def guard():
            r,=[s for s in exe('session','list') if s['sessionId']==sid]
            require(r['origin']=='cli' and r['headless'] is True and r['status']=='alive' and
                    Path(r['path']).resolve()==project.resolve(),'隔离工程身份改变')
        def invoke(name,args):
            guard()
            js=(HERE/name).read_text(encoding='utf8')
            file=state/Path(name).name
            file.write_text(js.replace('__ARGS__',json.dumps(args,allow_nan=False)),encoding='utf8')
            return exe('invoke','--session',sid,'--code-file',file.resolve().as_posix(),'--timeout','90000')
        try:
            guard()
            time.sleep(2)
            return action(invoke)
        finally:
            guard()
            exe('session','close','--session',sid,'--destroy','true')
    report={}
    for phase in ['write','reopen']:
        data=dict(write=phase=='write',parts=parts,library=dev['libraryUuid'],device=dev)
        def step(invoke):
            snap=invoke('library_sch.js',data)
            (state/(phase+'.json')).write_text(json.dumps(snap,ensure_ascii=False),encoding='utf8')
            report[phase]=check_schematic(board,snap)
            if phase=='reopen':
                sync=invoke('pcb_js/sync_pcb.js',dict(projectUuid=snap['projectUuid'],pcbUuid=snap['pcbUuid']))
                require(sync.get('ok') is True and sync.get('saved') is True,'PCB 同步失败 '+str(sync.get('reason')))
                return snap['pcbUuid']
        pcb_id=session(step)
    for phase in ['place','verify']:
        def layout(invoke):
            snap=invoke('library_pcb.js',dict(place=phase=='place',slots=slots,pcb=pcb_id,footprint=dev["footprintUuid"]))
            (state/(phase+'.json')).write_text(json.dumps(snap,ensure_ascii=False),encoding='utf8')
            report[phase]=check_pcb(board,snap,slots)
        session(layout)
    original=manifest(project.parent)
    with ZipFile(out/'library-project.zip','x',8) as z:
        for rel in sorted(original):
            z.write(project.parent/rel,project.stem+'/'+rel)
    with ZipFile(out/'library-project.zip') as z:
        require(all(z.read(project.stem+'/'+rel)==(project.parent/rel).read_bytes() for rel in original),
                '工程归档不一致')
    (out/'library-checks.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    from native_sheet import write_preview
    write_preview(out,board,json.loads((out/'readback.json').read_bytes()),json.loads((state/'verify.json').read_bytes()))
    return report
