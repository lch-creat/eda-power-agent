"""Read the focused schematic in an existing visible JLCEDA Pro session."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys

from current_board import EdaCli, EdaCliError, choose, visible, query, require, REASONS
from sheet_link import validate_sheet

SCRIPT = Path(__file__).resolve().parent / 'sch_js' / 'current_sheet.js'
MESSAGES = dict(REASONS, NO_DOCUMENT='请点击原理图画布', NOT_SHEET='当前焦点不是原理图图页',
                MULTIPLE='联动首版仅接收单图页、单 PCB 的工程',
                MISMATCH='工程、图页或所属板不匹配',
                INVALID_PIN='网表与图页的引脚编号不一致', INVALID_PART='器件数据缺失或归属不明',
                RENDER='原理图区域渲染失败或超出支持尺寸')


def capture(cli, sid, component_view=False):
    script=SCRIPT.with_name("component_view.js") if component_view else SCRIPT
    previous = None
    for _ in range(2):
        sheet = query(cli, ['invoke', '--session', str(sid), '--code-file', str(script),
                            '--timeout', '85000'])
        require(isinstance(sheet, dict), '缺少图页数据')
        require(sheet.get('ok') is True, MESSAGES.get(sheet.get('reason'), '图页采集失败'))
        if component_view:
            from topology import validate_page
            validate_page(sheet)
        else:
            validate_sheet(sheet)
        raw = json.dumps(sheet, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf8')
        if previous is not None:
            require(raw == previous, '图页或网表连续两次读取不一致，请暂停编辑后重试')
        previous = raw
    return sheet, raw


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cli')
    ap.add_argument('--session', help='可见会话 ID，多个窗口时必填')
    ap.add_argument('--out', type=Path, help='可选，新 JSON 文件，含图页局部渲染及网表')
    ap.add_argument('--component-view',action='store_true',help='只绑定器件位置与网表，不要求逐脚坐标')
    a = ap.parse_args(argv)
    try:
        exe = a.cli or os.environ.get('LCEDA_PRO_EXE') or shutil.which('lceda-pro')
        require(exe, '找不到 lceda-pro，请用 --cli 指定')
        cli = EdaCli(exe, work_dir=str(SCRIPT.parent))
        doctor = query(cli, ['doctor'])
        require(doctor.get('connected') is True and doctor.get('versionMatch') is True,
                '客户端未连接或版本不符')
        sid = choose(visible(cli), a.session)
        sheet, raw = capture(cli, sid, a.component_view)
        require(choose(visible(cli), a.session) == sid, '读取期间窗口发生变化')
        if a.component_view:
            pins = [dict(net=n) for part in sheet['parts'] for n in part['n'].values()]
        else:
            pins = [pin for part in sheet['parts'] for pin in part['pins']]
        print('当前原理图', len(sheet['parts']), '个器件，', len(pins), '个引脚，',
              len({p['net'] for p in pins if p['net']}), '个非空网络')
        if a.out:
            require(a.out.suffix.lower() == '.json', '请提供新的 JSON 文件名')
            a.out.parent.mkdir(parents=True, exist_ok=True)
            with a.out.open('xb') as f:
                f.write(raw)
            print('已保存图页，包含设计数据，仅供本地分析', a.out)
        return 0
    except FileExistsError:
        print('输出文件已存在，请使用新的文件名', file=sys.stderr)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError, EdaCliError) as exc:
        print('采集失败', exc, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
