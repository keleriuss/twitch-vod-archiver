"""Tk interface retained for the Linux application."""
from __future__ import annotations

import os
import re
import sys
import time
import threading
import queue
import subprocess
import webbrowser
import tkinter as tk
from tkinter import filedialog, font, messagebox, simpledialog, ttk
from pathlib import Path
from datetime import datetime

import app as api
import about, updater, connection_help
from ui_language import tr, select_language, display_saved_message
from library_ui import ButtonSkin, Control, RecordList, Surface, button_height, duration_text, icon, rounded
from studio_ui import Studio, stripe_logo

from app import (Controller, DEFAULTS, WINDOWS, THEMES, VERSION, BUILD, FIELDS, BOOLEAN_FIELDS,
                 PRIVATE_FIELDS, HIDDEN_PROCESS, windows_uses_dark_theme, version_label, clip_range, time_fields_value, validate)

UI_FONT = "Segoe UI" if WINDOWS else "sans-serif"
DISPLAY = "Bahnschrift" if WINDOWS else UI_FONT
MONO = "Consolas" if WINDOWS else "monospace"

def register_type():
    global UI_FONT, DISPLAY, MONO
    if WINDOWS:
        import ctypes
        for folder in (api.ROOT / "_internal" / "type", api.ROOT / "desktop" / "view" / "assets" / "type"):
            if not folder.is_dir(): continue
            for filename, name, target in (("Manrope","Manrope","UI_FONT"),("Oswald","Oswald","DISPLAY"),("PlexMono","IBM Plex Mono","MONO")):
                if ctypes.windll.gdi32.AddFontResourceExW(str(folder / (filename+".ttf")),16,None):
                    globals()[target]=name
            break

PALETTES = {
    "light": dict(nav="#FFFFFF",surface="#FFFFFF",base="#F5F6F6",ink="#1C1E20",muted="#565E62",
                  accent="#925000",focus="#814500",field="#FFFFFF",border="#CFD3D5",
                  control="#F5F6F6",hover="#E4E8EA",selected="#F8EDDB",selected_ink="#653400",
                  disabled="#74787B",ok="#276A43",error="#AD352A",key="#EFB34C",key_hover="#FFC967"),
    "dark": dict(nav="#111213",surface="#202122",base="#151617",ink="#F0EFEB",muted="#B6B7B5",
                 accent="#F2B950",focus="#EFB34C",field="#131415",border="#424446",
                 control="#292B2C",hover="#303235",selected="#382E1E",selected_ink="#FFE1A9",
                 disabled="#929391",ok="#94C9A2",error="#FF9285",key="#EFB34C",key_hover="#FFC967"),
}


def update_window_caption(window: tk.Tk, dark: bool) -> None:
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes
    try:
        get_parent = ctypes.windll.user32.GetParent
        get_parent.argtypes = [wintypes.HWND]
        get_parent.restype = wintypes.HWND
        hwnd = get_parent(window.winfo_id()) or window.winfo_id()
        attr = ctypes.windll.dwmapi.DwmSetWindowAttribute
        attr.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        for key, value in ((20, int(dark)), (35, 0x2B2420 if dark else 0xEDF3F6),
                           (36, 0xEAF0F2 if dark else 0x1F272B)):
            data = wintypes.DWORD(value)
            attr(hwnd, key, ctypes.byref(data), ctypes.sizeof(data))
    except (AttributeError, OSError, tk.TclError):
        pass


