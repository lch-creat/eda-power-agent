import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
import assist
import native_sheet
from buck_circuit import compile_circuit
from buck_select import screen
from fixed_ldo import resolve,screen_linear
from library_draft import check_pcb,placements

PROFILE=ROOT/'design/examples/tps54308_profile.json'


class Parametric(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.card=json.loads(PROFILE.read_bytes())[0]

    def cli(self,model,request,code=0,profile=None,args=()):
        folder=self.base/str(len(list(self.base.iterdir())))
        argv=[request,'--out',str(folder),'--model',model,*args]
        if profile:
            path=self.base/'card.json'
            path.write_text(json.dumps([profile]),encoding='utf8')
            argv.extend(['--profile',str(path)])
        with contextlib.redirect_stderr(io.StringIO()) as err,contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(assist.main(argv),code,err.getvalue())
        if code:
            self.assertFalse((folder/'VoltReach.zip').exists())
        return folder

    def test_buck_variants(self):
        for m,v,extra in [('TPS54302',12,set()),('TPS54202',12,set()),('TPS54331',24,{'C5','D1','R3','C4'}),
                          ('TPS54360',36,{'R4','D1','R3','C4'})]:
            b=compile_circuit(screen(v,v,3.3,1,m))
            self.assertEqual({p['ref'] for p in b['parts']},{'U1','J1','J2','C1','C2','C3','L1','R1','R2'}|extra)
            self.assertEqual(len(set(placements(b)[1].values())),len(b['parts']))
            if extra:
                self.assertIn('D1.1',b['nets']['SW'])
                self.assertIn('D1.2',b['nets']['GND'])

    def test_specs_drive_values(self):
        def part(v,i):
            b=compile_circuit(screen(12,12,v,i,'TPS54202'))
            return {p['ref']:p['value'] for p in b['parts']}
        self.assertNotEqual(part(5,1)['R1'],part(3.3,1)['R1'])
        self.assertNotEqual(part(5,1)['L1'],part(5,2)['L1'])

    def test_unlisted_remap_and_reverse_read(self):
        c=self.card
        del c['device']
        c.update(model='SYNTHETIC1',doc='Synthetic test only',aliases=[])
        c['pins'].update(fb='2',sw='4')
        folder=self.cli(c['model'],'12V转3.3V输出1A',profile=c)
        data=json.loads((folder/'circuit.json').read_bytes())
        read=json.loads((folder/'readback.json').read_bytes())
        self.assertIn('U1.2',read['nets']['FB'])
        self.assertIn('U1.4',read['nets']['SW'])
        self.assertFalse(read['eda_reopened'])
        page=next(folder.rglob('*.esch2'))
        lines=page.read_text(encoding='utf8').splitlines()
        for i in range(len(lines)-1,0,-1):
            h,v=map(json.loads,lines[i][:-1].split('||',1))
            if h['type']=='LINE' and v.get('lineGroup'):
                v['endX']+=1
                lines[i]=json.dumps(h)+'||'+json.dumps(v)+'|'
                break
        page.write_text('\n'.join(lines),encoding='utf8')
        with self.assertRaises(ValueError):native_sheet.inspect(page,data)

    def test_fixed_ldo(self):
        f=self.cli('TLV75533PDBVR','5V转3.3V输出300mA')
        b=json.loads((f/'circuit.json').read_bytes())
        self.assertEqual(set(b['nets']),{'VIN','VOUT','GND'})
        self.assertEqual(b['nc'],['U1.4'])
        self.assertIn('U1.3',b['nets']['VIN'])
        self.assertEqual(len(b['parts']),5)
        self.assertAlmostEqual(screen_linear(5,5,3.3,.3,resolve('TLV75533P',None))['rows'][0]['calc']['loss_w'],.51)

    def test_reject(self):
        for q in ['3.4V转3.3V输出300mA','5V转3V输出300mA','5V转3.3V输出600mA','12V转3.3V输出100mA']:
            self.cli('TLV75533P',q,3)
        self.cli('TPS54202','12V转5V输出3A',3)
        self.cli('UNKNOWN','12V转5V输出1A',2)
        self.cli('TPS54308','选型 12V转5V输出1A',2,self.card,['--bind-library'])

    def test_bad_profiles(self):
        for change in [dict(family='boost'),dict(enable='vin'),dict(names={'fb':'SW'}),
                       dict(pins=dict(self.card['pins'],fb='2')),dict(pages=dict(self.card['pages'],boot_nf=True)),
                       dict(device=dict(self.card['device'],name='OTHER')),dict(aliases=['TPS54202'])]:
            self.cli('TPS54308','12V转5V输出1A',2,dict(self.card,**change))

    def test_external_card(self):
        f=self.cli('TPS54308DDCR','9-16V转5V输出2A',profile=self.card)
        self.assertEqual(json.loads((f/'answer.json').read_bytes())['status'],'CIRCUIT_DRAFT')

    def test_pad_mapping(self):
        b=compile_circuit(screen(12,12,3.3,1,'TPS54202'))
        _,slots=placements(b)
        pcb=dict(ok=True,thermal_vias=0,parts=[dict(ref=k,id=k+'_',x=x,y=y) for k,(x,y) in slots.items()],
                 pads=[dict(id=c['ref']+'_'+n,number=n,net=p['net'] or '') for c in b['parts'] for n,p in c['pins'].items()])
        self.assertEqual(check_pcb(b,pcb,slots)['pads'],22)
        pcb['pads'][0]['net']='WRONG'
        with self.assertRaises((ValueError,RuntimeError)):check_pcb(b,pcb,slots)
