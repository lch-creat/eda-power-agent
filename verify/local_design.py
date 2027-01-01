"""Fresh local projects only. Never select an existing EDA project as a write target."""
import json
import zipfile
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from copy_center import read, require, manifest, one, save


def call(exe,*args):
    try:
        p=subprocess.run([exe,*map(str,args)],capture_output=True,timeout=160)
    except subprocess.TimeoutExpired as e:
        raise ValueError('客户端调用超时，请检查现场，不要直接重试写入') from e
    result=json.loads(p.stdout.decode('utf-8-sig'))
    require(p.returncode==0 and result.get('ok') is True,
            '嘉立创 '+args[0]+' 调用失败 '+str((result.get('error') or {}).get('code','')))
    return result['value']


def local_mode(exe):
    d=call(exe,'doctor')
    require(d.get('connected') is True and d.get('versionMatch') is True,'请先启动与 CLI 版本一致的嘉立创专业版')
    require(call(exe,'mode','query')['mode'] in ('HALF_OFFLINE','OFFLINE'),
            '请先在桌面客户端打开本地工程以确认离线文件模式，不创建云工程')


def owner(exe,sid):
    rows=[s for s in call(exe,'session','list') if s['sessionId']==sid]
    require(len(rows)==1 and rows[0]['origin']=='cli' and rows[0]['headless'] is True
            and rows[0]['status']=='alive' and not rows[0].get('path'),'空白会话归属变化，停止')


def create_local(exe,prefix='VoltReach-12V5V'):
    local_mode(exe)
    old={s['sessionId'] for s in call(exe,'session','list')}
    opened=call(exe,'open','--headless','true')
    sid=opened['sessionId']
    require(sid and sid not in old and not opened.get('path'),'未获得新建空白会话')
    try:
        owner(exe,sid)
        roots=call(exe,'invoke','--session',sid,'--code','return await eda.sys_FileSystem.getProjectsPaths()')
        require(isinstance(roots,list) and len(roots)==1 and Path(roots[0]).is_absolute(),'本地工程根目录不唯一')
        root=Path(roots[0]).resolve(strict=True)
        require(prefix.startswith('VoltReach-') and prefix.replace('-','').replace('_','').replace('.','').isalnum(),'工程名前缀不合规')
        name=prefix+'-'+uuid4().hex[:12]
        folder=root/name
        require(not folder.exists() and not folder.is_symlink(),'新工程名冲突')
        local_mode(exe)
        owner(exe,sid)
        code="""const r=await eda.sys_FileSystem.getProjectsPaths()
if(r.length!==1||r[0]!==%s)throw Error('root changed')
const n=%s
return !!(await eda.dmt_Project.createProject(n,n,undefined,undefined,'VoltReach local draft',undefined,'eprj3'))"""%(json.dumps(roots[0]),json.dumps(name))
        require(call(exe,'invoke','--session',sid,'--code',code) is True,'本地创建未确认')
        for _ in range(60):
            if folder.is_dir() and list(folder.glob('*.eprj3')):
                break
            time.sleep(.25)
        require(folder.resolve(strict=True)==folder and not folder.is_symlink(),'创建路径不一致')
        path=one(folder,'eprj3')
        require(path.parent==folder and path.stem.lower()==name.lower(),'新工程身份不一致')
        return path
    finally:
        owner(exe,sid)
        call(exe,'session','close','--session',sid,'--destroy','true')


def verify_labels(folder,amps):
    records={}
    for line in one(folder,'esch2').read_text(encoding='utf-8-sig').splitlines():
        head,separator,tail=line.partition('||')
        if not separator or not head.startswith('{'):
            continue
        if json.loads(head).get('type')=='TEXT':
            obj,_=json.JSONDecoder().raw_decode(tail)
            records[json.loads(head)['id']]=obj.get('value')
    labels=list(records.values())
    for prefix,expected in [('J2 ',f'J2 负载 A {amps:g} A'),('J3 ','J3 同网备用（未接负载）')]:
        require([s for s in labels if isinstance(s,str) and s.startswith(prefix)]==[expected],
                '重开后端口标注与规格不符 '+prefix)
    require(any('单负载原理图' in str(s) for s in labels),'单负载标题缺失')


