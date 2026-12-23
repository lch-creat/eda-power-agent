"""Offline audit of legacy public pin/net lists. No reconstruction of missing pads."""
import argparse
from html import escape
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
from topology import infer
from supply_map import build


def inspect(board):
    parts={}
    missing=duplicate=0
    for p in board['pads']:
        ref,pin,net=p.get('d'),p.get('n'),p.get('net')
        if (not isinstance(ref,str) or not ref.strip() or type(pin) not in (int,str)
                or not str(pin).strip() or not isinstance(net,str)):
            missing+=1
            continue
        pins=parts.setdefault(ref,{})
        if str(pin) in pins:duplicate+=1
        pins[str(pin)]=net
    if missing or duplicate or not parts:
        return dict(reason=f'缺少位号、脚号或网络字段 {missing} 处，重复脚号 {duplicate} 处')
    if not any('GND' in p.values() for p in parts.values()):
        return dict(reason='未找到本示例指定的 GND')
    inferred=infer(parts,'GND')
    return dict(**build(parts,inferred,{}),unresolved=inferred['unresolved'])


def render(name,graph):
    rows=['<section><h2>'+escape(name)+'</h2>']
    if 'reason' in graph:
        rows.append('<strong>未判定</strong> · '+escape(graph['reason']))
    else:
        for n in graph['nodes']:
            level='第 '+str(n['depth'])+' 级' if n['depth'] else '级次待核实'
            caption=' · '.join([level,n['chip'],n['kind'],n['coil']])
            rows.append('<article><b>'+escape(caption)+'</b><p>'+escape(n['source'])+' → '+
                        escape(n['output'])+'</p>')
            if n['downstream']:rows.append('下游候选 '+escape('、'.join(n['downstream'])))
            for issue in n['issues']:rows.append('<small>'+escape(issue)+'</small>')
            rows.append('</article>')
        for n in graph['unresolved']:
            rows.append('<p>'+escape(n['coil']+' · '+n['reason'])+'</p>')
        for n in graph['unknown']:
            rows.append('<p>'+escape(n['chip']+' · 功能待查，不能仅凭对地电容判断为稳压器')+'</p>')
    return ''.join(rows)+'</section>'


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--out',type=Path,required=True)
    out=cli.parse_args().out
    results={p.parent.name:inspect(json.loads(p.read_bytes()))
             for p in sorted((ROOT/'cases').glob('*/geo.json'))}
    if not results:raise SystemExit('缺少案例目录')
    page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>电之所至 · 公开板复核</title><style>
body{margin:5vh auto;max-width:980px;padding:0 16px;background:#edf4f4;color:#123345;font:16px/1.6 system-ui}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:16px}
section{padding:18px;background:white;border-radius:16px}h2{margin:0}article{background:#edf7f6;border-left:4px solid #078274;padding:9px 16px;margin-top:12px}p{margin:6px 0}article p{font-size:20px;font-weight:600}small{display:block}strong{color:#914812}
</style><h1>电之所至 · 公开板复核</h1>
<p>只按留存的位号、引脚和网络判断直连候选。级次从可见上游开始。未验证芯片型号、开关状态、实际铜路或电压。</p><main>"""
    page+=''.join(render(k,v) for k,v in results.items())+'</main></html>'
    out.mkdir(parents=True,exist_ok=False)
    (out/'index.html').write_text(page,encoding='utf8')
    (out/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    for k,v in results.items():print(k,v.get('reason',str(len(v.get('nodes',[])))+' 个候选'))


if __name__=='__main__':main()
