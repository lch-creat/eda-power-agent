from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
import copper_view as cv


class TestCopperView(unittest.TestCase):
    def setUp(self):
        self.square = [0,0,'L',100,0,100,100,0,100]
        self.data=dict(ok=True,docReady=True,errors=[],liveCoverage=dict(counts=dict(Pour=1,Poured=1)),
            borders=[dict(id='b',layer=1,net='VCC',path=self.square)],
            copper=[dict(id='p',parent='b',layer=1,items=[dict(id='item',fill=True,width=0,
                path=[[0,0,'L',10,0,10,10,0,10],[4,4,'L',6,4,6,6,4,6]])])],
            pads=[dict(id='pad',x=20,y=20,rotation=90,pad=['RECT',6,4],layer=1,net='VCC')],vias=[])

    def hits(self):
        return cv.build(self.data,10)['hits']

    def test_hole(self):
        self.assertTrue(self.hits()[0]['same'])
        self.data['pads'][0].update(x=50,y=50)
        self.assertFalse(self.hits())

    def test_layer(self):
        self.data['pads'][0]['layer']=2
        self.assertFalse(self.hits())

    def test_wrong_net(self):
        self.data['pads'][0]['net']='GND'
        self.assertFalse(self.hits()[0]['same'])

    def test_wrong_scale(self):
        for scale in (1,100,0,True,float('nan')):
            with self.assertRaises(ValueError):cv.build(self.data,scale)

    def test_stroke(self):
        self.data['copper'][0]['items'][0]['fill']=False
        with self.assertRaises(ValueError):self.hits()

    def test_link(self):
        self.data['copper'][0]['parent']='other'
        with self.assertRaises(ValueError):self.hits()

    def test_unsupported(self):
        self.data['pads'][0]['rotation']=45
        self.assertEqual(cv.build(self.data,10)['skipped'],['pad'])

    def test_arc(self):
        for sweep,sign in [(180,-1),(-180,1)]:
            pts=cv.trace([0,0,'ARC',sweep,10,0,'L',0,0],1)
            self.assertAlmostEqual(max(y*sign for x,y in pts),5,delta=.05)

    def test_bad_path(self):
        for r in [[0,0,'ARC',30],[0,0,'Z',0],[0,0,0,0]]:
            with self.assertRaises(ValueError):cv.trace(r,1)

    def test_no_edge_credit(self):
        self.assertFalse(cv.contains((.1,50),[cv.trace(self.square,1)]))

    def test_ring(self):
        self.data['vias']=[dict(id='v',viaType=0,net='VCC',diameter=12,hole=6,x=50,y=50)]
        self.assertEqual(len(self.hits()),1)
        self.data['vias'][0]['x']=25
        self.assertEqual(len(self.hits()),2)
