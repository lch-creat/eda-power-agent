"""Tk desktop entry. Read-only capture and a separate local-copy editor."""
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
import webbrowser

from desktop_read import Reader,connect,demo,ROOT
from power_review import CAT
from topology import describe


class Desktop:
    def __init__(self,w,root=None):
        self.w=w
        self.reader=Reader(root or ROOT/'out/desktop')
        self.exe=None
        self.sessions=[]
        self.jobs=queue.Queue()
        self.busy=False
        self.last=None
        self.bridge=None
        self.live=tk.BooleanVar(value=False)
        w.title('电之所至   |   嘉立创供电工作台')
        w.configure(bg='#edf3f5')
        w.minsize(650,570)
        w.option_add('*Font',('Microsoft YaHei UI',10))
        style=ttk.Style(w)
        style.theme_use('clam')
        style.configure('TButton',font=('Microsoft YaHei UI',10),padding=(11,5),background='#f5faf9',foreground='#123e49')
        style.configure('Go.TButton',background='#08766a',foreground='white')
        style.map('Go.TButton',background=[('active','#08594f'),('disabled','#98afad')])
        style.configure('TCombobox',padding=5)
        header=tk.Frame(w,bg='#103342',padx=22,pady=13)
        header.pack(fill='x')
        tk.Label(header,text='电之所至    /    VoltReach',font=('Microsoft YaHei UI',15,'bold'),fg='#83e8ce',bg='#103342').pack(side='left')
        tk.Label(header,text='只读画布   ·   本地报告',fg='white',bg='#103342').pack(side='right')
        self.box=tk.Frame(w,bg='white',padx=19,pady=9)
        self.box.pack(fill='both',expand=True,padx=16,pady=13)
        self.box.columnconfigure(0,weight=1)
        self.box.columnconfigure(1,weight=1)
        self.row=0
        self.controls=[]
        self.label('1   连接已打开的嘉立创专业版',True)
        self.session=self.combo('选择可见窗口')
        self.session.bind('<<ComboboxSelected>>',self.pick)
        self.actions(('连接 / 刷新窗口',self.connect),('选择客户端程序',self.browse))
        self.label('2   先点嘉立创里的画布，再回到这里读取',True)
        self.sheet_status=self.label('可跳过原理图。仅有 PCB 时提供网络与焊盘定位。')
        self.actions(('读取原理图',self.read_sheet),('读取 PCB',self.read_pcb))
        self.actions(('清除当前选择',self.clear),('打开已存快照',self.replay))
        line=self.label('3   确认参考地，生成工作台',True)
        self.link_toggle=tk.Checkbutton(line,text='允许报告定位当前画布',variable=self.live,
                                        command=self.toggle_link,bg='white',fg='#06675d')
        self.link_toggle.place(relx=1,rely=.5,anchor='e')
        self.controls.append(self.link_toggle)
        self.ground=self.combo('参考地')
        self.ground.bind('<<ComboboxSelected>>',self.ground_change)
        self.actions(('补充芯片参数',self.profile),('设置双路工况',self.conditions),('载入配置文件',self.load))
        self.actions(('生成并打开工作台',self.generate),('打开报告目录',self.directory),primary=0)
        self.status=self.label('先打开目标工程并点击连接，或直接体验三个离线案例。')
        self.status.configure(fg='#086c61',wraplength=605,justify='left')
        self.actions(('体验三个离线案例',self.demo),('打开采集目录',self.open_capture),('副本修改与恢复',self.copies))
        self.w.protocol('WM_DELETE_WINDOW',self.close)
        self.w.after(90,self.poll)

    def label(self,text,title=False):
        a=tk.Label(self.box,text=text,bg='white',fg='#123e49' if title else '#506775',
                   font=('Microsoft YaHei UI',11 if title else 10,'bold' if title else 'normal'),anchor='w')
        a.grid(row=self.row,column=0,columnspan=2,sticky='ew',pady=(8 if title else 3,4))
        self.row+=1
        return a

    def combo(self,hint):
        c=ttk.Combobox(self.box,state='readonly',width=50)
        c.grid(row=self.row,column=0,columnspan=2,sticky='ew',pady=4)
        self.row+=1
        return c

    def actions(self,*items,primary=None):
        row=tk.Frame(self.box,bg='white')
        row.grid(row=self.row,column=0,columnspan=2,sticky='ew')
        for i,(label,command) in enumerate(items):
            row.columnconfigure(i,weight=1,uniform='button')
            b=ttk.Button(row,text=label,command=command,style='Go.TButton' if i==primary else 'TButton')
            b.grid(row=0,column=i,sticky='ew',padx=3,pady=4)
            self.controls.append(b)
        self.row+=1

    def say(self,text):
        self.status.configure(text=text)

    def wait(self,busy):
        self.busy=busy
        for b in self.controls:b.configure(state='disabled' if busy else 'normal')
        for c in (self.ground,self.session):c.configure(state='disabled' if busy else 'readonly')

    def job(self,note,work,done):
        if self.busy:return
        self.unlink()
        self.wait(True)
        self.say(note)
        def start():
            try:self.jobs.put((done,work(),None))
            except Exception as exc:self.jobs.put((done,None,str(exc)))
        threading.Thread(target=start,daemon=True).start()

    def poll(self):
        try:
            done,value,err=self.jobs.get_nowait()
        except queue.Empty:pass
        else:
            self.wait(False)
            if err is not None:
                self.say('未完成 · '+err[:170])
                self.sync()
            else:
                try:done(value)
                except Exception as exc:self.say('未完成 · '+str(exc))
        self.w.after(90,self.poll)

    def unlink(self):
        if self.bridge:
            self.bridge.end()
            self.bridge=None

    def toggle_link(self):
        if not self.live.get():
            self.unlink()
            self.say('已关闭画布联动。离线报告仍可查阅。')
        else:self.say('生成工作台后可点击定位，仅在本次已连接的窗口内调整视图。')

    def close(self):
        if self.busy:self.say('请等待当前操作完成。')
        else:
            self.unlink()
            self.w.destroy()

    def sync(self):
        r=self.reader
        info='原理图 '+str(len(r.sheet['parts']))+' 件' if r.sheet else '未读原理图'
        info+='   /   PCB '+str(len(r.board['pads']))+' 个焊盘' if r.board else '   /   未读 PCB'
        self.sheet_status.configure(text=info+'   /   自填芯片 '+str(len(r.custom))+('   /   双路试算' if r.conditions else ''))
        if not r.board:
            self.ground.set('')
            self.ground.configure(values=())

    def clear(self):
        self.unlink()
        self.reader.bind(self.reader.cli,self.reader.sid)
        self.sync()
        self.say('已清除当前采集选择，磁盘上的记录保留。')

    def pick(self,event=None):
        self.unlink()
        i=self.session.current()
        self.reader.bind(self.reader.cli,self.sessions[i]['sessionId'] if i>=0 else None)
        self.sync()
        self.say('请点目标原理图画布后读取，或直接读取 PCB。')

    def connected(self,pair):
        cli,self.sessions=pair
        self.reader.bind(cli,None)
        self.session.configure(values=[str(i+1)+' · '+(s.get('title') or '可见窗口')+'   '+s['sessionId'][:8] for i,s in enumerate(self.sessions)])
        if len(self.sessions)==1:
            self.session.current(0)
            self.pick()
        elif self.sessions:self.say('检测到多个窗口，请手动选择。')
        else:self.say('没有可见窗口，请打开目标工程后刷新。')

    def connect(self):
        self.reader.bind(None,None)
        self.session.set('')
        self.session.configure(values=())
        self.sessions=[]
        self.sync()
        self.job('正在检查连接…',lambda:connect(self.exe),self.connected)

    def browse(self):
        exe=filedialog.askopenfilename(title='选择嘉立创专业版可执行文件')
        if exe:
            if Path(exe).name.lower() not in ('lceda-pro','lceda-pro.exe'):
                self.say('请选择 lceda-pro.exe 或 lceda-pro。')
                return
            self.exe=exe
            self.connect()

    def read_sheet(self):
        def done(n):
            self.sync()
            self.say('原理图已核对。请切到同一工程的 PCB 画布，再点读取 PCB。')
        self.job('正在连续核对两次原理图，请暂停编辑…',self.reader.read_sheet,done)

    def loaded(self,nets):
        self.sync()
        self.ground.configure(values=nets)
        self.ground.set('GND' if 'GND' in nets else '')
        self.say('双快照一致。'+('请确认 GND 为参考地。' if 'GND' in nets else '没有 GND，请从列表选择实际参考地。'))

    def read_pcb(self):
        self.job('正在核对两次 PCB 与器件归属，请暂停编辑…',self.reader.read_board,self.loaded)

    def replay(self):
        path=filedialog.askdirectory(title='选择包含 first.json、second.json 和可选 sheet.json 的目录')
        if path:
            self.session.set('')
            self.session.configure(values=())
            self.sessions=[]
            self.job('正在核对本地快照…',lambda:self.reader.replay(path),self.loaded)

    def ground_change(self,event):
        self.reader.custom={}
        self.reader.conditions=None
        self.sync()
        self.say('已切换参考地，已清除自填芯片与双路工况。')

    def linked_report(self,path):
        if not self.live.get() or not self.reader.sid or not self.reader.cli:
            self.show(path)
            if self.live.get():self.say('本地回放仅供查看。画布联动需连接窗口并重新读取。')
            return
        from live_locator import LiveView
        try:
            self.bridge=LiveView(self.reader,path)
            self.last=path
            if not webbrowser.open(self.bridge.url):raise OSError('browser')
            self.say('联动已开。请保持此窗口打开，30 分钟后自动关闭。取消勾选可立即停用。')
        except Exception:
            self.unlink()
            self.show(path)
            self.say('联动启动失败，已回退到离线报告。')

    def show(self,path):
        self.last=path
        self.say('报告已生成 · '+str(path.relative_to(self.reader.root)))
        if not webbrowser.open(path.as_uri()):self.say('请从报告目录打开 '+path.name)

    def conditions(self):
        from condition_ui import Editor
        try:Editor(self)
        except (ValueError,TypeError,IndexError,KeyError) as exc:
            self.say('工况未打开 · '+str(exc))

    def load(self):
        g=self.ground.get()
        if not g:return self.say('请先读板并选择参考地。')
        path=filedialog.askopenfilename(title='选择 profile.json 或 conditions.json',filetypes=[('JSON','*.json')])
        if not path:return
        try:
            self.say(self.reader.load_settings(g,path))
        except Exception as exc:
            self.say('载入失败，已保留原有设置 · '+str(exc))
        self.sync()

    def open_capture(self):
        if not self.reader.capture:return self.say('请先采集 PCB。')
        self.open_folder(self.reader.capture)

    def directory(self):
        folder=self.last.parent if self.last else self.reader.capture or self.reader.root
        self.open_folder(folder)

    def open_folder(self,folder):
        folder.mkdir(parents=True,exist_ok=True)
        if os.name=='nt':os.startfile(str(folder))
        else:webbrowser.open(folder.as_uri())

    def copies(self):
        from copy_ui import Center
        child=tk.Toplevel(self.w)
        Center(child,exe=self.exe)
        child.grab_set()

    def demo(self):
        self.job('正在验证三个离线案例…',lambda:demo(self.reader.root),self.show)

    def generate(self):
        g=self.ground.get()
        if not g:return self.say('先读取 PCB 并选择实际参考地。')
        r=self.reader
        cfg=r.profile(g,r.custom) if r.custom else None
        self.job('正在生成只读报告…',lambda:r.generate(g,cfg),self.linked_report)

    def profile(self):
        r,g=self.reader,self.ground.get()
        if not (g and r.board and r.sheet):return self.say('请先读取同一工程的原理图和 PCB，并选参考地。')
        from supply_map import FIXED
        choices={p['ref']:p['m'] for p in r.sheet['parts'] if p.get('m') and p['m'] not in CAT['chips'] and p['m'] not in FIXED
                 and p['ref'].upper().startswith(('U','IC')) and len(r.parts[p['ref']])>=3}
        if not choices:return self.say('没有可补充的芯片。仅接受型号明确、未被内置库收录且至少三脚的 U / IC 器件。')
        Profile(self,choices,g)


