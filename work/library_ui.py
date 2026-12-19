"""Drawing primitives for the desktop library and its selectable record list."""
import math
import re
import tkinter as tk
from tkinter import font

from PIL import Image, ImageDraw, ImageTk


BUTTON_RADIUS = 7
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
            "caption": ((p["surface"], p["surface"]), (p["surface"], p["surface"]),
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
        if self.kind=="primary":
            fill, ink, edge = p["focus"] if self.hover else p["accent"],p["surface"],p["accent"]
        self.configure(bg=bg)
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w<4 or h<4: return
        rounded(self,1,1,w-1,h-1,BUTTON_RADIUS,fill,
                p["focus"] if self.focus_get()==self else edge)
        if self.mark: icon(self,self.mark,10,(h-16)/2,16,ink)
        self.create_text(33 if self.mark else w/2,h/2,anchor="w" if self.mark else "center",
                         text=self.label,font=self.typeface,fill=ink)


def duration_text(entry, clip):
    seconds = entry.get("clip_seconds")
    if seconds is None and not clip:
        raw = str(entry.get("duration") or "")
        m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?",raw)
        if raw and m:
            h, minute, sec = (int(n or 0) for n in m.groups())
            seconds = h*3600+minute*60+sec
    if isinstance(seconds,(int,float)) and math.isfinite(seconds) and seconds>=0:
        h, rem = divmod(int(seconds),3600)
        return f"{h:02}:{rem//60:02}:{rem%60:02}"
    return ""


class RecordList(tk.Canvas):
    """Draw only visible rows, including when a saved library has thousands of VODs."""
    row_height = 68

    def __init__(self, parent, family, on_select):
        super().__init__(parent, bd=0, highlightthickness=0, width=1, height=1, takefocus=True)
        self.on_select = on_select
        self.rows = {}
        self.keys = []
        self.current = None
        self.palette = None
        self.title_font = font.Font(parent, family=family, size=11, weight="bold")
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
        self.yview_scroll(direction,"units")
        self.paint()
        return "break"

    def selection(self):
        return (self.current,) if self.current is not None else ()

    def get_children(self):
        return tuple(self.keys)

    def set_rows(self, rows):
        self.rows = rows
        self.keys = list(rows)
        if self.current not in rows:
            self.current = next(iter(rows),None)
            self.yview_moveto(0)
        self.configure(scrollregion=(0,0,1,len(rows)*self.row_height),yscrollincrement=self.row_height)
        self.paint()

    def click(self,event):
        self.focus_set()
        index=int(self.canvasy(event.y)//self.row_height)
        if 0<=index<len(self.keys):
            self.select(index)

    def select(self,index):
        self.current=self.keys[index]
        self.paint()
        self.on_select()

    def move_selection(self,delta):
        if self.current is None: return "break"
        index=max(0,min(len(self.keys)-1,self.keys.index(self.current)+delta))
        top=index*self.row_height
        start=self.canvasy(0)
        if top<start or top+self.row_height>start+self.winfo_height():
            offset=top if top<start else top+self.row_height-self.winfo_height()
            self.yview_moveto(max(0,offset)/(len(self.keys)*self.row_height))
        self.select(index)
        return "break"

    def paint(self,event=None):
        p=self.palette
        self.delete("all")
        if not p: return
        self.configure(bg=p["base"])
        w=self.winfo_width()
        if w<6: return
        h=self.row_height
        start=max(0,int(self.canvasy(0)//h))
        end=min(len(self.keys), start+self.winfo_height()//h+3)
        for i in range(start,end):
            key=self.keys[i]
            date,title,status,_,_,subtitle=self.rows[key]
            y=i*h
            chosen=key==self.current
            bg=p["selected"] if chosen else p["base"]
            self.create_rectangle(0,y,w,y+h, fill=bg, outline="")
            self.create_line(0,y+h-1,w,y+h-1,fill=p["border"])
            if chosen: self.create_rectangle(0,y,3,y+h, fill=p["focus"],outline="")
            date=date[8:10]+"."+date[5:7] if len(date)>=10 else "—"
            self.create_text(9,y+h/2,text=date,anchor="w",font=self.meta_font,fill=p["accent"] if chosen else p["muted"])
            badge=self.meta_font.measure(status)+16
            left=w-8-badge
            rounded(self,left,y+21,w-8,y+46,5,bg,p["border"])
            self.create_text(left+badge/2,y+33,text=status,font=self.meta_font,fill=p["ink"])
            available=max(5,left-71)
            if self.title_font.measure(title)>available:
                low,high=0,len(title)
                while low<high:
                    mid=(low+high+1)//2
                    if self.title_font.measure(title[:mid]+"…")<=available: low=mid
                    else: high=mid-1
                title=title[:low]+"…"
            self.create_text(60,y+23,text=title,anchor="w",font=self.title_font,fill=p["ink"])
            self.create_text(60,y+45,text=subtitle,anchor="w",font=self.meta_font,fill=p["muted"])
            if chosen and self.focus_get()==self:
                self.create_rectangle(2,y+1,w-2,y+h-2,outline=p["focus"],dash=(2,3))

