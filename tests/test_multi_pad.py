import unittest
from test_supply_map import fixture
from workbench import data_for
from topology import index_board


class Multi(unittest.TestCase):
    def setUp(self):
        self.b,self.p,_=fixture()

    def duplicate(self,key,**kwargs):
        old=next(a for a in self.b['pads'] if a['id']==key)
        copy=dict(old,id='extra',x=old['x']+20)
        copy.update(kwargs)
        self.b['pads'].append(copy)
        self.b['owners']['extra']=self.b['owners'][key]

    def test_multi_pad(self):
        self.duplicate('U1.2')
        d=data_for(self.b,'GND',self.p)
        self.assertEqual(d['multi_pads'][0]['ids'],['U1.2','extra'])
        self.assertEqual(d['review']['stages'][0]['skipped_distances'][0]['tag'],'地回路')
        terms=d['loops'][0]['choices'][0]['terms']
        self.assertEqual(next(x for x in terms if x['role']=='芯片地')['ids'],['U1.2','extra'])

    def test_conflict(self):
        self.duplicate('U1.2',net='VIN')
        with self.assertRaises(ValueError):index_board(self.b)

    def test_same_position(self):
        self.duplicate('U1.2',x=410)
        with self.assertRaises(ValueError):index_board(self.b)

    def test_two_layers(self):
        self.duplicate('U1.2',x=410,layer=2)
        self.assertEqual(index_board(self.b)['U1']['2'],'GND')

    def test_missing_layer(self):
        self.duplicate('U1.2',layer=None)
        with self.assertRaises(ValueError):index_board(self.b)

    def test_empty(self):
        self.duplicate('U1.6')
        with self.assertRaises(ValueError):index_board(self.b)

    def test_unique_ids(self):
        self.duplicate('U1.2',id='U1.2')
        with self.assertRaises(ValueError):index_board(self.b)

    def test_no_profile(self):
        self.assertFalse(data_for(self.b,'GND')['loops'][0]['choices'])

    def test_boost(self):
        item=data_for(self.b,'GND',self.p)['loops'][0]['choices'][0]
        self.assertEqual(item['cap'],'C2')
        self.assertEqual({a['ref'] for a in item['terms']},{'U1','D1','C2'})

    def test_catch(self):
        from loop_candidates import loops
        graph=data_for(self.b,'GND',self.p)
        graph['stages'][0].update(kind='Buck',diode=None)
        self.assertFalse(loops(self.b,graph)[0]['diodes'])
        graph['parts']['D1']['2']='GND'
        self.assertEqual(loops(self.b,graph)[0]['diodes'],['D1'])
        self.assertEqual(loops(self.b,graph)[0]['choices'][0]['cap'],'C1')
