"""Run with python -B tests/desktop_smoke.py on a desktop with Tcl/Tk."""
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from unittest.mock import patch
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'verify'))
sys.path.insert(0,str(ROOT/'demo'))
from boost import model
from desktop_ui import Desktop,Profile
from desktop_read import Reader
import json


def main():
    with tempfile.TemporaryDirectory() as td,patch('desktop_ui.webbrowser.open',return_value=True) as opened:
        w=tk.Tk()
        w.withdraw()
        d=Desktop(w,Path(td))
        def wait():
            start=time.monotonic()
            while d.busy and time.monotonic()-start<60:
                w.update()
                time.sleep(.02)
            assert not d.busy and d.last and d.last.is_file(),d.status.cget('text')
        try:
            d.demo()
            wait()
            assert opened.call_count==1
            d.connected((object(),[dict(sessionId='a'),dict(sessionId='b')]))
            assert d.reader.sid is None
            d.session.current(1)
            d.pick()
            assert d.reader.sid=='b'
            b,p=model()
            p['parts'][0]['m']='TEACHING-IC'
            raw=json.dumps(b).encode()
            d.loaded(d.reader.attach(b,[raw,raw],p))
            assert d.ground.get()=='GND'
            editor=Profile(d,{'U1':'TEACHING-IC'},'GND')
            f=editor.fields
            f['kind'].set('Boost')
            for k,i in [('vin',4),('gnd',1),('sw',0),('fb',2)]:f[k].current(i)
            f['vref'].insert(0,'0.75')
            f['source'].insert(0,'Teaching example, page 2')
            with patch('desktop_ui.messagebox.showerror') as error:
                editor.apply()
                error.assert_not_called()
            assert 'U1' in d.reader.custom
            d.generate()
            wait()
            assert opened.call_count==2
            data=json.loads((d.last.parent/'review.json').read_bytes())
            assert data['stages'][0]['label']['volts']==8.25
            assert not d.live.get() and not d.bridge
            d.live.set(True)
            d.reader.cli=d.reader.sid=None
            d.linked_report(d.last)
            assert not d.bridge
            d.reader.cli,d.reader.sid=object(),'mock'
            d.reader.board['liveRead']=True
            d.linked_report(d.last)
            assert d.bridge and d.bridge.active()
            assert opened.call_args.args[0]==d.bridge.url
            previous=d.bridge
            d.link_toggle.invoke()
            assert not d.bridge and not previous.active()
            d.reader.cli=d.reader.sid=None
            d.clear()
            assert not d.reader.custom and not d.ground.get()
            from test_supply_map import fixture
            board,page,_=fixture('TEACHING')
            raw=json.dumps(board).encode()
            d.loaded(d.reader.attach(board,[raw,raw],page))
            editor=Profile(d,{'U9':'TEACHING'},'GND')
            f=editor.fields
            f['kind'].set('LDO')
            editor.mode()
            assert str(f['fb'].cget('state'))=='disabled'
            for k,i in [('vin',0),('gnd',1),('sw',4)]:f[k].current(i)
            f['source'].insert(0,'Example p.1')
            with patch('desktop_ui.messagebox.showerror') as error:
                editor.apply()
                error.assert_not_called()
            assert d.reader.custom['U9']['out']=='5'
            editor=Profile(d,{'U9':'TEACHING'},'GND')
            assert editor.fields['sw'].current()==4
            editor.w.destroy()
            d.generate()
            wait()
            graph=json.loads((d.last.parent/'topology.json').read_bytes())['supply']
            assert graph['nodes'][1]['kind']=='LDO'
            from condition_ui import Editor
            from test_condition_form import board_fixture
            d.reader=board_fixture(Path(td))
            d.loaded(['GND','VIN','OUT'])
            ui=Editor(d)
            for i,net in enumerate(['OUT','VIN']):
                f=ui.fields[i]
                f['net'].set(net)
                ui.change(i)
                if i:
                    for k,code in [('positive','L1.1'),('out','h0'),('reference','C1.2')]:
                        f[k].current(ui.options[i][k].index(code))
                f['source_v'].insert(0,'5')
                f['amps'].insert(0,'0.5')
            for k,v in zip(['scale','rho','length_mm','plating_um','copper_um'],['1','1.8e-8','1.5','20','35']):
                ui.material[k].insert(0,v)
            ui.toggle('h3')
            ui.toggle('h2')
            raw=ui.read()
            assert raw['lugs']==['h3','h2']
            assert raw['rails'][0]['positive']=='D1.2'
            ui.w.destroy()
            d.reader.conditions=raw
            ui=Editor(d)
            assert ui.read()==raw
            ui.disable()
            assert d.reader.conditions is None
            print('Desktop smoke OK')
        finally:w.destroy()


if __name__=='__main__':main()
