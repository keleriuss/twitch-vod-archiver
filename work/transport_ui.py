"""Native controls for the archive deck. Queue state belongs to the worker."""
import math
import tkinter as tk
from tkinter import ttk, font
from library_ui import rounded, icon
from ui_language import tr, display_saved_message


class Glyph(tk.Canvas):
    def __init__(self,parent,kind,action,w=44,h=44):
        super().__init__(parent,width=w,height=h,takefocus=True,highlightthickness=0,bd=0,cursor="hand2")
        self.kind,self.action,self.p=kind,action,None
        self.hover=self.dark=self.opened=False
        self.count=0
        for key in ("<Configure>","<FocusIn>","<FocusOut>","<Enter>","<Leave>"):
            self.bind(key,self.draw)
        for key in ("<Return>","<space>"):
            self.bind(key,lambda e:self.invoke())
        self.bind("<Button-1>",lambda e:self.focus_set())
        self.bind("<ButtonRelease-1>",lambda e:self.invoke() if 0<=e.x<self.winfo_width() and 0<=e.y<self.winfo_height() else None)

    def invoke(self):
        self.action()
        return "break"

    def set_palette(self,p,dark=False):
        self.p,self.dark=p,dark
        self.draw()

    def draw(self,e=None):
        if not self.p:return
        if e and e.type in (tk.EventType.Enter,tk.EventType.Leave):
            self.hover=e.type==tk.EventType.Enter
        p,k=self.p,self.kind
        w,h=self.winfo_width(),self.winfo_height()
        x,y=w//2,h//2
        bg=p["base"] if k=="sort" else p["surface"]
        self.configure(bg=bg)
        self.delete("all")
        if w<6 or h<6:return
        edge=p["focus"] if self.focus_get()==self else p["border"] if k in ("queue","play","pause") else bg
        fill=p["hover"] if self.hover else bg
        ink=p["accent"] if k in ("play","pause","theme") else p["ink"]
        rounded(self,1,1,w-1,h-1,5,fill,edge)
        def line(*points):self.create_line(*points,fill=ink,width=2,joinstyle="round",capstyle="round")
        if k=="theme":
            if self.dark:
                self.create_oval(x-5,y-5,x+5,y+5,outline=ink,width=2)
                for n in range(8):
                    dx,dy=math.cos(n*math.pi/4),math.sin(n*math.pi/4)
                    line(x+8*dx,y+8*dy,x+11*dx,y+11*dy)
            else:
                self.create_oval(x-9,y-9,x+9,y+9,outline=ink,width=2)
                self.create_oval(x-3,y-13,x+13,y+3,fill=fill,outline=fill)
                self.create_arc(x-4,y-13,x+13,y+4,start=160,extent=125,style="arc",outline=ink,width=2)
        elif k=="pause":
            for dx in (-6,3):
                self.create_rectangle(x+dx,y-8,x+dx+3,y+8,fill=ink,outline="")
        elif k=="play":
            self.create_polygon(x-5,y-9,x+9,y,x-5,y+9,fill=ink)
        elif k=="sort":
            for i in range(3):line(x-10,y-6+6*i,x+2-3*i,y-6+6*i)
            line(x+7,y-8,x+7,y+8)
            line(x+3,y+4,x+7,y+8,x+11,y+4)
        elif k=="queue":
            icon(self,"queue",12,y-9,18,ink)
            self.create_text(37,y,text=tr("Черга"),fill=ink,anchor="w",font=(self.family,10,"bold"))
            self.create_text(w-43,y,text=str(self.count),fill=p["accent"],font=(self.family,10,"bold"))
            d=-1 if self.opened else 1
            line(w-25,y+2*d,w-20,y-3*d,w-15,y+2*d)


class Order(Glyph):
    def __init__(self,parent,changed):
        self.mode=tk.IntVar(master=parent,value=0)
        super().__init__(parent,"sort",self.popup,38,36)
        self.menu=tk.Menu(self,tearoff=False)
        for i,title in enumerate(("Спочатку нові","Спочатку давніші","За назвою","За тривалістю")):
            self.menu.add_radiobutton(label=tr(title),variable=self.mode,value=i,command=changed)

    def popup(self):
        p=self.p
        self.menu.configure(bg=p["surface"],fg=p["ink"],selectcolor=p["accent"],
                            activebackground=p["selected"],activeforeground=p["selected_ink"])
        self.menu.tk_popup(self.winfo_rootx()+self.winfo_width()-self.menu.winfo_reqwidth(),
                           self.winfo_rooty()+self.winfo_height())

    def current(self,index=None):
        if index is not None:self.mode.set(index)
        return self.mode.get()


