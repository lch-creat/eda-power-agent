from pathlib import Path
import copy
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
sys.path.insert(0,str(ROOT/'demo'))
from boost import model
from desktop_read import Reader
from workbench import data_for
from topology import describe


class DesktopReadTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.r=Reader(Path(tmp.name))
        self.b,self.p=model()
        self.p['parts'][0]['m']='TEACHING-IC'
        self.attach()
        self.cfg=self.r.profile('GND',{'U1':dict(kind='Boost',model='TEACHING-IC',pins=self.r.parts['U1'],
                  vin='5',sw='1',gnd='2',fb='3',vref=.75,source='Example manual p.2')})

    def attach(self):
        raw=json.dumps(self.b).encode()
        self.r.attach(self.b,[raw,raw],self.p)

    def data(self):
        return data_for(self.b,'GND',self.p,profile=self.cfg)

    def test_unknown_no_inference(self):
        s=data_for(self.b,'GND',self.p)['review']['stages'][0]
        self.assertNotIn('label',s)

    def test_custom(self):
        s=self.data()['review']['stages'][0]
        self.assertTrue(s['source']['custom'])
        self.assertAlmostEqual(s['label']['volts'],8.25)
        self.assertAlmostEqual(s['catalog']['volts'],6.25)
        self.assertNotIn('url',s['source'])

    def test_invalid_reference(self):
        for v in (0,-.1,True,'1',float('nan'),float('inf'),101):
            self.cfg['chips']['U1']['vref']=v
            with self.assertRaises(ValueError):self.data()

    def test_identity(self):
        for k,v in [('model','Other'),('source',''),('pins',{}),('vin','2'),('sw','9'),('fb','6'),
                    ('kind','Buck'),('gnd','3'),('fb','1'),('source',' '*4)]:
            with self.subTest(k=k,v=v):
                cfg=copy.deepcopy(self.cfg)
                cfg['chips']['U1'][k]=v
                with self.assertRaises(ValueError):describe(self.b,'GND',self.p,cfg)

    def test_wrong_board(self):
        self.cfg['board']['pcb']='new'
        with self.assertRaises(ValueError):self.data()

    def test_no_override(self):
        self.p['parts'][0]['m']=self.cfg['chips']['U1']['model']='MT3608'
        with self.assertRaises(ValueError):self.data()

    def test_wrong_ground(self):
        self.cfg['ground']='AGND'
        with self.assertRaises(ValueError):self.data()

    def test_nondefault_ground(self):
        for p in self.b['pads']:
            if p['net']=='GND':p['net']='0V'
        for x in self.p['parts']:
            x['n']={k:'0V' if n=='GND' else n for k,n in x['n'].items()}
        self.attach()
        self.cfg['chips']['U1']['pins']=self.r.parts['U1']
        self.cfg['ground']='0V'
        self.assertTrue(describe(self.b,'0V',self.p,self.cfg)['stages'])

    def test_without_page(self):
        with self.assertRaises(ValueError):describe(self.b,'GND',None,self.cfg)

    def test_wrong_sheet(self):
        self.p['parts'][0]['n']['1']='bad'
        with self.assertRaises(ValueError):self.attach()

    def test_different_frames(self):
        with self.assertRaises(ValueError):self.r.attach(self.b,[b'{}',b'[]'],self.p)

    def test_replay_and_profile_reload(self):
        index=self.r.generate('GND',self.cfg)
        self.assertTrue(index.is_file())
        self.assertIn('用户提供',index.read_text(encoding='utf8'))
        previous=self.r.capture
        self.r.replay(previous)
        self.assertNotEqual(self.r.capture,previous)
        self.r.load_settings('GND',index.parents[1]/'profile.json')
        self.assertEqual(self.r.custom,self.cfg['chips'])
        self.assertIsNone(self.r.sid)

    def test_tampered(self):
        (self.r.capture/'first.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):self.r.generate('GND')

    def test_wrong_conditions(self):
        f=self.r.root/'bad.json'
        f.write_text('{"ground":"GND","snapshot_sha256":"bad"}')
        with self.assertRaises(ValueError):self.r.load_settings('GND',f)
        self.assertIsNone(self.r.conditions)

    def test_binding_and_focus(self):
        self.r.bind(object(),'a')
        self.assertIsNone(self.r.capture)
        with patch('current_board.visible',return_value=[dict(sessionId='b')]),patch('dual_capture.read') as read:
            with self.assertRaises(ValueError):self.r.read_board()
            read.assert_not_called()

    def test_session_disappears(self):
        self.r.bind(object(),'a')
        with patch('current_board.visible',side_effect=[[dict(sessionId='a')],[]]),patch('current_sheet.capture',return_value=(self.p,b'')):
            with self.assertRaises(ValueError):self.r.read_sheet()
            self.assertIsNone(self.r.sheet)

    def test_single_board_no_page(self):
        self.p=None
        self.attach()
        self.assertTrue(self.r.generate('GND').is_file())

    def test_pin_mapping_resolves_buck_input(self):
        from topology import infer
        parts={'U9':{'1':'V1','2':'V2','3':'SW','4':'GND','5':'FB'},'L1':{'1':'SW','2':'O'}}
        for n,net in enumerate(['V1','V2','O']):parts['C'+str(n)]={'1':net,'2':'GND'}
        self.assertEqual(infer(parts,'GND')['stages'],[])
        t=infer(parts,'GND',{'U9':dict(kind='Buck',vin='2',sw='3')})
        self.assertEqual(t['stages'][0]['source'],'V2')
