import unittest, json, pathlib, random
from radial_dc import solve

class TestDC(unittest.TestCase):
    def setUp(self):
        self.m=json.loads(pathlib.Path(__file__).with_name('example.json').read_text(encoding='utf-8-sig'))
        self.p=self.m['edges']['pos']
        self.n=self.m['edges']['neg']
    def both(self):
        return solve(self.m)['cases']['both']
    def test_double(self):
        b=self.both()
        self.assertAlmostEqual(b['loads']['A']['drop_v'],.0725)
        self.assertAlmostEqual(b['loads']['B']['drop_v'],.118)
        self.assertAlmostEqual(b['known_loss_w'],.21325)
        self.assertEqual(b['edges']['N']['start'],'NT')
        self.assertEqual(b['edges']['P']['current_a'],2)
    def test_single(self):
        c=solve(self.m)['cases']
        self.assertAlmostEqual(c['A_only']['loads']['A']['drop_v'],.0425)
        self.assertAlmostEqual(c['B_only']['loads']['B']['drop_v'],.108)
        self.assertIsNone(c['A_only']['loads']['B']['drop_v'])
    def test_split_reverse(self):
        e=self.p.pop(0)
        half=e['length_m']/2
        self.p.extend([dict(e,u='MID',v='P0',length_m=half),dict(e,u='MID',v='PT',id='p2',length_m=half)])
        self.assertAlmostEqual(self.both()['loads']['A']['drop_v'],.0725)
    def test_parallel(self):
        self.p.append(dict(self.p[0],id='parallel'))
        self.assertEqual(solve(self.m)['status'],'UNDETERMINED')
    def test_open(self):
        self.n.pop()
        self.assertEqual(solve(self.m)['status'],'DISCONNECTED')
    def test_partial(self):
        self.n[2].pop('thickness_m')
        self.assertEqual(solve(self.m)['status'],'PARTIAL')
        self.assertAlmostEqual(self.both()['loads']['A']['drop_v'],.0725)
        self.assertIsNone(self.both()['loads']['B']['drop_v'])
    def test_bad(self):
        for v in [False,-1,float('nan'),float('inf'),'1']:
            self.m['cases']['both']['A']=v
            self.assertEqual(solve(self.m)['status'],'ERROR')
    def test_source(self):
        self.m['source_count']=2
        self.assertEqual(solve(self.m)['status'],'UNDETERMINED')
    def test_unknown(self):
        self.m['complete']=False
        self.assertEqual(solve(self.m)['status'],'UNDETERMINED')
    def test_random(self):
        rng=random.Random(853)
        for _ in range(100):
            a,b,w=rng.random(),rng.random()*2,rng.uniform(10,80)
            self.m['cases']['both']=dict(A=a,B=b)
            self.p[0]['width_m']=w*.0000254
            r=self.both()
            shared=(a+b)*(.4/w+.01)
            self.assertAlmostEqual(r['loads']['A']['drop_v'],shared+.065*a)
            self.assertAlmostEqual(r['loads']['B']['drop_v'],shared+.052*b)
            self.assertAlmostEqual(r['known_loss_w'],shared*(a+b)+.065*a*a+.052*b*b)

if __name__=='__main__':
    unittest.main()
