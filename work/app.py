"""Desktop UI and scheduled entry point for Twitch VOD Archiver."""
from __future__ import annotations

import asyncio
import csv
import errno
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import queue
import uuid
import time
import webbrowser
from contextlib import nullcontext
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, font, messagebox, simpledialog, ttk
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape


import about
import updater
import connection_help
from ui_language import display_saved_message, tr, select_language
from library_ui import ButtonSkin, Control, RecordList, Surface, button_height, duration_text, icon, rounded

if os.name == "nt":
    import private_settings
    import windows_notifications


VERSION = "1.1.0"
BUILD = 70


def version_label():
    return tr("Версія {0} (збірка {1})").format(VERSION, BUILD)


ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
WINDOWS = os.name == "nt"
HIDDEN_PROCESS = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
UI_FONT = "Segoe UI" if WINDOWS else "sans-serif"
CONFIG = ROOT / "config.json"
STATE = ROOT / "state.json"
LOG = ROOT / "archiver.log"
PROGRESS = ROOT / "progress.json"
LOCK = ROOT / "archiver.lock"
LAST_RUN = ROOT / "last-run.json"
REQUESTS = ROOT / "requests"
ARCHIVE_MODES = {(False, True): "telegram", (True, True): "both", (True, False): "disk"}
TASK_NAME = "Twitch VOD Archiver"
LOGON_TASK_NAME = "Twitch VOD Archiver (вхід у Windows)"
LINUX_UNIT = "twitch-vod-archiver"
LINUX_TIMER = f"{LINUX_UNIT}.timer"
DAILY_TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
FIELDS = {
    "TWITCH_CLIENT_ID": "Twitch Client ID",
    "TWITCH_CLIENT_SECRET": "Twitch Client Secret",
    "STREAMER_LOGIN": "Twitch-канал",
    "TG_API_ID": "Telegram API ID",
    "TG_API_HASH": "Telegram API Hash",
    "TG_CHANNEL": "Telegram-канал (@назва або ID)",
    "TG_PHONE": "Телефон Telegram (+код країни)",
    "PART_TARGET_MB": "Цільовий розмір частини, МБ",
    "PART_HARD_MB": "Максимальний розмір частини, МБ",
    "DELETE_AFTER_UPLOAD": "Очищати тимчасові файли після надсилання",
    "FIRST_RUN_DOWNLOADS": "Додати наявні записи під час першої перевірки каналу",
    "TG_NOTIFY_SELF": "Сповіщати у «Збережених повідомленнях» Telegram",
    "VOD_QUALITY": "Типова якість VOD",
    "VOD_TRACK": "Докачувати активний VOD до кінця ефіру",
    "DOWNLOAD_DIR": "Папка завантажень",
    "TWITCH_COOKIES": "Cookies Twitch (необов'язково)",
}
DEFAULTS = {"STREAMER_LOGIN": "", "PART_TARGET_MB": "1700",
            "PART_HARD_MB": "1950",
            "DELETE_AFTER_UPLOAD": "true",
            "FIRST_RUN_DOWNLOADS": "false", "TG_NOTIFY_SELF": "true",
            "ALBUM_SIZE": "10", "daily_time": "09:00"}
DEFAULTS.update(VOD_QUALITY="Найкраща доступна", VOD_TRACK="false", ARCHIVE_MODE="telegram", ARCHIVE_DIR=str(ROOT / "archive"), theme="system")
BOOLEAN_FIELDS = ("DELETE_AFTER_UPLOAD", "FIRST_RUN_DOWNLOADS", "TG_NOTIFY_SELF", "VOD_TRACK")
THEMES = {"system": "Як у Windows" if WINDOWS else "Типова (світла)",
          "light": "Світла", "dark": "Темна"}
PALETTES = {
    "light": dict(surface="#FFFDF9", base="#F6F3ED", ink="#2B271F", muted="#645C50",
                  accent="#79501A", focus="#865820", field="#FFFDF9", border="#D3CABC",
                  control="#FBF7F0", hover="#ECE3D4", selected="#F1E3CC",
                  selected_ink="#56380E", disabled="#6D6559"),
    "dark": dict(surface="#20242B", base="#16191E", ink="#F2F0EA", muted="#AFB5BF",
                 accent="#EBC283", focus="#E2B774", field="#1C2026", border="#48505A",
                 control="#282D34", hover="#393D44", selected="#413828",
                 selected_ink="#FAE5C5", disabled="#A5ACB5"),
}


def windows_uses_dark_theme() -> bool:
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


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
    controls = ttk.Frame(header)
    for mark, title, callback in (("minimize", tr('Згорнути'), root.iconify),
                                  ("maximize", tr('Розгорнути або відновити'), maximize),
                                  ("close", tr('Закрити'), close)):
        if close_only and mark != "close":
            continue
        b = ttk.Button(controls, text=title, command=callback, style="Caption.TButton", compound="image")
        b.caption_mark = mark
        b.pack(side="left", padx=1)
    return controls


PRIVATE_FIELDS = ("TWITCH_CLIENT_SECRET", "TG_API_HASH", "TG_PHONE")


def read_config() -> dict:
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise OSError(tr('Не вдалося прочитати config.json. Перевір доступ до файла та його вміст.')) from None
    try:
        for key in PRIVATE_FIELDS:
            value = data.get(key)
            if isinstance(value, (dict, list)):
                if not WINDOWS or not isinstance(value, dict):
                    raise ValueError
                data[key] = private_settings.unprotect(key, value)
    except (OSError, ValueError, AttributeError):
        select_language(data.get("language"))
        raise OSError(tr('Не вдалося розшифрувати дані в config.json. Відкрий програму під тим самим обліковим записом Windows на тому самому комп’ютері або віднови файл із резервної копії.')) from None
    data.pop("MIN_FREE_GB", None)
    data.pop("MAX_RETRIES", None)
    for key in BOOLEAN_FIELDS:
        if key in data:
            data[key] = normalize_checkbox(data[key])
    return data


