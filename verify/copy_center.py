"""Local-only GUI service. Never accept paths, sessions or commands from an HTML draft."""
import json
import hashlib
import shutil
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from copy_trial import Local, trial, restore, clean, bodies, manifest, one, require, verify_coverage, save, screen
from copy_report import render
import dual_capture


def board_stamp(board):
    def key(items):
        ids=[p['id'] for p in items]
        require(all(isinstance(i,str) and i for i in ids) and len(set(ids))==len(ids),'图元标识无效')
        return sorted(items, key=lambda p:p['id'])
    data={k:key(board[k]) for k in ('pads','lines','vias','polylines')}
    data['owners']=board['owners']
    blob=json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def display_stamp(board):
    # Old captures remain usable for read-only reports.
    try:
        return board_stamp(board)
    except (KeyError,TypeError,ValueError):
        return None


def read(path):
    def strict(items):
        require(len(dict(items))==len(items),'计划存在重复字段')
        return dict(items)
    return json.loads(path.read_text(encoding='utf-8-sig'),object_pairs_hook=strict)


def fresh(parent, prefix):
    return parent/(prefix+'-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:8])


def eligible(board, shapes):
    refs=[]
    for ref,part in shapes.items():
        if not ref or ref[0] not in ('R','C') or not ref[1:].isdigit() or part['lock'] is not False:
            continue
        pads=[p for p in board['pads'] if board['owners'].get(p['id'])==ref]
        if len(pads)==2 and all(p['layer']==1 and not p['hole'] for p in pads):
            refs.append(ref)
    return sorted(refs,key=lambda r:(r[0],int(r[1:])))


def project_path(source):
    require(source.suffix.lower()=='.eprj3' and not source.is_symlink(),'请选择本地 .eprj3 文件')
    path=source.resolve(strict=True)
    require(path.is_file() and one(path.parent,'eprj3')==path,'需独立的单工程目录')
    one(path.parent,'epcb2')
    return path


def validate_plan(plan,board,shapes):
    require(isinstance(plan,dict) and set(plan)=={'schema','board','moves','margin','keepouts'}
            and plan['schema']=='voltreach/placement-1','需要工作台导出的新版计划')
    require(plan['board']==board_stamp(board),'计划与当前板图不一致，请从对应工作台重新导出')
    moves=plan['moves']
    require(isinstance(moves,dict) and 1<=len(moves)<=8 and set(moves)<=set(eligible(board,shapes)),'请选择 1 至 8 个可移动的 R/C')
    require(isinstance(plan['keepouts'],list) and len(plan['keepouts'])<=100 and all(isinstance(r,list) for r in plan['keepouts']),'禁改框格式不正确')
    require(all(isinstance(v,list) and len(v)==2 and all(type(n) in (int,float) and abs(n*10-round(n*10))<1e-7 for n in v)
                for v in moves.values()),'位移需按 0.1 mil 网格填写')
    return screen(board,shapes,moves,plan['keepouts'],plan['margin'])


def inspect_project(source, home, exe):
    parent=project_path(source).parent
    require(not home.resolve().is_relative_to(parent),'输出目录不能在源工程内')
    before=manifest(parent)
    home.mkdir(parents=True,exist_ok=True)
    job=fresh(home,'scan')
    job.mkdir()
    folder=job/'read-only'
    shutil.copytree(parent,folder)
    require(manifest(folder)==before,'副本校验失败')
    with Local(folder,job,'scan',exe) as app:
        board,e=app.capture()
        require(board==app.invoke(dual_capture.script()),'两次读取的板图不一致')
        verify_coverage(board)
        require(clean(e) and not e['regions'],'基线存在 DRC、飞线或未支持的区域')
        shapes=bodies(one(folder,'epcb2'),board,e)
    require(manifest(parent)==before==manifest(folder),'读取期间文件变化，请重新载入')
    return dict(board=board,shapes=shapes,source=parent,files=before,job=job)


def execute(scan,plan,home,exe):
    require(not validate_plan(plan,scan['board'],scan['shapes']),'有包络冲突，请先调整')
    source=scan['source']
    require(manifest(source)==scan['files'],'源工程已变化，请重新载入')
    run=fresh(home,'trial')
    result=trial(source,run,scan['board'],plan,exe)
    require(manifest(source)==scan['files'],'源工程发生变化，不交付')
    require(result['clean'],'改后 DRC 或飞线未通过，已隔离候选，可从备份恢复')
    (run/'comparison.html').write_text(render(run),encoding='utf8')
    save(run/'verified.json',manifest(run/'candidate'))
    return run


def recover(run,exe):
    require(run.name.startswith('trial-') and not run.is_symlink(),'恢复来源错误')
    target=fresh(run.parent,'restore')
    restore(run,target,exe)
    save(target/'parent.json',{'run':run.name})
    save(target/'verified.json',manifest(target/'restored'))
    return target


def verified_file(run):
    require(not run.is_symlink() and run.name.startswith(('trial-','restore-')),'无可用记录')
    result=read(run/'result.json')
    if run.name.startswith('trial-'):
        require(all(result.get(k) is True for k in ('clean','unchanged_source','verified_reopen')),'未通过复验')
        path=run/'candidate'
    else:
        require(result.get('restored_verified') is True,'未通过恢复校验')
        path=run/'restored'
    require(not path.is_symlink() and path.resolve().parent==run.resolve()
            and manifest(path)==read(run/'verified.json'),'工程已变化，请重新载入检查')
    return one(path,'eprj3')


def history(home):
    if not home.is_dir():
        return []
    rows=[]
    for job in sorted(home.iterdir(),key=lambda p:p.stat().st_mtime,reverse=True):
        if not job.name.startswith(('trial-','restore-')) or not job.is_dir() or job.is_symlink():
            continue
        try:
            verified_file(job)
            state='已恢复' if job.name.startswith('restore-') else '复验通过'
        except (ValueError,KeyError,TypeError,OSError,AttributeError):
            state='未验证或文件变化'
        rows.append((job,state))
    return rows
