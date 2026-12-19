"""Exercise the GUI-to-worker handoff with isolated files, without network I/O."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import app
import archiver_core as core


class QueueChecks(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("ui_language.language", "uk"))
        self.enterContext(patch.dict(core.os.environ))
        self.enterContext(patch.object(sys, "argv", ["app", "--run-once"]))
        self.enterContext(patch.multiple(
            core, BASE_DIR=root, STATE_FILE=root/"state.json", LOCK_FILE=root/"archiver.lock",
            REQUEST_DIR=root/"requests", DOWNLOAD_DIR=root/"downloads", ARCHIVE_DIR=root/"archive",
            PROGRESS_FILE=root/"progress.json", LAST_RUN_FILE=root/"last-run.json",
            LOG_FILE=root/"archiver.log", ARCHIVE_MODE="telegram", TEST_MAX_MINUTES=0,
            CLIENT_ID=None, CLIENT_SECRET=None, TG_API_ID="123", TG_API_HASH="fixture",
            TG_CHANNEL="@fixture", TG_NOTIFY_SELF=False, DELETE_AFTER_UPLOAD=False,
            setup_logging=Mock(), clean_old_invalid_vods=Mock(), log=Mock()))
        self.enterContext(patch.object(core.shutil, "which", return_value="ffmpeg"))
        self.enterContext(patch.multiple(
            app, ROOT=root, REQUESTS=core.REQUEST_DIR, LOG=core.LOG_FILE, LOCK=core.LOCK_FILE,
            STATE=core.STATE_FILE, PROGRESS=core.PROGRESS_FILE, LAST_RUN=core.LAST_RUN_FILE))
        self.ui = ui = Mock(process=None, _installing=False, waiting_jobs=set(), launched_jobs=set(), state_snapshot={})
        ui._collect.return_value = ui.saved_settings = {"theme": "dark"}
        ui._read_state.side_effect = core.load_state
        for name in ("_start_pending", "_pending_jobs", "_run", "_spawn_worker"):
            setattr(ui, name, getattr(app.App, name).__get__(ui))
        self.launch = self.enterContext(patch.object(app.subprocess, "Popen"))
        self.launch.return_value.poll.return_value = None
        core.REQUEST_DIR.mkdir()

    def handoff(self, second, *, external=False, close=False, local_first=False):
        first = "file_" + "a"*32 if local_first else "123"
        source = {"source_file": "fixture.mp4", "size": 3, "mtime_ns": 7}
        if local_first:
            sys.argv.append("--local-files")
        (core.REQUEST_DIR/f"{first}.json").write_text(json.dumps(source if local_first else {}))
        events = []
        if not external:
            self.ui.process = Mock()
            self.ui.process.poll.return_value = None

        async def process(destination, video, entry, state, **kwargs):
            key = video["id"]
            events.append(("start", key))
            if key == first:
                self.assertTrue(app.App._queue_vod(self.ui, second, source if second.startswith("file_") else {}))
                self.ui._start_pending()
                self.launch.assert_not_called()
                if close:
                    app.App._close(self.ui)
                    self.ui.root.destroy.assert_called_once()
                    self.launch.assert_called_once()
            events.append(("done", key))

        with patch.object(core, "process_vod", process):
            self.assertEqual(core.main(), 0)
            self.assertEqual(events, [("start", first), ("done", first)])
            if not close:
                if not external:
                    self.ui.process.poll.return_value = self.ui.process.returncode = 0
                app.App._refresh(self.ui)
                self.ui._start_pending()
            self.launch.assert_called_once()
            cmd = self.launch.call_args.args[0]
            self.assertIn("--queued", cmd)
            self.assertEqual("--local-files" in cmd, second.startswith("file_"))
            sys.argv[:] = cmd
            self.assertEqual(core.main(), 0)
            self.assertEqual(core.main(), 0)  # A redundant wake-up must not replay either job.
        self.assertEqual(events, [("start", first), ("done", first), ("start", second), ("done", second)])
        self.assertEqual({k:v["status"] for k,v in core.load_state()["seen"].items()}, {first:"ok",second:"ok"})
        self.assertFalse(list(core.REQUEST_DIR.glob("*.json")))
        lines = app.LOG.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn(" INFO    Відео додано до черги. Очікує завершення поточного завдання.", lines[0])

    def test_twitch_to_twitch(self):
        self.handoff("456")

    def test_external_worker_to_clip(self):
        self.handoff("456_clip_5_10", external=True)

    def test_local_to_twitch(self):
        self.handoff("456", local_first=True)

    def test_close_during_update_does_not_launch_queue(self):
        self.ui._installing = True
        app.App._close(self.ui)
        self.ui.root.destroy.assert_not_called()
        self.launch.assert_not_called()
        self.ui._flash_status.assert_called_once()

    def test_twitch_to_local_after_window_close(self):
        self.handoff("file_" + "b"*32, close=True)

    def test_local_to_local(self):
        self.handoff("file_" + "b"*32, local_first=True)

    def test_stop_blocks_batch_pending_requests_and_schedule_until_explicit_resume(self):
        ui = self.ui
        marker = core.REQUEST_DIR / "queue.stopped"
        first, second = "file_" + "b"*32, "123"
        state = {"seen": {first: {"status": "queued", "priority": True, "created_at": "2026-01-01",
                                  "source_file": "fixture.mp4", "parts_done": 1},
                          second: {"status": "queued", "priority": True, "created_at": "2026-01-02"}}}
        core.save_state(state)
        processed = []

        async def process(destination, video, entry, state, **kwargs):
            processed.append(video["id"])
            if len(processed) == 1:
                ui.active_display = (core.active_run_id, first)
                app.App._pause_active(ui)
                self.assertEqual(marker.read_text(), first)
                core.check_pause()
                self.fail("pause ignored")
            if video["id"] == first:
                self.assertEqual(entry["parts_done"], 1)

        with patch.object(core, "process_vod", process), patch.object(core, "Twitch") as twitch:
            self.assertEqual(core.main(), 0)
            self.assertEqual(processed, [first])
            self.assertEqual(core.load_state()["seen"][first]["status"], "paused")
            self.assertEqual(core.load_state()["seen"][second]["status"], "queued")
            self.assertTrue(app.App._queue_vod(ui, "111", {}))
            pending = core.REQUEST_DIR/"111.json"
            self.assertTrue(pending.exists())
            app.App._close(ui)
            self.launch.assert_not_called()
            for args in (["--scheduled-attempt"], ["--run-once"], ["--run-once", "--queued"]):
                sys.argv[:] = ["app", *args]
                self.assertEqual(core.main(scheduled="--scheduled-attempt" in args), 0)
            twitch.assert_not_called()
            self.assertEqual(processed, [first])
            self.assertTrue(pending.exists())
            ui.waiting_jobs.clear()  # Restart with only on-disk state.
            ui.state_snapshot = core.load_state()
            app.App._refresh(ui)
            self.assertEqual(ui.paused_display, "queue")
            ui._resume_job = app.App._resume_job.__get__(ui)
            app.App._resume_displayed(ui)
            self.launch.assert_called_once()
            sys.argv[:] = self.launch.call_args.args[0]
            self.assertIn("--resume-queue", sys.argv)
            self.assertEqual(core.main(), 0)
            self.assertEqual(processed[:2], [first, first])
            self.assertCountEqual(processed[2:], [second, "111"])
            self.assertFalse(marker.exists())
            self.assertFalse(pending.exists())

    def test_paused_queue_preserves_removal_and_waiting_worker_does_not_bypass_it(self):
        marker = core.REQUEST_DIR / "queue.stopped"
        marker.write_text("123")
        core.save_state({"seen": {"123": {"status":"paused"}}})
        (core.REQUEST_DIR/"456.json").touch()
        sys.argv.append("--queued")
        with patch.object(core, "acquire_lock", return_value=None), patch.object(core.time, "sleep") as sleep:
            self.assertEqual(core.main(), 0)
            sleep.assert_not_called()
        self.assertEqual(core.remove_from_queue("123"), 0)
        self.assertTrue(marker.exists())
        sys.argv[:] = ["app", "--run-once", "--resume-queue"]
        with patch.object(core, "process_vod", return_value={}) as process:
            self.assertEqual(core.main(), 0)
            self.assertEqual([c.args[1]["id"] for c in process.await_args_list], ["456"])
            self.assertEqual(core.load_state()["seen"]["123"]["status"], "removed")

    def test_busy_run_without_new_job_does_not_claim_a_video_was_queued(self):
        with patch.object(core, "acquire_lock", return_value=None):
            self.assertEqual(core.main(scheduled=True), 4)
        core.log.warning.assert_not_called()
        core.log.info.assert_called_once_with("Архіватор уже працює. Додатковий запуск пропущено.")

    def test_race_if_another_worker_consumes_request_while_waiting(self):
        sys.argv.append("--queued")
        request = core.REQUEST_DIR/"456.json"
        request.touch()
        with patch.object(core, "acquire_lock", side_effect=[None, self.enterContext(core.acquire_lock())]), \
                patch.object(core.time, "sleep", side_effect=lambda _: request.unlink()), \
                patch.object(core, "run_locked") as run:
            self.assertEqual(core.main(), 0)
        run.assert_not_called()
        self.assertFalse(core.LAST_RUN_FILE.exists())
