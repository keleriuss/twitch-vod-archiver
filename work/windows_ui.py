"""Shared controller state and event loop for the two desktop hosts."""
from __future__ import annotations

import ctypes
import sys
import heapq
import itertools
import threading
import time

import about
from ui_language import select_language, tr


def native_error(title, message):
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, str(message), str(title), 0x10)
    else:
        print(f"{title}: {message}", file=sys.stderr)
        try:
            from tkinter import messagebox
            messagebox.showerror(title, message)
        except Exception:
            pass


class EventLoop:
    """Workers enqueue callbacks here. Only the owner processes UI events."""

    def __init__(self):
        self._cv = threading.Condition()
        self._timers = []
        self._serial = itertools.count()
        self.stopped = False

    def after(self, milliseconds, callback, *args):
        with self._cv:
            if self.stopped:
                return None
            job = [time.monotonic() + milliseconds / 1000, next(self._serial), callback, args]
            heapq.heappush(self._timers, job)
            self._cv.notify()
            return job

    def after_cancel(self, job):
        if job is not None:
            with self._cv:
                job[2] = None
                self._cv.notify()

    def mainloop(self, until=None):
        # A confirmation waits for its own answer while continuing to service the pipe.
        while not self.stopped and not (until and until.is_set()):
            with self._cv:
                if self.stopped:
                    return
                if not self._timers:
                    self._cv.wait()
                    continue
                due, _, callback, args = self._timers[0]
                delay = due - time.monotonic()
                if callback and delay > 0:
                    self._cv.wait(delay)
                    continue
                heapq.heappop(self._timers)
            if callback:
                callback(*args)

    def destroy(self):
        with self._cv:
            self.stopped = True
            self._timers.clear()
            self._cv.notify_all()


class Value:
    """A controller field with an optional change notification."""

    def __init__(self, value="", changed=None):
        self.value = value
        self.changed = changed

    def get(self):
        return self.value

    def set(self, value):
        self.value = value
        if self.changed:
            self.changed()


class Library:
    def __init__(self):
        self.rows = {}
        self.current = None

    def selection(self):
        return (self.current,) if self.current in self.rows else ()


class WindowsView:
    def __init__(self):
        a = self.api
        try:
            self.data = {**a.DEFAULTS, **a.read_config()}
        except OSError as exc:
            native_error(tr("Налаштування"), str(exc))
            raise SystemExit(2) from None
        self.root = EventLoop()
        self.language = select_language(self.data.get("language"))
        self._installing = self._startup_offer = self._update_pending = False
        self._last_reading = None
        self.telegram_busy = self.linux_schedule_busy = False
        self.process = self.log_file_id = self.status_timer = None
        self.waiting_jobs, self.launched_jobs = set(), set()
        self.state_mtime, self.state_snapshot = None, {}
        self.log_text = self.schedule_error = ""
        self.schedule_time = self.data["daily_time"]
        self.schedule_values = {}
        self.schedule_enabled = None
        self.schedule_status = Value(tr("Перевірка…"))
        self.table = Library()
        self.status = Value(changed=self._cancel_flash)
        self.stage, self.disk_status = Value(), Value()
        self.vod_status = Value()
        self.probe_generation, self.probe_after = 0, None
        self.vod_url = Value(changed=self._url_changed)
        self.qualities = [tr(a.DEFAULTS["VOD_QUALITY"])]
        self.vars = {key: Value(str(self.data.get(key, ""))) for key in (*a.FIELDS, "ARCHIVE_DIR", "daily_time")}
        self.vars["DOWNLOAD_DIR"].changed = self._queue_disk_refresh
        self.vars["VOD_QUALITY"].set(tr(self.data["VOD_QUALITY"]))
        mode = self.data["ARCHIVE_MODE"]
        self.save_original, self.send_telegram = Value(mode in ("both", "disk")), Value(mode in ("both", "telegram"))
        theme = self.data["theme"]
        self.theme_mode = Value(theme if theme in a.THEMES else "system")
        self.saved_settings = self._collect()
        self._render_update()
        self._refresh()
        self.root.after(350, self._check_schedule)

    def _cancel_flash(self):
        if self.status_timer:
            self.root.after_cancel(self.status_timer)
            self.status_timer = None

    def _apply_theme(self):
        mode = self.theme_mode.get()
        dark = self.api.windows_uses_dark_theme() if mode == "system" else mode == "dark"
        self.active_theme = "dark" if dark else "light"

    def _choose_language(self, code):
        a = self.api
        try:
            a.save_config({**a.read_config(), "language": code})
        except OSError as exc:
            self._notice(tr("Мова"), str(exc))
            return
        if code == self.language:
            return
        quality = self._collect()["VOD_QUALITY"]
        self.language = select_language(code)
        self.vars["VOD_QUALITY"].set(tr(quality))
        self.status.set("")
        self._render_update()
        self._url_changed()
        self.state_mtime = None
        self._refresh_history()
        self._refresh_disk()
        self._check_schedule()

    def _notice(self, title, message, *, parent=None):
        self.desktop.prompt(title, message)

    def _confirm(self, title, message, *, parent=None):
        return bool(self.desktop.prompt(title, message, "confirm"))

    def _ask_telegram(self, label, secret):
        return self.desktop.prompt(tr("Вхід у Telegram"), label, "password" if secret else "text")

    def _select_channel(self, channels, current):
        selected = self.desktop.prompt(tr("Вибрати канал"), tr("Канали з правом публікації"), "channels", channels)
        if selected and any(name.casefold() == current.casefold() and key == selected for _, name, key in channels):
            return current
        return selected

    def _dismiss_update(self):
        self._startup_offer = False

    def _render_update(self):
        result = getattr(self, "_update_result", None)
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
        elif hasattr(self, "_update_result"):
            text = tr("Новіших стабільних версій немає.")
        else:
            text = tr("Зберігайте записи й уривки Twitch на диску та в Telegram.")
        self.update_status = text

    def _schedule_pending(self):
        self.schedule_enabled = None

    def _schedule_details(self, values):
        self.schedule_values = values

    def _set_qualities(self, choices, reset=False):
        self.qualities = choices

    def _render_library(self):
        self.table.rows, _, _ = self._library_rows(tr("Усі"))

    def _transport_update(self, label, percent, progress):
        self._update_meter(label, percent, progress)
