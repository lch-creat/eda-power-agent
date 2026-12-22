"""Read a visible JLCEDA Pro PCB without opening or changing documents."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from board_intake import inventory
from sch_gen import EdaCli, EdaCliError

SCRIPT = Path(__file__).resolve().parent / 'pcb_js' / 'current_pcb.js'
REASONS = {
    'NO_DOCUMENT': '当前没有活动文档，请打开工程并点击 PCB 画布',
    'NOT_PCB': '当前文档不是 PCB，请点击目标 PCB 画布',
    'NOT_READY': '文档仍在加载，请等就绪后重试',
    'NO_IDENTITY': '无法确认标签页与所属工程',
    'MISMATCH': '活动文档与工程 PCB 列表不一致',
    'FOCUS_CHANGED': '读数期间切换了文档，请保持 PCB 画布打开',
}


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def query(cli, args):
    env = cli.run(args, timeout=90)
    if not isinstance(env, dict) or env.get('ok') is not True:
        reason = (env.get('error') or {}).get('code') if isinstance(env, dict) else None
        raise ValueError(f'嘉立创 {args[0]} 调用失败 ({reason})')
    return env.get('value')


def visible(cli):
    sessions = query(cli, ['session', 'list'])
    require(isinstance(sessions, list), '会话列表不可读')
    return [s for s in sessions if s.get('status') == 'alive'
            and s.get('headless') is False and s.get('sessionId')]


def choose(sessions, sid):
    if sid is not None:
        sessions = [s for s in sessions if s['sessionId'] == sid]
    require(sessions, '没有匹配的可见会话，请打开嘉立创专业版的目标 PCB')
    require(len(sessions) == 1, '可见窗口不唯一，请用 --list 查看并用 --session 指定窗口')
    return sessions[0]['sessionId']


def capture(cli, sid, *, script=SCRIPT, frames=None):
    previous = None
    for _ in range(2):
        value = query(cli, ['invoke', '--session', str(sid), '--code-file', str(script),
                            '--timeout', '60000'])
        require(isinstance(value, dict), '未收到 PCB 数据')
        require(value.get('ok') is True, REASONS.get(value.get('reason'), '当前文档读取失败'))
        require(value.get('liveRead') is True and value.get('tabId') and
                value['project'].get('uuid') and
                value['project']['uuid'] == value['pcb'].get('parentProjectUuid')
                and value.get('docReady') is True and value.get('errors') == [],
                '快照身份或就绪状态异常')
        coverage = value['liveCoverage']
        counts = coverage['counts']
        require(isinstance(coverage['unsupported'], list) and
                set(counts) == {'Pour','Poured','Fill','Region','Arc'}, '覆盖范围不完整')
        if coverage['unsupported'] or any(type(n) is not int or n != 0 for n in counts.values()):
            value['pourData'] = {'complete': False, 'reasons': coverage['unsupported']}
        raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf8')
        if previous is not None:
            require(previous == raw, '连续两次读取不一致，请暂停编辑并重新读取')
        if frames is not None:
            frames.append(raw)
        previous = raw
    return value, raw


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli', help='嘉立创专业版可执行文件')
    parser.add_argument('--list', action='store_true', help='仅列出可见会话')
    parser.add_argument('--session', help='多窗口时指定可见会话 ID')
    parser.add_argument('--net', help='仅筛选显示的网络，保存时仍保留整板')
    parser.add_argument('--out', type=Path, help='可选，新建本地 JSON 快照')
    a = parser.parse_args(argv)
    try:
        exe = a.cli or os.environ.get('LCEDA_PRO_EXE') or shutil.which('lceda-pro')
        require(exe, '找不到 lceda-pro，请用 --cli 指定路径')
        cli = EdaCli(exe, work_dir=str(SCRIPT.parent))
        doctor = query(cli, ['doctor'])
        require(doctor.get('connected') is True and doctor.get('versionMatch') is True,
                '嘉立创未连接或版本不符，请核对已打开的客户端')
        sessions = visible(cli)
        if a.list:
            for s in sessions:
                print(s['sessionId'], s.get('origin'), s.get('title') or '未命名窗口')
            print('可见窗口数', len(sessions))
            return 0
        sid = choose(sessions, a.session)
        snap, raw = capture(cli, sid)
        require(choose(visible(cli), a.session) == sid, '窗口在读取期间发生变化')
        print('当前 PCB', snap['pcb']['uuid'], '快照 SHA256', hashlib.sha256(raw).hexdigest())
        print('器件、焊盘、走线、过孔', *(len(snap[k]) for k in ('components','pads','lines','vias')))
        print('当前画布快照，未检查 DRC 或飞线。')
        if snap.get('pourData'):
            print('仅供查看，存在未建模或无法确认的图元或层叠', snap['liveCoverage'])
        if a.out:
            require(a.out.suffix.lower() == '.json', '输出文件须为新 JSON')
            a.out.parent.mkdir(parents=True, exist_ok=True)
            with a.out.open('xb') as f:
                f.write(raw)
            print('已保存快照', a.out)
        if len(snap['pcbs']) != 1:
            print('多板工程，仅采集当前 PCB，暂不进入单板求解')
            return 2
        parts = inventory(snap)
        selected = {key: nets for key, nets in parts.items() if not a.net or a.net in nets}
        require(selected, '指定网络没有匹配的焊盘')
        print(json.dumps(selected, ensure_ascii=False))
        return 0
    except FileExistsError:
        print('输出已存在，请指定新文件。', file=sys.stderr)
    except (ValueError, OSError, TypeError, AttributeError, KeyError, EdaCliError,
            subprocess.SubprocessError) as exc:
        print('读取或端点识别未完成。', exc, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
