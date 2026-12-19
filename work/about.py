"""Public links, prefilled feedback and release checks."""

from __future__ import annotations

import os
import platform
import re
import sys
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import requests


REPO = "https://github.com/keleriuss/twitch-vod-archiver"
LATEST = "https://api.github.com/repos/keleriuss/twitch-vod-archiver/releases/latest"
JAR = "https://send.monobank.ua/jar/AeGTwjxReX"
PROJECT_CHANNEL = "https://t.me/TwitchVODArchiver"
PROJECT_CHAT = PROJECT_CHANNEL + "?direct"


def guide_url(language):
    return REPO + "/blob/main/work/" + ("README.md" if language == "uk" else "GUIDE.en.md")


def feedback_url(kind, language, version, build):
    """The browser shows a draft. No config, logs, paths or device name."""
    ukrainian = language == "uk"
    if kind == "bug":
        title = "[Помилка] " if ukrainian else "[Bug] "
        fields = (("Що сталося?", "Як відтворити?", "Очікуваний результат", "Знімок екрана (за бажанням)")
                  if ukrainian else ("What happened?", "Steps to reproduce", "Expected result", "Screenshot (optional)"))
    elif kind == "idea":
        title = "[Пропозиція] " if ukrainian else "[Feature] "
        fields = (("Що пропонуєте?", "Яку проблему це вирішить?", "Як це має працювати?")
                  if ukrainian else ("What would you like to add?", "What problem would it solve?", "How should it work?"))
    else:
        raise ValueError(kind)
    warning = ("Звернення публічне. Приберіть ключі, дані входу й особисту інформацію зі знімків екрана."
               if ukrainian else "This issue is public. Remove keys, login details and personal information from screenshots.")
    system = f"{platform.system()} {platform.release()}" if sys.platform == "win32" else "Linux"
    info = (f"Версія {version} (збірка {build}) · {system}" if ukrainian
            else f"Version {version} (build {build}) · {system}")
    body = f"<!-- {warning} -->\n{info}\n\n" + "\n\n\n".join("### " + field for field in fields)
    return REPO + "/issues/new?" + urlencode({"title": title, "body": body + "\n\n"})


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    download: str | None
    digest: str | None = None
    size: int = 0

    @property
    def url(self):
        return f"{REPO}/releases/tag/v{self.version}"


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", value):
        raise ValueError("Invalid release version")
    return tuple(map(int, value.split(".")))


def parse_release(data, current):
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise ValueError("Not a stable release")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("Invalid release tag")
    version = tag[1:]
    if _version(version) <= _version(current):
        return None
    suffix = "Windows-x64.zip" if sys.platform == "win32" else "Linux-x86_64.tar.gz"
    filename = f"TwitchVODArchiver-{tag}-{suffix}"
    download = f"{REPO}/releases/download/{tag}/{filename}"
    # Only offer our exact platform archive on the expected repository.
    assets = data.get("assets")
    asset = None
    if (platform.machine().lower() in ("amd64", "x86_64") and sys.platform in ("win32", "linux")
            and isinstance(assets, list)):
        asset = next((item for item in assets if isinstance(item, dict)
                      and item.get("name") == filename and item.get("browser_download_url") == download
                      and item.get("state") == "uploaded"), None)
    body = data.get("body")
    digest = asset.get("digest") if asset else None
    size = asset.get("size") if asset else None
    if not isinstance(digest, str) or not re.fullmatch("sha256:[0-9a-f]{64}", digest):
        digest = None
    return Release(version, body[:100000] if isinstance(body, str) else "", download if asset else None,
                   digest, size if type(size) is int and size > 0 else 0)


def summary(notes, language):
    """Extract an excerpt in the UI language as plain text, never as executable links."""
    sections = re.split(r"(?im)^##\s+(Українська|English)[ \t]*\r?$", notes)
    if len(sections) > 1:
        localized = dict(zip(sections[1::2], sections[2::2]))
        notes = localized.get("Українська" if language == "uk" else "English", "")
    notes = re.sub(r"(?s)\x60\x60\x60.*?\x60\x60\x60", "", notes)
    notes = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", notes)
    lines = [line.strip(" -*•\t\r") for line in notes.splitlines()
             if not line.lstrip().startswith(("#", "|", "<"))]
    text = " ".join(line for line in lines if line).replace("**", "").replace("\x60", "")
    return text if len(text) <= 136 else text[:133].rsplit(" ", 1)[0] + "…"


def claim_startup_check(root):
    """Reserve one background attempt per portable installation per 24 hours."""
    # Lock only the timestamp, never the application data or the network request.
    # A failed attempt also counts. Manual checks do not use this file.
    try:
        marker = root / ".update-check"
        if marker.is_symlink():
            return False
        with marker.open("a+b") as stamp:
            info = os.fstat(stamp.fileno())
            if info.st_nlink != 1 or info.st_size > 64:
                return False
            stamp.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stamp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stamp, fcntl.LOCK_EX | fcntl.LOCK_NB)
            now = time.time()
            try:
                previous = float(stamp.read(64))
            except ValueError:
                previous = None
            if previous is not None and 0 <= now - previous < 86400:
                return False
            stamp.seek(0)
            stamp.truncate()
            stamp.write(str(now).encode("ascii"))
            stamp.flush()
            return True
    except OSError:
        # Unwritable media or another instance already checking. Stay silent.
        return False


def check_update(current):
    response = requests.get(LATEST, headers={"Accept": "application/vnd.github+json"},
                            timeout=(4, 8), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError("Release check unavailable")
    return parse_release(response.json(), current)
