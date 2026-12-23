"""Internal UI fixtures only. Source image is a placeholder, not an LDO schematic."""
import sys
from pathlib import Path
from test_supply_map import fixture
from workbench import data_for,render

out=Path(sys.argv[1])
out.mkdir()
for name in ['fixed','custom','pcb','multi']:
    b,p,c=fixture('TEACHING') if name=='custom' else fixture()
    if name=='multi':
        for key in ['U9.5','U1.2']:
            old=next(a for a in b['pads'] if a['id']==key)
            b['pads'].append(dict(old,id=key+'-extra',x=old['x']+40))
            b['owners'][key+'-extra']=b['owners'][key]
    d=data_for(b,'GND',None if name=='pcb' else p,profile=c if name=='custom' else None)
    (out/(name+'.html')).write_text(render(d,'UI TEST ONLY'),encoding='utf8')
