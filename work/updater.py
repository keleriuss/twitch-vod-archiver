"""Transactional updates for the portable GitHub releases. No elevation required."""
from __future__ import annotations

import ctypes
import errno
import hashlib
import os
from pathlib import Path
import ntpath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from urllib.parse import urlsplit
import uuid
import zipfile

import requests

import about

NAME = "TwitchVODArchiver"
WINDOWS = os.name == "nt"
EXE = NAME + (".exe" if WINDOWS else "")
DIRS = {"_internal", "bin", "licenses", "fonts"}
DOCS = {"README.md", "GUIDE.en.md", "LICENSE", "START-HERE.txt"}
PRIVATE = ("config.json", "state.json", "state.json.bak", "tg.session", "tg.session-wal",
           "tg.session-journal", "upload-cursor.json")
MAX_DOWNLOAD = 512 * 1024**2
MAX_EXPANDED = 2 * 1024**3
PREFIX = ".vod-update-"


class UpdateError(Exception):
    pass


def portable(root):
    return bool(getattr(sys, "frozen", False) and (root / "_internal").is_dir()
                and Path(sys.executable).name == EXE)


def _plain(path):
    return not (path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def _session(root, exclusive):
    """A running GUI, scheduled wrapper or worker keeps its shared handle until exit."""
    path = root / ".archiver-running.lock"
    if WINDOWS and exclusive:
        import msvcrt
        from ctypes import wintypes
        create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
        create.restype = wintypes.HANDLE
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        h = create(str(path), 0xC0000000, 0, None, 4, 0x80, None)
        if h == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        return os.fdopen(msvcrt.open_osfhandle(h, os.O_RDWR), "r+b")
    handle = path.open("a+b")
    if not WINDOWS:
        import fcntl
        try:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(handle, mode | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise
    return handle


def session(root, *, exclusive=False, timeout=55):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return _session(root, exclusive)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN) or time.monotonic() >= deadline:
                raise
            time.sleep(.15)


def _download(release, destination, progress):
    if not release.digest or not re.fullmatch(r"sha256:[a-f0-9]{64}", release.digest):
        raise UpdateError("integrity")
    if not 0 < release.size <= MAX_DOWNLOAD or not release.download:
        raise UpdateError("integrity")
    if shutil.disk_usage(destination.parent).free < release.size + 128 * 1024**2:
        raise UpdateError("space")
    digest = hashlib.sha256()
    count = 0
    with requests.get(release.download, stream=True, timeout=(6, 30)) as response:
        response.raise_for_status()
        final = urlsplit(response.url)
        if final.scheme != "https" or final.hostname not in (
                "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"):
            raise UpdateError("integrity")
        with destination.open("xb") as output:
            for chunk in response.iter_content(256 * 1024):
                count += len(chunk)
                if count > release.size:
                    raise UpdateError("integrity")
                output.write(chunk)
                digest.update(chunk)
                progress(count * 100 // release.size)
    if count != release.size or "sha256:" + digest.hexdigest() != release.digest:
        raise UpdateError("integrity")


def _reserved(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    from pathlib import PureWindowsPath
    return PureWindowsPath(part).is_reserved()


def _member(name, destination, windows):
    # Treat both archive formats as untrusted even after digest verification.
    parts = name.rstrip("/").split("/")
    if parts == [NAME]:
        return destination
    if len(parts) < 2 or parts[0] != NAME or "\\" in name or ":" in name or "\0" in name:
        raise UpdateError("archive")
    if any(p in ("", ".", "..") or p.endswith((" ", ".")) or _reserved(p)
           for p in parts[1:]):
        raise UpdateError("archive")
    exe = NAME + (".exe" if windows else "")
    if parts[1] not in DIRS and not (len(parts) == 2 and parts[1] in DOCS | {exe}):
        raise UpdateError("archive")
    return destination.joinpath(*parts[1:])


def unpack(package, destination, windows=WINDOWS):
    destination.mkdir(mode=0o700)
    links = []
    used = set()
    size = 0
    with (zipfile.ZipFile(package) if windows else tarfile.open(package, "r:gz")) as archive:
        for entry in (archive.infolist() if windows else archive):
            name = entry.filename if windows else entry.name
            target = _member(name, destination, windows)
            if target in used or len(used) >= 20000:
                raise UpdateError("archive")
            used.add(target)
            directory = entry.is_dir() if windows else entry.isdir()
            if directory:
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not windows and entry.issym():
                links.append((target, entry.linkname))
                continue
            if (windows and stat.S_ISLNK(entry.external_attr >> 16)) or (not windows and not entry.isfile()):
                raise UpdateError("archive")
            size += entry.file_size if windows else entry.size
            if size > MAX_EXPANDED:
                raise UpdateError("archive")
            target.parent.mkdir(parents=True, exist_ok=True)
            stream = archive.open(entry) if windows else archive.extractfile(entry)
            with stream, target.open("xb") as output:
                shutil.copyfileobj(stream, output, 256 * 1024)
            if not windows:
                target.chmod(0o755 if entry.mode & 0o111 else 0o644)
    # Linux PyInstaller links to bundled libraries. Never write through a link.
    for path, link in links:
        src = (path.parent / link).resolve()
        runtime = destination / "_internal"
        if (os.path.isabs(link) or not path.is_relative_to(runtime)
                or not src.is_relative_to(runtime.resolve()) or not src.is_file()):
            raise UpdateError("archive")
        path.symlink_to(link)
    suffix = ".exe" if windows else ""
    for item in (NAME, "bin/ffmpeg", "bin/ffprobe"):
        program = destination / (item + suffix)
        if (not program.is_file() or not _plain(program) or not program.stat().st_size
                or (not windows and not program.stat().st_mode & 0o111)):
            raise UpdateError("archive")
    if (not (destination / "_internal").is_dir() or not (destination / "licenses").is_dir()
            or not all((destination / n).is_file() for n in ("README.md", "GUIDE.en.md", "LICENSE"))):
        raise UpdateError("archive")


def _workdir(root, token):
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise UpdateError("path")
    return root / (PREFIX + token)


def prepare(root, release, progress):
    work = _workdir(root, uuid.uuid4().hex)
    work.mkdir(mode=0o700)
    try:
        package = work / "archive"
        _download(release, package, progress)
        progress(None)
        unpack(package, work / "incoming")
        package.unlink()
        # Run the trusted current program outside the directories it must replace.
        runner = work / "runner"
        runner.mkdir()
        shutil.copy2(root / EXE, runner / EXE)
        shutil.copytree(root / "_internal", runner / "_internal", symlinks=True)
        return work
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def _launch(folder, *args):
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    if not WINDOWS:
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return subprocess.Popen([str(folder / EXE), *args], cwd=folder, env=env,
                            creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)


def start_helper(work, version):
    return _launch(work / "runner", "--apply-update", version)


def _backup_data(root, work):
    backup = work / "data-backup"
    backup.mkdir(mode=0o700)
    for name in PRIVATE:
        src = root / name
        if not src.exists():
            continue
        if not _plain(src) or not src.is_file():
            raise UpdateError("path")
        dst = backup / name
        if WINDOWS:
            import private_settings
            private_settings.restrict_session(dst, create=True)
        with src.open("rb") as reader, dst.open("wb") as writer:
            shutil.copyfileobj(reader, writer)


def _move(src, dst):
    if os.path.lexists(dst):
        raise UpdateError("conflict")
    # Give the Windows loader a moment to release the old DLLs after shutdown.
    for attempt in range(20):
        try:
            src.rename(dst)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(.15)


def replace_program(root, work, start):
    """Only application-owned names move. User files stay at the original paths."""
    incoming = work / "incoming"
    entries = {p.name for p in incoming.iterdir()}
    if EXE not in entries or not entries <= DIRS | DOCS | {EXE}:
        raise UpdateError("archive")
    for name in entries:
        for path in (root / name, incoming / name):
            if os.path.lexists(path) and (not _plain(path) or path.is_dir() != (name in DIRS)):
                raise UpdateError("path")
    previous = work / "previous"
    previous.mkdir()
    _backup_data(root, work)
    moved, installed = [], []
    ordered = sorted(entries - {EXE})
    try:
        for name in [EXE, *ordered]:
            if (root / name).exists():
                _move(root / name, previous / name)
                moved.append(name)
        for name in [*ordered, EXE]:
            _move(incoming / name, root / name)
            installed.append(name)
        start()
    except BaseException:
        for name in reversed(installed):
            _move(root / name, incoming / name)
        for name in reversed(moved):
            _move(previous / name, root / name)
        raise


def _wait_for(path, process, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            break
        if path.is_file():
            return
        time.sleep(.1)
    raise UpdateError("timeout")


def _start_updated(root, work, version):
    token = work.name[len(PREFIX):]
    process = _launch(root, "--updated", token)
    try:
        _wait_for(work / "started", process, 35)
        if (work / "started").read_text(encoding="ascii") != version:
            raise UpdateError("version")
    except BaseException:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        raise


def run_helper(runner, version):
    work = runner.parent
    root = work.parent
    token = work.name[len(PREFIX):]
    if (runner.name != "runner" or _workdir(root, token) != work or not _plain(work)
            or not (root / EXE).is_file() or not (work / "incoming").is_dir()):
        return 1
    (work / "ready").touch(exist_ok=False)
    try:
        _wait_for(work / "go", None, 30)
    except UpdateError:
        return 1
    try:
        with session(root, exclusive=True, timeout=10):
            replace_program(root, work, lambda: _start_updated(root, work, version))
    except Exception:
        # Never discard the prior installation if rollback itself was interrupted.
        if (work / "previous").exists() and any((work / "previous").iterdir()):
            return 2
        _launch(root, "--update-failed", token)
        return 1
    return 0


def confirm_start(root, token, version):
    work = _workdir(root, token)
    if not (work / "go").is_file():
        raise UpdateError("path")
    marker = work / "launching"
    marker.write_text(version, encoding="ascii")
    marker.rename(work / "started")


def cleanup(root, token):
    work = _workdir(root, token)
    if work.is_dir() and _plain(work) and (work / "go").is_file():
        shutil.rmtree(work, ignore_errors=True)
