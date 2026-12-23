import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class OfflineDemo(unittest.TestCase):
    def test_three_cases_from_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'demo output'
            cmd=[sys.executable,'-B',str(ROOT/'demo/run.py'),'--out',str(out)]
            result=subprocess.run(cmd,cwd=tmp,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            manifest=json.loads((out/'manifest.json').read_bytes())
            self.assertEqual(manifest['verified'],3)
            self.assertEqual(len(manifest['sha256']),4)
            for name,value in manifest['sha256'].items():
                self.assertEqual(hashlib.sha256((out/name).read_bytes()).hexdigest(),value)
            for name in ('01-buck/review.html','02-load/voltreach_report.html','03-boost/index.html'):
                self.assertTrue((out/name).is_file())
            c=json.loads((out/'03-boost/review.json').read_bytes())
            self.assertEqual(c['components']['R1']['state'],'mismatch')
            self.assertEqual(c['components']['R2']['state'],'mismatch')
            self.assertAlmostEqual(c['stages'][0]['spacing']['mm'],3.2004)
            (out/'index.html').write_bytes(b'keep')
            self.assertNotEqual(subprocess.run(cmd,cwd=tmp,capture_output=True).returncode,0)
            self.assertEqual((out/'index.html').read_bytes(),b'keep')
