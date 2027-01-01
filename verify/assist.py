"""Agent entry. User text can select analysis but can never authorize a write."""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import sys
from copy_center import read, require


def classify(text):
    if re.search(r'副本|改板|优化这些问题|帮我修改',text):
        return 'copy'
    if re.search(r'增加|再加|增载|扩容|加装|加一个|多带',text):
        return 'expand'
    if re.search(r'布局|布线|试排',text):
        return 'layout'
    if re.search(r'设计一个|帮我画|降压电源|生成原理图|\d\s*[vV]\s*(?:转|→)',text):
        return 'design'
    if re.search(r'审查|分析|检查|体检|复核',text):
        return 'review'
    raise ValueError('请指定设计、审查、增载、布局或副本复验')


def increment(text):
    hits=re.findall(r'(?<![\d.\-−])(\d+(?:\.\d+)?)\s*(mA|A)(?![A-Za-z])',text,re.I)
    require(len(hits)==1,'请单独指定一个增量，例如增加 500 mA')
    value,unit=hits[0]
    n=float(value)/(1000 if unit.lower()=='ma' else 1)
    require(math.isfinite(n) and n>0,'增量必须为正')
    return n


def selection(a, report):
    from buck_compare import sheet
    save(a.out/'selection.json',report)
    (a.out/'selection.html').write_text(sheet(report),encoding='utf8')


