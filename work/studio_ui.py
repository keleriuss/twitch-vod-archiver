"""Desktop archive deck. All business actions use the existing App controller."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk

from library_ui import Control, icon
from ui_language import tr


def stripe_logo(canvas, p):
    canvas.delete("all")
    w = int(canvas.cget("width"))
    h = int(canvas.cget("height"))
    canvas.configure(bg=p["surface"])
    for i, color in enumerate(("#B34C32", "#DC7E38", "#EFB650")):
        x = 1 + i*w*.26
        canvas.create_polygon(x,h*.86, x+w*.25,h*.14, x+w*.45,h*.14, x+w*.2,h*.86,
                              fill=color, outline="")


def tape_image(master):
    """Compact VHS label, drawn locally so that the app stays portable."""
    scale=3
    image=Image.new("RGBA",(350*scale,200*scale))
    d=ImageDraw.Draw(image)
    def r(box, color, radius=0, edge=None):
        d.rounded_rectangle(tuple(int(n*scale) for n in box),radius*scale,
                            fill=color,outline=edge,width=scale)
    def circle(x,y,rad,fill,edge=None):
        d.ellipse(((x-rad)*scale,(y-rad)*scale,(x+rad)*scale,(y+rad)*scale),
                  fill=fill,outline=edge,width=scale)
    r((1,2,349,198),"#101113",8,"#555657")
    r((3,3,347,193),"#292A2B",6,"#46484A")
    for y in range(32,183,4):
        r((5,y,345,y+1),"#373939")
    r((4,5,346,27),"#353637",3)
    r((4,27,346,31),"#101112")
    for offset in (15,260):
        for x in range(offset,offset+76,5):
            r((x,8,x+2,23),"#141516")
    d.polygon([(164*scale,19*scale),(175*scale,9*scale),(186*scale,19*scale)],fill="#999991")
    r((14,39,336,164),"#101113",9,"#545657")
    for x,rad in ((66,47),(284,40)):
        circle(x,102,rad,"#2B2927","#070708")
        for j in range(30,rad,4):
            circle(x,102,j,None,"#131311")
        circle(x,102,28,"#C4C5BD","#080908")
        circle(x,102,21,"#E2E2DA","#898B83")
        circle(x,102,13,"#1C1E1E")
        circle(x,102,7,"#333434")
        for k in range(6):
            import math
            circle(x+int(12*math.cos(k*math.pi/3)),102+int(12*math.sin(k*math.pi/3)),3,"#D1D0C5")
    for x in (18,266):
        r((x,170,x+66,177),"#141615",2)
    for x in (13,337):
        circle(x,186,4,"#080808")
    r((114,44,236,159),"#E6E1D2",3)
    for k,color in enumerate(("#EDB641","#DA782F","#AC4229")):
        for x in range(116,234):
            y=131-(x-116)//2+13*k
            r((x,y,x+1,min(157,y+13)),color)
    r((122,53,228,55),"#232421")
    r((120,92,179,94),"#232421")
    return ImageTk.PhotoImage(image.resize((175,100),Image.Resampling.LANCZOS),master=master)


from transport_ui import Transport, Glyph, Order, shorten
from tkinter import font

class Choice(Glyph):
    """A compact, keyboard-operable deck menu backed by the actual form variable."""
    def __init__(self,parent,family,mark,w,values=(),variable=None,change=None,command=None):
        self.mark=mark
        self.values=values
        self.var=variable if variable is not None else tk.StringVar(parent,value=values[0] if values else "")
        self.face=font.Font(parent,family=family,size=9,weight="bold")
        self.change=change
        super().__init__(parent,"choice",command or self.popup,w,36)
        self.menu=tk.Menu(self,tearoff=False)
        self.bind("<Down>",lambda e:self.invoke())
        self.observer=self.var.trace_add("write",lambda *_:self.draw())
        self.bind("<Destroy>",lambda e:self.var.trace_remove("write",self.observer))
    def current(self,index=None):
        if index is not None and self.var.get()!=self.values[index]:self.var.set(self.values[index])
        return self.values.index(self.var.get()) if self.var.get() in self.values else -1
    def popup(self):
        p=self.p
        self.menu.delete(0,"end")
        self.menu.configure(bg=p["surface"],fg=p["ink"],selectcolor=p["accent"],font=self.face,
            activebackground=p["selected"],activeforeground=p["selected_ink"])
        for label in self.values:
            self.menu.add_radiobutton(label=label,value=label,variable=self.var,command=self.change or (lambda:None))
        self.menu.tk_popup(self.winfo_rootx(),self.winfo_rooty()+self.winfo_height())
    def draw(self,e=None):
        if not self.p:return
        if e and e.type in (tk.EventType.Enter,tk.EventType.Leave):self.hover=e.type==tk.EventType.Enter
        p=self.p
        w,h=self.winfo_width(),self.winfo_height()
        if w<5:return
        y=h//2
        bg=p["base"] if self.mark=="queue" else p["surface"]
        self.configure(bg=bg)
        self.delete("all")
        self.create_rectangle(0,0,w-1,h-1,fill=p["hover"] if self.hover else bg,
            outline=p["focus"] if self.focus_get()==self else p["border"] if self.mark=="queue" else bg)
        icon(self,self.mark,6,y-8,16,p["muted"])
        label=self.var.get()
        if self.mark=="queue" and label==tr("Усі"):label=tr("Усі записи")
        if self.mark=="monitor" and label==tr("Найкраща доступна"):label=tr("Найкраща")
        if self.mark=="folder" and " · " in label:label=tr("Диск і Telegram")
        self.create_text(29,y,anchor="w",text=shorten(label,self.face,w-51),font=self.face,fill=p["ink"])
        self.create_line(w-17,y-2,w-13,y+2,w-9,y-2,fill=p["muted"],width=1)



class Studio(Transport):
    def _theme_picker(self,parent):
        def switch():
            self.theme_mode.set("light" if self.active_theme=="dark" else "dark")
            self._choose_theme()
        self.theme_picker=Glyph(parent,"theme",switch,40,40)
        self.theme_picker.grid(row=0,column=3,padx=(8,6))

    def _open_compose(self,source):
        self._close_queue()
        win=self.composer
        self._select_source(source)
        root=self.root
        root.update_idletasks()
        w=min(640 if source=="file" else 888,root.winfo_screenwidth()-56,max(680,root.winfo_width()-52))
        h=min(452 if source=="file" else 492,root.winfo_screenheight()-100,max(396,root.winfo_height()-84))
        x=max(0,min(root.winfo_screenwidth()-w-12,root.winfo_rootx()+(root.winfo_width()-w)//2))
        y=max(36,min(root.winfo_screenheight()-h-54,root.winfo_rooty()+(root.winfo_height()-h)//2))
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.minsize(min(w,600),min(h,345))
        win.deiconify()
        win.lift()
        win.grab_set()
        (self.file_button if source=="file" else self.url_entry).focus_set()

    def _dismiss_compose(self):
        if self.composer.state()!="withdrawn":
            self.composer.grab_release()
            self.composer.withdraw()
            (self.disk_button if self.compose_source=="file" else self.quick_url).focus_set()
            self._sync_quick()

    def _quick_send(self, event=None):
        self._open_compose("twitch")
        return "break"

    def _quick_file(self):
        self._open_compose("file")

    def _quick_storage(self):
        self._show_page(2)
        self.settings_section(tr("Збереження"))

    def _quick_mode(self, event=None):
        self.vod_clip.set(self.quick_mode.current()==1)
        self._sync_compose()
        if self.vod_clip.get():
            self._add_vod()

    def _sync_quick(self):
        if not hasattr(self,"quick_mode") or not self.quick_mode.winfo_exists():
            return
        self.quick_mode.current(int(self.vod_clip.get()))
        self.quick_quality.values=self.quality_picker.cget("values")
        self.quick_hint.configure(text=self.vod_status.get())

    def _sort_change(self, event=None):
        self._filter_library(self.library_filter.get())

    def _build_deck(self,page,entry_cls,family):
        page.configure(padding=0)
        deck=self.deck=ttk.Frame(page,padding=(32,16))
        deck.pack(fill="x")
        deck.columnconfigure(1,weight=1)
        self.tape=tk.Canvas(deck,width=175,height=100,bd=0,highlightthickness=0)
        self.tape.grid(row=0,column=0,padx=(0,32))
        self.tape_photo=tape_image(self.tape)
        self.tape.create_image(0,0,anchor="nw",image=self.tape_photo)
        self.tape.create_text(62,36,text="VOD",font=("Impact" if self.is_windows else family,11,"bold"),
                              anchor="w",fill="#242524")
        self.tape.create_text(113,71,text="T-120",font=("Consolas",6,"bold"),anchor="e",fill="#232525")
        form=ttk.Frame(deck)
        form.grid(row=0,column=1,sticky="ew")
        line=ttk.Frame(form)
        line.pack(fill="x")
        ttk.Label(line,text=tr("Нове завантаження"),style="DeckTitle.TLabel").pack(side="left")
        self.disk_button=self._action(line,tr("Файл з диска"),self._quick_file,mark="folder")
        self.disk_button.kind="ghost"
        self.disk_button.pack(side="right")
        self.quick_hint=ttk.Label(line,width=1,anchor="e",style="Hint.TLabel")
        self.quick_hint.pack(side="left",fill="x",expand=True,padx=8)
        inputs=ttk.Frame(form)
        inputs.pack(fill="x",pady=(4,6))
        self.download_button=self._action(inputs,tr("Завантажити"),self._quick_send,True,"download")
        self.download_button.configure(height=46,width=max(172,self.download_button.winfo_reqwidth()+14))
        self.download_button.pack(side="right",padx=(10,0))
        self.quick_url=entry_cls(inputs,textvariable=self.vod_url,width=10,style="Quick.TEntry",font=(family,11))
        self.quick_url.pack(fill="both",expand=True,side="left")
        self.quick_url.bind("<Return>",self._quick_send)
        self.url_placeholder=ttk.Label(self.quick_url,text=tr("Вставте посилання на Twitch VOD"),style="Placeholder.TLabel")
        self.url_placeholder.bind("<Button-1>",lambda _:self.quick_url.focus_set())
        self.url_placeholder.bind("<Button-3>",lambda e:self.quick_url.open_paste_menu(e))
        def hint(*args):
            if self.vod_url.get() or self.quick_url.focus_get()==self.quick_url:
                self.url_placeholder.place_forget()
            else:
                self.url_placeholder.place(x=40,rely=.5,anchor="w")
        self.vod_url.trace_add("write",hint)
        self.quick_url.bind("<FocusIn>",hint)
        self.quick_url.bind("<FocusOut>",hint)
        hint()
        opts=ttk.Frame(form)
        opts.pack(fill="x")
        self.quick_mode=Choice(opts,family,"film",158,(tr("Повний запис"),tr("Уривок")),change=self._quick_mode)
        self.quick_mode.pack(side="left",padx=(0,4))
        self.quick_quality=Choice(opts,family,"monitor",146,variable=self.vod_quality)
        self.quick_quality.pack(side="left")
        self.add_button=Control(opts,tr("Додатково"),self._add_vod,family,kind="ghost",mark="settings",on_surface=True)
        self.add_button.pack(side="right")
        self.quick_dest=Choice(opts,family,"folder",182,variable=self.vod_dest,command=self._quick_storage)
        self.quick_dest.pack(side="left",padx=(4,0))
        self.vod_status.trace_add("write",lambda *_:self._sync_quick())
        self.vod_dest.trace_add("write",lambda *_:self._sync_quick())
        self._sync_compose()
        def fit(e=None):
            available=deck.winfo_width()-(32 if deck.winfo_width()<900 else 64)
            need=sum(b.winfo_reqwidth() for b in (self.quick_quality,self.quick_mode,self.quick_dest,self.add_button))+40
            if available<772:
                self.tape.grid_remove()
            else:
                self.tape.grid()
            if available-(207 if available>=772 else 0)<need-24:
                if self.quick_dest.winfo_manager():
                    self.quick_dest.pack_forget()
            elif not self.quick_dest.winfo_manager():
                self.quick_dest.pack(side="left",padx=(8,0))
        deck.bind("<Configure>",fit)
        self.quick_dest.bind("<Configure>",fit)
        tools=ttk.Frame(page,style="Shell.TFrame")
        tools.pack(fill="x",pady=(16,8),padx=32)
        self.library_title=ttk.Label(tools,text=tr("Бібліотека"),style="LibraryTitle.TLabel")
        self.library_title.pack(side="left")
        self.library_count=ttk.Label(tools,style="Count.TLabel")
        self.library_count.pack(side="left",padx=12)
        self.sort_picker=Order(tools,self._sort_change)
        self.sort_picker.pack(side="right")
        self.compact_filter=Choice(tools,family,"queue",155,tuple(map(tr,("Усі","У черзі","Повні записи","Уривки","З помилкою"))),
                                   self.library_filter,lambda:self._filter_library(self.library_filter.get()))
        self.compact_filter.pack(side="right",padx=(8,8))
        self.filter_buttons=[]
        self.search=tk.StringVar()
        self.search_box=entry_cls(tools,width=19,textvariable=self.search,style="Finder.TEntry")
        self.search_box.pack(side="right")
        self.find_hint=ttk.Label(self.search_box,text=tr("Пошук")+"        /",style="Placeholder.TLabel")
        self.find_icon=tk.Canvas(self.search_box,width=20,height=20,highlightthickness=0,bd=0)
        self.find_icon.place(x=8,rely=.5,anchor="w")
        self.find_icon.bind("<Button-1>",lambda e:self.search_box.focus_set())
        self.link_icon=tk.Canvas(self.quick_url,width=20,height=20,highlightthickness=0,bd=0)
        self.link_icon.place(x=12,rely=.5,anchor="w")
        self.link_icon.bind("<Button-1>",lambda e:self.quick_url.focus_set())
        self.find_hint.bind("<Button-1>",lambda e:self.search_box.focus_set())
        def reveal(*_):
            if self.search.get() or self.search_box.focus_get()==self.search_box:self.find_hint.place_forget()
            else:self.find_hint.place(x=34,rely=.5,anchor="w")
        self.search.trace_add("write",lambda *_:(reveal(),self._render_library()))
        for key in ("<FocusIn>","<FocusOut>"):self.search_box.bind(key,reveal)
        self.search_box.bind("<Escape>",lambda e:self.search.set(""))
        def start_search(e):
            if self.current_page==0 and not isinstance(e.widget,(ttk.Entry,tk.Entry,tk.Text,ttk.Combobox)):
                self.search_box.focus_set()
                return "break"
        self.root.bind("<slash>",start_search)
        reveal()
        self._short_library=None
        def fit_library(event):
            compact=event.height<525 or event.width<900
            if self._short_library==compact:return
            self._short_library=compact
            pad=16 if compact else 32
            deck.configure(padding=(pad,8 if compact else 18))
            tools.pack_configure(padx=pad,pady=(8,4) if compact else (16,8))
            self.library_body.pack_configure(padx=pad)
        page.bind("<Configure>",fit_library)

    def _table_sort(self,rows,records):
        q=self.search.get().strip().casefold()
        mode=self.sort_picker.current()
        def key(k):
            row=rows[k]
            record=records[k]
            if mode==2:
                return row[1].casefold()
            if mode==3:
                raw=record.get("clip_seconds") or record.get("duration_seconds") or record.get("duration") or 0
                if isinstance(raw,(int,float)): return raw
                import re
                parts=re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?",str(raw))
                return sum(int(v or 0)*m for v,m in zip(parts.groups(),(3600,60,1))) if parts else 0
            return row[0] or "9999"
        keys=sorted(rows,key=key,reverse=mode in (0,3))
        return {k:rows[k] for k in keys if not q or q in " ".join((k,*map(str,rows[k][:3]),rows[k][-1])).casefold()}
