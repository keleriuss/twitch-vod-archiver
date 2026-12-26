"""Checks for the Windows controller without an installed GUI toolkit."""
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import app
import desktop_bridge
import windows_ui


class WindowsEventChecks(unittest.TestCase):
    def test_log_tail_append_rollover_truncate_rotate_and_delete(self):
        ui = SimpleNamespace(log_file_id=None, log_text='')
        with tempfile.TemporaryDirectory() as folder, patch.object(app, 'LOG', Path(folder)/'log'):
            def check():
                app.Controller._refresh_log(ui)
                raw = app.LOG.read_bytes() if app.LOG.exists() else b''
                expected = raw[-200000:].partition(b'\n')[2] if len(raw)>200000 else raw
                self.assertEqual(ui.log_text, expected.decode('utf-8', errors='replace'))
            app.LOG.write_bytes(('Запис\n' * 19000).encode())
            check()
            for suffix in (b'a',b'\n',b'test\n'*2000,b'partial \xd0',b'\x90\n'):
                with app.LOG.open('ab') as f:
                    f.write(suffix)
                check()
            app.LOG.write_bytes(b'short\n')
            check()
            app.LOG.write_bytes(b'replaced in place\n')
            check()
            app.LOG.rename(app.LOG.with_suffix('.old'))
            app.LOG.write_bytes(b'new file\n')
            check()
            app.LOG.unlink()
            check()

    def test_update_waits_for_initial_webview_state(self):
        b = desktop_bridge.Desktop.__new__(desktop_bridge.Desktop)
        b.u = b.a = Mock()
        b.initialized = threading.Event()
        b.settings = Mock()
        b.watch_now = Mock(side_effect=lambda: self.assertFalse(b.initialized.is_set()))
        loop = windows_ui.EventLoop()
        loop.after(0, b.dispatch, "ready", {})
        loop.after(1000, loop.destroy)
        loop.mainloop(until=b.initialized)
        self.assertTrue(b.initialized.is_set())
        self.assertFalse(loop.stopped)
        b.settings.assert_called_once()
        b.watch_now.assert_called_once()
        loop.destroy()

    def test_worker_completion_and_cancelled_timer(self):
        loop = windows_ui.EventLoop()
        calls = []
        loop.after_cancel(loop.after(0, calls.append, "stale"))
        loop.after(1000, loop.destroy)
        def worker():
            loop.after(0, calls.append, "fresh")
            loop.after(0, loop.destroy)
        thread = threading.Thread(target=worker)
        thread.start()
        loop.mainloop()
        thread.join()
        self.assertEqual(calls, ["fresh"])

    def test_question_waits_for_matching_answer_and_exits_on_disconnect(self):
        for disconnect in (False, True):
            with self.subTest(disconnect=disconnect):
                b = desktop_bridge.Desktop.__new__(desktop_bridge.Desktop)
                b.u = Mock(root=windows_ui.EventLoop())
                b.ready, b.responses, b.serial, b.events = True, {}, 0, queue.Queue()
                b.send = Mock()
                b.events.put({"cmd": "answer", "id": "0", "value": "wrong"})
                b.events.put({"cmd": "exit"} if disconnect else {"cmd": "answer", "id": "1", "value": "right"})
                b.u.root.after(0, b.pump)
                b.u.root.after(1000, b.u.root.destroy)
                self.assertEqual(b.prompt("Title", "Test"), None if disconnect else "right")
                self.assertFalse(b.responses)
                self.assertEqual(b.u.root.stopped, disconnect)
                b.u.root.destroy()

    def test_picker_cancellation_and_unrequested_path(self):
        b = desktop_bridge.Desktop.__new__(desktop_bridge.Desktop)
        b.u, b.a, b.picking, b.chosen, b.send = Mock(), app, None, None, Mock()
        b.dispatch("picked", {"path": "unexpected.mp4"})
        b.picking = "video"
        b.dispatch("picked", {"path": ""})
        self.assertIsNone(b.chosen)
        self.assertIsNone(b.picking)
        b.send.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows controller")
class WindowsControllerChecks(unittest.TestCase):
    def test_startup_with_tk_and_pillow_unavailable(self):
        code = """
import sys
for name in ('tkinter', '_tkinter', 'PIL', 'tk_ui', 'library_ui', 'studio_ui', 'transport_ui'):
    sys.modules[name] = None
import app, desktop_bridge
from unittest.mock import patch
with patch.object(app, 'read_config', return_value={}), patch.object(app.App, '_refresh'):
    u = app.App()
    assert u._collect()['ARCHIVE_MODE'] == app.DEFAULTS['ARCHIVE_MODE']
    u.root.destroy()
"""
        subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).parent, check=True, timeout=15)

    def test_schedule_updates_and_drafts_survive_language_changes(self):
        with patch.object(app, "read_config", return_value={"language": "uk"}), \
             patch.object(app, "save_config"), patch.object(app.App, "_check_schedule"), \
             patch.object(app.App, "_refresh"), patch.object(app.App, "_refresh_history"):
            u = app.App()
            self.addCleanup(u.root.destroy)
            self.addCleanup(app.select_language, "uk")
            u.vars["daily_time"].set("11:45")
            u._choose_language("en")
            self.assertEqual(u._collect()["daily_time"], "11:45")
            u._show_schedule_info(dict(Enabled=True, Next="2026-12-19 11:45", Last="2026-12-18 11:45",
                                       Network=True, CatchUp=True, Result=0))
            self.assertIn("11:45", u.schedule_values["next"])
            self.assertEqual(u.schedule_values["result"], "0")
            u._show_schedule_info({}, "scheduler error")
            self.assertIsNone(u.schedule_enabled)
            self.assertEqual(u.schedule_values["next"], "—")
            self.assertEqual(u.schedule_error, "scheduler error")

    def test_unreadable_configuration_never_starts_controller(self):
        with patch.object(app, "read_config", side_effect=OSError("config.json")), \
             patch.object(windows_ui, "native_error") as error, \
             patch.object(windows_ui, "EventLoop") as loop, self.assertRaises(SystemExit):
            app.App()
        error.assert_called_once()
        loop.assert_not_called()
