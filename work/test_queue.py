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

    def test_cancel_before_worker_import_and_resume_keeps_history(self):
        marker = core.REQUEST_DIR / 'queue.stopped'
        marker.write_text('987')
        options = {'archive_mode':'disk', 'quality':'720p', 'start':1, 'end':6}
        job = '123_clip_1_6'
        self.assertTrue(app.App._queue_vod(self.ui, job, options))
        self.assertEqual(core.remove_from_queue(job), 0)
        self.assertTrue(marker.exists())
        self.assertFalse((core.REQUEST_DIR / f'{job}.json').exists())
        sys.argv.append('--resume-queue')
        with patch.object(core,'process_vod') as process:
            self.assertEqual(core.main(), 0)
            process.assert_not_called()
        entry = core.load_state()['seen'][job]
        self.assertEqual(entry['status'], 'removed')
        self.assertEqual(entry['stream_options']['start'], 1)
        self.assertEqual(entry['archive_mode'], 'disk')

    def test_cancel_pending_copy_does_not_erase_telegram_receipt(self):
        entry = dict(status='ok', telegram_peer_id=-100123, parts_done=4)
        core.save_state({'seen':{'123':entry}})
        (core.REQUEST_DIR/'123.json').write_text('{"archive_mode":"disk"}')
        self.assertEqual(core.remove_from_queue('123'), 0)
        self.assertEqual(core.load_state()['seen']['123'], entry)

    def test_update_during_commit_never_runs_superseded_telegram_request(self):
        request = core.REQUEST_DIR/'123.json'
        request.write_text('{"archive_mode":"telegram"}')
        save = core.save_state
        def replace_during_save(state, **kwargs):
            save(state, **kwargs)
            newer = request.with_suffix('.tmp')
            newer.write_text('{"archive_mode":"disk"}')
            newer.replace(request)
        with patch.object(core, 'save_state', side_effect=replace_during_save):
            self.assertEqual(core.merge_queue({'seen':{}}, [], False), [])
        self.assertTrue(request.exists())
        [job] = core.merge_queue(core.load_state(), [], False)
        self.assertEqual(job['archive_mode'], 'disk')
        self.assertFalse(request.exists())
        core.STATE_FILE.write_text('{')
        self.assertEqual(core.load_state()['seen']['123']['archive_mode'], 'disk')

    def test_gui_does_not_confirm_a_concurrent_overwrite(self):
        request = core.REQUEST_DIR/'123.json'
        request.write_text('{"archive_mode":"disk"}')
        with core.request_guard(core.REQUEST_DIR):
            self.assertFalse(app.App._queue_vod(self.ui, '123', {'archive_mode':'telegram'}))
        self.ui._notice.assert_called_once()
        self.assertEqual(json.loads(request.read_text())['archive_mode'], 'disk')

    def test_new_stream_options_apply_before_capture_not_over_checkpoint(self):
        state = {'seen':{'123':{'status':'queued', 'stream_options':{'quality':'360p','track':False}}}}
        options = {'archive_mode':'disk','quality':'1080p60','track':True}
        (core.REQUEST_DIR/'123.json').write_text(json.dumps(options))
        [job] = core.merge_queue(state, [], False)
        self.assertEqual(job['stream_options'], {'quality':'1080p60','track':True})
        folder = core.DOWNLOAD_DIR/'123'
        folder.mkdir(parents=True)
        (folder/'stream-checkpoint.json').touch()
        self.ui._collect.return_value['DOWNLOAD_DIR'] = str(core.DOWNLOAD_DIR)
        self.assertFalse(app.App._queue_vod(self.ui,'123',{**options,'quality':'360p'}))
        self.assertFalse((core.REQUEST_DIR/'123.json').exists())

    def test_save_sent_vod_to_disk_never_republishes(self):
        src = core.DOWNLOAD_DIR/'123'/'vod.mp4'
        src.parent.mkdir(parents=True)
        src.write_bytes(b'complete')
        entry = dict(status='ok', telegram_peer_id=-100123, parts_done=2, parts_total=2, archive_mode='telegram')
        core.save_state({'seen':{'123':entry}})
        self.assertTrue(app.App._queue_vod(self.ui,'123',{'archive_mode':'disk'}))
        with patch.object(core,'TelegramClient') as client, patch.object(core,'validate_vod_file',return_value=(10,640,360,25)):
            self.assertEqual(core.main(), 0)
            client.assert_not_called()
        saved = core.load_state()['seen']['123']
        self.assertEqual(Path(saved['original_path']).read_bytes(), b'complete')
        self.assertEqual((saved['status'], saved['archive_mode'], saved['telegram_peer_id']), ('ok','both',-100123))
        self.assertFalse(app.App._queue_vod(self.ui,'123',{'archive_mode':'both'}))
        self.assertFalse(app.App._queue_vod(self.ui,'123',{'archive_mode':'telegram'}))

    def test_missing_sent_original_retries_only_disk_even_after_restart(self):
        entry = dict(status='ok', archive_mode='telegram', parts_done=2, parts_total=2,
                     telegram_peer_id=-100345, original_path=str(core.ARCHIVE_DIR/'missing.mp4'))
        core.save_state({'seen':{'345':entry}})
        self.assertTrue(app.App._queue_vod(self.ui,'345',{'archive_mode':'both','quality':'720p'}))
        def capture(client, url, partial, checkpoint, options, **kwargs):
            self.assertEqual(options['quality'], '720p')
            partial.write_bytes(b'new capture')
            checkpoint.write_text('{}')
            return {'from':0, 'to':12, 'format':'720p', 'muted':0}
        with patch.object(core, 'TelegramClient') as tg, patch.object(core.vod_stream, 'open_twitch'), \
                patch.object(core, 'validate_vod_file', return_value=(12,640,360,25)):
            with patch.object(core.vod_stream, 'record', side_effect=RuntimeError('offline')):
                self.assertNotEqual(core.main(), 0)
            failed = core.load_state()['seen']['345']
            self.assertEqual((failed['archive_mode'], failed['telegram_done']), ('disk',True))
            with patch.object(core.vod_stream, 'record', side_effect=capture):
                self.assertEqual(core.main(), 0)
            saved = core.load_state()['seen']['345']
            self.assertEqual(Path(saved['original_path']).read_bytes(), b'new capture')
            self.assertEqual(saved['telegram_peer_id'], -100345)
            self.assertEqual(saved['parts_done'], 2)
            self.assertEqual(saved['status'], 'ok')
            tg.assert_not_called()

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
