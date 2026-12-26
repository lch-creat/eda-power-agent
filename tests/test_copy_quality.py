import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
import copy_quality as q


def route(a,b,vias=()):
    return dict(mm=a,check_mm=b,vias=vias,via_agree=True)


class Quality(unittest.TestCase):
    def setUp(self):
        self.b=dict(owners={'r':'R2','u':'U1','v':'U1'},copper=[],lines=[],vias=[],
                    pads=[dict(id=k,x=i,y=0,net='SW' if k=='v' else 'FB') for i,k in enumerate('ruv')])

    def test_shorter(self):
        self.assertEqual(q.direction(route(2,2),route(1,1)),'估算缩短')

    def test_longer(self):
        self.assertEqual(q.direction(route(1,1),route(2,2)),'估算变长')

    def test_flat(self):
        self.assertEqual(q.direction(route(1,2),route(1,2)),'网格等长')

    def test_grid_disagreement(self):
        self.assertEqual(q.direction(route(2,1),route(1,2)),'变化不确定')

    def test_small(self):
        self.assertEqual(q.direction(route(1,1),route(.9,.8)),'变化不确定')

    def test_via(self):
        self.assertEqual(q.direction(route(2,2),route(1,1,['V'])),'换层变化')
        self.assertEqual(q.direction(route(2,2),dict(route(1,1),via_agree=False)),'待核实')

    def test_ambiguous(self):
        self.b['pads'].append(dict(id='u',net='FB'))
        self.assertEqual(q.links(self.b,{'R2':[]},None),([],[]))

    def test_no_scale(self):
        self.b['copper']=[{}]
        with patch.object(q,'review_routes') as fn:
            r=q.analyze(self.b,self.b,{'R2':[1,0]})
            fn.assert_not_called()
        self.assertEqual(r['rows'][0]['status'],'待核实')
        self.assertFalse(r['matched'])

    def test_context_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ('first','second'):
                (Path(folder)/(name+'.json')).write_text('{"owners":{},"lines":[],"polylines":[],"vias":[],"pads":[]}')
            with self.assertRaisesRegex(ValueError,'改前板图'):
                q.context(dict(self.b,polylines=[]),Path(folder))

    def test_changed_net(self):
        b=dict(self.b,pads=[dict(p,net='other') for p in self.b['pads']])
        with patch.object(q,'review_routes',return_value={'paths':[]}),self.assertRaisesRegex(ValueError,'端点网络'):
            q.analyze(self.b,b,{'R2':[1,0]})
