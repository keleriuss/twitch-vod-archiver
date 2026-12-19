"""Drawing primitives for the desktop library and its selectable record list."""
import math
import re
import tkinter as tk
from tkinter import font

from PIL import Image, ImageDraw, ImageTk


BUTTON_RADIUS = 4
RASTER_SCALE = 4


def button_height(typeface):
    return max(37, typeface.metrics("linespace") + 14)


def _artwork(canvas, key, render):
    # Tk keeps the image name, so the Canvas must also keep the Python object.
    if not hasattr(canvas, "_artwork"):
        canvas._artwork = {}
    if key not in canvas._artwork:
        canvas._artwork[key] = ImageTk.PhotoImage(render(), master=canvas)
    return canvas._artwork[key]


def _corner(radius, fill, outline, horizontal, vertical):
    scale = RASTER_SCALE
    size = 2 * radius * scale
    image = Image.new("RGBA", (size, size))
    ImageDraw.Draw(image).rounded_rectangle(
        (0, 0, size-1, size-1), radius * scale, fill=fill,
        outline=outline or None, width=scale
    )
    image = image.resize((radius*2, radius*2), Image.Resampling.BOX)
    return image.crop((horizontal*radius, vertical*radius,
                       (horizontal+1)*radius, (vertical+1)*radius))