def save_config(data: dict) -> None:
    # A stale form must not overwrite a config that can no longer be decrypted.
    read_config()
    stored = data.copy()
    if WINDOWS:
        try:
            for key in PRIVATE_FIELDS:
                value = stored.get(key)
                if value not in (None, ""):
                    stored[key] = private_settings.protect(key, str(value))
        except (OSError, ValueError, AttributeError):
            raise OSError(tr('Windows не вдалося зашифрувати приватні налаштування. Файл config.json не змінено.')) from None
    temp = CONFIG.with_name(f".{CONFIG.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("x", encoding="utf-8") as file:
            json.dump(stored, file, ensure_ascii=False, indent=2)
        os.replace(temp, CONFIG)
    finally:
        temp.unlink(missing_ok=True)


def normalize_checkbox(value: object) -> str:
    return "true" if str(value).strip().lower() in ("true", "1", "yes") else "false"


def read_batch_settings(folder: Path) -> dict:
    """Read supported SET commands without executing the batch file."""
    batch = folder / "run.bat"
    if not batch.is_file():
        return {}
    text = None
    for encoding in ("utf-8-sig", "cp1251", "cp866"):
        try:
            text = batch.read_text(encoding=encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return {}
    imported = {}
    for line in text.splitlines():
        match = re.match(r'^\s*set\s+"?([^="\s]+)=(.*?)"?\s*$', line, re.IGNORECASE)
        if not match:
            continue
        key, value = match.group(1).upper(), match.group(2).strip().strip('"')
        if key in FIELDS and value:
            imported[key] = normalize_checkbox(value) if key in BOOLEAN_FIELDS else value
    return imported


TWITCH_DISCOVERY_FIELDS = ("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "STREAMER_LOGIN")


def has_twitch_discovery(data: dict) -> bool:
    return all(str(data.get(key, "")).strip() for key in TWITCH_DISCOVERY_FIELDS)


def validate(data: dict, *, scheduled: bool = False) -> str | None:
    mode = data.get("ARCHIVE_MODE", "telegram")
    if mode not in ARCHIVE_MODES.values():
        return tr('Вибери принаймні одне місце збереження: диск або Telegram.')
    required = TWITCH_DISCOVERY_FIELDS if scheduled else ()
    if mode != "disk":
        required += ("TG_API_ID", "TG_API_HASH", "TG_CHANNEL")
    for key in required:
        if not str(data.get(key, "")).strip():
            return tr('Заповни поле «{0}».').format(tr(FIELDS[key]))
    if mode != "disk" and not str(data["TG_API_ID"]).isdigit():
        return tr('Telegram API ID має бути числом.')
    if mode != "telegram":
        path = data.get("ARCHIVE_DIR", "")
        downloads = Path(data.get("DOWNLOAD_DIR") or ROOT / "downloads").resolve()
        if not path or not Path(path).is_absolute() or Path(path).resolve().is_relative_to(downloads):
            return tr('Вибери папку локального архіву поза папкою завантажень.')
    for key in ("PART_TARGET_MB", "PART_HARD_MB"):
        try:
            value = int(data.get(key, DEFAULTS[key]))
            if value < 1:
                raise ValueError
        except ValueError:
            return tr('Поле «{0}» має бути додатним цілим числом.').format(tr(FIELDS[key]))
    if int(data["PART_TARGET_MB"]) >= int(data["PART_HARD_MB"]):
        return tr('Цільовий розмір частини має бути меншим за максимальний.')
    if int(data["PART_HARD_MB"]) > 1950:
        return tr('Максимальний розмір частини має бути не більшим за 1950 МБ.')
    if not re.fullmatch(r"[1-9]|10", str(data.get("ALBUM_SIZE", "10"))):
        return tr('ALBUM_SIZE у config.json має бути цілим числом від 1 до 10.')
    for key in BOOLEAN_FIELDS:
        if data.get(key, DEFAULTS.get(key)) not in ("true", "false"):
            return tr('Поле «{0}» має значення true або false.').format(tr(FIELDS[key]))
    if not DAILY_TIME.fullmatch(data.get("daily_time", "")):
        return tr('Час перевірки має формат ГГ:ХХ.')
    return None


def prepare_environment(data: dict) -> None:
    os.environ["ARCHIVER_DATA_DIR"] = str(ROOT)
    os.environ["PATH"] = str(ROOT / "bin") + os.pathsep + os.environ.get("PATH", "")
    for key in (*FIELDS, "ARCHIVE_MODE", "ARCHIVE_DIR", "ALBUM_SIZE"):
        value = "" if key in PRIVATE_FIELDS else str(data.get(key, "")).strip()
        if value or key == "STREAMER_LOGIN":
            os.environ[key] = value
        else:
            os.environ.pop(key, None)


def run_once(*, scheduled: bool = False) -> int:
    try:
        data = {**DEFAULTS, **read_config()}
        select_language(data.get("language"))
        if "--local-files" in sys.argv:
            data["ARCHIVE_MODE"] = "telegram"
        if WINDOWS and data.get("ARCHIVE_MODE") != "disk":
            private_settings.restrict_session(ROOT / "tg.session")
        error = validate(data, scheduled=scheduled)
    except OSError as exc:
        # Report a permanent configuration error through the normal lock/last-run path.
        data, error = {}, str(exc)
    if error:
        # Keep valid Telegram credentials available even when Twitch or a numeric setting is invalid.
        telegram = {key: data.get(key, "") for key in ("TG_API_ID", "TG_API_HASH", "TG_NOTIFY_SELF")}
        if not str(telegram["TG_API_ID"]).isdigit():
            telegram["TG_API_ID"] = ""
        mode = data.get("ARCHIVE_MODE")
        data = {**DEFAULTS, **telegram, "ARCHIVE_MODE": mode if mode in ARCHIVE_MODES.values() else "disk"}
    prepare_environment(data)
    import archiver_core
    archiver_core.CLIENT_SECRET = str(data.get("TWITCH_CLIENT_SECRET") or "").strip() or None
    archiver_core.TG_API_HASH = str(data.get("TG_API_HASH") or "").strip() or None
    try:
        return archiver_core.main(scheduled=scheduled, configuration_error=error)
    except Exception:
        archiver_core.log.exception(tr('Архівацію перервано'))
        return 1


def run_scheduled() -> int:
    # Retries belong to the archiver, not the platform scheduler.
    for attempt in range(4):
        result = subprocess.run(own_command("--scheduled-attempt"), cwd=ROOT,
                                creationflags=HIDDEN_PROCESS)
        if result.returncode != 7:
            break
        if attempt < 3:
            time.sleep(300)
    return result.returncode


def read_run_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def last_run_label(result: dict | None = None) -> str:
    try:
        if result is None:
            result = read_run_json(LAST_RUN)
        when = datetime.fromisoformat(result["finished_at"]).astimezone().strftime("%d.%m %H:%M")
        code = int(result["code"])
        streak = int(result.get("temporary_streak", 0))
    except (OSError, KeyError, ValueError, TypeError):
        return ""
    mode = tr('за розкладом') if result.get("scheduled") else tr('вручну')
    if code == 0:
        outcome = display_saved_message(result.get("detail") or tr('успішно'))
    elif code == 7:
        outcome = tr('тимчасовий збій ({0} поспіль)').format(streak) if streak else tr('тимчасовий збій')
    else:
        outcome = display_saved_message(result.get("detail") or tr('помилка (код {0}), дивись журнал').format(code))
    return tr('Останній запуск {0} ({1}): {2}').format(when, mode, outcome)


def log_queue_wait(message: str) -> None:
    # The UI does not own the worker's rotating log. Append one line, then close
    # the handle so the worker can still rotate the file on Windows.
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S,%f")[:-3]
    try:
        with LOG.open("ab") as stream:
            stream.write(f"{stamp} INFO    {message}\n".encode("utf-8"))
    except OSError:
        pass  # The request has already been saved and must stay runnable.


def worker_running() -> bool | None:
    try:
        with LOCK.open("rb", buffering=0) as file:
            try:
                if os.name == "nt":
                    # Windows rejects reads of locked bytes, even when the range extends past EOF.
                    file.read(1)
                else:
                    import fcntl
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                return True if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) else None
    except FileNotFoundError:
        return False
    except OSError:
        return None
    return False


def run_status(last_check: str | None) -> tuple[str, int | None]:
    progress = read_run_json(PROGRESS)
    running = worker_running()
    result = read_run_json(LAST_RUN)

    def clock(value: object) -> str:
        try:
            when = datetime.fromisoformat(value).astimezone()
        except (ValueError, TypeError):
            return ""
        return when.strftime("%H:%M:%S" if when.date() == datetime.now().date() else "%d.%m %H:%M:%S")

    if running is None:
        return tr('Не вдалося перевірити стан архіватора'), None
    run_id = progress.get("run_id")
    unfinished = isinstance(run_id, str) and bool(run_id) and run_id != result.get("run_id")
    updated = clock(progress.get("updated_at"))
    if running:
        if not unfinished:
            return tr('Архіватор зайнятий · даних про поточний прогрес немає'), None
        message = progress.get("message")
        parts = [tr('Працює'), display_saved_message(message) if isinstance(message, str) else ""]
        percent = progress.get("percent")
        percent = percent if type(percent) is int and 0 <= percent <= 100 else None
        if percent is not None:
            parts.append(f"{percent}%")
        if updated:
            parts.append(tr('оновлено о {0}').format(updated))
        return " · ".join(filter(None, parts)), percent
    if unfinished:
        return tr('Перервано · немає результату запуску') + (tr(' · оновлено о {0}').format(updated) if updated else ""), None
    previous = last_run_label(result)
    if previous:
        return tr('Очікує · {0}').format(previous[0].lower() + previous[1:]), None
    checked = clock(last_check)
    return (tr('Очікує · остання перевірка Twitch о {0}').format(checked) if checked else
            tr('Очікує · ще не запускалась')), None


def own_command(*args: str) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, str(Path(__file__).resolve()), *args]


def schedule_xml(time: str, user_sid: str) -> str:
    command, *args = own_command("--scheduled")
    start = datetime.now().strftime("%Y-%m-%d") + f"T{time}:00"
    return f"""<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
    <Triggers>
      <CalendarTrigger><StartBoundary>{start}</StartBoundary>
        <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
      </CalendarTrigger>
      <LogonTrigger><UserId>{user_sid}</UserId><Delay>PT1M</Delay></LogonTrigger>
    </Triggers>
    <Principals><Principal id="User"><UserId>{user_sid}</UserId>
      <LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>
    </Principal></Principals>
    <Settings><StartWhenAvailable>true</StartWhenAvailable>
      <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
      <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
      <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
      <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
      <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    </Settings>
    <Actions Context="User"><Exec><Command>{escape(command)}</Command>
      <Arguments>{escape(subprocess.list2cmdline(args))}</Arguments>
      <WorkingDirectory>{escape(str(ROOT))}</WorkingDirectory>
    </Exec></Actions></Task>"""


def linux_schedule_units(time: str) -> tuple[str, str]:
    if not DAILY_TIME.fullmatch(time):
        raise ValueError(tr('Час перевірки має формат ГГ:ХХ.'))

    def quote(arg: str) -> str:
        if any(ord(char) < 32 or ord(char) == 127 for char in arg):
            raise ValueError(tr('Шлях програми містить керівні символи.'))
        return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'

    # systemd restricts characters in argv[0]. Pass arbitrary paths as shell arguments, not code.
    args = ["-c", 'exec "$@"', LINUX_UNIT, *own_command("--scheduled")]
    command = ":/bin/sh " + " ".join(quote(arg) for arg in args)
    # The ':' prefix preserves the literal $@ and any dollar signs in those paths.
    service = ("[Unit]\nDescription=Twitch VOD Archiver\n\n"
               f"[Service]\nType=oneshot\nUMask=0077\nSuccessExitStatus=4\nExecStart={command}\n")
    timer = ("[Unit]\nDescription=Daily Twitch VOD check\n\n"
             f"[Timer]\nOnCalendar=*-*-* {time}:00\nPersistent=true\n\n"
             "[Install]\nWantedBy=timers.target\n")
    return service, timer


def linux_host_environment() -> dict[str, str]:
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        # Host programs must not use shared libraries from the PyInstaller bundle.
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def linux_systemctl(*args: str) -> str:
    try:
        result = subprocess.run(["systemctl", "--user", *args],
                                capture_output=True, text=True, errors="replace", timeout=8,
                                env=linux_host_environment())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OSError(tr('Користувацький systemd недоступний. Відкрий програму в сеансі Linux.')) from exc
    if result.returncode and not (args[0] == "show" and "LoadState=not-found" in result.stdout.splitlines()):
        detail = (result.stderr or result.stdout).strip() or str(result.returncode)
        raise OSError(tr('Не вдалося виконати команду systemd: {0}').format(detail))
    return result.stdout


def linux_timer_info() -> dict[str, str]:
    info = linux_systemctl("show", LINUX_TIMER,
                           "--property=LoadState,UnitFileState,ActiveState,NextElapseUSecRealtime,LastTriggerUSec")
    return dict(line.split("=", 1) for line in info.splitlines() if "=" in line)


def install_linux_schedule(time: str) -> None:
    service, timer = linux_schedule_units(time)
    linux_timer_info()
    default_home = Path.home() / ".config"
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config_home.is_absolute():
        config_home = default_home
    folder = config_home / "systemd" / "user"
    if config_home != default_home:
        unit_paths = " " + linux_systemctl("show", "--property=UnitPath", "--value").strip() + " "
        if f" {folder} " not in unit_paths:
            folder = default_home / "systemd" / "user"
            if f" {folder} " not in unit_paths:
                raise OSError(tr('Користувацький systemd не читає папку конфігурації розкладу.'))
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        for name, content in ((f"{LINUX_UNIT}.service", service), (LINUX_TIMER, timer)):
            Path(temp, name).write_text(content, encoding="utf-8")
        for name in (f"{LINUX_UNIT}.service", LINUX_TIMER):
            Path(temp, name).replace(folder / name)
    linux_systemctl("enable", LINUX_TIMER)
    linux_systemctl("restart", LINUX_TIMER)


def archive_video_path(value: object, archive_dir: str) -> Path | None:
    if not isinstance(value, str) or not archive_dir:
        return None
    path = Path(value)
    root = Path(archive_dir)
    if (not root.is_absolute() or not path.is_absolute() or path.parent != root
            or path.suffix.lower() not in {".mp4", ".mkv", ".webm", ".ts"}
            or (WINDOWS and os.path.isreserved(path.name))):
        return None
    try:
        target = path.resolve(strict=True)
        if target == root.resolve(strict=True) / path.name and target.is_file():
            return target
    except (OSError, RuntimeError, ValueError):
        pass
    return None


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
            # Tk still accounts for the removed caption when using wm geometry.
            import ctypes
            user = ctypes.windll.user32
            hwnd = user.GetParent(self.winfo_id())
            user.SetWindowPos(hwnd, 0, 0, 0, self.winfo_width(), height, 0x16)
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


def time_fields_value(fields):
    parts = [field.get().strip() for field in fields]
    if not any(parts):
        return None
    if any(part and not re.fullmatch(r"[0-9]{1,7}", part) for part in parts):
        raise ValueError(tr('Введіть лише цифри в полях часу.'))
    hours, minutes, seconds = (int(part or "0") for part in parts)
    if minutes >= 60 or seconds >= 60:
        raise ValueError(tr('Хвилини й секунди мають бути від 0 до 59.'))
    return hours * 3600 + minutes * 60 + seconds


def clip_range(fields):
    start = time_fields_value(fields[0]) or 0
    end = time_fields_value(fields[1])
    if end is not None and end <= start:
        raise ValueError(tr('Кінець має бути пізніше початку.'))
    if not start and end is None:
        raise ValueError(tr('Вкажіть початок або кінець уривка.'))
    return start, end


class App:
    def __init__(self) -> None:
        if WINDOWS:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        try:
            self.data = {**DEFAULTS, **read_config()}
        except OSError as exc:
            messagebox.showerror(tr('Налаштування'), str(exc))
            raise SystemExit(2) from None
        self.root = tk.Tk()
        self.root.geometry("1080x680")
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
            self.status_detail.pack(anchor="w", fill="x")
        else:
            self.status_detail.pack_forget()

    def _flash_status(self, message):
        self.status.set(message)
        self.status_timer = self.root.after(6000, self.status.set, "")

    def _build(self) -> None:
        self.root.title(f"Twitch VOD Archiver · {version_label()}")
        outer = ttk.Frame(self.root, padding=(0, 0, 0, 8), style="Shell.TFrame")
        self.outer = outer
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer, style="Shell.TFrame")
        header.pack(side="bottom", fill="x", padx=24, pady=(4, 0))
        header.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(header, maximum=100, length=120)
        self.status_area = status_area = ttk.Frame(header, style="Shell.TFrame")
        status_area.grid(row=1, column=0, columnspan=2, sticky="ew")
        stage = ttk.Label(status_area, textvariable=self.stage, style="RunStatus.TLabel")
        stage.pack(anchor="w", fill="x")
        self.status_detail = ttk.Label(status_area, textvariable=self.status, style="Status.TLabel")
        def fit_status(event):
            for label in (stage, self.status_detail):
                label.configure(wraplength=max(1, event.width - 2))
        status_area.bind("<Configure>", fit_status)
        self.navigation = tk.Frame(outer)
        self.navigation.pack(fill="x", ipady=9)
        ttk.Separator(outer).pack(fill="x")
        self.page_host = ttk.Frame(outer, style="Shell.TFrame")
        self.page_host.pack(fill="both", expand=True)
        self.caption_controls = []
        self.form_cards = []
        self.form_controls = []
        self.stop_button = self._action(header, tr('Зупинити'), self._pause_active)
        self.resume_button = self._action(header, tr('Продовжити'), self._resume_displayed)
        self.active_display = None
        self.paused_display = None
        self.scroll_bindings = []
        self.form_canvases = []
        history, schedule, settings_page, logs, compose = (
            ttk.Frame(self.page_host, padding=(30,20,30,8), style="Shell.TFrame") for _ in range(5))
        self.pages = (history, schedule, settings_page, logs, compose)
        self.current_page = 0
        self.nav_buttons = []
        self.brand_mark = tk.Canvas(self.navigation, width=39, height=39, bd=0, highlightthickness=0)
        self.brand_mark.grid(row=0,column=0,padx=(18,8))
        brand = ttk.Frame(self.navigation)
        brand.grid(row=0,column=1,sticky="ew")
        self.navigation.columnconfigure(1,weight=1)
        ttk.Label(brand, text="VOD Archiver", style="Brand.TLabel").pack(anchor="w")
        ttk.Label(brand, text=f"Twitch · v{VERSION}", style="Hint.TLabel").pack(anchor="w")
        tabs = ((tr('Бібліотека'), "library"), (tr('Розклад'), "schedule"),
                (tr('Налаштування'), "settings"), (tr('Журнал'), "log"))
        nav = ttk.Frame(self.navigation)
        nav.grid(row=0,column=2,sticky="e")
        for index, (title, mark) in enumerate(tabs):
            button = Control(nav, title, lambda page=index: self._show_page(page), UI_FONT, mark=mark)
            button.pack(side="left", padx=(0, 3))
            self.nav_buttons.append(button)
        self.root.bind("<Control-Tab>", lambda _event: self._cycle_page(1))
        self.root.bind("<Control-Shift-Tab>", lambda _event: self._cycle_page(-1))
        if WINDOWS:
            controls = integrate_window_frame(self.root, self.navigation,
                        [self.navigation, self.brand_mark, brand, *brand.winfo_children()], self._close)
            self.caption_controls = controls.winfo_children()
            controls.grid(row=0,column=3,padx=(8,6))
            def fit_header(event):
                if event.width < nav.winfo_reqwidth()+controls.winfo_reqwidth()+225:
                    nav.grid(row=1,column=0,columnspan=4,sticky="w",padx=12)
                else:
                    nav.grid(row=0,column=2,columnspan=1,sticky="e",padx=0)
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
            save_config({**read_config(), "language": code})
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

    def _choose_theme(self) -> None:
        self._apply_theme()
        try:
            save_config({**read_config(), "theme": self.theme_mode.get()})
        except OSError as exc:
            self._notice(tr('Тема'), tr('Не вдалося зберегти вибір теми.\n{0}').format(exc), parent=self.root)


    def _screen_header(self, page, path, title):
        ttk.Label(page, text=path, style="Status.TLabel").pack(anchor="w")
        ttk.Label(page, text=title, style="LibraryTitle.TLabel").pack(anchor="w", pady=(4, 16))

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

    def _about_link(self, url):
        def open_browser():
            try:
                if WINDOWS:
                    if webbrowser.open(url):
                        return
                else:
                    subprocess.run(["xdg-open", url], check=True, env=linux_host_environment())
                    return
            except (OSError, webbrowser.Error, subprocess.CalledProcessError):
                pass
            self.root.after(0, self._notice, tr("Про програму"),
                            tr("Відкрийте адресу в браузері вручну.\n{0}").format(url))
        threading.Thread(target=open_browser, daemon=True).start()

    def _about_licenses(self):
        for folder in (ROOT / "licenses", ROOT / "_internal" / "licenses"):
            if folder.is_dir():
                if WINDOWS:
                    try:
                        os.startfile(folder)
                        return
                    except OSError:
                        continue
                self._about_link(folder.as_uri())
                return
        doc = "BUILD.md" if self.language == "uk" else "BUILD.en.md"
        self._about_link(about.REPO + "/blob/main/" + doc)

    def _update_busy(self):
        return (self.telegram_busy or self.linux_schedule_busy or self.process is not None
                or worker_running() is not False
                or (self._pending_jobs() and not (REQUESTS / "queue.stopped").exists()))

    def _install_update(self):
        release = self._update_result
        if self._installing or not isinstance(release, about.Release):
            return
        if not updater.portable(ROOT):
            self._about_link(release.download)
            return
        if self._update_busy():
            self._notice(tr("Оновлення"), tr("Дочекайтеся завершення роботи або зупиніть чергу й повторіть спробу."))
            return
        if not self._confirm(tr("Оновлення"), tr(
                "Установити версію {0}? Програма перезапуститься. Налаштування, бібліотека та сесія Telegram залишаться на місці."
                ).format(release.version), parent=self.root):
            return
        if self._collect() != self.saved_settings and not self._save():
            return
        self._installing = True
        self._install_text = tr("Завантаження оновлення…")
        self._render_update()
        events = queue.Queue()

        def fetch():
            try:
                path = updater.prepare(ROOT, release, lambda value: events.put(("progress", value)))
                events.put(("ready", path))
            except Exception as exc:
                events.put(("error", str(exc) if isinstance(exc, updater.UpdateError) else "failed"))

        def failed(reason, path=None):
            if path is not None:
                shutil.rmtree(path, ignore_errors=True)
            self._installing = False
            self._render_update()
            messages = {
                "space": "Недостатньо місця для оновлення.",
                "integrity": "Не вдалося підтвердити цілісність архіву. Оновлення скасовано.",
                "archive": "Архів не підходить для цієї програми. Оновлення скасовано.",
                "busy": "Дочекайтеся завершення роботи або зупиніть чергу й повторіть спробу.",
                "changed": "Параметри змінилися під час завантаження. Спробуйте ще раз.",
            }
            self._notice(tr("Оновлення"), tr(messages.get(reason,
                         "Не вдалося підготувати оновлення. Перевірте інтернет і права на папку програми.")))

        def handoff(work, process, deadline):
            def abort(reason):
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=3)
                failed(reason, work)

            if process.poll() is not None or time.monotonic() >= deadline:
                abort("failed")
                return
            if not (work / "ready").is_file():
                self.root.after(100, handoff, work, process, deadline)
                return
            if self._update_busy():
                abort("busy")
                return
            if self._collect() != self.saved_settings:
                abort("changed")
                return
            try:
                (work / "go").touch(exist_ok=False)
            except OSError:
                abort("failed")
                return
            self.root.destroy()

        def poll():
            try:
                while True:
                    kind, value = events.get_nowait()
                    if kind == "error":
                        failed(value)
                        return
                    if kind == "ready":
                        if self._update_busy():
                            failed("busy", value)
                            return
                        try:
                            helper = updater.start_helper(value, release.version)
                        except OSError:
                            failed("failed", value)
                            return
                        handoff(value, helper, time.monotonic() + 20)
                        return
                    self._install_text = (tr("Перевірка й підготовка файлів…") if value is None
                                          else tr("Завантаження оновлення · {0}%").format(value))
            except queue.Empty:
                self.update_status.configure(text=self._install_text)
                if self._startup_offer:
                    self.notice_text.configure(text=self._install_text)
                self.root.after(120, poll)

        threading.Thread(target=fetch, daemon=True).start()
        self.root.after(100, poll)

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

    def _startup_update(self):
        # A manual check may already have started before the window settled.
        if (not self._update_pending and not self._installing
                and not hasattr(self, "_update_result") and about.claim_startup_check(ROOT)):
            self._check_update(automatic=True)

    def _check_update(self, *, automatic=False):
        if self._installing:
            return
        if self._update_pending:
            # Let the manual action take over the same in-flight request.
            if not automatic:
                self._automatic_check = False
                self._render_update()
            return
        self._update_pending = True
        self._automatic_check = automatic
        if not automatic:
            self._dismiss_update()
            self._render_update()
        results = queue.Queue()

        def fetch():
            try:
                results.put(about.check_update(VERSION))
            except Exception:
                # No network response or exception text belongs in the UI or the log.
                results.put(False)

        def poll():
            try:
                result = results.get_nowait()
            except queue.Empty:
                self.root.after(100, poll)
                return
            self._update_pending = False
            if self._automatic_check:
                if not isinstance(result, about.Release):
                    return
                self._startup_offer = bool(updater.portable(ROOT) and result.download
                                           and result.digest and result.size)
            self._update_result = result
            self._render_update()

        threading.Thread(target=fetch, daemon=True).start()
        self.root.after(100, poll)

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
            if result.download and (not updater.portable(ROOT) or (result.digest and result.size)):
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

    def _build_about(self, parent):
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
        can_install = updater.portable(ROOT)
        # The log viewer uses the same Ukrainian word for "Refresh".
        install_label = "Оновити" if self.language == "uk" else "Update"
        self.update_download = self._action(self.update_links, install_label if can_install else tr("Завантажити"),
                                            self._install_update, primary=True)
        self.update_details = self._action(self.update_links, tr("Опис змін ↗"),
                                           lambda: self._about_link(self._update_result.url))
        self.update_details.pack(side="left")
        self._render_update()

        row = ttk.Frame(container, style="Shell.TFrame")
        row.pack(fill="x", pady=12)
        left, feedback = self._screen_card(row, tr("Зворотний зв’язок"))
        right, thanks = self._screen_card(row, tr("Подяка"))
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

        actions(feedback, [("bug", "Повідомити про помилку", "problem", issue("bug")),
                           ("idea", "Запропонувати покращення", "idea", issue("idea"))])
        actions(thanks, [("jar", "Підтримати через monobank", "heart", lambda: self._about_link(about.JAR)),
                         ("star", "Поставити зірку на GitHub", "star", lambda: self._about_link(about.REPO))])

        def arrange(event):
            wide = event.width >= max(b.winfo_reqwidth() for b in self.about_actions.values()) * 2 + 88
            row.columnconfigure(0, weight=1, uniform="about" if wide else "")
            row.columnconfigure(1, weight=int(wide), uniform="about" if wide else "")
            left.grid(row=0, column=0, sticky="nsew", padx=(0, 6 if wide else 0))
            right.grid(row=0 if wide else 1, column=int(wide), sticky="nsew",
                       padx=(6 if wide else 0, 0), pady=(0 if wide else 12, 0))
        row.bind("<Configure>", arrange)
        left.grid(row=0, column=0)
        right.grid(row=0, column=1)
        footer, links = self._screen_card(container, None)
        footer.pack(fill="x")
        self.about_links = [
            link(links, "Посібник ↗", about.guide_url(self.language)),
            link(links, "GitHub ↗", about.REPO),
            link(links, "Ліцензія GPL-3.0 ↗", about.REPO + "/blob/main/LICENSE"),
            self._action(links, tr("Сторонні компоненти"), self._about_licenses),
        ]
        author = ttk.Label(links, text="© 2026 keleriuss", style="Hint.TLabel")
        def fit_links(event):
            wide = event.width >= sum(b.winfo_reqwidth()+6 for b in self.about_links)+author.winfo_reqwidth()+8
            for i, button in enumerate(self.about_links):
                r, c = divmod(i, 4 if wide else 2)
                button.grid(row=r, column=c, padx=(0, 6), pady=(5 if r else 0), sticky="ew")
            author.grid(row=0 if wide else 2, column=4 if wide else 0, columnspan=1 if wide else 2,
                        sticky="e" if wide else "w", pady=(0 if wide else 8, 0))
        links.columnconfigure(4, weight=1)
        links.bind("<Configure>", fit_links)
        author.grid(row=0, column=4)
        return container, top

    def _build_settings(self, page):
        self._screen_header(page, tr('Програма / Параметри'), tr('Налаштування'))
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
                              (tr('Обробка відео'), tr('ФАЙЛИ')), (tr('Оформлення'), tr('ПРОГРАМА')),
                              (tr('Мова'), tr('ПРОГРАМА')), (tr('Про програму'), None)):
            if name == tr('Про програму'):
                groups[name] = self._build_about(area)
            else:
                groups[name] = self._screen_card(area, name, eyebrow, setup=name in connection_help.SITES)
            b = Control(sidebar, name, lambda n=name: select(n), UI_FONT, kind="filter")
            b.pack(anchor="w", fill="x", pady=(0, 5))
            buttons[name] = b
            self.form_controls.append(b)
        self.settings_section = select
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
        appearance = groups[tr('Оформлення')][1]
        ttk.Label(appearance, text=tr('Тема програми')).pack(anchor="w")
        self.theme_controls = {}
        for key,title in THEMES.items():
            def choose(k=key):
                self.theme_mode.set(k)
                self._choose_theme()
            b = self._action(appearance,tr(title),choose)
            b.pack(anchor="w",pady=3)
            self.theme_controls[key] = b
        self._action(storage, tr('Імпортувати зі старої папки'), self._migrate_from_folder).pack(anchor="w",pady=(12,0))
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
            narrow = event.width < 900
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
        self._action(settings, tr('Перевірити канал'), self._run, mark="play").pack(side="bottom", anchor="w")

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

    def _toggle_schedule(self):
        if self.schedule_enabled:
            self._disable_schedule()
        else:
            self._schedule()

    def _sync_schedule_time(self, *_):
        if self.schedule_enabled and self.vars["daily_time"].get().strip() != self.schedule_time:
            self.apply_time.pack(side="right", padx=8)
        else:
            self.apply_time.pack_forget()


    def _build_log(self, page):
        self._screen_header(page,tr('Діагностика / Події'),tr('Журнал виконання'))
        shell, panel = self._screen_card(page,tr('Події архіватора'))
        shell.pack(fill="both",expand=True)
        bar=ttk.Frame(panel)
        bar.pack(fill="x",pady=(0,10))
        self.log_level=tk.StringVar(value=tr('Усі'))
        self.log_filters = []
        for name in (tr('Усі'),tr('Попередження'),tr('Помилки')):
            def select(value=name):
                self.log_level.set(value)
                self._draw_log()
            button=self._action(bar,name,select)
            button.pack(side="left",padx=(0,5))
            self.log_filters.append(button)
        self._action(bar,tr('Оновити'),self._refresh_log).pack(side="right")
        self.log_empty=ttk.Label(panel,style="Hint.TLabel")
        self.log_empty.pack(anchor="w")
        content=self.log_content=ttk.Frame(panel)
        content.pack(fill="both",expand=True)
        self.logbox=tk.Text(content,wrap="word",state="disabled",width=1,height=1,padx=10,pady=8,
                            font=("Consolas" if WINDOWS else "monospace",10))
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
                self.logbox.insert("end",stamp+"   ","time")
                self.logbox.insert("end",level+"  ",level)
                self.logbox.insert("end",display_saved_message(message)+"\n")
            else:
                self.logbox.insert("end",line+"\n")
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
        ttk.Label(page, text=tr('Архів / Записи'), style="Status.TLabel").pack(anchor="w", pady=(0, 6))
        heading = ttk.Frame(page, style="Shell.TFrame")
        heading.pack(fill="x", pady=(0, 16))
        ttk.Label(heading, text=tr('Бібліотека записів'), style="LibraryTitle.TLabel").pack(side="left")
        self.add_button = Control(heading, tr('Додати VOD'), self._add_vod, UI_FONT, mark="plus", kind="primary")
        self.add_button.pack(side="right")
        filters = ttk.Frame(page, style="Shell.TFrame")
        filters.pack(fill="x", pady=(0, 10))
        filters.columnconfigure(0, weight=1)
        filter_options = ttk.Frame(filters, style="Shell.TFrame")
        filter_options.grid(row=0, column=0, sticky="w")
        self.delete_entry_button = Control(filters, tr('Видалити з бібліотеки'), self._delete_library_entry,
                                          UI_FONT, kind="outline")

        def fit_actions(_event):
            if self.delete_entry_button.winfo_manager():
                compact = filters.winfo_width() < filter_options.winfo_reqwidth() + self.delete_entry_button.winfo_reqwidth() + 12
                self.delete_entry_button.grid(row=int(compact), column=0 if compact else 1,
                                              sticky="e", pady=(4 if compact else 0, 0))

        filters.bind("<Configure>", fit_actions)
        self.delete_entry_button.bind("<Map>", fit_actions)
        self.filter_buttons = []
        for name in (tr('Усі'), tr('У черзі'), tr('Повні записи'), tr('Уривки'), tr('З помилкою')):
            button = Control(filter_options, name, lambda value=name: self._filter_library(value), UI_FONT, kind="filter")
            button.pack(side="left", padx=(0, 3))
            self.filter_buttons.append(button)
        self.library_body = ttk.Frame(page, style="Shell.TFrame")
        self.library_body.pack(fill="both", expand=True)
        self.library_body.columnconfigure(0, weight=3, uniform="library", minsize=250)
        self.library_body.columnconfigure(1, weight=2, uniform="library", minsize=205)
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
        self.card = Surface(self.library_body, width=1, height=1)
        self.card.grid(row=0, column=1, sticky="new", padx=(16, 0))
        self.card.columnconfigure(0, weight=1)
        panel = ttk.Frame(self.card)
        panel.grid(row=0, column=0, sticky="ew", padx=16, pady=16)
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=tr('ВИБРАНИЙ ЗАПИС'), style="Eyebrow.TLabel").grid(sticky="w")
        self.entry_title = ttk.Label(panel, style="RecordTitle.TLabel", wraplength=215)
        panel.bind("<Configure>", lambda e: self.entry_title.configure(wraplength=max(100, e.width-4)))
        self.entry_title.grid(row=1, column=0, sticky="ew", pady=(6, 10))
        self.duration = tk.Canvas(panel, width=1, height=self.add_button.winfo_reqheight(), bd=0, highlightthickness=0)
        self.duration.grid(row=2, column=0, sticky="ew")
        self.duration.bind("<Configure>", self._draw_duration)
        facts = ttk.Frame(panel)
        facts.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        facts.columnconfigure(1, weight=1)
        self.entry_facts = []
        for index, name in enumerate((tr('Тип'), tr('Стан'), tr('На диску'), "Telegram")):
            row = index * 2 + 1
            ttk.Separator(facts).grid(row=row-1, column=0, columnspan=2, sticky="ew")
            ttk.Label(facts, text=name, style="Hint.TLabel").grid(row=row, column=0, sticky="w", pady=5)
            value = ttk.Label(facts, anchor="e", wraplength=145)
            value.grid(row=row, column=1, sticky="ew")
            self.entry_facts.append(value)
        self.entry_actions = []
        actions = ttk.Frame(panel)
        actions.grid(row=4, column=0, sticky="ew", pady=8)
        for name, command in ((tr('Відкрити оригінал'), self._open_original), (tr('Повторити'), self._retry_vod),
                              (tr('Прибрати з черги'), self._remove_vod), (tr('Продовжити'), self._resume_selected)):
            self.entry_actions.append(Control(actions, name, command, UI_FONT, kind="outline", mark="folder" if name == tr('Відкрити оригінал') else None))
        self.entry_notes = tk.Text(panel, width=1, height=2, wrap="word", state="disabled", relief="flat",
                                   font=(UI_FONT, 9), padx=0)
        self.entry_notes.grid(row=5, column=0, sticky="nsew")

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

    def _draw_duration(self, event=None):
        if not self.active_theme: return
        p = PALETTES[self.active_theme]
        c = self.duration
        c.configure(bg=p["surface"])
        c.delete("all")
        width = c.winfo_width()
        if width < 5: return
        height = c.winfo_height()
        rounded(c, 1, 1, width-1, height-1, 7, p["control"], p["border"])
        icon(c, "film", 12, (height-18)/2, 18, p["accent"])
        c.create_text(width-12, height/2, text=self.duration_text, anchor="e", fill=p["accent"],
                      font=(UI_FONT, 12, "bold"))

    def _show_page(self, index: int) -> None:
        self.field_tip.place_forget()
        self.pages[self.current_page].pack_forget()
        self.current_page = index
        self.pages[index].pack(fill="both", expand=True)
        if index == 0:
            self._render_library()
        self._highlight_tab()

    def _cycle_page(self, direction: int) -> str:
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
            button.palette = palette
            button.paint()

    def _apply_theme(self) -> None:
        mode = self.theme_mode.get()
        for key, control in self.theme_controls.items():
            control.selected = key == mode
            control.paint()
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
        style.configure("Schedule.TEntry", padding=(8, 5, 33, 5))
        style.configure("ScheduleKey.TLabel", foreground=p["muted"], font=(UI_FONT, 9))
        style.configure("ScheduleValue.TLabel", font=(UI_FONT, 9, "bold"))
        style.configure("ScheduleOn.TLabel", foreground="#8ED6AD" if dark else "#23714A", font=(UI_FONT, 9, "bold"))
        style.configure("ScheduleError.TLabel", foreground="#FFAB98" if dark else "#AA3527", font=(UI_FONT, 9, "bold"))
        space = height - 18
        style.configure("Caption.TButton", padding=(15, space//2, 15, space-space//2))
        style.configure("TCombobox", padding=(5, 2), fieldbackground=p["field"],
                        foreground=p["ink"], background=p["control"], arrowcolor=p["ink"])
        style.map("TCombobox", fieldbackground=[("readonly", p["field"])],
                  foreground=[("disabled", p["disabled"]), ("readonly", p["ink"])],
                  selectbackground=[("readonly", p["field"])], selectforeground=[("readonly", p["ink"])],
                  bordercolor=[("focus", p["focus"])])
        # The dropdown is a Tk Listbox created lazily, outside the ttk style tree.
        for option, color in (("background", p["field"]), ("foreground", p["ink"]),
                              ("selectBackground", p["selected"]), ("selectForeground", p["selected_ink"])):
            self.root.option_add("*TCombobox*Listbox." + option, color)
        style.configure("TEntry", padding=(6, 2), fieldbackground=p["field"], insertcolor=p["ink"])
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
        style.configure("EntryTitle.TLabel", font=(UI_FONT, 14, "bold"))
        style.configure("RecordTitle.TLabel", font=(UI_FONT, 12, "bold"))
        style.configure("Brand.TLabel", background=p["surface"], font=(UI_FONT, 13, "bold"))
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
        self.navigation.configure(background=p["surface"])
        style.configure("LibraryTitle.TLabel", font=(UI_FONT, 20, "bold"), background=p["base"])
        style.configure("Eyebrow.TLabel", font=(UI_FONT, 8, "bold"), foreground=p["muted"])
        self.brand_mark.configure(bg=p["surface"])
        self.brand_mark.delete("all")
        rounded(self.brand_mark, 0, 0, 38, 38, 10, p["selected"])
        icon(self.brand_mark, "brand", 9, 9, 20, p["accent"])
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
        self.about_logo.configure(bg=p["surface"])
        self.about_logo.delete("all")
        rounded(self.about_logo, 0, 0, 45, 45, 11, p["selected"])
        icon(self.about_logo, "brand", 10, 10, 25, p["accent"])
        self._draw_duration()
        for c in self.form_canvases:
            c.configure(bg=p["base"])
        for card in self.form_cards:
            card.theme(p["base"],p["surface"],p["border"])
        for control in self.form_controls:
            control.palette=p
            control.paint()
        for tag,ink in (("time",p["muted"]),("INFO",p["accent"]),("WARNING",p["accent"]),("ERROR",p["ink"]),("CRITICAL",p["ink"])):
            self.logbox.tag_configure(tag,foreground=ink,spacing1=5,spacing3=5)
        self.logbox.configure(background=p["surface"], foreground=p["ink"], insertbackground=p["ink"],
                              selectbackground=p["selected"], selectforeground=p["selected_ink"],
                              borderwidth=0, highlightthickness=0, highlightbackground=p["border"])
        self._highlight_tab()
        self.root.after_idle(update_window_caption, self.root, dark)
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
        NoticeDialog(parent or self.root, title, message)

    def _confirm(self, title, message, *, parent=None):
        return bool(NoticeDialog(parent or self.root, title, message, question=True).result)

    def _collect(self) -> dict:
        data = {key: var.get().strip() for key, var in self.vars.items()}
        data["ARCHIVE_MODE"] = ARCHIVE_MODES.get((self.save_original.get(), self.send_telegram.get()), "")
        if data.get("VOD_QUALITY") == tr(DEFAULTS["VOD_QUALITY"]):
            data["VOD_QUALITY"] = DEFAULTS["VOD_QUALITY"]
        data["theme"] = self.theme_mode.get()
        data["ALBUM_SIZE"] = self.data["ALBUM_SIZE"]
        return data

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

    def _close(self) -> None:
        if self._installing:
            self._flash_status(tr("Дочекайтеся завершення оновлення."))
            return
        data = self._collect()
        if data != {**self.saved_settings, "theme": data["theme"]}:
            error = validate(data)
            if error:
                if not self._confirm(tr('Налаштування'), tr('{0}\n\nЗакрити без збереження змін?').format(error),
                                          parent=self.root):
                    return
            elif not self._save():
                return
        # Tk will no longer poll the lock. Hand pending requests to a background
        # worker which rechecks them under the same lock before doing any work.
        waiting = self._pending_jobs()
        if waiting and not (REQUESTS / "queue.stopped").exists():
            try:
                self._spawn_worker(local_files=all(key.startswith("file_") for key in waiting), queued=True)
            except OSError as exc:
                self._notice(tr('Архіватор'), tr('Не вдалося запустити архівацію.\n{0}').format(exc), parent=self.root)
                return
        self.root.destroy()

    def _save(self, update_schedule: bool = True, *, scheduled: bool = False) -> bool:
        data = self._collect()
        error = validate(data, scheduled=scheduled)
        if error:
            self._notice(tr('Налаштування'), error)
            return False
        try:
            old_config = read_config()
        except OSError as exc:
            self._notice(tr('Налаштування'), str(exc), parent=self.root)
            return False
        previous = old_config.get("STREAMER_LOGIN", "")
        if not previous and STATE.is_file():
            try:
                previous = json.loads(STATE.read_text(encoding="utf-8")).get("broadcaster")
            except (ValueError, OSError):
                previous = None
        data["STREAMER_LOGIN"] = data["STREAMER_LOGIN"].lower()
        if has_twitch_discovery(data) and previous and previous.lower() != data["STREAMER_LOGIN"]:
            if not self._confirm(tr('Зміна каналу'), tr('Змінити канал для автоматичної перевірки? Наявна черга збережеться.')):
                return False
        try:
            save_config({**old_config, **data})
        except OSError as exc:
            self._notice(tr('Налаштування'), tr('Не вдалося зберегти налаштування.\n{0}').format(exc), parent=self.root)
            return False
        self.saved_settings = self._collect()
        self._refresh_disk()
        if (WINDOWS and update_schedule and has_twitch_discovery(data)
                and old_config.get("daily_time") != data["daily_time"]
                and self._task_exists(TASK_NAME)):
            self._install_schedule(data["daily_time"])
        return True

    def _spawn_worker(self, *, local_files, queued, resume_queue=False):
        args = ["--run-once"]
        if local_files:
            args.append("--local-files")
        if queued:
            args.append("--queued")
        if resume_queue:
            args.append("--resume-queue")
        return subprocess.Popen(own_command(*args), cwd=ROOT, creationflags=HIDDEN_PROCESS)

    def _run(self, *, local_files=False, queued=False, resume_queue=False) -> None:
        if not resume_queue and (REQUESTS / "queue.stopped").exists():
            self._flash_status(tr('Чергу зупинено. Натисніть «Продовжити».'))
            return
        if self.process and self.process.poll() is None:
            self._notice(tr('Архіватор'), tr('Архівація вже працює.'))
            return
        if not queued and not self._save():
            return
        try:
            self.process = self._spawn_worker(local_files=local_files, queued=queued, resume_queue=resume_queue)
        except OSError as exc:
            self._notice(tr('Архіватор'), tr('Не вдалося запустити архівацію.\n{0}').format(exc), parent=self.root)
            return
        if self.status_timer is not None:
            self.status.set("")

    def _schedule(self) -> None:
        if not self._save(update_schedule=False, scheduled=True):
            return
        self._install_schedule(self.vars["daily_time"].get())

    def _task_exists(self, name: str) -> bool:
        result = subprocess.run(["schtasks", "/query", "/tn", name],
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return result.returncode == 0

    def _install_schedule(self, time: str) -> None:
        if not WINDOWS:
            self._change_linux_schedule(time)
            return
        try:
            who = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"], text=True,
                                          errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
            sid = next(csv.reader(who.strip().splitlines()))[1]
            if not re.fullmatch(r"S-1-(?:\d+-)+\d+", sid):
                raise ValueError(tr('Не вдалося визначити SID користувача Windows.'))
            with TemporaryDirectory(dir=ROOT) as folder:
                xml_file = Path(folder) / "task.xml"
                xml_file.write_text(schedule_xml(time, sid), encoding="utf-16")
                result = subprocess.run(["schtasks", "/create", "/f", "/tn", TASK_NAME,
                                         "/xml", str(xml_file)], capture_output=True, text=True,
                                        errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
                if result.returncode:
                    raise OSError((result.stderr or result.stdout).strip())
            if self._task_exists(LOGON_TASK_NAME):
                subprocess.run(["schtasks", "/delete", "/f", "/tn", LOGON_TASK_NAME],
                               check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, ValueError, subprocess.CalledProcessError, IndexError, StopIteration) as exc:
            self._notice(tr('Розклад'), str(exc))
            return
        self.schedule_time = time
        self._flash_status(tr('Щоденну перевірку встановлено на {0} та при вході у Windows').format(time))
        self._check_schedule()

    def _show_schedule_info(self, info, error=""):
        enabled = None if error else info.get("Enabled", False)
        self.schedule_enabled = enabled
        self.schedule_switch.state(["selected" if enabled else "!selected",
                                    "disabled" if error else "!disabled"])
        self.apply_time.state(["!disabled"])
        self._sync_schedule_time()
        if error:
            self.schedule_status.set("● " + tr('Помилка'))
            self.schedule_badge.configure(style="ScheduleError.TLabel")
            self.status.set(error)
        else:
            if self.status.get() == self.schedule_error:
                self.status.set("")
            self.schedule_status.set("● " + (tr('Увімкнено') if enabled else tr('Вимкнено')))
            self.schedule_badge.configure(style="ScheduleOn.TLabel" if enabled else "Hint.TLabel")
        self.schedule_error = error

        def short_time(value):
            match = re.search(r"(\d{4})-(\d{2})-(\d{2}) (\d{2}:\d{2})", value or "")
            if not match or int(match[1]) < 2000:
                return "—"
            return tr('{0}.{1} о {2}').format(match[3], match[2], match[4])

        values = {"next": short_time(info.get("Next")) if enabled else "—",
                  "last": short_time(info.get("Last")), "retries": tr('До 3')}
        if WINDOWS and info:
            values["catch_up"] = tr('Так') if info["CatchUp"] else tr('Ні')
            values["network"] = tr('Так') if info["Network"] else tr('Ні')
            if values["last"] != "—":
                values["result"] = str(info["Result"])
        elif info:
            states = {"active": tr('активний'), "inactive": tr('неактивний'), "failed": tr('помилка')}
            values["timer"] = states.get(info.get("ActiveState"), tr('невідомий стан'))
        for key, label in self.schedule_values.items():
            label.configure(text=values.get(key, "—"))

    def _check_schedule(self) -> None:
        if self.linux_schedule_busy:
            return
        generation = self.schedule_query = object()
        for button in self.schedule_buttons:
            button.state(["disabled"])
        self.schedule_status.set(tr('Перевірка…'))
        self.schedule_badge.configure(style="Hint.TLabel")

        def finish(info, error=""):
            if generation is self.schedule_query:
                self._show_schedule_info(info, error)

        def query() -> None:
            if not WINDOWS:
                try:
                    info = linux_timer_info()
                    if info.get("LoadState") == "not-found":
                        info = {}
                    else:
                        info.update(Enabled=info.get("UnitFileState") in ("enabled", "enabled-runtime"),
                                    Next=info.get("NextElapseUSecRealtime"), Last=info.get("LastTriggerUSec"))
                    self.root.after(0, finish, info)
                except OSError as exc:
                    self.root.after(0, finish, {}, str(exc))
                return
            script = (
                "$ErrorActionPreference='Stop'; "
                "$s=New-Object -ComObject Schedule.Service; $s.Connect(); "
                "try {$t=$s.GetFolder('\u005c').GetTask('Twitch VOD Archiver')} "
                "catch {if ($_.Exception.HResult -eq -2147024894) {exit 2}; throw}; "
                "[pscustomobject]@{Enabled=$t.Enabled; CatchUp=$t.Definition.Settings.StartWhenAvailable; "
                "Network=$t.Definition.Settings.RunOnlyIfNetworkAvailable; "
                "Next=$t.NextRunTime.ToString('yyyy-MM-dd HH:mm'); "
                "Last=$t.LastRunTime.ToString('yyyy-MM-dd HH:mm'); Result=$t.LastTaskResult} "
                "| ConvertTo-Json -Compress"
            )
            try:
                result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                        capture_output=True, text=True, errors="replace", timeout=10,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                if result.returncode == 2:
                    info = {}
                else:
                    result.check_returncode()
                    info = json.loads(result.stdout)
                    flags = ("Enabled", "CatchUp", "Network")
                    if (not isinstance(info, dict) or not all(isinstance(info.get(k), bool) for k in flags)
                            or not all(isinstance(info.get(k), str) for k in ("Next", "Last"))
                            or not isinstance(info.get("Result"), int)):
                        raise ValueError("Missing Windows task properties")
                self.root.after(0, finish, info)
            except (OSError, ValueError, subprocess.SubprocessError):
                self.root.after(0, finish, {}, tr('Не вдалося прочитати розклад Windows.'))
        threading.Thread(target=query, daemon=True).start()

    def _change_linux_schedule(self, time: str | None) -> None:
        if self.linux_schedule_busy:
            return
        self.linux_schedule_busy = True
        self.schedule_query = None
        for button in self.schedule_buttons:
            button.state(["disabled"])
        self.schedule_status.set(tr('Перевірка…'))
        error = None

        def change() -> None:
            nonlocal error
            try:
                if time is not None:
                    install_linux_schedule(time)
                elif linux_timer_info().get("LoadState") != "not-found":
                    linux_systemctl("disable", "--now", LINUX_TIMER)
            except (OSError, ValueError) as exc:
                error = exc

        def finish() -> None:
            if worker.is_alive():
                self.root.after(80, finish)
                return
            self.linux_schedule_busy = False
            if error is not None:
                self._notice(tr('Розклад'), str(error), parent=self.root)
            else:
                if time is not None:
                    self.schedule_time = time
                self._flash_status(tr('Щоденну перевірку встановлено на {0}').format(time) if time is not None else tr('Розклад вимкнено'))
            self._check_schedule()

        worker = threading.Thread(target=change)
        worker.start()
        self.root.after(80, finish)

    def _disable_schedule(self) -> None:
        if not WINDOWS:
            self._change_linux_schedule(None)
            return
        for name in (TASK_NAME, LOGON_TASK_NAME):
            if self._task_exists(name):
                result = subprocess.run(["schtasks", "/delete", "/f", "/tn", name],
                                        capture_output=True, text=True,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                if result.returncode:
                    self._notice(tr('Розклад'), (result.stderr or result.stdout).strip())
                    return
        self._flash_status(tr('Розклад вимкнено'))
        self._check_schedule()

    def _ask_threadsafe(self, label: str, secret: bool = False) -> str:
        event = threading.Event()
        answer: list[str | None] = [None]
        def show() -> None:
            answer[0] = TextDialog(self.root, tr('Вхід у Telegram'), label, secret=secret).result
            event.set()
        self.root.after(0, show)
        event.wait()
        if answer[0] is None:
            raise RuntimeError(tr('Вхід скасовано'))
        return answer[0]

    def _login(self, *, choose=False) -> None:
        if self.telegram_busy:
            self._notice("Telegram", tr('Зачекайте, триває підключення до Telegram.'))
            return
        data = self._collect()
        if not data.get("TG_API_ID", "").isdigit() or not data.get("TG_API_HASH"):
            self._notice("Telegram", tr('Вкажи Telegram API ID та API Hash.'))
            return
        session = ROOT / "tg.session"
        login_first = tr('Спочатку натисніть «Увійти в Telegram».')
        if choose and not session.is_file():
            self._notice("Telegram", login_first)
            return
        if worker_running() is not False:
            self._notice("Telegram", tr('Зачекайте, доки архіватор завершить роботу з Telegram.'))
            return
        # A new user must be able to sign in before a channel is known.
        pick_channel = choose or not data.get("TG_CHANNEL")
        self.telegram_busy = True
        self.status.set(tr('Отримання списку каналів…') if choose else tr('Вхід у Telegram…'))

        def finish(channels=None, error=None):
            self.telegram_busy = False
            self.status.set("")
            if error:
                self._notice("Telegram", error)
                return
            current = self._collect()
            if any(current.get(key) != data.get(key) for key in ("TG_API_ID", "TG_API_HASH", "TG_PHONE", "TG_CHANNEL")):
                self._notice("Telegram", tr('Дані Telegram змінилися. Спробуйте ще раз.'))
                return
            if not choose:
                self._flash_status(tr('Вхід у Telegram виконано'))
            if pick_channel:
                if not channels:
                    self._notice("Telegram", tr('Немає каналів, у яких цей обліковий запис може публікувати. Перевірте права адміністратора.'))
                    return
                selected = ChannelDialog(self.root, channels, data.get("TG_CHANNEL", "")).result
                if not selected:
                    return
                self.vars["TG_CHANNEL"].set(selected)
            if not choose:
                self._save()

        def work() -> None:
            async def connect():
                if not choose:
                    prepare_environment(data)
                from telethon import TelegramClient
                if not choose:
                    phone = data.get("TG_PHONE") or self._ask_threadsafe(tr('Номер телефону з кодом країни'))
                if WINDOWS:
                    if not private_settings.restrict_session(session, create=not choose):
                        raise RuntimeError(login_first)
                client = TelegramClient(str(session), int(data["TG_API_ID"]), data["TG_API_HASH"])
                try:
                    if choose:
                        await client.connect()
                        if not await client.is_user_authorized():
                            raise RuntimeError(login_first)
                    else:
                        await client.start(phone=phone,
                                           code_callback=lambda: self._ask_threadsafe(tr('Код із Telegram')),
                                           password=lambda: self._ask_threadsafe(tr('Пароль 2FA'), True))
                    dialogs = await client.get_dialogs()
                    if pick_channel:
                        return connection_help.publishing_channels(dialogs)
                finally:
                    await client.disconnect()
            try:
                channels = asyncio.run(connect())
            except Exception as exc:
                self.root.after(0, lambda msg=str(exc) or tr('Не вдалося підключитися до Telegram.'): finish(error=msg))
            else:
                self.root.after(0, lambda: finish(channels))
        threading.Thread(target=work, daemon=True).start()

    def _migrate_from_folder(self) -> None:
        selected = filedialog.askdirectory(title=tr('Виберіть папку старого Twitch VOD Archiver'),
                                           mustexist=True, parent=self.root)
        if not selected:
            return
        source = Path(selected)
        if not any((source / name).is_file() for name in ("state.json", "tg.session", "run.bat")):
            self._notice(tr('Перенесення даних'), tr('У вибраній папці немає state.json, tg.session або run.bat.'))
            return
        copied = []
        try:
            current = read_config()
            imported = read_batch_settings(source)
            if WINDOWS:
                private_settings.restrict_session(ROOT / "tg.session")
            for name in ("tg.session", "state.json"):
                src, dst = source / name, ROOT / name
                if not src.is_file() or dst.exists():
                    continue
                if WINDOWS and name == "tg.session":
                    # Stage privately on the same volume. Windows rename refuses an existing target.
                    with TemporaryDirectory(dir=ROOT) as folder:
                        staged = Path(folder) / name
                        private_settings.restrict_session(staged, create=True)
                        with src.open("rb") as old, staged.open("wb") as new:
                            shutil.copyfileobj(old, new)
                        staged.rename(dst)
                else:
                    shutil.copy2(src, dst)
                copied.append(name)
            if imported:
                save_config({**current, **self._collect(), **imported})
                for key, value in imported.items():
                    self.vars[key].set(value)
                self.saved_settings = self._collect()
                copied.append(tr('налаштування з run.bat'))
        except OSError as exc:
            self._notice(tr('Перенесення даних'), str(exc))
            return
        self._refresh_history()
        if copied:
            self._flash_status(tr('Перенесено: ') + ", ".join(copied))
        else:
            self._notice(tr('Перенесення даних'), tr('Потрібні файли вже є поруч із програмою.'))

    def _read_state(self) -> dict:
        for path in (STATE, STATE.with_suffix(".json.bak")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("seen"), dict) and all(
                        isinstance(entry, dict) for entry in data["seen"].values()):
                    return data
            except (OSError, ValueError):
                continue
        return {}

    def _queue_vod(self, video_id: str, options=None) -> bool:
        resume = options == {"resume_paused": True}
        if not resume and ((REQUESTS / f"{video_id}.pause").exists()
                           or self._read_state().get("seen", {}).get(video_id, {}).get("status") == "paused"):
            self._notice(tr('Завдання зупинено'), tr('Вибери цей запис у бібліотеці й натисни «Продовжити».'))
            return False
        if not self._save():
            return False
        try:
            REQUESTS.mkdir(exist_ok=True)
            target = REQUESTS / f"{video_id}.json"
            if options is None:
                target.touch()
            else:
                temp = REQUESTS / f"{uuid.uuid4().hex}.tmp"
                temp.write_text(json.dumps(options), encoding="utf-8")
                temp.replace(target)
        except OSError as exc:
            self._notice(tr('Черга VOD'), str(exc))
            return False
        self.waiting_jobs.add(video_id)
        self._start_pending()
        if video_id in self.waiting_jobs:
            message = (tr('Відео додано до зупиненої черги.') if (REQUESTS / "queue.stopped").exists()
                       else tr('Відео додано до черги. Очікує завершення поточного завдання.'))
            self._flash_status(message)
            log_queue_wait(message)
        return True

    def _pending_jobs(self):
        return {key for key in self.waiting_jobs if (REQUESTS / f"{key}.json").is_file()}

    def _start_pending(self):
        if not self.waiting_jobs or (REQUESTS / "queue.stopped").exists():
            return
        self.waiting_jobs = self._pending_jobs()
        if not self.waiting_jobs:
            if self.status.get() == tr('Відео додано до черги. Очікує завершення поточного завдання.'):
                self.status.set("")
            return
        if self.process is None and worker_running() is False:
            self.launched_jobs, self.waiting_jobs = self.waiting_jobs, set()
            self._run(local_files=all(key.startswith("file_") for key in self.launched_jobs), queued=True)

    def _pause_active(self):
        progress = read_run_json(PROGRESS)
        target = progress.get("job_id")
        if not target or self.active_display != (progress.get("run_id"), target) or worker_running() is not True:
            return
        try:
            REQUESTS.mkdir(exist_ok=True)
            temp = REQUESTS / f"{uuid.uuid4().hex}.tmp"
            temp.write_text(target, encoding="utf-8")
            temp.replace(REQUESTS / "queue.stopped")
            self.status.set(tr('Зупиняю чергу…'))
            self.stop_button.grid_remove()
        except OSError as exc:
            self._notice(tr('Зупинити'), str(exc))

    def _resume_selected(self):
        selected = self.table.selection()
        if selected:
            self._resume_job(selected[0])

    def _resume_displayed(self):
        if self.paused_display:
            self._resume_job(self.paused_display)

    def _resume_job(self, key):
        if (REQUESTS / "queue.stopped").exists():
            self._run(resume_queue=True)
        elif self.state_snapshot.get("seen", {}).get(key, {}).get("status") == "paused":
            self._queue_vod(key, {"resume_paused": True})

    def _build_compose(self, page):
        page.configure(padding=(30, 10, 30, 8))
        self._screen_header(page,tr('Ручне завантаження / Нове завдання'),tr('Додати VOD'))
        source_bar = ttk.Frame(page, style="Shell.TFrame")
        source_bar.pack(fill="x", pady=(0, 10))
        self.source_buttons = {}
        for source, label in (("twitch", tr('Посилання на Twitch')), ("file", tr('Файл з диска'))):
            button = Control(source_bar, label, lambda s=source: self._select_source(s), UI_FONT, kind="filter")
            button.pack(side="left", padx=(0, 5))
            self.source_buttons[source] = button
            self.form_controls.append(button)
        host = self._scroll_area(page)
        self.compose_canvas = host.master
        host.columnconfigure(0, weight=1)
        self.file_card, file_form = self._screen_card(host, tr('Надсилання в Telegram'), back=True)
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
        body.columnconfigure(0,weight=2,uniform="vod")
        body.columnconfigure(1,weight=1,uniform="vod")
        shell, form=self._screen_card(body,tr('Запис Twitch'),back=True)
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
        extra, box=self._screen_card(side,tr('Додаткові параметри'))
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
        self._action(self.submit_bar,tr('Додати до черги'),self._submit_vod,True,"plus").pack(side="right")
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
        selected = filedialog.askopenfilename(parent=self.root, title=tr('Вибрати файл'),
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
        try:
            stat = path.stat()
        except OSError as exc:
            self._notice(tr('Файл у Telegram'), str(exc), parent=self.root)
            return
        identity = f"{os.path.normcase(str(path))}|{stat.st_size}|{stat.st_mtime_ns}"
        options = {"source_file": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        if self.file_skip_full.get():
            video = self._video_id(self.file_vod_url.get())
            if not video:
                self._notice(tr('Файл у Telegram'), tr('Вставте посилання на запис Twitch.'), parent=self.root)
                self.file_link_entry.focus_set()
                return
            options["skip_twitch_vod"] = video
        if excerpt:
            identity += f"|clip|{excerpt['start']}|{excerpt['end']}"
            options["local_clip"] = excerpt
        job = "file_" + uuid.uuid5(uuid.NAMESPACE_URL, identity).hex
        if "skip_twitch_vod" not in options and self._read_state().get("seen", {}).get(job, {}).get("status") == "ok":
            self._notice(tr('Файл у Telegram'), tr('Цей файл уже надіслано.'), parent=self.root)
            return
        if self._queue_vod(job, options):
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
            self.library_filter.set(tr('У черзі'))
            self._show_page(0)
            self._refresh_history()

    def _select_source(self, source):
        self.compose_canvas.yview_moveto(0)
        for key, button in self.source_buttons.items():
            button.selected = key == source
            button.paint()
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
        self._show_page(4)
        self._select_source("twitch")

    def _video_id(self, url=None):
        url = self.vod_url.get() if url is None else url
        match=re.fullmatch(r"https://(?:www\.)?twitch\.tv/videos/([0-9]+)/?(?:[?#].*)?",url.strip())
        return match.group(1) if match else None

    def _url_changed(self,*_):
        self.probe_generation+=1
        generation=self.probe_generation
        if self.probe_after is not None:
            self.root.after_cancel(self.probe_after)
            self.probe_after=None
        best=tr('Найкраща доступна')
        self.quality_picker.configure(values=(best,))
        self.vod_quality.set(best)
        self.vod_status.set("")
        video=self._video_id()
        if not video: return
        cookies=self.vars["TWITCH_COOKIES"].get()
        def begin():
            self.probe_after=None
            self.vod_status.set(tr('Отримання доступної якості…'))
            results=queue.Queue()
            def worker():
                try:
                    import vod_stream
                    with vod_stream.open_twitch(cookies) as client:
                        formats=vod_stream.variants(client,f"https://www.twitch.tv/videos/{video}")
                    results.put(([best,*dict.fromkeys(vod_stream.label(f) for f in formats)],""))
                except Exception:
                    results.put(([best],tr('Можна використати автоматичний вибір якості.')))
            def poll():
                if generation!=self.probe_generation: return
                try: choices,note=results.get_nowait()
                except queue.Empty:
                    self.root.after(150,poll)
                    return
                self.quality_picker.configure(values=choices)
                self.vod_status.set(note)
            threading.Thread(target=worker,daemon=True).start()
            self.root.after(150,poll)
        self.probe_after=self.root.after(550,begin)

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
        opts=dict(start=start,end=end,quality=(DEFAULTS["VOD_QUALITY"] if self.vod_quality.get() == tr(DEFAULTS["VOD_QUALITY"]) else self.vod_quality.get()),track=self.track.get(),unmute=self.unmute.get())
        if job!=video: opts["skip_full"]=self.skip_full.get()
        if self._queue_vod(job,opts):
            self.vod_url.set("")
            self.vod_clip.set(False)
            for flag in (self.track,self.unmute,self.skip_full): flag.set(False)
            for fields in self.vod_times:
                for field in fields: field.set("")
            self.library_filter.set(tr('У черзі'))
            self._show_page(0)
            self._refresh_history()

    def _retry_vod(self) -> None:
        selected = self.table.selection()
        if not selected:
            self._notice(tr('Повторити'), tr('Вибери запис в історії VOD.'))
            return
        video_id = selected[0]
        entry = self._read_state().get("seen", {}).get(video_id, {})
        if entry.get("status") == "ok" or (
                entry.get("status") == "local" and self._collect()["ARCHIVE_MODE"] == "disk"):
            self._notice(tr('Повторити'), tr('Запис уже оброблений для поточного режиму.'))
            return
        self._queue_vod(video_id)

    def _remove_vod(self) -> None:
        self._remove_selected(from_library=False)

    def _delete_library_entry(self) -> None:
        self._remove_selected(from_library=True)

    def _remove_selected(self, *, from_library: bool) -> None:
        title = tr('Видалити з бібліотеки') if from_library else tr('Черга VOD')
        selected = self.table.selection()
        if not selected:
            self._notice(title, tr('Вибери запис в історії VOD.'), parent=self.root)
            return
        video_id = selected[0]
        entry = self._read_state().get("seen", {}).get(video_id, {})
        if not from_library and entry.get("status") in ("ok", "local", "skipped_first_run", "removed"):
            self._notice(title, tr('Цей запис уже поза чергою.'), parent=self.root)
            return
        if from_library:
            name = entry.get("title") or self.table.rows[video_id][1]
            if not self._confirm(title, tr('Видалити «{0}» з бібліотеки? Запис зникне з черги, файли залишаться на диску.').format(name)):
                return
        command = "--delete-library-entry" if from_library else "--remove-vod"
        try:
            result = subprocess.run(own_command(command, video_id), cwd=ROOT,
                                    creationflags=HIDDEN_PROCESS, timeout=10)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._notice(title, str(exc), parent=self.root)
            return
        if result.returncode == 0:
            self.waiting_jobs.discard(video_id)
            self._refresh_history()
            if from_library:
                self._flash_status(tr('Запис видалено з бібліотеки. Файли збережено.'))
            else:
                self._flash_status(tr('VOD {0} прибрано з черги. Файли збережено.').format(video_id))
        elif result.returncode == 4:
            self._notice(title, tr('Зупини поточне завдання або дочекайся завершення архівації та спробуй ще раз.'), parent=self.root)
        else:
            self._notice(title, tr('Не вдалося прибрати VOD. Перевір журнал програми.'), parent=self.root)

    def _open_original(self) -> None:
        selected = self.table.selection()
        entry = self._read_state().get("seen", {}).get(selected[0], {}) if selected else {}
        path = archive_video_path(entry.get("original_path"), self.vars["ARCHIVE_DIR"].get())
        if path:
            if not WINDOWS:
                def open_file() -> None:
                    try:
                        subprocess.run(["xdg-open", str(Path(path).resolve())], check=True,
                                       env=linux_host_environment())
                    except (OSError, subprocess.CalledProcessError):
                        self.root.after(0, self._notice, tr('Оригінал VOD'),
                                        tr('Не вдалося відкрити файл. Перевір xdg-utils і типовий відеопрогравач.'))
                threading.Thread(target=open_file, daemon=True).start()
                return
            try:
                os.startfile(path)
                return
            except OSError as exc:
                self._notice(tr('Оригінал VOD'), str(exc))
                return
        self._notice(tr('Оригінал VOD'), tr('У вибраній папці архіву немає доступного відео за цим шляхом.'))

    @staticmethod
    def _check_library_paths(checks) -> None:
        while (job := checks.get()) is not None:
            path, folder, result = job
            try:
                saved = archive_video_path(path, folder) is not None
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
        if cached and time.monotonic() < cached[0]:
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
            cache[key] = (time.monotonic() + 5, saved)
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
            button.pack(before=before, anchor="w", pady=2)
        else:
            button.pack_forget()

    def _show_entry(self, _event=None) -> None:
        selected = self.table.selection()
        entry = self.state_snapshot.get("seen", {}).get(selected[0], {}) if selected else {}
        for button in self.entry_actions:
            button.pack_forget()
        values = self.table.rows[selected[0]] if selected else ()
        if values:
            if not self.delete_entry_button.winfo_manager():
                self.delete_entry_button.grid(row=0, column=1, sticky="e")
        else:
            self.delete_entry_button.grid_remove()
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
                    button.pack(anchor="w", pady=2)
        self.duration_text = duration
        if duration:
            self._draw_duration()
            self.duration.grid()
        else:
            self.duration.grid_remove()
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

    def _refresh_history(self) -> None:
        modified = []
        for path in (STATE, STATE.with_suffix(".json.bak")):
            try:
                modified.append(path.stat().st_mtime_ns)
            except OSError:
                modified.append(None)
        try:
            pending = tuple(sorted(path.stem for path in REQUESTS.glob("*.json")
                                   if re.fullmatch(r"(?:[0-9]+(?:_clip_[0-9]+_(?:end|[0-9]+))?|file_[0-9a-f]{32})", path.stem)))
        except OSError:
            pending = ()
        modified.append(pending)
        pause_files = tuple(sorted(path.stem for path in REQUESTS.glob("*.pause")))
        try:
            pause_files += ((REQUESTS / "queue.stopped").read_text(encoding="utf-8").strip(),)
        except OSError:
            pass
        interrupted = pause_files if pause_files and worker_running() is False else ()
        modified.append(interrupted)
        if modified == self.state_mtime:
            return
        snapshot = self._read_state()
        if not snapshot and any(value is not None for value in modified[:2]):
            return  # Windows may temporarily block a read while the worker replaces the state.
        self.state_mtime = modified
        for key in interrupted:
            entry = snapshot.get("seen", {}).get(key)
            if entry and entry.get("status") not in ("ok", "local", "removed", "skipped_first_run"):
                entry["status"] = "paused"
        self.state_snapshot = snapshot
        self._library_paths = {}  # In-flight results belong to the previous snapshot's cache.
        self.pending_requests = pending
        self._render_library()

    def _render_library(self):
        rows = {}
        seen = self.state_snapshot.get("seen", {})
        pending = set(getattr(self, "pending_requests", ()))
        records = {**dict.fromkeys(pending, {}), **seen}
        records = {key: entry for key, entry in records.items() if not entry.get("library_deleted")}
        category = self.library_filter.get()
        in_queue = category == tr('У черзі')
        statuses = {"ok": tr('Завершено'), "local": tr('Лише на диск'), "queued": tr('У черзі'),
                    "failed": tr('Помилка'), "skipped": tr('Очікує повтору'), "skipped_first_run": tr('Пропущено'),
                    "unavailable": tr('Недоступний'), "restricted": tr('Потрібен доступ'), "invalid": tr('Непридатний'),
                    "removed": tr('Поза чергою'), "clip_sent": tr('Уривок надіслано'), "paused": tr('Зупинено')}
        for vod_id, entry in sorted(records.items(), key=lambda item: item[1].get("created_at") or "", reverse=True):
            status = entry.get("status", "queued")
            if in_queue and vod_id not in pending and status not in ("queued", "failed", "skipped", "paused"):
                continue
            clip = "_clip_" in vod_id or bool(entry.get("local_clip"))
            if ((category == tr('Уривки') and not clip) or (category == tr('Повні записи') and clip)
                    or (category == tr('З помилкою') and status not in ("failed", "invalid", "unavailable", "restricted")
                        and not entry.get("error"))):
                continue
            parts = (f"{entry.get('parts_done', 0)}/{entry['parts_total']}"
                     if entry.get("parts_total") else (tr('Надіслано') if entry.get("status") == "ok" else "—"))
            kind = tr('Уривок') if clip else tr('Локальний файл') if vod_id.startswith("file_") else tr('Повний запис')
            subtitle = " · ".join(filter(None, (kind, duration_text(entry, clip))))
            status_label = statuses.get(status, status)
            if status == "clip_sent" and entry.get("skipped_for_clip", "").startswith("file_"):
                status_label = tr('Пропущено після надсилання файла')
            rows[vod_id] = ((entry.get("created_at") or "")[:16].replace("T", " "),
                            entry.get("title") or f"VOD {vod_id}",
                            tr('Очікує запуску') if vod_id in pending else status_label,
                            entry.get("original_path"), parts, subtitle)
        self.table.set_rows(rows)
        for button in self.filter_buttons:
            button.selected = button.label == category
            button.paint()
        listing = self.list_host.master
        if rows:
            self.empty.grid_remove()
            listing.grid()
            self.card.grid()
        else:
            listing.grid_remove()
            self.card.grid_remove()
            self.empty.grid(row=0, column=0, columnspan=2, sticky="nsew")
            if in_queue:
                title = tr('Черга порожня')
                hint = tr('Тут видно записи, які чекають на архівацію або повторну спробу.')
            elif records:
                title, hint = tr('За цим фільтром записів немає'), tr('Виберіть інший фільтр.')
            else:
                title, hint = tr('Бібліотека порожня'), tr('Додайте посилання на Twitch, щоб зберегти перший запис.')
            self.empty_title.configure(text=title)
            self.empty_hint.configure(text=hint)
        self._show_entry()

    def _refresh_log(self) -> None:
        try:
            with LOG.open("rb") as file:
                stat = os.fstat(file.fileno())
                identity = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns
                if identity == self.log_file_id:
                    return
                if stat.st_size > 200_000:
                    file.seek(stat.st_size-200_000)
                    file.readline()
                self.log_text = file.read().decode("utf-8",errors="replace")
                self.log_file_id = identity
        except FileNotFoundError:
            if self.log_file_id is None: return
            self.log_file_id = None
            self.log_text = ""
        except OSError:
            return
        self._draw_log()

    def _queue_disk_refresh(self, *_args) -> None:
        if getattr(self, "_disk_refresh_job", None):
            self.root.after_cancel(self._disk_refresh_job)
        def update() -> None:
            self._disk_refresh_job = None
            self._refresh_disk()
        self._disk_refresh_job = self.root.after(200, update)

    def _refresh_disk(self) -> None:
        selected = self.vars["DOWNLOAD_DIR"].get().strip()
        directory = ROOT / (selected or "downloads")
        drive = directory.drive or directory.anchor
        prefix = f"{drive} · " if selected else tr('Типово: downloads · {0} · ').format(drive)
        try:
            while not directory.exists() and directory.parent != directory:
                directory = directory.parent
            free_gib = shutil.disk_usage(directory).free / 1024**3
            self.disk_status.set(tr('{0}Вільно {1:.1f} ГіБ').format(prefix, free_gib))
        except (OSError, ValueError):
            self.disk_status.set(tr('{0}Не вдалося визначити вільне місце').format(prefix))

    def _refresh(self) -> None:
        self._apply_theme()
        self._refresh_history()
        self._refresh_log()
        self._refresh_disk()
        label, percent = run_status(self.state_snapshot.get("last_check"))
        progress = read_run_json(PROGRESS)
        job = progress.get("job_id")
        stopped = (REQUESTS / "queue.stopped").exists()
        if self.status.get() == tr('Зупиняю чергу…'):
            self.status.set("")
        self.active_display = None
        self.paused_display = None
        if stopped:
            if worker_running() is False:
                self.paused_display = "queue"
                label, percent = tr('Чергу зупинено'), None
            else:
                label = tr('Зупиняю чергу…')
        elif label.startswith(tr('Працює')) and isinstance(job, str) and re.fullmatch(
                r"(?:[0-9]+(?:_clip_[0-9]+_(?:end|[0-9]+))?|file_[0-9a-f]{32})", job):
            if (REQUESTS / f"{job}.pause").exists():
                label = tr('Зупиняю завдання…')
            else:
                self.active_display = (progress.get("run_id"), job)
        elif worker_running() is False:
            paused = [key for key, entry in self.state_snapshot.get("seen", {}).items()
                      if entry.get("status") == "paused" and key not in self.pending_requests]
            selected = self.table.selection()
            if paused:
                self.paused_display = selected[0] if selected and selected[0] in paused else paused[0]
                label = tr('Зупинено · ') + (self.state_snapshot["seen"][self.paused_display].get("title") or self.paused_display)
        # Keep the control beside the bar, or beside the text for stages without a percentage.
        has_bar = percent is not None
        has_button = self.active_display or self.paused_display
        self.status_area.grid_configure(columnspan=1 if has_button and not has_bar else 2)
        for visible, button in ((self.active_display, self.stop_button), (self.paused_display, self.resume_button)):
            if visible:
                button.grid(row=0 if has_bar else 1, column=1, padx=(8, 0), sticky="e")
            else:
                button.grid_remove()
        if label != self.stage.get():
            self.stage.set(label)
        if not has_bar:
            self.progress.grid_remove()
        else:
            self.progress["value"] = percent
            self.progress.grid(row=0, column=0, sticky="ew", pady=4)
        if self.process and self.process.poll() is not None:
            code = self.process.returncode
            if code == 4:
                self.waiting_jobs.update(self.launched_jobs)
            self.launched_jobs.clear()
            if code == 4:
                self._flash_status(tr('Інший запуск уже працює'))
            self.process = None
        self._start_pending()
        self.root.after(1000, self._refresh)


if __name__ == "__main__":
    for key in PRIVATE_FIELDS:
        os.environ.pop(key, None)
    if not WINDOWS:
        os.umask(0o077)
    frozen = getattr(sys, "frozen", False)
    applying = frozen and len(sys.argv) == 3 and sys.argv[1] == "--apply-update"
    updated = frozen and len(sys.argv) == 3 and sys.argv[1] == "--updated"
    rollback = frozen and len(sys.argv) == 3 and sys.argv[1] == "--update-failed"
    if applying:
        sys.exit(updater.run_helper(ROOT, sys.argv[2]))
    if frozen and not updated:
        # All modes, including scheduled attempts, must finish before a file swap.
        try:
            running_handle = updater.session(ROOT)
        except OSError:
            sys.exit(7)
    if "--scheduled" in sys.argv:
        sys.exit(run_scheduled())
    if "--scheduled-attempt" in sys.argv:
        sys.exit(run_once(scheduled=True))
    if "--run-once" in sys.argv:
        sys.exit(run_once())
    if len(sys.argv) == 3 and sys.argv[1] in ("--remove-vod", "--delete-library-entry"):
        os.environ["ARCHIVER_DATA_DIR"] = str(ROOT)
        import archiver_core
        archiver_core.setup_logging()
        try:
            sys.exit(archiver_core.remove_from_queue(sys.argv[2], from_library=sys.argv[1] == "--delete-library-entry"))
        except Exception:
            archiver_core.log.exception(tr('Не вдалося прибрати VOD. Перевір журнал програми.'))
            sys.exit(1)
    if not WINDOWS and not Path("/etc/fonts/fonts.conf").is_file():
        fallback_fonts = ROOT / "fonts" / "fonts.conf"
        if fallback_fonts.is_file():
            os.environ.setdefault("FONTCONFIG_FILE", str(fallback_fonts))
    if WINDOWS:
        try:
            private_settings.restrict_session(ROOT / "tg.session")
        except OSError as exc:
            messagebox.showwarning(tr('Налаштування'), str(exc))
    with windows_notifications.window_open(ROOT) if WINDOWS else nullcontext():
        application = App()
        if updated:
            application.root.update_idletasks()
            updater.confirm_start(ROOT, sys.argv[2], VERSION)
            running_handle = updater.session(ROOT)
            application._flash_status(tr("Версію {0} встановлено.").format(VERSION))
        if updated or rollback:
            application.root.after(2500, updater.cleanup, ROOT, sys.argv[2])
        if rollback:
            application.root.after(300, application._notice, tr("Оновлення"),
                tr("Не вдалося оновити програму. Залишено попередню версію. Закрийте інші копії й повторіть спробу."))
        if len(sys.argv) == 1:
            application.root.after(900, application._startup_update)
        application.root.mainloop()
