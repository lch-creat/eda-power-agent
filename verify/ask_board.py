"""Agent entry for read-only two-load expansion checks."""
import argparse
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys

import board_intake as bi
import current_board as cb


def answer(report):
    if report.get('status') != 'COMPUTED':
        return {'status':'UNDETERMINED', 'reason':report.get('reason') or '模型不完整'}
    cases = report['cases']
    interval = cases['双开']['on_interval']
    result = dict(status='COMPUTED', target=interval['target'],
                  baseline=cases['双开']['case_verdict'],
                  after=cases['增载后']['case_verdict'],
                  all_cases=report['verdict']['engineering'],
                  bounds={k:interval[k] for k in ('status','min_a','max_a','binding','lower_binding',
                                                  'increase_available_a','reduce_required_a')})
    for name,key in [('双开','before'),('增载后','trial')]:
        case = cases[name]
        result[key] = dict(target_a=case['on_interval']['now_a'], total_a=case['total_current_a'],
                           current_limits=case['current_limits'],
                           loads={k:{f:v[f] for f in ('terminal_v_low','terminal_v_high',
                                                      'margin_low_mv','margin_high_mv','status')}
                                  for k,v in case['loads'].items()})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--cli')
    parser.add_argument('--session')
    parser.add_argument('--snapshot',type=Path,help='仅回放指定快照，不连接 EDA')
    parser.add_argument('--expect',help='上次对话读取的快照 SHA256')
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--add',required=True)
    parser.add_argument('--net')
    parser.add_argument('--rails',nargs=2)
    parser.add_argument('--source')
    parser.add_argument('--load',nargs=3,action='append')
    parser.add_argument('--vary')
    parser.add_argument('--volts',nargs=2)
    parser.add_argument('--limits',nargs=2)
    parser.add_argument('--copper',nargs=3)
    parser.add_argument('--feedback',choices=['none','local_pad'])
    parser.add_argument('--explicit-only',action='store_true')
    parser.add_argument('--source-max')
    a = parser.parse_args(argv)
    try:
        bi.current(a.add)
        bi.check(not (a.snapshot and (a.cli or a.session)), '回放不能同时选择现场会话')
        a.out.mkdir(parents=True,exist_ok=False)
        path = a.out/'snapshot.json'
        if a.snapshot:
            with path.open('xb') as dest:
                dest.write(a.snapshot.read_bytes())
        else:
            args = ['--out',str(path)]
            if a.cli: args.extend(['--cli',a.cli])
            if a.session: args.extend(['--session',a.session])
            with contextlib.redirect_stdout(io.StringIO()) as log:
                rc = cb.main(args)
            if rc:
                if path.exists(): print('采集未通过，请检查板卡数量和端点映射。',file=sys.stderr)
                return 2
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        bi.check(a.expect is None or a.expect == digest, '当前板或内容发生变化，请重新确认端点和参数')
        snap = json.loads(raw.decode('utf-8-sig'))
        parts = bi.inventory(snap)
        selected = {k:v for k,v in parts.items() if not a.net or a.net in v}
        bi.check(selected,'未找到指定网络')
        info = dict(origin='offline' if a.snapshot else 'current',sha256=digest,add=a.add,
                    scope='双开时同一端子增流，仅计算平面铜压降，不含温升及接触电阻',
                    source_limit_checked=a.source_max is not None)
        questions = dict(rails='供电和回流网络',source='电源正负端点',load='两路负载端点和现有电流',
                         vary='哪一路增流',volts='源端最低和最高电压',limits='两路共用允许电压范围',
                         copper='铜厚、电阻率和对应温度',feedback='无反馈或源端本地反馈',
                         explicit_only='确认仅有显式走线、无隐含铜面')
        missing = [q for k,q in questions.items() if not getattr(a,k)]
        if a.load and len(a.load)!=2: missing.append('需要恰好两路现有负载')
        coverage = snap.get('liveCoverage') or {}
        if (len(snap.get('pcbs',[]))!=1 or coverage.get('unsupported') or
                any(coverage.get('counts',{}).values()) or
                any(snap.get(k) for k in ('pours','poured','fills','regions','pourData','copperAreas'))):
            info.update(status='UNSUPPORTED',reason='板卡不唯一或存在未建模图元、铜面或层叠',ports=selected)
            rc = 2
        elif missing:
            info.update(status='NEEDS_INPUT',questions=missing,ports=selected)
            rc = 2
        else:
            bi.check(not a.net or a.net in a.rails,'筛选网络与求解网络不一致')
            bi.configure(snap,parts,a)
            args = ['run',str(path),'--explicit-only','--out',str(a.out/'report')]
            for k in ('rails','source','vary','volts','limits','copper','feedback','source_max','add'):
                v = getattr(a,k)
                if v is not None: args.extend(['--'+k.replace('_','-'),*([v] if isinstance(v,str) else v)])
            for load in a.load: args.extend(['--load',*load])
            bi.check(path.read_bytes()==raw,'快照已改变')
            with contextlib.redirect_stdout(io.StringIO()):
                rc = bi.main(args)
            folder = a.out/'report'
            bi.check((folder/'voltreach_report.html').is_file(),'报告生成失败')
            report = json.loads((folder/'voltage_report.json').read_bytes())
            bi.check(path.read_bytes()==raw and report['verdict']['exit_code']==rc,'输出不一致')
            info.update(answer(report),html='report/voltreach_report.html')
        text = json.dumps(info,ensure_ascii=False,indent=2,allow_nan=False)
        with (a.out/'answer.json').open('x',encoding='utf8') as out: out.write(text)
        print(text)
        return rc
    except FileExistsError:
        print('输出已存在，请换新目录。',file=sys.stderr)
    except (ValueError,TypeError,AttributeError,OSError,KeyError,IndexError,OverflowError) as exc:
        print('未完成增载分析。',exc,file=sys.stderr)
    return 2


if __name__=='__main__':
    sys.exit(main())
