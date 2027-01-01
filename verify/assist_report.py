"""Small local result page for the five workflows. All board text is untrusted."""
from html import escape
from pathlib import Path


def page(r):
    title={'design':'电源设计','review':'工程审查','layout':'布局建议','expand':'增载试算','copy':'副本复验'}[r['task']]
    state={'CIRCUIT_DRAFT':'原理图逻辑草稿','LIBRARY_DRAFT':'系统库工程 · 原理图和 PCB 初排已重开',
           'SELECTION_ONLY':'已完成选型初筛','LOCAL_VERIFIED':'本地工程 · 保存重开复验通过','DRAFT_ONLY':'离线草稿','NEEDS_INPUT':'还需补充条件','REVIEW_ONLY':'已生成只读工作台',
           'BLOCKED':'规格未通过','SCENARIOS_ONLY':'情景计算 · 未作整板判定',
           'COPY_VERIFIED':'副本已重开复验','CONFIRMATION_REQUIRED':'等待确认 · 未写板'}[r['status']]
    body=[]
    def text(v):
        body.append('<p>'+escape(str(v))+'</p>')
    def link(name,path):
        body.append('<a href="'+escape(path,quote=True)+'">'+escape(name)+'</a>')
    if r['status']=='LIBRARY_DRAFT':
        link('原理图与 PCB 联动追踪','circuit.html#pcb')
        link('下载系统库工程 · PCB 未布线','library-project.zip')
        link('网表与焊盘验收','library-checks.json')
        text('重开 ERC 警告 '+str(len(r['live']['reopen']['erc']))+' 项 · 焊盘 '+str(r['live']['verify']['pads'])+' 个')
    if r['status'] in ('CIRCUIT_DRAFT','LIBRARY_DRAFT'):
        link('查看逻辑原理图与待办','circuit.html')
        link('下载独立逻辑图 · 未绑定封装','VoltReach.zip')
        link('器件核对表','parts.csv')
    if r.get('evidence'):link('查看手册定位与待核对项','evidence.html')
    if r.get('peripherals'):link('外围选型与手册依据','peripherals.html')
    if r.get('profile'):link('查看本次提取的器件资料卡','profile.json')
    if r.get('selection'):link('打开芯片对比与外围计算','selection.html')
    for key in ('scope','notice','question','reason'):
        if key in r:text(r[key])
    for item in r.get('assumptions',[]):text(item)
    if 'stages' in r:
        text('候选供电级 · '+('、'.join(r['stages']) or '尚未识别'))
    if r.get('results'):
        text('每次仅增载一路，另一支路保持原电流。表中电压按 '+'、'.join(r['rails'])+' 顺序显示。')
        def volts(vs):
            return ' / '.join(f'{v:.5f}' for v in vs)
        for trial in r['results']:
            lo,hi=trial['range_v']
            body.append('<section><h2>'+escape(trial['net'])+f"　{trial['before_a']:g} → {trial['after_a']:g} A</h2>")
            text(f'目标负载端电压 {lo:.5f} 至 {hi:.5f} V')
            body.append('<details><summary>逐个查看接地组合与两路电压</summary><div><table><tr><th>接地孔 ID</th><th>原工况 V</th><th>增载后 V</th><th>已知限制</th></tr>')
            for case in trial['cases']:
                label='、'.join(case['violations']) or ('条件内满足' if case['status']=='CONDITIONAL' else '未判定')
                body.append('<tr>'+''.join('<td>'+escape(v)+'</td>' for v in
                    [' / '.join(case['lugs']),volts(case['before_v']),volts(case['after_v']),label])+'</tr>')
            body.append('</table></div></details></section>')
        link('接着测算 · 确认地孔与源能力','board/index.html#increment')
        text('还需确认 · '+'、'.join(r['questions']))
    if 'moves' in r:
        for ref,(x,y) in r['moves'].items():
            text(f'{ref}　ΔX {x:g} mil　ΔY {y:g} mil')
        link('查看改前与改后','comparison.html')
    if 'workbench' in r:link('打开原工况工作台','board/index.html')
    if r['status']=='LOCAL_VERIFIED':
        c=r['counts']
        text(f"{c['components']} 个器件 · {c['pads']} 个焊盘 · {c['lines']} 段铜线 · {c['vias']} 个过孔")
        link('下载完整工程 ZIP','VoltReach-project.zip')
        text('请保留 project 完整目录，用嘉立创专业版打开其中的 .eprj3 文件。')
        text('ERC 和 DRC 仅检查已配置规则。电感、电容、接插件等无源件为占位封装，尚未核对量产料号。')
        for title,f in [('原理图 · 重开后导出','schematic.png'),('PCB · 重开数据绘制','pcb.svg')]:
            link(title,f)
            body.append('<img alt="'+title+'" src="'+f+'" style="width:100%;display:block;margin:12px auto">')
        link('原理图复验','sch-live/verify_report.json')
        link('PCB 复验','pcb-live/verify_report.json')
    if r['status'] in ('DRAFT_ONLY','LOCAL_VERIFIED'):
        link('设计核算','schematic/calc_summary.txt')
        link('原理图计划','schematic/plan.json')
        link('PCB 计划','pcb/pcb_plan.json')
    link('查看结构化结果','answer.json')
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>电之所至 · {title}</title>
<style>body{{margin:5vh auto;max-width:860px;padding:18px;background:#eff5f5;color:#193d48;font:16px/1.65 system-ui}}
main,section{{padding:18px;border-radius:16px;background:white;margin:16px 0}}section{{background:#f2f8f7}}
h2{{font-size:18px;margin:0}}b,summary{{color:#087568}}a{{display:inline-block;color:white;background:#086861;border-radius:9px;padding:9px 13px;margin:6px;text-decoration:none}}
div{{overflow:auto}}table{{width:100%;font-size:14px;white-space:nowrap}}td,th{{text-align:left;border-bottom:1px solid #d5e5e4;padding:6px}}summary{{cursor:pointer}}</style>
<b>电之所至　/　VoltReach</b><h1>{title}</h1><main><b>{state}</b>{''.join(body)}</main></html>"""
