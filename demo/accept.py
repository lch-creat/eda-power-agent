"""Reproduce the design, review and constrained-change paths offline."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from run import ROOT, check, near, row, run, run_all
from vendor.width42a.rank_width import rank
from power_tree_cli import run_pipeline
from widen_precheck import precheck


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    with path.open('x', encoding='utf8') as f:
        json.dump(obj, f, ensure_ascii=False, allow_nan=False, indent=2)


def accept(out):
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    fixtures = ROOT/'tests/fixtures'
    src = fixtures/'v05_case_b_snapshot.json'
    raw = src.read_bytes()
    cfg = fixtures/'v05_case_b_config.json'
    spec = fixtures/'v06_case_b_load_spec.json'
    policy = read(ROOT/'verify/vendor/width42a/policy.json')
    run(0, 'verify/assist.py', '12V转5V输出2A', '--model', 'TPS54302', '--out', out/'design')
    check(read(out/'design/answer.json')['status']=='DRAFT_ONLY', '应仅生成草稿')
    plan = read(out/'design/schematic/plan.json')
    check(len(plan['components'])==11 and len(plan['wires'])==46, '检查原理图计划')
    run(0, 'verify/assist.py', '选型 36-48V转12V输出3A', '--out', out/'range')
    choices = read(out/'range/selection.json')['rows']
    check([r['model'] for r in choices if not r['reasons']]==['TPS54360'], '范围筛选错误')
    run(0, 'verify/assist.py', '12V转5V', '--out', out/'missing')
    check(read(out/'missing/answer.json')['status']=='NEEDS_INPUT', '缺电流不得猜测')
    run_all(out/'examples')
    result, _ = run_pipeline(str(src),str(cfg),load_spec_path=str(spec))
    ranked = rank(raw,result,policy)
    check(ranked['status']=='PREVIEW_ONLY', '没有候选')
    edits = ranked['options'][0]['edits']
    check(len(edits)==2 and all(e['was_mil']==25 and e['target_mil']==50 for e in edits),'候选变化')
    options = dict(policy=policy,copper_thickness_um=35,widths_mil=policy['widths_mil'],
                   max_width_mil=policy['max_width_mil'])
    snapshot = read(src)
    clear = precheck(snapshot, edits, options)
    check(clear['all_accepted'], '候选空间检查失败')
    locked = read(src)
    for line in locked['lines']:
        if line['id']==edits[0]['id']:
            line['locked']=True
    refused = precheck(locked, edits, options)
    check(not refused['all_accepted'] and '"LOCKED"' in json.dumps(refused), '锁线时应拒绝整批')
    for e in edits:
        line, = [line for line in snapshot['lines'] if line['id']==e['id']]
        line['width']=e['target_mil']
    save(out/'hypothesis.json',snapshot)
    run(0,'verify/power_tree_cli.py','--snapshot',out/'hypothesis.json','--config',cfg,
        '--load-spec',spec,'--out-dir',out/'changed','--html')
    compare = []
    for load in ('A','B'):
        def volts(folder):
            return float(row(out/folder/'voltage_load_table.csv',工况='双开',负载=load)['端电压低_V'])
        v,w = volts('examples/02-load'),volts('changed')
        near(v,4.832 if load=='B' else 4.8775)
        near(w,4.856 if load=='B' else 4.8775)
        compare.append(dict(load=load,before_v=v,after_v=w))
    check(src.read_bytes()==raw,'源快照发生变化')
    save(out/'verification.json',dict(scope='OFFLINE_ONLY',write_authorized=False,
         snapshot_sha256=hashlib.sha256(raw).hexdigest(),tested=ranked['tested'],edits=edits,
         comparison=compare,precheck=clear,locked_control=refused))
    b=compare[1]
    (out/'index.html').write_text(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>电之所至 · 工程验收</title>
<style>body{{background:#edf3f4;color:#183645;margin:auto;max-width:1000px;padding:24px;font:16px/1.65 system-ui}}
header,article{{background:white;border-radius:18px;padding:24px;margin-bottom:16px}}
header{{background:#123747;color:white}}header b{{color:#87e5cc}}h1,h2,p{{margin:6px 0}}h2{{font-size:20px}}
strong{{font-size:24px;color:#086859}}a{{display:inline-block;margin:8px 8px 0 0;color:#006b62}}
main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:12px}}</style>
<header><b>电之所至　/　离线验收</b><h1>从电源设计到负载端复核</h1>
01 使用降压草稿，02–04 使用独立配电板。页面为模型试算，未操作 EDA。</header>
<main><article><h2>01　选型与画图</h2><strong>12 V → 5 V · 2 A</strong>
<p>11 个器件，46 段原理图导线。输入范围改变后重新筛选。缺电流时先追问。</p>
<a href="design/selection.html">查外围计算</a><a href="design/index.html">查看草稿</a>
<a href="range/selection.html">改成高压输入</a><a href="missing/index.html">缺电流</a></article>
<article><h2>02　双开时谁先欠压？</h2><strong>B 端 {b['before_v']:.3f} V</strong>
<p>回流抬升 62 mV，正线压降 56 mV。保持 A 不变，仅按电压约束，B 需从 1.50 A 降到 1.25 A。</p>
<a href="examples/02-load/voltreach_report.html">查看原板与回流</a><a href="examples/index.html">三个工程案例</a></article>
<article><h2>03　保留负载，修改哪段铜？</h2><strong>{b['before_v']:.3f} → {b['after_v']:.3f} V</strong>
<p>离线遍历 {ranked['tested']} 个组合。B 的正线和回流各一段从 25 加宽到 50 mil，余量由 −18 变为 +6 mV。A 仍为 4.8775 V。</p>
<a href="changed/voltreach_report.html">查改后试算</a></article>
<article><h2>04　其中一段已锁定怎么办？</h2><strong>整批拒绝</strong>
<p>在内存副本锁定候选线段，预检检出 LOCKED。源快照逐字节未变。空间预检没有授予写板权限，未执行真实 DRC。</p>
<a href="verification.json">查图元、约束与对照记录</a></article></main></html>""",encoding='utf8')
    print('Offline acceptance OK',out/'index.html')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=ROOT/'out/accept')
    try:
        accept(parser.parse_args().out)
    except FileExistsError:
        sys.exit('目录已存在，请用 --out 指定新目录')
