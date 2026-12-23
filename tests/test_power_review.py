import sys
import math
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'verify'))
from power_review import value,compare,review
from review_spacing import closest,spacing


class Review(unittest.TestCase):
    def setUp(self):
        self.parts={'IC1':{'1':'S','2':'0','3':'F','5':'A'},
                    'R8':{'1':'F','2':'mid'},'R9':{'1':'mid','2':'B'},
                    'R10':{'1':'F','2':'0'},'C3':{'1':'A','2':'0'}}
        self.stage=dict(chip='IC1',kind='Boost',source='A',output='B',switch='S',cin=['C3'])
        self.top=dict(parts=self.parts,stages=[self.stage],ground='0')
        self.items=[dict(ref='IC1',m='MT3608')]+[dict(ref=r,m='0603WAF1502T5E',v=v)
                     for r,v in [('R8','1K5'),('R9','8.5kΩ'),('R10','2K')]]
        self.board={'pads':[], 'owners':{}}
        for r,pins in self.parts.items():
            for k,n in pins.items():
                pid=r+'.'+k
                self.board['owners'][pid]=r
                self.board['pads'].append(dict(id=pid,padNumber=k,net=n,x=0,y=len(self.board['pads'])*10))

    def run_stage(self):
        return review(self.board,self.top,dict(parts=self.items))['stages'][0]

    def test_units(self):
        for raw,v in [('1MΩ',1e6),('1mΩ',.001),('4R7',4.7),('4K7',4700),('0',0)]:
            self.assertAlmostEqual(value('R',raw),v)
        self.assertAlmostEqual(value('C','0.1μF'),value('C','100nF'))
        self.assertAlmostEqual(value('L','22µH'),22e-6)
        for raw in ('1uF','NaN','5k 1%','1,000','-3','1k2k',True,None):
            self.assertIsNone(value('R',raw))

    def test_unknown(self):
        self.assertEqual(compare('R8',dict(m='0603WAF1502T5E-X',v='15K'))['state'],'unknown')
        self.assertEqual(compare('C8',dict(m='0603WAF1502T5E',v='15nF'))['state'],'unknown')
        self.assertEqual(compare('R8',dict(m='0603WAF1502T5E',v='15000'))['state'],'match')

    def test_feedforward(self):
        self.parts['C9']={'1':'F','2':'B'}
        self.items.append(dict(ref='C9',m='',v='100pF'))
        for k,n in self.parts['C9'].items():
            pid='C9.'+k
            self.board['owners'][pid]='C9'
            self.board['pads'].append(dict(id=pid,padNumber=k,net=n,x=100,y=int(k)*10))
        s=self.run_stage()
        self.assertEqual(s['feedforward'],['C9'])
        self.assertAlmostEqual(s['label']['volts'],3.6)
        self.items[-1]['v']='?'
        self.assertNotIn('upper',self.run_stage())
        self.items[-1]['v']='100pF'
        self.parts['C9']['2']='S'
        self.board['pads'][-1]['net']='S'
        self.assertNotIn('upper',self.run_stage())

    def test_series(self):
        s=self.run_stage()
        self.assertEqual(s['upper'],['R8','R9'])
        self.assertEqual(s['lower'],['R10'])
        self.assertAlmostEqual(s['label']['volts'],3.6)
        self.assertAlmostEqual(s['catalog']['volts'],1.8)
        self.assertTrue(s['changed'])
        self.assertEqual(len(s['distances']),4)
        self.assertAlmostEqual(s['distances'][0]['mm'],7*.254)

    def test_ratio(self):
        self.items[-1]['v']='5k'
        self.assertFalse(self.run_stage()['changed'])

    def test_independent_estimates(self):
        self.items[1]['m']='?'
        self.assertIsNone(self.run_stage()['catalog'])
        self.assertIsNotNone(self.run_stage()['label'])
        self.items[-1]['v']='0'
        self.assertIsNone(self.run_stage()['label'])

    def test_extra_terminal(self):
        for n in ['F','mid']:
            self.parts['J']={'1':n}
            self.assertNotIn('label',self.run_stage())

    def test_unowned(self):
        self.board['pads'].append(dict(id='free',net='F'))
        self.assertNotIn('label',self.run_stage())

    def test_wrong_chip(self):
        self.items[0]['m']='MT3608-unknown'
        self.assertNotIn('label',self.run_stage())

    def test_bad_switch(self):
        self.parts['IC1']['1']='B'
        self.assertNotIn('label',self.run_stage())

    def test_both_arms_same(self):
        self.parts['R10']['2']='B'
        self.assertNotIn('label',self.run_stage())

    def test_boot(self):
        self.items[0]['m']='TPS5430DDAR'
        self.parts['IC1']={'1':'BOOT','4':'F','8':'S','6':'0','7':'A'}
        self.stage['kind']='Buck'
        for k,n in self.parts['IC1'].items():
            pid='IC1.'+k
            self.board['owners'][pid]='IC1'
            self.board['pads'].append(dict(id=pid,padNumber=k,net=n,x=0,y=1))
        self.parts['C3']={'1':'BOOT','2':'S'}
        self.items.append(dict(ref='C3',m='0603B104K500NT',v='10nF'))
        s=self.run_stage()
        self.assertTrue(s['boot_check']['label_si']['matches'])
        self.assertFalse(s['boot_check']['catalog_si']['matches'])
        self.parts['C3']['2']='0'
        self.assertIsNone(self.run_stage()['boot_check']['catalog_si']['matches'])

    def test_no_sheet(self):
        self.assertNotIn('source',review(self.board,self.top,None)['stages'][0])


class Spacing(unittest.TestCase):
    def test_closest(self):
        for a,b,c,d,want in [((0,0),(5,5),(5,0),(0,5),0),((0,0),(0,0),(3,4),(3,4),5),
                             ((0,0),(8,0),(3,0),(12,0),0),((0,0),(8,0),(3,1),(12,1),1)]:
            self.assertAlmostEqual(math.dist(*closest(a,b,c,d)),want)

    def test_width(self):
        board=dict(lines=[dict(net=n,layer=1,id=n,width=4,x1=0,y1=y,x2=40,y2=y) for n,y in [('F',0),('S',10)]])
        s=spacing(board,'F','S')
        self.assertAlmostEqual(s['mil'],6)
        self.assertAlmostEqual(math.dist(s['p'],s['q']),6)
        board['lines'][0]['layer']=2
        self.assertIn('reason',spacing(board,'F','S'))

    def test_fill(self):
        board=dict(lines=[],regions=[dict(net=n,layer=1,rings=[[(x,0),(x+1,0),(x+1,1),(x,1)]])
                                      for n,x in [('S',0),('F',4),('F',9)]])
        self.assertAlmostEqual(spacing(board,'F','S')['mm'],.0254*3)
        self.assertIn('reason',spacing(board,'F','X'))
