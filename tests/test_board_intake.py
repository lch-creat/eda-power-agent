import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'verify'))
import board_intake as bi

FIX = ROOT / 'tests/fixtures'
SOURCE = FIX / 'v05_case_b_snapshot.json'
ARGS = '--rails VIN GND --source J1 --load A J2 500mA --load B J3 1.5A --vary B --volts 4.95 4.95 --limits 4.85 5.15 --copper 35 1.75e-8 20 --feedback none --explicit-only'


class IntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.out = self.directory / 'report'
        self.snap = json.loads(SOURCE.read_bytes())
        self.path = self.directory / 'input.json'

    def run_case(self, flags=ARGS):
        raw = json.dumps(self.snap).encode()
        self.path.write_bytes(raw)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = bi.main(['run', str(self.path), *flags.split(), '--out', str(self.out)])
        self.assertEqual(raw, self.path.read_bytes())
        return rc

    def test_full_report(self):
        self.assertEqual(self.run_case(), 1)
        self.assertIn('4.8320', (self.out / 'voltage_summary.txt').read_text(encoding='utf8'))
        self.assertTrue((self.out / 'voltreach_report.html').is_file())
        cfg = json.loads((self.out / 'config.json').read_bytes())
        self.assertEqual(cfg['loads'][0]['positive'], 'J2.2')
        self.assertEqual(cfg['conditions'][2]['currents_A'], {'A':0.5,'B':1.5})

    def test_other_polarity(self):
        other = json.loads((FIX / 'v05_compat_v042_snapshot.json').read_bytes())
        self.assertEqual(bi.endpoint(bi.inventory(other), ['VOUT','GND'], 'J2'),
                         dict(positive='J2.1', negative='J2.2'))

    def test_ambiguous(self):
        parts = bi.inventory(self.snap)
        parts['J2']['VIN'].append('J2.3')
        with self.assertRaises(ValueError):
            bi.endpoint(parts, ['VIN','GND'], 'J2')
        got = bi.endpoint(parts, ['VIN','GND'], 'J2.3/J2.1')
        self.assertEqual(got['positive'], 'J2.3')

    def test_refusals(self):
        for before, after in [('J2','J2.1/J2.2'),('J1','J3'),('J2','J9'),('500mA','500'),
                              ('1.5A','-2A'), ('--vary B','--vary C'), ('5.15','nan'),
                              ('4.85','5.3'), ('VIN','GND'), ('--load A','--load B'),
                              ('--explicit-only',''),('1.75e-8','inf'),('35','0')]:
            with self.subTest(after=after):
                self.assertEqual(self.run_case(ARGS.replace(before, after)), 2)
                self.assertFalse(self.out.exists())

    def test_source_limit(self):
        self.assertEqual(self.run_case(ARGS + ' --source-max 400mA'), 1)
        self.assertEqual(json.loads((self.out / 'load_spec.json').read_bytes())['source_max_a'], 0.4)

    def test_no_overwrite(self):
        self.out.mkdir()
        self.assertEqual(self.run_case(), 2)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_scan(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            self.assertEqual(bi.main(['scan', str(SOURCE), '--net','VIN']), 0)
        self.assertEqual(json.loads(stream.getvalue())['J1']['VIN'], ['J1.2'])

    def test_bad_snapshot(self):
        for change in [dict(docReady=False), dict(pours=[{}]), dict(pourData={'complete':False}),
                       dict(errors=['failed']), dict(pads=self.snap['pads']*2)]:
            with self.subTest(field=list(change)[0]):
                self.snap = dict(json.loads(SOURCE.read_bytes()), **change)
                self.assertEqual(self.run_case(), 2)
                self.assertFalse(self.out.exists())
