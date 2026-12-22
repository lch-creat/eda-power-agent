"""Capture a consistent visible PCB and list endpoints without guessing their role."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import current_board as cb


def script():
    root=cb.SCRIPT.parent
    original=cb.SCRIPT.read_text(encoding='utf8')
    marker='const end=await focus();'
    cb.require(original.count(marker)==1,'读取脚本版本不匹配')
    ext='\n'.join((root/n).read_text(encoding='utf8') for n in ('capture_owners.inc.js','capture_fill.inc.js'))
    return original.replace(marker,ext+'\n'+marker)


def ports(board):
    owners=board['owners']
    keys=[p['id'] for p in board['pads']]
    refs=[c['designator'] for c in board['components']]
    cb.require(len(keys)==len(set(keys)) and len(refs)==len(set(refs)) and
               set(owners)<=set(keys) and set(owners.values())<=set(refs),'焊盘 ID 或器件归属不一致')
    cb.require(len(board['pcbs'])==1,'双路试算只支持单板工程')
    data={}
    for p in board['pads']:
        if not p.get('net'):continue
        ref=owners.get(p['id'])
        data.setdefault(p['net'],[]).append(dict(id=p['id'],label=f"{ref}.{p['padNumber']}" if ref else '独立焊盘',
                                              layer=p['layer'],x=p['x'],y=p['y'],drill=p.get('hole')))
    return data


def read(cli,sid):
    frames=[]
    with tempfile.TemporaryDirectory(prefix='voltreach-read-') as tmp:
        js=Path(tmp)/'read.js'
        js.write_text(script(),encoding='utf8')
        board,_=cb.capture(cli,sid,script=js,frames=frames)
    cb.require(len(frames)==2 and frames[0]==frames[1],'请保持画布不变再试')
    return board,frames,ports(board)


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cli')
    ap.add_argument('--session')
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args(argv)
    try:
        cb.require(not a.out.exists(),'输出目录已存在，请选择新目录')
        exe=a.cli or os.environ.get('LCEDA_PRO_EXE') or shutil.which('lceda-pro')
        cb.require(exe,'请用 --cli 指定嘉立创专业版可执行文件')
        cli=cb.EdaCli(exe,work_dir=str(cb.SCRIPT.parent))
        doctor=cb.query(cli,['doctor'])
        cb.require(doctor.get('connected') is True and doctor.get('versionMatch') is True,'连接或版本异常')
        sid=cb.choose(cb.visible(cli),a.session)
        board,frames,inventory=read(cli,sid)
        cb.require(cb.choose(cb.visible(cli),a.session)==sid,'读取时窗口状态改变')
        a.out.mkdir(exist_ok=False,parents=True)
        for name,data in zip(('first.json','second.json'),frames):
            with (a.out/name).open('xb') as f:f.write(data)
        with (a.out/'ports.json').open('x',encoding='utf8') as f:
            json.dump(inventory,f,ensure_ascii=False,indent=2)
        template=dict(snapshot_sha256=hashlib.sha256(frames[0]).hexdigest(),
                      ground=None,lugs=[None,None],scale=None,rho=None,copper_um=None,
                      length_mm=None,plating_um=None,rails=[dict(net=None,positive=None,out=None,
                      reference=None,source_v=None,amps=None,limits_v=None,max_a=None) for _ in range(2)])
        with (a.out/'conditions.json').open('x',encoding='utf8') as f:
            json.dump(template,f,ensure_ascii=False,indent=2)
        print('仅采集。尚未判断连通、压降和载流。')
        print('SHA256',hashlib.sha256(frames[0]).hexdigest())
        print('器件、焊盘、归属已确认、边框、填充对象',
              *(len(board[k]) for k in ['components','pads','owners','borders','copper']))
        print(a.out/'ports.json')
        return 0
    except (ValueError,KeyError,IndexError,TypeError,AttributeError,OSError,cb.EdaCliError,subprocess.SubprocessError) as e:
        print('采集失败',e,file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
