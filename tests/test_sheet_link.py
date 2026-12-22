import base64
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / 'verify'))
import current_sheet
import sheet_link as link


class SheetTests(unittest.TestCase):
    def setUp(self):
        self.board = json.loads((ROOT/'tests/fixtures/v05_case_b_snapshot.json').read_bytes())
        self.sheet = dict(schema='voltreach.sheet.1', ok=True, projectId=self.board['project']['uuid'],
                          pcbId=self.board['pcb']['uuid'], pageId='page', tabId='active',
                          schematicId='schematic', region=dict(minX=0,minY=0,maxX=20,maxY=20),
                          png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a5WQAAAAASUVORK5CYII=',
                          parts=[dict(ref='J'+str(i),primitiveId='c'+str(i),x=i,y=3,
                                      pins=[dict(num='1',net='GND',x=i,y=2),
                                            dict(num='2',net='VIN',x=i,y=4)]) for i in (1,2,3)])

    def raw(self):
        return json.dumps(self.board).encode()

    def test_binding(self):
        d=link.bind(self.sheet,self.board)
        self.assertEqual(d['parts'][0]['pins'][0]['padId'],self.board['pads'][0]['id'])
        self.assertNotIn('tabId',d)
        self.assertIn('mountCrossProbe',link.export(self.sheet,self.raw()))

    def test_other_identity(self):
        for k in ['projectId','pcbId']:
            with self.subTest(k=k),self.assertRaises(ValueError):
                link.bind(dict(self.sheet,**{k:'different'}),self.board)

    def test_mismatches(self):
        for update in [dict(num='2'),dict(num='3'),dict(net='VIN'),dict(x=-1),dict(x=True),dict(y=float('nan'))]:
            s=copy.deepcopy(self.sheet)
            s['parts'][0]['pins'][0].update(update)
            with self.subTest(update=update),self.assertRaises(ValueError):
                link.bind(s,self.board)

    def test_missing_pin(self):
        self.sheet['parts'][0]['pins'].pop()
        with self.assertRaises(ValueError):
            link.bind(self.sheet,self.board)

    def test_ambiguous_part(self):
        for k in ['ref','primitiveId']:
            s=copy.deepcopy(self.sheet)
            s['parts'][0][k]=s['parts'][1][k]
            with self.assertRaises(ValueError):
                link.bind(s,self.board)

    def test_missing_net_is_not_nc(self):
        self.sheet['parts'][0]['pins'][0]['net']=''
        del self.board['pads'][0]['net']
        with self.assertRaises(ValueError):
            link.bind(self.sheet,self.board)

    def test_image_rejected(self):
        with self.assertRaises(ValueError):
            link.validate_sheet(dict(self.sheet,png=base64.b64encode(b'<svg/>').decode()))

    def test_mixed_board_result(self):
        with self.assertRaisesRegex(ValueError,'另一份'):
            link.export(self.sheet,self.raw(),dict(input=dict(snapshot_sha256='a'*64)))

    def test_double_read(self):
        class Fake:
            def __init__(self,*values): self.values=iter(values)
            def run(self,args,timeout):
                assert args[:3]==['invoke','--session','a']
                return dict(ok=True,value=next(self.values))
        good=self.sheet
        self.assertEqual(current_sheet.capture(Fake(good,good),'a')[0],good)
        with self.assertRaises(ValueError):
            current_sheet.capture(Fake(good,dict(good,tabId='elsewhere')),'a')
        for reason in ['NOT_SHEET','MULTIPLE','NO_DOCUMENT','NOT_READY','FOCUS_CHANGED']:
            with self.assertRaises(ValueError):
                current_sheet.capture(Fake(dict(ok=False,reason=reason)),'a')

    def test_no_edit_commands(self):
        code=current_sheet.SCRIPT.read_text(encoding='utf8')
        import re
        allowed = {
            'dmt_SelectControl.getCurrentDocumentInfo', 'dmt_Project.getReadyState',
            'dmt_EditorControl.getDocumentReadyState', 'dmt_Project.getCurrentProjectInfo',
            'dmt_Schematic.getAllSchematicPagesInfo', 'dmt_Pcb.getAllPcbsInfo',
            'dmt_Schematic.getCurrentSchematicPageInfo', 'dmt_Schematic.getCurrentSchematicInfo',
            'sch_Document.waitForAllDocsConsistent', 'sch_Netlist.getNetlist',
            'sch_SourcePrimitiveComponent.get', 'sch_Document.renderRegion',
        }
        calls = re.findall(r'\beda\.(\w+\.\w+)\(', code)
        self.assertEqual(set(calls), allowed)
        self.assertEqual(len(calls), code.count('eda.'))
        self.assertNotIn('eda[', code)
