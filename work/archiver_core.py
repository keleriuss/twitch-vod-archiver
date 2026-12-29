#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Щоденний архіватор: Twitch VOD -> Telegram-канал (без Telegram Premium, ліміт 2 ГБ на файл).

Запуск раз на день (Task Scheduler на Windows або cron). Налаштування лише через змінні середовища,
стан у state.json (сумісний зі старим 1.py).

Що робить за запуск:
  1. Отримує список архівів каналу через Twitch Helix API.
   2. Якщо стрім іде зараз, пропускає VOD саме цього ефіру.
  3. Для кожного нового VOD: качає в максимальній якості (res, потім fps), ріже на частини
     без перекодування, заливає в канал альбомами по 10 відео (у каналі це один блок),
     чистить диск.
  4. Прогрес пишеться в state.json після кожного альбому. Якщо заливка перервалась,
     наступного разу продовжить з першого незалитого альбому, а не з нуля.

Потрібно: Python 3.9+, ffmpeg + ffprobe в PATH, pip install yt-dlp telethon cryptg requests
Telegram: вхід від імені твого акаунта. Один раз вручну: python archiver_final.py --login
(попросить номер телефону, код і, якщо є, пароль 2FA). Далі сесія зберігається в tg.session.
Перший запуск: лише реєструє наявні VOD як оброблені (FIRST_RUN_DOWNLOADS=true, щоб залити й їх).
"""
from __future__ import annotations

import asyncio
import contextlib
import errno
from ui_language import tr
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import requests
import vod_stream
from recording import request_conflict, request_guard
import yt_dlp
from telethon import TelegramClient, errors, functions, types, utils
from yt_dlp.networking.exceptions import CertificateVerifyError, HTTPError, TransportError
from yt_dlp.utils import DownloadError, ExtractorError

import time

# ----------------------------- налаштування ---------------------------------


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip()


BASE_DIR = Path(os.environ.get("ARCHIVER_DATA_DIR", Path(__file__).resolve().parent))
STATE_FILE = BASE_DIR / "state.json"
LOCK_FILE = BASE_DIR / "archiver.lock"
LOG_FILE = BASE_DIR / "archiver.log"
TG_SESSION_FILE = str(BASE_DIR / "tg.session")
DOWNLOAD_DIR = Path(_env("DOWNLOAD_DIR", str(BASE_DIR / "downloads")))
ARCHIVE_MODE = _env("ARCHIVE_MODE", "telegram")
MANUAL_DISK_ONLY = False

def destination_for(key,entry):
    if str(key).startswith("file_"):return "telegram"
    mode=entry.get("archive_mode")
    return mode if mode in ("both","telegram","disk") else ARCHIVE_MODE
ARCHIVE_DIR = Path(_env("ARCHIVE_DIR", str(BASE_DIR / "archive"))).resolve()
REQUEST_DIR = BASE_DIR / "requests"
PROGRESS_FILE = BASE_DIR / "progress.json"
LAST_RUN_FILE = BASE_DIR / "last-run.json"

CLIENT_ID = _env("TWITCH_CLIENT_ID")
CLIENT_SECRET = _env("TWITCH_CLIENT_SECRET")
STREAMER_LOGIN = os.getenv("STREAMER_LOGIN", "").strip()
TG_API_ID = _env("TG_API_ID")
TG_API_HASH = _env("TG_API_HASH")
TG_CHANNEL = _env("TG_CHANNEL")
TG_NOTIFY_SELF = _env("TG_NOTIFY_SELF", "true").lower() in ("1", "true", "yes")

# Telegram без Premium: 2000 МБ на файл. Цілимось нижче, бо різання йде по ключових кадрах.
PART_TARGET_MB = int(_env("PART_TARGET_MB", "1700"))   # орієнтовний розмір частини
PART_HARD_MB = int(_env("PART_HARD_MB", "1950"))       # більше цього частина не піде
TELEGRAM_ATTEMPTS = 3
TELEGRAM_UPLOAD_IDLE_SECONDS = 90
MEDIA_CREATION_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
TEST_MAX_MINUTES = int(_env("TEST_MAX_MINUTES", "0"))  # >0: тестовий режим, качає лише перші N хвилин
ALBUM_SIZE = max(1, min(10, int(_env("ALBUM_SIZE", "10"))))  # 10 = максимум Telegram
DELETE_AFTER_UPLOAD = _env("DELETE_AFTER_UPLOAD", "true").lower() in ("1", "true", "yes")
FIRST_RUN_DOWNLOADS = _env("FIRST_RUN_DOWNLOADS", "false").lower() in ("1", "true", "yes")
TWITCH_COOKIES = _env("TWITCH_COOKIES")  # шлях до cookies.txt для VOD тільки для сабів

MB = 1024 ** 2
DONE_STATUSES = ("ok", "skipped_first_run", "local")
INACTIVE_STATUSES = (*DONE_STATUSES, "clip_sent", "unavailable", "restricted", "invalid", "removed", "paused")
TEMPORARY_FAILURE = 7
TEMPORARY_ALERT_AFTER = 4
NETWORK_ERRNOS = {errno.ENETDOWN, errno.ENETUNREACH, errno.ENETRESET, errno.ECONNABORTED,
                  errno.ECONNRESET, errno.ECONNREFUSED, errno.ETIMEDOUT, errno.EHOSTUNREACH, errno.EPIPE}
NETWORK_WINERRORS = {10050, 10051, 10052, 10053, 10054, 10060, 10061, 10064, 10065, 11001, 11002}

log = logging.getLogger("archiver")
active_run_id: str | None = None
active_job_id: str | None = None
_logged_stage = None
_stage_started = _stage_logged = 0.0
_logged_percent = -1


class JobPaused(Exception):
    pass


def check_pause():
    if active_job_id and ((REQUEST_DIR / "queue.stopped").exists()
                          or (REQUEST_DIR / f"{active_job_id}.pause").exists()):
        raise JobPaused()


def elapsed_text(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes}:{seconds:02d}"


def setup_logging() -> None:
    if log.handlers:
        return
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    log.setLevel(logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s")
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(fmt)
    file_handler = RotatingFileHandler(LOG_FILE, maxBytes=10 * MB, backupCount=3,
                                       encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)
    if sys.stderr is not None:
        log.addHandler(console)
    log.addHandler(file_handler)


# ----------------------------- блокування ------------------------------------
def acquire_lock():
    """Не дає запуститись двом копіям одночасно. ОС сама знімає блок, якщо процес впав."""
    f = open(LOCK_FILE, "a+b")
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        f.close()
        if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            raise
        return None
    return f


# ----------------------------- стан -----------------------------------------
def read_state_file(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("seen"), dict) or any(
            not isinstance(entry, dict) for entry in data["seen"].values()):
        raise ValueError(tr('Некоректна структура історії VOD.'))
    return data


def write_state_file(path: Path, state: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.2)


def load_state() -> dict:
    backup = STATE_FILE.with_suffix(".json.bak")
    try:
        data = read_state_file(STATE_FILE)
    except (FileNotFoundError, ValueError) as primary_error:
        try:
            data = read_state_file(backup)
        except (FileNotFoundError, ValueError) as backup_error:
            if isinstance(primary_error, FileNotFoundError) and isinstance(backup_error, FileNotFoundError):
                data = {"seen": {}}
            else:
                raise RuntimeError(tr('Не вдалося прочитати state.json і резервну копію.')) from primary_error
        else:
            log.warning(tr('Відновив state.json із попередньої копії. Перевір останні надсилання в Telegram.'))
            write_state_file(STATE_FILE, data)
    for entry in data["seen"].values():
        stage = entry.pop("upload_stage", None)
        if not stage or entry.get("pending_album"):
            continue
        try:
            saved = json.loads(STATE_FILE.with_name("upload-staging.json").read_text(encoding="utf-8"))
            if (isinstance(saved, dict) and saved.get("stage") == stage
                    and isinstance(saved.get("cache"), dict)
                    and saved["cache"].get("peer") == entry.get("telegram_peer_id")):
                entry["prepared_uploads"] = saved["cache"]
        except (OSError, ValueError):
            # Only unpublished media is staged. A missing cache means re-upload, not re-publication.
            pass
    return {"last_check": None, "broadcaster": None, "primed": False, **data}


def save_state(state: dict, *, checkpoint: bool = False) -> None:
    backup = STATE_FILE.with_suffix(".json.bak")
    if checkpoint:
        # Preserve the outgoing album identity even if recovery later needs the backup.
        write_state_file(STATE_FILE, state)
        write_state_file(backup, state)
        return
    try:
        previous = read_state_file(STATE_FILE)
    except (FileNotFoundError, ValueError):
        previous = None
    if previous == state:
        if not backup.is_file():
            write_state_file(backup, state)
        return
    if previous is not None:
        write_state_file(backup, previous)
    write_state_file(STATE_FILE, state)


def remove_from_queue(video_id: str, *, from_library: bool = False) -> int:
    if not re.fullmatch(vod_stream.JOB_ID, video_id):
        return 2
    lock = acquire_lock()
    if lock is None:
        return 4
    with lock, request_guard(REQUEST_DIR, wait=True):
        state = load_state()
        request = REQUEST_DIR / f"{video_id}.json"
        pause = REQUEST_DIR / f"{video_id}.pause"
        entry = state["seen"].get(video_id)
        if from_library:
            if entry is None and not request.is_file():
                return 2
            entry = state["seen"].setdefault(video_id, {})
            entry["library_deleted"] = True
        elif entry is None or entry.get("status") in DONE_STATUSES:
            if not request.is_file():
                return 2
            if entry is None:
                try:
                    options = json.loads(request.read_text(encoding='utf-8') or '{}')
                except ValueError:
                    options = {}
                entry = state['seen'][video_id] = {}
                if not isinstance(options, dict):
                    options = {}
                if video_id.startswith('file_') and isinstance(options.get('source_file'), str):
                    entry.update(source_file=options['source_file'], source_size=options.get('size'),
                                 source_mtime_ns=options.get('mtime_ns'), title=Path(options['source_file']).stem)
                for field in ('local_clip', 'archive_mode', 'skip_full', 'skip_twitch_vod'):
                    if field in options:
                        entry[field] = options[field]
                if not video_id.startswith('file_'):
                    entry['stream_options'] = {k: options[k] for k in ('start','end','quality','track','unmute') if k in options}
        if entry.get("status") not in DONE_STATUSES:
            entry["status"] = "removed"
        entry.pop("priority", None)
        if from_library:
            # Keep the deletion in the fallback history before replacing the primary.
            pause.unlink(missing_ok=True)
            request.unlink(missing_ok=True)
            write_state_file(STATE_FILE.with_suffix(".json.bak"), state)
            write_state_file(STATE_FILE, state)
        else:
            save_state(state, checkpoint=True)
            request.unlink(missing_ok=True)
            pause.unlink(missing_ok=True)
    return 0


_transfer_sample = None

def report_progress(message: str, percent: int | None = None, *, journal: bool = True,
                    transferred=None, speed=None, eta=None) -> None:
    global _transfer_sample
    global _logged_stage, _stage_started, _stage_logged, _logged_percent
    check_pause()
    stage = (active_run_id, active_job_id, message)
    now = time.monotonic()
    changed = stage != _logged_stage or (percent is not None and percent < _logged_percent)
    if changed:
        _stage_started = now
        if not journal:
            _logged_stage, _logged_percent, _stage_logged = stage, percent if percent is not None else -1, now
    if journal and (changed or (percent is not None and (percent // 10 > _logged_percent // 10 or now - _stage_logged >= 30))):
        detail = tr(' · {0}% · минуло {1}').format(percent, elapsed_text(now - _stage_started)) if percent is not None else ""
        if percent is not None and 0 < percent < 100 and now - _stage_started >= 5:
            detail += tr(' · залишилось орієнтовно {0}').format(elapsed_text((now - _stage_started) * (100 - percent) / percent))
        log.info("%s%s", message, detail)
        _logged_stage, _stage_logged, _logged_percent = stage, now, percent if percent is not None else -1
    tmp = PROGRESS_FILE.with_suffix(".tmp")
    try:
        progress = {"message": message, "percent": percent, "run_id": active_run_id, "job_id": active_job_id,
                    "updated_at": datetime.now().astimezone().isoformat(timespec="seconds")}
        if isinstance(transferred,(int,float)) and transferred>=0:
            if _transfer_sample and _transfer_sample[0]==stage and transferred>=_transfer_sample[1]:
                elapsed=now-_transfer_sample[2]
                if elapsed>=0.45:
                    if not speed:speed=(transferred-_transfer_sample[1])/elapsed
                    _transfer_sample=(stage,transferred,now,speed)
                elif not speed:speed=_transfer_sample[3]
            else:
                _transfer_sample=(stage,transferred,now,speed)
        else:
            _transfer_sample=None
        if isinstance(speed,(int,float)) and 0<speed<1e14:progress["speed_bps"]=int(speed)
        if eta is None and not changed and percent and 0<percent<100 and now-_stage_started>=4 and _logged_percent>=0:
            eta=(now-_stage_started)*(100-percent)/percent
        if isinstance(eta,(int,float)) and 0<=eta<3600000:progress["eta_s"]=round(eta)
        tmp.write_text(json.dumps(progress, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, PROGRESS_FILE)
    except OSError:
        log.debug(tr('Не вдалося оновити індикатор прогресу'), exc_info=True)


def full_vod_to_skip(job_id, entry):
    if "_clip_" in job_id and entry.get("skip_full"):
        return job_id.partition("_clip_")[0]
    source_id = entry.get("skip_twitch_vod")
    if job_id.startswith("file_") and isinstance(source_id, str) and re.fullmatch(r"[0-9]+", source_id):
        return source_id
    return None


def mark_full_vod_skipped(seen, job_id):
    source_id = full_vod_to_skip(job_id, seen[job_id])
    if source_id is None:
        return
    parent = seen.setdefault(source_id, {})
    if (parent.get("priority") or parent.get("parts_done") or parent.get("pending_album")
            or parent.get("status") in ("ok", "local", "removed", "paused")):
        return
    parent.update(status="clip_sent", skipped_for_clip=job_id)


def merge_queue(state: dict, archives: list[dict], discovered: bool, *, local_only=False) -> list[dict]:
    with request_guard(REQUEST_DIR, wait=True):
        return _merge_queue(state, archives, discovered, local_only=local_only)


def _merge_queue(state, archives, discovered, *, local_only):
    seen = state["seen"]
    if discovered:
        for video in archives:
            video_id = str(video["id"])
            entry = seen.setdefault(video_id, {
                "status": "skipped_first_run" if not state["primed"] and not FIRST_RUN_DOWNLOADS else "queued"
            })
            entry.update({key: video.get(key) for key in ("title", "created_at", "duration")})
            entry["channel"] = video.get("user_login") or STREAMER_LOGIN
        state["primed"] = True
        state["last_check"] = datetime.now().astimezone().isoformat(timespec="seconds")
    requests_to_remove = {}
    for marker in REQUEST_DIR.glob("*.pause"):
        entry = seen.get(marker.stem)
        if entry and entry.get("status") not in (*DONE_STATUSES, "removed"):
            entry["status"] = "paused"
        else:
            marker.unlink(missing_ok=True)
    for request in REQUEST_DIR.glob("file_*.json" if local_only else "*.json"):
        video_id = request.stem
        if not re.fullmatch(vod_stream.JOB_ID, video_id):
            continue
        try:
            with request.open(encoding='utf-8') as source:
                identity = os.fstat(source.fileno())
                raw = source.read()
            options = json.loads(raw) if raw else {}
            if not isinstance(options, dict):
                raise ValueError("JSON object required")
            if "archive_mode" in options and options["archive_mode"] not in ("telegram","disk","both"):
                raise ValueError("Invalid destination")
            if "skip_twitch_vod" in options:
                source_id = options["skip_twitch_vod"]
                if not (video_id.startswith("file_") and isinstance(source_id, str)
                        and re.fullmatch(r"[0-9]+", source_id)):
                    raise ValueError("Invalid Twitch VOD ID")
            if video_id.startswith("file_") and not seen.get(video_id, {}).get("source_file"):
                if not (isinstance(options.get("source_file"), str)
                        and type(options.get("size")) is int and type(options.get("mtime_ns")) is int):
                    raise ValueError("Incomplete local file request")
        except FileNotFoundError:
            continue
        except (ValueError, OSError) as exc:
            if isinstance(exc, ValueError):
                try:
                    request.rename(request.with_suffix(f".{secrets.token_hex(4)}.invalid"))
                except OSError:
                    log.warning("Queue: %s", request.name, exc_info=True)
            log.warning(tr('Пропущено пошкоджену або недоступну заявку %s: %s'), request.name, exc)
            continue
        entry = seen.setdefault(video_id, {"status": "queued"})
        entry.pop("library_deleted", None)
        if entry.get("status") == "paused":
            if options.get("resume_paused") is not True:
                requests_to_remove[request] = identity
                continue
            (REQUEST_DIR / f"{video_id}.pause").unlink(missing_ok=True)
            log.info(tr('Продовження за запитом користувача · %s'), entry.get("title") or video_id)
        if options and not options.get("resume_paused"):
            if not video_id.startswith('file_'):
                conflict = request_conflict(entry, options, DOWNLOAD_DIR / video_id)
                if conflict:
                    # A stale request must neither start an older upload nor block unrelated jobs.
                    log.warning('VOD %s: %s', video_id, conflict)
                    if entry.get('status') not in INACTIVE_STATUSES:
                        entry.update(status='paused', error=conflict)
                    requests_to_remove[request] = identity
                    continue
            requested_mode = options.pop('archive_mode', None)
            if not video_id.startswith('file_') and requested_mode in ('disk','both') and (
                    entry.get('status') == 'ok' or entry.get('telegram_done')):
                # A second destination is not permission to publish an already sent album again.
                entry.update(telegram_done=True, archive_mode='disk', status='queued')
            elif requested_mode and not entry.get('pending_album') and not entry.get('parts_done'):
                entry['archive_mode'] = requested_mode
                if entry.get('status') == 'local' and requested_mode == 'disk':
                    entry['status'] = 'queued'
            if video_id.startswith("file_"):
                if not entry.get("source_file"):
                    path = Path(options["source_file"])
                    entry.update(source_file=str(path), source_size=options["size"], source_mtime_ns=options["mtime_ns"],
                                 title=path.stem, created_at=datetime.now().astimezone().isoformat(timespec="seconds"))
                    if "local_clip" in options:
                        entry["local_clip"] = options["local_clip"]
                if "skip_twitch_vod" in options:
                    entry["skip_twitch_vod"] = options["skip_twitch_vod"]
                    if entry.get("status") == "ok":
                        mark_full_vod_skipped(seen, video_id)
                elif "source_file" in options and entry.get("status") != "ok":
                    # A fresh selection replaces the checkbox; a retry has no source_file.
                    entry.pop("skip_twitch_vod", None)
            elif options:
                entry['stream_options'] = {**(entry.get('stream_options') or {}), **options}
            if "_clip_" in video_id:
                entry.setdefault("title", tr('Уривок {0}').format(video_id))
                if "skip_full" in options:
                    entry["skip_full"] = options["skip_full"] is True
                    if entry["skip_full"] and entry.get("status") == "ok":
                        mark_full_vod_skipped(seen, video_id)
        if entry.get("status") != "ok" and (entry.get("status") != "local" or destination_for(video_id,entry) != "disk"):
            entry.update(status="queued", priority=True)
            entry.pop("skipped_for_clip", None)
            entry.pop("invalid_downloads", None)
        requests_to_remove[request] = identity
    # A fallback to the previous snapshot must not restore an older destination
    # after the request file has been consumed.
    save_state(state, checkpoint=bool(requests_to_remove))
    superseded = set()
    for request, original in requests_to_remove.items():
        # A previous version of the GUI can still atomically replace a request without queue.lock.
        try:
            current = request.stat()
            if os.path.samestat(current, original) and current.st_mtime_ns == original.st_mtime_ns:
                request.unlink()
            else:
                superseded.add(request.stem)
        except FileNotFoundError:
            superseded.add(request.stem)
    pending_clips = {
        source_id for job, entry in seen.items()
        if (entry.get("status") == "paused" or entry.get("status") not in INACTIVE_STATUSES)
        and destination_for(job,entry) != "disk"
        and (source_id := full_vod_to_skip(job, entry))
    }
    return sorted(
        (dict(entry, id=video_id) for video_id, entry in seen.items()
         if re.fullmatch(vod_stream.JOB_ID, str(video_id)) and entry.get("status") not in INACTIVE_STATUSES
          and video_id not in superseded and (video_id not in pending_clips or entry.get("priority"))),
        key=lambda v: (not v.get("priority"), v.get("created_at") or ""),
    )


# ----------------------------- twitch ---------------------------------------
class Twitch:
    """Helix API з app-токеном (client_credentials), без авторизації користувача."""

    def __init__(self, client_id: str, client_secret: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._token: str | None = None
        self._expires_at = 0.0

    def token(self) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token
        resp = requests.post(
            "https://id.twitch.tv/oauth2/token",
            data={"client_id": self._client_id,
                  "client_secret": self._client_secret,
                  "grant_type": "client_credentials"},
            timeout=30,
        )
        resp.raise_for_status()
        payload = resp.json()
        self._token = payload["access_token"]
        self._expires_at = time.time() + int(payload.get("expires_in", 5760))
        return self._token

    def _headers(self) -> dict:
        return {"Client-Id": self._client_id, "Authorization": f"Bearer {self.token()}"}

    def _get(self, path: str, params: dict) -> list[dict]:
        resp = requests.get(f"https://api.twitch.tv/helix/{path}", params=params,
                            headers=self._headers(), timeout=30)
        resp.raise_for_status()
        return resp.json().get("data", [])

    def user_id(self, login: str) -> str:
        users = self._get("users", {"login": login})
        if not users:
            raise ValueError(tr("Канал '{0}' не знайдено у Twitch.").format(login))
        return str(users[0]["id"])

    def active_stream_id(self, user_id: str) -> str | None:
        streams = self._get("streams", {"user_id": user_id})
        return str(streams[0]["id"]) if streams else None

    def archives(self, user_id: str) -> list[dict]:
        return self._get("videos", {"user_id": user_id, "type": "archive", "first": 100})

    def video_exists(self, video_id: str) -> bool:
        return bool(self._get("videos", {"id": video_id}))


_DUR_RE = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?")


def parse_duration(value: str | None) -> int:
    """'3h8m33s' -> секунди (формат поля duration у Helix)."""
    m = _DUR_RE.fullmatch(value or "")
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def require_disk_space(directory: Path, needed: int, purpose: str) -> None:
    free = shutil.disk_usage(directory).free
    if free < needed:
        gib = 1024**3
        raise RuntimeError(tr('Бракує місця для {0} ({1}). Потрібно близько {2:.2f} ГіБ, вільно {3:.2f} ГіБ, бракує {4:.2f} ГіБ.').format(purpose, directory, needed / gib, free / gib, (needed - free) / gib))


def estimate_vod_bytes(info: dict, expected_seconds: float) -> int:
    seconds = info.get("duration") or expected_seconds
    fraction = min(1, TEST_MAX_MINUTES * 60 / seconds) if TEST_MAX_MINUTES and seconds else 1
    formats = info.get("requested_formats") or [info]
    total = 0.0
    for stream in formats:
        size = stream.get("filesize") or stream.get("filesize_approx")
        if size:
            total += size
        elif seconds and stream.get("tbr"):
            total += seconds * stream["tbr"] * 1000 / 8
        else:
            # Fall back to 320 kbit/s for audio and 8 Mbit/s for video when metadata is missing.
            total += seconds * (40_000 if stream.get("vcodec") == "none" else 1_000_000)
    return math.ceil(total * fraction)


def disk_reserve(size: int) -> int:
    return max(64 * MB, math.ceil(size * 0.05))


def check_download_space(info: dict, vod_dir: Path, expected_seconds: float) -> None:
    size = estimate_vod_bytes(info, expected_seconds)
    needs_split = ARCHIVE_MODE != "disk" and (size > PART_HARD_MB * MB or info.get("ext") != "mp4")
    # Separate streams and HLS fixup can use a second temporary file during remuxing.
    needs_mux = bool(info.get("requested_formats")) or "m3u8" in (info.get("protocol") or "")
    peak = size * (2 if needs_split or needs_mux else 1)
    require_disk_space(vod_dir, peak + disk_reserve(size), tr('завантаження й підготовки VOD'))
    if ARCHIVE_MODE in ("both", "disk") and not TEST_MAX_MINUTES and size:
        destination = next((path for path in (ARCHIVE_DIR, *ARCHIVE_DIR.parents) if path.is_dir()), None)
        if destination is None:
            raise RuntimeError(tr('Диск папки архіву недоступний: {0}').format(ARCHIVE_DIR))
        if destination.stat().st_dev != vod_dir.stat().st_dev:
            require_disk_space(destination, size + disk_reserve(size), tr('копії VOD у локальному архіві'))


def fmt_created(value: str) -> str:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().strftime("%d.%m.%Y %H:%M")
    except Exception:
        return (value or "")[:16].replace("T", " ")


# ----------------------------- відео ----------------------------------------
def probe(path: Path) -> tuple[float, int, int, float]:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,r_frame_rate:format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True, creationflags=MEDIA_CREATION_FLAGS,
    )
    d = json.loads(r.stdout)
    s = d["streams"][0]
    num, _, den = s.get("r_frame_rate", "0/1").partition("/")
    try:
        fps = float(num) / float(den or "1")
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    return float(d["format"]["duration"]), int(s["width"]), int(s["height"]), fps


class VodUnavailable(RuntimeError):
    status = "unavailable"


class VodAccessRequired(VodUnavailable):
    status = "restricted"


class InvalidVod(RuntimeError):
    pass


class InvalidArchiveVod(InvalidVod):
    pass


def run_media(command, *, tick=None, check=True, **kwargs):
    if not active_job_id and tick is None:
        return subprocess.run(command, check=check, **kwargs)
    check_pause()
    with subprocess.Popen(command, **kwargs) as process:
        try:
            while True:
                check_pause()
                if tick:
                    tick()
                try:
                    stdout, stderr = process.communicate(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            process.kill()
            process.communicate()
            raise
        if check and process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command, stdout, stderr)
        if tick:
            tick()
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def read_media_to_end(path: Path) -> None:
    """Decode video and audio, including packets beyond the container header."""
    report_progress(tr('Перевірка відео та звуку · {0}').format(path.name))
    run_media(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
         "-err_detect", "explode", "-i", str(path), "-map", "0:v:0", "-map", "0:a?",
         "-f", "null", "-"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        encoding="utf-8", errors="replace", check=True, creationflags=MEDIA_CREATION_FLAGS,
    )


def raise_media_error(path: Path, exc: subprocess.CalledProcessError) -> None:
    # Unknown exits (including a killed decoder) are not evidence of bad media.
    error = (exc.stderr or "").lower()
    # On Windows FFmpeg may return the unsigned representation of AVERROR_INVALIDDATA.
    invalid_data = exc.returncode == (-int.from_bytes(b"INDA", "little") & 0xffffffff)
    if any(reason in error for reason in ("memory", "permission denied", "access is denied", "input/output error",
            "no such file", "no space left", "resource temporarily unavailable")):
        raise exc
    if not invalid_data and (not 0 < exc.returncode < 256 or not any(reason in error for reason in (
            "invalid data found", "moov atom not found", "partial file", "packet corrupt",
            "corrupt input packet", "invalid nal unit size", "truncated packet"))):
        raise exc
    raise InvalidVod(tr('Не вдалося прочитати відео або звук у {0}.').format(path.name)) from exc


def media_metadata(path: Path) -> tuple[float, int, int, float]:
    try:
        metadata = probe(path)
    except subprocess.CalledProcessError as exc:
        raise_media_error(path, exc)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise RuntimeError(tr('FFprobe не повернув коректні метадані для {0}.').format(path.name)) from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise InvalidVod(tr('FFprobe не повернув коректні метадані для {0}.').format(path.name)) from exc
    duration, width, height, _ = metadata
    if not math.isfinite(duration) or duration <= 0 or min(width, height) <= 0:
        raise InvalidVod(tr('Некоректна тривалість або розмір кадру у {0}.').format(path.name))
    return metadata


def validate_vod_file(path: Path, expected_seconds: float = 0, *, decoded=False) -> tuple[float, int, int, float]:
    metadata = media_metadata(path)
    if not decoded:
        try:
            read_media_to_end(path)
        except subprocess.CalledProcessError as exc:
            raise_media_error(path, exc)
    duration = metadata[0]
    if expected_seconds and expected_seconds - duration > max(10, expected_seconds * 0.01):
        raise InvalidVod(tr('Тривалість файла {0:.1f} с, Twitch повідомляє {1:.1f} с.').format(duration, expected_seconds))
    return metadata


def discard_invalid_vod(path: Path, reason: InvalidVod) -> None:
    log.warning(tr('Непридатний тимчасовий VOD %s: %s'), path, reason)
    path.unlink(missing_ok=True)


def clean_old_invalid_vods() -> None:
    download_root = DOWNLOAD_DIR.resolve()
    for directory in DOWNLOAD_DIR.iterdir():
        if not directory.name.isascii() or not directory.name.isdecimal() or not directory.is_dir():
            continue
        if directory.resolve() != download_root / directory.name:
            continue
        for path in directory.glob("vod.*.invalid"):
            if not re.fullmatch(r"vod(?:\.f[\w-]+)?\.(?:mp4|mkv|webm|ts|m4a)\.invalid", path.name, re.I):
                continue
            try:
                if path.is_file() and not path.is_symlink():
                    path.unlink()
                    log.info(tr('Очищено непридатний тимчасовий файл %s.'), path)
            except OSError:
                log.warning(tr('Не вдалося очистити %s.'), path, exc_info=True)


def check_twitch_availability(exc: DownloadError, video_id: str, vod_dir: Path) -> None:
    cause = exc.exc_info[1] if exc.exc_info else None
    if not isinstance(cause, ExtractorError) or not cause.expected or is_temporary(exc):
        return
    if any(part.is_file() and part.stat().st_size for part in vod_dir.glob("part_*.mp4")):
        return
    message = cause.orig_msg.lower()
    if re.search(r"subscriber[ -]only|vod_manifest_restricted|unauthorized_entitlements", message):
        raise VodAccessRequired(tr('Для цього VOD потрібен доступ підписника. Онови cookies Twitch і натисни «Повторити».')) from exc
    missing = bool(re.search(rf"\bvideo\s+{re.escape(video_id)}\s+(?:does not exist|(?:was )?not found)\b", message))
    if not missing and CLIENT_ID and CLIENT_SECRET and cause.cause is None:
        try:
            missing = not Twitch(CLIENT_ID, CLIENT_SECRET).video_exists(video_id)
        except (requests.RequestException, ValueError):
            log.debug(tr('Не вдалося підтвердити доступність VOD %s через Helix.'), video_id, exc_info=True)
    if missing:
        raise VodUnavailable(tr('Twitch не повернув цей VOD. Якщо доступ відновиться, натисни «Повторити».')) from exc


def download_vod(url: str, vod_dir: Path, expected_seconds: float = 0, entry: dict | None = None,
                 *, on_started=None) -> Path:
    """Качає VOD в максимальній якості (спочатку роздільність, потім fps).
    Якщо файл уже скачаний, yt-dlp це помітить і нічого не качатиме вдруге."""
    last_percent = -1
    last_space_check = 0.0

    def check_space(info: dict, *, incomplete=False) -> None:
        if not incomplete:
            check_download_space(info, vod_dir, expected_seconds)

    def progress(data: dict) -> None:
        nonlocal last_percent, last_space_check, on_started
        check_pause()
        if data["status"] == "downloading" and time.monotonic() - last_space_check >= 2:
            require_disk_space(vod_dir, disk_reserve(0), tr('продовження завантаження VOD'))
            last_space_check = time.monotonic()
        if on_started and data["status"] == "downloading" and data.get("downloaded_bytes", 0) > 0:
            on_started()
            on_started = None
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        if data["status"] == "downloading" and total:
            percent = min(99, int(data.get("downloaded_bytes", 0) * 100 / total))
            if percent > last_percent:
                last_percent = percent
                report_progress(tr('Завантаження VOD'), percent, journal=False, transferred=data.get('downloaded_bytes'), speed=data.get('speed'),eta=data.get('eta'))
        elif data["status"] == "finished":
            report_progress(tr('Перевірка завантаженого файла'))

    opts = {
        "format": "bv*+ba/b",
        "format_sort": ["res", "fps"],
        "outtmpl": str(vod_dir / "vod.%(ext)s"),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "concurrent_fragment_downloads": 8,
        "retries": 10,
        "fragment_retries": 30,
        "skip_unavailable_fragments": False,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "match_filter": check_space,
        "progress_hooks": [progress],
    }
    if ARCHIVE_MODE == "telegram":
        # Twitch HLS may contain MPEG-TS under an .mp4 name. Remux directly into MP4 parts.
        opts["fixup"] = "never"
    if TWITCH_COOKIES:
        opts["cookiefile"] = TWITCH_COOKIES
    if TEST_MAX_MINUTES:
        from yt_dlp.utils import download_range_func
        opts["download_ranges"] = download_range_func(None, [(0, TEST_MAX_MINUTES * 60)])
        log.warning(tr('ТЕСТОВИЙ РЕЖИМ: качаю лише перші %d хв.'), TEST_MAX_MINUTES)

    log.debug(tr('Качаю: %s'), url)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadError as exc:
        check_twitch_availability(exc, url.rsplit("/", 1)[-1], vod_dir)
        raise

    path = None
    rd = info.get("requested_downloads") or []
    if entry is not None:
        if info.get("title"):
            entry["title"] = info["title"]
        if not entry.get("created_at"):
            if isinstance(info.get("timestamp"), (int, float)):
                entry["created_at"] = datetime.fromtimestamp(info["timestamp"]).astimezone().isoformat()
            elif re.fullmatch(r"[0-9]{8}", info.get("upload_date") or ""):
                entry["created_at"] = datetime.strptime(info["upload_date"], "%Y%m%d").date().isoformat()
    if rd and rd[0].get("filepath"):
        path = Path(rd[0]["filepath"])
    if not path or not path.is_file():
        path = vod_dir / "vod.mp4"
    if not path.is_file():
        raise RuntimeError(tr('Файл відео після завантаження не знайдено.'))

    if TEST_MAX_MINUTES:
        expected_seconds = min(expected_seconds, TEST_MAX_MINUTES * 60)
    elif not expected_seconds and isinstance(info.get("duration"), (int, float)):
        expected_seconds = info["duration"]
    try:
        _, width, height, fps = validate_vod_file(path, expected_seconds)
    except InvalidVod as exc:
        if path.parent.resolve() == vod_dir.resolve() and not path.is_symlink():
            discard_invalid_vod(path, exc)
        raise
    log.info(tr('Скачано й перевірено: %sx%s @ %.2f fps, %.2f ГБ'), width, height, fps,
             path.stat().st_size / 1024**3)
    if (height or 0) < 1080:
        log.warning(tr('Роздільність нижча за 1080p (%sp%s). Можливо, це оригінал каналу.'), height, fps)
    return path


def split_parts(directory: Path):
    return [path for path in directory.glob("part_*.mp4") if re.fullmatch(r"part_[0-9]{3,}\.mp4", path.name)]


def part_identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def split_for_telegram(src: Path, vod_dir: Path | None = None, *, part_ready=None, before_retry=None) -> list[Path]:
    """Ріже без перекодування. Якщо частини завеликі — повторює нарізку дрібнішими сегментами."""
    vod_dir = vod_dir or src.parent
    hard_limit = PART_HARD_MB * MB
    target_limit = PART_TARGET_MB * MB

    remux = False
    if src.stat().st_size <= hard_limit and src.suffix.lower() == ".mp4":
        container = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=format_name",
             "-of", "default=noprint_wrappers=1:nokey=1", str(src)],
            capture_output=True, text=True, check=True, creationflags=MEDIA_CREATION_FLAGS,
        ).stdout.strip().split(",")
        if "mp4" in container:
            if check_mp4_size(src, src.stat().st_size):
                report_progress(tr('Нарізка не потрібна · одна частина для Telegram'))
                return [src]
            # Twitch downloads use fragmented MP4 for recovery. Keep that original
            # intact and prepare a single indexed MP4 in the job directory.
            remux = True

    duration = probe(src)[0]
    if duration <= 0:
        raise RuntimeError(tr('Не вдалося визначити тривалість відео для нарізки.'))

    # Нарізка йде по ключових кадрах, тому точний розмір сегмента не гарантований.
    seg_time = max(1, math.ceil(duration * target_limit / src.stat().st_size))
    last_oversized = []

    for attempt in range(1, 9):
        for old in split_parts(vod_dir):
            if old.is_symlink() or old == src:
                raise RuntimeError(tr('Небезпечний шлях до тимчасових файлів VOD.'))
            old.unlink()
        size = src.stat().st_size
        require_disk_space(vod_dir, size + disk_reserve(size), tr('нарізання VOD'))

        estimate = math.ceil(duration / seg_time)
        if remux:
            report_progress(tr('Підготовка MP4 для Telegram без перекодування'))
        else:
            report_progress(tr('Нарізка · спроба {0} · орієнтовно {1} част.').format(attempt, estimate))
        opened = 0
        started = time.monotonic()
        checked = []

        def verify_closed(path):
            index = len(checked) + 1
            report_progress(tr('Перевірка нарізки · частина {0}').format(index))
            before = part_identity(path)
            seconds = validate_part(path)
            digest = part_digest(path)
            if part_identity(path) != before:
                raise InvalidVod(tr('Частина {0} змінилася під час перевірки.').format(index))
            checked.append((path, before, seconds, digest))

        def show_segments():
            nonlocal opened
            while (vod_dir / f"part_{opened:03d}.mp4").is_file():
                if opened and len(checked) == opened - 1:
                    # Opening N+1 means FFmpeg has closed N. The muxer keeps
                    # writing while we verify N, before handing it to Telegram.
                    finished = vod_dir / f"part_{opened - 1:03d}.mp4"
                    if finished.stat().st_size <= hard_limit:
                        verify_closed(finished)
                        if part_ready:
                            part_ready(opened, finished)
                opened += 1
                report_progress(tr('Нарізка · частина {0} (орієнтовно {1})').format(opened, estimate))

        command = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(src),
                   "-map", "0:v:0", "-map", "0:a?", "-c", "copy"]
        if remux:
            command.extend(["-movflags", "+faststart", str(vod_dir / "part_000.mp4")])
        else:
            command.extend(["-f", "segment", "-segment_time", str(seg_time),
                            "-reset_timestamps", "1", "-segment_format_options", "movflags=+faststart",
                            str(vod_dir / "part_%03d.mp4")])
        run_media(
            command, tick=None if remux else show_segments,
            stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
            check=True, creationflags=MEDIA_CREATION_FLAGS,
        )

        files = sorted(split_parts(vod_dir), key=lambda path: int(path.stem[5:]))
        log.info(tr('Нарізка · створено %d част. за %s'), len(files), elapsed_text(time.monotonic() - started))
        last_oversized = [
            tr('{0} ({1:.0f} МБ)').format(f.name, f.stat().st_size / MB)
            for f in files if f.stat().st_size > hard_limit
        ]
        if files and not last_oversized:
            if remux and (len(files) != 1 or not check_mp4_size(files[0], files[0].stat().st_size)):
                raise InvalidVod(tr('Не вдалося підготувати MP4 для Telegram.'))
            if files != [vod_dir / f"part_{i:03d}.mp4" for i in range(len(files))]:
                raise InvalidVod(tr('Порушено послідовність частин відео.'))
            # The last segment is only closed when FFmpeg exits successfully.
            for path in files[len(checked):]:
                verify_closed(path)
            if len(checked) != len(files):
                raise InvalidVod(tr('Порушено послідовність частин відео.'))
            for index, (path, original, _, _) in enumerate(checked, 1):
                if part_identity(path) != original:
                    raise InvalidVod(tr('Частина {0} змінилася під час перевірки.').format(index))
            report_progress(tr('Звірка загальної тривалості частин'))
            validate_split_duration(files, duration, sum(item[2] for item in checked))
            hashes = [item[3] for item in checked]
            manifest = {"duration": duration, "hashes": hashes}
            write_state_file(vod_dir / "split.done", manifest)
            if part_ready and len(files) > 1:
                part_ready(len(files), files[-1])
            log.info(tr('Готово: %d частин; найбільша %.0f МБ'),
                     len(files), max(f.stat().st_size for f in files) / MB)
            return files

        if remux and last_oversized:
            # The ordinary MP4 index can push a file over the hard limit.
            remux = False
            seg_time = min(seg_time, max(1, int(duration * 0.95)))
            continue
        if seg_time == 1:
            break
        if before_retry and attempt < 8:
            before_retry()
        seg_time = max(1, int(seg_time * 0.65))

    raise RuntimeError(
        tr('Не вдалося нарізати відео на частини допустимого розміру. Завеликі частини: {0}. Оригінал збережено.').format(last_oversized)
    )


# ----------------------------- telegram -------------------------------------
TELEGRAM_WAITS = (errors.FloodWaitError, errors.FloodPremiumWaitError)


def is_temporary(exc: BaseException) -> bool:
    if isinstance(exc, DownloadError):
        cause = exc.exc_info[1] if exc.exc_info else None
        return cause is not None and cause is not exc and is_temporary(cause)
    if isinstance(exc, ExtractorError):
        return exc.cause is not None and is_temporary(exc.cause)
    if isinstance(exc, requests.HTTPError):
        status = exc.response.status_code if exc.response is not None else 0
        return status in (408, 429) or 500 <= status <= 599
    if isinstance(exc, HTTPError):
        return exc.status in (408, 429) or 500 <= exc.status <= 599
    if isinstance(exc, (requests.exceptions.SSLError, CertificateVerifyError)):
        return False
    if isinstance(exc, TELEGRAM_WAITS):
        return exc.seconds <= 300
    if isinstance(exc, socket.gaierror):
        return True
    if isinstance(exc, OSError) and (exc.errno in NETWORK_ERRNOS or getattr(exc, "winerror", None) in NETWORK_WINERRORS):
        return True
    return isinstance(exc, (ConnectionError, TimeoutError, requests.ConnectionError, requests.Timeout,
                            TransportError, errors.ServerError, errors.TimedOutError, errors.RpcCallFailError))


async def telegram_step(operation):
    check_pause()
    if not active_job_id:
        return await operation()
    task = asyncio.ensure_future(operation())
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=0.5)
            if not task.done():
                check_pause()
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def wait_telegram_limit(exc, sent=None, total=None):
    # Server-directed delays are not network failures. Keep Stop responsive even
    # during a long wait, without putting the sleep under the upload idle timeout.
    seconds = max(1, exc.seconds)
    report_progress(tr('Telegram · пауза на {0} с').format(seconds),
                    sent * 100 // total if total else None, journal=False, transferred=sent)
    await telegram_step(lambda: asyncio.sleep(seconds))
    check_pause()


async def retry_telegram(operation, label: str):
    attempt = 1
    while True:
        try:
            return await telegram_step(operation)
        except TELEGRAM_WAITS as exc:
            await wait_telegram_limit(exc)
            continue
        except (OSError, errors.ServerError, errors.TimedOutError, errors.RpcCallFailError) as exc:
            if attempt == TELEGRAM_ATTEMPTS:
                raise
            wait = min(30 * attempt, 120)
            log.warning("Telegram: %s: %s", label, exc)
            report_progress(tr('Telegram · повтор через {0} с').format(wait))
        log.warning(tr('Telegram: %s. Спроба %d/%d через %d с.'), label, attempt + 1, TELEGRAM_ATTEMPTS, wait)
        attempt += 1
        if active_job_id:
            for _ in range(wait):
                check_pause()
                await asyncio.sleep(1)
        else:
            await asyncio.sleep(wait)


async def upload_file_with_timeout(client, path, progress, label="Telegram"):
    loop = asyncio.get_running_loop()
    last_progress = loop.time()
    last_bytes = 0
    next_notice = last_progress + 30

    def track(sent, total):
        nonlocal last_progress, last_bytes
        if sent > last_bytes:
            last_progress = loop.time()
            last_bytes = sent
        progress(sent, total)

    progress(0, 0)
    upload = asyncio.create_task(client.upload_file(str(path), progress_callback=track))
    try:
        while True:
            check_pause()
            remaining = TELEGRAM_UPLOAD_IDLE_SECONDS - (loop.time() - last_progress)
            done, _ = await asyncio.wait({upload}, timeout=min(1, max(0, remaining)))
            if done:
                return upload.result()
            now = loop.time()
            if now >= next_notice and now - last_progress >= 30:
                log.info(tr('%s · немає нових даних про передачу %d с'), label, int(now - last_progress))
                next_notice = now + 30
            if loop.time() - last_progress >= TELEGRAM_UPLOAD_IDLE_SECONDS:
                raise OSError(tr('Надсилання не просунулося за {0} с.').format(TELEGRAM_UPLOAD_IDLE_SECONDS))
    finally:
        if not upload.done():
            upload.cancel()
            await asyncio.gather(upload, return_exceptions=True)


async def album_already_sent(client: TelegramClient, entity, pending: dict) -> bool:
    """Check history directly, since a new caption may not be indexed for search yet."""
    report_progress(tr('Telegram · звірка попереднього надсилання'))
    async def read_history():
        if pending.get("message_ids"):
            messages = await client.get_messages(entity, ids=pending["message_ids"])
            return [message for message in messages if message is not None]
        return [message async for message in client.iter_messages(entity, min_id=pending["after_id"], limit=501)]
    history = await telegram_step(read_history)
    def marked(message):
        if "marker_filename" in pending:
            attrs = getattr(getattr(message, "document", None), "attributes", ())
            return any(getattr(attr, "file_name", None) == pending["marker_filename"] for attr in attrs)
        return pending["marker"] in (getattr(message, "message", None) or "").splitlines()
    if not history:
        return False
    matches = [message for message in history if marked(message)]
    expected = pending.get("document_ids")
    if len(matches) == 1 and expected:
        first = matches[0]
        group_id = getattr(first, "grouped_id", None)
        group = [first] if group_id is None else [message for message in history
                                                  if getattr(message, "grouped_id", None) == group_id]
        ordered = sorted(group, key=lambda message: message.id)
        if (ordered[0] is first and len(expected) == len(pending["random_ids"])
                and [getattr(message.document, "id", None) for message in ordered] == expected):
            pending["message_ids"] = [message.id for message in ordered]
            return True
    # Messages exist after the checkpoint. A missing marker can mean its file was replaced.
    raise RuntimeError(tr('Не вдалося однозначно звірити {0} у Telegram. Перевір канал.').format(pending['marker']))


def confirm_album(entry: dict, state: dict, last_part: int) -> None:
    entry["parts_done"] = last_part
    entry["retries"] = 0
    receipt = entry.pop("pending_album")
    entry.setdefault("confirmed_albums", []).append(receipt)
    cache = entry.get("prepared_uploads", {})
    for key in list(cache):
        if key.isdecimal() and int(key) <= last_part:
            del cache[key]
    if not any(key.isdecimal() for key in cache):
        entry.pop("prepared_uploads", None)
    save_state(state)


async def verify_confirmed_albums(client, entity, entry):
    receipts = entry.get("confirmed_albums", [])
    if receipts and entry.get("telegram_peer_id") != await telegram_step(lambda: client.get_peer_id(entity)):
        raise RuntimeError(tr('Змінився Telegram-канал для цього VOD. Поверни канал, у який почалося надсилання.'))
    for receipt in receipts:
        if not await album_already_sent(client, entity, receipt):
            raise RuntimeError(tr('Підтверджений альбом відсутній у каналі Telegram.'))


TG_BLOCK = 512 * 1024


def save_upload_cache(entry, state):
    # One worker holds the process lock. Never use the sidecar to commit a publication.
    if entry and entry.get("upload_stage") and not entry.get("pending_album"):
        write_state_file(STATE_FILE.with_name("upload-staging.json"),
                         {"stage": entry["upload_stage"], "cache": entry["prepared_uploads"]})
    else:
        save_state(state)


async def upload_checkpointed(client, file, record, progress, state, entry=None):
    cursor = STATE_FILE.with_name("upload-cursor.json")
    if not record.get("cursor_enabled"):
        record["cursor_enabled"] = True
        save_upload_cache(entry, state)
    else:
        try:
            saved = json.loads(cursor.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            saved = None
        if isinstance(saved, dict) and saved.get("id") == record["id"] and type(saved.get("next")) is int:
            if 0 <= saved["next"] <= math.ceil(file.stat().st_size / TG_BLOCK):
                record["next"] = max(record.get("next", 0), saved["next"])

    def persist():
        write_state_file(cursor, {"id": record["id"], "next": record["next"]})

    return await upload_blocks(client, file, record, progress, persist)


async def upload_blocks(client, file, record, progress, persist):
    size = file.stat().st_size
    count = math.ceil(size / TG_BLOCK)
    big = size > 10 * 1024 ** 2
    file_id = record["id"]
    next_block = record.setdefault("next", 0)
    if not 0 <= next_block <= count:
        raise RuntimeError(tr('Пошкоджено збережену позицію передачі файла.'))
    progress(min(size, next_block * TG_BLOCK), size)
    with file.open("rb") as stream:
        if not big and "md5" not in record:
            record["md5"] = hashlib.file_digest(stream, "md5").hexdigest()
        stream.seek(next_block * TG_BLOCK)
        for number in range(next_block, count):
            check_pause()
            block = stream.read(TG_BLOCK)
            if len(block) != min(TG_BLOCK, size - number * TG_BLOCK):
                raise RuntimeError(tr('Розмір файла змінився під час передачі.'))
            request = (functions.upload.SaveBigFilePartRequest(file_id, number, count, block) if big
                       else functions.upload.SaveFilePartRequest(file_id, number, block))
            while True:
                try:
                    accepted = await asyncio.wait_for(client(request), TELEGRAM_UPLOAD_IDLE_SECONDS)
                    break
                except TELEGRAM_WAITS as exc:
                    # Reuse exactly this file ID, block number and payload. The
                    # server has not accepted this block, so do not advance next.
                    persist()
                    await wait_telegram_limit(exc, number * TG_BLOCK, size)
                except TimeoutError as exc:
                    raise OSError(tr('Telegram не підтвердив блок {0} за {1} с.').format(number + 1, TELEGRAM_UPLOAD_IDLE_SECONDS)) from exc
            if not accepted:
                raise OSError(tr('Telegram не підтвердив блок {0}.').format(number + 1))
            record["next"] = number + 1
            if (number + 1) % 16 == 0 or number + 1 == count:
                persist()
            progress(stream.tell(), size)
    if big:
        return types.InputFileBig(file_id, count, file.name)
    return types.InputFile(file_id, count, file.name, record["md5"])


def expired_document_indices(exc, count):
    if isinstance(exc, (errors.FileReferenceExpiredError, errors.FileReferenceInvalidError, errors.FileReferenceEmptyError)):
        return range(count)
    match = re.fullmatch(r"FILE_REFERENCE_(\d+)_EXPIRED", str(getattr(exc, "message", "")))
    if match and int(match[1]) < count:
        return [int(match[1])]
    return []


def rewind_missing_block(record, exc):
    if isinstance(exc, errors.FilePart0MissingError):
        missing = 0
    elif isinstance(exc, errors.FilePartMissingError):
        missing = exc.which
    else:
        return False
    if not 0 <= missing < record.get("next", 0):
        return False
    record["next"] = missing
    if record.get("cursor_enabled"):
        write_state_file(STATE_FILE.with_name("upload-cursor.json"), {"id": record["id"], "next": missing})
    log.warning(tr('Telegram більше не має блока %d · повторюю передачу з цього блока'), missing + 1)
    return True


def pin_telegram_peer(peer_id, entry, state):
    saved = entry.get("telegram_peer_id")
    if entry.get("parts_done") and saved is None:
        raise RuntimeError(tr('Канал раніше надісланих частин не збережено. Перевір історію Telegram перед продовженням.'))
    for previous in (saved, (entry.get("prepared_uploads") or {}).get("peer"),
                     (entry.get("pending_album") or {}).get("peer_id")):
        if previous is not None and previous != peer_id:
            raise RuntimeError(tr('Змінився Telegram-канал для цього VOD. Поверни канал, у який почалося надсилання.'))
    if saved is None or (not entry.get("upload_stage") and not entry.get("pending_album")):
        entry["telegram_peer_id"] = peer_id
        if not entry.get("pending_album"):
            entry["upload_stage"] = secrets.token_hex(16)
        try:
            save_state(state, checkpoint=True)
        except BaseException:
            if saved is None:
                entry.pop("telegram_peer_id", None)
            entry.pop("upload_stage", None)
            raise


def telegram_upload_cache(client, peer_id, entry):
    session = getattr(client, "session", None)
    auth_key = getattr(getattr(session, "auth_key", None), "key", None)
    session_tag = hashlib.sha256(auth_key).hexdigest() if isinstance(auth_key, bytes) else None
    cache = entry.setdefault("prepared_uploads", {})
    if cache.get("peer") != peer_id or cache.get("session") != session_tag:
        cache.clear()
        cache.update(peer=peer_id, session=session_tag)
    return cache


def telegram_upload_record(cache, index, file, stat):
    key = str(index)
    identity = [str(file.resolve()), stat.st_size, stat.st_mtime_ns]
    record = cache.get(key, {})
    if record.get("source") != identity:
        record = cache[key] = {"source": identity, "id": secrets.randbits(63)}
    return record


def has_all_upload_blocks(record, size):
    return record.get("next") == math.ceil(size / TG_BLOCK)


async def split_with_early_upload(src, vod_dir, client, entity, entry, state):
    loop = asyncio.get_running_loop()
    ready = asyncio.Queue()
    upload = None
    accepting = True

    def forget_recut_parts():
        cache = entry.get("prepared_uploads", {})
        staged = [key for key, item in cache.items() if key.isdecimal() and item.get("early_split")]
        for key in staged:
            del cache[key]
        if staged:
            save_upload_cache(entry, state)

    async def send_ready(queue):
        index = 1
        try:
            peer_id = await telegram_step(lambda: client.get_peer_id(entity))
            pin_telegram_peer(peer_id, entry, state)
            cache = telegram_upload_cache(client, peer_id, entry)
            while item := await queue.get():
                index, file = item
                stat = file.stat()
                record = telegram_upload_record(cache, index, file, stat)
                if record.get("document") or has_all_upload_blocks(record, stat.st_size):
                    continue
                record["early_split"] = True
                started = time.monotonic()
                await telegram_step(lambda: upload_checkpointed(client, file, record, lambda *_: None, state, entry))
                log.info(tr('Передано в Telegram · частина %d · минуло %s'), index, elapsed_text(time.monotonic() - started))
        except JobPaused:
            raise
        except Exception as exc:
            log.warning(tr('Передача з частини %d продовжиться після нарізки: %s'), index, exc)

    def enqueue(index, file):
        nonlocal upload
        if not accepting:
            return
        if upload is None:
            upload = loop.create_task(send_ready(ready))
        if not upload.done():
            ready.put_nowait((index, file))

    async def finish(*, discard):
        nonlocal upload, ready
        if upload is None:
            return
        if discard:
            upload.cancel()
        else:
            ready.put_nowait(None)
        try:
            await upload
        except asyncio.CancelledError:
            if not discard:
                raise
        finally:
            upload = None
            ready = asyncio.Queue()

    async def discard_attempt():
        await finish(discard=True)
        forget_recut_parts()

    def before_retry():
        # Release the old file handle and block IDs before FFmpeg replaces the parts.
        asyncio.run_coroutine_threadsafe(discard_attempt(), loop).result()

    forget_recut_parts()
    try:
        files = await asyncio.to_thread(
            split_for_telegram, src, vod_dir,
            part_ready=lambda index, file: loop.call_soon_threadsafe(enqueue, index, file),
            before_retry=before_retry,
        )
        await finish(discard=len(files) < 2)
        return files
    finally:
        accepting = False
        await finish(discard=True)


async def upload_parts(client: TelegramClient, entity, files: list[Path], caption: str,
                       entry: dict, state: dict) -> None:
    """Persist the outgoing request identity before publishing each album."""
    n = len(files)
    start = int(entry.get("parts_done", 0))
    pending = entry.get("pending_album")
    if not n or not 0 <= start <= n or ((start or pending) and entry.get("parts_total", n) != n):
        raise RuntimeError(tr('Збережений прогрес не відповідає набору частин VOD.'))
    entry["parts_total"] = n
    peer_id = await telegram_step(lambda: client.get_peer_id(entity)) if start < n else None
    if start < n:
        pin_telegram_peer(peer_id, entry, state)
        if start:
            log.info(tr('Частини 1-%d вже залиті, продовжую з %d.'), start, start + 1)
    await verify_confirmed_albums(client, entity, entry)
    repaired = set()
    while start < n:
        if not pending and not entry.get("upload_stage"):
            pin_telegram_peer(peer_id, entry, state)
        last_idx = min(start + ALBUM_SIZE, n)
        if pending:
            last_idx = pending["last_part"]
            if (pending["peer_id"] != peer_id or pending["first_part"] != start + 1
                    or not start < last_idx <= min(n, start + 10)
                    or len(pending["random_ids"]) != last_idx - start):
                raise RuntimeError(tr('Попередню заливку не можна звірити: змінився канал або набір частин VOD.'))
            if not pending.get("document_ids"):
                saved = entry.get("prepared_uploads", {})
                refs = [saved.get(str(i), {}).get("document") for i in range(start + 1, last_idx + 1)]
                if all(refs):
                    pending["document_ids"] = [ref[0] for ref in refs]
            if await album_already_sent(client, entity, pending):
                log.info(tr('Telegram уже прийняв частини %d-%d. Відновлюю стан без повторної заливки.'), start + 1, last_idx)
                entry["telegram_peer_id"] = peer_id
                confirm_album(entry, state, last_idx)
                start, pending = last_idx, None
                continue
        group = files[start:last_idx]
        signatures = [[file.name, file.stat().st_size] for file in group]
        if pending and pending["files"] != signatures:
            raise RuntimeError(tr('Файли попередньої заливки змінилися. Перевір стан альбому в каналі.'))
        first = start + 1
        cache = telegram_upload_cache(client, peer_id, entry)
        part_label = ""
        if n > 1:
            part_label = (tr('\nЧастина {0} з {1}').format(first, n) if first == last_idx else
                          tr('\nЧастини {0}–{1} з {2}').format(first, last_idx, n))
        log.info(tr('Заливаю частини %d-%d з %d'), first, last_idx, n)
        prepared = []
        for index, file in enumerate(group, first):
            label = tr('Telegram · частина {0} із {1} · {2:.1f} МіБ').format(index, n, file.stat().st_size / MB)
            started = time.monotonic()
            stat = file.stat()
            record = telegram_upload_record(cache, index, file, stat)
            if ref := record.get("document"):
                prepared.append(types.InputMediaDocument(types.InputDocument(ref[0], ref[1], bytes.fromhex(ref[2]))))
                report_progress(tr('Telegram · частина {0} із {1} вже підготовлена').format(index, n), journal=False)
                continue
            already_transferred = has_all_upload_blocks(record, stat.st_size)

            def progress(sent: int, total: int) -> None:
                percent = min(100, int(sent * 100 / total)) if total else 0
                if percent != progress.last:
                    progress.last = percent
                    report_progress(label, percent, journal=False, transferred=sent)

            progress.last = -1
            duration, width, height, _ = await asyncio.to_thread(probe, file)
            async def transfer():
                if stat.st_size <= TG_BLOCK and not record.get("next"):
                    return await upload_file_with_timeout(client, file, progress, label)
                return await upload_checkpointed(client, file, record, progress, state, entry)

            handle = await retry_telegram(transfer, tr('завантаження {0}').format(file.name))
            if not already_transferred:
                log.info(tr('Передано в Telegram · частина %d із %d · минуло %s'), index, n,
                         elapsed_text(time.monotonic() - started))
            if index == first and not record.get("marker_filename"):
                record["marker_filename"] = (pending or {}).get("marker_filename") or f"{file.stem[:80]}_vod_{secrets.token_hex(12)}{file.suffix}"
            document = types.InputMediaUploadedDocument(
                file=handle, mime_type="video/mp4",
                attributes=[types.DocumentAttributeFilename(record.get("marker_filename", file.name)),
                            types.DocumentAttributeVideo(duration=int(duration), w=width, h=height,
                                                         supports_streaming=True)],
            )
            register = functions.messages.UploadMediaRequest(peer=entity, media=document)
            try:
                uploaded = await retry_telegram(lambda: client(register), tr('підготовка відео до альбому'))
            except (errors.FilePartMissingError, errors.FilePart0MissingError) as exc:
                if (index, "blocks") in repaired or not rewind_missing_block(record, exc):
                    raise
                repaired.add((index, "blocks"))
                save_upload_cache(entry, state)
                break
            document = utils.get_input_media(uploaded.document)
            ref = document.id
            record["document"] = [ref.id, ref.access_hash, ref.file_reference.hex()]
            save_upload_cache(entry, state)
            prepared.append(document)
        if len(prepared) < len(group):
            continue
        report_progress(tr('Telegram · публікація частин {0}–{1} із {2}').format(first, last_idx, n))
        if not pending:
            latest = await retry_telegram(lambda: client.get_messages(entity, limit=1), tr('читання історії каналу'))
            pending = {"peer_id": peer_id, "first_part": first, "last_part": last_idx,
                       "after_id": latest[0].id if latest else 0, "files": signatures,
                       "marker": f"#vod_{secrets.token_hex(12)}",
                       "random_ids": [secrets.randbelow(2**63 - 1) + 1 for _ in group]}
            if filename := cache[str(first)].get("marker_filename"):
                pending["marker_filename"] = filename
            entry["pending_album"] = pending
            entry.pop("upload_stage", None)
        documents = [media.id.id for media in prepared]
        if pending.get("document_ids") != documents or not pending.get("verified_checkpoint"):
            pending.update(document_ids=documents, verified_checkpoint=True)
            save_state(state, checkpoint=True)
            with contextlib.suppress(OSError):
                STATE_FILE.with_name("upload-staging.json").unlink(missing_ok=True)
        marker = pending["marker"]
        suffix = part_label if "marker_filename" in pending else part_label + "\n" + marker
        cap = caption + suffix
        random_ids = pending["random_ids"]
        if len(prepared) == 1:
            send = functions.messages.SendMediaRequest(peer=entity, media=prepared[0], message=cap, random_id=random_ids[0])
        else:
            media = [types.InputSingleMedia(document, message=cap if i == 0 else "", random_id=random_ids[i])
                     for i, document in enumerate(prepared)]
            send = functions.messages.SendMultiMediaRequest(peer=entity, multi_media=media)
        # Keep the request and its random IDs when a response is lost.
        try:
            result = await retry_telegram(lambda: client(send), tr('надсилання альбому'))
            sent_ids = {update.random_id: update.id for update in getattr(result, "updates", ())
                        if isinstance(update, types.UpdateMessageID)}
            if all(rid in sent_ids for rid in random_ids):
                pending["message_ids"] = [sent_ids[rid] for rid in random_ids]
        except errors.RandomIdDuplicateError:
            if not await album_already_sent(client, entity, pending):
                raise
        except errors.BadRequestError as exc:
            indices = expired_document_indices(exc, len(group))
            if indices and (start, "references") not in repaired:
                for offset in indices:
                    cache[str(first + offset)].pop("document", None)
                repaired.add((start, "references"))
                log.warning(tr('Telegram відхилив тимчасове посилання. Оновлюю дані підготовлених відео.'))
            elif len(group) == 1 and (first, "blocks") not in repaired and rewind_missing_block(cache[str(first)], exc):
                repaired.add((first, "blocks"))
            else:
                raise
            save_state(state)
            continue
        entry["telegram_peer_id"] = peer_id
        confirm_album(entry, state, last_idx)
        log.info(tr('Telegram підтвердив публікацію · %d із %d частин'), last_idx, n)
        start, pending = last_idx, None


def archive_source(src: Path, video_id: str, entry: dict, state: dict) -> Path:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    date = (entry.get("created_at") or "")[:10]
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date):
        date = datetime.now().date().isoformat()
    title = entry.get("title") or ""
    if not title or title == tr('без назви'):
        title = f"VOD {video_id}"
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title)
    title = " ".join(title.split()).encode("utf-8")[:165].decode("utf-8", "ignore").strip(" .") or "VOD"
    name = f"{date} — {title}"
    target = ARCHIVE_DIR / f"{name}{src.suffix.lower()}"
    if target.exists():
        target = ARCHIVE_DIR / f"{name} ({video_id}){src.suffix.lower()}"
    if target.exists():
        raise FileExistsError(tr('Файл архіву вже існує: {0}').format(target))
    entry["archive_target"] = str(target)
    size = src.stat().st_size
    entry["archive_size"] = size
    save_state(state)
    if src.stat().st_dev == ARCHIVE_DIR.stat().st_dev:
        src.rename(target)
    else:
        require_disk_space(ARCHIVE_DIR, size, tr('копії VOD у локальному архіві'))
        temporary = target.with_suffix(target.suffix + ".partial")
        with src.open("rb") as source_file, temporary.open("wb") as destination_file:
            copied = 0
            previous = -1
            while block := source_file.read(8 * MB):
                check_pause()
                destination_file.write(block)
                copied += len(block)
                percent = int(copied * 100 / size)
                if percent != previous:
                    report_progress(tr('Копіювання оригіналу до архіву'), percent, transferred=copied)
                    previous = percent
            destination_file.flush()
            os.fsync(destination_file.fileno())
        if temporary.stat().st_size != size:
            raise RuntimeError(tr('Копіювання оригіналу не завершилось.'))
        temporary.rename(target)
    entry["original_path"] = str(target)
    entry.pop("archive_note", None)
    save_state(state)
    return target


def part_digest(path: Path) -> str:
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        while block := stream.read(4 * MB):
            check_pause()
            digest.update(block)
        return digest.hexdigest()


def validate_local_source(path, expected, entry):
    # Never trust only size/mtime when reusing previously decoded or uploaded bytes.
    before = path.stat()
    digest = part_digest(path)
    previous = entry.get("decoded_sha256")
    if previous and digest != previous:
        raise InvalidArchiveVod(tr('Вибраний файл змінився. Додайте його повторно з диска.'))
    metadata = validate_vod_file(path, expected, decoded=bool(previous))
    after = path.stat()
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise InvalidArchiveVod(tr('Вибраний файл змінився. Додайте його повторно з диска.'))
    entry["decoded_sha256"] = digest
    return metadata


def check_mp4_size(path: Path, size: int) -> bool:
    """Check MP4 box boundaries and report whether a nonfragmented index precedes the media."""
    # FFprobe can report the original duration of a truncated faststart MP4.
    # Skip over payloads and check top-level MP4 box lengths against the actual EOF.
    with path.open("rb") as stream:
        offset = 0
        indexed = media = fragmented = False
        while offset < size:
            stream.seek(offset)
            header = stream.read(8)
            length = int.from_bytes(header[:4], "big")
            header_size = 8
            if length == 1:
                length = int.from_bytes(stream.read(8), "big")
                header_size = 16
            elif length == 0:
                length = size - offset
            if len(header) != 8 or not header_size <= length <= size - offset:
                raise InvalidVod(tr('Розмір {0} не відповідає структурі MP4.').format(path.name))
            box = header[4:8]
            if box == b"moov" and not media:
                indexed = True
            elif box == b"moof":
                fragmented = True
            elif box == b"mdat":
                media = True
            offset += length
    return indexed and media and not fragmented


def diagnose_split(paths: list[Path], reason: InvalidVod) -> None:
    log.warning(tr('Додаткова перевірка FFmpeg: %s'), reason)
    for path in paths:
        report_progress(tr('Діагностика FFmpeg · {0}').format(path.name))
        try:
            read_media_to_end(path)
        except subprocess.CalledProcessError as exc:
            raise_media_error(path, exc)
    # A successful decode cannot prove that a missing segment was included.
    raise reason


def validate_part(path: Path) -> float:
    size = path.stat().st_size
    if not 0 < size <= PART_HARD_MB * MB:
        raise InvalidVod(tr('Неприпустимий розмір частини {0}: {1} байт.').format(path.name, size))
    try:
        seconds = media_metadata(path)[0]
        check_mp4_size(path, size)
        return seconds
    except InvalidVod as exc:
        diagnose_split([path], exc)


def validate_split_duration(files: list[Path], expected: float, actual: float) -> None:
    if not math.isfinite(expected) or expected <= 0:
        raise InvalidVod(tr('Невідома тривалість VOD для звірки нарізки.'))
    if abs(actual - expected) > min(expected * 0.1, max(10, expected * 0.01)):
        diagnose_split(files, InvalidVod(tr('Тривалість частин {0:.1f} с, очікується {1:.1f} с.').format(actual, expected)))


def validate_split(files: list[Path], expected: float) -> None:
    report_progress(tr('Швидка перевірка частин'))
    actual = 0.0
    for index, path in enumerate(files, 1):
        report_progress(tr('Перевірка нарізки · частина {0} із {1}').format(index, len(files)))
        actual += validate_part(path)
    validate_split_duration(files, expected, actual)


def existing_split(vod_dir: Path, expected: float) -> list[Path]:
    try:
        marker = json.loads((vod_dir / "split.done").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []
    hashes = None
    if isinstance(marker, dict):
        hashes = marker.get("hashes")
        duration = marker.get("duration")
        if not isinstance(hashes, list) or not isinstance(duration, (int, float)):
            return []
        count = len(hashes)
        expected = expected or duration
    elif type(marker) is int:
        count = marker
    else:
        return []
    if count <= 0:
        return []
    if len(split_parts(vod_dir)) != count:
        return []
    files = [vod_dir / f"part_{i:03d}.mp4" for i in range(count)]
    if any(path.is_symlink() or not path.is_file() or path.stat().st_size == 0 for path in files):
        return []
    validate_split(files, expected)
    if hashes is not None:
        report_progress(tr('Звірка контрольних сум частин'))
        for index, (path, digest) in enumerate(zip(files, hashes), 1):
            report_progress(tr('Звірка контрольної суми · частина {0} із {1}').format(index, len(files)))
            if part_digest(path) != digest:
                diagnose_split([path], InvalidVod(tr('Контрольна сума {0} змінилася.').format(path.name)))
    return files


def prepare_local_clip(src: Path, vod_dir: Path, excerpt: dict, started_sending: bool) -> tuple[Path, float]:
    start, end = excerpt.get("start"), excerpt.get("end")
    if type(start) is not int or start < 0 or (end is None and not start) or (
            end is not None and (type(end) is not int or end <= start)):
        raise InvalidArchiveVod(tr('Некоректний час початку або кінця уривка.'))
    source_duration = media_metadata(src)[0]
    if start >= source_duration or (end is not None and end > source_duration + 0.05):
        raise InvalidArchiveVod(tr('Межі уривка виходять за тривалість файла ({0:.1f} с).').format(source_duration))
    expected = min(end, source_duration) - start if end is not None else source_duration - start

    output = vod_dir / "local-clip.mp4"
    if output.is_symlink():
        raise InvalidArchiveVod(tr('Робочий файл уривка недоступний.'))
    if output.is_file():
        if abs(media_metadata(output)[0] - expected) > 0.5:
            raise InvalidArchiveVod(tr('Тривалість підготовленого уривка не збігається з вибраними межами.'))
        return output, expected
    if started_sending:
        raise InvalidArchiveVod(tr('Робочий файл уривка відсутній після початку надсилання.'))

    temporary = vod_dir / "local-clip.partial.mp4"
    temporary.unlink(missing_ok=True)
    estimate = math.ceil(src.stat().st_size * expected / source_duration)
    require_disk_space(vod_dir, estimate + disk_reserve(estimate), tr('підготовки уривка'))
    report_progress(tr('Підготовка уривка з локального файла'))
    try:
        run_media(
            ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-ss", str(start), "-i", str(src),
             "-t", str(expected), "-map", "0:v:0", "-map", "0:a?",
             "-vf", "scale=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(temporary)],
            stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=MEDIA_CREATION_FLAGS,
        )
        if abs(media_metadata(temporary)[0] - expected) > 0.5:
            raise InvalidArchiveVod(tr('Тривалість підготовленого уривка не збігається з вибраними межами.'))
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return output, expected


def notify_download_started(title: str) -> None:
    import windows_notifications

    def show():
        try:
            windows_notifications.show_download(BASE_DIR, tr('Завантаження VOD за розкладом'), title)
        except (OSError, ValueError, subprocess.SubprocessError, KeyError):
            log.warning(tr('Не вдалося показати сповіщення Windows.'))

    # PowerShell startup must not delay media transfer or pause handling.
    try:
        threading.Thread(target=show, name="vod-notification").start()
    except RuntimeError:
        log.warning(tr('Не вдалося показати сповіщення Windows.'))


async def process_vod(get_destination, v: dict, entry: dict, state: dict, *, scheduled=False) -> dict:
    # The worker owns one job at a time. Legacy storage helpers read the active mode.
    global ARCHIVE_MODE
    default=ARCHIVE_MODE
    ARCHIVE_MODE=destination_for(v["id"],entry)
    try:
        if ARCHIVE_MODE in ("both","disk") and ARCHIVE_DIR.is_relative_to(DOWNLOAD_DIR.resolve()):
            raise RuntimeError(tr('Вибери папку архіву поза папкою тимчасових завантажень.'))
        return await process_recording(get_destination,v,entry,state,scheduled=scheduled)
    finally:
        ARCHIVE_MODE=default

async def process_recording(get_destination, v: dict, entry: dict, state: dict, *, scheduled=False) -> dict:
    video_id = str(v["id"])
    title = (v.get("title") or tr('без назви')).strip()
    imported = video_id.startswith("file_")
    mode = "telegram" if imported else ARCHIVE_MODE
    source_id = video_id.split("_clip_", 1)[0]
    url = f"https://www.twitch.tv/videos/{source_id}"
    measured_seconds = 0

    vod_dir = DOWNLOAD_DIR / video_id
    vod_dir.mkdir(parents=True, exist_ok=True)
    if vod_dir.resolve() != DOWNLOAD_DIR.resolve() / video_id or vod_dir.is_symlink():
        raise RuntimeError(tr('Робоча папка VOD виходить за межі папки завантажень.'))
    temporary = {}

    if imported:
        src = Path(entry.get("source_file") or "")
        if (not src.is_absolute() or src.suffix.lower() not in {".mp4", ".mkv", ".mov", ".ts", ".webm", ".m4v"}
                or not src.is_file() or src.resolve().is_relative_to(vod_dir.resolve())):
            raise InvalidArchiveVod(tr('Вибраний відеофайл недоступний або має неприпустимий шлях.'))
        stat = src.stat()
        if (stat.st_size, stat.st_mtime_ns) != (entry.get("source_size"), entry.get("source_mtime_ns")):
            raise InvalidArchiveVod(tr('Вибраний файл змінився. Додайте його повторно з диска.'))
    else:
        original_path = entry.get("original_path") or entry.get("archive_target")
        src = Path(original_path) if original_path else None
        if src and src.is_file():
            size = src.stat().st_size
            if not size or (entry.get("archive_size") and size != entry["archive_size"]):
                raise InvalidArchiveVod(tr('Розмір файла в локальному архіві змінився: {0}').format(src))
            entry["original_path"] = str(src)
        else:
            src = None
            entry.pop("original_path", None)
    marker_path = vod_dir / "split.done"
    started_sending = entry.get("parts_done", 0) or entry.get("pending_album")
    local_clip = entry.get("local_clip") if imported else None
    if local_clip is not None:
        if not isinstance(local_clip, dict):
            raise InvalidArchiveVod(tr('Некоректний час початку або кінця уривка.'))
        src, duration = await asyncio.to_thread(prepare_local_clip, src, vod_dir, local_clip, bool(started_sending))
        entry["clip_seconds"] = duration
    expected_seconds = parse_duration(v.get("duration"))
    options = entry.get("stream_options") or {}
    clip = "_clip_" in video_id or local_clip is not None
    if clip:
        expected_seconds = entry.get("clip_seconds", 0)
    working_duration = min(expected_seconds, TEST_MAX_MINUTES * 60) if TEST_MAX_MINUTES else expected_seconds
    files = []
    if marker_path.is_file() and mode != "disk":
        try:
            reference = working_duration
            if not reference and src:
                reference = (await asyncio.to_thread(probe, src))[0]
            files = await asyncio.to_thread(existing_split, vod_dir, reference)
        except InvalidVod as exc:
            if started_sending:
                raise InvalidArchiveVod(tr('Нарізка змінилася після початку надсилання. {0}').format(exc)) from exc
            marker_path.unlink(missing_ok=True)
            raise
    if mode != "disk" and not files:
        # With a prior upload, do not re-cut parts whose boundaries may already exist in Telegram.
        if started_sending and (marker_path.is_file() or entry.get("parts_total", 0) > 1):
            raise RuntimeError(tr('Набір частин пошкоджено після початку заливки. Перевір локальні файли й Telegram.'))
        marker_path.unlink(missing_ok=True)
    split_ready = bool(files)
    keep_original = mode in ("both", "disk") and not TEST_MAX_MINUTES
    if src:
        try:
            if imported and local_clip is None:
                metadata = await asyncio.to_thread(validate_local_source, src, working_duration, entry)
            else:
                metadata = await asyncio.to_thread(validate_vod_file, src, working_duration)
            measured_seconds = metadata[0]
            if imported:
                entry["clip_seconds"] = metadata[0]
        except InvalidVod as exc:
            raise InvalidArchiveVod(tr('Файл у локальному архіві {0}: {1}').format(src, exc)) from exc
    if mode != "disk":
        client, entity = await telegram_step(get_destination)
    if not src and (keep_original or not split_ready):
        for suffix in (".mp4", ".mkv", ".webm", ".ts"):
            candidate = vod_dir / ("vod" + suffix)
            if not candidate.is_file() or candidate.is_symlink():
                continue
            try:
                await asyncio.to_thread(validate_vod_file, candidate, working_duration)
            except InvalidVod as exc:
                discard_invalid_vod(candidate, exc)
                continue
            src = candidate
            break
        if not src and split_ready and mode == "both":
            entry["archive_note"] = tr('Доступні лише раніше нарізані частини. Повного файла немає.')
            log.warning(entry["archive_note"])
        elif not src:
            report_progress(tr('Завантаження VOD'))
            on_started = None
            if scheduled and os.name == "nt":
                on_started = lambda: notify_download_started(title)
            quality = options.get("quality", _env("VOD_QUALITY", vod_stream.BEST))
            custom = clip or options.get("unmute") or options.get("track") or quality != vod_stream.BEST
            if not TEST_MAX_MINUTES and (keep_original or custom or v.get("follow_live")):
                options = {"quality": _env("VOD_QUALITY", vod_stream.BEST), **options}
                if not clip and expected_seconds:
                    options["expected_seconds"] = expected_seconds
                if v.get("follow_live"):
                    options["track"] = True
                folder = ARCHIVE_DIR if keep_original else vod_dir
                folder.mkdir(parents=True, exist_ok=True)
                partial = folder / f"{video_id}.partial.mp4"
                checkpoint = vod_dir / "stream-checkpoint.json"

                def stream_progress(message, percent):
                    nonlocal on_started
                    try: written=partial.stat().st_size if percent is not None else None
                    except OSError: written=None
                    report_progress(message, percent, journal=percent is None, transferred=written)
                    if on_started and percent is not None:
                        on_started()
                        on_started = None

                def capture():
                    with vod_stream.open_twitch(TWITCH_COOKIES) as client:
                        return vod_stream.record(client, url, partial, checkpoint, options,
                            active=lambda: vod_stream.is_active_vod(client, source_id),
                            report=stream_progress,
                            save=write_state_file, check_pause=check_pause,
                            space=lambda path, size: require_disk_space(path, size + disk_reserve(size), tr('запису MP4')))
                try:
                    result = await asyncio.to_thread(capture)
                except DownloadError as exc:
                    check_twitch_availability(exc, source_id, vod_dir)
                    raise
                if result.get("vod_title"):
                    entry["title"] = result["vod_title"]
                date = result.get("vod_date") or ""
                if not entry.get("created_at") and re.fullmatch(r"[0-9]{8}", date):
                    entry["created_at"] = f"{date[:4]}-{date[4:6]}-{date[6:]}"
                duration = result["to"] - result["from"]
                try:
                    await asyncio.to_thread(validate_vod_file, partial, max(duration, expected_seconds))
                except InvalidVod:
                    partial.unlink()
                    checkpoint.unlink(missing_ok=True)
                    raise
                entry["clip_seconds"] = duration
                entry["stream_note"] = (tr('Діапазон {0:.1f}–{1:.1f} с · якість {2} · відновлено звук у {3} фр. · заглушених фрагментів {4}').format(result['from'], result['to'], result['format'], result.get('restored', 0), result['muted']))
                log.info("%s", entry["stream_note"])
                if keep_original:
                    src = await asyncio.to_thread(archive_source, partial, video_id, entry, state)
                else:
                    src = vod_dir / "vod.mp4"
                    partial.rename(src)
                save_state(state)
                checkpoint.unlink(missing_ok=True)
            else:
                src = await asyncio.to_thread(download_vod, url, vod_dir, expected_seconds, entry,
                                              on_started=on_started)
        if keep_original and src and not entry.get("original_path"):
            report_progress(tr('Збереження повного VOD'))
            temporary.update(cleanup_manifest(vod_dir, [src]))
            src = await asyncio.to_thread(archive_source, src, video_id, entry, state)
    if src:
        entry.pop("invalid_downloads", None)

    if mode == "disk":
        return temporary
    start = int(entry.get("parts_done", 0))
    if start and start == entry.get("parts_total"):
        await verify_confirmed_albums(client, entity, entry)
        return cleanup_manifest(vod_dir, [src, *files, marker_path if split_ready else None])
    if not split_ready:
        report_progress(tr('Нарізання для Telegram'))
        files = await split_with_early_upload(src, vod_dir, client, entity, entry, state)

    seconds = measured_seconds or entry.get("clip_seconds")
    if not seconds:
        seconds = 0
        for path in files:
            seconds += (await asyncio.to_thread(probe, path))[0]
    minutes = int(seconds // 60)
    duration = (tr("Тривалість — менше хвилини") if minutes == 0 else
                tr("Тривалість — {0} год {1} хв").format(*divmod(minutes, 60)))
    if imported:
        date = datetime.fromtimestamp(stat.st_mtime).strftime("%d.%m.%Y")
    else:
        date = fmt_created(entry.get("created_at") or v.get("created_at") or "").split(" ")[0]
    caption = "\n".join(filter(None, ((entry.get("title") or title)[:380], date, duration)))
    temporary.update(cleanup_manifest(vod_dir, [src, *files, marker_path if split_ready or files != [src] else None]))
    await upload_parts(client, entity, files, caption, entry, state)
    return temporary


TEMPORARY_FILE = re.compile(r"(?:part_[0-9]{3,}\.mp4|vod\.(?:mp4|mkv|webm|ts)|split\.done|local-clip\.mp4)")


def cleanup_manifest(directory, paths):
    # Only files actually used by this job, never a scan of the whole directory.
    owned = {}
    for path in paths:
        if not path or path.parent != directory or not TEMPORARY_FILE.fullmatch(path.name):
            continue
        if path.is_file() and not path.is_symlink():
            stat = path.stat()
            owned[path.name] = [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
    return owned


def cleanup_vod(video_id: str, download_root: Path, owned: dict) -> bool:
    directory = download_root / video_id
    try:
        if (not re.fullmatch(vod_stream.JOB_ID, video_id) or directory.is_symlink() or
                directory.resolve() != directory):
            raise ValueError(tr('Небезпечний шлях до тимчасових файлів VOD.'))
        for name, identity in owned.items():
            if not TEMPORARY_FILE.fullmatch(name):
                continue
            path = directory / name
            if cleanup_manifest(directory, [path]).get(name) == identity and isinstance(identity, list):
                path.unlink(missing_ok=True)
        try:
            directory.rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                raise
    except FileNotFoundError:
        if not directory.exists():
            return True
        log.warning(tr('Очищення VOD %s не завершено: тимчасові файли змінилися.'), video_id)
        return False
    except (OSError, RuntimeError, ValueError) as exc:
        log.warning(tr('Очищення VOD %s не завершено: %s'), video_id, exc)
        return False
    return True


def retry_pending_cleanup(state: dict) -> None:
    download_root = DOWNLOAD_DIR.resolve()
    changed = False
    for video_id, entry in state["seen"].items():
        pending_root = entry.get("cleanup_pending")
        if pending_root is None or entry.get("library_deleted") or entry.get("status") not in ("ok", "local"):
            continue
        if pending_root != str(download_root):
            log.warning(tr('Очищення VOD %s відкладено: змінилася папка тимчасових завантажень.'), video_id)
        # Old releases stored only a directory name. It may now hold unrelated data.
        elif not isinstance(entry.get("cleanup_files"), dict) or cleanup_vod(video_id, download_root, entry["cleanup_files"]):
            entry.pop("cleanup_pending", None)
            entry.pop("cleanup_files", None)
            changed = True
    if changed:
        save_state(state, checkpoint=True)


def session_ready(*, create=False):
    if os.name != 'nt':
        return True
    from private_settings import restrict_session
    return restrict_session(TG_SESSION_FILE, create=create)


async def process_all(todo: list[dict], state: dict, discovered: bool = True, *,
                      scheduled: bool = False, temporary_discovery: bool = False,
                      failure_times: dict[int, str] | None = None) -> tuple[int, int, bool]:
    global active_job_id
    seen = state["seen"]
    client, entity = None, None

    async def get_destination():
        nonlocal client, entity
        if entity is None:
            report_progress(tr('Підключення до Telegram'))
            if client is None:
                if not session_ready():
                    raise RuntimeError(tr('Потрібно увійти в Telegram.'))
                client = TelegramClient(TG_SESSION_FILE, int(TG_API_ID), TG_API_HASH,
                                        connection_retries=10, retry_delay=5,
                                        flood_sleep_threshold=0, receive_updates=False,
                                        raise_last_call_error=True)
            await client.connect()
            if not await client.is_user_authorized():
                raise RuntimeError(tr('Потрібно увійти в Telegram.'))
            channel = int(TG_CHANNEL) if re.fullmatch(r"-?\d+", TG_CHANNEL) else TG_CHANNEL
            try:
                target = await client.get_entity(channel)
            except ValueError:
                await client.get_dialogs()
                target = await client.get_entity(channel)
            if not isinstance(target, types.Channel) or not target.broadcast:
                raise RuntimeError(tr('Адресат Telegram має бути каналом для публікацій. Перевірте назву або ID каналу.'))
            permissions = await client.get_permissions(target, "me")
            if not permissions.post_messages:
                raise RuntimeError(tr('Акаунт Telegram не може публікувати в цьому каналі.'))
            entity = await client.get_input_entity(target)
            report_progress(tr('Канал Telegram: {0} (ID {1})').format(target.title, target.id))
        return client, entity

    async def notify(text: str) -> None:
        if TG_NOTIFY_SELF and client is not None and client.is_connected():
            try:
                if await client.is_user_authorized():
                    await asyncio.wait_for(client.send_message("me", f"Twitch VOD Archiver\n{text}"), timeout=15)
            except Exception:
                log.warning(tr('Не вдалося надіслати сповіщення у Збережені повідомлення.'), exc_info=True)

    ok = failed = unavailable = 0
    temporary_failure = False
    try:
        if ARCHIVE_MODE != "disk" and not todo and TG_NOTIFY_SELF:
            try:
                await get_destination()
            except Exception:
                if not scheduled:
                    await notify(tr('Архівацію зупинено. Дивись причину в журналі програми.'))
                raise
        for v in todo:
            if (REQUEST_DIR / "queue.stopped").exists():
                break
            video_id = str(v["id"])
            title = (v.get("title") or tr('без назви')).strip()

            entry = seen.setdefault(video_id, {"retries": 0, "parts_done": 0})
            entry["title"] = title
            log.info("=== VOD: %s (%s)", title, fmt_created(v.get("created_at", "")))
            try:
                active_job_id = video_id
                report_progress(tr('Підготовка · {0}').format(title))
                temporary = await process_vod(get_destination, v, entry, state, scheduled=scheduled)
                check_pause()
                active_job_id = None
                disk_only = destination_for(video_id,entry)=="disk"
                if TEST_MAX_MINUTES and not video_id.startswith("file_"):
                    seen.pop(video_id, None)  # тест: VOD не вважається залитим
                    log.warning(tr('Тестовий режим: VOD не позначено як залитий, його ще можна залити повністю.'))
                else:
                    entry.pop("upload_stage", None)
                    entry.pop("decoded_sha256", None)
                    already_sent = entry.pop('telegram_done', False)
                    if already_sent:
                        entry['archive_mode'] = 'both'
                    entry["status"] = "local" if disk_only and not already_sent else "ok"
                    if not disk_only:
                        entry.pop("confirmed_albums", None)
                    entry.pop("error", None)
                    entry.pop("priority", None)
                    if not disk_only:
                        mark_full_vod_skipped(seen, video_id)
                pending_telegram = disk_only and entry.get('status') != 'ok' and (entry.get("parts_done", 0) > 0 or entry.get("pending_album") or entry.get("prepared_uploads"))
                cleanup = not pending_telegram and (DELETE_AFTER_UPLOAD or disk_only)
                download_root = DOWNLOAD_DIR.resolve() if cleanup else None
                tracked = download_root is not None and not TEST_MAX_MINUTES
                if tracked:
                    entry.update(cleanup_pending=str(download_root), cleanup_files=temporary or {})
                # Both snapshots must confirm completion before deleting the files needed to resume.
                save_state(state, checkpoint=tracked)
                if download_root is not None and await asyncio.to_thread(cleanup_vod, video_id, download_root, temporary or {}) and tracked:
                    entry.pop("cleanup_pending", None)
                    entry.pop("cleanup_files", None)
                    try:
                        save_state(state, checkpoint=True)
                    except OSError as exc:
                        # The completed job must never be requeued after successful publication.
                        log.warning(tr('Очищення VOD %s не завершено: %s'), video_id, exc)
                ok += 1
                log.info(tr('Готово.'))
                continue
            except JobPaused:
                entry.update(status="paused")
                entry.pop("upload_stage", None)
                entry.pop("error", None)
                save_state(state, checkpoint=True)
                active_job_id = None
                stop = REQUEST_DIR / "queue.stopped"
                if stop.exists():
                    # A previous job can finish between the last UI tick and
                    # the click. Resume the job that actually stopped.
                    if stop.read_text(encoding="utf-8").strip() != video_id:
                        temp = stop.with_suffix(".tmp")
                        temp.write_text(video_id, encoding="utf-8")
                        temp.replace(stop)
                    log.info(tr('Чергу зупинено'))
                report_progress(tr('Зупинено · {0} · файли збережено').format(title))
                break
            except VodUnavailable as exc:
                unavailable += 1
                entry.update(status=exc.status, error=str(exc))
                entry.pop("priority", None)
                log.warning("VOD %s: %s", video_id, exc)
            except InvalidVod as exc:
                failed += 1
                detected = _alert_now()
                if failure_times is not None:
                    failure_times.setdefault(6, detected)
                count = int(entry.get("invalid_downloads", 0))
                if not isinstance(exc, InvalidArchiveVod):
                    count += 1
                    entry["invalid_downloads"] = count
                if isinstance(exc, InvalidArchiveVod) or count >= 2:
                    entry.update(status="invalid", error=tr('{0} Після виправлення натисни «Повторити».').format(exc))
                    entry.pop("priority", None)
                    if TG_NOTIFY_SELF and ARCHIVE_MODE != "disk":
                        entry["invalid_alert_pending"] = True
                        entry["invalid_alert_at"] = detected
                    log.error(tr('VOD %s вилучено з автоматичної черги: %s'), video_id, exc)
                else:
                    entry.update(status="failed", error=str(exc))
                    log.warning(tr('VOD %s не пройшов перевірку. Спробую завантажити ще раз: %s'), video_id, exc)
            except Exception as exc:
                if client is not None and entity is None:
                    if not scheduled:
                        await notify(tr('Архівацію зупинено. Дивись причину в журналі програми.'))
                    raise
                failed += 1
                transient = is_temporary(exc)
                temporary_failure |= transient
                if failure_times is not None:
                    failure_times.setdefault(TEMPORARY_FAILURE if transient else 6, _alert_now())
                entry["retries"] = int(entry.get("retries", 0)) + 1
                entry["status"] = "failed"
                entry["error"] = ((exc.stderr or "").strip()[-500:] or str(exc)
                                  if isinstance(exc, subprocess.CalledProcessError) else str(exc))
                log.error(tr('Не вдалося (спроба %d; повторю на наступному запуску): %s'),
                          entry["retries"], exc)
                log.debug(tr('Деталі помилки'), exc_info=True)
            finally:
                active_job_id = None
                entry.pop("upload_stage", None)
            save_state(state)
        summary = tr('Оброблено VOD: {0}. Помилок: {1}. Недоступних VOD: {2}.').format(ok, failed, unavailable)
        paused = sum(seen.get(str(v["id"]), {}).get("status") == "paused" for v in todo)
        if paused:
            summary += tr(' Зупинено користувачем: {0}.').format(paused)
        if not discovered:
            summary += tr(' Перевірка Twitch не вдалася.')
        if not scheduled or (not failed and discovered and not (temporary_failure or temporary_discovery)):
            await notify(summary)
    finally:
        if client is not None:
            await client.disconnect()
    return ok, failed, temporary_failure


# ----------------------------- вхід у Telegram --------------------------------
async def telegram_login() -> int:
    """Одноразовий інтерактивний вхід: номер телефону, код з Telegram, пароль 2FA (якщо є)."""
    session_ready(create=True)
    client = TelegramClient(TG_SESSION_FILE, int(TG_API_ID), TG_API_HASH)
    await client.start()
    me = await client.get_me()
    await client.get_dialogs()  # кеш каналів, щоб працював і числовий TG_CHANNEL
    log.info(tr('Вхід виконано як %s. Сесія збережена у %s.session'), me.first_name, TG_SESSION_FILE)
    await client.disconnect()
    return 0


# ----------------------------- головний --------------------------------------
async def send_run_alert(text: str) -> bool:
    if not session_ready():
        return False
    client = TelegramClient(TG_SESSION_FILE, int(TG_API_ID), TG_API_HASH, timeout=8,
                            connection_retries=0, request_retries=0, flood_sleep_threshold=0,
                            receive_updates=False)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return False
        await client.send_message("me", f"Twitch VOD Archiver\n{text}")
        return True
    finally:
        await client.disconnect()


def _alert_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _alert_time(value) -> str:
    try:
        moment = datetime.fromisoformat(value)
        offset = moment.strftime("%z")
        if offset:
            return moment.strftime("%d.%m.%Y %H:%M:%S") + f" (UTC{offset[:3]}:{offset[3:]})"
    except (TypeError, ValueError):
        pass
    return tr('час не збережено')


def _previous_schedule_succeeded() -> bool:
    # Pre-1.2.2 could leave a delivered alert pending after a successful check.
    try:
        last = json.loads(LAST_RUN_FILE.read_text(encoding="utf-8"))
        return isinstance(last, dict) and last.get("scheduled") is True and last.get("code") == 0
    except (OSError, ValueError):
        return False


def record_run_result(code: int, scheduled: bool, detail: str | None = None, *, failed_at=None) -> bool:
    """Called while holding the worker lock. Keep the visible result even if state is damaged."""
    result = {"finished_at": _alert_now(),
              "scheduled": scheduled, "code": code, "detail": detail or "", "run_id": active_run_id}
    failed_at = failed_at or result["finished_at"]
    state, health = None, {}
    try:
        state = load_state()
        previous = state.get("run_health") or {}
        health = dict(previous)
        # The acknowledgement below must mutate the object saved to disk, even
        # when this run did not change the counters before the delivery attempt.
        state["run_health"] = health
        notifications_enabled = TG_NOTIFY_SELF and ARCHIVE_MODE != "disk"
        legacy = [key for key in ("pending_permanent", "pending_alert")
                  if health.get(key) and key + "_at" not in health]
        if legacy:
            recovered = _previous_schedule_succeeded()
            for key in legacy:
                if recovered:
                    health.pop(key)
                else:
                    health[key + "_at"] = None
        if scheduled:
            streak = int(health.get("scheduled_streak", 0)) + 1 if code == TEMPORARY_FAILURE else 0
            health["scheduled_streak"] = streak
            result["temporary_streak"] = streak
            if code != TEMPORARY_FAILURE:
                health["alert_sent"] = False
            elif streak >= TEMPORARY_ALERT_AFTER and not health.get("alert_sent"):
                health["pending_alert"] = streak
                health["pending_alert_at"] = failed_at
            if code == 0:
                health.pop("permanent_alert_sent", None)
            elif code != TEMPORARY_FAILURE:
                reason = detail or {
                    2: tr('Перевір налаштування та наявність FFmpeg.'),
                    3: tr('Не вдалося перевірити Twitch.'),
                    5: tr('Не вдалося почати або завершити обробку черги.'),
                    6: tr('Один або кілька VOD не вдалося обробити.'),
                }.get(code, tr('Архівацію перервано.'))
                if reason != health.get("permanent_alert_sent") and (
                        reason != health.get("pending_permanent") or not health.get("pending_permanent_at")):
                    health["pending_permanent"] = reason
                    health["pending_permanent_at"] = failed_at
        if not notifications_enabled:
            for key in ("pending_alert", "pending_alert_at", "pending_permanent",
                        "pending_permanent_at", "permanent_alert_sent", "alert_sent"):
                health.pop(key, None)
        if health != previous:
            save_state(state)
    except (OSError, RuntimeError, ValueError, TypeError):
        log.exception(tr('Не вдалося зберегти лічильник збоїв архіватора.'))
        state = None
    try:
        write_state_file(LAST_RUN_FILE, result)
    except OSError:
        log.exception(tr('Не вдалося зберегти результат останнього запуску.'))
        saved = False
    else:
        saved = True
    if state is None or not notifications_enabled or not (TG_API_ID and TG_API_HASH):
        return saved
    pending = health.get("pending_alert", 0)
    permanent = health.get("pending_permanent")
    invalid = [(video_id, entry) for video_id, entry in state["seen"].items()
               if entry.get("status") == "invalid" and entry.get("invalid_alert_pending")]
    messages = []
    if pending:
        messages.append(tr('{0} тимчасових збоїв планового запуску поспіль.').format(pending))
        messages.append(tr('Останній збій у серії — {0}').format(_alert_time(health.get("pending_alert_at"))))
    if permanent:
        messages.append(tr('Збій планового запуску — {0}').format(_alert_time(health.get("pending_permanent_at"))))
        messages.append(permanent)
    if invalid:
        ids = ", ".join(f"{video_id} ({_alert_time(entry.get('invalid_alert_at'))})"
                        for video_id, entry in invalid[:10])
        remaining = tr(' та ще {0}').format(len(invalid) - 10) if len(invalid) > 10 else ""
        messages.append(tr('Записи зупинено через непридатний файл: {0}{1}. Перевір історію VOD.').format(ids, remaining))
    if not messages:
        return saved
    messages.append(tr('Останній запуск завершився успішно — {0}').format(_alert_time(result["finished_at"]))
                    if code == 0 else tr('Подробиці є в журналі програми.'))
    try:
        delivered = asyncio.run(asyncio.wait_for(send_run_alert("\n".join(messages)), timeout=15))
    except Exception:
        log.warning(tr('Telegram ще не прийняв сповіщення про збої. Повторю пізніше.'), exc_info=True)
        return saved
    if not delivered:
        return saved
    if pending:
        health.update(pending_alert=0, alert_sent=bool(health.get("scheduled_streak")))
        health.pop("pending_alert_at", None)
    if permanent:
        health.pop("pending_permanent", None)
        health.pop("pending_permanent_at", None)
        if code != 0 or not scheduled:
            health["permanent_alert_sent"] = permanent
    for _, entry in invalid:
        entry.pop("invalid_alert_pending", None)
        entry.pop("invalid_alert_at", None)
    try:
        save_state(state, checkpoint=True)
    except (OSError, RuntimeError, ValueError, TypeError):
        log.exception(tr('Telegram прийняв сповіщення, але не вдалося зберегти підтвердження.'))
    return saved


def has_queue_requests() -> bool:
    pattern = "file_*.json" if "--local-files" in sys.argv else "*.json"
    return any(re.fullmatch(vod_stream.JOB_ID, path.stem) and path.is_file()
               for path in REQUEST_DIR.glob(pattern))


def main(*, scheduled: bool = False, configuration_error: str | None = None) -> int:
    global active_run_id
    for key in ('TWITCH_CLIENT_SECRET', 'TG_API_HASH', 'TG_PHONE'):
        os.environ.pop(key, None)
    if "--login" in sys.argv:
        setup_logging()
        if not (TG_API_ID and TG_API_HASH):
            log.error(tr('Для входу потрібні змінні TG_API_ID і TG_API_HASH.'))
            return 2
        return asyncio.run(telegram_login())

    required = {"TWITCH_CLIENT_ID": CLIENT_ID, "TWITCH_CLIENT_SECRET": CLIENT_SECRET} if scheduled else {}
    if ARCHIVE_MODE != "disk":
        required.update(TG_API_ID=TG_API_ID, TG_API_HASH=TG_API_HASH, TG_CHANNEL=TG_CHANNEL)
    missing = [name for name, value in required.items() if not value]
    if scheduled and not STREAMER_LOGIN:
        missing.append("STREAMER_LOGIN")
    if missing and not configuration_error:
        configuration_error = tr('Не виставлено змінні середовища: {0}').format(', '.join(missing))

    queued = "--queued" in sys.argv
    stop = REQUEST_DIR / "queue.stopped"
    resume = not scheduled and "--resume-queue" in sys.argv
    lock = acquire_lock()
    while lock is None:
        if stop.exists() and not resume:
            return 0
        if not queued:
            setup_logging()
            log.info(tr('Архіватор уже працює. Додатковий запуск пропущено.'))
            return 4
        # The GUI may have closed, or another worker may have won the lock
        # between the GUI check and startup. Never process the same request twice.
        if not has_queue_requests():
            return 0
        time.sleep(1)
        lock = acquire_lock()

    with lock:
        if stop.exists() and not resume:
            # Scheduled checks and waiting workers must leave queued requests intact.
            return 0
        if resume and not stop.exists():
            # Another instance already resumed the queue.
            return 0
        if queued and not has_queue_requests():
            return 0
        setup_logging()
        log.info(tr('=== Запуск ==='))
        active_run_id = secrets.token_hex(16)
        failure_times = {}
        try:
            report_progress(tr('Підготовка до запуску'))
            try:
                if configuration_error:
                    log.error("%s", configuration_error)
                    code, detail = 2, configuration_error
                else:
                    code, detail = run_locked(scheduled=scheduled, failure_times=failure_times)
            except Exception:
                log.exception(tr('Архівацію перервано'))
                code, detail = 1, None
            report_progress(tr('Збереження результату'))
            if record_run_result(code, scheduled, detail, failed_at=failure_times.get(code)):
                try:
                    PROGRESS_FILE.unlink(missing_ok=True)
                except OSError:
                    log.debug(tr('Не вдалося очистити індикатор прогресу'), exc_info=True)
        finally:
            active_run_id = None
        return code


def run_locked(*, scheduled: bool = False, failure_times: dict[int, str] | None = None) -> tuple[int, str | None]:
    stop = REQUEST_DIR / "queue.stopped"
    resume = not scheduled and "--resume-queue" in sys.argv and stop.exists()
    if stop.exists() and not resume:
        return 0, tr('Чергу зупинено')
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if ARCHIVE_MODE in ("both", "disk") and ARCHIVE_DIR.is_relative_to(DOWNLOAD_DIR.resolve()):
        log.error(tr('Вибери папку архіву поза папкою тимчасових завантажень.'))
        return 2, None
    if ARCHIVE_MODE == "disk" and TEST_MAX_MINUTES:
        log.error(tr('Режим «Лише на диск» потребує повного VOD. Вимкни TEST_MAX_MINUTES.'))
        return 2, None
    state = load_state()
    resume_id = None
    if resume:
        resume_id = stop.read_text(encoding="utf-8").strip()
        entry = state["seen"].get(resume_id)
        if entry and entry.get("status") in ("paused", "failed", "queued", "skipped"):
            entry.update(status="queued", priority=True)
            save_state(state, checkpoint=True)
        stop.unlink()
        log.info(tr('Обробку черги продовжено.'))
    retry_pending_cleanup(state)
    clean_old_invalid_vods()
    local_only = "--local-files" in sys.argv
    discovery_enabled = not MANUAL_DISK_ONLY and not local_only and not resume and bool(CLIENT_ID and CLIENT_SECRET and STREAMER_LOGIN)
    if discovery_enabled and state["broadcaster"] != STREAMER_LOGIN:
        state.update(broadcaster=STREAMER_LOGIN, primed=False, last_check=None)
    was_primed = state.get("primed")

    discovered = temporary_discovery = False
    archives, active_stream_id = [], None
    if discovery_enabled:
        report_progress(tr('Перевірка Twitch'))
        try:
            twitch = Twitch(CLIENT_ID, CLIENT_SECRET)
            user_id = twitch.user_id(STREAMER_LOGIN)
            archives = twitch.archives(user_id)
            active_stream_id = twitch.active_stream_id(user_id)
            discovered = True
        except Exception as exc:
            log.error("Twitch API: %s", exc)
            temporary_discovery = is_temporary(exc)
            if failure_times is not None:
                failure_times[TEMPORARY_FAILURE if temporary_discovery else 3] = _alert_now()
            archives, active_stream_id = [], None

    active_vods = {str(video["id"]) for video in archives
                   if active_stream_id and str(video.get("stream_id")) == active_stream_id}
    track_default = _env("VOD_TRACK", "false") == "true"
    if active_vods and not track_default:
        archives = [video for video in archives if str(video["id"]) not in active_vods]
        log.info(tr('Стрім іде зараз, відкладаю поточні VOD: %s.'), ", ".join(sorted(active_vods)))

    if track_default:
        for video_id in active_vods:
            state["seen"].setdefault(video_id, {"status": "queued"})
    todo = []
    for video in merge_queue(state, archives, discovered, local_only=local_only):
        if MANUAL_DISK_ONLY and video.get("archive_mode")!="disk":continue
        if local_only and not video["id"].startswith("file_"):
            continue
        if not discovery_enabled and not video.get("priority") and not (resume and video.get("status") == "queued"):
            continue
        source_id = video["id"].split("_clip_", 1)[0]
        if source_id in active_vods:
            if not video.get("stream_options", {}).get("track", track_default):
                continue
            video["follow_live"] = True
        todo.append(video)
    if resume_id:
        todo.sort(key=lambda video: video["id"] != resume_id)
    if TEST_MAX_MINUTES:
        todo = todo[:1]  # у тесті обробляємо лише один VOD
    if not todo:
        if not discovery_enabled:
            return 0, tr('Додай посилання на VOD у вкладці «Історія VOD».')
        if discovered:
            log.info(tr('Нових VOD для обробки немає.'))
        if TG_NOTIFY_SELF and not discovered and ARCHIVE_MODE != "disk" and not scheduled:
            try:
                asyncio.run(process_all([], state, discovered))
            except Exception:
                log.warning(tr('Не вдалося повідомити про помилку перевірки Twitch.'), exc_info=True)
        if discovered:
            if active_stream_id and not active_vods:
                return 0, tr('Ефір триває. Twitch ще не повернув VOD цього ефіру.')
            if active_vods:
                return 0, tr('нових завершених VOD немає')
            return 0, tr('нових VOD немає') if was_primed else tr('немає VOD для обробки')
        return (TEMPORARY_FAILURE if temporary_discovery else 3), None

    log.info(tr('До обробки VOD: %d'), len(todo))
    try:
        for program in ("ffmpeg", "ffprobe"):
            if not shutil.which(program):
                log.error(tr('Не знайдено %s. Перевір папку bin поруч із програмою.'), program)
                return 2, None
        ok, failed, temporary_processing = asyncio.run(process_all(
            todo, state, discovered or not discovery_enabled,
            scheduled=scheduled, temporary_discovery=temporary_discovery, failure_times=failure_times))
    except Exception as exc:
        log.error(tr('Обробку черги перервано: %s'), exc)
        log.debug(tr('Деталі помилки'), exc_info=True)
        return (TEMPORARY_FAILURE if is_temporary(exc) else 5), None

    log.info(tr('=== Завершено: оброблено %d, помилок %d. ==='), ok, failed)
    if stop.exists():
        return 0, tr('Чергу зупинено')
    if temporary_processing or temporary_discovery:
        return TEMPORARY_FAILURE, None
    if failed or (discovery_enabled and not discovered):
        return (6 if failed else 3), None
    paused = sum(state["seen"].get(str(v["id"]), {}).get("status") == "paused" for v in todo)
    if paused:
        return 0, tr('оброблено {0}, зупинено користувачем {1}').format(ok, paused)
    return 0, tr('оброблено VOD: {0}').format(ok) if ok else tr('немає доступних VOD для обробки')


if __name__ == "__main__":
    sys.exit(main())
