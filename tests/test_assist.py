import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
import assist
import assist_report


class Assistant(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.out=self.base/'result'

    def invoke(self,text,*args):
        return assist.main([text,'--out',str(self.out),*map(str,args)])

    def test_prompt(self):
        for text,task in zip(('设计一个12V转5V输出2A','检查当前工程','增加500mA的模块','检查PCB电源布局和布线','在工程副本上帮我优化这些问题'),('design','review','expand','layout','copy')):
            self.assertEqual(assist.classify(text),task)

    def test_increment(self):
        self.assertEqual(assist.increment('再加500mA'),.5)
        self.assertEqual(assist.increment('增加 0.5 A'),.5)
        for value in ('-3A','0A','1A到2A','500','3.5Ah','0.01A 1A'):
            with self.assertRaises(ValueError):
                assist.increment(value)

    def test_copy_needs_confirmation(self):
        with patch('copy_center.inspect_project') as start:
            self.assertEqual(self.invoke('副本修改'),0)
            start.assert_not_called()
        self.assertEqual(assist.read(self.out/'answer.json')['status'],'CONFIRMATION_REQUIRED')

    def test_negative_request(self):
        self.assertEqual(self.invoke('只读，暂不修改副本','--apply-copy'),2)
        self.assertFalse(self.out.exists())

    def test_no_write(self):
        self.assertEqual(self.invoke('检查当前工程','--apply-copy'),2)
        self.assertFalse(self.out.exists())

    def test_overlap(self):
        self.assertEqual(self.invoke('副本修改','--project',self.base/'p.eprj3'),2)
        self.assertFalse(self.out.exists())

    def test_design(self):
        self.assertEqual(self.invoke('帮我设计一个12V转5V、输出2A的降压电源，并画出原理图和PCB。'),0)
        plan=assist.read(self.out/'schematic/plan.json')
        texts=str(plan['texts'])
        self.assertIn('J2 负载 A 2 A',texts)
        self.assertIn('J3 同网备用',texts)
        self.assertNotIn('双负载',texts)
        self.assertEqual(assist.read(self.out/'spec.json')['request']['loads'],[{'id':'A','current_a':2}])
        self.assertNotIn('双负载',assist.read(self.out/'pcb/pcb_plan.json')['meta']['title'])

    def test_overcurrent(self):
        self.assertEqual(self.invoke('12V转5V输出4A'),3)
        self.assertFalse((self.out/'pcb').exists())

    def test_uncertain_design(self):
        self.assertEqual(self.invoke('设计一个 9-16 V 转 5V 电源'),0)
        self.assertEqual(assist.read(self.out/'answer.json')['status'],'NEEDS_INPUT')

    def test_escape(self):
        html=assist_report.page(dict(task='review',status='REVIEW_ONLY',stages=['<script>']))
        self.assertNotIn('<script>',html)

    def test_dual(self):
        try:
            import dual_dc
        except ImportError:
            self.skipTest('optional SciPy')
        rails=[dict(net='A',source_v=5,amps=1,max_a=1.4),dict(net='B',source_v=3,amps=1)]
        model=dict(spec=dict(rails=rails,lugs=['L','R']),forward=[[0,20],[0,10]],
                   meshes=[dict(matrix=[[10 if i==j else 2 for i in range(4)] for j in range(4)])])
        result=assist.expansion(model,.5,None)
        a,b=result['results']
        self.assertEqual(len(a['cases']),4)
        self.assertEqual(a['cases'][0]['status'],'LIMIT_EXCEEDED')
        self.assertEqual(b['cases'][0]['status'],'UNDETERMINED')
        self.assertAlmostEqual(a['cases'][0]['after_v'][1],2.977)
        self.assertEqual(rails[0]['amps'],1)
        self.assertEqual(len(assist.expansion(model,.5,'B')['results']),1)
        with self.assertRaises(ValueError):
            assist.expansion(model,.5,'C')
