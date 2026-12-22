"""Validate a native sheet against a board. Bind selected pads via exact designator/pin/net."""
import argparse
import base64
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

import power_tree as pt
from board_intake import inventory


def require(test, message):
    if not test:
        raise ValueError(message)


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def name(x):
    return isinstance(x, str) and x and x == x.strip() and x.isprintable()


def validate_sheet(s):
    require(s.get('schema') == 'voltreach.sheet.1' and s.get('ok') is True and
            all(name(s.get(k)) for k in ['projectId','pcbId','pageId','schematicId','tabId']),
            '图页来源、状态或身份不完整')
    region = s['region']
    require(all(number(region[k]) for k in ['minX','minY','maxX','maxY']), '图页范围无效')
    w, h = region['maxX']-region['minX'], region['maxY']-region['minY']
    require(w > 0 and h > 0, '图页范围为空')
    require(isinstance(s['png'], str) and len(s['png']) <= 8000000, '图页过大或缺失')
    data = base64.b64decode(s['png'], validate=True)
    require(data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR') and
            data.endswith(b'IEND\xaeB\x60\x82') and len(data)>44, '图页 PNG 格式错误')
    width, height = struct.unpack('>II', data[16:24])
    require(0 < width <= 4096 and 0 < height <= 4096 and abs(height-width*h/w)<=2,
            '渲染尺寸和图页区域比例不一致')

    def point(p):
        require(all(number(p[k]) and region['min'+k.upper()] <= p[k] <= region['max'+k.upper()]
                    for k in ('x','y')), '图元坐标超出范围')
        return dict(x=p['x'], y=p['y'])

    refs, ids, names, parts = set(), set(), set(), []
    require(isinstance(s['parts'], list) and s['parts'], '器件列表缺失')
    for p in s['parts']:
        ref, pid = p['ref'], p['primitiveId']
        require(name(ref) and ref not in refs and name(pid) and pid not in ids, '位号或图元 ID 重复或无效')
        refs.add(ref)
        ids.add(pid)
        rows = []
        require(isinstance(p['pins'], list) and p['pins'], '引脚缺失')
        for pin in p['pins']:
            num, net = pin['num'], pin['net']
            key = f'{ref}.{num}'
            require(name(num) and key not in names and (net == '' or name(net)), '引脚重复或网络字段不合法')
            names.add(key)
            rows.append(dict(num=num, net=net, **point(pin)))
        parts.append(dict(ref=ref, pins=rows, **point(p)))
    return dict(parts=parts, png=s['png'], region={k:region[k] for k in ('minX','minY','maxX','maxY')})


def bind(sheet, board):
    view = validate_sheet(sheet)
    require(sheet['projectId'] == board['project']['uuid'] == board['pcb']['parentProjectUuid']
            and sheet['pcbId'] == board['pcb']['uuid'], '图页和 PCB 不属于同一工程或同一块板')
    inventory(board)
    require(all(isinstance(p.get('net'), str) for p in board['pads']),
            '焊盘缺少明确的网络字段，不能当作空网络')
    pads, issues = pt.build_pad_map(board)
    require(not any(issues.values()), '焊盘映射不唯一')
    require({p['ref'] for p in view['parts']} == {c['designator'] for c in board['components']},
            '两端器件位号集合不匹配')
    used = set()
    for p in view['parts']:
        for pin in p['pins']:
            key = p['ref'] + '.' + pin['num']
            pad = pads.get(key)
            require(pad and pad['designator'] == p['ref'] and pad['pin'] == pin['num'],
                    f'{key} 缺少唯一焊盘')
            require(pad['net'] == pin['net'], f'{key} 网络不一致')
            pin.update(padId=pad['pad_id'], px=pad['x'], py=pad['y'], layer=pad['layer'])
            used.add(key)
    require(used == set(pads), '存在未配对的 PCB 焊盘')
    return view

def export(sheet, board_raw, result=None):
    from v07_report import generator as gen
    base = Path(__file__).resolve().parent / 'v07_report'
    board = json.loads(board_raw.decode('utf-8-sig'))
    view = bind(sheet, board)
    view['lines'] = []
    for line in board['lines']:
        require(all(number(line[k]) for k in ('x1','x2','y1','y2','width')) and
                line['width']>0 and isinstance(line.get('net'), str), 'PCB 走线几何或网络无效')
        view['lines'].append({k:line[k] for k in ('x1','x2','y1','y2','width','net')})
    digest = hashlib.sha256(board_raw).hexdigest()
    style = (base/'cross_probe.css').read_text('utf8')
    js = (base/'cross_probe.js').read_text('utf8')
    if result is not None:
        require(result['input']['snapshot_sha256']==digest,'工程分析结果来自另一份快照')
        require(result.get('status') in ('partial','ok'), '该分析未能建图，请省略 --result 查看引脚')
        require(not board.get('pourData'), '快照含未建模区域，请省略 --result 仅查看引脚')
        payload = gen.build_payload(result,board,snapshot_sha256=digest)
        payload['crossProbe'] = view
        template = (base/'template.html').read_text('utf8')
        template = template.replace('</style>',style+'\n</style>',1).replace('<script>','<script>\n'+js+'\n',1)
        return gen.render_payload(payload,template)
    # A diagram-only page can be used before load currents and copper parameters are known.
    _, encoded, checksum = gen.encode_payload(view)
    return ("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>电之所至 · 图纸联动</title>
<style>body{margin:20px auto;padding:0 14px;max-width:1120px;color:#17344a;background:#eff4f6;font:15px/1.6 system-ui}
h1{font-size:24px;margin:5px 0}p{margin:6px 0 14px}"""+style+"""</style>
<h1>电之所至　/　原理图与 PCB 联动</h1>
<p>点击原图符号、引脚或下方焊盘。高亮表示网络归属，不代表实际导通或电流路径。此页不做供电判定。</p>
<div id="cross" class="cpHost"></div>
<script>"""+js+"""
(async()=>{
 const bytes=Uint8Array.from(atob('"""+encoded+"""'),c=>c.charCodeAt(0));
 const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('');
 if(hash!=='"""+checksum+"""')throw Error('digest');
 mountCrossProbe(document.getElementById('cross'),JSON.parse(new TextDecoder().decode(bytes)),()=>{});
})().catch(()=>document.getElementById('cross').textContent='图纸数据校验失败或浏览器不支持本地校验。');
</script></html>""")


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    for key in ['sheet','snapshot','result','out']:
        ap.add_argument('--'+key,type=Path,required=key!='result')
    a=ap.parse_args(argv)
    try:
        require(a.out.suffix.lower()=='.html','请指定新 HTML 文件')
        page=export(json.loads(a.sheet.read_bytes()),a.snapshot.read_bytes(),
                    json.loads(a.result.read_bytes()) if a.result else None)
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open('x',encoding='utf8',newline='\n') as f:
            f.write(page)
        print('已建立原理图与 PCB 引脚映射',a.out)
        if a.result:
            print('已附带原有分析。生成页面成功不代表电气通过。')
        return 0
    except FileExistsError:
        print('输出文件已存在，请换用新文件。',file=sys.stderr)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,IndexError) as exc:
        print('未生成联动图纸',exc,file=sys.stderr)
    return 2


if __name__=='__main__':
    sys.exit(main())