def rounded(canvas, x, y, right, bottom, radius, fill, outline=""):
    x, y, right, bottom = map(round, (x, y, right, bottom))
    radius = min(radius, (right-x)//2, (bottom-y)//2)
    if radius < 1:
        canvas.create_rectangle(x, y, right, bottom, fill=fill, outline=outline)
        return
    # Only rasterize the curved tiles. The straight sections stay pixel-aligned
    # and resizing a large card reuses the same small set of corner images.
    inset = int(bool(outline))
    edge = outline or fill
    canvas.create_rectangle(x+radius, y, right-radius, bottom, fill=edge, outline="")
    canvas.create_rectangle(x, y+radius, right, bottom-radius, fill=edge, outline="")
    canvas.create_rectangle(x+radius, y+inset, right-radius, bottom-inset, fill=fill, outline="")
    canvas.create_rectangle(x+inset, y+radius, right-inset, bottom-radius, fill=fill, outline="")
    for horizontal, left in enumerate((x, right-radius)):
        for vertical, top in enumerate((y, bottom-radius)):
            key = ("corner", radius, fill, outline, horizontal, vertical)
            image = _artwork(canvas, key, lambda: _corner(radius, fill, outline, horizontal, vertical))
            canvas.create_image(left, top, anchor="nw", image=image)


# Each path uses the same 24-unit grid so the marks keep a consistent stroke.
PATHS = {
    "monitor": [[(2,4),(22,4),(22,17),(2,17),(2,4)],[(12,17),(12,21)],[(7,21),(17,21)]],
    "send": [[(2,10),(22,2),(15,22),(10,14),(2,10)],[(10,14),(22,2)]],
    "globe": [[(12,2),(19,5),(22,12),(19,19),(12,22),(5,19),(2,12),(5,5),(12,2)],[(2,12),(22,12)],[(12,2),(8,9),(8,15),(12,22),(16,15),(16,9),(12,2)]],
    "info": [[(12,2),(19,5),(22,12),(19,19),(12,22),(5,19),(2,12),(5,5),(12,2)],[(12,10),(12,17)],[(12,6),(12,8)]],

    "download": [[(12,2),(12,16)],[(6,10),(12,16),(18,10)],[(3,15),(3,21),(21,21),(21,15)]],
    "heart": [[(12,21),(3,12),(2,8),(3,5),(6,3),(9,3),(12,6),(15,3),(18,3),(21,5),(22,8),(21,12),(12,21)]],
    "star": [[(12,2),(15,9),(22,9),(17,14),(18,21),(12,18),(6,21),(7,14),(2,9),(9,9),(12,2)]],
    "problem": [[(12,2),(23,21),(1,21),(12,2)],[(12,9),(12,15)],[(12,17),(12,19)]],
    "idea": [[(9,18),(9,16),(5,11),(5,7),(8,3),(12,2),(16,3),(19,7),(19,11),(15,16),(15,18),(9,18)],[(9,21),(15,21)]],
    "brand": [[(3,4),(21,4),(21,8),(3,8),(3,4)],[(5,12),(19,12),(19,15),(5,15),(5,12)],[(8,19),(16,19)]],
    "library": [[(3,4),(7,4),(7,20),(3,20),(3,4)],[(10,4),(13,4),(13,20),(10,20),(10,4)],[(15,5),(18,4),(22,19),(19,20),(15,5)]],
    "queue": [[(3,6),(21,6)],[(3,12),(16,12)],[(3,18),(11,18)]],
    "schedule": [[(3,6),(21,6),(21,21),(3,21),(3,6)],[(7,2),(7,9)],[(17,2),(17,9)],[(3,11),(21,11)]],
    "settings": [[(2,6),(22,6)],[(8,3),(8,9)],[(2,12),(22,12)],[(16,9),(16,15)],[(2,18),(22,18)],[(7,15),(7,21)]],
    "log": [[(5,3),(19,3),(19,21),(5,21),(5,3)],[(8,8),(16,8)],[(8,12),(16,12)],[(8,16),(13,16)]],
    "film": [[(2,4),(22,4),(22,20),(2,20),(2,4)],[(7,4),(7,20)],[(17,4),(17,20)],[(2,10),(7,10)],[(17,10),(22,10)]],
    "plus": [[(12,3),(12,21)],[(3,12),(21,12)]],
    "play": [[(5,4),(20,12),(5,20),(5,4)]],
    "clock": [[(12,6),(12,12),(16,14)]],
    "refresh": [[(20,3),(20,9),(14,9)]],
    "minimize": [[(4,12),(20,12)]],
    "maximize": [[(5,5),(19,5),(19,19),(5,19),(5,5)]],
    "close": [[(4,4),(20,20)],[(20,4),(4,20)]],
    "folder": [[(2,6),(9,6),(12,9),(22,9),(22,20),(2,20),(2,6)]],
}


def _icon_image(name, size, color):
    scale = RASTER_SCALE
    image = Image.new("RGBA", (size*scale, size*scale))
    drawing = ImageDraw.Draw(image)
    width = round(scale * max(1, size/14))
    if name in ("clock", "refresh"):
        inset = round(size * scale * .09)
        bounds = (inset, inset, size*scale-inset, size*scale-inset)
        drawing.arc(bounds, 0 if name == "clock" else 24, 360 if name == "clock" else 340,
                    fill=color, width=width)
    for path in PATHS[name]:
        points = [(round(a*size*scale/24), round(b*size*scale/24)) for a,b in path]
        drawing.line(points, fill=color, width=width, joint="curve")
    return image.resize((size, size), Image.Resampling.BOX)


def icon(canvas, name, x, y, size, color):
    image = _artwork(canvas, ("icon", name, size, color), lambda: _icon_image(name, size, color))
    canvas.create_image(round(x), round(y), anchor="nw", image=image)


class ButtonSkin:
    """Stretch the center of a themed image without distorting the corners."""
    def __init__(self, root, style):
        self.images = {}
        size = 2 * BUTTON_RADIUS + 2
        for variant in ("standard", "primary", "caption"):
            images = {state: ImageTk.PhotoImage("RGBA", (size, size), master=root)
                      for state in ("normal", "disabled", "pressed", "focus", "active")}
            self.images[variant] = images
            element = f"Archiver.{variant}.button"
            style.element_create(element, "image", images["normal"],
                                 *[(state, image) for state, image in images.items() if state != "normal"],
                                 border=BUTTON_RADIUS, padding=0, sticky="nsew")
            style.layout({"standard":"TButton", "primary":"Primary.TButton", "caption":"Caption.TButton"}[variant], [
                (element, {"sticky":"nsew", "children":[
                    ("Button.padding", {"sticky":"nsew", "children":[("Button.label", {"sticky":"nsew"})]})
                ]})
            ])
        self.caption_icons = {mark: ImageTk.PhotoImage("RGBA", (18, 18), master=root)
                              for mark in ("minimize", "maximize", "close")}
        self.clock = ImageTk.PhotoImage("RGBA", (18, 18), master=root)
        self.switches = [ImageTk.PhotoImage("RGBA", (46, 26), master=root) for _ in range(2)]
        style.layout("Switch.TButton", [
            ("Button.focus", {"children": [("Button.label", {"sticky": "nswe"})]})
        ])

    def theme(self, p):
        colors = {
            "standard": ((p["control"], p["border"]), (p["surface"], p["border"]),
                         (p["selected"], p["focus"]), (p["hover"], p["focus"]), (p["hover"], p["border"])),
            "primary": ((p["accent"], p["accent"]), (p["surface"], p["border"]),
                        (p["focus"], p["ink"]), (p["accent"], p["ink"]), (p["focus"], p["focus"])),
            "caption": ((p["nav"], p["nav"]), (p["nav"], p["nav"]),
                        (p["selected"], p["focus"]), (p["hover"], p["focus"]), (p["hover"], p["hover"])),
        }
        size = 2 * BUTTON_RADIUS + 2
        large = size * RASTER_SCALE
        for variant, states in self.images.items():
            for photo, (fill, border) in zip(states.values(), colors[variant]):
                image = Image.new("RGBA", (large, large))
                ImageDraw.Draw(image).rounded_rectangle(
                    (0, 0, large-1, large-1), BUTTON_RADIUS * RASTER_SCALE,
                    fill=fill, outline=border, width=RASTER_SCALE)
                photo.paste(image.resize((size, size), Image.Resampling.BOX))
        for mark, image in self.caption_icons.items():
            image.paste(_icon_image(mark, 18, p["ink"]))
        self.clock.paste(_icon_image("clock", 18, p["muted"]))
        scale = RASTER_SCALE
        for enabled, photo in enumerate(self.switches):
            image = Image.new("RGBA", (46 * scale, 26 * scale))
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle((0, 0, image.width-1, image.height-1), 13 * scale,
                                   fill=p["accent"] if enabled else p["muted"])
            x = 23 if enabled else 3
            draw.ellipse((x*scale, 3*scale, (x+20)*scale-1, 23*scale-1), fill=p["surface"])
            photo.paste(image.resize((46, 26), Image.Resampling.LANCZOS))


class Surface(tk.Canvas):
    """Rounded outer edge around child widgets laid out with grid."""
    def __init__(self, master, **kwargs):
        super().__init__(master, highlightthickness=0, borderwidth=0, **kwargs)
        self.colors = None
        self.bind("<Configure>", self.paint)

    def theme(self, background, fill, edge):
        self.colors = fill, edge
        self.configure(bg=background)
        self.paint()

    def paint(self, event=None):
        self.delete("all")
        if self.colors and self.winfo_width()>2 and self.winfo_height()>2:
            rounded(self, 1, 1, self.winfo_width()-1, self.winfo_height()-1, 10, *self.colors)


class Control(tk.Canvas):
    def __init__(self, master, label, command, family, *, mark=None, kind="nav", on_surface=False):
        self.on_surface = on_surface
        self.mark, self.kind, self.label, self.command = mark, kind, label, command
        self.typeface = font.Font(master, family=family, size=10, weight="bold" if kind=="primary" else "normal")
        width = self.typeface.measure(label) + (41 if mark else 22)
        height = button_height(self.typeface) + (6 if kind in ("nav", "filter") else 0)
        super().__init__(master, width=width, height=height, takefocus=True,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.selected = self.hover = False
        self.palette = None
        self.bind("<Button-1>", lambda e: self.focus_set())
        self.bind("<ButtonRelease-1>", self.release)
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda e: self.invoke())
        for key in ("<Configure>","<FocusIn>","<FocusOut>","<Enter>","<Leave>"):
            self.bind(key, self.paint)

    def release(self,event):
        if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.invoke()

    def invoke(self):
        self.command()
        return "break"

    def paint(self,event=None):
        if not self.palette:
            return
        if event and event.type in (tk.EventType.Enter, tk.EventType.Leave):
            self.hover = event.type == tk.EventType.Enter
        p = self.palette
        bg = p["surface"] if self.on_surface or self.kind in ("nav","outline") else p["base"]
        fill = p["selected"] if self.selected else p["hover"] if self.hover else bg
        ink = p["accent"] if self.selected else p["ink"] if self.kind=="outline" else p["muted"]
        edge = p["border"] if self.kind in ("filter","outline") else fill
        if self.selected and self.kind=="filter":
            edge = p["accent"]
        if self.kind=="nav":
            fill=edge=p["hover"] if self.hover else bg
            ink=p["accent"] if self.selected else p["ink"]
        if self.kind=="ghost":ink=p["ink"]
        if self.kind=="side":
            edge=fill
            ink=p["accent"] if self.selected else p["ink"]
        if self.kind=="primary":
            fill, ink, edge = p["key_hover"] if self.hover else p["key"],"#1B160E",p["key"]
        self.configure(bg=bg)
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w<4 or h<4: return
        rounded(self,1,1,w-1,h-1,BUTTON_RADIUS,fill,
                p["focus"] if self.focus_get()==self else edge)
        if self.kind=="nav" and self.selected:
            self.create_rectangle(3,h-3,w-3,h,outline="",fill=p["accent"])
        if self.mark: icon(self,self.mark,10,(h-16)/2,16,ink)
        self.create_text(33 if self.mark else w/2,h/2,anchor="w" if self.mark else "center",
                         text=self.label,font=self.typeface,fill=ink)


from recording import duration_text


class RecordList(tk.Canvas):
    """Draw only visible rows, including when a saved library has thousands of VODs."""
    row_height = 68

    def __init__(self, parent, family, on_select):
        super().__init__(parent, bd=0, highlightthickness=0, width=1, height=1, takefocus=True)
        self.on_select = on_select
        self.expanded = None
        self.active = (None,None)
        self.head_height = 28
        self.detail_height = 0
        self.holder=tk.Frame(self,bd=0,highlightthickness=0)
        self.holder.bind("<Configure>",self._resize_panel)
        self.window=self.create_window(0,0,anchor="nw",window=self.holder,state="hidden")
        self.bind("<Return>",lambda e:self.toggle())
        self.bind("<space>",lambda e:self.toggle())
        self.mono=font.Font(parent,family="Consolas",size=10)
        self._cache={}
        self._outstanding=set()
        self._receiver=None
        self.row_height=66
        self.rows = {}
        self.keys = []
        self.current = None
        self.palette = None
        self.title_font = font.Font(parent, family=family, size=10, weight="bold")
        self.meta_font = font.Font(parent, family=family, size=9)
        self.bind("<Configure>", self.paint)
        self.bind("<Button-1>", self.click)
        for event, direction in (("<Up>",-1),("<Down>",1),("<Prior>",-5),("<Next>",5)):
            self.bind(event, lambda e, d=direction: self.move_selection(d))
        self.bind("<Home>",lambda e:self.move_selection(-len(self.keys)))
        self.bind("<End>",lambda e:self.move_selection(len(self.keys)))
        self.bind("<MouseWheel>",lambda e:self.scroll(-1 if e.delta>0 else 1))
        self.bind("<Button-4>",lambda e:self.scroll(-1))
        self.bind("<Button-5>",lambda e:self.scroll(1))
        self.bind("<FocusIn>", self.paint)
        self.bind("<FocusOut>", self.paint)

    def scroll(self, direction):
        self.yview_scroll(direction*44,"units")
        self.paint()
        return "break"

    def selection(self):
        return (self.current,) if self.current is not None else ()

    def get_children(self):
        return tuple(self.keys)

    def attach(self, root, directory):
        self.root_path,self.directory=root,directory
        self.column_header=tk.Canvas(self.master,highlightthickness=0,bd=0,height=self.head_height,width=1)
        self.column_header.pack(fill="x",before=self)
        self.column_header.bind("<Configure>",self.paint)
        self.bind("<Map>",self.paint,add="+")

    def _resize_panel(self,event=None):
        if not self.winfo_exists(): return
        value=self.holder.winfo_reqheight() if self.expanded else 0
        if value!=self.detail_height:
            self.detail_height=value
            self.paint()
            if self.expanded and self.winfo_ismapped():
                self.winfo_toplevel().after_idle(self._reveal)

    def activity(self, key, percent):
        if self.active!=(key,percent):
            self.active=(key,percent)
            self.paint()

    def set_rows(self,rows):
        self.rows=rows
        self.keys=list(rows)
        if self.current not in rows:
            self.current=next(iter(rows),None)
            self.expanded=None
            self.yview_moveto(0)
        self._resize_panel()
        self.paint()

    def _top(self,index):
        return index*self.row_height+(self.detail_height if self.expanded and index>self.keys.index(self.expanded) else 0)

    def _index(self,y):
        if self.expanded and y>=self.row_height*(self.keys.index(self.expanded)+1):
            y-=self.detail_height
        return max(0,int(y//self.row_height))

    def click(self,event):
        self.focus_set()
        index=self._index(self.canvasy(event.y))
        if index<len(self.keys):self.select(index)

    def toggle(self):
        if self.current is not None:self.select(self.keys.index(self.current))
        return "break"

    def select(self,index):
        key=self.keys[index]
        self.expanded=None if self.expanded==key else key
        self.current=key
        self.on_select()
        self._resize_panel()
        self.paint()
        if self.winfo_ismapped(): self.winfo_toplevel().after_idle(self._reveal)

    def _reveal(self):
        if not self.winfo_exists() or self.current not in self.rows:return
        self._resize_panel()
        pos=self._top(self.keys.index(self.current))
        y=self.canvasy(0)
        h=self.winfo_height()
        bottom=pos+self.row_height+self.detail_height
        if pos<y or bottom>y+h:
            offset=pos if pos<y else max(0,min(pos,bottom-h))
            self.yview_moveto(offset/max(1,len(self.keys)*self.row_height+self.detail_height))
            self.paint()

    def move_selection(self,delta):
        if self.current is None:return "break"
        n=max(0,min(len(self.keys)-1,self.keys.index(self.current)+delta))
        if self.expanded:self.expanded=self.keys[n]
        self.current=self.keys[n]
        self.on_select()
        self.paint()
        if self.winfo_ismapped(): self.winfo_toplevel().after_idle(self._reveal)
        return "break"

    def _preview(self,path):
        # Decode only actual archived local files, never remote URLs or arbitrary playlist inputs.
        if not isinstance(path,str) or not path or not hasattr(self,"directory"):return None,None
        import os,queue,threading
        from pathlib import Path
        name=Path(path)
        folder=self.directory()
        key=(folder,path)
        if key in self._cache:return self._cache[key]
        if (key in self._outstanding or len(self._outstanding)>=2 or (not self.winfo_ismapped() and not getattr(self,"web_preview",False))
                or name.suffix.lower() not in (".mp4",".mkv",".ts",".webm") or not name.is_absolute()
                or name.parent!=Path(folder) or name.drive.startswith(chr(92))):return None,None
        if self._receiver is None:self._receiver=queue.Queue()
        out=self._receiver
        binary=self.root_path/"bin"/("ffmpeg.exe" if os.name=="nt" else "ffmpeg")
        def decode():
            import subprocess
            pixels=size=None
            try:
                target=name.resolve(strict=True)
                if target!=Path(folder).resolve(strict=True)/name.name or not target.is_file():return
                size=target.stat().st_size
                if not size or not binary.is_file():return
                proc=subprocess.run([str(binary),"-nostdin","-v","error","-protocol_whitelist","file",
                    "-format_whitelist","mov,matroska,webm,mpegts","-threads","1","-ss","1","-i",str(target),
                    "-an","-sn","-frames:v","1","-vf","scale=88:50:force_original_aspect_ratio=decrease,pad=88:50:(ow-iw)/2:(oh-ih)/2",
                    "-pix_fmt","rgb24","-f","rawvideo","pipe:1"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    timeout=5,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                if len(proc.stdout)==88*50*3:pixels=proc.stdout
            except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):pass
            finally:out.put((key,pixels,size))
        if not self._outstanding:self.after(100,self._drain)
        self._outstanding.add(key)
        threading.Thread(target=decode,daemon=True).start()
        return None,None

    def _drain(self):
        changed=False
        while not self._receiver.empty():
            k,raw,size=self._receiver.get_nowait()
            self._outstanding.discard(k)
            image=ImageTk.PhotoImage(Image.frombytes("RGB",(88,50),raw),master=self) if raw else None
            self._cache[k]=(image,size)
            if len(self._cache)>96:self._cache.pop(next(iter(self._cache)))
            changed=True
        if self._outstanding:self.after(100,self._drain)
        if changed:self.paint()

    def paint(self,event=None):
        from ui_language import tr
        p=self.palette
        if not p or not hasattr(self,"window"):return
        self.delete("record")
        w=self.winfo_width()
        if w<6:return
        h=self.row_height
        self.configure(bg=p["base"],scrollregion=(0,0,1,len(self.keys)*h+self.detail_height),yscrollincrement=1)
        self.holder.configure(bg=p["base"])
        if self.expanded:
            self.itemconfigure(self.window,width=w,state="normal")
            self.coords(self.window,0,(self.keys.index(self.expanded)+1)*h)
        else:self.itemconfigure(self.window,state="hidden")
        wide=w>=820
        first=133 if wide else 105
        state_x=w-(190 if wide else 155)
        size_x=state_x-95
        duration_x=(size_x if wide else state_x)-max(108,self.meta_font.measure(tr("Тривалість").upper())+20)
        def fit(text,face,limit):
            text=str(text).replace(chr(10)," ")
            if face.measure(text)<=limit:return text
            lo,hi=0,len(text)
            while lo<hi:
                mid=(lo+hi+1)//2
                if face.measure(text[:mid]+"…")<=limit:lo=mid
                else:hi=mid-1
            return text[:lo]+"…"
        if hasattr(self,"column_header"):
            bar=self.column_header
            bar.configure(bg=p["base"])
            bar.delete("all")
            if wide:bar.create_text(4,13,text="№",font=self.meta_font,fill=p["muted"],anchor="w")
            for x,label in [(first,"Запис"),(duration_x,"Тривалість"),(state_x,"Стан")]+([(size_x,"Розмір")] if wide else []):
                bar.create_text(x,13,text=tr(label).upper(),font=self.meta_font,fill=p["muted"],anchor="w")
            bar.create_line(0,27,w,27,fill=p["border"])
        start=self._index(self.canvasy(0))
        end=min(len(self.keys),start+self.winfo_height()//h+3)
        for i in range(start,end):
            key=self.keys[i]
            date,title,status,path,parts,subtitle=self.rows[key]
            y=self._top(i)
            selected=key==self.expanded
            bg=p["selected"] if selected else p["base"]
            self.create_rectangle(0,y,w,y+h,fill=bg,outline="",tags="record")
            self.create_line(0,y+h-1,w,y+h-1,fill=p["border"],tags="record")
            def text(x,dy,t,f=None,color=None,anchor="w"):
                self.create_text(x,y+dy,text=t,anchor=anchor,font=f or self.meta_font,fill=color or p["ink"],tags="record")
            if wide:text(4,h/2,f"{i+1:02}",self.mono,color=p["muted"])
            x=first-100
            image,size=self._preview(path)
            if image:self.create_image(x,y+8,image=image,anchor="nw",tags="record")
            else:
                self.create_rectangle(x,y+8,x+88,y+58,fill=p["control"],outline=p["border"],tags="record")
                self.create_polygon(x+36,y+23,x+36,y+43,x+53,y+33,fill=p["accent"],tags="record")
                for k in range(4):
                    for xx in (x+4,x+79):
                        self.create_rectangle(xx,y+13+k*11,xx+5,y+18+k*11,fill=p["border"],outline="",tags="record")
            kind,_,length=subtitle.partition(" · ")
            limit=duration_x-first-12
            text(first,22,fit(title,self.title_font,limit),self.title_font)
            text(first,44,fit("  ·  ".join(x for x in (date,kind) if x),self.meta_font,limit),color=p["muted"])
            text(duration_x,h/2,length or "—",self.mono)
            if wide:
                shown=(("%.2f "%(size/1073741824)+tr("ГБ")) if size>=1073741824 else ("%.0f "%(size/1048576)+tr("МБ"))) if size else "—"
                text(size_x,h/2,shown,color=p["muted"])
            color=p["muted"]
            if status in map(tr,("Завершено","Лише на диск","Уривок надіслано")):color=p["ok"]
            elif status in map(tr,("Помилка","Непридатний","Недоступний","Потрібен доступ")):color=p["error"]
            elif key==self.active[0]:
                color=p["accent"]
                status=tr("Працює")+(f" {self.active[1]}%" if self.active[1] is not None else "")
            cx,cy=state_x+7,y+h//2
            def stroke(*pts):
                self.create_line(*pts,fill=color,width=1.5,tags="record")
            if key==self.active[0]:
                stroke(cx,cy-7,cx,cy+2)
                stroke(cx-4,cy-1,cx,cy+3,cx+4,cy-1)
                stroke(cx-6,cy+3,cx-6,cy+6,cx+6,cy+6,cx+6,cy+3)
            else:
                self.create_oval(cx-7,cy-7,cx+7,cy+7,outline=color,tags="record")
                if color==p["ok"]:stroke(cx-4,cy,cx-1,cy+3,cx+4,cy-3)
                elif color==p["error"]:
                    stroke(cx,cy-4,cx,cy+1)
                    stroke(cx,cy+3,cx,cy+4)
                elif status==tr("Зупинено"):
                    for dx in (-2,2):stroke(cx+dx,cy-3,cx+dx,cy+3)
                else:stroke(cx,cy-4,cx,cy,cx+3,cy+1)
            text(state_x+22,h/2,fit(status,self.meta_font,w-state_x-46),color=color)
            m=-1 if selected else 1
            self.create_line(w-20,y+33-2*m,w-15,y+33+3*m,w-10,y+33-2*m,width=2,fill=p["muted"],tags="record")
            if key==self.current and self.focus_get()==self:
                self.create_rectangle(1,y+1,w-2,y+h-2,outline=p["focus"],dash=(2,3),tags="record")
