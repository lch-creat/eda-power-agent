import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
import ask_board as ab

FIX=ROOT/'tests/fixtures/v05_case_b_snapshot.json'
ARGS='--rails VIN GND --source J1 --load A J2 500mA --load B J3 1A --vary B --volts 4.95 4.95 --limits 4.85 5.15 --copper 35 1.75e-8 20 --feedback none --explicit-only'

class Ask(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.out=Path(t.name)/'q'

    def invoke(self,flags=ARGS,live=False,add='500mA'):
        args=['--out',str(self.out),'--add='+add,*flags.split()]
        if not live: args.extend(['--snapshot',str(FIX)])
        with contextlib.redirect_stdout(io.StringIO()):
            rc=ab.main(args)
        f=self.out/'answer.json'
        return rc,json.loads(f.read_bytes()) if f.exists() else {}

    def test_delta(self):
        rc,r=self.invoke()
        self.assertEqual(rc,1)
        self.assertEqual((r['baseline'],r['after']),('PASS','FAIL'))
        self.assertAlmostEqual(r['trial']['loads']['B']['terminal_v_low'],4.832)
        self.assertAlmostEqual(r['before']['loads']['A']['terminal_v_low'],4.8875)
        self.assertAlmostEqual(r['bounds']['max_a'],1.25)
        self.assertTrue((self.out/r['html']).is_file())

    def test_limit(self):
        rc,r=self.invoke(ARGS+' --source-max 1.55A',add='100mA')
        self.assertEqual((rc,r['after']),(1,'FAIL'))
        self.assertEqual(r['trial']['loads']['B']['status'],'PASS')

    def test_boundary(self):
        rc,r=self.invoke(add='250mA')
        self.assertEqual((rc,r['after']),(0,'PASS'))

    def test_missing(self):
        rc,r=self.invoke('--vary B')
        self.assertEqual((rc,r['status']),(2,'NEEDS_INPUT'))
        self.assertNotIn('哪一路增流',r['questions'])
        self.assertIn('J2',r['ports'])

    def test_changed(self):
        self.assertEqual(self.invoke(ARGS+' --expect old'),(2,{}))

    def test_invalid(self):
        self.assertEqual(self.invoke(add='-1A'),(2,{}))

    def test_live(self):
        def read(args):
            Path(args[1]).write_bytes(FIX.read_bytes())
            return 0
        with patch.object(ab.cb,'main',side_effect=read) as m:
            rc,r=self.invoke(live=True)
        self.assertEqual((rc,r['origin']),(1,'current'))
        m.assert_called_once()

    def test_unsupported(self):
        def read(args):
            Path(args[1]).write_text(json.dumps(dict(json.loads(FIX.read_bytes()),pours=[{}])))
            return 0
        with patch.object(ab.cb,'main',side_effect=read):
            rc,r=self.invoke('',live=True)
        self.assertEqual((rc,r['status']),(2,'UNSUPPORTED'))
        self.assertNotIn('trial',r)