def design(a):
    from buck_select import screen, parse, check_template, QUERY
    hit=QUERY.fullmatch(re.sub(r'\s+', '', a.request))
    range_only=hit and (hit.group(2) or float(hit.group(1))!=12 or float(hit.group(3))!=5)
    if a.model or a.profile or '选型' in a.request or range_only:
        from buck_select import LIB
        from fixed_ldo import resolve,screen_linear
        if a.datasheet:
            from datasheet import extract,index_result
            parse(a.request)
            try:
                card=extract(a.datasheet,a.model)
            except ImportError as exc:
                raise ValueError('读取 PDF 请安装 requirements-datasheet.txt') from exc
            except Exception as exc:
                raise ValueError('PDF 无法核实，停止生成。'+(str(exc) if isinstance(exc,ValueError) else '检查文件与文本层')) from exc
            if card.get('mode')=='review':
                return index_result(card,a.out)
            a.profile=a.out/'profile.json'
            save(a.profile,[card])
        if a.profile:
            from fixed_ldo import DEFAULT
            records=json.loads(a.profile.read_bytes())
            if not isinstance(records,list) or len(records)!=1 or not isinstance(records[0],dict):
                raise ValueError('每份外部资料卡须有且仅有一个型号')
            card=records[0]
            identities={card['model'],*card['aliases']}
            for built in json.loads(LIB.read_bytes())+json.loads(DEFAULT.read_bytes()):
                if identities.intersection([built['model'],*built['aliases']]) or (
                    card.get('device') and card['device'].get('uuid')==built['device']['uuid']):
                    if a.datasheet or (card.get('pdf_sha256') and not card.get('device') and
                                        built['family']=='fixed_ldo' and card.get('package')=='DBV' and
                                        card.get('aliases')==built['aliases']):
                        keys=('model','doc','pins','enable','vin_v','max_a','family','output_v','dropout_v','cin_uf','cout_uf','cout_max_uf','datasheet')
                        require(all(card.get(k)==built.get(k) for k in keys),'手册与内置器件冲突')
                    else:
                        require(card==built,'资料卡与内置器件冲突，禁止覆盖')
        linear=resolve(a.model,a.profile)
        report=(screen_linear(*parse(a.request),linear) if linear else
                screen(*parse(a.request),model=a.model,path=a.profile or LIB))
        chosen=next((x for x in report['rows'] if x['model']==report['selected']),None)
        if (chosen and not chosen['reasons'] and '选型' not in a.request
                and (a.profile or a.inventory or a.bind_library or not chosen['template']) and not a.create_local):
            from buck_circuit import export,compile_circuit
            selection(a,report)
            from passive_screen import write
            compile_circuit(report)
            write(report,a.out,a.inventory)
            result=export(report,a.out)
            result['peripherals']='peripherals.html'
            if a.datasheet:result['profile']='profile.json'
            if a.bind_library:
                from library_draft import generate
                result['live']=generate(compile_circuit(report),a.out)
                result.update(status='LIBRARY_DRAFT',scope='新建工程已重开，核对原理图网表与 PCB 初排焊盘。尚未布线、复核热设计或完成器件选型。')
            return result
        if '选型' in a.request or not chosen or not chosen['template'] or a.profile:
            selection(a,report)
            rejected=chosen['reasons'] if chosen else []
            empty=not any(not x['reasons'] for x in report['rows'])
            reason='、'.join(rejected) or ('没有符合基本条件的型号' if empty else '仅完成初筛，详见候选与外围计算')
            return dict(status='BLOCKED' if rejected or empty or a.create_local else 'SELECTION_ONLY',
                        reason=reason,model=report['selected'],scope='未生成图纸，未写入 EDA。请指定 --model 生成参数化草稿；--create-local 只用于旧版固定布线示例。')

    import sch_gen,sch_spec,pcb_gen
    # Only accept a single unambiguous fixed voltage and continuous output.
    text=re.sub(r'\s+','',a.request)
    m=re.fullmatch(r'(?:帮我)?(?:设计一个|画一个)?(\d+(?:\.\d+)?)[vV](?:转|→)(\d+(?:\.\d+)?)[vV][，,、]?(?:持续)?输出(\d+(?:\.\d+)?)(mA|A)的?(?:降压电源)?(?:[，,]?并画出原理图和PCB)?[。.]?',text,re.I)
    if not m:
        return dict(status='NEEDS_INPUT',question='请确认单路持续工况，例如 12V转5V、输出2A。其他拓扑、峰值或输入范围请单独核对。')
    vin,vout,amps,unit=m.groups()
    current=float(amps)/(1000 if unit.lower()=='ma' else 1)
    require(float(vin)==12 and float(vout)==5,'自动草稿目前只支持固定 12 V 转 5 V')
    require(float(vin)>float(vout)==5 and 0<current<100,'当前草稿只支持降压至 5 V 和正的持续电流')
    require(current>=.001 and float(f'{current:g}')==current,'请使用可精确表示的持续负载电流，最小 1 mA')
    normalized=f'用 {vin} V 输入，给 5 V 负载供电，A 持续 {current:g} A。请用 TPS54302 生成嘉立创可编辑原理图'
    notes=['候选芯片 TPS54302；单路 J2，J3 同网备用；按持续负载、±3% 和输入纹波 0.4 V 峰峰值试算。']
    spec=sch_spec.build_spec(normalized,meta_notes=notes)
    spec['original_request']=a.request
    report=screen(float(vin),float(vin),float(vout),current,a.model or 'TPS54302')
    check_template(report,spec)
    selection(a,report)
    f=a.out/'spec.json'
    save(f,spec)
    rc=sch_gen.main(['plan','--spec',str(f),'--out-dir',str(a.out/'schematic')])
    if rc==3:
        return dict(status='BLOCKED',reason='计算闸门未通过，请核对 schematic 目录中的报告')
    require(rc==0,'原理图计划未通过')
    from buck_select import verify_plan
    verify_plan(report,read(a.out/'schematic/plan.json'))
    require(pcb_gen.main(['plan','--out-dir',str(a.out/'pcb')])==0,'PCB 几何计划未通过')
    if a.create_local:
        from local_design import generate
        return dict(generate(a.out,current),assumptions=notes,amps=current)
    return dict(status='DRAFT_ONLY',assumptions=notes,amps=current,
                scope='原理图和 PCB 为离线计划，未写入 EDA。确认参数和空白隔离工程后才能生成可编辑工程。')


