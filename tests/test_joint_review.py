import sys, pathlib, copy, unittest
BASE=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/'verify'))
import joint_review as j
text=(BASE/'tests/fixtures/tps54302_review.net').read_text(encoding='utf8')
s=j.read(BASE/'tests/fixtures/v05_compat_v042_snapshot.json')
db=j.read(BASE/'design/chips/tps54302.json')
cfg=j.read(BASE/'design/examples/joint_review.json')
class TestReview(unittest.TestCase):
    def test_raw(self):
        r=j.run(text,s,cfg,db);e=r['electrical']
        self.assertAlmostEqual(e['feedback']['min_v'],4.8660113986)
        self.assertFalse(r['release_authorized'])
        self.assertEqual(r['path']['status'],'partial')
        self.assertAlmostEqual(r['layout']['input_caps'][0]['negative']['mil'],1104.8)
        self.assertEqual(r['layout']['input_caps'][0]['negative']['vias'],2)
        self.assertAlmostEqual(r['layout']['fb_length_mil'],253)
        for key,b in [('now',1.5),('plan',2)]:
            z=r['path']['conditions'][key]
            self.assertAlmostEqual(z['B']['positive_mv'],(.5+b)*6.5+b*8.5)
            self.assertAlmostEqual(z['A']['positive_mv'],(.5+b)*6.5+.5*35/3)
            self.assertLess(z['B']['remaining_mv'],0)
    def test_no_pcb(self):
        r=j.run(text,None,cfg,db)
        self.assertNotIn('layout',r)
        self.assertIn('未取得',j.render(r))
    def test_joint_budget(self):
        d=j.run(text,s,cfg,db);bounds=d['path']['conditional_bounds']
        self.assertEqual(bounds[0]['label'],'B 正线预算')
        self.assertAlmostEqual(bounds[0]['limit_a'],(16.011398601399-3.25)/15)
        self.assertAlmostEqual(next(x['limit_a'] for x in bounds if x['label']=='芯片持续电流'),2.5)
    def test_swap_target(self):
        d=j.run(text,s,dict(cfg,vary='A'),db)
        self.assertLess(d['path']['conditional_bounds'][0]['limit_a'],0)
    def test_ref(self):
        t=text.replace('R1','R77').replace('R2','R89')
        self.assertEqual(j.run(t,None,cfg,db)['role']['rt'],'R77')
    def test_fb_break(self):
        with self.assertRaises(ValueError):j.run(text.replace('R1-2 ','R1-9 '),s,cfg,db)
    def test_mismatch(self):
        q=copy.deepcopy(s);q['pads'][0]['net']='WRONG'
        with self.assertRaises(ValueError):j.run(text,q,cfg,db)
    def test_ccm(self):
        r=j.run(text,None,dict(cfg,add_a=1.1),db)
        self.assertEqual(r['electrical']['states']['plan']['checks'][0]['status'],'RISK')
    def test_unknown(self):
        c=dict(cfg);del c['inductor']
        r=j.run(text,None,c,db)
        self.assertEqual(r['electrical']['states']['plan']['checks'][3]['status'],'UNKNOWN')
    def test_saturation(self):
        c=dict(cfg,inductor=dict(cfg['inductor'],isat_a=2.5))
        r=j.run(text,None,c,db)
        self.assertEqual(r['electrical']['states']['plan']['checks'][3]['status'],'RISK')
    def test_cap(self):
        r=j.run(text.replace('35V','10V'),None,cfg,db)
        self.assertTrue(any(v['ref']=='C1' and v['status']=='RISK' for v in r['electrical']['checks']))
    def test_derate(self):
        c=dict(cfg,effective_uf={'C1':10,'C3':30,'C4':30},cap_evidence='test')
        r=j.run(text,None,c,db)
        self.assertTrue(any(v['metric']=='输入有效容量参考差' and v['status']=='RISK' for v in r['electrical']['checks']))
    def test_no_tol(self):
        r=j.run(text.replace('±0.1%',''),None,cfg,db)
        self.assertIsNone(r['electrical']['feedback'])
    def test_outside_point(self):
        r=j.run(text,s,dict(cfg,vin_v=16),db)
        self.assertFalse(r['path']['conditions'])
    def test_en(self):
        with self.assertRaises(ValueError):j.run(text,None,dict(cfg,en_intentionally_open=False),db)
    def test_other(self):
        with self.assertRaises(ValueError):j.run(text.replace('TPS54302','TPS54303'),None,cfg,db)
    def test_bad(self):
        for x in (True,float('nan'),-1):
            with self.assertRaises(ValueError):j.run(text,None,dict(cfg,add_a=x),db)
    def test_pour(self):
        r=j.run(text,dict(s,pours=[{}]),cfg,db)
        self.assertFalse(r['path']['conditions'])
    def test_html(self):
        c=dict(cfg,inductor=dict(cfg['inductor'],source='<img onerror=1>'))
        self.assertNotIn('<img',j.render(j.run(text,s,c,db),s))
    def test_unknown_copper(self):
        d=j.run(text,s,dict(cfg,explicit_copper_only=False),db)
        self.assertEqual(d['path']['status'],'unverified')
        self.assertNotIn('conditional_bounds',d['path'])
    def test_same_load_twice(self):
        bad=copy.deepcopy(cfg)
        bad['loads'][1]['positive']=bad['loads'][0]['positive']
        with self.assertRaises(ValueError): j.run(text,s,bad,db)

if __name__=='__main__':
    unittest.main()
