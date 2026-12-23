"""Authored teaching circuit. Never opens an editor or uses personal captures."""
from pathlib import Path
import base64
from workbench import data_for,render
from review_spacing import attach_spacing


def model():
    # ref, model, displayed value, drawing center (px), pin/net and PCB pad center (mil)
    items=[
        ('U1','MT3608','',435,292,[
            ('SW',410,180),('GND',410,250),('FB',410,320),
            ('VIN',310,320),('VIN',310,250),('',310,180)]),
        ('L1','YSPI0630A-220M','22µH',268,125,[('VIN',235,92),('SW',410,92)]),
        ('D1','','',580,135,[('SW',510,92),('OUT',620,92)]),
        ('C1','CL31A226KAHNNNE','22µF',100,285,[('VIN',160,250),('GND',160,360)]),
        ('C2','CL31A226KAHNNNE','22µF',865,285,[('OUT',780,200),('GND',780,360)]),
        ('R1','0603WAF1103T5E','100kΩ',720,225,[('OUT',620,210),('FB',620,280)]),
        ('R2','0603WAF1502T5E','10kΩ',720,375,[('FB',620,350),('GND',620,420)])]
    pcb=dict(uuid='teaching-board',parentProjectUuid='teaching')
    board=dict(ok=True,docReady=True,errors=[],project=dict(uuid='teaching'),pcb=pcb,pcbs=[pcb],
               components=[],pads=[],owners={},lines=[],vias=[],polylines=[dict(layer=11,polygon=['R',0,0,940,510,0,0])])
    parts=[]
    for ref,m,v,x,y,points in items:
        board['components'].append(dict(designator=ref))
        pins={}
        for num,(net,px,py) in enumerate(points,1):
            pid=ref+'.'+str(num)
            pins[str(num)]=net
            board['owners'][pid]=ref
            board['pads'].append(dict(id=pid,padNumber=num,x=px,y=-py,rotation=0,layer=1,
                                      pad=['RECT',36,28],net=net))
        parts.append(dict(ref=ref,m=m,v=v,x=x,y=530-y,n=pins))
    for net,points in [
        ('VIN',[(235,92),(160,167),(160,250),(310,250),(310,320)]),
        ('SW',[(410,180),(410,92),(510,92)]),
        ('OUT',[(620,210),(620,92),(780,92),(780,200)]),
        ('FB',[(410,320),(620,320),(620,280)]),('FB',[(620,320),(620,350)]),
        ('GND',[(160,360),(160,450),(780,450),(780,360)]),
        ('GND',[(620,420),(620,450)]),
        ('GND',[(410,250),(365,250),(365,450)])]:
        for (x,y),(u,w) in zip(points,points[1:]):
            board['lines'].append(dict(id='line'+str(len(board['lines'])),net=net,layer=1,
                                       x1=x,y1=-y,x2=u,y2=-w,width=10 if net=='FB' else 18))
    page=dict(schema='componentView',ok=True,projectId='teaching',pcbId=pcb['uuid'],
              tabId='demo',schematicId='demo',pageId='demo',parts=parts,
              region=dict(minX=0,minY=0,maxX=960,maxY=530),
              png=base64.b64encode(Path(__file__).with_name('boost.png').read_bytes()).decode())
    return board,page


def build(folder):
    board,page=model()
    data=data_for(board,'GND',page)
    attach_spacing(data)
    html=render(data,'MT3608 · 教学示意，非实板')
    (folder/'index.html').write_text(html,encoding='utf8')
    return data['review']