def shorten(value,face,limit):
    value=" ".join(str(value).split())
    if face.measure(value)<=limit:return value
    lo,hi=0,len(value)
    while lo<hi:
        m=(lo+hi+1)//2
        if face.measure(value[:m]+"…")<=limit:lo=m
        else:hi=m-1
    return value[:lo]+"…"


class Transport:
    def _build_transport(self,outer,family,display,mono):
        self._meter_data=("",None,{})
        self._last_reading=None
        self._p=None
        self._queue_signature=None
        self._now_key=None
        self._faces=[font.Font(self.root,family=f,size=s,weight=weight) for f,s,weight in
                     ((mono,8,"normal"),(family,10,"bold"),(display,20,"bold"),(mono,8,"normal"))]
        self.dock=ttk.Frame(outer)
        self.dock.pack(side="bottom",fill="x")
        ttk.Separator(self.dock).pack(fill="x")
        self.status_detail=ttk.Label(self.dock,textvariable=self.status,style="Hint.TLabel",padding=(24,4))
        self.dock.bind("<Configure>",lambda e:self.status_detail.configure(wraplength=max(80,e.width-52)))
        row=self.dock_row=ttk.Frame(self.dock,padding=(24,12))
        row.pack(fill="x")
        row.columnconfigure(1,weight=1)
        self.stop_button=Glyph(row,"pause",self._pause_active,46,46)
        self.resume_button=Glyph(row,"play",self._resume_displayed,46,46)
        self.idle_mark=tk.Canvas(row,width=46,height=46,bd=0,highlightthickness=0)
        self.idle_mark.grid(row=0,column=0)
        self.meter=tk.Canvas(row,width=1,height=54,bd=0,highlightthickness=0)
        self.meter.grid(row=0,column=1,sticky="ew",padx=(14,24))
        self.meter.bind("<Configure>",self._paint_meter)
        self.meter.bind("<ButtonRelease-1>",lambda e:self._jump_job(self._now_key) if self._now_key else None)
        self.queue_button=Glyph(row,"queue",self._toggle_queue,146,44)
        self.queue_button.family=family
        self.queue_button.grid(row=0,column=2)
        self.queue_panel=tk.Frame(outer,bd=0,highlightthickness=1)
        top=ttk.Frame(self.queue_panel,padding=(16,10))
        top.pack(fill="x")
        self.queue_title=ttk.Label(top,style="EntryTitle.TLabel")
        self.queue_title.pack(side="left")
        ttk.Button(top,text=tr("Закрити"),command=self._close_queue).pack(side="right")
        ttk.Separator(self.queue_panel).pack(fill="x")
        self.queue_list=ttk.Treeview(self.queue_panel,columns=("name","state","action"),show="tree",selectmode="browse",height=5)
        self.queue_list.column("#0",width=42,stretch=False)
        self.queue_list.column("name",width=256,minwidth=100)
        self.queue_list.column("state",width=142,stretch=False)
        self.queue_list.column("action",width=128,anchor="center",stretch=False)
        scroll=ttk.Scrollbar(self.queue_panel,command=self.queue_list.yview)
        self.queue_list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.queue_list.pack(fill="both",expand=True)
        def choose(e):
            keys=self.queue_list.selection()
            if not keys or keys[0]=="empty":return
            key=keys[0]
            if e.type==tk.EventType.ButtonRelease:
                if self.queue_list.identify_row(e.y)!=key:return
                if self.queue_list.identify_column(e.x)=="#3":
                    if self.active_display and key==self.active_display[1]:
                        self._pause_active()
                    elif key==self._now_key and self.paused_display:
                        self._resume_displayed()
                    else:
                        title=next((title for k,title,_ in self._queue_items() if k==key),None)
                        if title and self._confirm(tr("Прибрати з черги"),tr("Прибрати «{0}» з черги?").format(title)):
                            self._remove_selected(from_library=False,queue_key=key)
                            self._fill_queue(self._queue_items())
                    return
            self._jump_job(key)
        self.queue_list.bind("<Return>",choose)
        self.queue_list.bind("<ButtonRelease-1>",choose)
        self.root.bind("<Escape>",lambda e:self._close_queue())
        def outside(e):
            if self.queue_button.opened and e.widget!=self.queue_button and not str(e.widget).startswith(str(self.queue_panel)):
                self._close_queue()
        self.root.bind("<ButtonPress-1>",outside)
        self.dock.bind("<Configure>",lambda e:self._place_queue() if self.queue_button.opened else None,add="+")

    def _transport_theme(self,p):
        self._p=p
        for b in (self.stop_button,self.resume_button,self.queue_button,self.sort_picker):b.set_palette(p)
        self.queue_panel.configure(bg=p["surface"],highlightbackground=p["border"])
        self.idle_mark.configure(bg=p["surface"])
        self.idle_mark.delete("all")
        self.idle_mark.create_oval(10,10,36,36,outline=p["ok"],width=2)
        self.idle_mark.create_line(17,23,21,27,29,18,fill=p["ok"],width=2)
        self._paint_meter()


    def _place_queue(self):
        height=74+42*min(6,max(1,self.queue_button.count))
        self.queue_panel.place(relx=1,rely=1,x=-24,y=-self.dock.winfo_height()-6,anchor="se",
                               width=min(644,max(280,self.outer.winfo_width()-48)),height=height)
        self.queue_panel.lift()

    def _fill_queue(self,rows):
        self.queue_button.count=len(rows)
        self.queue_button.draw()
        if not self.queue_button.opened:return
        self._place_queue()
        signature=(rows,self.active_display,self.paused_display,self._now_key)
        if signature==self._queue_signature:return
        self._queue_signature=signature
        self.queue_title.configure(text=tr("Черга")+"  ·  "+str(len(rows)))
        selected=self.queue_list.selection()
        self.queue_list.delete(*self.queue_list.get_children())
        for n,(k,title,status) in enumerate(rows,1):
            action=tr("Пауза") if self.active_display and k==self.active_display[1] else tr("Продовжити") if k==self._now_key and self.paused_display else tr("Прибрати")
            self.queue_list.insert("","end",iid=k,text=f"{n:02}",values=(shorten(title,self._faces[1],292),status,action))
        if not rows:self.queue_list.insert("","end",iid="empty",values=(tr("Черга порожня"),""))
        elif selected and self.queue_list.exists(selected[0]):self.queue_list.selection_set(selected[0])
        else:self.queue_list.selection_set(rows[0][0])

    def _toggle_queue(self):
        if self.queue_button.opened:return self._close_queue()
        self.queue_button.opened=True
        self._fill_queue(self._queue_items())
        self.queue_list.focus_set()

    def _close_queue(self):
        if self.queue_button.opened:
            self.queue_panel.place_forget()
            self.queue_button.opened=False
            self.queue_button.draw()
            self.queue_button.focus_set()

    def _jump_job(self,key):
        self._close_queue()
        self.search.set("")
        self.library_filter.set(tr("Усі"))
        self._show_page(0)
        if key in self.table.keys:
            if self.table.expanded!=key:self.table.select(self.table.keys.index(key))
            self.table.focus_set()
            self.table.after_idle(self.table._reveal)

    def _transport_update(self, label, percent, progress):
        rows = self._update_meter(label, percent, progress)
        self._fill_queue(rows)
        self.meter.configure(cursor="hand2" if self._now_key else "")
        self._paint_meter()

    def _paint_meter(self,e=None):
        if not self._p:return
        p,c=self._p,self.meter
        c.configure(bg=p["surface"])
        c.delete("all")
        w,h=c.winfo_width(),c.winfo_height()
        if w<8:return
        info,percent,data=self._meter_data
        if not info:return
        phase,title=info
        small,normal,large,numeric=self._faces
        meter=percent is not None or self.active_display or self.paused_display
        left=int(w*.43) if meter else w
        def put(x,y,s,face,color,anchor="w"):
            c.create_text(x,y,text=s,font=face,anchor=anchor,fill=p[color])
        put(0,13,shorten(phase.upper(),small,left-12),small,"accent")
        put(0,37,shorten(title,normal,left-12),normal,"ink")
        if not meter:return
        pct=f"{percent}%" if percent is not None else "—"
        put(left,25,pct,large,"accent")
        start=left+large.measure("100%")+14
        length=w-start-2
        if length<30:return
        speed,eta=data.get("speed_bps"),data.get("eta_s")
        rate=(f"{speed/1048576:.1f} "+tr("МіБ/с")) if isinstance(speed,(int,float)) and speed>0 else ""
        remaining=""
        if isinstance(eta,(int,float)) and 0<=eta<3600000:
            m,s=divmod(int(eta),60)
            remaining=f"≈ {m//60:02}:{m%60:02}:{s:02}" if m>=60 else f"≈ {m:02}:{s:02}"
        if self.paused_display:rate=tr("Пауза")
        elif not rate and not remaining:rate=tr("Обчислення…") if percent is not None else tr("Працює")
        if numeric.measure(rate+remaining)+10>length:remaining=""
        put(start,13,shorten(rate,numeric,length),numeric,"muted")
        put(w-2,13,remaining,numeric,"muted","e")
        cells=max(8,min(90,length//6))
        for i in range(cells):
            x=start+round(i*length/cells)
            right=start+round((i+1)*length/cells)-2
            c.create_rectangle(x,32,right,44,fill=p["border"],outline="",tags="segment")
            ratio=max(0,min(1,(percent or 0)*cells/100-i))
            if ratio>0:c.create_rectangle(x,32,max(x+1,x+round((right-x)*ratio)),44,fill=p["key"],outline="",tags="filled")