def verify_sch(report):
    require(report.get('verification_basis')=='reopen' and report['overall']['ok'] is True,'原理图未重开通过')
    checks=report['overall']['checks']
    for k in ('post_verify_netlist_ok','post_verify_attributes_ok','post_verify_geometry_ok','presave_vs_post_ok','save_ok'):
        require(checks.get(k) is True,'缺少原理图复验 '+k)
    erc=report['after_reopen']['erc']
    require(erc['executed'] is True and type(erc['count']) is int and erc['count']==0 and erc['entries']==[],'ERC 未确认干净')


def verify_board(b):
    require(b.get('drc_required') is True and b['overall']['ok'] is True,'未完成真实 PCB 复验')
    for k in ('capture_ok','layout_ok','pin_pad_mapping_ok','physical_connectivity_ok','no_net_conflicts',
              'required_paths_ok','ratlines_zero','drc_clean','drc_executed','pin_count_26','components_11'):
        require(b['checks'].get(k) is True,'PCB 复验缺失 '+k)


def deliver(folder,sch,pcb,out,amps):
    import pcb_compare,pcb_render
    verify_sch(read(sch/'verify_report.json'))
    verify_labels(folder,amps)
    snap=read(pcb/'snapshot_03_after_reopen.json')
    pre=read(pcb/'snapshot_02_presave.json')
    plan=read(pcb/'pcb_plan.json')
    require(pcb_compare.compare_snapshots(pre,snap,plan)['ok'] is True,'保存前后 PCB 变化')
    report=pcb_compare.verify_snapshot(snap,plan,drc_required=True)
    verify_board(report)
    require(read(pcb/'run_manifest.json')['overall']=='PASS','PCB 流程未完成')
    require(manifest(folder)=={k:v['sha256'] for k,v in read(pcb/'project_manifest_after.json').items()},'工程落盘清单变化')
    before=manifest(folder)
    target=out/'project'
    shutil.copytree(folder,target)
    require(before==manifest(target)==manifest(folder),'工程副本未通过逐文件校验')
    save(out/'files.json',before)
    bundle=out/'VoltReach-project.zip'
    with zipfile.ZipFile(bundle,'x',zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(before):
            z.write(target/rel,'project/'+rel)
    with zipfile.ZipFile(bundle) as z:
        require(z.testzip() is None and all(z.read('project/'+rel)==(target/rel).read_bytes() for rel in before),
                '工程压缩校验失败')
    shutil.copyfile(sch/'schematic_full.png',out/'schematic.png')
    (out/'pcb.svg').write_text(pcb_render.build_svg(snap,f'TPS54302  12 V / 5 V   J2 {amps:g} A   J3 spare'),encoding='utf8')
    return dict(status='LOCAL_VERIFIED',project=str(one(target,'eprj3').relative_to(out.resolve())),
                counts={k:len(snap[k]) for k in ('components','pads','lines','vias')},
                scope='本地单负载草稿。原理图及 PCB 已保存重开，ERC、DRC 和飞线均为 0。未验证负载端压降、热性能、稳定性和实物选型。')


def generate(out,amps):
    out=out.resolve()
    exe=shutil.which('lceda-pro')
    require(exe,'需要嘉立创专业版 CLI')
    root=Path(__file__).resolve().parent
    cache=Path(tempfile.gettempdir())
    if not str(cache).isascii():
        cache=root.parent/'.tmp'
        cache.mkdir(exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix='voltreach-',dir=cache))
    require(str(stage).isascii(),'需要英文临时路径')
    project=create_local(exe)
    save(out/'created.json',dict(path=str(project)))
    sch=out/'sch-live'
    pcb=out/'pcb-live'
    def run(name,dest,*args):
        local_mode(exe)
        with (out/(name+'.log')).open('xb') as log:
            rc=subprocess.run([sys.executable,'-B',str(root/(name+'.py')),'generate','--project',str(project),
                               '--run-mode','background','--registry',str(out/'sessions.json'),
                               '--out-dir',str(dest),*map(str,args)],stdout=log,stderr=subprocess.STDOUT,
                              env=dict(os.environ,LCEDA_PRO_EXE=exe,PYTHONUTF8='1')).returncode
        require(rc==0,f'{name} 未通过，保留新工程，见 {name}.log')
    run('sch_gen',sch,'--spec',out/'spec.json','--stage-dir',stage)
    verify_sch(read(sch/'verify_report.json'))
    verify_labels(project.parent,amps)
    run('pcb_gen',pcb)
    return deliver(project.parent,sch,pcb,out,amps)
