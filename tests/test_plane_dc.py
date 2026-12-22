import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
try:
    import plane_dc as dc
    import numpy as np
except ModuleNotFoundError as e:
    if e.name not in ('scipy','numpy'):raise
    dc=None

@unittest.skipIf(dc is None,'optional scipy and numpy required')
class Plane(unittest.TestCase):
    def setUp(self):
        self.a=np.ones((10,31),bool)
        self.s=np.zeros_like(self.a); self.s[:,0]=True
        self.t=self.s[:,::-1]

    def solve(self,t=35):
        return dc.solve(self.a,self.s,self.t,1,1.75e-8,t)[0]

    def test_strip(self):
        self.assertAlmostEqual(self.solve()['r_mohm'],1.5)
        self.assertAlmostEqual(self.solve()['loss_mw'],1.5)

    def test_thick(self):
        self.assertAlmostEqual(self.solve(70)['r_mohm'],.75)

    def test_cut(self):
        self.a[:,15]=False
        with self.assertRaises(ValueError):self.solve()

    def test_hole(self):
        self.a[1:8,15]=False
        self.assertGreater(self.solve()['r_mohm'],1.5)

    def test_negative(self):
        with self.assertRaises(ValueError):self.solve(-1)

    def test_short(self):
        self.s[:]=True
        with self.assertRaises(ValueError):self.solve()

    def test_diagonal(self):
        self.a[:]=False
        self.a[0,:15]=True;self.a[1,15:]=True
        with self.assertRaises(ValueError):self.solve()
