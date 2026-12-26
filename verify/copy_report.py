"""Render a local, standalone before/after viewer from verified copy evidence."""
import argparse
import json
from pathlib import Path
from copy_review import clean, check_change
from copy_trial import verify_coverage


def render(folder,capture=None):
    def read(name):
        return json.loads((folder/(name+'.json')).read_text(encoding='utf8'))
    result=read('result')
    moves=result['moves']
    a,b=read('before'),read('after')
    check_change(a,b,moves)
    for board in (a,b):
        verify_coverage(board)
    before,after=read('before-checks'),read('after-checks')
    if not result['verified_reopen'] or not result['unchanged_source'] or not clean(before) or not clean(after):
        raise ValueError('not a clean accepted run')
    if read('repeat')!=b:
        raise ValueError('inconsistent capture')
    data=dict(moves=moves,parts=[],pads=[],vias=[],groups=[],pcb=b['pcb']['uuid'][:8])
    for e in (before,after):
        data['groups'].append({v['name']:v['count'] for v in e['d']['groups']})
    for name,board in [('before',a),('after',b)]:
        shapes=read(name+'-shapes')
        data['parts'].append({c['designator']:dict(x=c['x'],y=c['y'],shape=shapes[c['designator']]['shape'],
                              package=shapes[c['designator']]['name']) for c in board['components']})
        data['pads'].append([dict(x=p['x'],y=p['y'],ref=board['owners'].get(p['id']),size=p['pad'][1:3],
                                rot=p['rotation']) for p in board['pads']])
    data['vias']=[[v['x'],v['y'],v['diameter']/2] for v in b['vias']]
    data['changed']=sum(1 for p in a['pads'] if a['owners'].get(p['id']) in moves)
    data['rebuilt']=read('write')['rebuilt']
    from copy_quality import analyze
    data['quality']=analyze(a,b,moves,capture)
    js=Path(__file__).with_name('quality77.js').read_text(encoding='utf8')
    return Path(__file__).with_name('copy_report.html').read_text(encoding='utf8').replace('/*QUALITY*/',js).replace(
        '/*DATA*/',json.dumps(data,ensure_ascii=False,allow_nan=False).replace('<','\\u003c'),1)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('run',type=Path)
    p.add_argument('html',type=Path)
    p.add_argument('--capture',type=Path)
    args=p.parse_args()
    source=render(args.run,args.capture)
    with args.html.open('x',encoding='utf8') as out:
        out.write(source)