def integrate_window_frame(root, header, drag_widgets, close, *, close_only=False):
    """Keep native dragging, and the resize frame for the main window only."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.windll.user32
    user.GetParent.argtypes = [wintypes.HWND]
    user.GetParent.restype = wintypes.HWND
    root.update_idletasks()
    hwnd = user.GetParent(root.winfo_id())
    def trim(event=None):
        if event is not None and event.widget != root:
            return
        style = user.GetWindowLongW(hwnd, -16)
        # WS_THICKFRAME leaves a system-coloured strip above a captionless window.
        remove = 0x00C00000 | (0x00040000 if close_only else 0)
        if style & remove:
            user.SetWindowLongW(hwnd, -16, style & ~remove)
            user.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x37)
    root.bind("<Map>", trim)
    root.after_idle(trim)
    def maximize(event=None):
        user.ShowWindow(hwnd, 9 if user.IsZoomed(hwnd) else 3)
        return "break"
    def move(event):
        user.ReleaseCapture()
        user.PostMessageW(hwnd, 0x00A1, 2, (event.x_root & 0xffff) | ((event.y_root & 0xffff) << 16))
        return "break"
    for widget in drag_widgets:
        widget.bind("<B1-Motion>", move)
        if not close_only:
            widget.bind("<Double-Button-1>", maximize)
    controls = ttk.Frame(header,style="Nav.TFrame")
    for mark, title, callback in (("minimize", tr('Згорнути'), root.iconify),
                                  ("maximize", tr('Розгорнути або відновити'), maximize),
                                  ("close", tr('Закрити'), close)):
        if close_only and mark != "close":
            continue
        b = ttk.Button(controls, text=title, command=callback, style="Caption.TButton", compound="image")
        b.caption_mark = mark
        b.pack(side="left", padx=1)
    return controls


def theme_dialog(window, body=None):
    style = ttk.Style(window)
    surface = style.lookup("TFrame", "background")
    window.configure(background=surface)
    if body is not None:
        body.configure(background=surface)
    window.after_idle(update_window_caption, window, surface == PALETTES["dark"]["surface"])


class PasteEntry(ttk.Entry):
    def __init__(self, parent, **options):
        super().__init__(parent, **options)
        self.paste_menu = tk.Menu(self, tearoff=False)
        self.paste_menu.add_command(label=tr('Вставити'), command=self.paste)
        self.bind("<Button-3>", self.open_paste_menu)
        if WINDOWS:
            self.bind("<Control-KeyPress>", self.paste_shortcut)

    def paste(self):
        self.event_generate("<<Paste>>")

    def open_paste_menu(self, event):
        if self.instate(("!disabled", "!readonly")):
            self.focus_set()
            try:
                self.paste_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.paste_menu.grab_release()
        return "break"

    def paste_shortcut(self, event):
        if event.keycode == 0x56:  # Windows virtual-key code for V.
            self.paste()
            return "break"


class TextDialog(simpledialog.Dialog):
    def __init__(self, parent, title, prompt, *, secret=False):
        self.prompt = prompt
        self.secret = secret
        super().__init__(parent, title)

    def body(self, master):
        theme_dialog(self, master)
        ttk.Label(master, text=self.prompt).pack(anchor="w")
        self.entry = PasteEntry(master, width=48, show="•" if self.secret else "")
        self.entry.pack(pady=4)
        return self.entry

    def buttonbox(self):
        buttons = ttk.Frame(self)
        buttons.pack(pady=(4, 8))
        ttk.Button(buttons, text=tr('Далі'), command=self.ok, style="Primary.TButton").pack(side="left", padx=4)
        ttk.Button(buttons, text=tr('Скасувати'), command=self.cancel).pack(side="left", padx=4)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def apply(self):
        self.result = self.entry.get()


class NoticeDialog(simpledialog.Dialog):
    def __init__(self, parent, title, message, *, question=False):
        self.message = message
        self.question = question
        super().__init__(parent, title)

    def body(self, master):
        theme_dialog(self, master)
        ttk.Label(master, text=self.message, wraplength=460, justify="left",
                  padding=(12, 10)).pack()

    def buttonbox(self):
        buttons = ttk.Frame(self)
        buttons.pack(pady=(2, 10))
        confirm = ttk.Button(buttons, text=tr('Так') if self.question else tr('Гаразд'), command=self.ok, style="Primary.TButton")
        confirm.pack(side="left", padx=4)
        if self.question:
            ttk.Button(buttons, text=tr('Ні'), command=self.cancel).pack(side="left", padx=4)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        self.initial_focus = confirm

    def apply(self):
        self.result = True


def help_work_area(parent):
    """Use the work area of the monitor containing the app, including secondary screens."""
    if WINDOWS:
        import ctypes
        from ctypes import wintypes
        class MonitorInfo(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                        ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
        user = ctypes.windll.user32
        user.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user.MonitorFromWindow.restype = wintypes.HANDLE
        user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
        monitor = user.MonitorFromWindow(parent.winfo_id(), 2)
        info = MonitorInfo(ctypes.sizeof(MonitorInfo))
        if user.GetMonitorInfoW(monitor, ctypes.byref(info)):
            r = info.work
            return r.left, r.top, r.right, r.bottom
    return 0, 0, parent.winfo_screenwidth(), parent.winfo_screenheight()


class SetupWindow(tk.Toplevel):
    """A movable reference window. The settings form keeps its own focus and input."""
    def __init__(self, app, topic):
        super().__init__(app.root)
        self.withdraw()
        self.transient(app.root)
        self.topic = None
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _: self.destroy())
        self.minsize(360, 190)
        header = ttk.Frame(self, padding=(16, 7, 6, 7))
        header.pack(fill="x")
        self.heading = ttk.Label(header, style="RecordTitle.TLabel")
        self.heading.pack(side="left")
        if WINDOWS:
            controls = integrate_window_frame(self, header, (header, self.heading), self.destroy, close_only=True)
            self.close_button = controls.winfo_children()[0]
            self.close_button.configure(image=app.button_skin.caption_icons["close"])
            controls.pack(side="right")
        ttk.Separator(self).pack(fill="x")
        self.footer = ttk.Frame(self, padding=(16, 6, 16, 14))
        self.link = ttk.Button(self.footer, command=self.open_site, style="Primary.TButton")
        self.link.pack(anchor="w")
        frame = ttk.Frame(self, padding=(16, 12, 12, 6))
        frame.pack(fill="both", expand=True)
        self.body = tk.Text(frame, wrap="word", bd=0, highlightthickness=0, font=(UI_FONT, 10),
                            width=1, height=1, pady=0, cursor="xterm", exportselection=False)
        self.bar = ttk.Scrollbar(frame, command=self.body.yview)
        self.body.configure(yscrollcommand=self._scroll)
        # Keep the wrap width stable if the scrollbar becomes necessary.
        self.body.pack(side="left", fill="both", expand=True, padx=(0, self.bar.winfo_reqwidth()))
        if topic in connection_help.SITES:
            self._guide_width = None
            self.body.bind("<Configure>", self._fit_guide)
        self.body.tag_configure("number", font=(UI_FONT, 10, "bold"))
        self.body.tag_configure("step", lmargin2=font.Font(self, family=UI_FONT, size=10).measure("0.  "), spacing3=8)
        self.body.tag_configure("intro", spacing3=12)
        self.apply_theme(PALETTES[app.active_theme])
        self.show(topic)
        self._position(app.root)
        self.deiconify()

    def _position(self, parent):
        left, top, right, bottom = help_work_area(parent)
        x, y = parent.winfo_rootx(), parent.winfo_rooty()
        edge = x + parent.winfo_width()
        gap = 12
        # Tk sizes the window before the Windows caption is replaced. Reserve the
        # resize frame and caption so that even a short work area fits the footer.
        frame_x, frame_y = (20, 52) if WINDOWS else (16, 48)
        free = max(x - left, right - edge) - 2 * gap - frame_x
        guide = self.topic in connection_help.SITES
        width = min(600 if guide else 450, max(410, free), right-left-2*gap)
        preferred = 550 + (600 - width) if guide else 214
        height = min(preferred, bottom-top-2*gap-frame_y)
        # Use the side with room. When neither fits, leave the start of the fields exposed.
        if right - edge >= width + 2*gap + frame_x or x - left < width + 2*gap + frame_x:
            x = min(edge + gap, right - width - gap - frame_x)
        else:
            x = x - width - gap - frame_x
        y = max(top + gap, min(y, bottom - height - gap - frame_y))
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _fit_guide(self, event=None):
        """Size the guide to the wrapped lines, keeping the site button on screen."""
        if self.body.winfo_width() <= 1 or not self.winfo_ismapped():
            return
        if event and self._guide_width == event.width:
            return
        self._guide_width = self.body.winfo_width()
        text_height = int(self.body.tk.call(self.body, "count", "-update", "-ypixels", "1.0", "end"))
        extra = self.winfo_height() - self.body.winfo_height()
        bottom = help_work_area(self)[3]
        available = bottom - self.winfo_rooty() - 12
        height = max(190, min(extra + text_height, available))
        if height == self.winfo_height():
            return
        if WINDOWS:
            # SetWindowPos sizes the outer window; feeding it the client width
            # shrinks the text on each Configure and triggers another reflow.
            import ctypes
            from ctypes.wintypes import RECT
            user = ctypes.windll.user32
            hwnd = user.GetParent(self.winfo_id())
            outer, client = RECT(), RECT()
            if user.GetWindowRect(hwnd, ctypes.byref(outer)) and user.GetClientRect(hwnd, ctypes.byref(client)):
                frame_height = outer.bottom - outer.top - client.bottom
                user.SetWindowPos(hwnd, 0, 0, 0, outer.right - outer.left, height + frame_height, 0x16)
        else:
            self.geometry(f"{self.winfo_width()}x{height}")

    def _scroll(self, first, last):
        self.bar.set(first, last)
        if float(first) == 0 and float(last) == 1:
            self.bar.place_forget()
        elif not self.bar.winfo_manager():
            self.bar.place(relx=1, rely=0, relheight=1, anchor="ne")

    def apply_theme(self, palette):
        self.configure(background=palette["surface"], highlightthickness=1,
                       highlightcolor=palette["border"], highlightbackground=palette["border"])
        self.body.configure(background=palette["surface"], foreground=palette["ink"],
                            selectbackground=palette["selected"], selectforeground=palette["selected_ink"])
        self.body.tag_configure("number", foreground=palette["accent"])
        self.body.tag_configure("warning", foreground=palette["accent"])
        self.body.tag_configure("intro", foreground=palette["muted"])

    def show(self, topic, *, refresh=False):
        if topic != self.topic or refresh:
            self.topic = topic
            self.body.configure(state="normal")
            self.body.delete("1.0", "end")
            if topic in connection_help.SITES:
                title = tr('Ключі для {0}').format(topic)
                intro, *steps, warning = connection_help.guide(topic)
                self.body.insert("end", intro + "\n", "intro")
                for n, step in enumerate(steps, 1):
                    self.body.insert("end", f"{n}.  ", "number")
                    self.body.insert("end", step + "\n", "step")
                self.body.insert("end", warning, "warning")
                site = "Twitch Developer Console" if topic == "Twitch" else "my.telegram.org"
                self.link.configure(text=tr('Відкрити {0} ↗').format(site))
                self.footer.pack(side="bottom", fill="x", before=self.body.master)
            else:
                title = tr(FIELDS[topic])
                self.body.insert("end", connection_help.hint(topic))
            self.title(title)
            self.heading.configure(text=title)
            self.body.configure(state="disabled")
            self.body.yview_moveto(0)
            if self.winfo_ismapped() and topic in connection_help.SITES:
                self._fit_guide()
        self.lift()

    def open_site(self):
        url = connection_help.SITES[self.topic]
        try:
            if webbrowser.open(url):
                return
        except (webbrowser.Error, OSError):
            pass
        NoticeDialog(self, self.title(), tr('Відкрийте адресу в браузері вручну.\n{0}').format(url))


class ChannelDialog(simpledialog.Dialog):
    def __init__(self, parent, channels, current):
        self.channels, self.current = channels, current
        super().__init__(parent, tr('Вибрати канал'))

    def body(self, master):
        theme_dialog(self, master)
        panel = ttk.Frame(master, padding=(12, 8))
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text=tr('Канали з правом публікації'), style="EntryTitle.TLabel").pack(anchor="w")
        self.caption = ttk.Label(panel, text=tr('Пошук за назвою, @іменем або ID'), style="Hint.TLabel")
        self.caption.pack(anchor="w", pady=(6, 3))
        self.search = tk.StringVar(self)
        entry = PasteEntry(panel, textvariable=self.search)
        entry.pack(fill="x", pady=(0, 6))
        style = ttk.Style(self)
        self.items = tk.Listbox(panel, font=(UI_FONT, 10), width=52, height=8, activestyle="dotbox",
                                exportselection=False, highlightthickness=0, bd=0,
                                bg=style.lookup("TEntry", "fieldbackground"), fg=style.lookup("TLabel", "foreground"),
                                selectbackground=style.lookup(".", "selectbackground"),
                                selectforeground=style.lookup(".", "selectforeground"))
        scroll = ttk.Scrollbar(panel, command=self.items.yview)
        self.items.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.items.pack(fill="both", expand=True)
        self.items.bind("<Double-Button-1>", self.ok)
        self.items.bind("<<ListboxSelect>>", lambda _: self.confirm.state(["!disabled" if self.validate() else "disabled"]))
        entry.bind("<Down>", self.focus_results)
        self.search.trace_add("write", self.filter_rows)
        return entry

    def focus_results(self, _):
        if self.rows:
            self.items.focus_set()
            if not self.items.curselection():
                self.items.selection_set(0)
                self.items.activate(0)
                self.confirm.state(["!disabled"])
        return "break"

    def filter_rows(self, *_):
        query = self.search.get().strip().casefold()
        self.rows = [row for row in self.channels if query in " ".join(row).casefold()]
        self.items.delete(0, "end")
        self.confirm.state(["disabled"])
        self.caption.configure(text=tr('Пошук за назвою, @іменем або ID') if self.rows else tr('Каналів не знайдено'))
        for index, (name, username, channel_id) in enumerate(self.rows):
            self.items.insert("end", f"{username or channel_id}   ·   {name}")
            if self.current and self.current.casefold() in (username.casefold(), channel_id):
                self.items.selection_set(index)
                self.items.activate(index)
                self.items.see(index)
                self.confirm.state(["!disabled"])

    def buttonbox(self):
        frame = ttk.Frame(self)
        frame.pack(fill="x", padx=17, pady=(0, 12))
        self.confirm = ttk.Button(frame, text=tr('Вибрати канал'), command=self.ok, style="Primary.TButton")
        self.confirm.pack(side="left")
        ttk.Button(frame, text=tr('Скасувати'), command=self.cancel).pack(side="right")
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        self.filter_rows()

    def validate(self):
        return bool(self.items.curselection())

    def apply(self):
        _, username, channel_id = self.rows[self.items.curselection()[0]]
        # Keep a matching username intact for resumable uploads already bound to it.
        self.result = self.current if username and username.casefold() == self.current.casefold() else channel_id




class TkApp(Studio, Controller):
    theme_names = THEMES
    is_windows = WINDOWS
    def __init__(self) -> None:
        if WINDOWS:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        try:
            self.data = {**DEFAULTS, **api.read_config()}
        except OSError as exc:
            messagebox.showerror(tr('Налаштування'), str(exc))
            raise SystemExit(2) from None
        register_type()
        self.root = tk.Tk()
        self.root.geometry("1120x732")
        self.root.minsize(720, 540)
        self.language = select_language(self.data.get("language"))
        self.button_skin = None
        self.waiting_jobs = set()
        self._installing = False
        self._startup_offer = False
        self._update_pending = False
        self.launched_jobs = set()
        self.probe_generation = 0
        self.vars: dict[str, tk.StringVar] = {}
        self.process: subprocess.Popen | None = None
        self.log_offset = 0
        self.log_file_id = None
        self.state_mtime = None
        self.state_snapshot = {}
        self.status = tk.StringVar()
        self.status_timer = None
        self.stage = tk.StringVar()
        self.disk_status = tk.StringVar()
        self.schedule_status = tk.StringVar(value=tr('Перевірка…'))
        self.schedule_error = ""
        self.schedule_time = self.data["daily_time"]
        self.linux_schedule_busy = False
        self.telegram_busy = False
        self.help_windows = {}
        mode = self.data["theme"]
        self.theme_mode = tk.StringVar(value=mode if isinstance(mode, str) and mode in THEMES else "system")
        self.theme_label = tk.StringVar()
        self.active_theme = None
        self.library_filter = tk.StringVar(value=tr('Усі'))
        self._library_paths = {}
        self._library_checks = None
        self._library_checking = False
        self._build()
        self.status.trace_add("write", self._sync_status_detail)
        self.saved_settings = self._collect()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.vars["DOWNLOAD_DIR"].trace_add("write", self._queue_disk_refresh)
        self._refresh()
        self.root.after(350, self._check_schedule)

    def _sync_status_detail(self, *_):
        if self.status_timer is not None:
            self.root.after_cancel(self.status_timer)
            self.status_timer = None
        if self.status.get().strip():
            self.status_detail.pack(anchor="w", fill="x",before=self.dock_row)
        else:
            self.status_detail.pack_forget()

    def _build(self) -> None:
        self.root.title(f"Twitch VOD Archiver · {version_label()}")
        outer = ttk.Frame(self.root, padding=0, style="Shell.TFrame")
        self.outer = outer
        outer.pack(fill="both", expand=True)
        self._build_transport(outer, UI_FONT, DISPLAY, MONO)
        self.navigation = tk.Frame(outer)
        self.navigation.pack(fill="x")
        ttk.Separator(outer).pack(fill="x")
        self.page_host = ttk.Frame(outer, style="Shell.TFrame")
        self.page_host.pack(fill="both", expand=True)
        self.caption_controls = []
        self.form_cards = []
        self.form_controls = []
        self.active_display = None
        self.paused_display = None
        self.scroll_bindings = []
        self.form_canvases = []
        history, schedule, settings_page, logs = (
            ttk.Frame(self.page_host, padding=(32,18,32,12), style="Shell.TFrame") for _ in range(4))
        self.composer = tk.Toplevel(self.outer)
        self.composer.withdraw()
        self.composer.transient(self.root)
        self.composer.protocol("WM_DELETE_WINDOW", self._dismiss_compose)
        self.composer.bind("<Escape>", lambda e:self._dismiss_compose())
        compose = ttk.Frame(self.composer,style="Shell.TFrame")
        compose.pack(fill="both",expand=True)
        self.pages = (history, schedule, settings_page, logs, compose)
        self.current_page = 0
        self.nav_buttons = []
        self.brand_mark = tk.Canvas(self.navigation, width=42, height=34, bd=0, highlightthickness=0)
        self.brand_mark.grid(row=0,column=0,padx=(18,8))
        brand = ttk.Frame(self.navigation,style="Nav.TFrame")
        brand.grid(row=0,column=1,sticky="w")
        self.navigation.columnconfigure(1,weight=1)
        self.navigation.columnconfigure(2,weight=1)
        ttk.Label(brand, text="VOD ARCHIVER", style="Brand.TLabel").pack(anchor="w")

        tabs = ((tr('Бібліотека'), "library"), (tr('Розклад'), "schedule"),
                (tr('Налаштування'), "settings"), (tr('Журнал'), "log"))
        nav = ttk.Frame(self.navigation,style="Nav.TFrame")
        nav.grid(row=0,column=2,sticky="e")
        for index, (title, mark) in enumerate(tabs):
            button = Control(nav, title, lambda page=index: self._show_page(page), UI_FONT, mark=None)
            button.pack(side="left", padx=(0, 3))
            self.nav_buttons.append(button)
        self.root.bind("<Control-Tab>", lambda _event: self._cycle_page(1))
        self.root.bind("<Control-Shift-Tab>", lambda _event: self._cycle_page(-1))
        self._theme_picker(self.navigation)
        if WINDOWS:
            controls = integrate_window_frame(self.root, self.navigation,
                        [self.navigation, self.brand_mark, brand, *brand.winfo_children()], self._close)
            self.caption_controls = controls.winfo_children()
            controls.grid(row=0,column=4,padx=(4,6))
            self.compact_header = None
            def fit_header(event):
                compact = event.width < 940
                if (compact,event.width<834) == self.compact_header:return
                self.compact_header=(compact,event.width<834)
                for button in self.nav_buttons:
                    button.configure(width=button.typeface.measure(button.label)+(18 if compact else 34),height=48 if compact else 60)
                    button.paint()
                self.brand_mark.grid_configure(padx=(12 if compact else 32,8))
                brand.grid_remove() if event.width<834 else brand.grid()
                nav.grid(row=0,column=2,columnspan=1,sticky="w" if not compact else "e",padx=0)
                need=sum(b.winfo_reqwidth()+3 for b in self.nav_buttons)+controls.winfo_reqwidth()+125
                if need>event.width:
                    nav.grid(row=1,column=0,columnspan=5,sticky="w",padx=8)
                    brand.grid()
            self.navigation.bind("<Configure>", fit_header)
        self._build_update_notice()
        self._build_settings(settings_page)
        self._build_schedule(schedule)
        self._build_log(logs)
        self._build_compose(compose)
        self._build_library(history)
        self._show_page(0)

    def _choose_language(self, code):
        try:
            api.save_config({**api.read_config(), "language": code})
        except OSError as exc:
            self._notice(tr("Мова"), str(exc))
            return
        if code == self.language:
            return
        self.data.update(self._collect())
        flags = [var.get() for var in (self.vod_clip, self.unmute, self.track, self.skip_full)]
        times = [[var.get() for var in row] for row in self.vod_times]
        file_clip, file_times = self.file_clip.get(), [[var.get() for var in row] for row in self.file_times]
        file_skip, file_url = self.file_skip_full.get(), self.file_vod_url.get()
        url, quality = self.vod_url.get(), self.vod_quality.get()
        previous_best = tr(DEFAULTS["VOD_QUALITY"])
        if self.probe_after:
            self.root.after_cancel(self.probe_after)
        for event, binding in self.scroll_bindings:
            self.root.unbind(event, binding)
        self.status.set("")
        self.outer.destroy()
        self.language = select_language(code)
        for window in self.help_windows.values():
            window.show(window.topic, refresh=True)
        self.library_filter.set(tr("Усі"))
        self.schedule_status.set(tr("Перевірка…"))
        self.active_theme = self.state_mtime = self.log_file_id = None
        self.log_offset = 0
        self._build()
        self.vars["DOWNLOAD_DIR"].trace_add("write", self._queue_disk_refresh)
        for var, value in zip((self.vod_clip, self.unmute, self.track, self.skip_full), flags):
            var.set(value)
        for row, values in zip(self.vod_times, times):
            for var, value in zip(row, values):
                var.set(value)
        self.file_clip.set(file_clip)
        self.file_skip_full.set(file_skip)
        self.file_vod_url.set(file_url)
        for row, values in zip(self.file_times, file_times):
            for var, value in zip(row, values):
                var.set(value)
        self._sync_file_clip()
        self._sync_file_skip()
        self.vod_url.set(url)
        if quality != previous_best:
            self.vod_quality.set(quality)
        self._apply_theme()
        self._refresh_history()
        self._refresh_log()
        self._refresh_disk()
        self._show_page(2)
        self.settings_section(tr("Мова"))
        self._check_schedule()

    def _screen_header(self, page, path, title):
        row=ttk.Frame(page,style="Shell.TFrame")
        row.pack(fill="x",pady=(0,16))
        ttk.Label(row,text=title,style="Page.TLabel").pack(side="left")
        return row

    def _screen_card(self, parent, title, eyebrow=None, *, back=False, setup=False):
        shell = Surface(parent, width=1, height=1)
        self.form_cards.append(shell)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(0, weight=1)
        panel = ttk.Frame(shell, padding=0)
        panel.grid(row=0, column=0, sticky="nsew", padx=16, pady=14)
        if back:
            outer = panel
            outer.columnconfigure(1, weight=1)
            button = self._action(outer, "←", lambda: self._show_page(0))
            button.grid(row=0, column=0, sticky="nw", padx=(0, 12))
            panel = ttk.Frame(outer)
            panel.grid(row=0, column=1, sticky="nsew")
            hint = ttk.Label(outer, text=tr('Назад до бібліотеки'), padding=4, relief="solid")
            def show_hint(_event):
                hint.place(x=0, y=button.winfo_height()+2)
                hint.lift()
            button.bind("<Enter>", show_hint, add="+")
            for event in ("<Leave>", "<Unmap>"):
                button.bind(event, lambda _: hint.place_forget(), add="+")
        heading = panel
        if setup:
            header = ttk.Frame(panel)
            header.pack(fill="x")
            heading = ttk.Frame(header)
            heading.pack(side="left")
            ttk.Button(header, text=tr('Де отримати ключі?'), command=lambda: self._show_help(title)
                       ).pack(side="right", pady=(0, 6))
        if eyebrow:
            ttk.Label(heading, text=eyebrow, style="Eyebrow.TLabel").pack(anchor="w", pady=(0, 4))
        if title:
            ttk.Label(heading, text=title, style="EntryTitle.TLabel").pack(anchor="w", pady=(0, 10))
        return shell, panel

    def _action(self, parent, label, command, primary=False, mark=None):
        button = Control(parent, label, command, UI_FONT, kind="primary" if primary else "outline",
                         mark=mark, on_surface=True)
        self.form_controls.append(button)
        return button

    def _scroll_area(self, parent):
        host = ttk.Frame(parent, style="Shell.TFrame")
        host.pack(fill="both", expand=True)
        cv = tk.Canvas(host, highlightthickness=0, bd=0, width=240, height=100)
        self.form_canvases.append(cv)
        bar = ttk.Scrollbar(host, command=cv.yview)
        cv.pack(side="left",fill="both",expand=True)
        body = ttk.Frame(cv, style="Shell.TFrame")
        item = cv.create_window(0, 0, window=body, anchor="nw")
        def fit(event=None):
            width, height = cv.winfo_width(), cv.winfo_height()
            cv.itemconfigure(item, width=width)
            requested = body.winfo_reqheight()
            cv.configure(scrollregion=(0, 0, width, max(height, requested)), yscrollincrement=16)
            if requested > height:
                if not bar.winfo_manager(): bar.pack(side="right",fill="y",before=cv)
            else:
                if bar.winfo_manager(): bar.pack_forget()
                cv.yview_moveto(0)
        cv.configure(yscrollcommand=bar.set)
        cv.bind("<Configure>", fit)
        body.bind("<Configure>", fit)
        def wheel(e):
            if bar.winfo_ismapped() and str(e.widget).startswith(str(host)):
                delta = {4:120, 5:-120}.get(e.num, e.delta)
                if delta:
                    cv.yview_scroll(-3 if delta > 0 else 3, "units")
        def reveal(e):
            if not bar.winfo_ismapped() or not str(e.widget).startswith(str(body)):
                return
            y = e.widget.winfo_rooty() - cv.winfo_rooty()
            bottom = y + e.widget.winfo_height() - cv.winfo_height()
            if y < 0 or bottom > 0:
                cv.yview_moveto((cv.canvasy(0) + (y if y < 0 else bottom)) / body.winfo_reqheight())
        if parent.winfo_toplevel()!=self.root:
            for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                parent.winfo_toplevel().bind(event,wheel,add="+")
            parent.winfo_toplevel().bind("<FocusIn>",reveal,add="+")
            return body
        binding = self.root.bind("<FocusIn>", reveal, add="+")
        self.scroll_bindings.append(("<FocusIn>", binding))
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            binding = self.root.bind(event, wheel, add="+")
            self.scroll_bindings.append((event, binding))
        return body

    def _show_help(self, topic):
        self.field_tip.place_forget()
        kind = "guide" if topic in connection_help.SITES else "field"
        window = self.help_windows.get(kind)
        if window is None:
            window = SetupWindow(self, topic)
            self.help_windows[kind] = window
            def forget(event):
                if event.widget is window:
                    self.help_windows.pop(kind, None)
            window.bind("<Destroy>", forget)
        else:
            window.show(topic)

    def _field_help(self, row, key):
        info = ttk.Label(row, text="ⓘ", style="Info.TLabel", padding=(6, 0), cursor="hand2", takefocus=True)
        info.pack(side="left")
        hint = self.field_tip

        def show(_):
            if not info.winfo_ismapped():
                return
            hint.configure(text=connection_help.hint(key))
            left = info.winfo_rootx() - self.outer.winfo_rootx()
            top = info.winfo_rooty() - self.outer.winfo_rooty()
            x = min(left, self.outer.winfo_width() - hint.winfo_reqwidth() - 10)
            y = top + info.winfo_height() + 3
            if y + hint.winfo_reqheight() > self.outer.winfo_height() - 8:
                y = top - hint.winfo_reqheight() - 3
            hint.place(x=max(8, x), y=max(8, y))
            hint.lift()

        def details(_):
            self._show_help(key)
            return "break"

        for event in ("<Enter>", "<FocusIn>"):
            info.bind(event, show)
        for event in ("<Leave>", "<FocusOut>", "<Unmap>", "<Escape>", "<MouseWheel>"):
            info.bind(event, lambda _: hint.place_forget())
        for event in ("<Button-1>", "<Return>", "<space>"):
            info.bind(event, details)

    def _build_update_notice(self):
        bar = self.update_notice = ttk.Frame(self.outer, padding=(24, 7))
        self.notice_text = ttk.Label(bar, style="EntryTitle.TLabel")
        self.notice_text.pack(side="left", fill="x", expand=True)
        self.later_button = self._action(bar, tr("Пізніше"), self._dismiss_update)
        label = "Оновити" if self.language == "uk" else "Update"
        self.install_button = self._action(bar, label, self._install_update, primary=True, mark="refresh")

    def _dismiss_update(self):
        self._startup_offer = False
        self.update_notice.pack_forget()

    def _render_update_notice(self):
        if not self._startup_offer:
            self.update_notice.pack_forget()
            return
        if self._installing:
            self.install_button.pack_forget()
            self.later_button.pack_forget()
            self.notice_text.configure(text=self._install_text)
        else:
            self.notice_text.configure(text=tr("Доступна версія {0}").format(self._update_result.version))
            self.later_button.pack(side="right")
            self.install_button.pack(side="right", padx=(0, 8))
        self.update_notice.pack(fill="x", before=self.page_host)

    def _render_update(self):
        self._render_update_notice()
        result = getattr(self, "_update_result", None)
        self.update_links.grid_forget()
        self.update_button.grid_forget()
        self.update_action = self.update_button
        if self._installing:
            text = self._install_text
        elif self._update_pending and not self._automatic_check:
            text = tr("Перевіряємо оновлення на GitHub…")
        elif result is False:
            text = tr("Не вдалося перевірити оновлення. Спробуйте пізніше.")
        elif isinstance(result, about.Release):
            text = tr("Доступна версія {0}").format(result.version)
            excerpt = about.summary(result.notes, self.language)
            if excerpt:
                text += " · " + excerpt
            if result.download and (not updater.portable(api.ROOT) or (result.digest and result.size)):
                self.update_download.pack(side="left", padx=(0, 8), before=self.update_details)
            else:
                self.update_download.pack_forget()
            self.update_action = self.update_links
        elif hasattr(self, "_update_result"):
            text = tr("Новіших стабільних версій немає.")
        else:
            text = tr("Зберігайте записи й уривки Twitch на диску та в Telegram.")
        self.update_status.configure(text=text)
        self._fit_update_header()

    def _build_about(self, parent, thanks):
        container = ttk.Frame(parent, style="Shell.TFrame")
        self.about_panel = container

        def wrap(panel, text):
            label = ttk.Label(panel, text=text, style="Hint.TLabel", wraplength=300, justify="left")
            label.bind("<Configure>", lambda e: label.configure(wraplength=max(120, e.width - 3)))
            return label

        def link(panel, name, url, **kwargs):
            return self._action(panel, tr(name), lambda: self._about_link(url), **kwargs)

        card, top = self._screen_card(container, None)
        card.pack(fill="x")
        header = ttk.Frame(top)
        header.pack(fill="x")
        self.about_logo = tk.Canvas(header, width=46, height=46, bd=0, highlightthickness=0)
        self.about_logo.grid(row=0, column=0, padx=(0, 12))
        identity = ttk.Frame(header)
        identity.grid(row=0, column=1, sticky="w")
        ttk.Label(identity, text="Twitch VOD Archiver", style="EntryTitle.TLabel").pack(anchor="w")
        ttk.Label(identity, text=version_label(), style="Hint.TLabel").pack(anchor="w")
        header.columnconfigure(1, weight=1)
        self.update_button = self._action(header, tr("Перевірити оновлення"), self._check_update,
                                          primary=True, mark="refresh")
        self.update_action = self.update_button

        def fit_header(event=None):
            if header.winfo_width() < identity.winfo_reqwidth() + self.update_action.winfo_reqwidth() + 84:
                self.update_action.grid(row=1, column=0, columnspan=3, sticky="w", pady=(9, 0))
            else:
                self.update_action.grid(row=0, column=2, columnspan=1, sticky="e", pady=0)
        self._fit_update_header = fit_header
        header.bind("<Configure>", fit_header)
        self.update_status = wrap(top, "")
        self.update_status.pack(fill="x", pady=(8, 0))
        self.update_links = ttk.Frame(header)
        can_install = updater.portable(api.ROOT)
        # The log viewer uses the same Ukrainian word for "Refresh".
        install_label = "Оновити" if self.language == "uk" else "Update"
        self.update_download = self._action(self.update_links, install_label if can_install else tr("Завантажити"),
                                            self._install_update, primary=True)
        self.update_details = self._action(self.update_links, tr("Опис змін ↗"),
                                           lambda: self._about_link(self._update_result.url))
        self.update_details.pack(side="left")
        self._render_update()

        telegram_card, telegram = self._screen_card(container, "Telegram")
        telegram_card.pack(fill="x", pady=(12, 0))
        wrap(telegram, tr("Пишіть приватно або стежте за новинами й оновленнями програми в каналі.")).pack(fill="x")
        feedback_card, feedback = self._screen_card(container, tr("Зворотний зв’язок на GitHub"))
        feedback_card.pack(fill="x", pady=12)
        wrap(feedback, tr("Звернення на GitHub публічні. Не додавайте ключі чи особисті дані.")).pack(fill="x")
        wrap(thanks, tr("Підтримайте розробку через банку або натисніть Star на сторінці GitHub.")).pack(fill="x")
        self.about_actions = {}

        def actions(panel, items):
            box = ttk.Frame(panel)
            box.pack(side="bottom", fill="x", pady=(6, 0))
            for key, title, mark, command in items:
                button = self._action(box, tr(title), command, mark=mark)
                button.pack(fill="x", pady=(6, 0))
                self.about_actions[key] = button

        def issue(kind):
            return lambda: self._about_link(about.feedback_url(kind, self.language, VERSION, BUILD))

        actions(telegram, [
            ("project_chat", "Написати розробнику", "send", lambda: self._about_link(about.PROJECT_CHAT)),
            ("project_channel", "Telegram-канал", "globe", lambda: self._about_link(about.PROJECT_CHANNEL)),
        ])
        actions(feedback, [("bug", "Повідомити про помилку", "problem", issue("bug")),
                           ("idea", "Запропонувати покращення", "idea", issue("idea"))])
        actions(thanks, [("jar", "Підтримати через monobank", "heart", lambda: self._about_link(about.JAR)),
                         ("star", "Поставити зірку на GitHub", "star", lambda: self._about_link(about.REPO))])

        footer, links = self._screen_card(container, None)
        footer.pack(fill="x")
        self.about_links = [
            link(links, "Посібник ↗", about.guide_url(self.language)),
            link(links, "GitHub ↗", about.REPO),
            link(links, "Ліцензія GPL-3.0 ↗", about.REPO + "/blob/main/LICENSE"),
            self._action(links, tr("Сторонні компоненти"), self._about_licenses),
        ]
        for index, name in enumerate(("Довідка та проєкт", "Ліцензії")):
            row_index = index * 2
            ttk.Label(links, text=tr(name), style="Hint.TLabel").grid(
                row=row_index, column=0, columnspan=2, sticky="w", pady=(8 if index else 0, 4))
            for column in range(2):
                self.about_links[2 * index + column].grid(
                    row=row_index + 1, column=column, sticky="ew", padx=(0, 6))
        ttk.Label(links, text="© 2026 keleriuss", style="Hint.TLabel").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        return container, top

    def _build_settings(self, page):
        row=self._screen_header(page, "", tr('Налаштування'))
        def commit():
            if self._save():
                self._sync_compose()
                self._flash_status(tr('Налаштування збережено'))
        self._action(row,tr("Зберегти"),commit,True).pack(side="right")
        self.field_tip = ttk.Label(self.outer, wraplength=350, style="Help.TLabel",
                                   padding=(12, 9), relief="solid", borderwidth=1)
        host = self._scroll_area(page)
        sidebar = ttk.Frame(host, style="Shell.TFrame")
        sidebar.pack(side="left", anchor="n", padx=(0, 12))
        area = ttk.Frame(host, style="Shell.TFrame")
        area.pack(side="left", expand=True, fill="both")
        groups = {}
        buttons = {}
        def select(name):
            self.field_tip.place_forget()
            for group, (shell, _) in groups.items():
                shell.pack_forget()
                buttons[group].selected = group == name
                buttons[group].paint()
            groups[name][0].pack(fill="x")
            host.master.yview_moveto(0)
        for name, eyebrow in ((tr('Збереження'), tr('АРХІВ')), ("Twitch", tr('ПІДКЛЮЧЕННЯ')), ("Telegram", tr('ПІДКЛЮЧЕННЯ')),
                              (tr('Обробка відео'), tr('ФАЙЛИ')),
                              (tr('Мова'), tr('ПРОГРАМА')), (tr('Підтримка проєкту'), None), (tr('Про програму'), None)):
            if name == tr('Про програму'):
                groups[name] = self._build_about(area, groups[tr("Підтримка проєкту")][1])
            else:
                groups[name] = self._screen_card(area, name, setup=name in connection_help.SITES)
            b = Control(sidebar, name, lambda n=name: select(n), UI_FONT, kind="side",
                        mark=("folder","monitor","send","film","globe","heart","info")[len(buttons)])
            b.configure(width=max(188,b.winfo_reqwidth()+10),height=42)
            b.pack(anchor="w", fill="x", pady=(0, 5))
            buttons[name] = b
            self.form_controls.append(b)
        self.settings_section = select
        self.settings_groups = groups
        self.vars.update({key:tk.StringVar(value=str(self.data.get(key, ""))) for key in FIELDS})
        self.vars["VOD_QUALITY"].set(tr(self.data.get("VOD_QUALITY", DEFAULTS["VOD_QUALITY"])))
        self.language_controls = {}
        for code, label in (("uk", "Українська"), ("en", "English")):
            button = self._action(groups[tr("Мова")][1], label, lambda value=code: self._choose_language(value))
            button.selected = code == self.language
            button.pack(anchor="w", pady=3)
            self.language_controls[code] = button

        def field(panel, key, picker=None, choices=None):
            label = ttk.Frame(panel)
            label.pack(anchor="w", pady=(5 if key in connection_help.HINTS else 7, 3))
            ttk.Label(label, text=tr(FIELDS.get(key, "Папка повних записів"))).pack(side="left")
            if key in connection_help.HINTS:
                self._field_help(label, key)
            row = ttk.Frame(panel)
            row.pack(fill="x")
            if choices:
                entry = ttk.Combobox(row, state="readonly", values=choices, textvariable=self.vars[key])
                entry.configure(postcommand=lambda: self._style_quality_list(entry))
            else:
                entry = PasteEntry(row, textvariable=self.vars[key], show="•" if key in ("TWITCH_CLIENT_SECRET","TG_API_HASH") else "")
            entry.pack(side="left", fill="x", expand=True)
            browse = None
            if picker:
                caption = {"TG_PHONE": tr('Увійти в Telegram'), "TG_CHANNEL": tr('Вибрати канал')}
                browse = ttk.Button(row, text=caption.get(key, tr('Вибрати…')), command=picker)
                if key in caption:
                    browse.configure(width=16)
                browse.pack(side="right", padx=(7,0), before=entry)
            return entry, browse
        def check(panel, key):
            widget = ttk.Checkbutton(panel, text=tr(FIELDS[key]), variable=self.vars[key], onvalue="true", offvalue="false")
            widget.pack(anchor="w", pady=4)
            return widget
        storage = groups[tr('Збереження')][1]
        mode = self.data["ARCHIVE_MODE"]
        self.save_original = tk.BooleanVar(value=mode in ("both","disk"))
        self.send_telegram = tk.BooleanVar(value=mode in ("both","telegram"))
        for title,var in ((tr('Зберігати оригінал на диску'), self.save_original), (tr('Надсилати в Telegram'), self.send_telegram)):
            ttk.Checkbutton(storage, text=title, variable=var, command=self._map_archive_options).pack(anchor="w", pady=3)
        self.vars["ARCHIVE_DIR"] = tk.StringVar(value=self.data["ARCHIVE_DIR"])
        entry, picker = field(storage, "ARCHIVE_DIR", self._choose_archive)
        field(storage, "DOWNLOAD_DIR", self._choose_downloads)
        ttk.Label(storage, textvariable=self.disk_status, style="Hint.TLabel").pack(anchor="w", pady=5)
        cleanup = check(storage, "DELETE_AFTER_UPLOAD")
        self.archive_widgets = entry, picker, cleanup
        twitch = groups["Twitch"][1]
        for key in ("STREAMER_LOGIN","TWITCH_CLIENT_ID","TWITCH_CLIENT_SECRET"):
            field(twitch,key)
        field(twitch, "TWITCH_COOKIES", self._choose_cookies)
        hint = ttk.Label(twitch, text=tr('Ключі потрібні для пошуку за розкладом. Cookies потрібні для записів із доступом за підпискою.'), style="Hint.TLabel", wraplength=350)
        hint.pack(fill="x", pady=8)
        hint.bind("<Configure>", lambda e:hint.configure(wraplength=max(120,e.width-2)))
        tg = groups["Telegram"][1]
        for key in ("TG_API_ID","TG_API_HASH"):
            field(tg,key)
        field(tg, "TG_PHONE", self._login)
        field(tg, "TG_CHANNEL", lambda: self._login(choose=True))
        self.notify_option = check(tg,"TG_NOTIFY_SELF")
        video = groups[tr('Обробка відео')][1]
        field(video, "VOD_QUALITY", choices=(tr('Найкраща доступна'),"1080p","720p","480p","360p","160p"))
        field(video,"PART_TARGET_MB")
        field(video,"PART_HARD_MB")
        select(tr('Збереження'))
        self._map_archive_options()

    def _build_schedule(self, page):
        self._screen_header(page, tr('Автоматизація / Пошук нових VOD'), tr('Розклад'))
        body = self._scroll_area(page)
        left, settings = self._screen_card(body, None)
        right, planner = self._screen_card(body, None)
        left.grid(row=0, column=0, sticky="nsew")
        right.grid(row=0, column=1, sticky="nsew", padx=(14, 0))
        for panel in (settings, planner):
            panel.configure(padding=(5, 5, 5, 7))

        def fit_cards(event):
            narrow = event.width < 824
            body.columnconfigure(0, weight=56, uniform="sched")
            body.columnconfigure(1, weight=0 if narrow else 44, uniform="" if narrow else "sched")
            body.rowconfigure(0, minsize=0 if narrow else min(421, event.height))
            right.grid(row=int(narrow), column=int(not narrow),
                       padx=(0 if narrow else 14, 0), pady=(14 if narrow else 0, 0))

        body.master.bind("<Configure>", fit_cards, add="+")
        heading = ttk.Frame(settings)
        heading.pack(fill="x")
        ttk.Label(heading, text=tr('Щоденний пошук VOD'), style="EntryTitle.TLabel").pack(side="left")
        self.schedule_switch = ttk.Button(heading, command=self._toggle_schedule, style="Switch.TButton",
                                          cursor="hand2", takefocus=True)
        self.schedule_switch.pack(side="right")
        self.schedule_switch.state(["disabled"])
        self.schedule_enabled = None
        self.vars["daily_time"] = tk.StringVar(value=self.data["daily_time"])
        time_row = ttk.Frame(settings)
        time_row.pack(fill="x", pady=(18, 21))
        ttk.Label(time_row, text=tr('Час запуску')).pack(side="left")
        time_entry = PasteEntry(time_row, textvariable=self.vars["daily_time"], width=8,
                                style="Schedule.TEntry", font=(UI_FONT, 12, "bold"))
        time_entry.pack(side="right")
        self.schedule_clock = ttk.Label(time_row, style="Clock.TLabel", cursor="xterm")
        self.schedule_clock.place(in_=time_entry, relx=1, rely=.5, anchor="e", x=-9)
        self.schedule_clock.bind("<Button-1>", lambda _: time_entry.focus_set())
        self.apply_time = ttk.Button(time_row, text=tr('Застосувати'), command=self._schedule)
        self.schedule_buttons = [self.schedule_switch, self.apply_time]
        self.vars["daily_time"].trace_add("write", self._sync_schedule_time)
        time_entry.bind("<Return>", lambda _: self.apply_time.invoke() if self.apply_time.winfo_ismapped() else None)
        ttk.Separator(settings).pack(fill="x")
        ttk.Label(settings, text=tr('Параметри завантаження'), style="EntryTitle.TLabel").pack(
            anchor="w", pady=(19, 14))
        for key, text in (("FIRST_RUN_DOWNLOADS", tr(FIELDS["FIRST_RUN_DOWNLOADS"])),
                          ("VOD_TRACK", tr('Докачувати активний VOD під час автоматичного пошуку'))):
            row = ttk.Frame(settings)
            row.pack(fill="x", pady=(0, 12))
            check = ttk.Checkbutton(row, variable=self.vars[key], onvalue="true", offvalue="false")
            check.pack(side="left", anchor="n")
            caption = ttk.Label(row, text=text, wraplength=450, cursor="hand2")
            caption.pack(side="left", fill="x", expand=True)
            caption.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(1, event.width)))
            caption.bind("<Button-1>", lambda _, button=check: button.invoke())
        self._action(settings, tr('Перевірити канал'), self._run, primary=True, mark="play").pack(side="bottom", anchor="w")

        header = ttk.Frame(planner)
        header.pack(fill="x")
        ttk.Label(header, text=tr('Планувальник'), style="EntryTitle.TLabel").pack(side="left")
        self.schedule_badge = ttk.Label(header, textvariable=self.schedule_status, style="Hint.TLabel")
        self.schedule_badge.pack(side="right")
        self.schedule_values = {}
        dates = [("next", tr('Наступний запуск')), ("last", tr('Останній запуск'))]
        details = [("catch_up", tr('Наздогнати пропущений запуск')), ("network", tr('Дочекатися мережі')),
                   ("retries", tr('Повторні спроби')), ("result", tr('Код останнього запуску'))]
        if not WINDOWS:
            details = [("timer", tr('Стан таймера')), ("retries", tr('Повторні спроби'))]

        def add_rows(fields, top, pad):
            group = ttk.Frame(planner)
            group.pack(fill="x", pady=(top, 0))
            group.columnconfigure(0, weight=1)
            for index, (key, label) in enumerate(fields):
                ttk.Label(group, text=label, style="ScheduleKey.TLabel").grid(row=index, column=0, sticky="w", pady=pad)
                value = ttk.Label(group, text="—", style="ScheduleValue.TLabel")
                value.grid(row=index, column=1, sticky="e", padx=(6, 0))
                self.schedule_values[key] = value

        add_rows(dates, top=12, pad=6)
        ttk.Separator(planner).pack(fill="x", pady=(13, 12))
        ttk.Label(planner, text=tr('ПАРАМЕТРИ ЗАПУСКУ'), style="Eyebrow.TLabel").pack(anchor="w")
        add_rows(details, top=5, pad=4)
        self._action(planner, tr('Перевірити розклад'), self._check_schedule, mark="refresh").pack(
            side="bottom", anchor="w", pady=(14, 0))

    def _sync_schedule_time(self, *_):
        if self.schedule_enabled and self.vars["daily_time"].get().strip() != self.schedule_time:
            self.apply_time.pack(side="right", padx=8)
        else:
            self.apply_time.pack_forget()

    def _build_log(self, page):
        bar=self._screen_header(page,"",tr("Журнал"))
        panel=ttk.Frame(page,style="Shell.TFrame")
        panel.pack(fill="both",expand=True)
        self._action(bar,tr('Оновити'),self._refresh_log).pack(side="right",padx=(12,0))
        ttk.Frame(bar,style="Shell.TFrame").pack(side="left",expand=True,fill="x")
        self.log_level=tk.StringVar(value=tr('Усі'))
        self.log_filters = []
        for name in (tr('Усі'),tr('Попередження'),tr('Помилки')):
            def select(value=name):
                self.log_level.set(value)
                self._draw_log()
            button=self._action(bar,name,select)
            button.pack(side="left",padx=(0,5))
            self.log_filters.append(button)

        self.log_empty=ttk.Label(panel,style="Status.TLabel")
        self.log_empty.pack(anchor="w")
        content=self.log_content=ttk.Frame(panel,style="Shell.TFrame")
        content.pack(fill="both",expand=True)
        columns=ttk.Frame(content,style="Shell.TFrame")
        columns.pack(fill="x",pady=(4,10),padx=12)
        self.log_font=font.Font(self.root,family=MONO,size=9)
        time_w=self.log_font.measure("00.00.0000  00:00:00    ")
        level_w=self.log_font.measure("CRITICAL    ")
        for title,px in ((tr("Час"),time_w),(tr("Рівень"),level_w),(tr("Подія"),0)):
            cell=ttk.Frame(columns,style="Shell.TFrame",width=px or 98,height=23)
            cell.pack(side="left")
            cell.pack_propagate(False)
            ttk.Label(cell,text=title.upper(),style="Header.TLabel").pack(anchor="w")
        ttk.Separator(content).pack(fill="x")
        self.logbox=tk.Text(content,wrap="word",state="disabled",width=1,height=1,padx=12,pady=4,
                            tabs=(time_w,time_w+level_w),tabstyle="tabular",font=(UI_FONT,10))
        self.logbox.tag_configure("event",lmargin2=time_w+level_w,spacing1=10,spacing3=10,spacing2=4)
        self.logbox.tag_configure("trace",lmargin1=time_w+level_w,lmargin2=time_w+level_w,font=self.log_font)

        scroll=ttk.Scrollbar(content,command=self.logbox.yview)
        scroll.pack(side="right",fill="y")
        self.logbox.configure(yscrollcommand=scroll.set)
        self.logbox.pack(fill="both",expand=True)
        self.log_text=""
        self._draw_log()

    def _draw_log(self):
        for button in self.log_filters:
            button.selected = button.label == self.log_level.get()
            button.paint()
        position = self.logbox.yview()
        self.logbox.configure(state="normal")
        self.logbox.delete("1.0","end")
        level = ""
        count = 0
        for line in self.log_text.splitlines():
            match = re.match(r"^(.*?\d\d:\d\d:\d\d(?:[,.]\d+)?)\s+(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+(.*)",line)
            if match:
                stamp,level,message=match.groups()
            wanted=self.log_level.get()
            if wanted==tr('Попередження') and level!="WARNING" or wanted==tr('Помилки') and level not in ("ERROR","CRITICAL"):
                continue
            if match:
                stamp=re.sub(r"[,.]\d+$","",stamp)
                self.logbox.insert("end",stamp+"\t",("time","event"))
                self.logbox.insert("end",level+"\t",(level,"event"))
                self.logbox.insert("end",display_saved_message(message)+"\n","event")
            else:
                self.logbox.insert("end",line+"\n","trace" if level else "event")
            count+=1
        self.logbox.configure(state="disabled")
        self.log_empty.configure(text="" if count else tr('За цим фільтром подій немає.') if self.log_text else tr('Події з’являться після першого запуску архівації.'))
        if count:
            self.log_empty.pack_forget()
            self.log_content.pack(fill="both",expand=True)
        else:
            self.log_content.pack_forget()
            self.log_empty.pack(anchor="w",pady=12)
        if position[1]>=0.99: self.logbox.see("end")
        else: self.logbox.yview_moveto(position[0])

    def _build_library(self, page):
        self._build_deck(page,PasteEntry,UI_FONT)
        self.library_body = ttk.Frame(page, style="Shell.TFrame")
        self.library_body.pack(fill="both", expand=True,padx=32)
        self.library_body.columnconfigure(0, weight=1,minsize=180)
        self.library_body.rowconfigure(0, weight=1)
        listing = ttk.Frame(self.library_body, style="Shell.TFrame")
        listing.grid(row=0, column=0, sticky="nsew")
        self.list_host = ttk.Frame(listing, style="Shell.TFrame")
        self.list_host.pack(fill="both", expand=True)
        self.table = RecordList(self.list_host, UI_FONT, self._show_entry)
        scroll = ttk.Scrollbar(self.list_host)
        def scroll_list(*args):
            self.table.yview(*args)
            self.table.paint()
        def update_scroll(first, last):
            scroll.set(first, last)
            if float(first) > 0 or float(last) < 1:
                scroll.pack(side="right", fill="y", before=self.table)
            else:
                scroll.pack_forget()
        scroll.configure(command=scroll_list)
        self.table.configure(yscrollcommand=update_scroll)
        self.table.pack(fill="both", expand=True)
        self.table.attach(api.ROOT,lambda:self.vars["ARCHIVE_DIR"].get())
        self.card = Surface(self.table.holder, width=1,height=1)
        self.card.grid(row=0,column=0,sticky="ew")
        self.card.columnconfigure(0,weight=1)
        panel=ttk.Frame(self.card)
        panel.grid(row=0,column=0,sticky="ew",padx=12,pady=6)
        panel.columnconfigure(0,weight=1)
        self.entry_title=ttk.Label(panel,style="RecordTitle.TLabel",wraplength=560)
        self.entry_title.grid(row=0,column=0,sticky="ew")
        panel.bind("<Configure>",lambda e:self.entry_title.configure(wraplength=max(160,e.width-8)))
        facts=ttk.Frame(panel)
        facts.grid(row=2,column=0,sticky="ew",pady=4)
        self.entry_facts=[]
        for i,name in enumerate((tr("Тип"),tr("Стан"),tr("На диску"),"Telegram")):
            facts.columnconfigure(i,weight=1,uniform="facts")
            ttk.Label(facts,text=name,style="Hint.TLabel").grid(row=0,column=i,sticky="w")
            value=ttk.Label(facts,wraplength=145)
            value.grid(row=1,column=i,sticky="w")
            self.entry_facts.append(value)
        self.entry_notes=tk.Text(panel,width=1,height=2,wrap="word",state="disabled",relief="flat",font=(UI_FONT,9))
        self.entry_notes.grid(row=3,column=0,sticky="ew",pady=(0,4))
        toolbar=ttk.Frame(panel)
        toolbar.grid(row=1,column=0,sticky="ew",pady=(4,0))
        actions=ttk.Frame(toolbar)
        actions.pack(side="left",anchor="w")
        self.entry_actions=[]
        for name,command in ((tr("Відкрити оригінал"),self._open_original),(tr("Повторити"),self._retry_vod),
                             (tr("Прибрати з черги"),self._remove_vod),(tr("Продовжити"),self._resume_selected)):
            self.entry_actions.append(Control(actions,name,command,UI_FONT,kind="outline",mark="folder" if command==self._open_original else None))
        self.delete_entry_button=Control(toolbar,tr("Видалити з бібліотеки"),self._delete_library_entry,UI_FONT,kind="outline")
        self.delete_entry_button.pack(side="right")
        def fit_actions(e):
            compact=actions.winfo_reqwidth()+self.delete_entry_button.winfo_reqwidth()+12>e.width
            self.delete_entry_button.pack_configure(side="bottom" if compact else "right",anchor="e")
            actions.pack_configure(side="top" if compact else "left",anchor="w")
        toolbar.bind("<Configure>",fit_actions)
        self.table.holder.columnconfigure(0,weight=1)
        def route_wheel(widget):
            if widget!=self.entry_notes:
                widget.bind("<MouseWheel>",lambda e:self.table.scroll(-1 if e.delta>0 else 1),add="+")
            for child in widget.winfo_children():
                route_wheel(child)
        route_wheel(self.table.holder)

        self.empty = Surface(self.library_body, height=260, width=1)
        self.empty.columnconfigure(0, weight=1)
        self.empty.rowconfigure((0, 4), weight=1)
        self.empty_mark = tk.Canvas(self.empty, width=100, height=74, bd=0, highlightthickness=0)
        self.empty_mark.grid(row=1, column=0)
        self.empty_title = ttk.Label(self.empty, style="EntryTitle.TLabel")
        self.empty_title.grid(row=2, column=0, pady=(8, 2))
        self.empty_hint = ttk.Label(self.empty, style="Hint.TLabel")
        self.empty_hint.grid(row=3, column=0)

    def _filter_library(self, value):
        self.library_filter.set(value)
        self._render_library()
        self.table.yview_moveto(0)
        self.table.paint()

    def _show_page(self, index: int) -> None:
        if index==4:
            self._open_compose("twitch")
            return
        self._dismiss_compose()
        self._close_queue()
        self.field_tip.place_forget()
        self.pages[self.current_page].pack_forget()
        self.current_page = index
        self.pages[index].pack(fill="both", expand=True)
        if index == 0:
            self._sync_compose()
            self._render_library()
        self._highlight_tab()

    def _cycle_page(self, direction: int) -> str:
        if self.composer.winfo_viewable():return "break"
        self._show_page((self.current_page + direction) % len(self.nav_buttons))
        self.nav_buttons[self.current_page].focus_set()
        return "break"

    def _highlight_tab(self) -> None:
        if self.active_theme is None:
            return
        palette = PALETTES[self.active_theme]
        for index, button in enumerate(self.nav_buttons):
            selected = index == self.current_page
            button.selected = selected
            button.palette = {**palette,"surface":palette["nav"]}
            button.paint()

    def _apply_theme(self) -> None:
        mode = self.theme_mode.get()

        dark = windows_uses_dark_theme() if mode == "system" else mode == "dark"
        active = "dark" if dark else "light"
        if active == self.active_theme:
            return
        self.active_theme = active
        p = PALETTES[active]
        style = ttk.Style(self.root)
        if style.theme_use() != "clam":
            style.theme_use("clam")
        style.configure(".", background=p["surface"], foreground=p["ink"],
                        fieldbackground=p["field"], bordercolor=p["border"],
                        focuscolor=p["focus"], lightcolor=p["control"], darkcolor=p["control"],
                        troughcolor=p["field"], selectbackground=p["selected"],
                        selectforeground=p["selected_ink"], insertcolor=p["ink"],
                        arrowcolor=p["ink"])
        style.configure("TFrame", background=p["surface"])
        self.theme_picker.set_palette({**p,"surface":p["nav"]}, dark)
        self._transport_theme(p)
        self.composer.configure(bg=p["base"])
        self.deck.configure(style="TFrame")
        self.tape.configure(bg=p["surface"])
        style.configure("DeckTitle.TLabel",font=(DISPLAY,15,"bold"))
        for option in (self.quick_mode,self.quick_dest,self.quick_quality,self.compact_filter):option.set_palette(p)
        for canvas in (self.find_icon,self.link_icon):
            canvas.delete("all")
            canvas.configure(bg=p["field"])
        self.find_icon.create_oval(2,2,13,13,outline=p["muted"],width=2)
        self.find_icon.create_line(12,12,18,18,fill=p["muted"],width=2)
        self.link_icon.create_line(6,9,3,12,3,16,7,18,12,13,fill=p["muted"],width=2,joinstyle="round")
        self.link_icon.create_line(8,7,13,2,17,3,18,7,14,11,fill=p["muted"],width=2,joinstyle="round")
        self.link_icon.create_line(7,13,13,7,fill=p["muted"],width=2)
        style.configure("Quick.TEntry",padding=(40,6,10,6))
        style.configure("Finder.TEntry",padding=(34,4,6,4))
        style.configure("TCombobox",padding=(7,3),font=(UI_FONT,10),arrowsize=13)
        style.map("TCombobox",fieldbackground=[("readonly",p["field"])],foreground=[("readonly",p["ink"])],
                  selectbackground=[("readonly",p["field"])],selectforeground=[("readonly",p["ink"])])
        style.configure("Placeholder.TLabel",background=p["field"],foreground=p["muted"],font=(UI_FONT,10))
        style.configure("TLabel", background=p["surface"], foreground=p["ink"], font=(UI_FONT, 10))
        style.configure("TCheckbutton", background=p["surface"], font=(UI_FONT, 10),
                        indicatormargin=(1, 1, 6, 1), upperbordercolor=p["border"],
                        lowerbordercolor=p["border"])
        style.map("TCheckbutton", background=[("active", p["hover"])],
                  foreground=[("disabled", p["disabled"])],
                  indicatorbackground=[("selected", p["focus"]), ("!selected", p["field"])],
                  indicatorforeground=[("selected", p["base"]), ("!selected", p["ink"])])
        if self.button_skin is None:
            self.button_skin = ButtonSkin(self.root, style)
        for button in self.caption_controls:
            button.configure(image=self.button_skin.caption_icons[button.caption_mark])
        self.button_skin.theme(p)
        off, on = self.button_skin.switches
        self.schedule_switch.configure(image=(off, "selected", on))
        self.schedule_clock.configure(image=self.button_skin.clock)
        typeface = font.Font(self.root, family=UI_FONT, size=10)
        height = button_height(typeface)
        space = height - typeface.metrics("linespace")
        style.configure("TButton", padding=(11, space//2, 11, space-space//2), width=0,
                        background=p["surface"], font=(UI_FONT, 10))
        style.map("TButton", background=[("", p["surface"])], foreground=[("disabled", p["disabled"])])
        style.configure("Switch.TButton", padding=0, width=0, background=p["surface"])
        style.configure("Clock.TLabel", background=p["field"])
        style.configure("Schedule.TEntry", padding=(8, 3, 33, 3))
        style.configure("ScheduleKey.TLabel", foreground=p["muted"], font=(UI_FONT, 9))
        style.configure("ScheduleValue.TLabel", font=(UI_FONT, 9, "bold"))
        style.configure("ScheduleOn.TLabel", foreground="#8ED6AD" if dark else "#23714A", font=(UI_FONT, 9, "bold"))
        style.configure("ScheduleError.TLabel", foreground="#FFAB98" if dark else "#AA3527", font=(UI_FONT, 9, "bold"))
        space = height - 18
        style.configure("Caption.TButton", background=p["nav"],padding=(15, space//2, 15, space-space//2))
        style.configure("TCombobox", padding=(5, 1), fieldbackground=p["field"],
                        foreground=p["ink"], background=p["control"], arrowcolor=p["ink"])
        style.map("TCombobox", fieldbackground=[("readonly", p["field"])],
                  foreground=[("disabled", p["disabled"]), ("readonly", p["ink"])],
                  selectbackground=[("readonly", p["field"])], selectforeground=[("readonly", p["ink"])],
                  bordercolor=[("focus", p["focus"])])
        # The dropdown is a Tk Listbox created lazily, outside the ttk style tree.
        for option, color in (("background", p["field"]), ("foreground", p["ink"]),
                              ("selectBackground", p["selected"]), ("selectForeground", p["selected_ink"])):
            self.root.option_add("*TCombobox*Listbox." + option, color)
        style.configure("TEntry", padding=(6, 1), fieldbackground=p["field"], insertcolor=p["ink"])
        style.map("TEntry", fieldbackground=[("disabled", p["control"])],
                  foreground=[("disabled", p["disabled"])],
                  bordercolor=[("focus", p["focus"])])
        style.configure("TLabelframe", bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"])
        style.configure("TLabelframe.Label", foreground=p["ink"], background=p["surface"])
        style.configure("Shell.TFrame", background=p["base"])
        style.configure("Status.TLabel", background=p["base"], foreground=p["muted"])
        style.configure("RunStatus.TLabel", background=p["base"], foreground=p["ink"], font=(UI_FONT, 10, "bold"))
        style.configure("Section.TLabel", foreground=p["accent"], font=(UI_FONT, 10, "bold"))
        style.configure("Hint.TLabel", foreground=p["muted"], font=(UI_FONT, 9))
        style.configure("Info.TLabel", foreground=p["accent"], font=("Segoe UI Symbol" if WINDOWS else UI_FONT, 10))
        style.map("Info.TLabel", background=[("focus", p["selected"])])
        style.configure("Help.TLabel", foreground=p["ink"], background=p["control"], bordercolor=p["border"], font=(UI_FONT, 9))
        style.configure("Title.TLabel", font=(UI_FONT, 23, "bold"))
        style.configure("Duration.TLabel", background=p["selected"], foreground=p["accent"], font=(UI_FONT, 17, "bold"))
        style.configure("EntryTitle.TLabel", font=(DISPLAY, 15, "bold"))
        style.configure("Page.TLabel",font=(DISPLAY, 18, "bold"),background=p["base"])
        style.configure("Count.TLabel",font=(MONO,10),background=p["base"],foreground=p["muted"])
        style.configure("Header.TLabel",font=(MONO,9),background=p["base"],foreground=p["muted"])
        style.configure("RecordTitle.TLabel", font=(UI_FONT, 12, "bold"))
        style.configure("Brand.TLabel", background=p["nav"], font=(DISPLAY, 13, "bold"))
        style.configure("Primary.TButton", foreground=p["surface"])
        style.configure("TSeparator", background=p["border"], lightcolor=p["border"], darkcolor=p["border"])
        style.configure("TNotebook.Tab", padding=(10, 5))
        style.map("TNotebook.Tab", background=[("selected", p["selected"])], foreground=[("selected", p["selected_ink"])])
        self.entry_notes.configure(background=p["surface"], foreground=p["muted"], highlightthickness=0)
        style.configure("Treeview", background=p["surface"], fieldbackground=p["surface"],
                        foreground=p["ink"], font=(UI_FONT, 10), rowheight=42)
        style.map("Treeview", background=[("selected", p["selected"])],
                  foreground=[("selected", p["selected_ink"])])
        style.configure("Treeview.Heading", background=p["control"], foreground=p["ink"])
        style.map("Treeview.Heading", background=[("active", p["hover"])])
        style.configure("Vertical.TScrollbar", background=p["control"], troughcolor=p["field"])
        style.map("Vertical.TScrollbar", background=[("active", p["hover"])])
        style.configure("Horizontal.TProgressbar", thickness=8, borderwidth=1,
                        background=p["focus"], lightcolor=p["focus"], darkcolor=p["focus"],
                        troughcolor=p["field"], bordercolor=p["border"])
        self.root.configure(background=p["base"])
        self.navigation.configure(background=p["nav"])
        style.configure("Nav.TFrame",background=p["nav"])
        style.configure("LibraryTitle.TLabel", font=(DISPLAY, 15, "bold"), background=p["base"])
        style.configure("Eyebrow.TLabel", font=(UI_FONT, 8, "bold"), foreground=p["muted"])
        stripe_logo(self.brand_mark,{**p,"surface":p["nav"]})
        for control in [self.add_button, self.delete_entry_button, *self.filter_buttons, *self.entry_actions]:
            control.palette = p
            control.paint()
        self.table.palette = p
        self.table.paint()
        self.card.theme(p["base"], p["surface"], p["border"])
        self.empty.theme(p["base"], p["surface"], p["border"])
        self.empty_mark.configure(bg=p["surface"])
        self.empty_mark.delete("all")
        for x, y in ((31, 4), (23, 12), (15, 20)):
            rounded(self.empty_mark, x, y, x+55, y+43, 8, p["selected"], p["accent"])
        icon(self.empty_mark, "film", 29, 28, 27, p["accent"])
        stripe_logo(self.about_logo,p)
        for c in self.form_canvases:
            c.configure(bg=p["base"])
        for card in self.form_cards:
            card.theme(p["base"],p["surface"],p["border"])
        for control in self.form_controls:
            control.palette=p
            control.paint()
        for tag,ink in (("time",p["muted"]),("INFO",p["ok"]),("DEBUG",p["muted"]),("WARNING",p["accent"]),("ERROR",p["error"]),("CRITICAL",p["error"])):
            self.logbox.tag_configure(tag,foreground=ink,font=self.log_font)
        self.logbox.configure(background=p["base"], foreground=p["ink"], insertbackground=p["ink"],
                              selectbackground=p["selected"], selectforeground=p["selected_ink"],
                              borderwidth=0, highlightthickness=0, highlightbackground=p["border"])
        self._highlight_tab()
        self.root.after_idle(update_window_caption, self.root, dark)
        self.root.after_idle(update_window_caption, self.composer, dark)
        for window in self.root.winfo_children():
            if isinstance(window, SetupWindow):
                window.apply_theme(p)
            elif isinstance(window, tk.Toplevel):
                body = next((w for w in window.winfo_children() if isinstance(w, tk.Frame)), None)
                theme_dialog(window, body)

    def _style_quality_list(self, picker):
        popup = picker.tk.call("ttk::combobox::PopdownWindow", picker)
        palette = PALETTES[self.active_theme]
        picker.tk.call(str(popup) + ".f.l", "configure", "-background", palette["field"],
                       "-foreground", palette["ink"], "-selectbackground", palette["selected"],
                       "-selectforeground", palette["selected_ink"])

    def _notice(self, title, message, *, parent=None):
        NoticeDialog(self.composer if self.composer.winfo_viewable() else parent or self.root, title, message)

    def _confirm(self, title, message, *, parent=None):
        return bool(NoticeDialog(self.composer if self.composer.winfo_viewable() else parent or self.root, title, message, question=True).result)

    def _map_archive_options(self) -> None:
        entry, picker, cleanup = self.archive_widgets
        for widget, enabled in ((entry, self.save_original.get()), (picker, self.save_original.get()),
                                (cleanup, self.send_telegram.get()), (self.notify_option, self.send_telegram.get())):
            widget.state(["!disabled" if enabled else "disabled"])

    def _choose_cookies(self) -> None:
        source = filedialog.askopenfilename(title=tr('Вибери файл cookies Twitch'), parent=self.root,
                                            filetypes=[(tr('Текстові файли'), "*.txt"), (tr('Усі файли'), "*")])
        if source:
            self.vars["TWITCH_COOKIES"].set(source)

    def _choose_downloads(self) -> None:
        folder = filedialog.askdirectory(title=tr('Папка тимчасових завантажень'), parent=self.root)
        if folder:
            self.vars["DOWNLOAD_DIR"].set(folder)

    def _choose_archive(self) -> None:
        folder = filedialog.askdirectory(title=tr('Папка повних VOD'), parent=self.root)
        if folder:
            self.vars["ARCHIVE_DIR"].set(folder)

    def _build_compose(self, page):
        page.configure(padding=(16, 12, 16, 16))
        row=ttk.Frame(page,style="Shell.TFrame")
        row.pack(fill="x",pady=(0,12))
        self.compose_title=ttk.Label(row,style="Page.TLabel")
        self.compose_title.pack(side="left")
        self._action(row,tr("Скасувати"),self._dismiss_compose).pack(side="right")
        host = self._scroll_area(page)
        self.compose_canvas = host.master
        host.columnconfigure(0, weight=1)
        self.file_card, file_form = self._screen_card(host, tr('Надсилання в Telegram'))
        host.bind("<Configure>", self._fit_file_card, add="+")
        self.file_channel = ttk.Label(file_form)
        self.file_channel.pack(anchor="w", pady=(0, 12))
        pick_row = ttk.Frame(file_form)
        pick_row.pack(fill="x", pady=(0, 12))
        self.file_button = self._action(pick_row, tr('Вибрати файл'), self._choose_local_file, primary=True, mark="folder")
        self.file_button.pack(side="left", padx=(0, 8))
        self.local_path = getattr(self, "local_path", None)
        self.file_name = tk.StringVar(value=self.local_path.name if self.local_path else "")
        filename = ttk.Label(pick_row, textvariable=self.file_name, style="Hint.TLabel", width=1)
        filename.pack(side="left", fill="x", expand=True)
        self.file_clip = tk.BooleanVar()
        self.file_modes, self.file_time_host, self.file_times = self._build_clip_fields(
            file_form, self.file_clip, self._sync_file_clip)
        self.file_skip_full = tk.BooleanVar()
        self.file_vod_url = tk.StringVar()
        self.file_skip_options = ttk.Frame(file_form)
        self.file_skip_options.pack(fill="x", pady=(6, 0))
        ttk.Checkbutton(self.file_skip_options, text=tr('Пропустити повний VOD після надсилання'),
                        variable=self.file_skip_full, command=self._sync_file_skip).pack(anchor="w")
        self.file_link_row = ttk.Frame(self.file_skip_options)
        ttk.Label(self.file_link_row, text=tr('Посилання на відповідний VOD Twitch')).pack(anchor="w", pady=(0, 4))
        self.file_link_entry = PasteEntry(self.file_link_row, textvariable=self.file_vod_url)
        self.file_link_entry.pack(fill="x")
        actions = ttk.Frame(file_form)
        actions.pack(anchor="w", pady=(6, 0))
        self.file_actions = actions
        self.file_send = self._action(actions, tr('Надіслати в Telegram'), self._add_local_file, primary=True)
        if self.local_path:
            self.file_send.pack(anchor="w")
        self._sync_file_clip()
        body = ttk.Frame(host, style="Shell.TFrame")
        self.twitch_form = body
        body.columnconfigure(0,weight=58,uniform="vod")
        body.columnconfigure(1,weight=42,uniform="vod")
        shell, form=self._screen_card(body,None)
        shell.grid(row=0,column=0,sticky="new",padx=(0,12))
        self.vod_url=tk.StringVar()
        self.vod_quality=tk.StringVar(value=tr('Найкраща доступна'))
        self.vod_clip=tk.BooleanVar()
        self.vod_status=tk.StringVar()
        self.vod_summary=tk.StringVar()
        self.vod_dest=tk.StringVar()
        self.probe_generation+=1
        self.probe_after=None
        ttk.Label(form,text=tr('Посилання на VOD')).pack(anchor="w")
        self.url_entry=PasteEntry(form,textvariable=self.vod_url)
        self.url_entry.pack(fill="x",pady=(3,9))
        self.quality_label = ttk.Label(form, text=tr('Якість відео'))
        self.quality_label.pack(anchor="w")
        self.quality_picker = ttk.Combobox(form, width=18, state="readonly", textvariable=self.vod_quality,
                                           values=(tr('Найкраща доступна'),))
        self.quality_picker.configure(postcommand=lambda: self._style_quality_list(self.quality_picker))
        self.quality_picker.pack(anchor="w", pady=(3, 14))
        mode = ttk.Frame(form)
        mode.pack(fill="x")
        self.vod_modes, self.time_host, self.vod_times = self._build_clip_fields(
            mode, self.vod_clip, self._sync_compose)
        for row in self.vod_times:
            for var in row:
                var.trace_add("write", lambda *_: self._sync_compose())
        side=ttk.Frame(body,style="Shell.TFrame")
        side.grid(row=0,column=1,sticky="new")
        summary, box=self._screen_card(side,None)
        summary.pack(fill="x")
        for name, variable in ((tr('Обсяг завдання'),self.vod_summary),(tr('Збереження'),self.vod_dest)):
            row=ttk.Frame(box)
            row.pack(fill="x",pady=3)
            ttk.Label(row,text=name).pack(side="left")
            ttk.Label(row,textvariable=variable,style="Hint.TLabel").pack(side="right")
        extra, box=self._screen_card(side,tr('Додатково'))
        extra.pack(fill="x",pady=(10,0))
        self.unmute,self.track,self.skip_full=(tk.BooleanVar() for _ in range(3))
        for name,var in ((tr('Спробувати відновити звук'),self.unmute),(tr('Докачувати до кінця ефіру'),self.track),
                         (tr('Пропустити повний VOD після надсилання'),self.skip_full)):
            option=ttk.Frame(box)
            option.pack(fill="x",pady=2)
            cb=ttk.Checkbutton(option,variable=var)
            cb.pack(side="left",anchor="n")
            caption=ttk.Label(option,text=name,wraplength=165)
            caption.pack(side="left",fill="x",expand=True)
            caption.bind("<Configure>",lambda event, w=caption:w.configure(wraplength=max(80,event.width)))
            caption.bind("<Button-1>",lambda _, button=cb:button.invoke() if not button.instate(["disabled"]) else None)
        self.skip_control=cb
        self.submit_bar=ttk.Frame(form)
        self.submit_bar.pack(fill="x",pady=(4,0))
        self.submit_vod_button=self._action(self.submit_bar,tr('Додати до черги'),self._submit_vod,True,"plus")
        self.submit_vod_button.pack(side="right")
        self.vod_status_label = ttk.Label(self.submit_bar, textvariable=self.vod_status, style="Hint.TLabel",
                                          width=1, wraplength=280)
        self.vod_status_label.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.vod_status_label.bind("<Configure>", lambda e: self.vod_status_label.configure(wraplength=max(1, e.width)))
        self.vod_url.trace_add("write",self._url_changed)

    def _build_clip_fields(self, form, clip, on_mode_change):
        ttk.Label(form, text=tr('Що надіслати')).pack(anchor="w")
        modes = ttk.Frame(form)
        modes.pack(fill="x", pady=(3, 8))
        buttons = []
        for value, title in ((False, tr('Повний запис')), (True, tr('Уривок'))):
            def set_mode(selected=value):
                clip.set(selected)
                on_mode_change()
            button = self._action(modes, title, set_mode)
            button.pack(side="left", padx=(0, 5))
            buttons.append(button)
        time_host = ttk.Frame(form)
        times = []
        for name in (tr('Початок'), tr('Кінець')):
            row = ttk.Frame(time_host)
            row.pack(anchor="w", pady=2)
            ttk.Label(row, text=name, width=8).pack(side="left")
            fields = []
            for unit in (tr('год'), tr('хв'), tr('с')):
                var = tk.StringVar()
                PasteEntry(row, width=3, justify="center", textvariable=var).pack(side="left")
                ttk.Label(row, text=unit).pack(side="left", padx=(1, 4))
                fields.append(var)
            times.append(fields)
        return buttons, time_host, times

    def _sync_file_clip(self):
        clip = self.file_clip.get()
        for value, button in enumerate(self.file_modes):
            button.selected = bool(value) == clip
            button.paint()
        if clip:
            self.file_time_host.pack(fill="x", before=self.file_skip_options)
        else:
            self.file_time_host.pack_forget()

    def _sync_file_skip(self):
        if self.file_skip_full.get():
            self.file_link_row.pack(fill="x", pady=(8, 0))
        else:
            self.file_link_row.pack_forget()

    def _sync_compose(self):
        clip=self.vod_clip.get()
        for value,b in enumerate(self.vod_modes):
            b.selected=bool(value)==clip
            b.paint()
        if clip: self.time_host.pack(fill="x")
        else: self.time_host.pack_forget()
        self.skip_control.state(["!disabled" if clip and self.send_telegram.get() else "disabled"])
        if not clip or not self.send_telegram.get(): self.skip_full.set(False)
        summary=tr('Повний запис')
        if clip:
            try:
                start=time_fields_value(self.vod_times[0]) or 0
                end=time_fields_value(self.vod_times[1])
                summary=tr('До кінця VOD') if end is None else duration_text({"clip_seconds":end-start}, True) if end>start else tr('Перевірте час')
            except ValueError:
                summary=tr('Перевірте час')
        self.vod_summary.set(summary)
        dest=[label for label,flag in ((tr('На диск'),self.save_original),(tr('У Telegram'),self.send_telegram)) if flag.get()]
        self.vod_dest.set(" · ".join(dest) or tr('Оберіть місце в налаштуваннях'))

    def _choose_local_file(self):
        selected = filedialog.askopenfilename(parent=self.composer, title=tr('Вибрати файл'),
                    filetypes=[(tr('Відео'), "*.mp4 *.mkv *.mov *.ts *.webm *.m4v")])
        if selected:
            self.local_path = Path(selected).resolve()
            self.file_name.set(self.local_path.name)
            self.file_send.pack(anchor="w")

    def _add_local_file(self):
        path = self.local_path
        if not path:
            return
        error = validate({**self._collect(), "ARCHIVE_MODE": "telegram"})
        if error:
            self._notice(tr('Файл у Telegram'), error, parent=self.root)
            return
        excerpt = None
        if self.file_clip.get():
            try:
                start, end = clip_range(self.file_times)
                excerpt = {"start": start, "end": end}
            except ValueError as exc:
                self._notice(tr('Уривок'), str(exc), parent=self.root)
                return
        link = self.file_vod_url.get() if self.file_skip_full.get() else None
        if self._enqueue_local(path, excerpt, link):
            self.local_path = None
            self.file_name.set("")
            self.file_send.pack_forget()
            self.file_clip.set(False)
            self.file_skip_full.set(False)
            self.file_vod_url.set("")
            for row in self.file_times:
                for field in row:
                    field.set("")
            self._sync_file_clip()
            self._sync_file_skip()
            self.search.set("")
            self.library_filter.set(tr('У черзі'))
            self._show_page(0)
            self._refresh_history()

    def _select_source(self, source):
        self.compose_canvas.yview_moveto(0)
        self.compose_source=source
        title=tr("Файл з диска") if source=="file" else tr("Посилання на Twitch")
        self.composer.title(title+"  ·  VOD Archiver")
        self.compose_title.configure(text=title)
        if source == "file":
            self.twitch_form.grid_remove()
            channel = self.vars["TG_CHANNEL"].get().strip()
            self.file_channel.configure(text=tr('Канал: {0}').format(channel) if channel else tr('Вкажіть канал у налаштуваннях Telegram.'))
            self.file_card.grid(row=0, column=0, sticky="nw")
            self._fit_file_card()
            self.file_button.focus_set()
        else:
            self.file_card.grid_remove()
            self.twitch_form.grid(row=0, column=0, sticky="ew")
            self._sync_compose()
            self.url_entry.focus_set()

    def _fit_file_card(self, _event=None):
        self.file_card.columnconfigure(0, minsize=min(720, max(1, self.compose_canvas.winfo_width()-2)))

    def _add_vod(self):
        self._open_compose("twitch")

    def _submit_vod(self):
        video=self._video_id()
        if not video:
            self.vod_status.set(tr('Вставте посилання на запис Twitch.'))
            self.url_entry.focus_set()
            return
        start,end=0,None
        if self.vod_clip.get():
            try:
                start,end=clip_range(self.vod_times)
            except ValueError as exc:
                self.vod_status.set(str(exc))
                return
        job=f"{video}_clip_{start}_{end or 'end'}" if start or end else video
        opts=dict(start=start,end=end,archive_mode=self._collect()['ARCHIVE_MODE'],quality=(DEFAULTS["VOD_QUALITY"] if self.vod_quality.get() == tr(DEFAULTS["VOD_QUALITY"]) else self.vod_quality.get()),track=self.track.get(),unmute=self.unmute.get())
        if job!=video: opts["skip_full"]=self.skip_full.get()
        if self._queue_vod(job,opts):
            self.vod_url.set("")
            self.vod_clip.set(False)
            for flag in (self.track,self.unmute,self.skip_full): flag.set(False)
            for fields in self.vod_times:
                for field in fields: field.set("")
            self.search.set("")
            self.library_filter.set(tr('У черзі'))
            self._show_page(0)
            self._refresh_history()

    @staticmethod
    def _check_library_paths(checks) -> None:
        while (job := checks.get()) is not None:
            path, folder, result = job
            try:
                saved = api.archive_video_path(path, folder) is not None
            except Exception:
                saved = False
            result.put(saved)

    def _library_original_available(self, path) -> bool | None:
        if not path:
            return None
        folder = self.vars["ARCHIVE_DIR"].get()
        if not isinstance(path, str) or not folder:
            return False
        cache = self._library_paths
        key = (path, folder)
        cached = cache.get(key)
        if cached and api.time.monotonic() < cached[0]:
            return cached[1]
        if self._library_checking:
            return None

        if self._library_checks is None:
            checks = queue.Queue(maxsize=2)  # One check and a shutdown sentinel.
            threading.Thread(target=self._check_library_paths, args=(checks,), daemon=True).start()
            self._library_checks = checks
            self.root.bind("<Destroy>", lambda e: checks.put_nowait(None) if e.widget is self.root else None, add="+")

        result = queue.Queue(maxsize=1)
        self._library_checking = True
        self._library_checks.put_nowait((path, folder, result))

        def finish():
            try:
                saved = result.get_nowait()
            except queue.Empty:
                self.root.after(20, finish)
                return
            self._library_checking = False
            cache[key] = (api.time.monotonic() + 5, saved)
            # Re-read the current selection instead of queuing intermediate clicks.
            self._show_library_original()

        self.root.after(20, finish)
        return None

    def _show_library_original(self) -> None:
        selected = self.table.selection()
        if not selected or self.current_page != 0:
            return
        saved = self._library_original_available(self.table.rows[selected[0]][3])
        self.entry_facts[2].configure(text="—" if saved is None else tr('Збережено') if saved else tr('Недоступний'))
        button = self.entry_actions[0]
        if saved:
            before = next((b for b in self.entry_actions[1:] if b.winfo_manager()), None)
            button.pack(before=before,side="left",padx=(0,5),pady=2)
        else:
            button.pack_forget()

    def _show_entry(self, _event=None) -> None:
        selected = self.table.selection()
        entry = self.state_snapshot.get("seen", {}).get(selected[0], {}) if selected else {}
        for button in self.entry_actions:
            button.pack_forget()
        values = self.table.rows[selected[0]] if selected else ()
        self.entry_title.configure(text=values[1] if values else tr('Запис не вибрано'))
        metadata = ("—",) * 4
        duration = ""
        if values:
            clip = "_clip_" in selected[0] or bool(entry.get("local_clip"))
            duration = duration_text(entry, clip)
            metadata = (values[-1].split(" · ")[0], values[2], "—", values[4])
            status = entry.get("status")
            for visible, button in zip((bool(entry) and status not in ("ok", "paused") and not (status == "local" and not self.send_telegram.get()),
                                        bool(entry) and status not in ("ok", "local", "removed", "skipped_first_run"),
                                        status == "paused" and selected[0] not in self.pending_requests),
                                       self.entry_actions[1:]):
                if visible:
                    button.pack(side="left",padx=(0,5),pady=2)
        for label, value in zip(self.entry_facts, metadata):
            label.configure(text=value)
        self._show_library_original()
        notes = [entry.get(key) for key in ("source_file", "original_path")]
        notes.extend(display_saved_message(entry[key]) for key in ("archive_note", "stream_note", "error")
                     if isinstance(entry.get(key), str))
        if entry.get("skipped_for_clip"):
            notes.append(tr('Повний VOD пропущено після надсилання запису {0}').format(entry['skipped_for_clip']))
        self.entry_notes.configure(state="normal")
        self.entry_notes.delete("1.0", "end")
        self.entry_notes.insert("1.0", "\n".join(str(note) for note in notes if note))
        self.entry_notes.configure(state="disabled")
        if any(notes):
            self.entry_notes.grid()
        else:
            self.entry_notes.grid_remove()

    def _render_library(self):
        category = self.library_filter.get()
        rows, records, in_queue = self._library_rows(category)
        rows=self._table_sort(rows,records)
        self.library_count.configure(text=str(len(rows)))
        self.table.set_rows(rows)
        for button in self.filter_buttons:
            button.selected = button.label == category
            button.paint()
        listing = self.list_host.master
        if rows:
            self.empty.grid_remove()
            listing.grid(row=0,column=0,sticky="nsew")
            self.card.grid()
        else:
            listing.grid_remove()
            self.card.grid_remove()
            self.empty.grid(row=0, column=0, columnspan=2, sticky="nsew")
            if self.search.get().strip():
                title,hint=tr("Записів не знайдено"),tr("Змініть запит або очистьте поле пошуку.")
            elif in_queue:
                title = tr('Черга порожня')
                hint = tr('Тут видно записи, які чекають на архівацію або повторну спробу.')
            elif records:
                title, hint = tr('За цим фільтром записів немає'), tr('Виберіть інший фільтр.')
            else:
                title, hint = tr('Бібліотека порожня'), tr('Додайте посилання на Twitch, щоб зберегти перший запис.')
            self.empty_title.configure(text=title)
            self.empty_hint.configure(text=hint)
        self._show_entry()

    def _schedule_controls(self, enabled, error):
        self.schedule_switch.state(["selected" if enabled else "!selected",
                                    "disabled" if error else "!disabled"])
        self.apply_time.state(["!disabled"])
        self._sync_schedule_time()
        self.schedule_badge.configure(style="ScheduleError.TLabel" if error else
                                      "ScheduleOn.TLabel" if enabled else "Hint.TLabel")

    def _schedule_details(self, values):
        for key, label in self.schedule_values.items():
            label.configure(text=values.get(key, "—"))

    def _schedule_pending(self):
        for button in self.schedule_buttons:
            button.state(["disabled"])
        self.schedule_badge.configure(style="Hint.TLabel")

    def _ask_telegram(self, label, secret):
        return TextDialog(self.root, tr('Вхід у Telegram'), label, secret=secret).result

    def _select_channel(self, channels, current):
        return ChannelDialog(self.root, channels, current).result

    def _pause_requested(self):
        self.stop_button.grid_remove()

    def _set_qualities(self, choices, reset=False):
        self.quality_picker.configure(values=choices)
        if reset:
            self.vod_quality.set(choices[0])
        else:
            self.quick_quality.values=choices

    def _display_activity(self, percent):
        if self.active_display or self.paused_display:
            self.idle_mark.grid_remove()
        else:
            self.idle_mark.grid(row=0,column=0)
        for visible,button in ((self.active_display,self.stop_button),(self.paused_display,self.resume_button)):
            if visible:button.grid(row=0,column=0)
            else:button.grid_remove()
        self.table.activity(self.active_display[1] if self.active_display else None, percent)
