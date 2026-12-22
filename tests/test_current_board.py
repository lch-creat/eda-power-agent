import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'verify'))
import current_board as cb


class Fake:
    def __init__(self, *results):
        self.results = iter(results)
        self.calls = []

    def run(self, args, timeout):
        self.calls.append(args)
        return {'ok':True, 'value':next(self.results)}


class TestCurrent(unittest.TestCase):
    def setUp(self):
        s = json.loads((ROOT/'tests/fixtures/v05_case_b_snapshot.json').read_bytes())
        s.update(liveRead=True, liveCoverage=dict(counts=dict.fromkeys(
            ['Pour','Poured','Fill','Region','Arc'],0), unsupported=[]))
        self.s = s

    def test_session_scope(self):
        v = dict(sessionId='a', status='alive', headless=False)
        sessions = cb.visible(Fake([v, dict(v,headless=True), dict(v,status='closed')]))
        self.assertEqual(cb.choose(sessions,None),'a')
        sessions.append(dict(v,sessionId='b'))
        self.assertEqual(cb.choose(sessions,'b'),'b')
        for sid in (None, 'absent'):
            with self.assertRaises(ValueError):
                cb.choose(sessions,sid)

    def test_stable_capture(self):
        cli = Fake(self.s,self.s)
        s, raw = cb.capture(cli,'a')
        self.assertEqual(s,json.loads(raw))
        self.assertEqual([args[:3] for args in cli.calls], [['invoke','--session','a']]*2)

    def test_change(self):
        for field in ['tabId','lines','pads']:
            with self.subTest(field=field), self.assertRaises(ValueError):
                cb.capture(Fake(self.s,dict(self.s, **{field:'changed'})), 'a')

    def test_unknown_copper(self):
        self.s['liveCoverage']['counts']['Poured'] = None
        s, _ = cb.capture(Fake(self.s,self.s),'a')
        self.assertFalse(s['pourData']['complete'])

    def test_missing_focus(self):
        for reason in cb.REASONS:
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                cb.capture(Fake({'ok':False,'reason':reason}), 'a')

    def test_wrong_project(self):
        bad = copy.deepcopy(self.s)
        bad['pcb']['parentProjectUuid']='elsewhere'
        with self.assertRaises(ValueError):
            cb.capture(Fake(bad,bad),'a')

    def test_read_only_script(self):
        code = cb.SCRIPT.read_text(encoding='utf8')
        for name in ('openDocument','activateDocument','closeDocument','save','modify','create',
                     'delete','checkDetailed','setState_'):
            self.assertNotIn('.'+name,code)
