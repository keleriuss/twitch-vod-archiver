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
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape


import about
import updater
import connection_help
from ui_language import display_saved_message, tr, select_language
from recording import duration_text, request_conflict, request_guard

if os.name == "nt":
    import private_settings
    import windows_notifications


VERSION = "1.2.1"
BUILD = 84


def version_label():
    return tr("Версія {0} (збірка {1})").format(VERSION, BUILD)


ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
WINDOWS = os.name == "nt"
HIDDEN_PROCESS = subprocess.CREATE_NO_WINDOW if WINDOWS else 0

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
        if not scheduled and ("--queued" in sys.argv or "--resume-queue" in sys.argv):
            # Disk-only manual jobs also work with an as-yet unconfigured Telegram default.
            if data["ARCHIVE_MODE"]!="disk" and not all(data.get(k) for k in ("TG_API_ID","TG_API_HASH","TG_CHANNEL")):
                if any(read_run_json(p).get("archive_mode")=="disk" for p in REQUESTS.glob("*.json")) or (
                    "--resume-queue" in sys.argv and any(isinstance(v,dict) and v.get("archive_mode")=="disk" for v in read_run_json(STATE).get("seen",{}).values())):
                    data["ARCHIVE_MODE"]="disk"
                    data["_manual_disk_only"]=True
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
    archiver_core.MANUAL_DISK_ONLY=bool(data.get("_manual_disk_only"))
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



