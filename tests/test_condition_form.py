import copy
import sys
import tempfile
import json
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
sys.path.insert(0,str(ROOT/'demo'))
from condition_form import Choices,rect,hole,probe_scales
from unittest.mock import patch
from boost import model
from desktop_read import Reader


def board_fixture(root):
    b,_=model()
    b.update(copper=[{}],borders=[{}])
    # Endpoint-selection test only. No copper solve on placeholder geometry.
    for num,net in enumerate(['VIN','OUT','GND','GND','GND']):
        b['pads'].append(dict(id='h'+str(num),net=net,layer=12,hole=['ROUND',30],
                              metallization=True,x=100+num*50,y=-100,pad=['OVAL',5,70]))
    r=Reader(root)
    r.attach(b,[json.dumps(b).encode()]*2,None)
    return r


class ConditionTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.r=board_fixture(Path(folder.name))
        self.c=Choices(self.r,'GND')
        self.rails=[dict(net='OUT',positive='D1.2',out='h1',reference='C2.2',source_v='5',amps='1'),
                    dict(net='VIN',positive='L1.1',out='h0',reference='C1.2',source_v='3',amps='0')]
        self.lugs=['h3','h2']
        self.mat=dict(rho='1.8e-8',copper_um='35',scale='10',length_mm='1.5',plating_um='20')

    def spec(self):
        return self.c.specification(self.rails,self.lugs,self.mat)

    def test_defaults_not_invented(self):
        result=self.spec()
        self.assertNotIn('limits_v',result['rails'][0])
        self.assertNotIn('max_a',result['rails'][0])
        self.assertEqual(result['rails'][1]['amps'],0)
        self.assertEqual(result['snapshot_sha256'],self.r.sha)
        self.assertEqual(result['lugs'],self.lugs)
        self.assertEqual(result['rho'],1.8e-8)

    def test_candidates(self):
        self.assertEqual(self.c.nets['OUT']['hints'],dict(positive='D1.2',out='h1',reference='C2.2'))
        self.assertEqual(self.c.nets['VIN']['hints'],{})
        self.assertTrue(self.c.label('h2').startswith('G1 '))
        self.assertTrue(self.c.label('D1.2').startswith('D1.2 '))

    def test_voltage_window(self):
        self.rails[0].update(min_v='4.85',max_v='5.15',max_a='1.5')
        self.assertEqual(self.spec()['rails'][0]['limits_v'],[4.85,5.15])
        self.assertEqual(self.spec()['rails'][0]['max_a'],1.5)

    def test_bad_windows(self):
        for low,high in [('','5'),('5',''),(5,4),(4,101),(0,1)]:
            self.rails[0].update(min_v=low,max_v=high)
            with self.assertRaises(ValueError):self.spec()

    def test_ground_choices(self):
        for self.lugs in ([],['h2'],['h2','h2'],['h1','h2'],['h2','z'],list('1234567')):
            with self.assertRaises(ValueError):self.spec()

    def test_bad_numbers(self):
        for k in self.mat:
            original=self.mat[k]
            for v in (None,True,0,-1,'','NaN','inf','35um'):
                self.mat[k]=v
                with self.assertRaises(ValueError):self.spec()
            self.mat[k]=original

    def test_invalid_ports(self):
        original=copy.deepcopy(self.rails)
        for k,v in [('positive','R1.2'),('out','h0'),('reference','C1.2'),('reference','h2'),
                    ('net','VIN'),('source_v',0),('amps',-1),('amps',11),('max_a',0)]:
            self.rails=copy.deepcopy(original)
            self.rails[0][k]=v
            with self.assertRaises(ValueError):self.spec()

    def test_shape(self):
        pad=self.c.pads['D1.2']
        self.assertFalse(rect(dict(pad,rotation=45)))
        self.assertFalse(rect(dict(pad,layer=2)))
        p=self.c.pads['h1']
        self.assertFalse(hole(dict(p,metallization=False)))
        self.assertFalse(hole(dict(p,hole=['ROUND',0])))

    def test_no_candidate(self):
        self.c.pads['h1']['metallization']=False
        with self.assertRaisesRegex(ValueError,'两路不同网络'):Choices(self.r,'GND')

    def test_scale_requires_distinct_supported_witnesses(self):
        hits=[dict(same=True,id=str(i)) for i in range(5)]
        with patch('copper_view.build',side_effect=[ValueError(),dict(anchors=5,hits=hits[:1]*4),dict(anchors=4,hits=hits)]):
            self.assertEqual(probe_scales({}),[(10,4,5)])
        with patch('copper_view.build',return_value=dict(anchors=5,hits=hits+[dict(same=False,id='x')])):
            self.assertEqual(probe_scales({}),[])

    def test_no_fill(self):
        self.r.board['copper']=[]
        with self.assertRaisesRegex(ValueError,'铜面'):Choices(self.r,'GND')
