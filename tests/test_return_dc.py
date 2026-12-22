import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
try:
    import return_dc as dc
except ModuleNotFoundError as e:
    if e.name not in ('numpy','scipy'):raise
    dc=None


@unittest.skipIf(dc is None,'optional scipy and numpy')
class ReturnTest(unittest.TestCase):
    def setUp(self):
        self.b=dict(project=dict(uuid='a'),pcb=dict(uuid='b'),vias=[],pads=[
            dict(id=ref,net='G',layer=1,x=x,y=10,hole=None,rotation=0,pad=['RECT',2,20]) for ref,x in [('a',1),('b',61)]])
        self.o=dict(project='a',pcb='b',regions=[self.region(0,62,1)])
    @staticmethod
    def region(x,u,l):
        return dict(net='G',layer=l,rings=[[(x,0),(u,0),(u,20),(x,20)]])
    def result(self):
        return dc.network(self.b,self.o,'G',2,1.75e-8,35,1.6,20,['a','b'])
    def test_strip(self):
        row,_,_=self.result()('a','b')
        self.assertAlmostEqual(row['r_mohm'],1.5)
        self.assertLess(row['power_error'],1e-9)
    def test_no_cross_layer_shortcut(self):
        self.o['regions']=[self.region(0,25,1),self.region(35,62,1),self.region(0,62,2)]
        with self.assertRaises(ValueError):self.result()
    def test_bridge(self):
        self.o['regions']=[self.region(0,25,1),self.region(35,62,1),self.region(0,62,2)]
        self.b['vias']=[dict(net='G',viaType=0,id=str(i),x=i,y=10,diameter=12,hole=4) for i in [12,50]]
        ev=self.result()
        row=ev('a','b')[0]
        self.assertFalse(row['top_contiguous'])
        self.assertAlmostEqual(row['vias'][0]['amps'],1)
        self.assertAlmostEqual(row['vias'][1]['amps'],-1)
        self.assertAlmostEqual(row['r_mohm'],ev('b','a')[0]['r_mohm'])
    def test_bore(self):
        self.assertAlmostEqual(dc.barrel(12,1.6,20,1.75e-8),.00137204,delta=.000001)
        with self.assertRaises(ValueError):dc.barrel(12,1.6,0,1.75e-8)
    def test_identity(self):
        self.o['pcb']='wrong'
        with self.assertRaises(ValueError):self.result()
    def test_same_pad(self):
        with self.assertRaises(ValueError):self.result()('a','a')
