"""Copy-only local trial. No command accepts an existing output or an editor session."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import time
import dual_capture
from copy_review import require, bodies, screen, clean, check_change

FOLDER = Path(__file__).parent
READ = """const cs=await eda.pcb_PrimitiveComponent.getAll()
const rs=await eda.pcb_PrimitiveRegion.getAll()
if(!Array.isArray(cs)||!Array.isArray(rs))throw Error('incomplete')
const d=await eda.pcb_Drc.checkDetailed({includeGroups:true})
const w=await eda.pcb_Document.getRatlines({limit:100})
return {comp:cs.map(c=>({ref:c.getState_Designator(),id:c.getState_PrimitiveId(),lock:c.getState_PrimitiveLock(),fp:c.getState_Footprint()})),regions:rs.map(r=>r.getState_PrimitiveId()),d,w}"""
OPEN = """if(await eda.dmt_Project.getReadyState()!=='ready')return {wait:true}
const p=await eda.dmt_Project.getCurrentProjectInfo(),bs=await eda.dmt_Pcb.getAllPcbsInfo()
if(!Array.isArray(bs)||bs.length!==1||p.uuid.length!==64)return {err:true}
const t=await eda.dmt_EditorControl.openDocument(bs[0].uuid)
return {uuid:p.uuid,pcb:bs[0].uuid,ready:!!t&&!!await eda.dmt_EditorControl.waitForDocumentReady(t)}"""


def manifest(root):
    files = {}
    for p in root.rglob('*'):
        require(not p.is_symlink() and not getattr(p,'is_junction',lambda:False)(), 'linked project')
        if p.is_file():
            files[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return files


def one(root, ext):
    paths = list(root.rglob('*.'+ext))
    require(len(paths)==1 and paths[0].resolve().is_relative_to(root.resolve()), 'expected one '+ext)
    return paths[0].resolve()


def save(f,v):
    f.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')


class Local:
    def __init__(self, folder, out, prefix, exe):
        self.path = one(folder,'eprj3')
        self.out = out
        self.prefix = prefix
        self.exe = exe
        self.session = None

    def call(self,*args):
        proc = subprocess.run([self.exe,*map(str,args)],capture_output=True,timeout=145)
        r = json.loads(proc.stdout.decode('utf-8-sig'))
        require(r.get('ok') is True, str(r.get('error',{}).get('message','CLI error'))[:240])
        return r['value']

    def guard(self):
        rows = self.call('session','list')
        rows = [x for x in rows if x['sessionId']==self.session]
        require(len(rows)==1 and rows[0]['origin']=='cli' and rows[0]['headless'] is True
                and rows[0]['status']=='alive' and Path(rows[0]['path']).resolve()==self.path,'not owned')

    def invoke(self,code):
        self.guard()
        f = self.out/(self.prefix+'.js')
        f.write_text(code,encoding='utf8')
        return self.call('invoke','--session',self.session,'--code-file',f,'--timeout',120000)

    def close(self):
        self.guard()
        self.call('session','close','--session',self.session)
        require(not any(i['sessionId']==self.session and i['status']=='alive' for i in self.call('session','list')),'close failed')

    def __enter__(self):
        before = self.call('session','list')
        require(not any(i['status']=='alive' and Path(i.get('path') or '.').resolve()==self.path for i in before),'already open')
        a = self.call('open','--path',self.path,'--headless','true')
        require(a['sessionId'] not in [q['sessionId'] for q in before] and Path(a['path']).resolve()==self.path,'session collision')
        self.session = a['sessionId']
        try:
            for i in range(5):
                time.sleep(1)
                self.identity = self.invoke(OPEN)
                if not self.identity.get('wait'):
                    break
            require(self.identity.get('ready') is True,'document unavailable')
            return self
        except Exception:
            self.close()
            raise

    def __exit__(self,*args):
        self.close()

    def capture(self):
        b = self.invoke(dual_capture.script())
        require(b.get('ok') is True and not b['errors'] and b['pcb']['uuid']==self.identity['pcb']
                and b['project']['uuid']==self.identity['uuid'],'read identity')
        e = self.invoke(READ)
        save(self.out/(self.prefix+'.json'), b)
        save(self.out/(self.prefix+'-checks.json'), e)
        return b,e


def verify_coverage(board):
    counts=board['liveCoverage']['counts']
    require(set(board['liveCoverage']['unsupported']) <= {'Pour','Poured'}, 'unsupported objects')
    require(all(counts.get(k)==0 for k in ('Fill','Arc','Region')), 'incomplete primitive coverage')
    borders={v['id']:v['layer'] for v in board['borders']}
    pours={v['parent']:v['layer'] for v in board['copper']}
    require(counts['Pour']==counts['Poured']==len(board['borders'])==len(board['copper'])==len(borders)
            and borders==pours and all(v['items'] for v in board['copper']), 'fill incomplete')


def restore(run, target, exe):
    run,target=run.resolve(),target.resolve()
    expected=json.loads((run/'manifest.json').read_text(encoding='utf8'))
    backup=run/'backup'
    require(not target.is_relative_to(run) and not target.exists() and not backup.is_symlink(),'new separate target required')
    require(manifest(backup)==expected,'backup changed')
    original=json.loads((run/'before.json').read_text(encoding='utf8'))
    target.mkdir(exist_ok=False)
    project=target/'restored'
    shutil.copytree(backup, project)
    require(manifest(project)==expected,'restored copy mismatch')
    with Local(project,target,'restore',exe) as app:
        b,e=app.capture()
        check_change(original,b,{})
        verify_coverage(b)
        require(original['copper']==b['copper'] and clean(e),'restore check failed')
    require(manifest(project)==expected,'restore changed during reopen')
    save(target/'result.json',dict(restored_verified=True))


def trial(source, out, baseline, plan, exe):
    source,out=source.resolve(),out.resolve()
    require(not out.is_relative_to(source) and not source.is_relative_to(out),'paths overlap')
    proj=one(source,'eprj3')
    require(proj.parent==source,'pass the isolated local project directory')
    before=manifest(source)
    out.mkdir(parents=False,exist_ok=False)
    save(out/'manifest.json',before)
    backup=out/'backup'
    shutil.copytree(source,backup)
    require(manifest(backup)==before,'backup mismatch')
    work=out/'candidate'
    shutil.copytree(backup,work)
    require(manifest(work)==before,'copy mismatch')
    moves=plan['moves']
    require(isinstance(moves,dict) and 1<=len(moves)<=8,'expected 1-8 references')
    with Local(work,out,'before',exe) as app:
        b,e=app.capture()
        check_change(baseline,b,{})
        require(baseline['copper']==b['copper'],'different copper')
        shapes=bodies(one(work,'epcb2'),b,e)
        save(out/'before-shapes.json',shapes)
        require(clean(e) and e['regions']==[],'baseline DRC, ratsnest or regions')
        verify_coverage(b)
        issues=screen(b,shapes,moves,plan.get('keepouts',[]),plan['margin'])
        save(out/'screen.json',dict(issues=issues,plan=plan))
        require(not issues,'; '.join(issues))
        data=[]
        for c in b['components']:
            ref=c['designator']
            if ref not in moves:
                continue
            owned=[p for p in b['pads'] if b['owners'].get(p['id'])==ref]
            require(len(owned)==2 and ref[0] in ('R','C') and ref[1:].isdigit() and
                    len([v for v in b['pads'] if b['owners'].get(v['id'])==ref and v['layer']==1 and not v['hole']])==2,'two-pad R/C only')
            dx,dy=moves[ref]
            data.append(dict(ref=ref,id=c['id'],angle=c['rotation'],fp=shapes[ref]['uuid'],x=c['x'],y=c['y'],dx=dx,dy=dy))
        require(len(data)==len(moves) and manifest(work)==before and manifest(source)==before,'target changed')
        a=dict(project=b['project']['uuid'],pcb=b['pcb']['uuid'],count=len(b['components']),moves=data)
        js=(FOLDER/'copy_move.js').read_text(encoding='utf8').replace('__MOVE__',json.dumps(a,allow_nan=False))
        result=app.invoke(js)
        save(out/'write.json', result)
        require(result['saved'] is True and set(result['changed'])==set(moves),'write incomplete')
        time.sleep(1.5)
    with Local(work,out,'after',exe) as app:
        new,checks=app.capture()
        after_shapes=bodies(one(work,'epcb2'),new,checks)
        save(out/'after-shapes.json',after_shapes)
        require(all(v['uuid']==shapes[k]['uuid'] and v['lock']==shapes[k]['lock'] for k,v in after_shapes.items()),'footprint or lock changed')
        require(new==app.invoke(dual_capture.script()),'unstable readback')
        save(out/'repeat.json',new)
    check_change(b,new,moves)
    verify_coverage(new)
    require(manifest(source)==manifest(backup)==before,'source or backup changed')
    files=manifest(work)
    require(set(files)==set(before) and all(files[k]==v for k,v in before.items() if not k.endswith(('.epcb2','.eprj3'))),'non-PCB change')
    require(len(new['copper'])==len(b['copper']) and not checks['regions'],'unexpected copper or regions')
    report=dict(clean=clean(checks),moves=moves,unchanged_source=True,verified_reopen=True)
    save(out/'result.json',report)
    return report


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    for name in ['source','out','baseline','plan','restore']:
        ap.add_argument('--'+name,required=name=='out',type=Path)
    ap.add_argument('--cli',default=shutil.which('lceda-pro') or shutil.which('easyeda-pro'))
    args=ap.parse_args()
    if args.restore:
        if args.source or args.baseline or args.plan:
            ap.error('restore takes only --out and --cli')
        restore(args.restore,args.out,args.cli)
        raise SystemExit(0)
    if not all([args.source,args.baseline,args.plan]):
        ap.error('need --source --baseline --plan')
    print_result=trial(args.source,args.out,json.loads(args.baseline.read_text(encoding='utf8')),
                       json.loads(args.plan.read_text(encoding='utf8')),args.cli)
    print(print_result)
    raise SystemExit(0 if print_result['clean'] else 1)
