import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import app
import tk_ui


class LibraryChecks(unittest.TestCase):
    def setUp(self):
        try:
            root = tk_ui.tk.Tk()
        except tk_ui.tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        config = {"language": "uk", "theme": "light", "ARCHIVE_DIR": str(self.folder)}
        self.enterContext(patch("ui_language.language", "uk"))
        self.enterContext(patch.object(tk_ui.tk, "Tk", return_value=root))
        self.enterContext(patch.multiple(app, STATE=self.folder / "state.json", REQUESTS=self.folder / "requests",
                                         read_config=Mock(return_value=config), save_config=Mock()))
        self.enterContext(patch.multiple(tk_ui.TkApp, _refresh=Mock(), _check_schedule=Mock(),
                                         _refresh_log=Mock(), _refresh_disk=Mock()))
        self.ui = tk_ui.TkApp()
        self.ui.pending_requests = ()
        self.ui.state_snapshot = {"seen": {}}
        self.seen = self.ui.state_snapshot["seen"]
        self.addCleanup(self.cancel_timers)

    def cancel_timers(self):
        root = self.ui.root
        for timer in root.tk.call("after", "info"):
            root.after_cancel(timer)

    def test_guides_allow_editing_and_reuse_the_same_window(self):
        ui = self.ui
        ui._apply_theme()
        ui._show_page(2)
        for service, field in (("Twitch", "TWITCH_CLIENT_ID"), ("Telegram", "TG_API_ID")):
            ui.settings_section(service)
            ui._show_help(service)
            guide = ui.help_windows["guide"]
            ui.root.update_idletasks()
            self.assertIsNone(ui.root.grab_current())
            self.assertIn(app.connection_help.guide(service)[0], guide.body.get("1.0", "end"))
            ui.vars[field].set("123456")
            ui._show_help(service)
            self.assertIs(ui.help_windows["guide"], guide)
            self.assertEqual(ui.vars[field].get(), "123456")
            ui._show_help(field)
            detail = ui.help_windows["field"]
            self.assertIsNone(ui.root.grab_current())
            self.assertEqual(detail.body.get("1.0", "end-1c"), app.connection_help.hint(field))
            detail.destroy()
            self.assertEqual(ui.help_windows, {"guide": guide})
        guide.destroy()
        self.assertFalse(ui.help_windows)

    def test_guide_has_one_site_button_and_fits_wrapped_text(self):
        ui = self.ui
        ui._apply_theme()
        ui.root.deiconify()
        ui.root.update()
        widths = set()
        for service in ("Twitch", "Telegram", "Twitch", "Telegram"):
            ui._show_help(service)
            ui.root.update()
            guide = ui.help_windows["guide"]
            self.assertEqual(guide.footer.winfo_children(), [guide.link])
            widths.add(guide.winfo_width())
            if guide.body.yview() == (0., 1.):
                _, y, _, height, _ = guide.body.dlineinfo("end-1c")
                gap = guide.link.winfo_rooty() - guide.body.winfo_rooty() - y - height
                self.assertEqual(gap, 12)
        self.assertEqual(len(widths), 1)
        guide.destroy()

    def test_open_guide_tracks_theme_and_language(self):
        ui = self.ui
        ui._apply_theme()
        ui._show_help("Telegram")
        guide = ui.help_windows["guide"]
        ui.theme_mode.set("dark")
        ui._apply_theme()
        self.assertEqual(guide.body.cget("background"), tk_ui.PALETTES["dark"]["surface"])
        ui._choose_language("en")
        self.assertIn("Telegram API keys", guide.title())
        self.assertIn(app.connection_help.guide("Telegram")[0], guide.body.get("1.0", "end"))
        with patch.object(app.webbrowser, "open", return_value=True) as site:
            guide.link.invoke()
            site.assert_called_once_with("https://my.telegram.org/apps")
        self.assertIsNone(ui.root.grab_current())
        guide.destroy()

    def wait_for_check(self):
        deadline = time.monotonic() + 3
        while self.ui._library_checking:
            self.assertLess(time.monotonic(), deadline, "library check did not finish")
            self.ui.root.update()
            time.sleep(0.005)

    def assert_disk(self, text, can_open=False):
        self.assertEqual(self.ui.entry_facts[2]["text"], text)
        self.assertEqual(bool(self.ui.entry_actions[0].winfo_manager()), can_open)

    def test_thousand_originals_check_only_selection_and_revalidate_on_open(self):
        for i in range(1000):
            self.seen[str(i)] = {"status": "ok", "original_path": str(self.folder / f"{i}.mp4")}
        original = self.folder / "0.mp4"
        original.touch()
        with patch.object(app, "archive_video_path", wraps=app.archive_video_path) as check:
            self.ui._render_library()
            self.assertEqual(len(self.ui.table.rows), 1000)
            self.wait_for_check()
            self.assert_disk("Збережено", True)
            self.ui._render_library()
            self.assert_disk("Збережено", True)
            check.assert_called_once_with(str(original), str(self.folder))

            original.unlink()
            with patch.object(self.ui, "_read_state", return_value=self.ui.state_snapshot), \
                    patch.object(self.ui, "_notice") as notice, \
                    patch.object(app.os, "startfile", create=True) as start, patch.object(app.subprocess, "run") as run:
                self.ui._open_original()
                notice.assert_called_once()
                start.assert_not_called()
                run.assert_not_called()
            self.assertEqual(check.call_count, 2)

    def test_slow_check_skips_intermediate_selections_and_obeys_filter(self):
        for i in range(20):
            self.seen[str(i)] = {"original_path": f"{i}.mp4"}
        self.seen["7_clip_1_3"] = {"original_path": "clip.mp4"}
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        calls = []

        def check(path, folder):
            calls.append((path, threading.current_thread()))
            started.set()
            if path == "0.mp4" and release.wait(3):
                return self.folder / path
            return None

        with patch.object(app, "archive_video_path", check):
            self.ui._render_library()
            self.assertTrue(started.wait(2))
            self.assertIsNot(calls[0][1], threading.current_thread())
            for i in range(1, 20):
                self.ui.table.select(i)
            self.ui._filter_library("Уривки")
            self.assert_disk("—")
            release.set()
            self.wait_for_check()
            self.assertEqual(self.ui.table.selection(), ("7_clip_1_3",))
            self.assert_disk("Недоступний")
            self.assertEqual([path for path, _ in calls], ["0.mp4", "clip.mp4"])
            self.assertIs(calls[0][1], calls[1][1])

    def test_failed_check_recovers_after_folder_change_and_cache_expiry(self):
        self.seen["1"] = {"status": "failed", "original_path": "1.mp4"}
        other = str(self.folder / "other")
        with patch.object(app, "archive_video_path", side_effect=[OSError(), Path("1.mp4"), None]) as check, \
                patch.object(app, "time") as clock:
            clock.monotonic.return_value = 100
            self.ui._render_library()
            self.wait_for_check()
            self.assert_disk("Недоступний")
            self.ui.vars["ARCHIVE_DIR"].set(other)
            self.ui._render_library()
            self.wait_for_check()
            check.assert_called_with("1.mp4", other)
            self.assert_disk("Збережено", True)
            actions = self.ui.entry_actions
            self.assertEqual(actions[0].master.pack_slaves(), actions[:3])
            clock.monotonic.return_value += 10
            self.ui._show_entry()
            self.wait_for_check()
            self.assert_disk("Недоступний")
            self.assertEqual(check.call_count, 3)

    def test_new_history_during_language_rebuild_discards_old_result(self):
        self.seen["1"] = {"status": "ok", "original_path": "1.mp4"}
        with patch.object(self.ui, "_read_state", return_value=self.ui.state_snapshot), \
                patch.object(app, "archive_video_path", side_effect=[Path("1.mp4"), None]) as check:
            self.ui._render_library()
            self.ui._choose_language("en")
            self.ui.theme_mode.set("dark")
            self.ui._apply_theme()
            self.ui._show_page(0)
            self.wait_for_check()
            self.assert_disk("Unavailable")
            self.assertEqual(check.call_count, 2)

    def test_empty_filter_and_missing_or_malformed_paths(self):
        self.seen.update({"1": {"status": "ok"}, "2": {"original_path": ["bad"]}})
        with patch.object(app, "archive_video_path") as check:
            self.ui._render_library()
            self.assert_disk("—")
            self.ui.table.select(1)
            self.assert_disk("Недоступний")
            self.ui._filter_library("Уривки")
            self.assertEqual(self.ui.table.selection(), ())
            self.assert_disk("—")
            check.assert_not_called()
