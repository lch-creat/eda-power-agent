import copy
import json
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
from topology import describe,infer
from workbench import data_for, render


def fixture(name):
    # Only these historical fixtures use 16-character component IDs + e<number>.
    b=json.loads((ROOT/'tests/fixtures'/name).read_bytes())
    refs={c['id']:c['designator'] for c in b['components']}
    assert all(len(k)==16 for k in refs)
    b['owners']={p['id']:refs[p['id'][:16]] for p in b['pads']}
    return b


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.b=fixture('v05_compat_v042_snapshot.json')

    def test_buck(self):
        t=describe(self.b,'GND')
        self.assertEqual(len(t['stages']),1)
        s=t['stages'][0]
        self.assertEqual((s['kind'],s['source'],s['output']),('Buck','VIN','VOUT'))
        self.assertEqual(len(s['references']),2)

    def test_distribution(self):
        b=fixture('v05_case_b_snapshot.json')
        self.assertEqual(describe(b,'GND')['stages'],[])

    def test_unknown_ground(self):
        with self.assertRaises(ValueError):describe(self.b,'DGND')

    def test_standalone(self):
        self.b['pads'].append(dict(self.b['pads'][0],id='extra'))
        self.assertEqual(len(describe(self.b,'GND')['parts']),11)

    def test_missing_owner(self):
        self.b['owners']={}
        with self.assertRaises(ValueError):describe(self.b,'GND')

    def test_two_inputs(self):
        parts=describe(self.b,'GND')['parts']
        parts['U1']['8']='AUX'
        parts['C21']={'1':'AUX','2':'GND'}
        self.assertEqual(infer(parts,'GND')['stages'],[])

    def test_other_names(self):
        parts={'IC8':{'1':'one','2':'switch','3':'zero'},'L80':{'2':'one','1':'switch'},
               'D9':{'1':'result','2':'switch'},'C100':{'2':'zero','1':'one'},'C101':{'2':'result','1':'zero'}}
        s=infer(parts,'zero')['stages'][0]
        self.assertEqual((s['kind'],s['output'],s['chip']),('Boost','result','IC8'))

    def test_duplicate(self):
        pad=self.b['pads'][0]
        self.b['pads'].append(dict(pad,id='extra'))
        self.b['owners']['extra']=self.b['owners'][pad['id']]
        with self.assertRaises(ValueError):describe(self.b,'GND')

    def test_injection(self):
        d=data_for(self.b,'GND')
        raw=render(d,'</script><script>unsafe()')
        self.assertNotIn('<script>unsafe()',raw)

    def test_sheet(self):
        parts=describe(self.b,'GND')['parts']
        s=dict(ok=True,schema='componentView',projectId=self.b['project']['uuid'],pcbId=self.b['pcb']['uuid'],
               pageId='a',tabId='b',schematicId='c',png='iVBORw0KGgo=',region=dict(minX=0,minY=0,maxX=1,maxY=1),
               parts=[dict(ref=r,n=n,x=0,y=0) for r,n in parts.items()])
        self.assertTrue(describe(self.b,'GND',s))
        wrong=copy.deepcopy(s);wrong['projectId']='other'
        with self.assertRaises(ValueError):describe(self.b,'GND',wrong)
        s['parts'][0]['n']['1']='wrong'
        with self.assertRaises(ValueError):describe(self.b,'GND',s)
