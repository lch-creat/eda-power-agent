import unittest,random,sys,json,pathlib
from voltage import evaluate
from radial_dc import solve
spec=json.loads(pathlib.Path(__file__).with_name("spec.json").read_text(encoding="utf-8"))
def model(shared=.045,ra=.030,rb=.005,a=.5,b=1.5):
    edges={}
    for side in ["pos","neg"]:
        edges[side]=[dict(id=side+k,u=side+u,v=side+v,r_ohm=r) for k,u,v,r in
            [("S","0","T",shared/2),("A","T","A",ra/2),("B","T","B",rb/2)]]
    pair=lambda i:{s:s+i for s in edges}
    return dict(complete=True,source_count=1,source=pair("0"),loads={k:pair(k) for k in "AB"},
                edges=edges,cases={"test":{"A":a,"B":b}})
def calc(m,**kw):
    return evaluate(solve(m),m,dict(spec,**kw))["cases"]["test"]
class Tests(unittest.TestCase):
    def test_whitepaper(self):
        for cfg,expected in [({"b":0},[4.9125,None]),({"a":0},[None,4.875]),({},[4.845,4.8525]),
                             ({"rb":.002},[4.845,4.857]),({"shared":.025},[4.885,4.8925])]:
            v=calc(model(**cfg))["loads"]
            for k,n in zip("AB",expected):
                if n is None:self.assertEqual(v[k]["status"],"OFF")
                else:self.assertAlmostEqual(v[k]["window_v"][0],n)
    def test_A_binds(self):
        r=calc(model())["on_interval"]
        self.assertAlmostEqual(r["max_a"],25/18)
        self.assertEqual(r["binding"],["A:min_v"])
        self.assertAlmostEqual(r["delta_to_max_a"],-1/9)
    def test_B_binds(self):
        r=calc(model(.020,.065,.052))["on_interval"]
        self.assertAlmostEqual(r["max_a"],1.25)
        self.assertEqual(r["binding"],["B:min_v"])
    def test_limits(self):
        self.assertAlmostEqual(calc(model(),source_max_a=1.6)["on_interval"]["max_a"],1.1)
        self.assertAlmostEqual(calc(model(),edge_max_a={"negS":1.4})["on_interval"]["max_a"],.9)
    def test_zero(self):
        self.assertEqual(calc(model(0,.3))["on_interval"]["status"],"NO_FEASIBLE_ON")
        self.assertEqual(calc(model(0,.03,0))["on_interval"]["status"],"NO_FINITE_BOUND")
    def test_upper(self):
        self.assertAlmostEqual(calc(model(),source_v=[4.95,5.2])["on_interval"]["min_a"],.55)
    def test_unknown(self):
        m=model();m["edges"]["pos"][0]["r_ohm"]=None
        self.assertEqual(evaluate(solve(m),m,spec)["status"],"UNDETERMINED")
        self.assertEqual(evaluate(solve(model()),model(),dict(spec,feedback="remote_sense"))["status"],"UNDETERMINED")
    def test_sweep(self):
        rng=random.Random(351)
        for i in range(100):
            s,a,b=[rng.uniform(.002,.06) for j in range(3)]
            x=calc(model(s,a,b))["on_interval"]["max_a"]
            for offset,ok in [(-1e-6,True),(1e-6,False)]:
                ib=x+offset
                self.assertEqual(max((.5+ib)*s+.5*a,(.5+ib)*s+ib*b)<=.1,ok)
if __name__=="__main__":unittest.main()