class Profile:
    def __init__(self,app,choices,ground):
        self.app,self.models,self.ground=app,choices,ground
        w=self.w=tk.Toplevel(app.w)
        w.title('本板芯片参数 · 依据手册填写')
        w.transient(app.w)
        w.grab_set()
        self.refs=list(choices)
        self.fields={}
        for i,(k,name) in enumerate([('ref','器件'),('kind','拓扑'),('vin','输入 VIN'),('gnd','参考地 GND'),
                                     ('sw','开关 SW / PH'),('fb','反馈 FB'),('vref','反馈参考电压 / V'),('source','手册版本、页码、条件')]):
            caption=ttk.Label(w,text=name)
            caption.grid(row=i,column=0,sticky='w',padx=12,pady=7)
            if k=='sw':self.pin_caption=caption
            obj=ttk.Entry(w,width=36) if k in ('vref','source') else ttk.Combobox(w,width=34,state='readonly')
            obj.grid(row=i,column=1,padx=12,pady=6)
            self.fields[k]=obj
        self.fields['kind'].configure(values=('Buck','Boost','LDO'))
        self.fields['kind'].bind('<<ComboboxSelected>>',self.mode)
        ref=self.fields['ref']
        ref.configure(values=[r+' · '+choices[r] for r in self.refs])
        ref.bind('<<ComboboxSelected>>',self.change)
        ref.current(0)
        self.change()
        ttk.Button(w,text='移除此项',command=self.remove).grid(row=8,column=0,pady=12)
        ttk.Button(w,text='核对引脚并用于本板',command=self.apply).grid(row=8,column=1,pady=12)

    def change(self,event=None):
        self.ref=self.refs[self.fields['ref'].current()]
        r=self.app.reader
        self.pins=r.parts[self.ref]
        old=dict(r.custom.get(self.ref,{}))
        self.fields['vref'].configure(state='normal')
        if old.get('kind')=='LDO':old['sw']=old['out']
        for k in ('vin','gnd','sw','fb'):
            obj=self.fields[k]
            obj.configure(values=[n+' · '+(v or '空接') for n,v in self.pins.items()])
            obj.set('')
            if k in old:obj.current(list(self.pins).index(old[k]))
        self.fields['kind'].set(old.get('kind',''))
        for k in ('vref','source'):
            self.fields[k].delete(0,'end')
            self.fields[k].insert(0,str(old.get(k,'')))

        self.mode()

    def mode(self,event=None):
        ldo=self.fields['kind'].get()=='LDO'
        self.pin_caption.configure(text='输出 OUT' if ldo else '开关 SW / PH')
        self.fields['fb'].configure(state='disabled' if ldo else 'readonly')
        self.fields['vref'].configure(state='disabled' if ldo else 'normal')
        if event:self.fields['sw'].set('')

    def remove(self):
        self.app.reader.custom.pop(self.ref,None)
        self.app.sync()
        self.w.destroy()

    def apply(self):
        r=self.app.reader
        try:
            obj={k:self.fields[k].get().strip() for k in ('kind','source')}
            keys=('vin','gnd','sw') if obj['kind']=='LDO' else ('vin','gnd','sw','fb')
            if any(self.fields[k].current()<0 for k in keys):raise ValueError('请选择所有必要功能脚。')
            for k in keys:obj[k]=list(self.pins)[self.fields[k].current()]
            if obj['kind']=='LDO':obj['out']=obj.pop('sw')
            else:obj['vref']=float(self.fields['vref'].get())
            obj.update(model=self.models[self.ref],pins=self.pins)
            chips={**r.custom,self.ref:obj}
            describe(r.board,self.ground,r.sheet,r.profile(self.ground,chips))
        except (ValueError,OverflowError) as e:
            messagebox.showerror('参数未应用',str(e),parent=self.w)
            return
        r.custom=chips
        self.app.sync()
        self.app.say('已核对网络映射。功能脚含义由你提供，请核对手册。')
        self.w.destroy()


def main():
    root=tk.Tk()
    Desktop(root)
    root.mainloop()
