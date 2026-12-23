"""Run all three offline demonstrations and verify their engineering outcomes."""
import argparse
import csv
import hashlib
import html
import json
import math
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
from boost import build


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def near(x,y):
    check(math.isclose(float(x),y,rel_tol=1e-8,abs_tol=1e-9),f'{x} != {y}')


def run(expected,*args):
    p=subprocess.run([sys.executable,'-B',*map(str,args)],cwd=ROOT,capture_output=True)
    if p.returncode!=expected:
        sys.stderr.buffer.write(p.stderr[-1000:])
        raise ValueError(f'{args[0]} exit {p.returncode}, expected {expected}')


def row(path,**where):
    with path.open(encoding='utf-8-sig',newline='') as f:
        matches=[r for r in csv.DictReader(f) if all(r[k]==v for k,v in where.items())]
    check(len(matches)==1,'找不到唯一工况')
    return matches[0]


def run_all(out):
    out=out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    a,b,c=out/'01-buck',out/'02-load',out/'03-boost'
    run(0,'verify/joint_review.py','--net','tests/fixtures/tps54302_review.net',
        '--pcb','tests/fixtures/v05_compat_v042_snapshot.json',
        '--config','design/examples/joint_review.json','--out',a)
    r=json.loads((a/'review.json').read_bytes())
    lo=r['electrical']['feedback']['min_v']
    near(lo,4.8660113986014)
    check(r['status']=='REVIEW_REQUIRED' and r['path']['status']=='partial'
          and r['release_authorized'] is False,'案例一不应放行')
    run(1,'verify/power_tree_cli.py','--snapshot','tests/fixtures/v05_case_b_snapshot.json',
        '--config','tests/fixtures/v05_case_b_config.json','--load-spec','tests/fixtures/v06_case_b_load_spec.json',
        '--out-dir',b,'--html')
    load=row(b/'voltage_load_table.csv',工况='双开',负载='B')
    limit=row(b/'voltage_inverse_table.csv',工况='双开',目标负载='B')
    check(load['判定']=='FAIL' and limit['触限上限']=='B:min_v','案例二应检出 B 欠压')
    for k,v in [('端电压低_V',4.832),('正线压降_mV',56),('回流地抬升_mV',62),('下限余量_mV',-18)]:
        near(load[k],v)
    near(limit['最大可行电流_A'],1.25)
    near(limit['需减少_A'],.25)
    c.mkdir()
    review=build(c)
    (c/'review.json').write_text(json.dumps(review,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    stage,=review['stages']
    near(stage['label']['volts'],6.6)
    near(stage['catalog']['volts'],5)
    check(stage['upper']==['R1'] and stage['lower']==['R2'] and stage['changed'],'案例三未识别分压差异')
    cards=[
        ('降压板联合审查','5 V 输出还能掉多少？',f'{(lo-4.85)*1000:.2f} mV','下限预算',
         '依据原理图网表和 PCB 快照。回流路径证据不全，整板仍待复核。','01-buck/review.html'),
        ('双负载配电','两路同时开，谁先欠压？',load['端电压低_V'].rstrip('0')+' V','B 端电压',
         '切到双开，观察 B。将 B 从 1.5 A 调至 1.25 A，查看电压下限。','02-load/voltreach_report.html'),
        ('升压教学电路','为什么料号和图纸算得不同？',f"{stage['label']['volts']:.1f} / {stage['catalog']['volts']:.1f} V",'图纸 / 料号',
         '点 U1 电压差异，展开修改预览，再点按图纸恢复全部阻值。电路为教学示意。','03-boost/index.html')]
    links=[]
    hashes={}
    for i,(name,title,value,caption,action,href) in enumerate(cards,1):
        check((out/href).stat().st_size>1000,href)
        links.append(f'<a href="{href}"><small>0{i}　{name}</small><h2>{title}</h2><strong>{html.escape(value)}</strong><span>{caption}</span><p>{action}</p><b>打开报告　→</b></a>')
    for rel in ['01-buck/review.json','02-load/voltage_load_table.csv','02-load/voltage_inverse_table.csv','03-boost/review.json']:
        hashes[rel]=hashlib.sha256((out/rel).read_bytes()).hexdigest()
    (out/'manifest.json').write_text(json.dumps(dict(schema=1,verified=3,sha256=hashes),indent=2),encoding='utf8')
    (out/'index.html').write_text("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>电之所至 · 三个电源案例</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#ecf3f5;color:#153844;font:16px/1.7 "Microsoft YaHei",sans-serif}
header{background:#0d303b;color:#fff;padding:42px 6% 64px}header div,main,footer{max-width:1240px;margin:auto}
header b{color:#80e3c9;letter-spacing:2px}h1{font-size:clamp(26px,3vw,42px);margin:16px 0 5px}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:18px;margin-top:-32px}
a{display:flex;flex-direction:column;color:inherit;text-decoration:none;min-width:0;border:1px solid #d5e3e6;padding:26px;border-radius:18px;background:white;box-shadow:0 6px 20px #1238430a}
a:hover,a:focus{outline:2px solid #148576}small,b{font-weight:bold;color:#087467}h2{font-size:21px;margin:18px 0}
strong{font-size:34px;line-height:1.4}p,span,footer{color:#526e7a}p{flex:1}a:nth-child(2) strong{color:#aa471b}footer{padding:23px 0;font-size:14px}
section{padding:0 5%}</style><header><div><b>电之所至　 /　 VOLTREACH</b>
<h1>从原理图到负载端，查清电压差在哪里</h1>三个案例已复现　·　离线只读　·　无需打开 EDA</div></header>
<section><main>"""+''.join(links)+"""</main><footer>复现通过表示结果与预期相符。第二例特意保留欠压，所有电压均为模型计算值。</footer></section></html>""",encoding='utf8')
    return out/'index.html'


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out',type=Path,default=ROOT/'out/demo')
    args=ap.parse_args()
    try:
        print('3/3 OK',run_all(args.out))
    except FileExistsError:
        sys.exit('输出已存在，请指定新目录，例如 --out out/demo2')
    except (OSError,ValueError,KeyError,TypeError,IndexError) as exc:
        sys.exit('未通过复核 '+str(exc))
