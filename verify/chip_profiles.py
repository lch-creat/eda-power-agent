"""Board-local, opt-in pin and reference definitions. Never alter the catalog."""
import math
from power_review import CAT
from supply_map import FIXED

ROLES=('vin','gnd','sw','fb')


def require(value,message):
    if not value:
        raise ValueError(message)


def identity(board):
    return dict(project=board['project']['uuid'],pcb=board['pcb']['uuid'])


def resolve(profile,board,page,parts,ground):
    if profile is None:
        return {}
    require(page,'使用自定义芯片需要同版原理图')
    require(isinstance(profile,dict) and profile.get('board')==identity(board) and
            profile.get('ground')==ground,'芯片配置与工程、PCB 或参考地不匹配')
    entries=profile.get('chips')
    require(isinstance(entries,dict) and entries,'缺少芯片配置')
    items={x['ref']:x for x in page['parts']}
    selected={}
    for ref,item in entries.items():
        require(isinstance(item,dict) and ref in items and ref in parts,'芯片位号不存在')
        model=items[ref].get('m')
        require(isinstance(model,str) and model.strip() and model==item.get('model'),ref+' 型号缺失或不匹配')
        require(model not in CAT['chips'] and model not in FIXED,ref+' 已有内置参数，不能覆盖')
        if item.get('kind')=='LDO':
            keys=('vin','gnd','out')
            evidence=item.get('source')
            require(isinstance(evidence,str) and 0<len(evidence.strip())<=240,ref+' 请填写手册版本和页码')
            require(item.get('pins')==parts[ref],ref+' 网络已变化，请重新核实引脚')
            pins=[item.get(k) for k in keys]
            require(all(isinstance(k,str) and k in parts[ref] for k in pins),ref+' 需要输入、地、输出脚')
            nets=[parts[ref][k] for k in pins]
            require(all(nets) and nets[1]==ground and len(set(nets))==3,ref+' LDO 功能脚未连接、同网或地脚错误')
            selected[ref]=dict(kind='LDO',**dict(zip(keys,pins)),custom=True,
                               note='用户提供 · 未独立核实 · '+evidence.strip())
            continue
        require(item.get('kind') in ('Buck','Boost'),ref+' 仅支持 Buck、Boost 或 LDO')
        v=item.get('vref')
        require(type(v) in (float,int) and 0<v<=100 and math.isfinite(v),ref+' 参考电压应为正数，单位 V，支持至 100 V')
        evidence=item.get('source')
        require(isinstance(evidence,str) and 0<len(evidence.strip())<=240,ref+' 请填写手册版本、页码和参考条件')
        require(item.get('pins')==parts[ref],ref+' 网络已变化，请重新核实引脚')
        pins=[item.get(k) for k in ROLES]
        require(all(isinstance(k,str) and k in parts[ref] for k in pins) and len(set(pins))==4,ref+' 需要四个不同的已知引脚')
        nets=[parts[ref][p] for p in pins]
        require(nets[1]==ground and all(nets) and len(set(nets))==4,ref+' 地脚不符或功能脚空接、同网')
        selected[ref]=dict(kind=item['kind'],vref=v,**dict(zip(ROLES,pins)),
                           note='用户提供 · 未独立核实 · '+evidence.strip(),custom=True)
    return selected
