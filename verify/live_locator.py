"""Ephemeral loopback view. Only look up identifiers already in a live capture."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import secrets
import tempfile
import threading
import time
import current_board as cb
import current_sheet

ROOT=Path(__file__).resolve().parent
MESSAGES={**current_sheet.MESSAGES,'NOT_PCB':'请先在嘉立创点击对应 PCB 画布，再重试。',
          'NOT_SHEET':'请先在嘉立创点击原理图画布，再重试。',
          'WRONG_TARGET':'工程、文档或标签页不一致，请回到原窗口或重新采集。',
          'STALE':'目标已移动、更名或属性变化，请重新读取。',
          'ZOOM_FAILED':'编辑器未确认缩放。','CHECK_AFTER':'缩放后焦点已变化，请核对画布。'}


def target(board,page,kind,key):
    cb.require(isinstance(key,str) and key and kind in ('component','pad','sheet'),'定位对象无效')
    goal=dict(project=board['project']['uuid'],pcb=board['pcb']['uuid'],tab=board['tabId'],
              sheet=kind=='sheet',ref=key)
    if kind=='sheet':
        cb.require(page and page['projectId']==goal['project'] and page['pcbId']==goal['pcb'],'当前报告没有匹配原图')
        rows=[p for p in page['parts'] if p['ref']==key]
        cb.require(len(rows)==1,'原图位号不存在或不唯一')
        a=rows[0]
        goal.update(page=page['pageId'],schematic=page['schematicId'],tab=page['tabId'],
                    x=a['x'],y=a['y'],value=a.get('v'),model=a.get('m'),nets=a['n'])
    else:
        if kind=='pad':
            pads=[p for p in board['pads'] if p['id']==key]
            cb.require(len(pads)==1,'焊盘不存在或不唯一')
            a=pads[0]
            goal.update(ref=board['owners'].get(key),pad=key,x=a['x'],y=a['y'],number=a.get('padNumber'),
                        shape=a['pad'],hole=a.get('hole'),net=a['net'],layer=a['layer'])
        if goal['ref']:
            matches=[c for c in board['components'] if c['designator']==goal['ref']]
            cb.require(len(matches)==1,'器件位号不存在或不唯一')
            c=matches[0]
            goal.update(component=c['id'])
            if kind=='component':
                goal.update(x=c['x'],y=c['y'],layer=c['layer'],rotation=c['rotation'])
    cb.require(goal['tab'] and all(type(goal[k]) in (int,float) and math.isfinite(goal[k])
                                  for k in ('x','y')),'未能核实标签页或坐标')
    return goal


def script(goal,inspect=False):
    name='sch_js/component_view.js' if goal['sheet'] else 'pcb_js/current_pcb.js'
    src=(ROOT/name).read_text(encoding='utf8')
    marker='const start=await context();' if goal['sheet'] else 'const start = await focus();'
    cb.require(src.count(marker)==1,'定位脚本版本不匹配')
    encoded=json.dumps(dict(goal,inspect=inspect),ensure_ascii=True,allow_nan=False)
    return src.split(marker)[0]+(ROOT/'locate_live.js').read_text(encoding='utf8').replace('/*TARGET*/',encoded,1)


def locate(cli,sid,goal,inspect=False):
    cb.require(sid,'请重新选择窗口')
    cb.choose(cb.visible(cli),sid)
    with tempfile.TemporaryDirectory(prefix='voltreach-locate-') as td:
        file=Path(td)/'focus.js'
        file.write_text(script(goal,inspect),encoding='utf8')
        result=cb.query(cli,['invoke','--session',sid,'--code-file',str(file),'--timeout','45000'])
    cb.require(isinstance(result,dict) and result.get('ok') is True and
               result.get('state')==('CHECKED' if inspect else 'ZOOM_ACCEPTED'),
               MESSAGES.get(result.get('reason') if isinstance(result,dict) else None,'定位未确认，请检查原窗口。'))
    return result['state']


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def reply(self,status,raw=b'',mime='text/plain'):
        self.send_response(status)
        for k,v in [('Content-Type',mime+'; charset=utf-8'),('Cache-Control','no-store'),
                    ('Content-Length',str(len(raw))),('Referrer-Policy','no-referrer'),
                    ('X-Frame-Options','DENY'),('X-Content-Type-Options','nosniff'),
                    ('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")]:
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(raw)

    def valid(self):
        s=self.server
        return self.headers.get('Host')==s.host and self.path==s.route and s.active()

    def do_GET(self):
        if not self.valid():return self.reply(404)
        self.reply(200,self.server.content,'text/html')

    def do_POST(self):
        s=self.server
        if (not self.valid() or self.headers.get('Origin')!='http://'+s.host or
            self.headers.get('X-VoltReach')!='locate' or self.headers.get('Content-Type')!='application/json'
            or 'Transfer-Encoding' in self.headers):
            self.reply(403)
            # Windows can reset a connection closed with an unread POST body.
            # Drain only a bounded fixed length, without parsing or dispatching.
            size=self.headers.get('Content-Length','')
            if ('Transfer-Encoding' not in self.headers and size.isascii() and
                    size.isdigit() and len(size)<=4 and 0<int(size)<=1024):
                self.connection.settimeout(.25)
                try:self.rfile.read(int(size))
                except OSError:pass
            return
        try:
            n=int(self.headers['Content-Length'])
            if not 0<n<=1024:return self.reply(400)
            args=json.loads(self.rfile.read(n))
            if not isinstance(args,dict) or set(args)!={'kind','key'}:return self.reply(400)
            goal=target(s.board,s.page,args['kind'],args['key'])
        except (ValueError,TypeError,KeyError):return self.reply(400)
        if not s.lock.acquire(blocking=False):return self.reply(409)
        try:
            if not s.active():return self.reply(410)
            locate(s.cli,s.sid,goal)
            self.reply(200,'嘉立创已确认缩放，请查看对应画布。'.encode())
        except ValueError as exc:
            self.reply(422,str(exc).encode())
        except Exception:
            self.reply(503,'定位未确认，请检查客户端连接。'.encode())
        finally:s.lock.release()


class LiveView(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,reader,report):
        cb.require(reader.cli and reader.sid and reader.board and reader.board.get('liveRead') is True,
                   '仅本轮连接的实时采集可用')
        self.cli,self.sid=reader.cli,reader.sid
        self.board,self.page=reader.board,reader.sheet
        src=report.read_text(encoding='utf8')
        marker='/*LIVE_CONTROLS*/'
        cb.require(src.count(marker)==1,'报告版本不支持实时定位')
        self.content=src.replace(marker,(ROOT/'live_controls.js').read_text(encoding='utf8')).encode()
        self.lock=threading.Lock()
        self.stop=threading.Event()
        self.deadline=time.monotonic()+1800
        self.route='/'+secrets.token_urlsafe(32)
        super().__init__(('127.0.0.1',0),Handler)
        self.host='127.0.0.1:'+str(self.server_port)
        self.url='http://'+self.host+self.route
        threading.Thread(target=self.serve_forever,args=(.1,),daemon=True).start()
        self.timer=threading.Timer(1800,self.end)
        self.timer.daemon=True
        self.timer.start()

    def active(self):
        return not self.stop.is_set() and time.monotonic()<self.deadline

    def end(self):
        if not self.stop.is_set():
            self.stop.set()
            self.timer.cancel()
            self.shutdown()
            self.server_close()
