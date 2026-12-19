"""Run under Xvfb against the actual Linux release archive, without network access."""
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import Mock, patch

import about
import updater


def verify(archive, root, version, rollback):
    label = b"original installation"
    (root / "README.md").write_bytes(label)
    files = {
        "config.json": json.dumps({"language": "en", "theme": "dark"}).encode(),
        "state.json": b'{"seen": {}}',
        "state.json.bak": b'{"seen": {}}',
        "requests/queue.stopped": b"paused",
        "requests/test.json": b"{}",
        "archive/test.mp4": b"original",
        "downloads/test.part": b"unfinished",
        "cookies.txt": b"test",
        "upload-cursor.json": b"{}",
        "tg.session": (root / "tg.session").read_bytes(),
    }
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(body)

    url = f"{about.REPO}/releases/download/v{version}/{archive.name}"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    release = about.Release(version, "", url, "sha256:" + digest, archive.stat().st_size)
    with archive.open("rb") as stream, patch("updater.requests.get") as get:
        response = get.return_value.__enter__.return_value
        response.url = url
        response.iter_content.side_effect = lambda size: iter(lambda: stream.read(size), b"")
        stage = updater.prepare(root, release, Mock())

    # Give only this test's helper and its restarted UI a private process group.
    launch = subprocess.Popen
    with patch("updater.subprocess.Popen", side_effect=lambda *a, **kw:
               launch(*a, **kw, start_new_session=True)):
        helper = updater.start_helper(stage, "0.0.0" if rollback else version)
    try:
        updater._wait_for(stage / "ready", helper, 20)
        (stage / "go").touch()
        assert helper.wait(timeout=70) == int(rollback), "Unexpected installer exit code"
        for _ in range(100):
            windows = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True)
            if not stage.exists() and "Twitch VOD Archiver · " in windows and version in windows:
                break
            time.sleep(0.2)
        else:
            raise AssertionError("Application did not restart or clean up its staged files")
        assert ((root / "README.md").read_bytes() == label) == rollback
        for name, body in files.items():
            assert (root / name).read_bytes() == body, name
        with updater.session(root, timeout=0):
            pass
        print("Rollback OK" if rollback else "Update OK", "· restart, session, library, queue, media")
    finally:
        try:
            os.killpg(helper.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        helper.wait(timeout=10)
        with updater.session(root, exclusive=True, timeout=10):
            pass


if __name__ == "__main__":
    archive = Path(sys.argv[1]).resolve()
    version = archive.name.split("-v", 1)[1].split("-", 1)[0]
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "Test installation"
        updater.unpack(archive, root)
        with sqlite3.connect(root / "tg.session") as db:
            db.execute("CREATE TABLE test(value TEXT)")
        for rollback in (False, True):
            verify(archive, root, version, rollback)
