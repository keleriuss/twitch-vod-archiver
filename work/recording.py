"""Recording metadata and the GUI/worker request handoff."""
from contextlib import contextmanager
import errno
import math
import os
from pathlib import Path
import re
import time

from ui_language import tr


@contextmanager
def request_guard(directory, *, wait=False):
    # Never hold this lock during a download, network call or confirmation dialog.
    directory.mkdir(exist_ok=True)
    with (directory / 'queue.lock').open('a+b') as lock:
        lock.seek(0)
        deadline = time.monotonic() + (3 if wait else 0.15)
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise OSError(tr('Черга оновлюється. Спробуйте ще раз.')) from exc
                time.sleep(0.01)
        yield


def request_conflict(entry, options, directory):
    if not options or options.get('resume_paused') or 'source_file' in options:
        return None
    mode = options.get('archive_mode')
    sent = entry.get('status') == 'ok' or entry.get('telegram_done')
    original = entry.get('original_path')
    if sent and mode == 'telegram':
        return tr('Цей запис уже надіслано в Telegram.')
    disk_copy = mode in ('disk', 'both') and (sent or (mode == 'disk' and entry.get('status') == 'local'))
    if disk_copy:
        if original and Path(original).is_file():
            return tr('Оригінал цього запису вже є на диску.')
    elif entry.get('pending_album') or entry.get('parts_done') or entry.get('prepared_uploads'):
        return tr('Надсилання вже почалося. Продовжте завдання з попередніми параметрами.')
    previous = entry.get('stream_options') or {}
    changed = any(k in options and options[k] != previous.get(k, False) for k in ('quality','track','unmute'))
    if changed and ((original and not disk_copy) or (directory / 'stream-checkpoint.json').exists()
                    or (previous and directory.is_dir() and any(directory.iterdir()))):
        return tr('Є збережені файли. Продовжте завдання з попередніми параметрами.')
    return None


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
