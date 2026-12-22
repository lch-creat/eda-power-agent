import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
import dual_capture as cap
try:
    import dual_dc as dc
except ModuleNotFoundError as e:
    if e.name not in ('scipy','numpy'):raise
    dc=None


class CaptureTest(unittest.TestCase):
    def setUp(self):
        self.board=dict(owners={'e1e2':'C1'},pads=[
            dict(id=k,net='g',padNumber='1',layer=1,x=0,y=0) for k in ('e1e2','e12')],
            components=[dict(designator='C1')],pcbs=[{}])
    def test_explicit_owner(self):
        self.assertEqual([x['label'] for x in cap.ports(self.board)['g']],['C1.1','独立焊盘'])
    def test_wrong_owner(self):
        self.board['owners']['e12']='R1'
        with self.assertRaises(ValueError):cap.ports(self.board)
    def test_repeat_id(self):
        self.board['pads'][1]['id']='e1e2'
        with self.assertRaises(ValueError):cap.ports(self.board)
    def test_multiple(self):
        self.board['pcbs'].append({})
        with self.assertRaises(ValueError):cap.ports(self.board)
    def test_script(self):
        s=cap.script()
        self.assertIn('getState_PourFills',s)
        self.assertIn('getAllPinsByPrimitiveId',s)
        for x in ('.modify','.create','.save','.close','.delete','.activate','.setState_'):
            self.assertNotIn(x,s)


@unittest.skipIf(dc is None,'optional scipy and numpy')
class DualTest(unittest.TestCase):
    def setUp(self):
        self.rails=[dict(amps=1,source_v=5),dict(amps=1,source_v=5)]
        self.m=[[0.]*4 for _ in range(4)]
        self.m[0][0]=self.m[2][2]=20.
        self.m[0][2]=self.m[2][0]=10.
        self.windows=[[4.90,5.1],[4.95,5.1]]
        self.caps=[None,None]
    def calc(self):
        return dc.budget([[0,10],[0,20]],self.m,self.rails,[0,0],0,self.windows,self.caps)
    def test_other_binds(self):
        r=self.calc()
        self.assertAlmostEqual(r['maximum_a'],1.)
        self.assertEqual(r['binding'],[[1,'min_v']])
        self.assertAlmostEqual(r['rows'][0]['terminal_v'],4.96)
    def test_negative_cross(self):
        self.m[2][0]=self.m[0][2]=-10.
        self.windows[1]=[4.95,5.]
        r=self.calc()
        self.assertAlmostEqual(r['rows'][1]['change_mv'],10)
        self.assertAlmostEqual(r['maximum_a'],110/30)
    def test_overvoltage(self):
        self.m[2][0]=self.m[0][2]=-10.
        self.windows[1]=[4.95,4.98]
        self.assertEqual(self.calc()['binding'],[[1,'max_v']])
    def test_upper_creates_min(self):
        self.windows[0]=[4.90,4.98]
        self.assertAlmostEqual(self.calc()['minimum_a'],1/3)
    def test_missing_window(self):
        self.windows[0]=None
        self.assertIsNone(self.calc()['additional_a'])
    def test_fixed_bad(self):
        self.caps[1]=.8
        self.assertFalse(self.calc()['feasible'])
    def test_limit(self):
        self.caps[0]=.7
        self.assertFalse(self.calc()['inside'])
        self.assertEqual(self.calc()['binding'],[[0,'amps']])
    def test_no_transfer(self):
        self.m[2][0]=self.m[0][2]=0
        self.windows[1]=[4.98,5.1]
        self.assertFalse(self.calc()['feasible'])
    def test_disabled(self):
        self.rails[1]['amps']=0
        self.assertEqual(self.calc()['status'],'OTHER_OFF')

    def test_tie(self):
        self.caps[0]=1
        self.assertEqual(len(self.calc()['binding']),2)
    def test_passive_strip(self):
        # Uniform bar, 10 parallel rows, 30 squares along each row.
        board=dict(project=dict(uuid='a'),pcb=dict(uuid='b'),vias=[],pads=[
            dict(id=ref,net='G',layer=1,x=x,y=10,hole=None,rotation=0,pad=['RECT',2,20])
            for ref,x in zip('abcd',[1,21,41,61])])
        overlay=dict(project='a',pcb='b',regions=[dict(net='G',layer=1,rings=[[(0,0),(62,0),(62,20),(0,20)]])])
        ev=dc.network(board,overlay,'G',2,1.75e-8,35,1.6,20,list('abcd'))
        basis,checks=dc.combine(ev,[('a','c'),('d','c'),('a','b'),('d','b')])
        self.assertAlmostEqual(basis[0]['transfer'][2],.5)
        self.assertAlmostEqual(basis[0]['transfer'][3],-.5)
        self.assertAlmostEqual(basis[1]['transfer'][2],0)
        self.assertLess(max(q['voltage_error_mv'] for q in checks),1e-8)