class Controller:
    """Shared archive operations. Platform views own rendering and event dispatch."""
    def _flash_status(self, message):
        self.status.set(message)
        self.status_timer = self.root.after(6000, self.status.set, "")

    def _choose_theme(self) -> None:
        self._apply_theme()
        try:
            save_config({**read_config(), "theme": self.theme_mode.get()})
        except OSError as exc:
            self._notice(tr('Тема'), tr('Не вдалося зберегти вибір теми.\n{0}').format(exc), parent=self.root)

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
                self._render_update()
                self.root.after(120, poll)

        threading.Thread(target=fetch, daemon=True).start()
        self.root.after(100, poll)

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

    def _toggle_schedule(self):
        if self.schedule_enabled:
            self._disable_schedule()
        else:
            self._schedule()

    def _collect(self) -> dict:
        data = {key: var.get().strip() for key, var in self.vars.items()}
        data["ARCHIVE_MODE"] = ARCHIVE_MODES.get((self.save_original.get(), self.send_telegram.get()), "")
        if data.get("VOD_QUALITY") == tr(DEFAULTS["VOD_QUALITY"]):
            data["VOD_QUALITY"] = DEFAULTS["VOD_QUALITY"]
        data["theme"] = self.theme_mode.get()
        data["ALBUM_SIZE"] = self.data["ALBUM_SIZE"]
        return data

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
        # The interface will no longer poll the lock. Hand pending requests to a background
        # worker which rechecks them under the same lock before doing any work.
        waiting = self._pending_jobs()
        if waiting and not (REQUESTS / "queue.stopped").exists():
            try:
                self._spawn_worker(local_files=all(key.startswith("file_") for key in waiting), queued=True)
            except OSError as exc:
                self._notice(tr('Архіватор'), tr('Не вдалося запустити архівацію.\n{0}').format(exc), parent=self.root)
                return
        self.root.destroy()

    def _save(self, update_schedule: bool = True, *, scheduled: bool = False, task_mode=None) -> bool:
        data = self._collect()
        error = validate({**data,"ARCHIVE_MODE":task_mode} if task_mode else data, scheduled=scheduled)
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
        if not queued and not resume_queue and not self._save():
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
        if hasattr(self, "_schedule_controls"):
            self._schedule_controls(enabled, error)
        if error:
            self.schedule_status.set("● " + tr('Помилка'))
            self.status.set(error)
        else:
            if self.status.get() == self.schedule_error:
                self.status.set("")
            self.schedule_status.set("● " + (tr('Увімкнено') if enabled else tr('Вимкнено')))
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
        self._schedule_details(values)

    def _check_schedule(self) -> None:
        if self.linux_schedule_busy:
            return
        generation = self.schedule_query = object()
        self.schedule_status.set(tr('Перевірка…'))
        self._schedule_pending()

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
        self._schedule_pending()
        self.schedule_query = None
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
            answer[0] = self._ask_telegram(label, secret)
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
                selected = self._select_channel(channels, data.get("TG_CHANNEL", ""))
                if not selected:
                    return
                self.vars["TG_CHANNEL"].set(selected)
                if vars(self).get("desktop"):self.desktop.send({"picked":{"TG_CHANNEL":selected}})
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
        mode=(options or {}).get("archive_mode") or ("telegram" if video_id.startswith("file_") else None)
        if not mode and (resume or options is None):
            mode=self._read_state().get("seen",{}).get(video_id,{}).get("archive_mode")
        if not (self._save(task_mode=mode) if mode else self._save()):
            return False
        try:
            with request_guard(REQUESTS):
                entry = self._read_state().get('seen', {}).get(video_id, {})
                if not resume and ((REQUESTS / f"{video_id}.pause").exists() or entry.get('status') == 'paused'):
                    raise ValueError(tr('Вибери цей запис у бібліотеці й натисни «Продовжити».'))
                if entry and entry.get('status') in ('queued','failed','skipped') and worker_running() is not False:
                    raise ValueError(tr('Цей запис уже в обробці. Зачекайте або зупиніть чергу.'))
                if entry and options and not video_id.startswith('file_'):
                    folder = ROOT / (self._collect().get('DOWNLOAD_DIR') or 'downloads') / video_id
                    conflict = request_conflict(entry, options, folder)
                    if conflict:
                        raise ValueError(conflict)
                target = REQUESTS / f"{video_id}.json"
                if options is None:
                    target.touch()
                else:
                    temp = REQUESTS / f"{uuid.uuid4().hex}.tmp"
                    temp.write_text(json.dumps(options), encoding="utf-8")
                    temp.replace(target)
        except (OSError, ValueError) as exc:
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
            if hasattr(self, "_pause_requested"):
                self._pause_requested()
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
        self._set_qualities([best], reset=True)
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
                self._set_qualities(choices)
                self.vod_status.set(note)
            threading.Thread(target=worker,daemon=True).start()
            self.root.after(150,poll)
        self.probe_after=self.root.after(550,begin)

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
        if entry.get("status") == "local":
            # A completed disk-only request may still carry its original override.
            self._queue_vod(video_id, {"archive_mode": self._collect()["ARCHIVE_MODE"]})
        else:
            self._queue_vod(video_id)

    def _remove_vod(self) -> None:
        self._remove_selected(from_library=False)

    def _delete_library_entry(self) -> None:
        self._remove_selected(from_library=True)

    def _remove_selected(self, *, from_library: bool, queue_key=None) -> None:
        title = tr('Видалити з бібліотеки') if from_library else tr('Черга VOD')
        selected = (queue_key,) if queue_key is not None else self.table.selection()
        if not selected:
            self._notice(title, tr('Вибери запис в історії VOD.'), parent=self.root)
            return
        video_id = selected[0]
        entry = self._read_state().get("seen", {}).get(video_id, {})
        if not from_library and entry.get("status") in ("ok", "local", "skipped_first_run", "removed") and video_id not in getattr(self,"pending_requests",()):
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

    def _refresh_log(self) -> None:
        try:
            with LOG.open("rb") as file:
                stat = os.fstat(file.fileno())
                identity = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns
                if identity == self.log_file_id:
                    return
                # Read only appended bytes; check the boundary in case the file was
                # truncated and rewritten between polls without changing its inode.
                start = max(0, stat.st_size - 200_000)
                previous = self.log_file_id
                tail = b''
                if previous and previous[:2] == identity[:2] and start < previous[2] < stat.st_size:
                    cached = self._log_bytes
                    boundary = cached[-64:]
                    file.seek(previous[2] - len(boundary))
                    if file.read(len(boundary)) == boundary:
                        tail = cached[-(previous[2]-start):]
                file.seek(start + len(tail))
                self._log_bytes = tail + file.read(stat.st_size - start - len(tail))
                visible = self._log_bytes.partition(b'\n')[2] if start else self._log_bytes
                self.log_text = visible.decode('utf-8', errors='replace')
                self.log_file_id = identity
        except FileNotFoundError:
            if self.log_file_id is None: return
            self.log_file_id = None
            self._log_bytes = b''
            self.log_text = ""
        except OSError:
            return
        if hasattr(self, "_draw_log"):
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
        self.stopped_key=None
        if stopped:
            try:self.stopped_key=(REQUESTS/"queue.stopped").read_text(encoding="utf-8").strip()
            except OSError:pass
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
        if label!=self.stage.get():self.stage.set(label)
        self._transport_update(label,percent,progress)
        self.desktop_progress=progress
        if self.process and self.process.poll() is not None:
            code = self.process.returncode
            if code == 4:
                self.waiting_jobs.update(self.launched_jobs)
            self.launched_jobs.clear()
            if code == 4:
                self._flash_status(tr('Інший запуск уже працює'))
            self.process = None
        self._start_pending()
        if hasattr(self, "_display_activity"):
            self._display_activity(percent)
        self.root.after(1000, self._refresh)

    def _enqueue_local(self, path, excerpt, link):
        try:
            stat = path.stat()
        except OSError as exc:
            self._notice(tr('Файл у Telegram'), str(exc), parent=self.root)
            return
        identity = f"{os.path.normcase(str(path))}|{stat.st_size}|{stat.st_mtime_ns}"
        options = {"source_file": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        if link is not None:
            video = self._video_id(link)
            if not video:
                self._notice(tr('Файл у Telegram'), tr('Вставте посилання на запис Twitch.'), parent=self.root)
                return
            options["skip_twitch_vod"] = video
        if excerpt:
            identity += f"|clip|{excerpt['start']}|{excerpt['end']}"
            options["local_clip"] = excerpt
        job = "file_" + uuid.uuid5(uuid.NAMESPACE_URL, identity).hex
        if "skip_twitch_vod" not in options and self._read_state().get("seen", {}).get(job, {}).get("status") == "ok":
            self._notice(tr('Файл у Telegram'), tr('Цей файл уже надіслано.'), parent=self.root)
            return
        return self._queue_vod(job, options)

    def _library_rows(self, category):
        rows = {}
        seen = self.state_snapshot.get("seen", {})
        pending = set(getattr(self, "pending_requests", ()))
        records = {**dict.fromkeys(pending, {}), **seen}
        records = {key: entry for key, entry in records.items() if not entry.get("library_deleted")}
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
        return rows, records, in_queue

    def _queue_items(self):
        seen=self.state_snapshot.get("seen",{})
        active=self.active_display[1] if self.active_display else None
        pending=getattr(self,"pending_requests",())
        keys=list(dict.fromkeys(([active] if active else [])+list(pending)+[
            k for k,v in seen.items() if v.get("status") in ("paused","queued","failed","skipped") and not v.get("library_deleted")]))
        def record(k):
            v=seen.get(k,{})
            title=v.get("title") or (tr("Локальний файл") if k.startswith("file_") else "VOD "+k)
            state=tr("Працює") if k==active else tr("У черзі") if k in pending else tr({
                "failed":"Помилка","paused":"Зупинено","skipped":"Очікує повтору"}.get(v.get("status"),"У черзі"))
            if k==getattr(self,"stopped_key",None) and self.paused_display:state=tr("Зупинено")
            return k,title,state
        return [record(k) for k in keys]

    def _update_meter(self,label,percent,progress):
        rows=self._queue_items()
        key=self.active_display[1] if self.active_display else self.paused_display
        if key=="queue":
            stopped=getattr(self,"stopped_key",None)
            key=stopped if stopped and any(k==stopped for k,_,_ in rows) else next((k for k,_,s in rows if s==tr("Зупинено")),rows[0][0] if rows else None)
        self._now_key=key
        if self.active_display and percent is not None:self._last_reading=(key,percent)
        if self.paused_display and self._last_reading and self._last_reading[0]==key:percent=self._last_reading[1]
        elif self.paused_display and key==progress.get("job_id") and type(progress.get("percent")) is int and 0<=progress["percent"]<=100:
            percent=progress["percent"]
        if not (self.active_display or self.paused_display or getattr(self,"stopped_key",None)):self._last_reading=None
        if key:
            title=next((t for k,t,_ in rows if k==key),None) or "VOD "+key
            phase=tr("Чергу зупинено") if self.paused_display=="queue" else tr("Зупинено") if self.paused_display else display_saved_message(str(progress.get("message") or tr("Працює")))
        else:
            phase=tr("Чергу зупинено") if self.paused_display else tr("Працює") if label.startswith(tr("Працює")) else tr("У черзі") if rows else tr("Черга порожня")
            title=label or tr("Немає активних завдань")
        self._meter_data=((phase,title),percent,progress if self.active_display else {})
        return rows


from windows_ui import WindowsView, native_error


class DesktopApp(WindowsView, Controller):
    api = sys.modules[__name__]


def linux_desktop_available() -> bool:
    """Load the GTK renderer outside the bundled Python library environment."""
    host = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "desktop" / "ArchiveWindow"
    if not host.is_file():
        return False
    try:
        return subprocess.run([str(host), "--probe"], env=linux_host_environment(),
                              timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


if not WINDOWS and __name__ == "__main__":
    sys.modules["app"] = sys.modules[__name__]
if WINDOWS:
    App = DesktopApp
else:
    # Keep the offline fallback available for systems without WebKitGTK.
    from tk_ui import TkApp as App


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
            native_error(tr('Налаштування'), str(exc))
    with windows_notifications.window_open(ROOT) if WINDOWS else nullcontext():
        use_desktop = WINDOWS or linux_desktop_available()
        application = DesktopApp() if use_desktop else App()
        if use_desktop:
            from desktop_bridge import Desktop
            try:
                application.desktop = Desktop(application, sys.modules[__name__])
            except OSError as exc:
                native_error("WebView2" if WINDOWS else "WebKitGTK", str(exc))
                sys.exit(1)
        if updated:
            if use_desktop:
                # Confirm only once the renderer has loaded the interface.
                ready = application.desktop.initialized
                application.root.mainloop(until=ready)
                if not ready.is_set():
                    application.desktop.shutdown()
                    sys.exit(1)
            else:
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
        try:
            application.root.mainloop()
        finally:
            if getattr(application,"desktop",None):application.desktop.shutdown()
