"""Regression checks for the archive controller and the Windows view bridge."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import about
import app
import archiver_core as core
import updater
from desktop_bridge import Desktop, can_install


class DesktopRegressionTests(unittest.TestCase):
    def test_project_links_are_fixed_and_independent_of_upload_destination(self):
        bridge = Desktop.__new__(Desktop)
        bridge.u, bridge.a = Mock(), app
        bridge.u.data = {"TG_CHANNEL": "@private_fixture"}
        for key, suffix in (("project_chat", "?direct"), ("project_channel", "")):
            bridge.u.reset_mock()
            bridge.dispatch("about", {"key": key, "url": "https://example.invalid"})
            bridge.u._about_link.assert_called_once_with("https://t.me/TwitchVODArchiver" + suffix)
            self.assertEqual(bridge.u.data["TG_CHANNEL"], "@private_fixture")

    def test_legacy_import_command_has_no_effect(self):
        bridge = Desktop.__new__(Desktop)
        bridge.u, bridge.a = Mock(), app
        bridge.dispatch("import", {})
        self.assertEqual(bridge.u.mock_calls, [])

    def test_dialog_becomes_available_after_every_submission_attempt(self):
        for cmd in ("submit", "local"):
            for error in (None, ValueError("invalid recording")):
                with self.subTest(cmd=cmd, error=error):
                    bridge = Desktop.__new__(Desktop)
                    bridge.u, bridge.events, bridge.ready, bridge.responses = Mock(), Mock(), True, {}
                    bridge.events.get_nowait.return_value = {"cmd": cmd}
                    bridge.dispatch = Mock(side_effect=error)
                    bridge.send = Mock()
                    bridge.pump()
                    self.assertEqual(bridge.send.call_args.args[0], {"submissionFinished": True})
                    if error:
                        self.assertEqual(bridge.send.call_args_list[0].args[0], {"error": str(error)})

    def test_recording_dialog_ranges_match_both_sources(self):
        for start, end, expected in (("", "00:02:00", (0, 120)), ("01:02:03", "", (3723, None)),
                                     ("00:01:10", "00:02:35", (70, 155))):
            self.assertEqual(Desktop.times({"clip": True, "from": start, "to": end}), expected)
        for start, end in [("00:02:00", "00:01:00"), ("00:99:00", ""), ("", "")]:
            with self.assertRaises(ValueError):
                Desktop.times({"clip": True, "from": start, "to": end})
        self.assertEqual(Desktop.times({"clip": False, "from": "bad", "to": "bad"}), (0, None))

    def test_invalid_edits_are_atomic(self):
        ui = Mock(data={"ALBUM_SIZE": "8"}, vars={"daily_time": Mock()})
        bridge = Desktop.__new__(Desktop)
        bridge.u = ui
        for changes in ({"ARCHIVE_MODE": ""}, {"ARCHIVE_MODE": "invalid"},
                        *({"ALBUM_SIZE": n} for n in ("", "0", "1.2", "11", "10.0"))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                bridge.apply({"daily_time": "09:10", **changes})
        ui.vars["daily_time"].set.assert_not_called()
        ui.save_original.set.assert_not_called()
        self.assertEqual(ui.data["ALBUM_SIZE"], "8")
        for size in ("1", "10"):
            bridge.apply({"ALBUM_SIZE": size, "ARCHIVE_MODE": "both"})
            self.assertEqual(ui.data["ALBUM_SIZE"], size)
            ui.send_telegram.set.assert_called_with(True)
            ui.save_original.set.assert_called_with(True)

    def test_install_requires_complete_release(self):
        digest = "sha256:" + "a" * 64
        for url, checksum, size in [(None, digest, 1), ("url", None, 1), ("url", "bad", 1),
                                    ("url", digest, 0), ("url", digest, updater.MAX_DOWNLOAD + 1)]:
            self.assertFalse(can_install(about.Release("1.2.0", "", url, checksum, size)))
        self.assertTrue(can_install(about.Release("1.2.0", "", "url", digest, 1)))

    def test_retry_saved_record_uses_original_and_overrides_disk_request(self):
        for mode in ("both", "telegram"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                original = root / "saved.mp4"
                original.write_bytes(b"sample")
                entry = dict(status="local", archive_mode="disk", original_path=str(original),
                             title="Fixture", duration="1m", archive_size=6)
                state = {"seen": {"123": entry}}
                ui = Mock(waiting_jobs=set())
                ui.table.selection.return_value = ("123",)
                ui._read_state.return_value = state
                ui._collect.return_value = {"ARCHIVE_MODE": mode}
                ui._queue_vod = app.App._queue_vod.__get__(ui)
                ui._start_pending.side_effect = ui.waiting_jobs.clear
                destination = AsyncMock(return_value=("client", "entity"))
                requests = root / "requests"
                with patch.object(app, "REQUESTS", requests), patch.multiple(
                    core, REQUEST_DIR=requests, STATE_FILE=root / "state.json",
                    DOWNLOAD_DIR=root / "downloads", ARCHIVE_MODE=mode,
                ), patch.object(core, "report_progress"), patch.object(
                    core, "validate_vod_file", return_value=(60, 160, 90, 25)
                ), patch.object(core, "download_vod", side_effect=AssertionError("redownload")), patch.object(
                    core, "split_with_early_upload", AsyncMock(return_value=[original])
                ) as split, patch.object(core, "upload_parts", AsyncMock()) as upload:
                    app.App._retry_vod(ui)
                    request = json.loads((requests / "123.json").read_text())
                    self.assertEqual(request, {"archive_mode": mode})
                    jobs = core.merge_queue(state, [], False)
                    self.assertEqual([v["id"] for v in jobs], ["123"])
                    self.assertEqual(entry["archive_mode"], mode)
                    asyncio.run(core.process_vod(destination, jobs[0], entry, state))
                    self.assertEqual(split.await_args.args[0], original)
                    upload.assert_awaited_once()
                    self.assertEqual(original.read_bytes(), b"sample")
