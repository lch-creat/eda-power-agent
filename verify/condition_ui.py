"""Local condition editor. Candidate endpoints come from the selected board only."""
import tkinter as tk
from tkinter import ttk,messagebox
from condition_form import Choices,MATERIAL,number,probe_scales
import threading
import queue
from copper_view import build


class Editor:
    def __init__(self,app):
        self.app=app
        r=app.reader
        self.c=Choices(r,app.ground.get())
        old=r.conditions or {}
        if old:
            for row in old['rails']:
                info=self.c.nets.get(row['net'])
                if not info or not all(row[k] in vals for k,vals in info['options'].items()):
                    raise ValueError('已载入工况的端点超出编辑器范围。请重新读取 PCB 后新建。')
            if not set(old['lugs'])<=set(self.c.lugs):
                raise ValueError('编辑器仅支持独立地孔。重新读板后可新建配置。')
        self.w=w=tk.Toplevel(app.w)
        w.title('双路共地试算 · '+self.c.ground)
        w.transient(app.w)
        w.grab_set()
        tabs=self.tabs=ttk.Notebook(w)
        tabs.pack(fill='both',expand=True,padx=12,pady=10)
        a,b,m=[ttk.Frame(tabs,padding=12) for i in range(3)]
        for page,label in [(a,'1   供电与负载'),(b,'2   选择地孔'),(m,'3   材料与填充')]:
            tabs.add(page,text=label)
        self.fields=[]
        self.chip_labels=[]
        self.options=[{},{}]
        for j,label in enumerate(('第一路','第二路')):
            cell=ttk.LabelFrame(a,text=label,padding=10)
            cell.grid(row=0,column=j,sticky='nsew',padx=5)
            f={}
            self.fields.append(f)
            for i,(key,name) in enumerate([('net','输出网络'),('positive','供电正端'),('reference','源端地参考'),
                                            ('out','取流孔'),('source_v','源电压 V'),('amps','负载 A'),
                                            ('min_v','最低 V *'),('max_v','最高 V *'),('max_a','限流 A *')]):
                ttk.Label(cell,text=name).grid(row=i,column=0,sticky='w',padx=(0,5))
                widget=ttk.Combobox(cell,state='readonly',width=26) if i<4 else ttk.Entry(cell,width=28)
                widget.grid(row=i,column=1,sticky='ew',pady=3)
                f[key]=widget
            hint=ttk.Label(cell,text='请核对输出来源',foreground='#087467')
            hint.grid(row=9,column=0,columnspan=2,sticky='w')
            self.chip_labels.append(hint)
            f['net'].configure(values=list(self.c.nets))
            f['net'].bind('<<ComboboxSelected>>',lambda e,k=j:self.change(k))
            if old:
                self.restore(j,old['rails'][j])
            elif len(self.c.nets)==2:
                f['net'].current(j)
                self.change(j)
        ttk.Label(a,text='坐标单位 mil。预选端点来自转换级候选，请对照 PCB 确认。负载 0 A 表示关断。\n* 电压窗和限流可选。缺少任一路电压窗时，不反求增流区间。').grid(row=1,column=0,columnspan=2,sticky='w',pady=8)
        self.chosen=list(old.get('lugs',[]))
        self.canvas=tk.Canvas(b,width=455,height=326,bg='#113342',highlightthickness=0)
        self.canvas.grid(row=0,column=0,rowspan=2)
        self.listbox=tk.Listbox(b,width=31,height=14,exportselection=False,selectmode='browse')
        self.listbox.grid(row=0,column=1,padx=(10,0))
        self.listbox.bind('<ButtonRelease-1>',self.pick)
        self.listbox.bind('<Return>',self.pick)
        self.note=ttk.Label(b,wraplength=710)
        self.note.grid(row=2,column=0,columnspan=2,sticky='w',pady=10)
        ttk.Button(b,text='清空选择',command=self.clear_lugs).grid(row=1,column=1)
        self.draw()
        self.material={}
        for i,(key,hint) in enumerate([('scale','填充路径坐标换算到 mil 的系数'),
                ('rho','Ω·m，按工作温度填写，可用科学计数法'),
                ('copper_um','µm，模型假设双面铜厚相同'),('length_mm','mm，层间实际孔长'),
                ('plating_um','µm，孔壁镀铜厚度')]):
            ttk.Label(m,text=MATERIAL[key]).grid(row=i,column=0,sticky='w',pady=9)
            self.material[key]=entry=ttk.Entry(m,width=17)
            entry.grid(row=i,column=1,padx=12)
            ttk.Label(m,text=hint).grid(row=i,column=2,sticky='w')
            if old:entry.insert(0,str(old[key]))
        ttk.Button(m,text='检查填充倍率',command=self.preview).grid(row=5,column=0,columnspan=2,pady=10,sticky='w')
        self.probe_button=ttk.Button(m,text='查找倍率候选',command=self.probe)
        self.probe_button.grid(row=5,column=2,sticky='w')
        self.geometry=ttk.Label(m,text='请依据板厂叠层和采集单位填写，未提供默认材料值。',wraplength=660)
        self.geometry.grid(row=6,column=0,columnspan=3,sticky='w')
        self.material['scale'].bind('<KeyRelease>',lambda e:self.geometry.configure(text='倍率已编辑，请重新检查。'))
        footer=ttk.Frame(w,padding=(12,0,12,12))
        footer.pack(fill='x')
        self.confirm=tk.BooleanVar(value=False)
        ttk.Checkbutton(footer,text='我已核对两路端点、接地点和试算假设',variable=self.confirm).pack(side='left')
        ttk.Button(footer,text='关闭双路试算',command=self.disable).pack(side='right')
        ttk.Button(footer,text='应用到工作台',command=self.apply,style='Go.TButton').pack(side='right',padx=7)
        ttk.Button(footer,text='下一步',command=lambda:tabs.select(min(2,tabs.index('current')+1))).pack(side='right')

    def change(self,j):
        f=self.fields[j]
        data=self.c.nets[f['net'].get()]
        self.chip_labels[j].configure(text=('转换级候选 · '+data['chip'] if data['chip'] else '仅按焊盘筛选，未识别电源级'))
        for key,items in data['options'].items():
            self.options[j][key]=items
            f[key].configure(values=[self.c.label(x) for x in items])
            f[key].set('')
            if key in data['hints']:f[key].current(items.index(data['hints'][key]))
        for k in ('source_v','amps','min_v','max_v','max_a'):f[k].delete(0,'end')

    def restore(self,j,row):
        f=self.fields[j]
        f['net'].set(row['net'])
        self.change(j)
        for k,items in self.options[j].items():f[k].current(items.index(row[k]))
        lo,hi=row.get('limits_v') or ('','')
        for k,v in [('source_v',row['source_v']),('amps',row['amps']),('min_v',lo),('max_v',hi),('max_a',row.get('max_a'))]:
            if v is not None:f[k].insert(0,str(v))

    def draw(self):
        cv=self.canvas
        cv.delete('all')
        pads=list(self.c.pads.values())
        x0,x1=min(p['x'] for p in pads),max(p['x'] for p in pads)
        y0,y1=min(p['y'] for p in pads),max(p['y'] for p in pads)
        scale=min(391/max(x1-x0,1),254/max(y1-y0,1))
        def xy(p):return (228+(p['x']-(x1+x0)/2)*scale,163-(p['y']-(y1+y0)/2)*scale)
        for p in pads:
            x,y=xy(p)
            cv.create_rectangle(x-2,y-2,x+2,y+2,fill='#698693',outline='')
        offset=self.listbox.yview()[0]
        self.listbox.delete(0,'end')
        for k in self.c.lugs:
            x,y=xy(self.c.pads[k])
            on=k in self.chosen
            color='#ffc554' if on else '#80e4ce'
            tag='lug'+str(self.c.lugs.index(k))
            cv.create_oval(x-8,y-8,x+8,y+8,fill=color,outline='white',tags=tag)
            cv.create_text(x,y-18,text=self.c.label(k).split()[0],fill=color,tags=tag)
            cv.tag_bind(tag,'<Button-1>',lambda e,key=k:self.toggle(key))
            self.listbox.insert('end',('✓ ' if on else '    ')+self.c.label(k))
        self.listbox.yview_moveto(offset)
        self.note.configure(text='顶视焊盘分布 · 点击地孔或列表选择 2 至 6 个，黄色表示已选。\n已选 '+str(len(self.chosen))+' 个，组合数 '+str(len(self.chosen)**2)+'。')

    def clear_lugs(self):
        self.chosen.clear()
        self.draw()

    def pick(self,event):
        indexes=self.listbox.curselection()
        if indexes:self.toggle(self.c.lugs[indexes[0]])

    def toggle(self,k):
        if k in self.chosen:self.chosen.remove(k)
        elif len(self.chosen)<6:self.chosen.append(k)
        else:return self.note.configure(text='最多支持 6 个接地点，请先取消一个。')
        self.draw()

    def probe(self):
        self.probe_button.configure(state='disabled')
        self.geometry.configure(text='正在核对 0.1、1、10 三个候选的轮廓和焊盘采样…')
        q=queue.Queue()
        board=self.c.board
        def work():
            try:q.put(probe_scales(board))
            except Exception:q.put(None)
        def done():
            try:items=q.get_nowait()
            except queue.Empty:
                self.w.after(100,done)
                return
            self.probe_button.configure(state='normal')
            if items is None:
                self.geometry.configure(text='无法检查倍率，请核实采集格式。')
            elif len(items)==1:
                scale,anchors,hits=items[0]
                field=self.material['scale']
                if not field.get().strip():
                    field.insert(0,str(scale))
                    self.confirm.set(False)
                self.geometry.configure(text=f'候选倍率 {scale} · 轮廓依据 {anchors} 处，命中 {hits} 次。仅在三个候选中唯一。已有输入不覆盖，请核实单位。')
            else:
                self.geometry.configure(text='无唯一证据，请手动核实倍率。通过初筛的候选为 '+('、'.join(str(t[0]) for t in items) or '无'))
        threading.Thread(target=work,daemon=True).start()
        self.w.after(100,done)

    def check_scale(self):
        x=number(self.material['scale'].get(),'填充倍率')
        try:result=build(self.c.board,x)
        except (ValueError,KeyError,IndexError,TypeError,OverflowError) as exc:
            raise ValueError('填充轮廓或倍率无法核实，请检查坐标单位和铜面数据。') from exc
        if any(not h['same'] for h in result['hits']):raise ValueError('发现异网接触采样，不能应用该倍率。')
        self.geometry.configure(text=f"轮廓对齐依据 {result['anchors']} 处，采样命中 {len(result['hits'])} 次。仍需核对实际单位，不能据此认定导通。")

    def preview(self):
        try:self.check_scale()
        except ValueError as exc:self.geometry.configure(text=str(exc))

    def read(self):
        rails=[]
        for i,f in enumerate(self.fields):
            row={k:v.get().strip() for k,v in f.items() if k not in ('positive','out','reference')}
            row['net']=f['net'].get()
            for k,items in self.options[i].items():
                if f[k].current()>=0:row[k]=items[f[k].current()]
            rails.append(row)
        return self.c.specification(rails,self.chosen,{k:f.get().strip() for k,f in self.material.items()})

    def disable(self):
        self.app.reader.conditions=None
        self.app.sync()
        self.app.say('已关闭双路试算，可继续生成基础工作台。')
        self.w.destroy()

    def apply(self):
        try:
            cfg=self.read()
            if not self.confirm.get():raise ValueError('请先核对两路端点、接地点和材料参数。')
            self.check_scale()
            msg=self.app.reader.set_conditions(self.app.ground.get(),cfg)
        except Exception as exc:
            messagebox.showerror('工况未应用',str(exc),parent=self.w)
            return
        self.app.sync()
        self.app.say(msg+'。点击生成并打开工作台。')
        self.w.destroy()
