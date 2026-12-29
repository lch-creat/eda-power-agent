import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
import local_design as ld
import assist


class LocalDesignTests(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.request=['12V转5V输出2A','--out',str(self.root/'job')]

    def test_offline_default(self):
        with patch.object(ld,'generate') as run:
            self.assertEqual(assist.main(self.request),0)
            run.assert_not_called()

    def test_single_request(self):
        with patch.object(ld,'generate',return_value=dict(status='LOCAL_VERIFIED',counts=dict(components=11,pads=26,lines=51,vias=7))) as run:
            self.assertEqual(assist.main(self.request+['--create-local']),0)
            run.assert_called_once_with(self.root/'job',2)
            self.assertIn('VoltReach-project.zip',(self.root/'job/index.html').read_text(encoding='utf8'))

    def test_no_target_override(self):
        for arg in ('--project','--session','--plan','--capture','--trial','--chip'):
            self.assertEqual(assist.main(self.request+['--create-local',arg,'existing']),2)
        self.assertFalse((self.root/'job').exists())

    def test_no_project_for_overload(self):
        with patch.object(ld,'generate') as run:
            self.assertEqual(assist.main(['12V转5V输出4A',*self.request[1:],'--create-local']),3)
            run.assert_not_called()

    def test_mode_guard(self):
        for mode in ['ONLINE','unknown']:
            with patch.object(ld,'call',side_effect=[dict(connected=True,versionMatch=True),dict(mode=mode)]) as call:
                with self.assertRaises(ValueError):
                    ld.create_local('exe')
                self.assertEqual(call.call_count,2)

    def test_connection_guard(self):
        for flag in ('connected','versionMatch'):
            with patch.object(ld,'call',return_value={flag:True}) as call:
                with self.assertRaises(ValueError):
                    ld.create_local('exe')
                self.assertEqual(call.call_count,1)

    def test_foreign_session(self):
        with patch.object(ld,'local_mode'),patch.object(ld,'call',side_effect=[[dict(sessionId='old')],dict(sessionId='old')]) as call:
            with self.assertRaises(ValueError):
                ld.create_local('exe')
            self.assertEqual(call.call_count,2)

    def test_guard_ownership(self):
        row=dict(sessionId='x',origin='cli',status='alive',headless=True)
        for changed in [dict(origin='user'),dict(headless=False),dict(path='board'),dict(status='dead')]:
            with patch.object(ld,'call',return_value=[{**row,**changed}]),self.assertRaises(ValueError):
                ld.owner('exe','x')

    def test_labels(self):
        f=self.root/'p1.esch2'
        def write(labels):
            f.write_text('\n'.join(json.dumps(dict(type='TEXT',id=i))+'||'+json.dumps(dict(value=v))+'|' for i,v in enumerate(labels)),encoding='utf8')
        labels=['单负载原理图','J2 负载 A 2 A','J3 同网备用（未接负载）']
        write(labels)
        ld.verify_labels(self.root,2)
        with self.assertRaises(ValueError):
            ld.verify_labels(self.root,1)
        write(labels+['J3 负载 B 1.5 A'])
        with self.assertRaises(ValueError):
            ld.verify_labels(self.root,2)

    def test_capture_basis(self):
        with self.assertRaises(ValueError):
            ld.verify_sch(dict(verification_basis='same_session',overall=dict(ok=True)))

    def test_missing_checks(self):
        with self.assertRaises(ValueError):
            ld.verify_board(dict(drc_required=True,overall=dict(ok=True),checks=dict(capture_ok=True)))

    def test_no_drc(self):
        with self.assertRaises(ValueError):
            ld.verify_board(dict(drc_required=False,overall=dict(ok=True)))