def expansion(model,delta,target):
    from dual_dc import budget
    spec=model['spec']
    rails=spec['rails']
    limits=[r.get('limits_v') for r in rails]
    caps=[r.get('max_a') for r in rails]
    matrix=model['meshes'][-1]['matrix']
    require(not target or target in [r['net'] for r in rails],'未找到目标电源网络')
    results=[]
    for k,r in enumerate(rails):
        if target and r['net']!=target:
            continue
        loads=[dict(x) for x in rails]
        loads[k]['amps']+=delta
        require(math.isfinite(loads[k]['amps']),'增流数值越界')
        cases=[]
        for i in range(len(spec['lugs'])):
            for j in range(len(spec['lugs'])):
                def calc(rs):
                    return budget(model['forward'],matrix,rs,(i,j),k,limits,caps)
                before,after=calc(rails),calc(loads)
                stamps=[]
                for index,(row,rail) in enumerate(zip(after['rows'],loads)):
                    if caps[index] is not None and rail['amps']>caps[index]+1e-10:
                        stamps.append(rail['net']+' 电流超限')
                    if limits[index] and rail['amps']>0:
                        low,high=limits[index]
                        if not low-1e-10<=row['terminal_v']<=high+1e-10:
                            stamps.append(rail['net']+' 电压越限')
                cases.append(dict(lugs=[spec['lugs'][i],spec['lugs'][j]],
                    before_v=[v['terminal_v'] for v in before['rows']],
                    after_v=[v['terminal_v'] for v in after['rows']],violations=stamps,
                    status='LIMIT_EXCEEDED' if stamps else
                        'CONDITIONAL' if all(x is not None for x in limits+caps) and after.get('inside') else 'UNDETERMINED'))
        vals=[c['after_v'][k] for c in cases]
        results.append(dict(net=r['net'],before_a=r['amps'],after_a=loads[k]['amps'],
                            range_v=[min(vals),max(vals)],cases=cases))
    missing=[]
    if not target:missing.append('新增模块接哪一路')
    missing.extend(['两路实际使用的接地孔','两路源端可同时提供的总输出功率'])
    for r in rails:
        if r.get('limits_v') is None:missing.append(r['net']+' 负载允许电压范围')
        if r.get('max_a') is None:missing.append(r['net']+' 电流上限')
    return dict(status='SCENARIOS_ONLY',add_a=delta,questions=missing,rails=[r['net'] for r in rails],
                results=results,scope='两路保持独立源电压，逐路单独增加负载。范围仅为所列接地组合试算，未验证热性能和上游容量。')


def save(path,obj):
    with path.open('x',encoding='utf8') as f:
        json.dump(obj,f,ensure_ascii=False,allow_nan=False,indent=2)


def board(a,task):
    import workbench
    delta=increment(a.request) if task=='expand' else None
    src=a.capture or a.out/'read'
    if not a.capture:
        import dual_capture
        args=['--out',str(src)]
        if a.session:args.extend(['--session',a.session])
        require(dual_capture.main(args)==0,'请打开目标 PCB 画布，多窗口时明确 --session')
    page=src/'sheet.json'
    cfg=src/'conditions.json'
    args=['--capture',str(src),'--out',str(a.out/'board')]
    if page.is_file():args+=['--sheet',str(page)]
    if a.trial:args+=['--trial',str(a.trial)]
    if a.chip:args+=['--plan-chip',a.chip]
    if cfg.is_file():
        spec=read(cfg)
        if spec.get('ground') and all(r.get('net') for r in spec['rails']):
            args+=['--conditions',str(cfg),'--ground',spec['ground']]
    if '--conditions' in args:
        try:
            import numpy
            import scipy
        except ImportError as exc:
            raise ValueError('双路分析需要 NumPy、SciPy，请运行 python -m pip install -r requirements-analysis.txt') from exc
    models=[]
    def capture_model(model):
        if task=='expand':
            names=[r['net'] for r in model['spec']['rails']]
            require(not a.target or a.target in names,'未找到目标电源网络')
            model['increment_request']=dict(amps=delta,target=a.target)
        models.append(model)
    require(workbench.main(args,on_model=capture_model)==0,'请检查工程身份、工况与依赖项')
    info=read(a.out/'board/topology.json')
    result=dict(status='REVIEW_ONLY',workbench='board/index.html',snapshot=info['snapshot_sha256'],
                stages=[s['chip'] for s in info['stages']],sheet=info['has_sheet'],dual=info['has_dual'])
    if not page.is_file():result['notice']='缺同版原理图，只审查已识别 PCB 信息，未验证功能脚。'
    if task=='expand':
        if models:
            result.update(expansion(models[0],delta,a.target))
        else:
            result.update(status='NEEDS_INPUT',add_a=delta,question='请确认供电网络、负载正负端、源电压、现有电流及铜参数。双路请补齐 conditions.json，单源显式树使用 ask_board.py。')
    return result


