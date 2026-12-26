from pathlib import Path
import sys
import unittest
import tempfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
import copy_center as cc
from copy_review import frame_box


class CenterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.board=dict(owners={'a':'C1','b':'C1'},pads=[
            dict(id=i,layer=1,hole=None) for i in 'ab'],lines=[],vias=[],polylines=[])
        self.shapes={'C1':dict(lock=False)}
        self.plan=dict(schema='voltreach/placement-1',board=cc.board_stamp(self.board),
                       moves={'C1':[1,2]},margin=0,keepouts=[])

    def test_identity(self):
        self.board['pads'].reverse()
        self.assertEqual(cc.board_stamp(self.board),self.plan['board'])
        self.board['owners']['a']='C2'
        with self.assertRaisesRegex(ValueError,'板图'):
            cc.validate_plan(self.plan,self.board,self.shapes)

    def test_invalid_draft(self):
        for change in [dict(schema='x'),dict(moves={}),dict(source='other'),
                       dict(moves={'U1':[1,2]}),dict(moves={'C1':[0.01,0]}),
                       dict(moves={'C1':[True,0]}),dict(keepouts=[None])]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                cc.validate_plan({**self.plan,**change},self.board,self.shapes)

    def test_legacy_readonly(self):
        del self.board['pads'][0]['id']
        self.assertIsNone(cc.display_stamp(self.board))

    def test_duplicates(self):
        f=self.home/'draft.json'
        f.write_text('{"moves":1,"moves":2}')
        with self.assertRaises(ValueError):
            cc.read(f)
        self.board['pads'][0]['id']='b'
        self.assertIsNone(cc.display_stamp(self.board))

    def test_eligible(self):
        self.assertEqual(cc.eligible(self.board,self.shapes),['C1'])
        self.board['pads'][0]['layer']=2
        self.assertFalse(cc.eligible(self.board,self.shapes))
        self.board['pads'][0]['layer']=1
        self.shapes['C1']['lock']=True
        self.assertFalse(cc.eligible(self.board,self.shapes))

    def test_frame(self):
        path=[0,0,'L',1,0,1,2,0,2,0,0]
        self.assertEqual(frame_box([path]),(0,2,1,2,0))
        with self.assertRaises(ValueError):
            frame_box([path[:-1]+[1]])

    def test_history_tamper(self):
        job=self.home/'trial-1'
        directory=job/'candidate'
        directory.mkdir(parents=True)
        f=directory/'demo.eprj3'
        f.write_bytes(b'x')
        cc.save(job/'result.json',dict(clean=True,unchanged_source=True,verified_reopen=True))
        cc.save(job/'verified.json',cc.manifest(directory))
        self.assertEqual(cc.verified_file(job),f.resolve())
        f.write_bytes(b'y')
        with self.assertRaises(ValueError):
            cc.verified_file(job)
        self.assertIn('未验证',cc.history(self.home)[0][1])

    def test_changed_source(self):
        scan=dict(board=self.board,shapes=self.shapes,source=self.home,files={'old':'1'})
        with patch.object(cc,'screen',return_value=[]),patch.object(cc,'trial') as run:
            with self.assertRaisesRegex(ValueError,'源工程'):
                cc.execute(scan,self.plan,self.home,'unused')
            run.assert_not_called()

    def test_nested_output(self):
        f=self.home/'demo.eprj3'
        f.touch()
        (self.home/'board.epcb2').touch()
        with self.assertRaisesRegex(ValueError,'输出目录'):
            cc.inspect_project(f,self.home/'history','unused')
        self.assertFalse((self.home/'history').exists())
