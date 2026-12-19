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



def verify_startup_notice(folder):
    """Use the release sources in an isolated working directory under Xvfb."""
    import shutil

    folder.mkdir()
    for name in ("app.py", "tk_ui.py", "recording.py"):
        shutil.copyfile(Path(__file__).with_name(name), folder / name)
    sys.path.insert(0, str(folder))
    import app
    assert app.ROOT == folder
    offer = about.Release("99.0.0", "", "https://github.com/example", "sha256:" + "1"*64, 123)
    with patch.object(app.App, "_check_schedule"), patch.object(updater, "portable", return_value=True), \
            patch.object(about, "check_update", return_value=offer) as check, patch.object(updater, "prepare") as fetch:
        ui = app.App()
        try:
            ui._confirm = Mock(return_value=False)
            ui._notice = Mock()
            ui.root.update()
            assert not ui.update_notice.winfo_ismapped()
            ui._startup_update()
            until = time.monotonic() + 6
            while ui._update_pending and time.monotonic() < until:
                ui.root.update()
                time.sleep(0.03)
            assert not ui._update_pending and ui._startup_offer
            for lang in ("uk", "en"):
                if ui.language != lang:
                    ui._choose_language(lang)
                ui._show_page(0)
                for theme in ("light", "dark"):
                    ui.theme_mode.set(theme)
                    ui._apply_theme()
                    for size in ("1080x680", "720x540"):
                        ui.root.geometry(size)
                        ui.root.update()
                        assert ui.update_notice.winfo_ismapped() and ui.root.grab_current() is None
                        assert ui.install_button.winfo_ismapped() and ui.later_button.winfo_ismapped()
                        assert ui.install_button.label == ("Оновити" if lang == "uk" else "Update")
                        assert ui.later_button.label == ("Пізніше" if lang == "uk" else "Later")
                        assert ui.notice_text.winfo_reqwidth() <= ui.notice_text.winfo_width() + 1
            with patch.object(ui, "_update_busy", return_value=False):
                ui.install_button.invoke()
                assert ui._confirm.called and not fetch.called
            ui.later_button.invoke()
            ui._show_page(2)
            ui.settings_section(app.tr("Про програму"))
            ui.root.update()
            assert not ui.update_notice.winfo_ismapped() and ui.update_download.winfo_ismapped()
            ui._startup_update()
            check.assert_called_once()
            print("Startup notice OK · UK/EN, both themes, two sizes, cancel, later and manual update")
        finally:
            for timer in ui.root.tk.call("after", "info"):
                ui.root.after_cancel(timer)
            ui.root.destroy()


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
        verify_startup_notice(Path(tmp) / "notice")
