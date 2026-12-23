"""Supply graph acceptance. Legacy captures exercise only the pin/net layer."""
from pathlib import Path
import json
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'verify'),str(ROOT)]
from demo.boost import model
from topology import describe, infer
from supply_map import build, hierarchy
from workbench import data_for


def fixture(model_name='TLV75533PDBVR'):
    b,p=model()
    # In-memory graph and UI fixture. The teaching PNG is not used to infer pins.
    for ref,m,pins in [
        ('U9',model_name,['OUT','GND','OUT','','AUX']),
        ('C9','',['AUX','GND'])]:
        b['components'].append(dict(designator=ref))
        n={str(i+1):net for i,net in enumerate(pins)}
        p['parts'].append(dict(ref=ref,x=815,y=470,n=n,m=m,v=''))
        for i,net in n.items():
            pid=ref+'.'+i
            b['owners'][pid]=ref
            b['pads'].append(dict(b['pads'][0],id=pid,padNumber=i,net=net,
                                  x=810+int(i)*10,y=-65 if ref=='U9' else -100))
    cfg=dict(board=dict(project='teaching',pcb='teaching-board'),ground='GND',
             chips={'U9':dict(kind='LDO',model=model_name,pins=p['parts'][-2]['n'].copy(),
                              vin='1',gnd='2',out='5',source='Fixture p.1')})
    return b,p,cfg


def change(b,p,k,net):
    p['parts'][-2]['n'][k]=net
    next(a for a in b['pads'] if a['id']=='U9.'+k)['net']=net


class Supply(unittest.TestCase):
    def test_fixed(self):
        b,p,_=fixture()
        data=data_for(b,'GND',p)
        parent,child=data['supply']['nodes']
        self.assertEqual(parent['downstream'],['U9'])
        self.assertEqual((child['kind'],child['nominal'],child['upstream'],child['depth']),('LDO',3.3,['U1'],2))
        self.assertEqual(child['cout'],['C9'])
        self.assertEqual(len(data['review']['stages']),1)
        json.dumps(data,allow_nan=False)

    def test_pcb_only(self):
        b,_,_=fixture()
        g=describe(b,'GND')['supply']
        self.assertEqual(len(g['nodes']),1)
        self.assertEqual(g['unknown'][0]['chip'],'U9')

    def test_other_package(self):
        b,p,_=fixture('TLV75533PDQNR')
        self.assertEqual(len(describe(b,'GND',p)['supply']['nodes']),1)

    def test_cannot_override(self):
        b,p,c=fixture()
        with self.assertRaises(ValueError):describe(b,'GND',p,c)

    def test_ground_or_output(self):
        for k,net in [('2','AGND'),('5','OUT'),('1','')]:
            b,p,_=fixture()
            change(b,p,k,net)
            self.assertEqual(describe(b,'GND',p)['supply']['pending'][0]['chip'],'U9')

    def test_en_warning(self):
        b,p,_=fixture()
        change(b,p,'3','GND')
        self.assertIn('关断',describe(b,'GND',p)['supply']['nodes'][1]['issues'][0])

    def test_custom(self):
        b,p,c=fixture('TEACHING')
        n=describe(b,'GND',p,c)['supply']['nodes'][1]
        self.assertEqual(n['origin'],'本板自填')
        self.assertIsNone(n['nominal'])
        change(b,p,'5','NEW')
        with self.assertRaises(ValueError):describe(b,'GND',p,c)

    def test_custom_invalid(self):
        for key,value in [('source',' '),('vin','5'),('out','2'),('out','9'),('out','4'),('gnd','3')]:
            b,p,c=fixture('TEACHING')
            c['chips']['U9'][key]=value
            with self.assertRaises(ValueError):describe(b,'GND',p,c)

    def test_contradiction(self):
        b,p=model()
        # A topology guess is insufficient when the known switch pin disagrees.
        for a in b['pads']:
            if a['id']=='U1.1':a['padNumber']=6
            elif a['id']=='U1.6':a['padNumber']=1
        n=p['parts'][0]['n']
        n['1'],n['6']=n['6'],n['1']
        d=describe(b,'GND',p)
        self.assertFalse(d['stages'])
        self.assertIn('功能脚',d['unresolved'][0]['reason'])

    def graph(self,pairs):
        return {n['chip']:n for n in hierarchy([dict(chip=str(i),source=a,output=b,issues=[])
                for i,(a,b) in enumerate(pairs)])}

    def test_shared(self):
        g=self.graph(['AB','CB','BD','DE','FH'])
        self.assertEqual([g[str(i)]['depth'] for i in range(5)],[None,None,None,None,1])

    def test_cycle(self):
        g=self.graph(['AB','BC','CA','CD'])
        self.assertTrue(all(n['issues'] and n['depth'] is None for n in g.values()))

    def test_fork(self):
        g=self.graph(['AB','BC','BD','DE'])
        self.assertEqual(g['0']['downstream'],['1','2'])
        self.assertEqual(g['3']['depth'],3)

    def test_legacy_complete_netlists(self):
        for name,src,loads,count in [('case2-newpower','U5',['U1','U4'],3),
                                     ('case3-zhiwei','U5',['U6','U7'],4)]:
            board=json.loads((ROOT/'cases'/name/'geo.json').read_bytes())
            parts={}
            for p in board['pads']:
                self.assertTrue(p['d'] and str(p['n']))
                pins=parts.setdefault(p['d'],{})
                self.assertNotIn(str(p['n']),pins)
                pins[str(p['n'])]=p['net'] or ''
            t=infer(parts,'GND')
            g=build(parts,t,{})
            self.assertEqual(len(g['nodes']),count)
            parent=next(x for x in g['nodes'] if x['chip']==src)
            self.assertEqual(parent['downstream'],loads)
            self.assertEqual(parent['origin'],'连接推断')
