import http.client
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'verify'),str(ROOT)]
from demo.boost import model
import live_locator as live


def capture():
    b,p=model()
    b.update(tabId='pcb',liveRead=True)
    for i,c in enumerate(b['components']):
        c.update(id=str(i),x=10,y=20,layer=1,rotation=0)
    return SimpleNamespace(board=b,sheet=p,cli=object(),sid='demo')


class Link(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.r=capture()
        self.path=Path(tmp.name)/'index.html'
        self.path.write_text('/*LIVE_CONTROLS*/',encoding='utf8')
        self.s=live.LiveView(self.r,self.path)
        self.addCleanup(self.s.end)
        mocked=patch.object(live,'locate')
        self.called=mocked.start()
        self.addCleanup(mocked.stop)

    def req(self,data=None,path=None,**kw):
        c=http.client.HTTPConnection(self.s.host,timeout=3)
        try:
            headers={'Origin':'http://'+self.s.host,'Content-Type':'application/json','X-VoltReach':'locate',**kw}
            c.request('GET' if data is None else 'POST',path or self.s.route,
                      None if data is None else json.dumps(data),headers)
            r=c.getresponse()
            return r.status,r.read()
        finally:c.close()

    def test_live_only(self):
        self.assertIn(b'liveRefresh',self.req()[1])
        self.assertNotIn(b'liveRefresh',self.path.read_bytes())
        self.r.sid=None
        with self.assertRaises(ValueError):live.LiveView(self.r,self.path)

    def test_scope(self):
        data=dict(kind='pad',key='U1.3')
        for opt in [{'Origin':'https://example.invalid'},{'Host':'localhost'},{'path':'/'},
                    {'Content-Type':'text/plain'},{'X-VoltReach':''}]:
            self.assertEqual(403,self.req(data,**opt)[0])
        for obj in [dict(data,x=8),dict(data,key='missing'),dict(data,kind='zoom'),[]]:
            self.assertEqual(400,self.req(obj)[0])
        self.called.assert_not_called()

    def test_busy_expired(self):
        data=dict(kind='component',key='U1')
        with self.s.lock:self.assertEqual(409,self.req(data)[0])
        self.s.deadline=0
        self.assertEqual(403,self.req(data)[0])
        self.assertEqual(404,self.req()[0])
        self.called.assert_not_called()

    def test_dispatch(self):
        for k,key in [('component','U1'),('sheet','U1'),('pad','U1.3')]:
            self.assertEqual(200,self.req(dict(kind=k,key=key))[0])
            goal=self.called.call_args.args[2]
            self.assertEqual(goal['ref'],'U1')
            self.assertEqual(goal['sheet'],k=='sheet')
        self.assertEqual('FB',goal['net'])
        self.called.side_effect=ValueError('changed')
        self.assertEqual(422,self.req(dict(kind='sheet',key='U1'))[0])

    def test_duplicate_or_foreign(self):
        self.r.board['pads'].append(self.r.board['pads'][2])
        self.r.sheet['pcbId']='other'
        for k,key in [('pad','U1.3'),('sheet','U1')]:
            self.assertEqual(400,self.req(dict(kind=k,key=key))[0])
        self.called.assert_not_called()

    @unittest.skipUnless(shutil.which('node'),'requires Node')
    def test_editor(self):
        cases=[]
        for k,key in [('component','U1'),('sheet','U1'),('pad','U1.3')]:
            goal=live.target(self.r.board,self.r.sheet,k,key)
            cases.append([goal,live.script(goal),live.script(goal,True)])
        subprocess.run(['node',str(ROOT/'tests/locator_mock.cjs')],input=json.dumps(cases),
                       text=True,check=True,timeout=15)
