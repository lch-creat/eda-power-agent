"""Read-only desktop workflow. A session change invalidates all captures."""
from pathlib import Path
import json
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import current_board as cb
import current_sheet
import dual_capture
from chip_profiles import identity
from topology import index_board

ROOT=Path(__file__).resolve().parents[1]


def connect(exe=None):
    exe=exe or os.environ.get('LCEDA_PRO_EXE') or shutil.which('lceda-pro')
    cb.require(exe,'未找到嘉立创专业版，请选择 lceda-pro.exe。')
    cli=cb.EdaCli(exe,work_dir=str(cb.SCRIPT.parent))
    doctor=cb.query(cli,['doctor'])
    cb.require(doctor.get('connected') is True and doctor.get('versionMatch') is True,
               '请先打开嘉立创专业版，确认命令行连接和版本一致。')
    return cli,cb.visible(cli)


def run_tool(script,*args):
    env=dict(os.environ,PYTHONUTF8='1')
    p=subprocess.run([sys.executable,'-B',str(ROOT/script),*map(str,args)],cwd=ROOT,env=env,
        capture_output=True,encoding='utf8',errors='replace',timeout=180,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    cb.require(p.returncode==0,p.stderr.strip()[-500:] or '生成中止，请检查输入。')


def new_folder(root):
    root.mkdir(parents=True,exist_ok=True)
    return Path(tempfile.mkdtemp(prefix='read-',dir=root))


def demo(root):
    out=new_folder(root)/'demo'
    run_tool('demo/run.py','--out',out)
    return out/'index.html'


class Reader:
    def __init__(self,root):
        self.root=Path(root)
        self.bind(None,None)

    def bind(self,cli,sid):
        self.cli,self.sid=cli,sid
        self.sheet=self.capture=self.board=self.parts=None
        self.conditions=None
        self.custom={}

    def check(self):
        cb.require(self.cli and self.sid,'请先连接并选择一个可见窗口。')
        cb.choose(cb.visible(self.cli),self.sid)

    def read_sheet(self):
        self.bind(self.cli,self.sid)
        self.check()
        page,raw=current_sheet.capture(self.cli,self.sid,component_view=True)
        self.check()
        self.sheet=page
        return len(page['parts'])

    def read_board(self,only=False):
        self.capture=self.board=self.parts=None
        self.conditions=None
        self.custom={}
        if only:self.sheet=None
        self.check()
        board,frames,_=dual_capture.read(self.cli,self.sid)
        self.check()
        return self.attach(board,frames,self.sheet)

    def replay(self,path):
        self.bind(None,None)
        folder=Path(path)
        files=[(folder/n).read_bytes() for n in ('first.json','second.json')]
        page=folder/'sheet.json'
        return self.attach(json.loads(files[0]),files,json.loads(page.read_bytes()) if page.exists() else None)

    def attach(self,board,frames,page):
        cb.require(len(frames)==2 and frames[0]==frames[1] and json.loads(frames[0])==board,
                   '两次采集不一致，请保持画布不变再读。')
        parts=index_board(board,page)
        nets=sorted({v for p in parts.values() for v in p.values() if v})
        cb.require(nets,'未找到有网络的器件焊盘。')
        folder=new_folder(self.root)
        for name,raw in zip(('first.json','second.json'),frames):
            (folder/name).write_bytes(raw)
        if page:
            (folder/'sheet.json').write_text(json.dumps(page,ensure_ascii=False,allow_nan=False),encoding='utf8')
        (folder/'ports.json').write_text(json.dumps(dual_capture.ports(board),ensure_ascii=False,indent=2),encoding='utf8')
        self.sheet,self.capture,self.board,self.parts=page,folder,board,parts
        self.custom={}
        self.conditions=None
        self.sha=hashlib.sha256(frames[0]).hexdigest()
        return nets

    def load_settings(self,ground,path):
        from topology import describe
        cb.require(self.capture and ground,'先读取板子并选择参考地。')
        raw=Path(path).read_bytes()
        cb.require(len(raw)<1024*1024,'只接受小于 1 MB 的配置文件。')
        cfg=json.loads(raw)
        cb.require(isinstance(cfg,dict),'配置应为 JSON 对象。')
        if 'chips' in cfg:
            describe(self.board,ground,self.sheet,cfg)
            self.custom=cfg['chips']
            return '已核对本板位号和引脚。请确认自填参考电压与手册条件。'
        return self.set_conditions(ground,cfg)

    def set_conditions(self,ground,cfg):
        cb.require(self.capture and ground,'请先读取 PCB 并选择地网络。')
        cb.require(cfg.get('ground')==ground and cfg.get('snapshot_sha256')==self.sha,
                   '工况文件与当前快照或地网络不符，不使用旧参数。')
        try:
            from dual_dc import validate
        except ImportError as exc:
            raise ValueError('双路试算另需 NumPy 和 SciPy。可不加载工况，直接生成基础报告。') from exc
        validate(self.board,cfg)
        self.conditions=cfg
        return '已载入双路试算 · '+' / '.join(f"{r['net']}  {r['source_v']} V  {r['amps']} A" for r in cfg['rails'])

    def generate(self,ground,profile=None):
        cb.require(self.capture is not None,'请先读取 PCB。')
        cb.require(ground in {v for p in self.parts.values() for v in p.values() if v},'请选择参考地网络。')
        args=['--capture',self.capture,'--ground',ground,'--title','嘉立创 · 本地只读快照']
        if self.sheet:
            args+=['--sheet',self.capture/'sheet.json']
        for name in ('first.json','second.json'):
            cb.require(hashlib.sha256((self.capture/name).read_bytes()).hexdigest()==self.sha,
                       '已存快照发生变化，请重新读取。')
        if self.sheet:
            cb.require(json.loads((self.capture/'sheet.json').read_bytes())==self.sheet,'已存原理图变化，请重新读取。')
        batch=new_folder(self.capture)
        if self.conditions:
            path=batch/'conditions.json'
            path.write_text(json.dumps(self.conditions,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
            args+=['--conditions',path]
        if profile:
            cfg=batch/'profile.json'
            cfg.write_text(json.dumps(profile,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
            args+=['--profile',cfg]
        out=batch/'report'
        run_tool('verify/workbench.py',*args,'--out',out)
        return out/'index.html'

    def profile(self,ground,chips):
        cb.require(self.board and self.sheet,'请先读取同版原理图和 PCB。')
        return dict(board=identity(self.board),ground=ground,chips=chips)
