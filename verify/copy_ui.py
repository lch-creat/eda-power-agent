"""Local project copies only. The browser has no write channel."""
import argparse
import queue
import shutil
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
import webbrowser
import copy_center as cc


def open_verified(run,exe):
    project=cc.verified_file(run)
    app=cc.Local(project.parent,run,'visible',exe)
    result=app.call('open','--path',project,'--headless','false')
    cc.require(Path(result['path']).resolve()==project,'客户端返回路径不符')
    sessions=app.call('session','list')
    cc.require(any(s['sessionId']==result['sessionId'] and s['status']=='alive'
                   and s['headless'] is False and Path(s['path']).resolve()==project
                   for s in sessions),'未确认可见工程窗口')
    return result['sessionId']


def history_text(path,state):
    try:
        name=cc.verified_file(path).stem
    except (ValueError,KeyError,TypeError,OSError,AttributeError):
        name='请核对存档'
    return f'{state}  {name}  ·  {path.name}'


class Center:
    def __init__(self,w,home=None,exe=None):
        self.w=w
        self.home=home or Path.home()/'VoltReach'/'修改历史'
        self.exe=exe or shutil.which('lceda-pro') or 'lceda-pro'
        self.jobs=queue.Queue()
        self.busy=False
        self.scan=None
        self.plan=None
        self.ready=None
        w.title('电之所至   |   副本修改与恢复')
        w.minsize(840,540)
        w.geometry('1020x650')
        w.protocol('WM_DELETE_WINDOW',self.close)
        title=tk.Label(w,text='PCB 副本修改    /    原工程只读    ·    每次另建副本    ·    仅限本地单板',bg='#103342',fg='white',anchor='w',padx=16,pady=11)
        title.pack(fill='x')
        def row():
            f=ttk.Frame(w)
            f.pack(fill='x',padx=12,pady=6)
            return f
        def button(f,label,fn):
            b=ttk.Button(f,text=label,command=lambda: self.guard(fn))
            b.pack(side='left',padx=3)
            return b
        top=row()
        button(top,'① 选择本地工程',self.choose)
        button(top,'② 导入工作台计划',self.load)
        button(top,'重新预览',self.preview)
        self.apply=button(top,'③ 生成副本并复验',self.submit)
        self.apply.state(['disabled'])
        self.source=ttk.Label(row(),text='先选择已保存的 .eprj3，程序将在新副本读取封装。也可直接从底部历史打开已验证工程。')
        self.source.pack(side='left')
        bottom=ttk.Frame(w,padding=12)
        bottom.pack(side='bottom',fill='x')
        self.msg=tk.StringVar(value='绿色实线为计划位置，黄色虚线为原位置。仅预检封装、焊盘、过孔、板边和禁改框。')
        ttk.Label(bottom,textvariable=self.msg,wraplength=810).pack(anchor='w',pady=6)
        bar=ttk.Frame(bottom)
        bar.pack(fill='x')
        self.runs=ttk.Combobox(bar,state='readonly',width=42)
        self.runs.pack(side='left',expand=True,fill='x')
        self.runs.bind('<<ComboboxSelected>>',lambda e:self.indicate())
        button(bar,'刷新历史',self.refresh)
        self.report=button(bar,'改前 / 改后',self.compare)
        self.opener=button(bar,'打开工程',self.open_project)
        self.quality=button(bar,'效果复算',self.recheck)
        self.undo=button(bar,'恢复到新目录',self.restore)
        body=ttk.Frame(w,padding=12)
        body.pack(fill='both',expand=True)
        panel=ttk.Frame(body,width=270)
        panel.pack(side='left',fill='y',padx=(0,12))
        self.tree=ttk.Treeview(panel,columns=('ref','x','y'),show='headings',height=9,selectmode='browse')
        for key,label in zip(self.tree['columns'],('已选位号','ΔX mil','ΔY mil')):
            self.tree.heading(key,text=label)
            self.tree.column(key,width=85,anchor='center')
        self.tree.pack(fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',self.select)
        ttk.Label(panel,text='可手调顶层双焊盘 R/C，最大 20 mil').pack(pady=4)
        edit=ttk.Frame(panel)
        edit.pack()
        self.ref=ttk.Combobox(edit,width=8,state='readonly')
        self.ref.pack(side='left')
        self.x,self.y=tk.StringVar(value='0'),tk.StringVar(value='0')
        for v in (self.x,self.y):
            ttk.Entry(edit,textvariable=v,width=9).pack(side='left',padx=3)
        actions=ttk.Frame(panel)
        actions.pack(pady=8)
        button(actions,'加入 / 更新',self.put)
        button(actions,'移出计划',self.drop)
        self.canvas=tk.Canvas(body,bg='#102f3e',highlightthickness=0)
        self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.draw())
        self.canvas.bind('<Button-1>',self.pick)
        for v in (self.x,self.y):
            v.trace_add('write',self.edited)
        self.ref.bind('<<ComboboxSelected>>',lambda e:self.focus(self.ref.get()))
        self.refresh()

    def close(self):
        if not self.busy:
            self.w.destroy()

    def guard(self,fn):
        if self.busy:
            return
        try:
            fn()
        except Exception as e:
            self.msg.set('已停止 · '+str(e)[:250])

    def start(self,fn,done):
        self.busy=True
        self.invalidate()
        self.msg.set('正在处理隔离副本，请等待嘉立创回读完成…')
        def work():
            try:
                self.jobs.put((True,fn()))
            except Exception as e:
                self.jobs.put((False,e))
        def poll():
            if self.jobs.empty():
                self.w.after(120,poll)
                return
            ok,result=self.jobs.get()
            self.busy=False
            self.refresh()
            if ok:
                self.guard(lambda:done(result))
            else:
                self.msg.set('已停止 · '+str(result)[:250])
        threading.Thread(target=work).start()
        self.w.after(120,poll)

    def choose(self):
        path=filedialog.askopenfilename(parent=self.w,filetypes=[('嘉立创本地工程','*.eprj3')])
        if path:
            self.scan=self.plan=None
            self.source.configure(text='正在读取 '+Path(path).name)
            self.ref.configure(values=[])
            self.ref.set('')
            self.tree.delete(*self.tree.get_children())
            self.draw()
            self.start(lambda:cc.inspect_project(Path(path),self.home,self.exe),self.loaded)

    def loaded(self,scan):
        self.scan=scan
        self.source.configure(text=str(cc.one(scan['source'],'eprj3')))
        self.refs=cc.eligible(scan['board'],scan['shapes'])
        self.ref.configure(values=self.refs)
        self.ref.set(self.refs[0] if self.refs else '')
        self.plan=dict(schema='voltreach/placement-1',board=cc.board_stamp(scan['board']),moves={},margin=0,keepouts=[])
        self.focus(self.ref.get())
        self.preview()

    def load(self):
        self.invalidate()
        cc.require(self.scan,'请先选择本地工程')
        path=filedialog.askopenfilename(parent=self.w,filetypes=[('工作台计划','*.json')])
        if path:
            plan=cc.read(Path(path))
            cc.validate_plan(plan,self.scan['board'],self.scan['shapes'])
            self.plan=plan
            self.focus(next(iter(plan['moves'])))
            self.preview()

    def edited(self,*args):
        self.invalidate()
        if not self.busy:
            self.msg.set('编辑后请点「加入 / 更新」。重新预览只使用左表中已加入的位移。')

    def invalidate(self):
        self.ready=None
        self.apply.state(['disabled'])

    def focus(self,r):
        if not self.plan or self.busy:
            return
        self.ref.set(r)
        x,y=self.plan['moves'].get(r,(0,0))
        self.x.set(x)
        self.y.set(y)
        self.draw()
        self.msg.set('当前查看 '+r+'，修改后请点「加入 / 更新」，执行前请重新预览。')

    def select(self,event):
        if self.tree.selection():
            self.focus(self.tree.selection()[0])

    def pick(self,event):
        if self.busy or not self.plan:
            return
        for item in reversed(self.canvas.find_overlapping(event.x-2,event.y-2,event.x+2,event.y+2)):
            tags=self.canvas.gettags(item)
            if tags and tags[0] in self.refs:
                self.focus(tags[0])
                return

    def put(self):
        cc.require(self.plan and self.ref.get(),'请先选器件')
        plan={**self.plan,'moves':{**self.plan['moves'],self.ref.get():[float(self.x.get()),float(self.y.get())]}}
        cc.validate_plan(plan,self.scan['board'],self.scan['shapes'])
        self.plan=plan
        self.preview()

    def drop(self):
        if self.plan:
            self.plan['moves'].pop(self.ref.get(),None)
            self.preview()

    def preview(self):
        self.invalidate()
        cc.require(self.plan,'请先选择本地工程')
        self.tree.delete(*self.tree.get_children())
        for ref,(x,y) in self.plan['moves'].items():
            self.tree.insert('','end',iid=ref,values=(ref,x,y))
        self.draw()
        if not self.plan['moves']:
            self.msg.set('可选器件 %d 个。导入计划，或点板图上的 R/C 填写位移。'%len(self.refs))
            return
        conflicts=cc.validate_plan(self.plan,self.scan['board'],self.scan['shapes'])
        if conflicts:
            self.msg.set('预检冲突 · '+', '.join(conflicts[:6]))
            return
        import copy
        self.ready=copy.deepcopy(self.plan)
        self.apply.state(['!disabled'])
        self.msg.set('左表 %d 项通过几何预检，外扩 %.2f mil，禁改框 %d 个。绿色为新位置，黄色为旧位置。仍需重开检查 DRC、飞线和实际改动。'%(
            len(self.plan['moves']),self.plan['margin'],len(self.plan['keepouts'])))

    def draw(self):
        c=self.canvas
        c.delete('all')
        if not self.plan:
            c.create_text(22,24,text='等待载入封装轮廓',fill='#a0cdd1',anchor='nw')
            return
        shapes=self.scan['shapes']
        moves=self.plan['moves']
        keys=set(moves)|{self.ref.get()}
        boxes=[v['box'] for k,v in shapes.items() if not moves or k in keys]
        x,y=min(b[0] for b in boxes),max(b[3] for b in boxes)
        w,h=max(b[2] for b in boxes)-x,y-min(b[1] for b in boxes)
        pad=65 if moves else 20
        scale=min(c.winfo_width()/(w+2*pad),c.winfo_height()/(h+2*pad))
        def points(ps,dx=0,dy=0):
            return [(scale*(u-x+pad+dx),scale*(y-v+pad-dy)) for u,v in ps]
        for l,b,r,t in self.plan['keepouts']:
            c.create_rectangle(*points([(l,b),(r,t)]),outline='#ff7a73',dash=(3,3))
        for k,v in shapes.items():
            pts=points(v['shape'])
            c.create_polygon(pts,outline='#a3d4ee' if k in keys else '#537b88',fill='#204b5a',tags=(k,))
            if k in moves:
                c.create_polygon(pts,outline='#ffcc70',fill='',width=2,dash=(4,3),tags=(k,))
                c.create_polygon(points(v['shape'],*moves[k]),outline='#38edbc',fill='',width=2,tags=(k,))
            if k in keys or scale*(v['box'][2]-v['box'][0])>35:
                c.create_text(*points([v['box'][:2]])[0],text=k,fill='white',anchor='nw',tags=(k,))

    def submit(self):
        plan=self.ready
        cc.require(plan and plan==self.plan,'请重新预览')
        details='\n'.join('%s    ΔX %g    ΔY %g mil'%(k,*v) for k,v in plan['moves'].items())
        if messagebox.askyesno('生成独立副本',details+'\n\n只修改新副本，保留源文件与备份。继续？',parent=self.w):
            self.start(lambda:cc.execute(self.scan,plan,self.home,self.exe),self.finished)

    def finished(self,job):
        self.runs.current(self.paths.index(job))
        self.indicate()
        self.msg.set('已复验 · '+str(cc.verified_file(job)))

    def current(self):
        i=self.runs.current()
        cc.require(i>=0,'请选择历史记录')
        return self.paths[i]

    def refresh(self):
        rows=cc.history(self.home)
        self.paths=[p for p,_ in rows]
        self.runs.configure(values=[history_text(p,s) for p,s in rows])
        self.runs.set('')
        if rows:
            self.runs.current(0)
        self.indicate()

    def indicate(self):
        i=self.runs.current()
        job=self.paths[i] if i>=0 else None
        trial=job and job.name.startswith('trial-')
        self.undo.state(['!disabled' if trial and (job/'backup').is_dir() else 'disabled'])
        self.report.state(['!disabled' if trial and (job/'comparison.html').is_file() else 'disabled'])
        self.quality.state(['!disabled' if trial and self.opener_enabled() else 'disabled'])
        self.opener.state(['!disabled' if job and self.opener_enabled() else 'disabled'])

    def open_project(self):
        job=self.current()
        self.start(lambda:open_verified(job,self.exe),
                   lambda _:self.msg.set('已确认打开可见副本 · '+job.name))

    def opener_enabled(self):
        return not self.runs.get().startswith('未验证')

    def recheck(self):
        job=self.current()
        cc.verified_file(job)
        folder=filedialog.askdirectory(parent=self.w,title='选同版快照目录（含 sheet 和 conditions），取消则只按同名网络复核')
        def work():
            path=cc.fresh(job.parent,'quality').with_suffix('.html')
            html=cc.render(job,Path(folder) if folder else None)
            cc.verified_file(job)
            with path.open('x',encoding='utf8') as out:
                out.write(html)
            return path
        def show(path):
            self.msg.set('已生成独立报告 · '+str(path))
            webbrowser.open(path.resolve().as_uri())
        self.start(work,show)

    def compare(self):
        p=self.current()
        cc.verified_file(p)
        webbrowser.open((p/'comparison.html').resolve().as_uri())

    def restore(self):
        job=self.current()
        if messagebox.askyesno('从冻结备份恢复','恢复到新的独立目录，保留修改后的副本和原工程。继续？',parent=self.w):
            self.start(lambda:cc.recover(job,self.exe),self.finished)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--home',type=Path)
    root=tk.Tk()
    Center(root,parser.parse_args().home)
    root.mainloop()
