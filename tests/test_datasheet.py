import io
import sys
import json
import unittest
from pathlib import Path
from contextlib import redirect_stdout,redirect_stderr
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
import assist
from datasheet import dropout, buck
from passive_screen import targets, evaluate
from buck_select import screen
from buck_circuit import compile_circuit
from fixed_ldo import resolve,screen_linear


def sample():
    return {
        1:'Input, 2-A Output,\ncontinuous output current',
        3:('VIN 3 -\nSW 2 O\nFB 4 I\nGND 1 -\nEN 5 I test. Float the EN pin to disable.\n'
           'Connect a 0.1-µF capacitor between BOOT and\nBOOT 6 O\nSW pins'),
        4:'VIN -0.3 30 V\n6.3 Recommended Operating Conditions\nVIN 4.5 28 V\nV Input voltage range EN -0.1 7 V',
        5:('V Feedback Voltage V = 12 V 0.581 0.596 0.611 V\nFB IN\nF Centre switching frequency 390 500 630 kHz\n'
           'V Rising 1.28 1.35 V\n(EN_RISING)\nEnable threshold'),
        14:'ceramic capacitor over 10 µF is recommended for the decoupling',
        17:'Recommended Component Values\nV (V) L (µH) C (µF) R2 (kΩ) R3 (kΩ)\nOUT OUT\n3.3 10 44 100 22.1 56'
    }


def report():
    r=screen(12,12,3.3,1.5,'TPS54202')
    c=next(x for x in r['rows'] if x['model']==r['selected'])
    buck(sample().__getitem__,c,17)
    return r


class Extraction(unittest.TestCase):
    def test_en(self):
        b=compile_circuit(report())
        self.assertEqual(b['nets']['EN'],['U1.5','J3.1'])
        self.assertIn('J3.2',b['nets']['GND'])
        self.assertNotIn('U1.5',b['nets']['VIN'])
        self.assertEqual(b['nc'],[])

    def test_recommended_and_typ(self):
        c={'pages':{}}
        buck(sample().__getitem__,c,17)
        self.assertEqual(c['vin_v'],[4.5,28])
        self.assertEqual(c['khz'],500)
        self.assertEqual(c['boot_nf'],100)
        self.assertEqual(c['references']['3.3'],dict(l_uh=10,cout_uf=44))

    def test_conflict(self):
        for n in [3,4,5,14,17]:
            p=sample()
            p[n]+='\n'+p[n]
            with self.assertRaises(ValueError):
                buck(p.__getitem__,{'pages':{}},17)

    def test_follow_conditions(self):
        def row(band,v,temp=None):
            return [None,None,temp,band,v,None,None,None]
        condition='IOUT = 500mA,\n−40°C ≤ TJ ≤ +125°C'
        rows=[row('1.8V ≤ VOUT < 2.5V','325 380','IOUT = 500mA, -40°C ≤ TJ ≤ +85°C'),
              row('1.5V ≤ VOUT < 1.8V','425',condition),
              row('1.8V ≤ VOUT < 2.5V','400'),
              row('1.8V ≤ VOUT < 2.5V, DYD package','420')]
        self.assertEqual(dropout(rows,1.8,.5)[0],.4)
        for data,v,i in [(rows,1.8,1),(rows,2.5,.5),(rows+rows,1.8,.5)]:
            with self.assertRaises(ValueError):dropout(data,v,i)

    def test_no_pdf_write(self):
        with TemporaryDirectory() as t,redirect_stderr(io.StringIO()):
            for extra in (['--bind-library'],['--create-local'],['--profile','other.json']):
                self.assertEqual(assist.main(['12V转5V输出1A','--model','TEST','--datasheet','missing.pdf',
                                              '--out',t+'/result',*extra]),2)
            self.assertFalse((Path(t)/'result').exists())


class Parts(unittest.TestCase):
    def test_min_frequency(self):
        t=targets(report())
        self.assertAlmostEqual(t['l_required'],13.63247863248)
        self.assertEqual(t['cout_uf'],44)
        self.assertAlmostEqual(t['top_k'],45.3)
        self.assertLess(t['fb_range'][0],t['typ_v'])

    def test_inductor(self):
        part=dict(kind='L',mpn='L',min_uh=15,at_a=2,isat_a=3,irms_a=2,source='test')
        for patch,status in [({},'保留初筛'),({'min_uh':12},'排除'),({'at_a':1},'待补资料'),
                             ({'isat_a':1.5},'排除'),({'irms_a':1.5},'排除')]:
            self.assertEqual(evaluate(targets(report()),[dict(part,**patch)])[0]['state'],status)

    def test_mlcc(self):
        part=dict(kind='C',mpn='X',bias_v=12,rated_v=25,ceramic=True,effective_min_uf=10,source='test')
        rows=evaluate(targets(report()),[part])
        self.assertEqual([r['state'] for r in rows],['排除','待补资料'])
        self.assertEqual(evaluate(targets(report()),[dict(part,effective_min_uf=11)])[0]['state'],'保留初筛')

    def test_linear(self):
        t=targets(screen_linear(5,5,3.3,.2,resolve('TLV75533P',None)))
        self.assertNotIn('l_typ',t)
        part=dict(kind='C',mpn='X',bias_v=3.3,rated_v=10,ceramic=True,effective_min_uf=2,source='test')
        self.assertEqual(evaluate(t,[part])[1]['state'],'待补资料')
        self.assertEqual(evaluate(t,[dict(part,effective_max_uf=201)])[1]['state'],'排除')
        self.assertEqual(evaluate(dict(t,cout_max_uf=None),[dict(part,effective_max_uf=10)])[1]['state'],'待补资料')
        self.assertEqual(evaluate(t,[dict(part,effective_max_uf=10)])[1]['state'],'保留初筛')

    def test_bad_input(self):
        for rows in [[dict(mpn='X',kind='C',rated_v=True)],[dict(mpn='X',kind='C')]*2,
                     [dict(mpn='X',kind='L',tol_pct=110)],[dict(mpn='X',kind='L',isat_a=float('nan'))]]:
            with self.assertRaises(ValueError):evaluate(targets(report()),rows)

    def test_entry_no_dependencies(self):
        with TemporaryDirectory() as t,redirect_stdout(io.StringIO()):
            dest=Path(t)/'result'
            self.assertEqual(assist.main(['9-16V转5V输出2A','--model','TPS54308','--profile',
                str(ROOT/'design/examples/tps54308_profile.json'),'--inventory',
                str(ROOT/'design/examples/sample_buck.json'),'--out',str(dest)]),0)
            self.assertTrue((dest/'peripherals.html').is_file())
            self.assertEqual(len(json.loads((dest/'peripherals.json').read_bytes())['candidates']),5)