def copy_flow(a):
    from copy_center import inspect_project,execute,render,verified_file
    if not a.apply_copy:
        return dict(status='CONFIRMATION_REQUIRED',question='请先选定本地单板工程及工作台导出的计划，核对位号与位移后明确授权仅改副本。')
    require(a.project and a.plan,'缺少 --project 或 --plan')
    plan=read(a.plan)
    exe=shutil.which('lceda-pro')
    require(exe,'未找到嘉立创客户端')
    home=a.out/'history'
    scan=inspect_project(a.project,home,exe)
    if a.capture:
        from copy_quality import context
        context(scan['board'],a.capture)
    job=execute(scan,plan,home,exe)
    result=dict(status='COPY_VERIFIED',job=job.name,moves=plan['moves'],
                project=str(verified_file(job).relative_to(a.out.resolve())))
    with (a.out/'comparison.html').open('x',encoding='utf8') as f:
        f.write(render(job,a.capture))
    return dict(result,report='comparison.html')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('request')
    p.add_argument('--out',required=True,type=Path)
    for key in ('capture','project','plan','trial'):
        p.add_argument('--'+key,type=Path)
    p.add_argument('--session')
    p.add_argument('--target')
    p.add_argument('--chip')
    p.add_argument('--datasheet',type=Path,help='本地原厂 PDF，指定完整订货号，仅离线')
    p.add_argument('--inventory',type=Path,help='本地电感和电容候选 JSON')
    p.add_argument('--profile',type=Path,help='独立 Buck 或固定 LDO 资料卡 JSON，请同时指定型号')
    p.add_argument('--bind-library',action='store_true',help='新建并核验本地系统库工程和 PCB 初排')
    p.add_argument('--model',help='设计用芯片型号，不是板上位号')
    p.add_argument('--create-local',action='store_true',help='仅为设计请求新建本地工程并保存重开复验')
    p.add_argument('--apply-copy',action='store_true')
    a=p.parse_args(argv)
    try:
        task=classify(a.request)
        if a.datasheet or a.inventory:
            require(not (a.datasheet and (a.profile or a.bind_library)),'手册提取仅允许独立离线设计')
            require(not a.inventory or '选型' not in a.request,'器件候选请用于指定型号的设计')
        if a.profile or a.bind_library or a.datasheet or a.inventory:
            require(task=='design' and a.model and not any((a.create_local,a.project,a.session,a.capture,
                    a.plan,a.chip,a.target,a.trial,a.apply_copy)), '须单独指定型号，不能混用其他写入或工程参数')
            require(not a.bind_library or '选型' not in a.request,'选型请求仅作比较')
        require(a.model is None or (task=='design' and a.model.strip()),'--model 仅用于降压设计，请指定型号')
        require(task!='design' or not a.chip,'设计请用 --model 指定型号')
        require(not a.create_local or '选型' not in a.request,'选型请求不能写入 EDA')
        require(not a.create_local or (task=='design' and not any((a.apply_copy,a.project,a.plan,a.trial,a.session,a.capture,a.target,a.chip))),
                '新建设计不得指定已有工程、会话或副本计划')
        require(not a.apply_copy or ('副本' in a.request and re.search('修改|优化|移动|应用',a.request)
                and not re.search('不要|不允许|禁止|仅预览|只读|暂不|别改|不改|不写|不动|不执行|不应用|先看|仅检查',a.request)),
                '应用需明确要求修改副本，遇只读或否定表述停止')
        require(not (a.capture and a.session),'离线回放与现场会话互斥')
        require(not a.apply_copy or task=='copy','写入开关仅限副本任务')
        require(not a.project or task=='copy','工程路径只用于副本任务')
        require(not a.target or task=='expand','目标网络只用于增载任务')
        for source in (a.project.parent if a.project else None,a.capture,a.trial):
            require(not source or not a.out.resolve().is_relative_to(source.resolve()),'输出目录不得位于输入工程或证据内')
        a.out.mkdir(exist_ok=False,parents=True)
        result=design(a) if task=='design' else copy_flow(a) if task=='copy' else board(a,task)
        result['task']=task
        if task=='design' and (a.out/'selection.html').exists():result['selection']='selection.html'
        save(a.out/'answer.json',result)
        from assist_report import page
        with (a.out/'index.html').open('x',encoding='utf8') as f:
            f.write(page(result))
        print(result['status'],a.out/'index.html')
        return 3 if result['status']=='BLOCKED' else 0
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,RuntimeError,OSError,ImportError,ArithmeticError) as exc:
        print('未完成：',exc,file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
