"""Translate explicit user selections to the dual solver's input, without guessing ratings."""
import math
from topology import describe,check

MATERIAL={'scale':'填充倍率','rho':'铜电阻率','copper_um':'铜厚','length_mm':'孔长','plating_um':'孔壁厚度'}


def rect(p):
    pad=p.get('pad') or []
    return (p.get('layer')==1 and not p.get('hole') and len(pad)>=3 and pad[0]=='RECT'
            and min(pad[1:3])>0 and not any(pad[3:]) and p.get('rotation',0)%90==0)


def hole(p):
    drill=p.get('hole') or []
    return (p.get('layer')==12 and p.get('metallization') is True and len(drill)>=2
            and drill[0]=='ROUND' and drill[1]>0)


def number(raw,label,zero=False):
    try:
        if isinstance(raw,bool):raise ValueError
        x=float(raw)
    except (ValueError,TypeError,OverflowError):
        raise ValueError(label+' 需要填写数字。') from None
    check(math.isfinite(x) and (x>=0 if zero else x>0),label+(' 不能为负，0 表示关断。' if zero else ' 应为正数。'))
    return x


def probe_scales(board,scales=(.1,1,10)):
    from copper_view import build
    candidates=[]
    for value in scales:
        try:
            result=build(board,value)
        except (KeyError,TypeError,ValueError,IndexError,OverflowError):
            continue
        hits=result['hits']
        if result['anchors']>=3 and len({h['id'] for h in hits})>=3 and all(h['same'] for h in hits):
            candidates.append((value,result['anchors'],len(hits)))
    return candidates


class Choices:
    def __init__(self,reader,ground):
        b=reader.board
        check(b and ground,'请先读取 PCB 并选择参考地。')
        self.board=b
        self.sha=reader.sha
        self.ground=ground
        self.pads={p['id']:p for p in b['pads']}
        self.owners=b['owners']
        t=describe(b,ground,reader.sheet,reader.profile(ground,reader.custom) if reader.custom else None)
        self.lugs=[k for k in t['lugs'] if hole(self.pads[k])]
        self.refs=self.match(ground,rect)
        self.nets={}
        for net in sorted({p['net'] for p in b['pads'] if p.get('net') and p['net']!=ground}):
            src=self.match(net,rect)
            dst=self.match(net,hole)
            if not src or not dst:continue
            stages=[s for s in t['stages'] if s['output']==net]
            stage=stages[0] if len(stages)==1 else {}
            options=dict(positive=src,out=dst,reference=self.refs)
            hints={}
            for field,key in [('positive','positive'),('out','taps'),('reference','references')]:
                ids=[k for k in stage.get(key,[]) if k in options[field]]
                if len(ids)==1:hints[field]=ids[0]
            self.nets[net]=dict(options=options,hints=hints,chip=stage.get('chip'))
        issues=[]
        if len(self.nets)<2:issues.append('需要两路不同网络，每路须有顶层矩形焊盘和金属化圆形取流孔')
        if len(self.refs)<2:issues.append('需要两个不同的顶层矩形地参考焊盘')
        if len(self.lugs)<2:issues.append('需要至少两个独立金属化圆地孔')
        if not b.get('copper') or not b.get('borders'):issues.append('缺少可用于双路建模的已填充铜面')
        check(not issues,'本板仍可生成基础工作台。'+'。'.join(issues))

    def match(self,net,predicate):
        return sorted(k for k,p in self.pads.items() if p['net']==net and predicate(p))

    def label(self,k):
        p=self.pads[k]
        name=self.owners[k]+'.'+str(p['padNumber']) if k in self.owners else '独立焊盘'
        if k in self.lugs:name='G'+str(self.lugs.index(k)+1)
        return f"{name}  ({p['x']:.1f}, {p['y']:.1f})  · {k}"

    def specification(self,rails,lugs,materials):
        check(len(rails)==2 and rails[0].get('net')!=rails[1].get('net'),'请选两路不同的输出网络。')
        check(2<=len(lugs)<=6 and len(set(lugs))==len(lugs) and set(lugs)<=set(self.lugs),
              '请选择 2 至 6 个不同的独立地孔。')
        result=dict(ground=self.ground,lugs=list(lugs),rails=[],snapshot_sha256=self.sha)
        for i,raw in enumerate(rails,1):
            net=raw.get('net')
            prefix=f'第 {i} 路'
            check(net in self.nets,prefix+'请选择可用输出。')
            row=dict(net=net)
            for key,names in self.nets[net]['options'].items():
                check(raw.get(key) in names,prefix+'请核对供电端、取流孔和地参考。')
                row[key]=raw[key]
            row['source_v']=number(raw.get('source_v'),prefix+'源电压')
            row['amps']=number(raw.get('amps'),prefix+'负载电流',True)
            check(row['source_v']<=100 and row['amps']<=10,prefix+'超出模型范围，最高 100 V、10 A。')
            if raw.get('min_v') not in (None,'') or raw.get('max_v') not in (None,''):
                lo,hi=(number(raw.get(k),prefix+'电压窗上下限') for k in ('min_v','max_v'))
                check(lo<=hi<=100,prefix+'电压窗需满足下限 ≤ 上限 ≤ 100 V。')
                row['limits_v']=[lo,hi]
            if raw.get('max_a') not in (None,''):
                row['max_a']=number(raw.get('max_a'),prefix+'允许电流')
                check(row['max_a']<=100,prefix+'允许电流超出模型范围。')
            result['rails'].append(row)
        check(result['rails'][0]['reference']!=result['rails'][1]['reference'],'两路需要不同的地参考焊盘。')
        for key,label in MATERIAL.items():result[key]=number(materials.get(key),label)
        return result
