import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
from copy_review import screen, check_change, clean
from copy_trial import trial, verify_coverage, restore


class CopyTrial(unittest.TestCase):
    def setUp(self):
        self.board=dict(polylines=[dict(layer=11,polygon=['R',0,100,100,100,0,10])],pads=[],vias=[])
        self.shapes={'R1':dict(box=[10,30,20,40],lock=False),'C2':dict(box=[40,30,50,40],lock=False)}

    def test_movement(self):
        self.assertFalse(screen(self.board,self.shapes,{'R1':[5,0]}))
        self.assertTrue(screen(self.board,self.shapes,{'R1':[5,0]},[[24,31,30,32]]))
        self.assertTrue(screen(self.board,self.shapes,{'R1':[10,0],'C2':[-11,0]}))
        self.assertTrue(screen(self.board,self.shapes,{'R1':[-12,0]}))
        self.assertFalse(screen(self.board,self.shapes,{'R1':[10,0]},margin=9))
        self.assertTrue(screen(self.board,self.shapes,{'R1':[10,0]},margin=10))

    def test_lock_and_invalid(self):
        self.shapes['R1']['lock']=True
        self.assertTrue(screen(self.board,self.shapes,{'R1':[1,0]}))
        for x in [0,21,True,float('nan'),float('inf')]:
            with self.assertRaises(ValueError):
                screen(self.board,self.shapes,{'R1':[x,0]})

    def test_incomplete(self):
        b=dict(liveCoverage=dict(counts=dict(Pour=1,Poured=1,Arc=0,Region=0,Fill=0),unsupported=[]),
               copper=[dict(parent='P',layer=1,items=[{}])],borders=[dict(id='P',layer=1)])
        verify_coverage(b)
        for k in ('Region','Fill','Arc'):
            b['liveCoverage']['counts'][k]=None
            with self.assertRaises(ValueError):
                verify_coverage(b)
            b['liveCoverage']['counts'][k]=0
        b['copper'][0]['parent']='Z'
        with self.assertRaises(ValueError):
            verify_coverage(b)

    def test_inconsistent_check(self):
        d=dict(state='passed',groups=[dict(name=str(i),count=0) for i in range(8)],failedItems=0,totalCount=0,violations=[])
        e=dict(d=d,w=dict(items=[],total=0,hasMore=False))
        self.assertTrue(clean(e))
        d['groups'][1]['count']=1
        self.assertFalse(clean(e))
        d['groups'][1]['count']=0
        e['w']['hasMore']=True
        self.assertFalse(clean(e))

    def test_target_protection(self):
        with TemporaryDirectory() as f:
            d=Path(f)
            with self.assertRaises(ValueError):
                trial(d,d/'inside',{}, {},None)
            with self.assertRaises(ValueError):
                trial(d,d,{}, {},None)

    def test_geometry(self):
        a=dict(pads=[],vias=[],lines=[],owners={},borders=[],polylines=[],pcb=dict(uuid='A'),
               components=[dict(id='e1',designator='R1',x=0,y=0)])
        b=dict(a,components=[dict(a['components'][0],x=1)])
        check_change(a,b,{'R1':[1,0]})
        for board in [dict(b,lines=[{}]),dict(b,pcb=dict(uuid='B')),a]:
            with self.assertRaises(ValueError):
                check_change(a,board,{'R1':[1,0]})

    def test_restore_tamper(self):
        with TemporaryDirectory() as t:
            d=Path(t)/'run'
            (d/'backup').mkdir(parents=True)
            (d/'manifest.json').write_text('{}')
            (d/'backup'/'new').write_text('changed')
            with self.assertRaises(ValueError):
                restore(d,Path(t)/'unrelated',None)
