import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
import assist
from buck_select import catalog, parse, screen, check_template
from power_review import review


class Selector(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)/'result'

    def invoke(self, text, *args):
        return assist.main([text, '--out', str(self.out), *args])

    def test_range(self):
        self.assertEqual(parse('选型 9 V 至 16 V 转 5 V 输出 500 mA'), (9,16,5,.5))
        for q in ['选型 -9V转5V输出2A','12V转5V输出2A或3A','输入12V，峰值2A']:
            with self.assertRaises(ValueError):
                parse(q)

    def test_bad_numbers(self):
        for xs in [(0,12,5,2),(16,9,5,2),(12,12,True,2),(12,12,5,float('inf'))]:
            with self.assertRaises(ValueError):
                screen(*xs)

    def test_evidence(self):
        records = catalog()
        records[0]['pages']['khz']=0
        f=self.out
        f.write_text(json.dumps(records))
        with self.assertRaises(ValueError):
            catalog(f)

    def test_fixed(self):
        r=screen(12,12,5,2)['rows'][0]
        self.assertAlmostEqual(r['calc']['top_k'],73.89261744966)
        self.assertAlmostEqual(r['calc']['peak_a'],2.3)
        self.assertAlmostEqual(r['calc']['l_uh'],12.1527777778)
        self.assertAlmostEqual(r['calc']['cout_uf'],3.75)
        self.assertAlmostEqual(r['calc']['cin_uf'],3.0381944444)

    def test_range_max(self):
        r=screen(9,16,5,2)['rows'][0]['calc']
        self.assertAlmostEqual(r['cin_uf'],3.125)
        self.assertAlmostEqual(r['l_uh'],14.32291667)

    def test_high_voltage(self):
        result=screen(36,48,12,3.5)
        self.assertEqual([r['model'] for r in result['rows'] if not r['reasons']],['TPS54360'])
        self.assertEqual(result['rows'][-1]['margin_a'],0)
        self.assertNotIn('calc',result['rows'][0])

    def test_cannot_buck(self):
        for lo,hi,vo in [(5,9,5),(12,12,.5),(12,61,5),(60,60,59)]:
            self.assertTrue(all(c['reasons'] for c in screen(lo,hi,vo,1)['rows']))

    def test_no_fallback(self):
        with patch('local_design.generate') as write:
            self.assertEqual(self.invoke('12V转5V输出2A','--model','TPS54202','--create-local'),3)
            write.assert_not_called()
        self.assertFalse((self.out/'spec.json').exists())

    def test_select_only(self):
        self.assertEqual(self.invoke('选型 12V转5V输出2A','--model','TPS54302'),0)
        self.assertFalse((self.out/'schematic').exists())
        self.assertIn('selection.html',(self.out/'index.html').read_text(encoding='utf8'))

    def test_readonly(self):
        self.assertEqual(self.invoke('选型 12V转5V输出2A','--create-local'),2)
        self.assertFalse(self.out.exists())

    def test_light_load(self):
        self.invoke('12V转5V输出100mA')
        self.assertIsNone(assist.read(self.out/'selection.json')['draft']['corner']['ratio'])

    def test_voltage_without_template(self):
        self.assertEqual(self.invoke('24V转3.3V输出1A'),0)
        self.assertEqual(assist.read(self.out/'answer.json')['status'],'SELECTION_ONLY')
        self.assertFalse((self.out/'spec.json').exists())

    def test_unknown(self):
        self.assertEqual(self.invoke('12V转5V输出2A','--model','TPS54302X'),2)
        self.assertFalse((self.out/'spec.json').exists())

    def test_rejected(self):
        self.assertEqual(self.invoke('选型 36V转5V输出1A','--model','TPS54331'),3)
        self.assertTrue((self.out/'selection.html').exists())

    def test_wrong_chip(self):
        self.assertEqual(self.invoke('12V转5V输出2A','--model','tps54302ddcr'),0)
        s=assist.read(self.out/'spec.json')
        r=assist.read(self.out/'selection.json')
        self.assertAlmostEqual(r['draft']['nominal_v'],5.00044)
        from buck_select import verify_plan
        self.assertAlmostEqual(r['draft']['corner']['ratio'],.41906130268)
        plan=assist.read(self.out/'schematic/plan.json')
        verify_plan(r,plan)
        plan['chip_pin_functions']['4']='SW'
        with self.assertRaises(ValueError):
            verify_plan(r,plan)
        plan['chip_pin_functions']['4']='FB'
        plan['components'][0]['device_name']='TPS54202DDCR'
        with self.assertRaises(ValueError):
            verify_plan(r,plan)
        s['buck_design']['chip']['model']='TPS54202'
        with self.assertRaises(ValueError):
            check_template(r,s)

    def test_board_review(self):
        stage=dict(chip='U1',kind='Buck',source='VIN',output='VOUT',switch='SW',cin=[])
        top=dict(parts={'U1':{'2':'VIN','7':'G','8':'SW','5':'F'},
                        'R1':{'1':'VOUT','2':'F'},'R2':{'1':'F','2':'G'}},
                 stages=[stage],ground='G')
        def run(model):
            page=dict(parts=[dict(ref='U1',m=model),dict(ref='R1',v='52.5k'),dict(ref='R2',v='10k')])
            return review(dict(pads=[],owners={}),top,page)['stages'][0]
        for model in ('TPS54331','TPS54360DDAR'):
            self.assertAlmostEqual(run(model)['label']['volts'],5)
        self.assertNotIn('label',run('TPS54202'))
        top['parts']['U1']['5']='WRONG'
        self.assertNotIn('label',run('TPS54331'))
