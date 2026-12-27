"""Offline, board-driven power explorer. Optionally capture the current visible PCB."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
import dual_capture
from topology import check,describe
from power_review import review

ROOT=Path(__file__).resolve().parent


def data_for(board,ground,page=None,scenario=None,profile=None):
    t=describe(board,ground,page,profile)
    graphics={k:board[k] for k in ('pads','owners','lines','vias','polylines')}
    for k,fields in [('pads',('x','y')),('vias',('x','y')),('lines',('x1','y1','x2','y2'))]:
        check(all(type(o[f]) in (int,float) for o in board[k] for f in fields),'坐标无效')
    if page:
        graphics['page']=dict(region=page['region'],png=page['png'],
                              parts=[{k:x.get(k) for k in ('ref','x','y','v','m')} for x in page['parts']])
    if scenario:
        graphics['spec']=scenario['spec']
    from loop_candidates import loops
    data=dict(**graphics,**t,review=review(board,t,page))
    data['loops']=loops(board,data)
    return data


def render(data,title,scenario=None,start_chip=None):
    view=(ROOT/'workbench.html').read_text(encoding='utf8')
    view=view.replace('/*START_PLAN*/',json.dumps(start_chip).replace('<','\\u003c'),1)
    if scenario:
        from dual_report import render as report
        view=view.replace('<!--TRIAL-->',report(scenario))
    from copy_center import display_stamp
    view=view.replace('/*BOARD_KEY*/',json.dumps(display_stamp(data)),1)
    from route_grid import review_routes
    paths=json.dumps(review_routes(data),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    view=view.replace('/*ROUTE_EVIDENCE*/',paths,1)
    payload=json.dumps(dict(data,title=title),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    return view.replace('/*DASH_STYLE*/',(ROOT/'dashboard.css').read_text(encoding='utf8')).replace('/*REVIEW*/','\n'.join((ROOT/n).read_text(encoding='utf8') for n in ('feedback_plan.js','feedback_ui.js','stage_tools.js','supply_panel.js','layout_rules.js','layout_view.js','layout_svg.js','placement.js','decision78.js','selection76.js','studio.js','action_rules.js','action_view.js','review_panel.js','dashboard.js'))).replace('/*MODEL*/',payload,1)


def main(argv=None,on_model=None):
    ap=argparse.ArgumentParser(description=__doc__)
    group=ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--capture',type=Path,help='dual_capture output folder')
    group.add_argument('--current',action='store_true')
    ap.add_argument('--cli')
    ap.add_argument('--session')
    ap.add_argument('--plan-chip',help='打开时定位到指定供电级的方案比较')
    ap.add_argument('--trial',type=Path,help='匹配改前板图的已验证历史目录，补充封装包络')
    ap.add_argument('--sheet',type=Path)
    ap.add_argument('--conditions',type=Path)
    ap.add_argument('--profile',type=Path,help='本板手动核实的芯片引脚和参考电压 JSON')
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--ground',default='GND')
    ap.add_argument('--title',default='当前 PCB')
    a=ap.parse_args(argv)
    try:
        check(not a.out.exists(),'请选择新目录')
        check(a.current or not (a.cli or a.session),'回放不能指定窗口')
        check(not (a.current and a.conditions),'先采集并核对快照，再用 --capture 附加已确认工况')
        directory=a.capture
        if a.current:
            directory=a.out/'read'
            args=['--out',str(directory)]
            if a.cli:args+=['--cli',a.cli]
            if a.session:args+=['--session',a.session]
            if dual_capture.main(args):return 2
        raw=(directory/'first.json').read_bytes()
        b=json.loads(raw)
        check(b==json.loads((directory/'second.json').read_bytes()),'前后快照不同')
        sha=hashlib.sha256(raw).hexdigest()
        sheet_bytes=a.sheet.read_bytes() if a.sheet else None
        page=json.loads(sheet_bytes) if a.sheet else None
        profile=json.loads(a.profile.read_bytes()) if a.profile else None
        check(not a.profile or isinstance(profile,dict),'芯片配置文件无效')
        data=data_for(b,a.ground,page,profile=profile)
        data['review']['sheet_sha256']=hashlib.sha256(sheet_bytes).hexdigest() if sheet_bytes else None
        data['review']['catalog_sha256']=hashlib.sha256((ROOT.parent/'design/review_catalog.json').read_bytes()).hexdigest()
        if a.trial:
            from copy_center import board_stamp,read,verified_file
            from copy_review import bodies
            from copy_trial import one,manifest
            verified_file(a.trial)
            base=read(a.trial/'before.json')
            backup=a.trial/'backup'
            check(board_stamp(base)==board_stamp(b) and base['components']==b['components'],'历史与当前板图不符')
            check(manifest(backup)==read(a.trial/'manifest.json'),'历史备份变化')
            shapes=bodies(one(backup,'epcb2'),base,read(a.trial/'before-checks.json'))
            data['bodies78']={k:dict(box=v['box'],lock=v['lock']) for k,v in shapes.items()}
        result=None
        if a.conditions:
            config=json.loads(a.conditions.read_bytes())
            check(config['snapshot_sha256']==sha and config['ground']==a.ground,'配置与目标不一致')
            from dual_dc import analyze,scenarios
            result=analyze(b,config)
            result.update(snapshot_sha256=sha,cases=scenarios(result))
            data['spec']=result['spec']
            result['lug_labels']=['G'+str(data['lugs'].index(k)+1) if k in data['lugs'] else k for k in config['lugs']]
            from copper_view import build
            data['regions']=build(b,config['scale'])['regions']
        from review_spacing import attach_spacing
        attach_spacing(data)
        check(not a.plan_chip or any(t['chip']==a.plan_chip for t in data['stages']),'指定供电级不存在')
        if result and on_model:
            on_model(result)
        html=render(data,a.title,result,a.plan_chip)
        if not a.current:a.out.mkdir(parents=True,exist_ok=False)
        summary={k:data[k] for k in ('stages','unresolved','links','lugs','ground','supply','multi_pads','loops')}
        summary.update(snapshot_sha256=sha,has_sheet=bool(page),has_dual=bool(result))
        with (a.out/'review.json').open('x',encoding='utf8') as f:
            json.dump(dict(data['review'],snapshot_sha256=sha),f,ensure_ascii=False,indent=2,allow_nan=False)
        with (a.out/'topology.json').open('x',encoding='utf8') as f:
            json.dump(summary,f,ensure_ascii=False,indent=2)
        with (a.out/'index.html').open('x',encoding='utf8') as f:f.write(html)
        print('候选级 / 未识别电感 / 独立地孔',*(len(data[k]) for k in ('stages','unresolved','lugs')))
        print(a.out/'index.html')
        return 0
    except (ValueError,TypeError,KeyError,IndexError,OSError,ImportError,AttributeError,OverflowError,RuntimeError) as exc:
        print('工作台生成失败',exc,file=sys.stderr)
        return 2


if __name__=='__main__':sys.exit(main())
