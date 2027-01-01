"""Self-contained JLCEDA Pro 4.1 folder draft with local logical symbols."""
import json
import time
import zipfile
from html import escape
from collections import defaultdict
from uuid import uuid4


def uid():
    return uuid4().hex[:16]


def dump(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False)


def emit(lines,kind,value,key=None):
    h=dict(type=kind,ticket=len(lines)+1)
    if kind!='DOCHEAD':
        h['id']=key or uid()
    lines.append(dump(h)+'||'+dump(value)+'|')
    return h.get('id')


def attr(lines,parent,key,val,x=None,y=None,show=False,part=None,align='LEFT_BOTTOM'):
    d=dict(parentId=parent,key=key,value=val,x=x,y=y,rotation=0,color=None,fillColor=None,
           fontFamily=None,fontSize=None,fontWeight=False,italic=False,underline=False,strikeout=False,
           align=align,keyVisible=False,valueVisible=show,zIndex=len(lines),locked=False,groupId='',
           yAxisDirection='up')
    if part:
        d.update(partId=part,version='2.0')
    emit(lines,'ATTR',d)


def symbol(doc,c,title):
    part=title+'.1'
    core=c['kind']=='U'
    half=66 if core else 20
    height=65 if core else 10
    doc('SYMBOL',dict(title=title,source='',description='VoltReach logical symbol',tags=[],docType=2))
    lines=doc.lines
    emit(lines,'CANVAS',dict(originX=0,originY=0,yAxisDirection='up'),'CANVAS')
    emit(lines,'PART',dict(title=part,BBOX=[-half,-height,half,height]),part)
    attr(lines,'','Symbol',title,part=part)
    attr(lines,'','Designator',c['kind']+'?',part=part)
    def rect(x1,y1,x2,y2):
        emit(lines,'RECT',dict(partId=part,groupId='',locked=False,zIndex=len(lines),
             dotX1=x1,dotY1=y1,dotX2=x2,dotY2=y2,radiusX=0,radiusY=0,rotation=0,strokeColor=None,
             strokeStyle=None,fillColor=None,strokeWidth=None,fillStyle=None,yAxisDirection='up'))
    if c['kind']=='C':
        rect(-4,-12,-3,12)
        rect(3,-12,4,12)
    else:
        rect(-half,-height,half,height)
    pins={}
    entries=list(c['pins'].items())
    for i,(n,v) in enumerate(entries):
        left=i<(len(entries)+1)//2
        x=(-1 if left else 1)*(80 if core else 40)
        y=50-25*(i if left else i-(len(entries)+1)//2) if core else 0
        end=4 if c['kind']=='C' else half
        pid=emit(lines,'PIN',dict(partId=part,groupId='',locked=False,zIndex=len(lines),display=True,
                 x=x,y=y,length=abs(x)-end,rotation=0 if left else 180,color=None,pinShape='NONE',yAxisDirection='up'))
        attr(lines,pid,'Pin Number',n,x+2 if left else x-2,y+1,core,part,'LEFT_BOTTOM' if left else 'RIGHT_BOTTOM')
        attr(lines,pid,'Pin Name',v['name'],(-end+4 if left else end-4),y-5,core or c['kind'] in ['D','J'],
             part,'LEFT_BOTTOM' if left else 'RIGHT_BOTTOM')
        attr(lines,pid,'Pin Type','Undefined',x,y,False,part)
        pins[n]=(pid,x,y)
    return part,pins


def position(i):
    if not i:
        return 245,575
    j=i-1
    return (615+(j%2)*330,650-(j//2)*105) if j<10 else (245,320-(j-10)*105)


def write(board,folder):
    root=folder/'VoltReach'
    sheet=root/'sch/Schematic1'
    sheet.mkdir(parents=True,exist_ok=False)
    stamp=int(time.time()*1000)
    client,bid,sid,pid=uid(),uid(),uid(),uid()
    def doc(kind,meta,key=None):
        k=key or uid()
        emit(doc.lines,'DOCHEAD',dict(docType=kind,client=client,uuid=k,updateTime=stamp,
             version=str(stamp),editVersion='4.1.123',user={}))
        emit(doc.lines,'META',meta,'META')
        return k
    doc.lines=[]
    doc('SCH',dict(title='Schematic1',source='',board=bid,zIndex=1),sid)
    (sheet.parent/'schematic1.ecfg').write_bytes(('\n'.join(doc.lines)+'\n').encode())
    doc.lines=[]
    catalog=[]
    for c in board['parts']:
        title='VR_'+c['ref']
        start=len(doc.lines)
        part,pins=symbol(doc,c,title)
        sym=json.loads(doc.lines[start].split('||')[1][:-1])['uuid']
        info={'Symbol':sym,'Designator':c['kind']+'?','Name':c['value'],'Value':c['value'],
              'Convert to PCB':'no','Add into BOM':'no','SymbolName':dump(dict(name=title,uuid=sym,source=''))}
        if c['kind']=='U':
            info.update({'Manufacturer Part':c['value'],'Candidate Package':board['package']})
        dev=doc('DEVICE',dict(title=title,source='',tags=[],images=[],attributes=info))
        catalog.append((sym,dev,part,pins))
    doc('SCH_PAGE',dict(title='P1',schematic=sid,source='',zIndex=1),pid)
    lines=doc.lines
    emit(lines,'CANVAS',dict(originX=0,originY=0,yAxisDirection='up'),'CANVAS')
    for i,c in enumerate(board['parts']):
        sym,dev,part,pins=catalog[i]
        x,y=position(i)
        key=emit(lines,'COMPONENT',dict(partId=part,x=x,y=y,rotation=0,isMirror=False,zIndex=i+1,
            attrs=dict(Devices='[]',Footprints='[]',Symbols='[]',DeviceName=None,FootprintName=None,
                       pinClass={},differentialPairClass={}),yAxisDirection='up'))
        for field,v in [('Symbol',sym),('Device',dev),('Unique ID','gge'+str(i+1)),
                        ('Value',c['value']),('Convert to PCB','no'),('Add into BOM','no')]:
            attr(lines,key,field,v)
        attr(lines,key,'Designator',c['ref'],x-(66 if i==0 else 20),y+(72 if i==0 else 17),True)
        attr(lines,key,'Name',c['value'],x-(66 if i==0 else 20),y-(88 if i==0 else 32),True)
        for n,(pk,dx,dy) in pins.items():
            net=c['pins'][n]['net']
            px,py=x+dx,y+dy
            if net is None:
                attr(lines,key+'-'+pk,'NO_CONNECT','yes',px,py,True)
                continue
            wire=emit(lines,'WIRE',dict(groupId='',locked=False,zIndex=len(lines)))
            end=px+(70 if dx>0 else -70)
            emit(lines,'LINE',dict(lineGroup=wire,startX=px,startY=py,endX=end,endY=py,
                 strokeColor=None,strokeStyle=None,fillColor=None,strokeWidth=None,
                 fillStyle=None,yAxisDirection='up'))
            attr(lines,wire,'NET',net,min(px,end)+5,py,True)
    for x,y,value in [(80,755,f"{board['model']}   {board['vin_v'][0]:g} - {board['vin_v'][1]:g} V  /  {board['vout_v']:g} V   {board['amps']:g} A"),
                      (80,720,'DRAFT   |   * ideal starting value   |   TBD = unresolved   |   No PCB footprint assigned')]:
        emit(lines,'TEXT',dict(x=x,y=y,value=value,rotation=0,color=None,fontFamily=None,fontSize=None,
             fontWeight=None,italic=None,underline=None,align='LEFT_BOTTOM',fillColor=None,
             zIndex=len(lines),groupId='',locked=False,strikeout=None,yAxisDirection='up'))
    page=sheet/'p1.esch2'
    page.write_bytes(('\n'.join(lines)+'\n').encode())
    profile=dict(boards={bid:dict(uuid=bid,title='Board1',zIndex=1)},
        schematics={sid:dict(uuid=sid,name='Schematic1',board=bid,source='',version=str(stamp),updateTime=stamp)},
        sheets={pid:dict(uuid=pid,title='P1',schematic_uuid=sid,source='',version=str(stamp),updateTime=stamp,zIndex=1)},
        pcbs={},panels={})
    date=time.strftime('%Y-%m-%d %H:%M:%S')
    index=dict(name=root.name,format='folder',profile=profile,config={},boards=[],created_at=date,
               updated_at=date,content='VoltReach schematic only',ticket=1,g_ticket=1,pcb_count=0,
               archive=False,default_sheet='',branch_uuid='',block_symbol_attrs_groups={})
    (root/'VoltReach.eprj3').write_text(json.dumps(index,indent=2),encoding='utf8')
    return page


def inspect(page,board):
    """Read back source geometry and named wire groups, independently of the placement routine."""
    docs={}
    current=None
    def need(ok):
        if not ok:
            raise ValueError('原理图文件回读不一致，拒绝交付')
    for line in page.read_text(encoding='utf8').splitlines():
        h,v=map(json.loads,line.removesuffix('|').split('||',1))
        if h['type']=='DOCHEAD':
            need(v['uuid'] not in docs)
            current={}
            docs[v['uuid']]=(v['docType'],current)
        else:
            need(h['id'] not in current)
            current[h['id']]=(h['type'],v)
    (page_id,content),=[(k,d) for k,(t,d) in docs.items() if t=='SCH_PAGE']
    root=page.parents[2]
    index=json.loads((root/'VoltReach.eprj3').read_bytes())['profile']
    need(index['sheets'][page_id]['schematic_uuid']==content['META'][1]['schematic'])
    def props(data):
        a=defaultdict(dict)
        for k,(t,v) in data.items():
            if t=='ATTR':
                need(v['key'] not in a[v['parentId']])
                a[v['parentId']][v['key']]=v['value']
        return a
    a=props(content)
    lines={}
    groups={k for k,(t,_) in content.items() if t=="WIRE"}
    for t,v in content.values():
        if t=='LINE':
            group=v['lineGroup']
            start=(v['startX'],v['startY'])
            need(start not in lines and content[group][0]=='WIRE' and v['startY']==v['endY'] and v['startX']!=v['endX'])
            need(group in groups and a[group].get('NET'))
            groups.remove(group)
            lines[start]=(a[group]['NET'],v['endX']-v['startX'])
    need(not groups)
    expected={c['ref']:c for c in board['parts']}
    nets=defaultdict(list)
    unconnected=[]
    drawing=[]
    for k,(t,v) in content.items():
        if t!='COMPONENT':
            continue
        ref=a[k]['Designator']
        c=expected.pop(ref)
        need(a[k]['Name']==a[k]['Value']==c['value'] and not v['isMirror'] and v['rotation']==0)
        st,sym=docs[a[k]['Symbol']]
        dt,dev=docs[a[k]['Device']]
        need(st=='SYMBOL' and dt=='DEVICE' and dev['META'][1]['attributes']['Symbol']==a[k]['Symbol'])
        need(sym[v['partId']][0]=='PART')
        b=props(sym)
        pins=[]
        for key,(kind,pin) in sym.items():
            if kind!='PIN':
                continue
            n=b[key]['Pin Number']
            need(pin['partId']==v['partId'] and b[key]['Pin Name']==c['pins'][n]['name'])
            p=v['x']+pin['x'],v['y']+pin['y']
            net,dx=lines.pop(p,(None,0))
            need(not net or dx==(70 if pin['x']>0 else -70))
            nc=a[k+'-'+key].get('NO_CONNECT')=='yes'
            need(net==c['pins'][n]['net'] and nc==(net is None))
            (nets[net] if net else unconnected).append(ref+'.'+n)
            pins.append(dict(number=n,name=b[key]['Pin Name'],net=net,x=p[0],y=p[1]))
        need(len(pins)==len(c['pins']))
        drawing.append(dict(ref=ref,value=c['value'],pins=pins,x=v['x'],y=v['y']))
    need(not lines and not expected and sorted(unconnected)==sorted(board['nc']))
    need({n:sorted(v) for n,v in nets.items()}=={n:sorted(v) for n,v in board['nets'].items()})
    return dict(offline_match=True,eda_reopened=False,erc_executed=False,nets=dict(nets),nc=unconnected,drawing=drawing)


def preview(folder,board,readback):
    with zipfile.ZipFile(folder/'VoltReach.zip','x',zipfile.ZIP_DEFLATED) as z:
        for f in (folder/'VoltReach').rglob('*'):
            if f.is_file():
                z.write(f,f.relative_to(folder))
    write_preview(folder,board,readback)


def pad_map(pcb):
    """Native coordinates, schematic-scale centre markers only. No synthetic traces."""
    pads=pcb['pads']
    xmin,xmax=min(p['x'] for p in pads),max(p['x'] for p in pads)
    ymax,ymin=max(p['y'] for p in pads),min(p['y'] for p in pads)
    width=xmax-xmin+240
    height=ymax-ymin+260
    shapes=[]
    for part in pcb['parts']:
        owned=[p for p in pads if p['id'].startswith(part['id'])]
        x=part['x']-xmin+120
        y=ymax-max(p['y'] for p in owned)+68
        ref=escape(part['ref'])
        shapes.append(f'<text x="{x}" y="{y}" fill="#abd0dd" font-size="30" text-anchor="middle">{ref}</text>')
        for pad in owned:
            a,b=pad['x']-xmin+120,ymax-pad['y']+130
            net=escape(pad['net'] or 'NC')
            label=ref+'.'+escape(str(pad['number']))+' · '+net
            shapes.append(f'<g data-net="{net}" aria-label="{label}"><title>{label}</title>'
                          f'<circle cx="{a}" cy="{b}" r="12" fill="currentColor"/></g>')
    return f"""<section id="pcb"><h2>PCB 初排 · {len(pads)} 个焊盘</h2>
<p>嘉立创重开回读 · 点选焊盘或网络，同步查看上方引脚。圆点仅表示中心位置，不表示铜面大小。未布线。</p>
<nav class="again"></nav><p id="padlabel"></p>
<div><svg viewBox="0 0 {width} {height}" style="background:#102c38;border-radius:12px">{''.join(shapes)}</svg></div>
<a href="library-project.zip">下载系统库工程</a>　<a href="library-checks.json">重开核对记录</a></section>"""


def write_preview(folder,board,readback,pcb=None):
    e=escape
    shapes=[]
    for part in readback['drawing']:
        ref=part['ref']
        x,y=part['x'],800-part['y']
        w,h=(66,65) if ref=='U1' else (20,11)
        def text(x,y,s,anchor='middle',color='#163948',size=12):
            return f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" text-anchor="{anchor}">{e(s)}</text>'
        shapes.append(f'<rect x="{x-w}" y="{y-h}" width="{2*w}" height="{2*h}" rx="3" fill="#eef6fc" stroke="#286390"/>')
        shapes.append(text(x,y-h-9,ref,size=14))
        shapes.append(text(x,y+h+19,part['value'],color='#005f68'))
        for pin in part['pins']:
            left=pin['x']<x
            sign=-1 if left else 1
            a,b=pin['x'],800-pin['y']
            net=pin['net'] or 'NC'
            shapes.append(f'<g data-net="{net}"><path d="M{x+w*sign} {b}H{a+sign*70}" stroke="currentColor" stroke-width="2"/><circle cx="{a}" cy="{b}" r="3" fill="currentColor"/>')
            shapes.append(text(a+sign*43,b-5,net,color='currentColor',size=11))
            label=pin['number']+' '+pin['name'] if ref=='U1' else pin['name']
            shapes.append(text(x+sign*(w-6),b+4,label,'start' if left else 'end',size=10))
            shapes.append('</g>')
    links=''.join(f'<button data-net="{k}">{k} · {len(v)}</button>' for k,v in board['nets'].items())
    if board['nc']:
        links+='<button data-net="NC">NC</button>'
    issues=''.join(f'<li>{e(v)}</li>' for v in board['checks_pending'])
    lo,hi=board['vin_v']
    extra='<a href="peripherals.html">外围选型与依据</a>　' if (folder/'peripherals.html').exists() else ''
    file=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>电之所至 · {e(board['model'])}</title>
<style>body{{font:15px/1.65 system-ui;background:#f0f5f6;color:#163948;margin:20px auto;padding:12px;max-width:1160px}}
header,main,section{{padding:20px;background:white;border-radius:15px;margin:12px 0}}header{{background:#12384a;color:white}}
h1,h2,p{{margin:6px 0}}a{{color:#06655c}}header a{{color:#87ebd4}}button{{cursor:pointer;border:1px solid #b2ccd5;border-radius:8px;background:white;padding:7px;color:#244957;margin:4px}}button.on{{background:#006657;color:white}}svg{{width:100%;min-width:900px}}div{{overflow:auto}}g{{color:#157a72;cursor:pointer}}.dim{{opacity:.21}}g.on{{color:#c93e0e;font-weight:700}}#pins{{overflow-wrap:anywhere}}#pcb g{{color:#63dfcb}}#pcb g.on{{color:#ffc85b}}#pcb .dim{{opacity:.3}}</style>
<header>电之所至　 /　 原理图草稿　 ·　{e(board['family'])}<h1>{board['model']}　{lo:g}–{hi:g} V → {board['vout_v']:g} V　{board['amps']:g} A</h1>
{'<a href="#pcb">查看系统库 PCB 初排 ↓</a>　' if pcb else ''}{extra}<a href="VoltReach.zip">下载逻辑原理图工程</a>　<a href="parts.csv">器件核对表</a>　<a href="selection.html">参数计算</a>　<a href="{e(board['source']['url'])}">手册 {e(board['source']['document'])}</a></header>
<main><b>网络追踪</b>　从原理图文件回读 · 点击网络高亮同名端点
<nav><button id="all">全部</button>{links}</nav><p id="pins"></p>
<div><svg viewBox="0 0 1150 745">{''.join(shapes)}</svg></div>
同名标签表示电气连接。NC 为明确悬空。星号为理论值，TBD 为待设计参数。本预览用功能框表示器件。</main>
{pad_map(pcb) if pcb else ''}
<section><h2>出图后还要核对</h2>候选封装 {e(board['package'])} · {e(board['device'].get('supplierId','未绑定库'))}
<ul>{issues}</ul>此下载文件使用本地逻辑符号，未做生产放行。详见 <a href="readback.json">离线回读记录</a>。</section>
<script>const again=document.querySelector('.again');
if(again){{again.innerHTML=document.querySelector('nav').innerHTML;again.querySelector('button').id='resetPCB'}}
const nets={dump(board['nets'])};function select(k){{
document.querySelectorAll('[data-net]').forEach(a=>{{a.classList.toggle('on',a.dataset.net===k);a.classList.toggle('dim',!!k&&a.dataset.net!==k&&a.tagName==='g')}})
document.getElementById('pins').textContent=k?k+'　'+(nets[k]||{dump(board['nc'])}).join('　·　'):'全部网络'
if(again)document.getElementById('padlabel').textContent=document.getElementById('pins').textContent
}}if(again)document.querySelector('#resetPCB').onclick=()=>select('');document.querySelectorAll('[data-net]').forEach(a=>a.onclick=()=>select(a.dataset.net));document.querySelector('#all').onclick=()=>select('');select('')</script></html>"""
    (folder/'circuit.html').write_text(file,encoding='utf8')
