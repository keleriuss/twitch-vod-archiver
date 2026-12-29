import asyncio
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from xml.etree import ElementTree

from yt_dlp.extractor.twitch import TwitchVodIE

import app
import tk_ui
import archiver_core as core
import install_linux


class ArchiverChecks(unittest.TestCase):
    def setUp(self):
        # Assertions on Ukrainian UI text must also work on English desktops.
        for setting in (patch("ui_language.system_language", return_value="uk_UA"),
                        patch("ui_language.language", "uk")):
            setting.start()
            self.addCleanup(setting.stop)

    def test_public_version_and_internal_build_are_distinct(self):
        self.assertRegex(app.VERSION, r"^\d+\.\d+\.\d+$")
        self.assertIsInstance(app.BUILD, int)
        self.assertEqual(app.version_label(), f"Версія {app.VERSION} (збірка {app.BUILD})")
        with patch("ui_language.language", "en"):
            self.assertEqual(app.version_label(), f"Version {app.VERSION} (build {app.BUILD})")

    def test_changed_document_at_each_album_position_blocks_confirmation(self):
        ids = [51, 52, 53]
        pending = {"after_id": 2, "marker": "#test", "document_ids": ids, "random_ids": [7, 8, 9]}
        for changed in (None, 0, 1, 2):
            async def messages(*args, **kwargs):
                for index in (2, 1, 0):
                    yield SimpleNamespace(id=index+3, grouped_id=71, message="#test" if index==0 else "",
                                          document=SimpleNamespace(id=-1 if index==changed else ids[index]))
            with patch.object(core, "report_progress"), self.subTest(changed=changed):
                check = core.album_already_sent(SimpleNamespace(iter_messages=messages), "peer", dict(pending))
                if changed is None:
                    self.assertTrue(asyncio.run(check))
                else:
                    with self.assertRaisesRegex(RuntimeError, "звірити"):
                        asyncio.run(check)

    def test_invalid_request_is_isolated_without_losing_valid_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "111.json").write_text("{")
            (root / "222.json").write_text("[]")
            (root / "333.json").touch()
            state = {"seen": {}}
            with patch.multiple(core, REQUEST_DIR=root, STATE_FILE=root/"history"):
                self.assertEqual([job["id"] for job in core.merge_queue(state, [], False)], ["333"])
                self.assertEqual([job["id"] for job in core.merge_queue(state, [], False)], ["333"])
            self.assertEqual(sorted(f.name.split(".")[0] for f in root.glob("*.invalid")), ["111", "222"])

    def test_private_peer_is_rejected_before_upload(self):
        client = AsyncMock()
        client.is_user_authorized.return_value = True
        client.get_entity.return_value = core.types.User(id=111, first_name="Fixture")
        async def process(destination, *_, scheduled):
            await destination()
        with patch.multiple(core, ARCHIVE_MODE="telegram", TG_API_ID="123", TG_CHANNEL="@fixture",
                            TG_NOTIFY_SELF=False), patch.object(core, "report_progress"), \
                patch.object(core, "session_ready", return_value=True), patch.object(core, "TelegramClient", return_value=client), \
                patch.object(core, "process_vod", process):
            with self.assertRaisesRegex(RuntimeError, "каналом"):
                asyncio.run(core.process_all([{"id":"123"}], {"seen": {}}))
        client.get_input_entity.assert_not_awaited()
        client.upload_file.assert_not_awaited()

    def test_block_checkpoints_write_only_a_small_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / "vod.mp4"
            with file.open("wb") as f:
                f.truncate(core.TG_BLOCK * 33)
            record = {"id": 108}
            state = {"seen":{"123":{"prepared_uploads":{"1":record}}}}
            with patch.object(core,"STATE_FILE",root/"state.json"), \
                    patch.object(core,"save_state",wraps=core.save_state) as save:
                asyncio.run(core.upload_checkpointed(AsyncMock(return_value=True), file, record, lambda *_: None, state))
                save.assert_called_once()
                self.assertEqual(json.loads((root/"upload-cursor.json").read_text()), {"id":108,"next":33})
                persisted = core.load_state()
                client = AsyncMock()
                asyncio.run(core.upload_checkpointed(client, file, persisted["seen"]["123"]["prepared_uploads"]["1"],
                                                     lambda *_: None, persisted))
                client.assert_not_awaited()

    def test_telegram_waits_repeat_only_unconfirmed_block(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            file = root / "part_000.mp4"
            with file.open("wb") as out:
                out.truncate(24 * core.TG_BLOCK)
            record = {"id": 108, "next": 21, "cursor_enabled": True}
            requested = [3, 3, 7, 91, 3601, 3, 1]
            attempts = []
            sleeps = []

            async def client(req):
                attempts.append((req.file_id, req.file_part))
                if req.file_part == 22 and len(sleeps) < len(requested):
                    error = core.errors.FloodWaitError if len(sleeps) % 2 else core.errors.FloodPremiumWaitError
                    raise error(req, capture=requested[len(sleeps)])
                return True

            async def wait(seconds):
                self.assertEqual(json.loads((root / "upload-cursor.json").read_text()), {"id": 108, "next": 22})
                sleeps.append(seconds)

            with patch.object(core, "STATE_FILE", root / "state.json"), patch.object(core, "report_progress"), \
                    patch.object(core.asyncio, "sleep", wait):
                handle = asyncio.run(core.upload_checkpointed(client, file, record, Mock(), {}))
            self.assertEqual(sleeps, requested)
            self.assertEqual(attempts, [(108, 21)] + [(108, 22)] * 8 + [(108, 23)])
            self.assertEqual((handle.id, handle.parts, record["next"]), (108, 24, 24))

    def test_stop_during_first_block_wait_and_resume(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            file = root / "part.mp4"
            file.write_bytes(b"video")
            record = {"id": 44, "cursor_enabled": True}
            stopped = root / "queue.stopped"

            async def client(req):
                raise core.errors.FloodPremiumWaitError(req, capture=600)

            async def wait(seconds):
                self.assertEqual(seconds, 600)
                stopped.touch()
                await asyncio.Future()

            with patch.object(core, "STATE_FILE", root / "state.json"), patch.object(core, "REQUEST_DIR", root), \
                    patch.object(core, "active_job_id", "123"), patch.object(core, "report_progress"), \
                    patch.object(core.asyncio, "sleep", wait):
                with self.assertRaises(core.JobPaused):
                    asyncio.run(asyncio.wait_for(core.upload_checkpointed(client, file, record, Mock(), {}), 3))
                self.assertEqual(json.loads((root / "upload-cursor.json").read_text()), {"id": 44, "next": 0})
                self.assertEqual(file.read_bytes(), b"video")
                stopped.unlink()
                retry = AsyncMock(return_value=True)
                asyncio.run(core.upload_checkpointed(retry, file, record, Mock(), {}))
                retry.assert_awaited_once()
                self.assertEqual(retry.await_args.args[0].file_part, 0)

    def test_rate_limits_are_independent_of_network_retry_budget(self):
        limit = core.errors.FloodPremiumWaitError(None, capture=3)
        op = AsyncMock(side_effect=[limit] * 5 + [ConnectionError(), limit, ConnectionError(), limit, "ok"])
        with patch.object(core, "report_progress"), patch.object(core.asyncio, "sleep", new_callable=AsyncMock) as sleep:
            self.assertEqual(asyncio.run(core.retry_telegram(op, "test")), "ok")
            self.assertEqual([call.args[0] for call in sleep.await_args_list], [3] * 5 + [30, 3, 60, 3])
            op = AsyncMock(side_effect=ConnectionError())
            with self.assertRaises(ConnectionError):
                asyncio.run(core.retry_telegram(op, "test"))
            self.assertEqual(op.await_count, 3)

    def test_staging_resumes_after_crash_and_never_overrides_another_album(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            files = [root/f'part_{n:03d}.mp4' for n in range(10)]
            for file in files:
                file.write_bytes(bytes(core.TG_BLOCK + 1))
            entry = {}
            state = {'seen':{'123':entry, **{str(i):{'status':'ok'} for i in range(500, 1500)}}}
            registered, published = [], []
            class Client:
                async def get_peer_id(self,entity): return -10
                async def get_messages(self,*a,**kw): return []
                async def __call__(self,req):
                    if isinstance(req, core.functions.upload.SaveFilePartRequest): return True
                    if isinstance(req, core.functions.messages.UploadMediaRequest):
                        registered.append(req.media.file.id)
                        return SimpleNamespace(document=core.types.InputDocument(len(registered),10,b'ref'))
                    published.append(req)
            client = Client()
            def interrupt(file):
                if file == files[5]: raise SystemExit('simulated abrupt stop')
                return (30,160,90,25)
            with patch.multiple(core, STATE_FILE=root/'state.json', ALBUM_SIZE=10), patch.object(core,'report_progress'), \
                    patch.object(core, 'write_state_file', wraps=core.write_state_file) as write:
                with patch.object(core,'probe',side_effect=interrupt), self.assertRaises(SystemExit):
                    asyncio.run(core.upload_parts(client,'A',files,'caption',entry,state))
                self.assertFalse(published)
                self.assertEqual(len(registered),5)
                primary = core.read_state_file(core.STATE_FILE)
                self.assertNotIn('prepared_uploads', primary['seen']['123'])
                stage_file = root/'upload-staging.json'
                saved = json.loads(stage_file.read_text())
                self.assertLess(stage_file.stat().st_size,core.STATE_FILE.stat().st_size)
                for invalid in ('{',json.dumps({**saved,'stage':'obsolete'})):
                    stage_file.write_text(invalid)
                    self.assertNotIn('prepared_uploads',core.load_state()['seen']['123'])
                stage_file.write_text(json.dumps(saved))
                state = core.load_state()
                entry = state['seen']['123']
                self.assertIn('document',entry['prepared_uploads']['5'])
                with patch.object(core,'probe',return_value=(30,160,90,25)):
                    asyncio.run(core.upload_parts(client,'A',files,'caption',entry,state))
                self.assertEqual(len(registered),10)
                self.assertEqual(len(published),1)
                self.assertEqual(core.load_state()['seen']['123']['parts_done'],10)
                self.assertFalse(stage_file.exists())
                self.assertLessEqual(sum(call.args[0].name.startswith('state.json') for call in write.call_args_list),8)

    def test_local_decode_cache_checks_all_bytes_even_with_matching_stat(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(core,'read_media_to_end') as decode, \
                patch.object(core,'probe',return_value=(30,160,90,25)):
            src = Path(folder)/'local.mp4'
            src.write_bytes(b'original')
            stat = src.stat()
            entry = {}
            for _ in range(2):
                self.assertEqual(core.validate_local_source(src,30,entry)[0],30)
            decode.assert_called_once_with(src)
            src.write_bytes(b'modified')
            os.utime(src,ns=(stat.st_atime_ns,stat.st_mtime_ns))
            with self.assertRaises(core.InvalidArchiveVod):
                core.validate_local_source(src,30,entry)

    def test_early_transfer_waits_for_final_split_before_publishing_album(self):
        for recut in (False, True):
            with self.subTest(recut=recut), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                first, second, third = [root / f"part_{index:03}.mp4" for index in range(3)]
                transfer_started = threading.Event()
                transfer_cancelled = threading.Event()
                second_ready = threading.Event()
                second_transferred = threading.Event()
                blocks, registered, albums = [], [], []

                def split(_source, _folder, *, part_ready, before_retry):
                    first.write_bytes(b"obsolete" if recut else b"first")
                    part_ready(1, first)
                    self.assertTrue(transfer_started.wait(timeout=4))
                    self.assertEqual(albums, [])
                    if recut:
                        before_retry()
                        self.assertTrue(transfer_cancelled.is_set())
                        first.write_bytes(b"first")
                        part_ready(1, first)
                    second.write_bytes(b"second")
                    part_ready(2, second)
                    second_ready.set()
                    self.assertTrue(second_transferred.wait(timeout=4))
                    self.assertEqual(albums, [])
                    third.write_bytes(b"third")
                    part_ready(3, third)
                    return [first, second, third]

                async def request(message):
                    if isinstance(message, core.functions.upload.SaveFilePartRequest):
                        blocks.append(message.bytes)
                        transfer_started.set()
                        if message.bytes == b"obsolete":
                            try:
                                await asyncio.Future()
                            finally:
                                transfer_cancelled.set()
                        if message.bytes == b"first":
                            self.assertTrue(await asyncio.to_thread(second_ready.wait, 4))
                            self.assertFalse(second_transferred.is_set())
                        if message.bytes == b"second":
                            second_transferred.set()
                        return True
                    if isinstance(message, core.functions.messages.UploadMediaRequest):
                        handle = message.media.file
                        registered.append(handle)
                        return SimpleNamespace(document=core.types.InputDocument(
                            id=handle.id, access_hash=0, file_reference=b"reference"))
                    self.assertIsInstance(message, core.functions.messages.SendMultiMediaRequest)
                    albums.append(message)

                client = AsyncMock(side_effect=request)
                client.get_peer_id.return_value = -100123
                client.get_messages.return_value = []
                entry = {}
                state = {"seen": {"123": entry}}

                async def run():
                    parts = await core.split_with_early_upload(root / "vod.mp4", root, client, "channel", entry, state)
                    self.assertEqual(albums, [])
                    await core.upload_parts(client, "channel", parts, "caption", entry, state)

                with patch.multiple(core, STATE_FILE=root / "state.json", ALBUM_SIZE=10), \
                        patch.object(core, "split_for_telegram", side_effect=split), \
                        patch.object(core, "report_progress"), patch.object(core, "probe", return_value=(30, 640, 480, 30)), \
                        self.assertLogs(core.log, level="INFO") as journal:
                    asyncio.run(run())
                self.assertEqual(blocks, ([b"obsolete"] if recut else []) + [b"first", b"second", b"third"])
                self.assertEqual(len(registered), 3)
                self.assertEqual(len(albums), 1)
                self.assertEqual([part.media.id.id for part in albums[0].multi_media], [item.id for item in registered])
                client.upload_file.assert_not_awaited()
                self.assertEqual(entry["parts_done"], 3)
                self.assertEqual(sum("Передано в Telegram · частина" in line for line in journal.output), 3)
                self.assertTrue(all("%" not in line for line in journal.output))

    def test_interface_language_follows_windows_until_manually_selected(self):
        import ui_language
        with patch.object(ui_language, "language", "uk"):
            for tag, expected in (("uk-UA", "uk"), ("ru_RU", "uk"), ("de-DE", "en"), ("en-US", "en")):
                self.assertEqual(ui_language.select_language(None, tag), expected)
            self.assertEqual(ui_language.select_language("uk", "de-DE"), "uk")
            self.assertEqual(ui_language.tr("Налаштування"), "Налаштування")
            self.assertEqual(ui_language.select_language("en", "ru-RU"), "en")
            self.assertEqual(ui_language.tr("Налаштування"), "Settings")

    def test_big_file_resume_recovers_missing_server_blocks_before_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / "long.mp4"
            with file.open("wb") as stream:
                stream.truncate(25 * core.TG_BLOCK)
            record = {"source": [str(file.resolve()), file.stat().st_size, file.stat().st_mtime_ns],
                      "id": 12345, "next": 10}
            entry = {"prepared_uploads": {"peer": -99, "session": None, "1": record}}
            blocks, sends = [], []
            class Client:
                async def get_peer_id(self, entity):
                    return -99
                async def get_messages(self, entity, limit):
                    return []
                async def iter_messages(self, entity, **kwargs):
                    for msg in []:
                        yield msg
                async def __call__(self, req):
                    if isinstance(req, core.functions.upload.SaveBigFilePartRequest):
                        blocks.append((req.file_id, req.file_part, req.file_total_parts))
                        return True
                    if isinstance(req, core.functions.messages.UploadMediaRequest):
                        if len(blocks) == 15:
                            raise core.errors.FilePartMissingError(req, capture=3)
                        return SimpleNamespace(document=core.types.InputDocument(12345, 10, b"ref"))
                    sends.append(req)
            with patch.multiple(core, STATE_FILE=root/"state.json", PROGRESS_FILE=root/"progress.json"), \
                    patch.object(core, "probe", return_value=(30, 640, 360, 25)):
                asyncio.run(core.upload_parts(Client(), "channel", [file], "fixture", entry, {"seen":{"123":entry}}))
            self.assertEqual(blocks, [(12345, i, 25) for i in [*range(10, 25), *range(3, 25)]])
            self.assertEqual(len(sends), 1)
            self.assertIsInstance(sends[0], core.functions.messages.SendMediaRequest)
            self.assertEqual(entry["parts_done"], 1)

    def test_resume_at_40_percent_reuses_registered_album_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = [root / name for name in ("first.mp4", "second.mp4")]
            for file in files:
                file.write_bytes(bytes(5 * core.TG_BLOCK))
            entry = {"status": "queued"}
            state = {"seen": {"123": entry}}
            blocks, registered, sent = {}, [], []
            class Client:
                async def get_peer_id(self, entity):
                    return -42
                async def get_messages(self, entity, limit):
                    return []
                async def __call__(self, request):
                    if isinstance(request, core.functions.upload.SaveFilePartRequest):
                        numbers = blocks.setdefault(request.file_id, [])
                        numbers.append(request.file_part)
                        if len(blocks) == 2 and numbers == [0, 1]:
                            (root / "123.pause").touch()
                        return True
                    if isinstance(request, core.functions.messages.UploadMediaRequest):
                        registered.append(request.media.file.id)
                        return SimpleNamespace(document=core.types.InputDocument(registered[-1], 10, b"ref"))
                    sent.append(request)
            client = Client()
            async def process(_destination, _video, entry, state, *, scheduled):
                await core.upload_parts(client, "channel", files, "fixture", entry, state)
            with patch.multiple(core, REQUEST_DIR=root, STATE_FILE=root/"state.json", PROGRESS_FILE=root/"progress.json",
                                TG_NOTIFY_SELF=False, DELETE_AFTER_UPLOAD=False, ARCHIVE_MODE="telegram"), \
                    patch.object(core, "probe", return_value=(10, 640, 360, 25)), patch.object(core, "process_vod", side_effect=process):
                asyncio.run(core.process_all([{"id":"123"}], state))
                state = core.load_state()
                self.assertEqual(state["seen"]["123"]["status"], "paused")
                self.assertEqual(list(blocks.values()), [[0,1,2,3,4], [0,1]])
                self.assertFalse(sent)
                self.assertEqual(core.merge_queue(state, [], False), [])
                (root/"123.json").write_text('{"resume_paused":true}', encoding="utf-8")
                asyncio.run(core.process_all(core.merge_queue(state, [], False), state))
                self.assertEqual(list(blocks.values()), [[0,1,2,3,4], [0,1,2,3,4]])
                self.assertEqual(registered, list(blocks))
                self.assertEqual(len(sent), 1)
                self.assertEqual(state["seen"]["123"]["parts_done"], 2)
                self.assertNotIn("prepared_uploads", state["seen"]["123"])

    def test_linked_local_file_skips_twitch_vod_only_after_success(self):
        for local_clip in (None, {"start": 2, "end": 10}):
            with self.subTest(local_clip=local_clip), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                job = "file_" + "a" * 32
                request = folder / f"{job}.json"
                options = {"source_file": str(folder / "vod.mp4"), "size": 1, "mtime_ns": 1,
                           "skip_twitch_vod": "123"}
                if local_clip:
                    options["local_clip"] = local_clip
                request.write_text(json.dumps(options), encoding="utf-8")
                state = {"primed": True, "seen": {}}
                with patch.multiple(core, REQUEST_DIR=folder, STATE_FILE=folder/"state.json",
                                    ARCHIVE_MODE="both", DELETE_AFTER_UPLOAD=False, TG_NOTIFY_SELF=False,
                                    TEST_MAX_MINUTES=0), patch.object(core, "report_progress"):
                    todo = core.merge_queue(state, [{"id": "123"}], True)
                    self.assertEqual([video["id"] for video in todo], [job])
                    self.assertEqual(state["seen"]["123"]["status"], "queued")
                    with patch.object(core, "process_vod", new_callable=AsyncMock, side_effect=RuntimeError("failed")):
                        asyncio.run(core.process_all(todo, state))
                    self.assertEqual(state["seen"]["123"]["status"], "queued")
                    with patch.object(core, "process_vod", new_callable=AsyncMock):
                        asyncio.run(core.process_all(todo, state))
                    self.assertEqual(state["seen"]["123"]["status"], "clip_sent")
                    self.assertEqual(state["seen"]["123"]["skipped_for_clip"], job)
                    self.assertFalse(core.merge_queue(state, [{"id": "123"}], True))

    def test_linking_already_sent_file_does_not_send_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            job = "file_" + "b" * 32
            (folder / f"{job}.json").write_text('{"skip_twitch_vod":"123"}', encoding="utf-8")
            state = {"primed": True, "seen": {job: {"status": "ok", "source_file": "fixture.mp4"}}}
            with patch.multiple(core, REQUEST_DIR=folder, STATE_FILE=folder/"state.json"):
                self.assertFalse(core.merge_queue(state, [{"id": "123"}], True))
            self.assertEqual(state["seen"]["123"]["status"], "clip_sent")

    def test_unchecked_readded_local_file_drops_old_twitch_link(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            job = "file_" + "a" * 32
            state = {"primed": True, "seen": {job: {"source_file": "local.mp4", "status": "failed",
                                                  "skip_twitch_vod": "123"}}}
            with patch.multiple(core, REQUEST_DIR=root, STATE_FILE=root/"history", LOCK_FILE=root/"lock"):
                core.save_state(state)
                self.assertEqual(core.remove_from_queue(job), 0)
                state = core.load_state()
                (root/f"{job}.json").write_text(json.dumps({"source_file":"local.mp4","size":1,"mtime_ns":2}))
                todo = core.merge_queue(state, [{"id":"123"}], True)
                self.assertEqual({v['id'] for v in todo}, {job, '123'})
                core.mark_full_vod_skipped(state['seen'], job)
                self.assertEqual(state['seen']['123']['status'], 'queued')

    def test_paused_clip_holds_parent_until_removed(self):
        with tempfile.TemporaryDirectory() as folder, patch.multiple(core, REQUEST_DIR=Path(folder),
                ARCHIVE_MODE="telegram"), patch.object(core, 'save_state'):
            for job, link in [('123_clip_0_8', {'skip_full':True}), ('file_'+'c'*32, {'skip_twitch_vod':'123'})]:
                state = {'primed':True,'seen':{job:{'status':'paused', **link}}}
                self.assertEqual(core.merge_queue(state, [{'id':'123'}], True), [])
                state['seen'][job]['status'] = 'removed'
                self.assertEqual([v['id'] for v in core.merge_queue(state, [], False)], ['123'])

    def test_local_file_retried_after_external_worker_and_lock_race(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app,'REQUESTS',Path(folder)), \
                patch.object(app,'LOG',Path(folder)/"archiver.log"), \
                patch.object(app,'worker_running',return_value=True) as busy, patch.object(app,'run_status',return_value=('busy',None)):
            ui = Mock(process=None, state_snapshot={}, waiting_jobs=set(), launched_jobs=set())
            ui._read_state.return_value = {}
            ui._start_pending = lambda: app.App._start_pending(ui)
            ui._pending_jobs = lambda: app.App._pending_jobs(ui)
            job = 'file_' + 'b'*32
            self.assertTrue(app.App._queue_vod(ui, job, {'source_file':'fixture.mp4'}))
            ui._run.assert_not_called()
            busy.return_value = False
            ui._start_pending()
            ui._run.assert_called_once_with(local_files=True, queued=True)
            ui.process = SimpleNamespace(returncode=4, poll=lambda: 4)
            app.App._refresh(ui)
            self.assertEqual(ui._run.call_count, 2)
            (Path(folder)/f'{job}.json').unlink()
            ui.process = SimpleNamespace(returncode=4, poll=lambda: 4)
            app.App._refresh(ui)
            self.assertEqual(ui._run.call_count, 2)

    def test_skip_full_only_after_confirmed_clip_and_manual_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = {"seen": {}, "primed": True}
            clip = "123_clip_0_90"
            request = root / (clip + ".json")
            request.write_text(json.dumps({"skip_full": True}), encoding="utf-8")
            with patch.multiple(core, REQUEST_DIR=root, ARCHIVE_MODE="telegram", TEST_MAX_MINUTES=0,
                                DELETE_AFTER_UPLOAD=False, TG_NOTIFY_SELF=False), patch.object(core, "save_state"):
                def queue():
                    return core.merge_queue(state, [{"id": "123"}], True)
                self.assertEqual([v["id"] for v in queue()], [clip])
                self.assertEqual(state["seen"]["123"]["status"], "queued")
                with patch.object(core, "process_vod", new_callable=AsyncMock):
                    asyncio.run(core.process_all(queue(), state))
                self.assertEqual(queue(), [])
                self.assertEqual(state["seen"]["123"]["status"], "clip_sent")
                (root / "123.json").touch()
                self.assertEqual([v["id"] for v in queue()], ["123"])

    def test_separate_time_fields(self):
        def value(*parts):
            return app.time_fields_value([Mock(get=Mock(return_value=p)) for p in parts])
        self.assertIsNone(value("", "", ""))
        self.assertEqual(value("00", "00", "00"), 0)
        self.assertEqual(value("", "05", ""), 300)
        self.assertEqual(value("12", "", "59"), 43259)
        for invalid in [("0", "60", ""), ("", "0", "60"), ("1:2", "", ""), ("", "-1", "")]:
            with self.assertRaises(ValueError):
                value(*invalid)

    def test_failed_clip_does_not_mark_parent_sent_and_removal_unblocks_it(self):
        clip = "123_clip_0_8"
        state = {"primed": True, "seen": {clip: {"status": "failed", "skip_full": True}}}
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(core, REQUEST_DIR=Path(tmp),
                ARCHIVE_MODE="telegram"), patch.object(core, "save_state"):
            self.assertEqual([v["id"] for v in core.merge_queue(state, [{"id":"123"}], True)], [clip])
            state["seen"][clip]["status"] = "removed"
            self.assertEqual([v["id"] for v in core.merge_queue(state, [], False)], ["123"])



    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Потрібні FFmpeg та FFprobe")
    def test_faststart_video_with_missing_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "vod.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=320x180:rate=25", "-t", "12", "-c:v", "mpeg4",
                            "-movflags", "+faststart", str(path)], check=True)
            self.assertAlmostEqual(core.validate_vod_file(path, 12)[0], 12)
            with patch.object(core, "read_media_to_end", wraps=core.read_media_to_end) as decode:
                core.validate_split([path], 12)
                decode.assert_not_called()
            with path.open("r+b") as stream:
                stream.truncate(path.stat().st_size // 2)
            self.assertAlmostEqual(core.probe(path)[0], 12)
            with patch.object(core, "read_media_to_end", wraps=core.read_media_to_end) as decode:
                with self.assertRaises(core.InvalidVod):
                    core.validate_split([path], 12)
                decode.assert_called_once_with(path)
            with self.assertRaises(core.InvalidVod):
                core.validate_vod_file(path, 12)

    def test_original_button_uses_only_videos_in_selected_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "archive"
            archive.mkdir()
            for path in (archive / "vod.mp4", archive / "vod.txt", root / "other.mp4"):
                path.touch()
            self.assertEqual(app.archive_video_path(str(archive / "vod.mp4"), str(archive)), archive / "vod.mp4")
            self.assertIsNone(app.archive_video_path(str(archive / "vod.txt"), str(archive)))
            self.assertIsNone(app.archive_video_path(str(root / "other.mp4"), str(archive)))

    def test_unchanged_history_skips_writes_but_keeps_checkpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = {"seen": {"123": {"status": "ok"}}}
            with patch.object(core, "STATE_FILE", Path(tmp) / "state.json"):
                core.save_state(state, checkpoint=True)
                with patch.object(core, "write_state_file", wraps=core.write_state_file) as write:
                    core.save_state(state)
                    write.assert_not_called()
                    core.save_state(state, checkpoint=True)
                    self.assertEqual(write.call_count, 2)

    def test_legacy_split_requires_complete_duration_even_after_upload_starts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "123"
            folder.mkdir()
            (folder / "part_000.mp4").write_bytes(bytes.fromhex("000000086d646174"))
            (folder / "split.done").write_text("1")
            destination = AsyncMock()
            with patch.multiple(core, DOWNLOAD_DIR=Path(tmp), ARCHIVE_MODE="telegram"), \
                    patch.object(core, "read_media_to_end") as decode, patch.object(core, "probe", return_value=(2, 100, 100, 25)):
                with self.assertRaisesRegex(core.InvalidArchiveVod, "2.0"):
                    asyncio.run(core.process_vod(destination, {"id": "123", "duration": "1m"},
                                                 {"pending_album": {"first_part": 1}}, {"seen": {}}))
            decode.assert_called_once_with(folder / "part_000.mp4")
            destination.assert_not_awaited()
            self.assertTrue((folder / "split.done").is_file())

    def test_manifest_rejects_replaced_part_with_same_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            part = folder / "part_000.mp4"
            part.write_bytes(bytes.fromhex("0000000b6d646174") + b"one")
            core.write_state_file(folder / "split.done", {"duration": 60, "hashes": [core.part_digest(part)]})
            with patch.object(core, "read_media_to_end") as decode, patch.object(core, "probe", return_value=(60, 100, 100, 25)):
                self.assertEqual(core.existing_split(folder, 60), [part])
                decode.assert_not_called()
                part.write_bytes(bytes.fromhex("0000000b6d646174") + b"two")
                with self.assertRaisesRegex(core.InvalidVod, "Контрольна сума"):
                    core.existing_split(folder, 60)
                decode.assert_called_once_with(part)

    def test_download_does_not_request_redundant_mp4_remux(self):
        with patch.object(core, "read_media_to_end"), \
                patch.object(core.yt_dlp, "YoutubeDL") as youtube_dl, \
                patch.object(core, "probe", return_value=(60.0, 1920, 1080, 60.0)):
            fixture = Path(__file__).parent / "test_download_fixture"
            fixture.mkdir(exist_ok=True)
            video = fixture / "vod.mp4"
            video.write_bytes(b"video")
            youtube_dl.return_value.__enter__.return_value.extract_info.return_value = {
                "requested_downloads": [{"filepath": str(video)}]
            }
            self.assertEqual(core.download_vod("https://example.invalid/vod", fixture), video)
            options = youtube_dl.call_args.args[0]
            self.assertNotIn("postprocessors", options)
            self.assertIs(options["skip_unavailable_fragments"], False)

    def test_vod_download_logs_once_and_updates_progress_in_both_downloaders(self):
        for test_minutes, scheduled in ((0, False), (1, False), (0, True), (1, True)):
            with self.subTest(test_minutes=test_minutes, scheduled=scheduled), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                progress_file = root / "progress.json"
                percents = (1, 10, 42, 99)

                def check_progress(percent):
                    progress = json.loads(progress_file.read_text(encoding="utf-8"))
                    self.assertEqual(progress["percent"], percent)
                    self.assertEqual(progress["message"], "Завантаження VOD")

                def record(_client, _url, partial, _checkpoint, _options, *, report, **_callbacks):
                    report("Очікування нових фрагментів Twitch", None)
                    notify.assert_not_called()
                    for percent in percents:
                        report("Завантаження VOD", percent)
                        check_progress(percent)
                    partial.write_bytes(b"video")
                    return {"from": 0, "to": 60, "format": "source", "muted": 0}

                def create_downloader(options):
                    def extract(_url, *, download):
                        options["progress_hooks"][0]({"status": "downloading", "downloaded_bytes": 0})
                        notify.assert_not_called()
                        for percent in percents:
                            options["progress_hooks"][0]({"status": "downloading", "downloaded_bytes": percent,
                                                          "total_bytes": 100})
                            check_progress(percent)
                        options["progress_hooks"][0]({"status": "finished"})
                        video = root / "downloads/123/vod.mp4"
                        video.write_bytes(b"video")
                        return {"requested_downloads": [{"filepath": str(video)}]}

                    downloader = Mock()
                    downloader.extract_info.side_effect = extract
                    return contextlib.nullcontext(downloader)

                with patch.multiple(core, ARCHIVE_MODE="disk", TEST_MAX_MINUTES=test_minutes,
                                    ARCHIVE_DIR=root / "archive", DOWNLOAD_DIR=root / "downloads",
                                    PROGRESS_FILE=progress_file, STATE_FILE=root / "state.json",
                                    _logged_stage=None, _stage_started=0, _stage_logged=0, _logged_percent=-1), \
                        patch.object(core.vod_stream, "open_twitch"), \
                        patch.object(core.vod_stream, "record", side_effect=record), \
                        patch.object(core.yt_dlp, "YoutubeDL", side_effect=create_downloader), \
                        patch.object(core, "validate_vod_file", return_value=(60, 1920, 1080, 30)), \
                        patch.object(core, "notify_download_started") as notify, \
                        self.assertLogs(core.log, level="INFO") as journal:
                    vod = {"id": "123", "duration": "1m", "title": "Тестовий стрім"}
                    asyncio.run(core.process_vod(None, vod, {}, {"seen": {}}, scheduled=scheduled))
                    if scheduled and app.WINDOWS:
                        notify.assert_called_once_with(vod["title"])
                    else:
                        notify.assert_not_called()

                self.assertEqual([line for line in journal.output if "Завантаження VOD" in line],
                                 ["INFO:archiver:Завантаження VOD"])

    @unittest.skipUnless(app.WINDOWS, "Windows notifications")
    def test_scheduled_download_notification_suppressed_while_window_open(self):
        import windows_notifications as notices

        with tempfile.TemporaryDirectory() as tmp, patch.object(notices.subprocess, "run") as launch:
            folder = Path(tmp)
            with notices.window_open(folder):
                self.assertTrue(notices.gui_running(folder))
                self.assertFalse(notices.gui_running(folder / "other"))
                notices.show_download(folder, "VOD", "Стрім")
                launch.assert_not_called()
            self.assertFalse(notices.gui_running(folder))

    def test_short_download_allows_ten_seconds_then_discards(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            video = Path(folder) / "vod.mp4"
            video.write_bytes(b"short")
            with patch.object(core, "read_media_to_end"), patch.object(core.yt_dlp, "YoutubeDL") as downloader, \
                    patch.object(core, "probe", side_effect=[(90.0, 1280, 720, 30.0),
                                                           (89.0, 1280, 720, 30.0)]):
                downloader.return_value.__enter__.return_value.extract_info.return_value = {}
                self.assertEqual(core.download_vod("https://www.twitch.tv/videos/123", video.parent, 100), video)
                with self.assertRaises(core.InvalidVod):
                    core.download_vod("https://www.twitch.tv/videos/123", video.parent, 100)
                self.assertFalse(video.exists())
                self.assertFalse(video.with_suffix(".mp4.invalid").exists())

    def test_cached_broken_vod_is_downloaded_again(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            src = root / "downloads" / "123" / "vod.mp4"
            src.parent.mkdir(parents=True)
            src.write_bytes(b"broken")
            def download(client, url, partial, checkpoint, options, **kwargs):
                self.assertFalse(src.exists())
                partial.write_bytes(b"replacement")
                return {"from":0,"to":60,"format":"source","muted":0,"vod_title":"Новини: частина / 2","vod_date":"20261210"}
            entry = {}
            with patch.multiple(core, ARCHIVE_MODE="disk", ARCHIVE_DIR=root / "archive",
                                DOWNLOAD_DIR=root / "downloads", TEST_MAX_MINUTES=0), \
                    patch.object(core, "probe", side_effect=[(0, 1280, 720, 30),(60,1280,720,30)]), \
                    patch.object(core, "read_media_to_end"), patch.object(core.vod_stream, "record", side_effect=download), \
                    patch.object(core, "save_state"), patch.object(core, "report_progress"):
                asyncio.run(core.process_vod(None, {"id": "123", "duration": "1m"}, entry, {"seen": {}}))
            self.assertFalse(src.with_suffix(".mp4.invalid").exists())
            self.assertEqual(Path(entry["original_path"]).read_bytes(), b"replacement")
            self.assertEqual(Path(entry["original_path"]).name, "2026-12-10 — Новини частина 2.mp4")

    def test_validator_failure_keeps_partial_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def record(client, url, partial, checkpoint, options, **kwargs):
                self.assertEqual(options['expected_seconds'], 60)
                partial.write_bytes(b'valid')
                checkpoint.write_text('{}')
                return {'from':0, 'to':60, 'format':'best', 'muted':0}
            with patch.multiple(core, DOWNLOAD_DIR=root/'downloads', ARCHIVE_DIR=root/'archive',
                                ARCHIVE_MODE='disk', TEST_MAX_MINUTES=0), patch.object(core, 'report_progress'), \
                    patch.object(core.vod_stream,'open_twitch'), patch.object(core.vod_stream,'record',side_effect=record), \
                    patch.object(core, 'probe',return_value=(60,100,100,25)):
                for message in ('Cannot allocate memory', 'decoder unavailable', ''):
                    error = subprocess.CalledProcessError(1,['ffmpeg'],stderr=message)
                    with patch.object(core, 'read_media_to_end',side_effect=error), self.assertRaises(subprocess.CalledProcessError):
                        asyncio.run(core.process_vod(None, {'id':'123','duration':'1m'}, {}, {'seen':{}}))
                    self.assertEqual((root/'archive/123.partial.mp4').read_bytes(), b'valid')
                    self.assertTrue((root/'downloads/123/stream-checkpoint.json').exists())

    def test_cleanup_removes_only_archiver_invalid_files(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            for directory in (root / "123", root / "other"):
                directory.mkdir()
            paths = [root / "123/vod.mp4.invalid", root / "123/part_000.mp4.invalid",
                     root / "other/vod.mp4.invalid", root / "123/vod.mp4"]
            for path in paths:
                path.write_bytes(b"fixture")
            with patch.object(core, "DOWNLOAD_DIR", root):
                core.clean_old_invalid_vods()
            self.assertFalse(paths[0].exists())
            self.assertTrue(all(path.exists() for path in paths[1:]))

    def test_settings_validation(self):
        data = {**app.DEFAULTS, "TWITCH_CLIENT_ID": "id", "TWITCH_CLIENT_SECRET": "secret",
                "TG_API_ID": "123", "TG_API_HASH": "hash", "TG_CHANNEL": "@channel"}
        self.assertIsNone(app.validate(data))
        self.assertIn("меншим", app.validate({**data, "PART_TARGET_MB": "1950"}))
        self.assertIn("1950", app.validate({**data, "PART_HARD_MB": "2000"}))

    def test_completed_vod_is_not_reprocessed(self):
        fixture = Path(__file__).parent / "test_state_fixture"
        fixture.mkdir(exist_ok=True)
        with contextlib.nullcontext(str(fixture)) as tmp:
            state_file = Path(tmp) / "state.json"
            state_file.write_text(json.dumps({"broadcaster": "streamer", "primed": True,
                                              "seen": {"123": {"status": "ok"}}}), encoding="utf-8")
            vod = {"id": "123", "title": "Done", "created_at": "2026-11-01T00:00:00Z"}
            class Twitch:
                def __init__(self, *_): pass
                def user_id(self, *_): return "1"
                def archives(self, *_): return [vod]
                def active_stream_id(self, *_): return None
            with patch.multiple(core, STATE_FILE=state_file, LOCK_FILE=Path(tmp) / "lock",
                                LAST_RUN_FILE=Path(tmp) / "last-run.json",
                                PROGRESS_FILE=Path(tmp) / "progress.json",
                                LOG_FILE=Path(tmp) / "log", DOWNLOAD_DIR=Path(tmp) / "downloads",
                                CLIENT_ID="id", CLIENT_SECRET="secret", STREAMER_LOGIN="streamer",
                                Twitch=Twitch, TG_API_ID="123", TG_API_HASH="hash", TG_CHANNEL="@channel"):
                self.assertEqual(core.main(), 0)
                self.assertEqual(json.loads(state_file.read_text(encoding="utf-8"))["seen"]["123"]["status"], "ok")
                result = json.loads(core.LAST_RUN_FILE.read_text(encoding="utf-8"))
                self.assertEqual(result["detail"], "нових VOD немає")
                self.assertTrue(result["run_id"])
                self.assertFalse(core.PROGRESS_FILE.exists())

    def test_upload_resumes_after_completed_parts(self):
        fixture = Path(__file__).parent / "test_upload_fixture"
        fixture.mkdir(exist_ok=True)
        with contextlib.nullcontext(str(fixture)) as tmp:
            files = [Path(tmp) / f"part_{i:03d}.mp4" for i in range(3)]
            for file in files:
                file.write_bytes(b"x")
            entry = {"parts_done": 2, "telegram_peer_id": -100123}
            state = {"seen": {"123": entry}}
            calls = []
            class Client:
                async def get_peer_id(self, _entity):
                    return -100123
                async def get_messages(self, _entity, *, limit):
                    return []
                async def upload_file(self, path, **_kwargs):
                    calls.append(path)
                    return core.types.InputFileBig(id=1, parts=1, name=Path(path).name)
                async def __call__(self, request):
                    calls.append(request.media)
                    if isinstance(request, core.functions.messages.UploadMediaRequest):
                        return SimpleNamespace(document=core.types.InputDocument(42, 5, b"ref"))
            with patch.object(core, "save_state"), patch.object(core, "probe", return_value=(60, 1920, 1080, 60)):
                asyncio.run(core.upload_parts(Client(), "channel", files, "caption", entry, state))
            self.assertEqual(calls[0], str(files[2]))
            self.assertIsInstance(calls[1], core.types.InputMediaUploadedDocument)
            self.assertIsInstance(calls[2], core.types.InputMediaDocument)
            self.assertEqual(entry["parts_done"], 3)
            self.assertEqual(entry["retries"], 0)

    def test_resume_rejects_channel_change_between_albums(self):
        with tempfile.TemporaryDirectory() as folder:
            files = [Path(folder) / f"part_{i:03d}.mp4" for i in range(2)]
            for file in files:
                file.write_bytes(b"video")
            client = AsyncMock()
            client.get_peer_id.return_value = -100111
            client.get_messages.return_value = []
            handle = core.types.InputFileBig(id=1, parts=1, name="fixture.mp4")
            client.upload_file.side_effect = [handle, RuntimeError("interrupted")]
            first_message = SimpleNamespace(id=1, grouped_id=None)
            async def rpc(request):
                if isinstance(request, core.functions.messages.UploadMediaRequest):
                    first_message.document = SimpleNamespace(id=42, attributes=request.media.attributes)
                    return SimpleNamespace(document=core.types.InputDocument(42, 5, b"ref"))
            async def history(*args, **kwargs):
                yield first_message
            client.side_effect = rpc
            client.iter_messages = history
            state = {"seen": {"123": {}}}
            with patch.multiple(core, ALBUM_SIZE=1, STATE_FILE=Path(folder) / "state.json"), \
                    patch.object(core, "report_progress"), patch.object(core, "probe", return_value=(60, 720, 480, 30)):
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    asyncio.run(core.upload_parts(client, "first", files, "caption", state["seen"]["123"], state))
                state = core.load_state()
                entry = state["seen"]["123"]
                self.assertEqual(entry["parts_done"], 1)
                self.assertNotIn("pending_album", entry)
                client.get_peer_id.return_value = -100222
                with self.assertRaisesRegex(RuntimeError, "канал"):
                    asyncio.run(core.upload_parts(client, "second", files, "caption", entry, state))
                self.assertEqual(client.await_count, 2)
                self.assertEqual(client.upload_file.await_count, 2)
                client.get_peer_id.return_value = -100111
                client.upload_file.side_effect = [handle]
                asyncio.run(core.upload_parts(client, "first", files, "caption", entry, state))
                self.assertEqual(entry["parts_done"], 2)

    def test_partial_legacy_upload_without_channel_identity_is_not_sent(self):
        client = AsyncMock()
        client.get_peer_id.return_value = -100222
        entry = {"parts_done": 1, "parts_total": 2}
        with self.assertRaisesRegex(RuntimeError, "Канал раніше"):
            asyncio.run(core.upload_parts(client, "second", [Path("a"), Path("b")], "caption", entry, {}))
        client.upload_file.assert_not_awaited()

    def test_pin_destination_before_first_byte_including_legacy_prepared_upload(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(core,'STATE_FILE',Path(folder)/'state.json'), \
                patch.object(core,'report_progress'), patch.object(core,'probe',return_value=(30,160,90,25)):
            src = Path(folder)/'local.mp4'
            src.write_bytes(b'video')
            client = AsyncMock()
            client.get_peer_id.return_value = -111
            client.upload_file.side_effect = RuntimeError('interrupted')
            state = {'seen':{'123':{}}}
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                asyncio.run(core.upload_parts(client,'A',[src],'caption',state['seen']['123'],state))
            for path in (core.STATE_FILE, core.STATE_FILE.with_suffix('.json.bak')):
                self.assertEqual(core.read_state_file(path)['seen']['123']['telegram_peer_id'], -111)
            client.get_peer_id.return_value = -222
            for entry in (core.load_state()['seen']['123'], {'prepared_uploads':{'peer':-111}}):
                state = {'seen':{'123':entry}}
                with self.assertRaisesRegex(RuntimeError, 'канал'):
                    asyncio.run(core.upload_parts(client,'B',[src],'caption',entry,state))
            self.assertEqual(client.upload_file.await_count, 1)
            client.assert_not_awaited()

    def test_retrying_second_file_keeps_first_uploaded_handle(self):
        fixture = Path(__file__).parent / "test_album_fixture"
        fixture.mkdir(exist_ok=True)
        files = [fixture / "part_000.mp4", fixture / "part_001.mp4"]
        for file in files:
            file.write_bytes(b"video")
        attempted = []
        sent = []
        waits = []
        class Client:
            async def get_peer_id(self, _entity):
                return -100123
            async def get_messages(self, _entity, *, limit):
                return []
            async def upload_file(self, path, **_kwargs):
                attempted.append(path)
                if path == str(files[1]) and attempted.count(path) == 1:
                    raise ConnectionError("transient")
                return core.types.InputFileBig(id=len(attempted), parts=1, name=Path(path).name)
            async def __call__(self, request):
                if isinstance(request, core.functions.messages.UploadMediaRequest):
                    return SimpleNamespace(document=core.types.InputDocument(
                        id=request.media.file.id, access_hash=0, file_reference=b"reference"))
                sent.append(request)
                if len(sent) == 1:
                    raise core.errors.FloodWaitError(request, capture=70)
                if len(sent) == 2:
                    raise ConnectionError("transient final send")
        async def no_wait(seconds):
            waits.append(seconds)
        entry = {"parts_done": 0, "retries": 2}
        with patch.object(core, "save_state"), patch.object(core, "probe", return_value=(60, 1920, 1080, 60)), \
                patch.object(core, "ALBUM_SIZE", 10), \
                patch.object(core.asyncio, "sleep", no_wait):
            asyncio.run(core.upload_parts(Client(), "channel", files, "caption", entry, {"seen": {}}))
        self.assertEqual(attempted, [str(files[0]), str(files[1]), str(files[1])])
        self.assertEqual(len(sent), 3)
        self.assertEqual(len(sent[0].multi_media), 2)
        self.assertIs(sent[0], sent[1])
        self.assertIs(sent[1], sent[2])
        self.assertEqual(waits, [30, 70, 30])  # The server pause did not use a network retry.
        self.assertEqual(entry["parts_done"], 2)
        self.assertEqual(entry["retries"], 0)

    def test_single_mp4_preparation_and_resume(self):
        def boxes(*names):
            return b"".join((8).to_bytes(4, "big") + name for name in names)

        ready = boxes(b"ftyp", b"moov", b"mdat")
        for data in (ready, boxes(b"ftyp", b"moov", b"moof", b"mdat"),
                     boxes(b"ftyp", b"mdat", b"moov")):
            with self.subTest(data=data), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                src = directory / "source.mp4"
                src.write_bytes(data)
                part = directory / "part_000.mp4"
                def remux(cmd, **kwargs):
                    self.assertEqual(cmd[cmd.index("-c")+1], "copy")
                    self.assertIn("+faststart", cmd)
                    self.assertEqual(Path(cmd[-1]), part)
                    part.write_bytes(ready)
                with patch.object(core.subprocess, "run", return_value=SimpleNamespace(stdout="mov,mp4")), \
                        patch.object(core, "report_progress"), patch.object(core, "run_media", side_effect=remux) as run, \
                        patch.object(core, "probe", return_value=(60, 1920, 1080, 60)):
                    files = core.split_for_telegram(src, directory)
                    self.assertEqual(src.read_bytes(), data)
                    if data == ready:
                        run.assert_not_called()
                        self.assertEqual(files, [src])
                    else:
                        self.assertEqual(files, [part])
                        cache = {}
                        record = core.telegram_upload_record(cache, 1, part, part.stat())
                        restored, = core.existing_split(directory, 60)
                        self.assertIs(core.telegram_upload_record(cache, 1, restored, restored.stat()), record)
                        run.assert_called_once()

    def test_failed_single_mp4_remux_never_becomes_ready(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(core, "report_progress"), \
                patch.object(core.subprocess, "run", return_value=SimpleNamespace(stdout="mp4")), \
                patch.object(core, "probe", return_value=(20, 1280, 720, 30)):
            folder = Path(tmp)
            src = folder / "vod.mp4"
            src.write_bytes(b"\x00\x00\x00\x08moof")
            ready = Mock()
            def bad_remux(cmd, **kwargs):
                Path(cmd[-1]).write_bytes(src.read_bytes())
            with patch.object(core, "run_media", side_effect=bad_remux) as run, self.assertRaises(core.InvalidVod):
                core.split_for_telegram(src, folder, part_ready=ready)
            run.assert_called_once()
            ready.assert_not_called()
            self.assertFalse((folder / "split.done").exists())

    def test_split_tries_one_second_and_keeps_original(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            source = root / "vod.mp4"
            source.write_bytes(bytes(60))
            intervals = []
            def cut(command, **_kwargs):
                intervals.append(int(command[command.index("-segment_time") + 1]))
                (root / "part_000.mp4").write_bytes(bytes(30 if intervals[-1] == 2 else 10))
            with patch.multiple(core, MB=1, PART_TARGET_MB=10, PART_HARD_MB=20), \
                    patch.object(core, "probe", return_value=(10, 1920, 1080, 30)), \
                    patch.object(core, "read_media_to_end") as decode, patch.object(core, "run_media", side_effect=cut):
                files = core.split_for_telegram(source)
            decode.assert_not_called()
            self.assertEqual(intervals, [2, 1])
            self.assertEqual(files, [root / "part_000.mp4"])
            self.assertTrue(source.is_file())

    def test_pause_stalled_upload_preserves_source_until_explicit_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "source.mp4"
            source.write_bytes(b"original file")
            job = "file_" + "a" * 32
            marker = folder / f"{job}.pause"
            entry = {"status": "queued", "source_file": str(source), "parts_done": 1}
            state = {"seen": {job: entry}, "primed": True}
            cancelled = []
            async def stall(_path, progress_callback):
                progress_callback(40, 100)
                marker.touch()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.append(True)
            async def process(*_args, scheduled):
                client = SimpleNamespace(upload_file=stall)
                await core.retry_telegram(lambda: core.upload_file_with_timeout(client, source, lambda *_: None), "тест")
            with patch.multiple(core, REQUEST_DIR=folder, STATE_FILE=folder/"state.json",
                                PROGRESS_FILE=folder/"progress.json", TG_NOTIFY_SELF=False), \
                    patch.object(core, "process_vod", side_effect=process), patch.object(core, "cleanup_vod") as cleanup:
                result = asyncio.run(core.process_all([{"id": job, "title": "тест"}], state))
                self.assertEqual(result, (0, 0, False))
                self.assertEqual(cancelled, [True])
                self.assertEqual(core.load_state()["seen"][job]["status"], "paused")
                request = folder / f"{job}.json"
                request.touch()
                self.assertEqual(core.merge_queue(state, [], True), [])
                self.assertTrue(marker.exists())
                request.write_text('{"resume_paused":true}', encoding="utf-8")
                self.assertEqual([v["id"] for v in core.merge_queue(state, [], False, local_only=True)], [job])
                self.assertFalse(marker.exists())
                self.assertEqual(entry["parts_done"], 1)
                self.assertEqual(source.read_bytes(), b"original file")
                cleanup.assert_not_called()

    def test_split_journal_lists_each_actual_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "video.mkv"
            source.write_bytes(bytes(200))
            def cut(_cmd, *, tick, **_kwargs):
                for index in range(3):
                    (folder / f"part_{index:03}.mp4").write_bytes(bytes(12))
                    tick()
            with patch.multiple(core, MB=1, PART_TARGET_MB=60, PART_HARD_MB=80, PROGRESS_FILE=folder/"progress.json"), \
                    patch.object(core, "probe", side_effect=lambda p: (12 if p == source else 4, 10, 10, 30)), \
                    patch.object(core, "run_media", side_effect=cut), \
                    self.assertLogs(core.log, level="INFO") as logged:
                self.assertEqual(len(core.split_for_telegram(source, folder)), 3)
            for index in range(1, 4):
                self.assertTrue(any(f"Нарізка · частина {index} " in line for line in logged.output))
                self.assertEqual(sum(f"Перевірка нарізки · частина {index}" in line for line in logged.output), 1)
            self.assertEqual(sum("Звірка загальної тривалості частин" in line for line in logged.output), 1)
            manifest = json.loads((folder / "split.done").read_text(encoding="utf-8"))
            self.assertEqual(manifest["hashes"], [core.part_digest(folder / f"part_{i:03}.mp4") for i in range(3)])

    def test_split_verifies_closed_parts_before_transfer_and_rejects_corruption(self):
        for bad in (None, 1, 2, 3):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                source = folder / "video.mkv"
                source.write_bytes(bytes(200))
                events = []
                paths = [folder / f"part_{n:03}.mp4" for n in range(3)]
                real_digest = core.part_digest

                def cut(_cmd, *, tick, **kwargs):
                    for index, path in enumerate(paths, 1):
                        path.write_bytes((16 if bad == index else 12).to_bytes(4, "big") + b"mdatDATA")
                        tick()
                        if index == 2:
                            self.assertIn(("ready", 1), events)
                            self.assertNotIn(("probe", 2), events)

                def probe(path):
                    if path != source:
                        events.append(("probe", paths.index(path)+1))
                    return (12 if path == source else 4, 10, 10, 30)

                def digest(path):
                    events.append(("digest", paths.index(path)+1))
                    return real_digest(path)

                def ready(index, path):
                    events.append(("ready", index))
                    self.assertEqual(path, paths[index-1])

                with patch.multiple(core, MB=1, PART_TARGET_MB=60, PART_HARD_MB=80, probe=probe,
                                    run_media=cut, part_digest=digest, report_progress=Mock(), read_media_to_end=Mock()):
                    if bad:
                        with self.assertRaises(core.InvalidVod):
                            core.split_for_telegram(source, folder, part_ready=ready)
                        self.assertFalse((folder/"split.done").exists())
                    else:
                        self.assertEqual(core.split_for_telegram(source, folder, part_ready=ready), paths)
                expected = [(step, index) for index in range(1, bad or 4) for step in ("probe", "digest", "ready")]
                if bad:
                    expected.append(("probe", bad))
                self.assertEqual(events, expected)

    def test_stalled_telegram_file_upload_is_cancelled_and_retried(self):
        attempts = 0
        cancelled = False

        async def upload(_path, progress_callback):
            nonlocal attempts, cancelled
            attempts += 1
            progress_callback(40, 100)
            if attempts == 1:
                try:
                    await asyncio.Future()
                finally:
                    cancelled = True
            progress_callback(100, 100)
            return "telegram-file-handle"

        client = SimpleNamespace(upload_file=upload)
        progress = Mock()
        with patch.object(core, "TELEGRAM_UPLOAD_IDLE_SECONDS", 0.05), \
                patch.object(core, "report_progress"), patch.object(core.asyncio, "sleep", new_callable=AsyncMock):
            result = asyncio.run(core.retry_telegram(
                lambda: core.upload_file_with_timeout(client, Path("vod.mp4"), progress),
                "завантаження vod.mp4"))
        self.assertEqual(attempts, 2)
        self.assertTrue(cancelled)
        self.assertEqual(result, "telegram-file-handle")
        progress.assert_called_with(100, 100)

    def test_resume_confirms_remote_album_without_uploading_again(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            files = [root / f"part_{i:03d}.mp4" for i in range(2)]
            for file in files:
                file.write_bytes(b"video")
            state = {"seen": {"123": {}}}
            published, sent_requests = [], []
            docs = {}

            class Client:
                async def get_peer_id(self, _entity):
                    return -100123

                async def get_messages(self, _entity, *, limit):
                    return [SimpleNamespace(id=20)]

                async def iter_messages(self, _entity, *, min_id, limit):
                    self.min_id = min_id
                    for message in published:
                        yield message

                async def upload_file(self, path, **_kwargs):
                    return core.types.InputFileBig(id=1, parts=1, name=Path(path).name)

                async def __call__(self, request):
                    if isinstance(request, core.functions.messages.UploadMediaRequest):
                        doc_id = len(docs) + 1
                        docs[doc_id] = SimpleNamespace(id=doc_id, attributes=request.media.attributes)
                        return SimpleNamespace(document=core.types.InputDocument(
                            id=doc_id, access_hash=0, file_reference=b"ref"))
                    sent_requests.append(request)
                    for media in request.multi_media:
                        published.append(SimpleNamespace(id=21+len(published), message=media.message, grouped_id=11,
                                                         document=docs[media.media.id.id]))
                    raise SystemExit("process interrupted after Telegram accepted the album")

            client = Client()
            with patch.multiple(core, STATE_FILE=root / "state.json", ALBUM_SIZE=10), \
                    patch.object(core, "probe", return_value=(60, 1920, 1080, 30)), \
                    patch.object(core, "report_progress"):
                with self.assertRaises(SystemExit):
                    asyncio.run(core.upload_parts(client, "channel", files, "caption", state["seen"]["123"], state))
                self.assertEqual(published[0].message, "caption\nЧастини 1–2 з 2")
                persisted = core.load_state()
                entry = persisted["seen"]["123"]
                pending = entry["pending_album"]
                self.assertEqual(pending["random_ids"], [media.random_id for media in sent_requests[0].multi_media])
                self.assertEqual(core.read_state_file(root / "state.json.bak")["seen"]["123"]["pending_album"], pending)
                # Older builds left the first album's destination only inside pending_album.
                entry.pop("telegram_peer_id", None)
                with patch.object(client, "upload_file", new_callable=AsyncMock) as upload:
                    asyncio.run(core.upload_parts(client, "channel", files, "caption", entry, persisted))
                upload.assert_not_awaited()
                self.assertEqual(client.min_id, 20)
                self.assertEqual(entry["parts_done"], 2)
                self.assertEqual(entry["telegram_peer_id"], -100123)
                self.assertNotIn("pending_album", entry)
                self.assertEqual(len(sent_requests), 1)

    def test_local_file_upload_preserves_source_and_skips_twitch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "Запис.mp4"
            src.write_bytes(b"test video")
            req = root / "requests"
            req.mkdir()
            job = "file_" + "a" * 32
            meta = {"source_file":str(src), "size":src.stat().st_size, "mtime_ns":src.stat().st_mtime_ns}
            (req / (job + ".json")).write_text(json.dumps(meta))
            (req / "123.json").touch()
            state = {"seen": {}}
            upload = AsyncMock()
            with patch.multiple(core, REQUEST_DIR=req, DOWNLOAD_DIR=root/"downloads", STATE_FILE=root/"state.json",
                                ARCHIVE_MODE="disk"), patch.object(core, "report_progress"), patch.object(
                    core, "validate_vod_file", return_value=(3, 160, 90, 25)), patch.object(
                    core, "split_for_telegram", return_value=[src]), patch.object(core, "upload_parts", upload):
                jobs = core.merge_queue(state, [], False, local_only=True)
                self.assertEqual([j["id"] for j in jobs], [job])
                entry = state["seen"][job]
                destination = AsyncMock(return_value=("client", "channel"))
                asyncio.run(core.process_vod(destination, jobs[0], entry, state))
                self.assertEqual(upload.await_args.args[2], [src])
                self.assertEqual(upload.await_args.args[3], f"Запис\n{core.datetime.fromtimestamp(src.stat().st_mtime):%d.%m.%Y}\nТривалість — менше хвилини")
                self.assertTrue((req / "123.json").exists())
                self.assertEqual(src.read_bytes(), b"test video")
                src.unlink()
                with self.assertRaises(core.InvalidArchiveVod):
                    asyncio.run(core.process_vod(destination, jobs[0], entry, state))

    def test_local_clip_upload_uses_selected_range_and_keeps_original(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("FFmpeg and FFprobe are required")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=25",
                            "-f", "lavfi", "-i", "sine=frequency=440", "-t", "6", "-c:v", "libx264",
                            "-c:a", "aac", str(source)], check=True, capture_output=True,
                           creationflags=core.MEDIA_CREATION_FLAGS)
            original = source.read_bytes()
            requests = root / "requests"
            requests.mkdir()
            state = {"seen": {}}
            job = "file_" + "c" * 32
            (requests / (job + ".json")).write_text(json.dumps({
                "source_file": str(source), "size": source.stat().st_size, "mtime_ns": source.stat().st_mtime_ns,
                "local_clip": {"start": 1, "end": 4},
            }), encoding="utf-8")
            destination = AsyncMock(return_value=("client", "channel"))
            upload = AsyncMock()
            with patch.multiple(core, DOWNLOAD_DIR=root/"downloads", REQUEST_DIR=requests, STATE_FILE=root/"state.json"), \
                    patch.object(core, "upload_parts", upload), patch.object(core, "report_progress"):
                [queued] = core.merge_queue(state, [], False, local_only=True)
                entry = state["seen"][job]
                asyncio.run(core.process_vod(destination, queued, entry, state))
                [prepared] = upload.await_args.args[2]
                self.assertEqual(prepared.name, "local-clip.mp4")
                self.assertAlmostEqual(core.probe(prepared)[0], 3, delta=0.1)
                self.assertEqual(source.read_bytes(), original)
                previous_mtime = prepared.stat().st_mtime_ns
                asyncio.run(core.process_vod(destination, queued, entry, state))
                self.assertEqual(prepared.stat().st_mtime_ns, previous_mtime)
                with self.assertRaises(core.InvalidArchiveVod):
                    core.prepare_local_clip(source, prepared.parent, {"start": 1, "end": 60}, False)

    def test_legacy_skipped_status_is_retryable(self):
        self.assertNotIn("skipped", core.DONE_STATUSES)

    def test_queue_survives_missing_twitch_listing(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            state = {"primed": True, "seen": {"123": {"status": "failed", "parts_done": 2}}}
            with patch.multiple(core, STATE_FILE=root / "state.json", REQUEST_DIR=root / "requests"):
                core.merge_queue(state, [{"id": "456", "title": "Available"}], True)
                queue = core.merge_queue(core.load_state(), [], False)
                self.assertEqual([job["id"] for job in queue], ["123", "456"])
                self.assertEqual(queue[0]["parts_done"], 2)

    def test_disk_only_keeps_complete_file_outside_work_directory(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            src = root / "downloads" / "123" / "vod.mp4"
            src.parent.mkdir(parents=True)
            src.write_bytes(b"complete video")
            state = {"seen": {}}
            async def no_telegram():
                self.fail("Disk only must not connect to Telegram")
            with patch.multiple(core, ARCHIVE_MODE="disk", ARCHIVE_DIR=root / "archive",
                                PROGRESS_FILE=root / "progress.json", STATE_FILE=root / "state.json",
                                DOWNLOAD_DIR=root / "downloads"), patch.object(
                                    core, "probe", return_value=(60, 1920, 1080, 60)):
                entry = state["seen"].setdefault("123", {})
                with patch.object(core, "read_media_to_end"):
                    asyncio.run(core.process_vod(no_telegram, {"id": "123"}, entry, state))
                self.assertEqual(Path(entry["original_path"]).read_bytes(), b"complete video")
                self.assertFalse(src.exists())

    def test_state_uses_preceding_valid_snapshot(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            state_file = Path(folder) / "state.json"
            with patch.object(core, "STATE_FILE", state_file):
                core.save_state({"seen": {"123": {"parts_done": 1}}})
                core.save_state({"seen": {"123": {"parts_done": 2}}})
                state_file.write_text('{"seen": []}', encoding="utf-8")
                self.assertEqual(core.load_state()["seen"]["123"]["parts_done"], 1)
                self.assertEqual(core.read_state_file(state_file)["seen"]["123"]["parts_done"], 1)
                state_file.write_text("bad", encoding="utf-8")
                state_file.with_suffix(".json.bak").unlink()
                with self.assertRaises(RuntimeError):
                    core.load_state()

    def test_state_replace_retries_a_windows_sharing_error(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            state_file = Path(folder) / "state.json"
            real_replace = core.os.replace
            attempts = []
            def replace(src, dst):
                attempts.append(dst)
                if len(attempts) <= 2:
                    raise PermissionError("busy")
                real_replace(src, dst)
            with patch.object(core.os, "replace", side_effect=replace), patch.object(core.time, "sleep") as sleep:
                core.write_state_file(state_file, {"seen": {}})
            self.assertEqual(attempts, [state_file] * 3)
            self.assertEqual(sleep.call_count, 2)
            self.assertEqual(core.read_state_file(state_file), {"seen": {}})

    def test_removed_and_unavailable_keep_history_until_manual_retry(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            requests = root / "requests"
            requests.mkdir()
            with patch.multiple(core, STATE_FILE=root / "state.json", REQUEST_DIR=requests,
                                LOCK_FILE=root / "lock"):
                core.save_state({"seen": {"123": {"status": "failed"}, "456": {"status": "unavailable"}}})
                self.assertEqual(core.remove_from_queue("123"), 0)
                state = core.load_state()
                self.assertEqual(core.merge_queue(state, [{"id": "123"}], True), [])
                self.assertEqual(state["seen"]["123"]["status"], "removed")
                (requests / "123.json").touch()
                self.assertEqual([job["id"] for job in core.merge_queue(state, [], False)], ["123"])

    def test_delete_library_entry_keeps_files_and_survives_history_recovery(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            requests = root / "requests"
            requests.mkdir()
            original = root / "original.mp4"
            original.write_bytes(b"video")
            job = "file_" + "a" * 32
            request = requests / f"{job}.json"
            pause = requests / f"{job}.pause"
            request.write_text('{"resume_paused":true}', encoding="utf-8")
            pause.touch()
            (requests / "456.json").touch()
            state_file = root / "state.json"
            with patch.multiple(core, STATE_FILE=state_file, REQUEST_DIR=requests, LOCK_FILE=root / "lock",
                                DOWNLOAD_DIR=root), patch.object(core, "cleanup_vod") as cleanup:
                core.save_state({"primed": True, "seen": {
                    job: {"status": "paused", "source_file": str(original), "parts_done": 2},
                    "123": {"status": "ok", "cleanup_pending": str(root)},
                    "789": {"status": "invalid"},
                }})
                with core.acquire_lock():
                    self.assertEqual(core.remove_from_queue(job, from_library=True), 4)
                    self.assertTrue(request.is_file())
                for key in (job, "123", "456"):
                    self.assertEqual(core.remove_from_queue(key, from_library=True), 0)
                self.assertFalse(request.exists())
                self.assertFalse(pause.exists())
                self.assertFalse((requests / "456.json").exists())
                state_file.write_text("invalid", encoding="utf-8")
                state = core.load_state()
                for key in (job, "123", "456"):
                    self.assertTrue(state["seen"][key]["library_deleted"])
                self.assertEqual(state["seen"][job]["parts_done"], 2)
                self.assertEqual(state["seen"]["789"], {"status": "invalid"})
                core.retry_pending_cleanup(state)
                cleanup.assert_not_called()
                self.assertEqual(original.read_bytes(), b"video")
                archives = [{"id": key} for key in ("123", "456")]
                self.assertEqual(core.merge_queue(state, archives, True), [])
                (requests / "456.json").touch()
                self.assertEqual([item["id"] for item in core.merge_queue(state, archives, True)], ["456"])
                self.assertNotIn("library_deleted", state["seen"]["456"])

    def test_only_explicit_missing_twitch_video_stops_retries(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            url = "https://www.twitch.tv/videos/123"
            with patch.object(TwitchVodIE, "_download_gql", return_value=[]):
                with self.assertRaises(core.VodUnavailable):
                    core.download_vod(url, root)
                (root / "part_001.mp4").write_bytes(b"part")
                with self.assertRaises(core.DownloadError):
                    core.download_vod(url, root)

    def test_helix_fallback_and_subscriber_restriction(self):
        root = Path(__file__).parent / "test_download_fixture"
        def error(message):
            cause = core.ExtractorError(message, expected=True)
            return core.DownloadError(message, (type(cause), cause, None))
        with patch.multiple(core, CLIENT_ID="id", CLIENT_SECRET="secret"), \
                patch.object(core.Twitch, "video_exists", return_value=False) as lookup:
            with self.assertRaises(core.VodAccessRequired):
                core.check_twitch_availability(error("No access to this subscriber-only content"), "123", root)
            lookup.assert_not_called()
            with self.assertRaises(core.VodUnavailable):
                core.check_twitch_availability(error("The metadata is no longer available"), "123", root)
            lookup.assert_called_once_with("123")

    def test_preflight_blocks_processing_without_telegram_login(self):
        client = SimpleNamespace(connect=AsyncMock(), is_user_authorized=AsyncMock(return_value=False),
                                 disconnect=AsyncMock())
        with tempfile.TemporaryDirectory() as tmp, \
                patch.multiple(core, ARCHIVE_MODE="both", DOWNLOAD_DIR=Path(tmp), TG_API_ID="123", TG_NOTIFY_SELF=False), \
                patch.object(core, "session_ready", return_value=True), patch.object(core, "TelegramClient", return_value=client), \
                patch.object(core, "download_vod") as download:
            with self.assertRaisesRegex(RuntimeError, "Telegram"):
                asyncio.run(core.process_all([{"id": "123"}], {"seen": {}}))
            download.assert_not_called()
            client.disconnect.assert_awaited_once()

    def test_schedule_waits_for_network_and_invokes_retry_runner(self):
        task = ElementTree.fromstring(app.schedule_xml("09:00", "S-1-5-21-1-2-3-4"))
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        self.assertEqual(task.findtext("t:Settings/t:RunOnlyIfNetworkAvailable", namespaces=ns), "true")
        self.assertIsNone(task.find("t:Settings/t:RestartOnFailure", namespaces=ns))
        self.assertEqual(task.findtext("t:Triggers/t:LogonTrigger/t:Delay", namespaces=ns), "PT1M")
        self.assertIn("--scheduled", task.findtext("t:Actions/t:Exec/t:Arguments", namespaces=ns))

    def test_linux_schedule_quotes_paths_and_rejects_invalid_time(self):
        with patch.object(app, "own_command", return_value=["/home/test dir/.venv/bin/python",
                                                             '/home/50%/$user/"vid"/app.py', "--scheduled"]):
            service, timer = app.linux_schedule_units("07:45")
        self.assertIn('ExecStart=:/bin/sh "-c" "exec \\"$@\\"" "twitch-vod-archiver" '
                      '"/home/test dir/.venv/bin/python" "/home/50%%/$user/\\"vid\\"/app.py" "--scheduled"', service)
        self.assertIn("UMask=0077", service)
        self.assertIn("OnCalendar=*-*-* 07:45:00", timer)
        self.assertIn("Persistent=true", timer)
        self.assertNotIn("Restart=", service)
        with self.assertRaises(ValueError):
            app.linux_schedule_units("09:00\nPersistent=false")

    def test_frozen_linux_restores_host_library_path_for_system_commands(self):
        with patch.object(sys, "frozen", True, create=True), patch.dict(os.environ, {
                "LD_LIBRARY_PATH": "/bundle/_internal:/user/libs", "LD_LIBRARY_PATH_ORIG": "/user/libs"}):
            env = app.linux_host_environment()
            self.assertEqual(env["LD_LIBRARY_PATH"], "/user/libs")
            self.assertNotIn("LD_LIBRARY_PATH_ORIG", env)
            self.assertEqual(os.environ["LD_LIBRARY_PATH"], "/bundle/_internal:/user/libs")
        with patch.object(sys, "frozen", True, create=True), patch.dict(os.environ, {
                "LD_LIBRARY_PATH": "/bundle/_internal"}, clear=True):
            self.assertNotIn("LD_LIBRARY_PATH", app.linux_host_environment())

    def test_linux_schedule_creates_user_units_and_restarts_only_timer(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}), \
                patch.object(app, "own_command", return_value=["/opt/archiver/python", "--scheduled"]), \
                patch.object(app.subprocess, "run", side_effect=[
                    SimpleNamespace(returncode=1, stdout="LoadState=not-found\n", stderr="missing"),
                    SimpleNamespace(returncode=0, stdout=str(Path(tmp, "systemd", "user")) + "\n", stderr=""),
                    SimpleNamespace(returncode=0, stdout="", stderr=""),
                    SimpleNamespace(returncode=0, stdout="", stderr=""),
                ]) as run:
            app.install_linux_schedule("21:00")
            units = Path(tmp, "systemd", "user")
            self.assertIn("--scheduled", (units / "twitch-vod-archiver.service").read_text(encoding="utf-8"))
            self.assertIn("21:00:00", (units / app.LINUX_TIMER).read_text(encoding="utf-8"))
            self.assertEqual([call.args[0][2] for call in run.call_args_list], ["show", "show", "enable", "restart"])
            self.assertTrue(all(call.args[0][:2] == ["systemctl", "--user"] for call in run.call_args_list))
            self.assertEqual(run.call_args.args[0][-1], app.LINUX_TIMER)

    def test_linux_disable_keeps_running_service_and_reports_unavailable_bus(self):
        window = Mock(linux_schedule_busy=False, schedule_buttons=[])
        window.root.after.side_effect = lambda _delay, callback: callback()
        with patch.object(app, "WINDOWS", False), \
                patch.object(app, "linux_timer_info", return_value={"LoadState": "loaded"}), \
                patch.object(app, "linux_systemctl") as control, \
                patch.object(app.threading, "Thread", side_effect=lambda target: SimpleNamespace(
                    start=target, is_alive=lambda: False)):
            app.App._change_linux_schedule(window, None)
            control.assert_called_once_with("disable", "--now", app.LINUX_TIMER)
        with patch.object(app.subprocess, "run", return_value=SimpleNamespace(
                returncode=1, stdout="", stderr="Failed to connect to bus")):
            with self.assertRaisesRegex(OSError, "Failed to connect to bus"):
                app.linux_timer_info()

    def test_linux_installer_copies_only_program_and_preserves_existing_data(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(install_linux, "create_environment") as create_environment, \
                patch.object(install_linux.subprocess, "run") as run:
            home = Path(tmp, "my 50% data")
            target = home / "twitch-vod-archiver"
            target.mkdir(parents=True)
            (target / "state.json").write_text("existing data", encoding="utf-8")
            command = install_linux.install(Path(__file__).resolve().parent, home)
            self.assertEqual((target / "state.json").read_text(encoding="utf-8"), "existing data")
            self.assertEqual({path.name for path in target.iterdir()}, {
                "state.json", "app.py", "tk_ui.py", "recording.py", "desktop_bridge.py", "windows_ui.py", "about.py", "updater.py", "archiver_core.py", "vod_stream.py", "library_ui.py", "studio_ui.py", "transport_ui.py",
                "ui_language.py", "connection_help.py", "private_settings.py", "windows_notifications.py",
            })
            create_environment.assert_called_once_with(target / ".venv")
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args_list[0].args[0][:4], [command[0], "-m", "pip", "install"])
            self.assertEqual(run.call_args.args[0], [
                "bash", str(Path(__file__).resolve().with_name("build_linux_window.sh")), str(target / "desktop")])
            self.assertTrue(run.call_args.kwargs["check"])
            launcher = (home / "applications" / "twitch-vod-archiver.desktop").read_text(encoding="utf-8")
            self.assertIn('Exec="', launcher)
            self.assertIn("my 50%% data", launcher)
            self.assertIn("Terminal=false", launcher)

    def test_scheduled_retries_only_explicit_temporary_failures(self):
        for windows in (True, False):
            for codes, waits in (([0], 0), ([2], 0), ([4], 0), ([7, 5], 1), ([7, 7, 7, 7], 3)):
                with self.subTest(windows=windows, codes=codes), patch.object(app, "WINDOWS", windows), \
                        patch.object(app.subprocess, "run", side_effect=[SimpleNamespace(returncode=code)
                                     for code in codes]) as run, patch.object(app.time, "sleep") as sleep:
                    self.assertEqual(app.run_scheduled(), codes[-1])
                    self.assertEqual(run.call_count, len(codes))
                    self.assertTrue(all(call.args[0][-1] == "--scheduled-attempt" for call in run.call_args_list))
                    self.assertEqual(sleep.call_count, waits)
                    self.assertTrue(all(call.args == (300,) for call in sleep.call_args_list))
        self.assertTrue(core.is_temporary(ConnectionError("offline")))
        self.assertTrue(core.is_temporary(socket.gaierror(11001, "DNS")))
        windows_error = OSError(0, "Network unreachable")
        windows_error.winerror = 10051
        self.assertTrue(core.is_temporary(windows_error))
        self.assertFalse(core.is_temporary(RuntimeError("invalid destination")))
        self.assertFalse(core.is_temporary(PermissionError("file locked")))

    def test_outage_alert_persists_until_delivery_and_resets(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            last_run = root / "last-run.json"
            with patch.multiple(core, STATE_FILE=root / "state.json", LAST_RUN_FILE=last_run,
                                ARCHIVE_MODE="telegram", TG_NOTIFY_SELF=True, TG_API_ID="1", TG_API_HASH="hash"), \
                    patch.object(core, "send_run_alert", new_callable=AsyncMock,
                                 side_effect=[ConnectionError("offline"), True]) as notify, \
                    patch.object(app, "LAST_RUN", last_run):
                for _ in range(core.TEMPORARY_ALERT_AFTER - 1):
                    core.record_run_result(core.TEMPORARY_FAILURE, True)
                core.record_run_result(core.TEMPORARY_FAILURE, False)
                notify.assert_not_awaited()
                core.record_run_result(core.TEMPORARY_FAILURE, True)
                self.assertEqual(core.load_state()["run_health"]["pending_alert"], 4)
                self.assertIn("4 поспіль", app.last_run_label())
                core.record_run_result(0, True)
                self.assertEqual(core.load_state()["run_health"]["pending_alert"], 0)
                self.assertEqual(core.load_state()["run_health"]["scheduled_streak"], 0)
                self.assertIn("4 тимчасових збоїв", notify.await_args.args[0])
                self.assertIn("успішно", notify.await_args.args[0])
                core.record_run_result(2, False, "Заповни налаштування Twitch")
                self.assertIn("Заповни налаштування Twitch", app.last_run_label())
                self.assertEqual(notify.await_count, 2)

    def _alert_sandbox(self, *responses):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(core, STATE_FILE=root / "state.json",
            LAST_RUN_FILE=root / "last-run.json", ARCHIVE_MODE="telegram", TG_NOTIFY_SELF=True,
            TG_API_ID="1", TG_API_HASH="hash"))
        return self.enterContext(patch.object(core, "send_run_alert", new_callable=AsyncMock,
                                             side_effect=responses))

    def test_worker_alert_uses_twitch_failure_time_before_saving_result(self):
        notify = self._alert_sandbox(True)
        root = core.STATE_FILE.parent
        with patch.multiple(core, LOCK_FILE=root/"lock", REQUEST_DIR=root/"requests",
                            DOWNLOAD_DIR=root/"downloads", PROGRESS_FILE=root/"progress.json",
                            STREAMER_LOGIN="channel", CLIENT_ID="client", CLIENT_SECRET="test",
                            TG_CHANNEL="test", MANUAL_DISK_ONLY=False), patch.dict(os.environ), \
                patch.object(core, "setup_logging"), patch.object(core, "Twitch") as twitch, \
                patch.object(core, "_alert_now", side_effect=[
                    "2026-12-22T21:44:44+02:00", "2026-12-22T21:45:08+02:00"]):
            twitch.return_value.user_id.side_effect = core.requests.exceptions.SSLError("EOF")
            self.assertEqual(core.main(scheduled=True), 3)
        self.assertIn("22.12.2026 21:44:44", notify.await_args.args[0])
        self.assertIn("21:45:08", core.LAST_RUN_FILE.read_text(encoding="utf-8"))

    def test_delayed_twitch_alert_ack_survives_restart_and_backup(self):
        notify = self._alert_sandbox(TimeoutError(), True)
        when = "2026-12-22T21:44:44+02:00"
        with patch.object(core, "_alert_now", return_value="2026-12-22T21:45:08+02:00"):
            core.record_run_result(3, True, failed_at=when)
        self.assertEqual(core.load_state()["run_health"]["pending_permanent_at"], when)
        with patch.object(core, "_alert_now", return_value="2026-12-29T13:58:11+02:00"):
            core.record_run_result(0, True)
        message = notify.await_args.args[0]
        self.assertIn("22.12.2026 21:44:44 (UTC+02:00)", message)
        self.assertIn("29.12.2026 13:58:11", message)
        for path in (core.STATE_FILE, core.STATE_FILE.with_suffix(".json.bak")):
            health = core.read_state_file(path)["run_health"]
            self.assertNotIn("pending_permanent", health)
            self.assertNotIn("pending_permanent_at", health)
        core.record_run_result(0, True)
        self.assertEqual(notify.await_count, 2)

    def test_already_recovered_legacy_alert_is_retired_before_next_check(self):
        notify = self._alert_sandbox(True)
        core.save_state({"seen": {}, "run_health": {"scheduled_streak": 0, "alert_sent": False,
                         "pending_permanent": "Не вдалося перевірити Twitch."}})
        core.write_state_file(core.LAST_RUN_FILE, {"scheduled": True, "code": 0})
        core.record_run_result(0, True)
        notify.assert_not_awaited()
        self.assertNotIn("pending_permanent", core.load_state()["run_health"])
        core.record_run_result(3, True, failed_at="2026-12-30T06:07:08+02:00")
        self.assertIn("30.12.2026 06:07:08", notify.await_args.args[0])

    def test_legacy_alert_without_confirmed_recovery_is_not_backdated(self):
        notify = self._alert_sandbox(False, True)
        core.save_state({"seen": {}, "run_health": {"pending_permanent": "Twitch"}})
        core.record_run_result(0, True)
        core.record_run_result(0, True)
        self.assertIn("час не збережено", notify.await_args.args[0])
        core.record_run_result(0, True)
        self.assertEqual(notify.await_count, 2)

    def test_alert_retry_keeps_first_failure_and_resets_after_recovery(self):
        notify = self._alert_sandbox(False, True, True)
        with patch("ui_language.language", "en"):
            for day in (2, 3, 4):
                core.record_run_result(3, True, failed_at=f"2026-07-0{day}T23:59:59+03:00")
            self.assertEqual(notify.await_count, 2)
            self.assertIn("Scheduled run failed — 02.07.2026 23:59:59 (UTC+03:00)", notify.await_args.args[0])
            core.record_run_result(0, True)
            core.record_run_result(3, True, failed_at="2026-07-06T01:02:03+03:00")
            self.assertIn("06.07.2026 01:02:03", notify.await_args.args[0])

    def test_temporary_failure_series_and_invalid_file_keep_their_own_times(self):
        notify = self._alert_sandbox(False, True)
        for day in range(1, core.TEMPORARY_ALERT_AFTER+1):
            core.record_run_result(core.TEMPORARY_FAILURE, True, failed_at=f"2026-11-{day:02}T13:05:00+02:00")
        state = core.load_state()
        state["seen"]["123"] = dict(status="invalid", invalid_alert_pending=True,
                                    invalid_alert_at="2026-11-02T09:30:02+02:00")
        core.save_state(state)
        core.record_run_result(0, False)
        message = notify.await_args.args[0]
        self.assertIn("04.11.2026 13:05:00", message)
        self.assertIn("02.11.2026 09:30:02", message)
        self.assertNotIn("pending_alert_at", core.load_state()["run_health"])
        self.assertNotIn("invalid_alert_at", core.load_state()["seen"]["123"])
        core.record_run_result(0, True)
        self.assertEqual(notify.await_count, 2)

    def test_permanent_scheduled_alert_is_deduplicated(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            with patch.multiple(core, STATE_FILE=root / "state.json", LAST_RUN_FILE=root / "last-run.json",
                                ARCHIVE_MODE="telegram", TG_NOTIFY_SELF=True, TG_API_ID="1", TG_API_HASH="hash"), \
                    patch.object(core, "send_run_alert", new_callable=AsyncMock, return_value=True) as notify:
                core.record_run_result(3, True)
                core.record_run_result(3, True)
                self.assertEqual(notify.await_count, 1)
                self.assertIn("Не вдалося перевірити Twitch", notify.await_args.args[0])
                core.record_run_result(0, True)
                core.record_run_result(3, True)
                self.assertEqual(notify.await_count, 2)

    def test_bad_download_is_parked_after_second_attempt_and_can_be_requeued(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            requests = root / "requests"
            requests.mkdir()
            state = {"seen": {}}
            vod = {"id": "123"}
            with patch.multiple(core, STATE_FILE=root / "state.json", REQUEST_DIR=requests, ARCHIVE_MODE="disk"), \
                    patch.object(core, "process_vod", new_callable=AsyncMock, side_effect=core.InvalidVod("short")):
                asyncio.run(core.process_all([vod], state))
                self.assertEqual(state["seen"]["123"]["status"], "failed")
                asyncio.run(core.process_all([vod], state))
                self.assertEqual(state["seen"]["123"]["status"], "invalid")
                self.assertEqual(core.merge_queue(state, [], False), [])
                (requests / "123.json").touch()
                self.assertEqual(core.merge_queue(state, [], False)[0]["status"], "queued")
                self.assertNotIn("invalid_downloads", state["seen"]["123"])

    def test_invalid_archive_is_parked_immediately(self):
        state = {"seen": {}}
        with patch.object(core, "ARCHIVE_MODE", "disk"), patch.object(core, "save_state"), \
                patch.object(core, "process_vod", new_callable=AsyncMock, side_effect=core.InvalidArchiveVod("broken")):
            asyncio.run(core.process_all([{"id": "123"}], state))
        self.assertEqual(state["seen"]["123"]["status"], "invalid")

    def test_live_stream_filters_only_matching_vod_even_if_already_queued(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            twitch = SimpleNamespace(user_id=lambda _: "1", active_stream_id=lambda _: "active")
            finished = {"id": "123", "stream_id": "previous", "created_at": "2026-11-30"}
            active = {"id": "456", "stream_id": "active", "created_at": "2026-12-01"}
            for listing in ([finished], [finished, active]):
                with self.subTest(listing=listing):
                    twitch.archives = lambda _: listing
                    state = {"broadcaster": "streamer", "primed": True,
                             "seen": {"456": {"status": "queued"}} if active in listing else {}}
                    process = AsyncMock(return_value=(1, 0, False))
                    with patch.multiple(core, CLIENT_ID="id", CLIENT_SECRET="secret", STREAMER_LOGIN="streamer",
                                        ARCHIVE_MODE="disk", TEST_MAX_MINUTES=0,
                                        DOWNLOAD_DIR=root / "downloads", ARCHIVE_DIR=root / "archive",
                                        REQUEST_DIR=root / "requests"), patch.object(core, "load_state", return_value=state), \
                            patch.object(core, "Twitch", return_value=twitch), patch.object(core, "save_state"), \
                            patch.object(core, "report_progress"), patch.object(core, "process_all", process), \
                            patch.object(core.shutil, "which", return_value="ffmpeg"):
                        self.assertEqual(core.run_locked(), (0, "оброблено VOD: 1"))
                    self.assertEqual([vod["id"] for vod in process.await_args.args[0]], ["123"])

    def test_manual_queue_without_twitch_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            requests = root / "requests"
            requests.mkdir()
            (requests / "123_clip_0_15.json").touch()
            state = {"broadcaster": "existing", "primed": True,
                     "seen": {"456": {"status": "queued"}}}
            options = {**app.DEFAULTS, "ARCHIVE_MODE": "disk", "ARCHIVE_DIR": str(root/"archive")}
            self.assertIsNone(app.validate(options))
            self.assertIn("Twitch Client ID", app.validate(options, scheduled=True))
            with patch.multiple(core, CLIENT_ID=None, CLIENT_SECRET=None, STREAMER_LOGIN="",
                                ARCHIVE_MODE="disk", TEST_MAX_MINUTES=0,
                                DOWNLOAD_DIR=root/"downloads", ARCHIVE_DIR=root/"archive", REQUEST_DIR=requests), \
                    patch.object(core, "load_state", return_value=state), patch.object(core, "save_state"), \
                    patch.object(core, "Twitch") as helix, patch.object(core, "report_progress"), \
                    patch.object(core.shutil, "which", return_value="ffmpeg"), \
                    patch.object(core, "process_all", new_callable=AsyncMock, return_value=(1, 0, False)) as process:
                self.assertEqual(core.run_locked(), (0, "оброблено VOD: 1"))
            helix.assert_not_called()
            self.assertEqual([v["id"] for v in process.await_args.args[0]], ["123_clip_0_15"])
            self.assertEqual(state["broadcaster"], "existing")
            self.assertTrue(state["primed"])

    def test_failed_cleanup_survives_restart_and_does_not_requeue_upload(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            download_dir = root / "downloads"
            vod_dir = download_dir / "123"
            vod_dir.mkdir(parents=True)
            part = vod_dir / "part_000.mp4"
            part.write_bytes(b"video")
            manifest = core.cleanup_manifest(vod_dir, [part])
            state = {"seen": {"123": {}}}
            with patch.multiple(core, ARCHIVE_MODE="disk", DOWNLOAD_DIR=download_dir,
                                STATE_FILE=root / "state.json", REQUEST_DIR=root / "requests", TEST_MAX_MINUTES=0), \
                    patch.object(core, "process_vod", new_callable=AsyncMock, return_value=manifest) as process, \
                    patch.object(Path, "unlink", side_effect=PermissionError("sharing violation")):
                self.assertEqual(asyncio.run(core.process_all([{"id": "123"}], state)), (1, 0, False))
                process.assert_awaited_once()
            with patch.multiple(core, ARCHIVE_MODE="disk", DOWNLOAD_DIR=download_dir,
                                STATE_FILE=root / "state.json", REQUEST_DIR=root / "requests", TEST_MAX_MINUTES=0):
                state = core.load_state()
                self.assertEqual(state["seen"]["123"]["status"], "local")
                self.assertIn("cleanup_pending", state["seen"]["123"])
                backup = core.read_state_file(root / "state.json.bak")
                self.assertEqual(backup["seen"]["123"], state["seen"]["123"])
                core.retry_pending_cleanup(state)
                self.assertEqual(core.merge_queue(state, [], False), [])
                self.assertFalse(vod_dir.exists())
                self.assertNotIn("cleanup_pending", core.load_state()["seen"]["123"])

    def test_cleanup_only_removes_recorded_unchanged_files_and_clears_both_snapshots(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            directory = root/'123'
            directory.mkdir()
            part, replaced, unrelated = [directory/n for n in ('part_000.mp4','part_001.mp4','part_002.mp4')]
            for file in (part,replaced,unrelated): file.write_bytes(b'video')
            manifest = core.cleanup_manifest(directory,[part,replaced])
            replaced.write_bytes(b'new contents')
            (directory/'notes.txt').touch()
            state = {'seen':{'123':{}}}
            with patch.multiple(core, ARCHIVE_MODE='disk', DOWNLOAD_DIR=root, STATE_FILE=root/'state.json',
                    DELETE_AFTER_UPLOAD=False, TEST_MAX_MINUTES=0), patch.object(core,'report_progress'), \
                    patch.object(core,'process_vod',new_callable=AsyncMock,return_value=manifest):
                self.assertEqual(asyncio.run(core.process_all([{'id':'123'}],state)), (1,0,False))
                self.assertFalse(part.exists())
                part.write_bytes(b'new')
                for path in (root/'state.json',root/'state.json.bak'):
                    self.assertNotIn('cleanup_pending', core.read_state_file(path)['seen']['123'])
                core.retry_pending_cleanup(core.load_state())
                self.assertEqual(part.read_bytes(),b'new')
                self.assertEqual(replaced.read_bytes(),b'new contents')
                self.assertEqual(unrelated.read_bytes(),b'video')
                self.assertTrue((directory/'notes.txt').is_file())

    def test_success_without_cleanup_only_saves_state_once(self):
        with patch.multiple(core, ARCHIVE_MODE="telegram", DELETE_AFTER_UPLOAD=False, TG_API_ID="123",
                            TG_CHANNEL="channel", TG_NOTIFY_SELF=False, TEST_MAX_MINUTES=0), \
                patch.object(core, "TelegramClient", return_value=AsyncMock()), \
                patch.object(core, "process_vod", new_callable=AsyncMock), \
                patch.object(core, "report_progress"), patch.object(core, "save_state") as save:
            asyncio.run(core.process_all([{"id": "123"}], {"seen": {}}))
        save.assert_called_once()

    @unittest.skipUnless(app.WINDOWS, "Windows Task Scheduler")
    def test_schedule_switch_uses_confirmed_state_and_handles_query_errors(self):
        root = tk_ui.tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        info = {"Enabled": True, "Next": "2026-12-18 09:00", "Last": "2026-12-18 00:31",
                "CatchUp": True, "Network": False, "Result": 0}
        with patch.object(tk_ui.tk, "Tk", return_value=root), patch.object(app, "read_config", return_value={}), \
                patch.object(tk_ui.TkApp, "_refresh"), patch.object(root, "after"):
            ui = tk_ui.TkApp()
            ui._apply_theme()
            ui._show_page(1)
        responses = [subprocess.CompletedProcess([], 0, json.dumps(info)),
                     subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 2)]
        with patch.object(app.subprocess, "run", side_effect=responses), \
                patch.object(app.threading, "Thread", side_effect=lambda target, daemon: SimpleNamespace(start=target)), \
                patch.object(root, "after", side_effect=lambda delay, callback, *args: callback(*args)), \
                patch.object(ui, "_schedule") as enable, patch.object(ui, "_disable_schedule") as disable:
            ui._check_schedule()
            self.assertTrue(ui.schedule_switch.instate(["selected", "!disabled"]))
            self.assertEqual(ui.schedule_values["next"]["text"], "18.12 о 09:00")
            self.assertEqual(ui.schedule_values["last"]["text"], "18.12 о 00:31")
            self.assertEqual(ui.schedule_values["network"]["text"], "Ні")
            self.assertEqual(str(ui.schedule_values["result"]["text"]), "0")
            ui.schedule_switch.invoke()
            disable.assert_called_once()
            ui._check_schedule()
            self.assertTrue(ui.schedule_switch.instate(["disabled"]))
            self.assertIn("Помилка", ui.schedule_status.get())
            self.assertEqual(ui.schedule_values["next"]["text"], "—")
            ui._check_schedule()
            self.assertTrue(ui.schedule_switch.instate(["!selected", "!disabled"]))
            self.assertIn("Вимкнено", ui.schedule_status.get())
            ui.schedule_switch.invoke()
            enable.assert_called_once()

    def test_library_opens_and_selects_requested_category(self):
        try:
            root = tk_ui.tk.Tk()
        except tk_ui.tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        with patch.object(tk_ui.tk, "Tk", return_value=root), patch.object(app, "read_config", return_value={}), \
                patch.object(tk_ui.TkApp, "_refresh"), patch.object(root, "after"):
            ui = tk_ui.TkApp()
            self.assertEqual(ui.current_page, 0)
            self.assertEqual(ui.theme_mode.get(), "system")
            ui._apply_theme()
            self.assertEqual(tk_ui.ttk.Style(root).layout("TButton")[0][0], "Archiver.standard.button")
            ui.theme_mode.set("dark" if ui.active_theme == "light" else "light")
            ui._apply_theme()
            root.update_idletasks()
            regular = ui.add_button.winfo_reqheight()
            self.assertEqual([b.label for b in ui.nav_buttons], ["Бібліотека", "Розклад", "Налаштування", "Журнал"])
            for button in [*ui.nav_buttons, *ui.form_controls, *ui.filter_buttons, ui.apply_time,
                           *ui.caption_controls]:
                if getattr(button,"kind",None) in ("nav","side") or button==ui.download_button:
                    self.assertGreaterEqual(button.winfo_reqheight(),regular)
                    continue
                taller = getattr(button, "kind", None)=="filter"
                self.assertEqual(button.winfo_reqheight(), regular + (6 if taller else 0))
            if app.WINDOWS:
                self.assertEqual([button.caption_mark for button in ui.caption_controls],
                                 ["minimize", "maximize", "close"])
                self.assertEqual(len({button.winfo_reqwidth() for button in ui.caption_controls}), 1)
            self.assertEqual(ui.empty.winfo_manager(), "grid")
            self.assertFalse(ui.card.winfo_manager())
            ui.state_snapshot = {"seen": {"123": {"status": "ok"}, "123_clip_2_7": {"status": "failed"}}}
            ui.library_filter.set("Уривки")
            ui._render_library()
            self.assertEqual(ui.table.selection(), ("123_clip_2_7",))
            self.assertEqual(ui.card.winfo_manager(), "grid")
            self.assertFalse(ui.empty.winfo_manager())
            self.assertEqual(ui.table.rows["123_clip_2_7"][-1], "Уривок")
            ui.pending_requests = {"456"}
            self.assertEqual(tuple(ui.compact_filter.values)[:2], ("Усі","У черзі"))
            ui._filter_library("У черзі")
            self.assertEqual(set(ui.table.get_children()), {"123_clip_2_7", "456"})
            self.assertEqual(ui.add_button.winfo_manager(), "pack")
            ui.pending_requests.clear()
            ui.state_snapshot = {}
            ui._render_library()
            self.assertEqual(ui.empty_title["text"], "Черга порожня")
            self.assertEqual(ui.add_button.winfo_manager(), "pack")
            ui.add_button.invoke()
            self.assertEqual(ui.current_page, 0)
            self.assertEqual(ui.composer.grab_current(),ui.composer)
            ui._show_page(0)
            ui._filter_library("Усі")
            self.assertEqual(ui.add_button.winfo_manager(), "pack")

    def test_paste_in_every_editable_settings_field(self):
        try:
            root = tk_ui.tk.Tk()
        except tk_ui.tk.TclError as exc:
            self.skipTest(str(exc))
        def close_window():
            for timer in root.tk.call("after", "info"):
                root.after_cancel(timer)
            root.destroy()

        self.addCleanup(close_window)
        root.tk.eval("proc ::tk::GetSelection {args} { return $::clipboard_fixture }")

        def fields(parent):
            for child in parent.winfo_children():
                if child.winfo_class() == "TEntry" and child.winfo_viewable():
                    yield child
                yield from fields(child)

        with patch.object(tk_ui.tk, "Tk", return_value=root), \
                patch.object(app, "read_config", return_value={"language": "uk", "ARCHIVE_MODE": "both"}), \
                patch.object(tk_ui.TkApp, "_refresh"), patch.object(tk_ui.TkApp, "_check_schedule"):
            ui = tk_ui.TkApp()
            ui._show_page(2)
            sections = {
                "Збереження": {"ARCHIVE_DIR": r"D:\Архів", "DOWNLOAD_DIR": r"D:\Завантаження"},
                "Twitch": {"STREAMER_LOGIN": "test_channel", "TWITCH_CLIENT_ID": "twitch123",
                           "TWITCH_CLIENT_SECRET": "secret123", "TWITCH_COOKIES": r"D:\cookies.txt"},
                "Telegram": {"TG_API_ID": "12345678", "TG_API_HASH": "abcdef123456",
                             "TG_PHONE": "+380123456789", "TG_CHANNEL": "-1001234567890"},
                "Обробка відео": {"PART_TARGET_MB": "1600", "PART_HARD_MB": "1900"},

                "Мова": {},
            }
            self.assertNotIn("Оформлення",ui.settings_groups)
            for name in ("Twitch", "Telegram", "Мова", "Підтримка проєкту", "Про програму"):
                self.assertIn(name, ui.settings_groups)
            self.assertEqual(set(ui.about_actions), {"bug", "idea", "jar", "star", "project_chat", "project_channel"})
            with patch.object(ui, "_about_link") as open_link:
                ui.about_actions["project_chat"].invoke()
                open_link.assert_called_once_with("https://t.me/TwitchVODArchiver?direct")
                open_link.reset_mock()
                ui.about_actions["project_channel"].invoke()
                open_link.assert_called_once_with("https://t.me/TwitchVODArchiver")
            self.assertEqual(ui.theme_picker.kind,"theme")
            self.assertFalse(hasattr(ui,"theme_popup"))
            ui._apply_theme()
            before=ui.active_theme
            with patch.object(app,"save_config"):
                ui.theme_picker.invoke()
            self.assertNotEqual(before,ui.active_theme)
            for section, values in sections.items():
                ui.settings_section(section)
                root.update()
                visible = {str(entry.cget("textvariable")): entry for entry in fields(ui.pages[2])}
                self.assertEqual(set(visible), {str(ui.vars[key]) for key in values})
                for key, value in values.items():
                    with self.subTest(section=section, field=key):
                        entry = visible[str(ui.vars[key])]
                        root.tk.call("set", "clipboard_fixture", value)
                        entry.focus_force()
                        root.update()
                        ui.vars[key].set("replace this")
                        entry.selection_range(0, "end")
                        if app.WINDOWS:
                            entry.event_generate("<Control-KeyPress>", keycode=0x56)
                        else:
                            entry.event_generate("<<Paste>>")
                        self.assertEqual(ui.vars[key].get(), value)

                        ui.vars[key].set("")
                        entry.paste_menu.invoke(0)
                        self.assertEqual(ui.vars[key].get(), value)

    def test_modal_vod_submission_and_log_filters(self):
        try:
            root = tk_ui.tk.Tk()
        except tk_ui.tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        with patch.object(tk_ui.tk, "Tk", return_value=root), patch.object(app, "read_config", return_value={}), \
                patch.object(tk_ui.TkApp, "_refresh"), patch.object(root, "after"), patch.object(root, "after_idle"):
            ui = tk_ui.TkApp()
            ui._add_vod()
            ui._queue_vod = Mock(return_value=True)
            ui._submit_vod()
            ui._queue_vod.assert_not_called()
            ui.vod_url.set("https://www.twitch.tv/videos/123")
            self.assertEqual(ui.compose_source,"twitch")
            ui._dismiss_compose()
            ui.disk_button.invoke()
            self.assertFalse(ui.twitch_form.winfo_manager())
            self.assertEqual(ui.file_card.winfo_manager(), "grid")
            for key, value in {"TG_API_ID":"123", "TG_API_HASH":"test", "TG_CHANNEL":"@test"}.items():
                ui.vars[key].set(value)
            with patch.object(tk_ui.filedialog, "askopenfilename", return_value="") as picker:
                ui.file_button.invoke()
                picker.assert_called_once()
            ui._queue_vod.assert_not_called()
            self.assertEqual(ui.current_page, 0)
            self.assertEqual(ui.composer.grab_current(),ui.composer)
            ui._dismiss_compose()
            ui.download_button.invoke()
            self.assertFalse(ui.file_card.winfo_manager())
            self.assertEqual(ui.vod_url.get(), "https://www.twitch.tv/videos/123")
            ui.vod_modes[1].invoke()
            ui.vod_times[0][1].set("2")
            ui.vod_times[1][1].set("1")
            ui._submit_vod()
            ui._queue_vod.assert_not_called()
            ui.vod_times[1][1].set("3")
            ui._submit_vod()
            job, options = ui._queue_vod.call_args.args
            self.assertEqual((job, options["start"], options["end"]), ("123_clip_120_180", 120, 180))
            self.assertEqual(ui.current_page, 0)
            self.assertEqual(ui.library_filter.get(), "У черзі")
            ui.log_text = "2026-12-10 09:00:00 INFO ready\n2026-12-10 09:01:00 ERROR failed\ndetails"
            ui.log_level.set("Помилки")
            ui._draw_log()
            self.assertIn("details", ui.logbox.get("1.0","end"))
            self.assertNotIn("ready", ui.logbox.get("1.0","end"))

    def test_language_switch_localizes_saved_messages_and_keeps_caption_icons(self):
        import ui_language
        try:
            root = tk_ui.tk.Tk()
        except tk_ui.tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        messages = ("=== Запуск ===", "Зупинено · тільт.. · файли збережено",
                    "Завантаження VOD · 3% · минуло 0:32 · залишилось орієнтовно 17:16",
                    "=== Завершено: оброблено 0, помилок 0. ===", "No new VODs to process.")
        run_result = {"finished_at": "2026-12-11T20:07:04+02:00", "code": 0, "detail": "нових VOD немає"}
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "archiver.log"
            log.write_text("".join(f"2026-12-11 20:07:02,931 INFO    {message}\n" for message in messages),
                           encoding="utf-8")
            original_log = log.read_bytes()
            with patch.multiple(app, LOG=log, STATE=Path(folder) / "state.json"), \
                    patch.object(tk_ui.tk, "Tk", return_value=root), \
                    patch.object(app, "read_config", return_value={"language": "uk"}), patch.object(app, "save_config"), \
                    patch.object(root, "after"), patch.object(root, "after_idle"), \
                    patch.object(tk_ui.TkApp, "_refresh"), patch.object(tk_ui.TkApp, "_check_schedule"), \
                    patch.object(ui_language, "language", "uk"):
                ui = tk_ui.TkApp()
                for language, expected, detail in (
                    ("en", ("=== Starting ===", "Paused · тільт.. · files kept",
                            "Downloading VOD · 3% · elapsed 0:32 · about 17:16 remaining",
                            "=== Finished: 0 processed, 0 errors. ===", "No new VODs to process."), "no new VODs"),
                    ("uk", (*messages[:-1], "Нових VOD для обробки немає."), "нових VOD немає"),
                ):
                    ui._choose_language(language)
                    displayed = ui.logbox.get("1.0", "end")
                    for message in expected:
                        self.assertIn(message, displayed)
                    self.assertIn(detail, app.last_run_label(run_result))
                    if app.WINDOWS:
                        self.assertEqual(len(ui.caption_controls), 3)
                        for button in ui.caption_controls:
                            self.assertTrue(button.cget("image"))
                    self.assertEqual(log.read_bytes(), original_log)

    def test_history_updates_snapshot_only_when_state_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            table = Mock()
            table.get_children.return_value = ()
            table.selection.return_value = ()
            ui = SimpleNamespace(state_mtime=None, state_snapshot={}, table=table,
                                 _read_state=Mock(return_value={"seen": {}, "last_check": "2026-12-01"}),
                                 _render_library=Mock())
            with patch.object(app, "STATE", path):
                path.write_text("{}", encoding="utf-8")
                app.App._refresh_history(ui)
                app.App._refresh_history(ui)
                ui._read_state.assert_called_once()
                self.assertEqual(ui.state_snapshot["last_check"], "2026-12-01")
                path.unlink()
                ui._read_state.return_value = {}
                app.App._refresh_history(ui)
                self.assertEqual(ui.state_snapshot, {})

    def test_run_status_uses_real_worker_lock_and_not_progress_age(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            timestamp = "2026-01-01T09:08:07"
            (root / "progress.json").write_text(json.dumps({"run_id": "current", "message": "Telegram",
                                                          "percent": 63, "updated_at": timestamp}), encoding="utf-8")
            # Use a separate process so the lock is tested across the same boundary as the GUI.
            child = "import archiver_core as c; lock = c.acquire_lock(); print(bool(lock), flush=True); input()"
            env = {**core.os.environ, "ARCHIVER_DATA_DIR": folder}
            with patch.multiple(app, LOCK=root / "archiver.lock", PROGRESS=root / "progress.json",
                                LAST_RUN=root / "last-run.json"), subprocess.Popen(
                                    [sys.executable, "-B", "-c", child], cwd=Path(core.__file__).parent,
                                    env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
                try:
                    self.assertEqual(proc.stdout.readline().strip(), "True")
                    text, percent = app.run_status(None)
                    self.assertTrue(text.startswith("Працює · Telegram · 63% · оновлено о "))
                    self.assertTrue(text.endswith("09:08:07"))
                    self.assertEqual(percent, 63)
                finally:
                    proc.kill()  # An abrupt stop leaves the progress file behind.
                    proc.wait(timeout=10)
                deadline = time.monotonic() + 2
                while app.worker_running() is True and time.monotonic() < deadline:
                    time.sleep(0.02)  # Windows can finish releasing the lock after process exit.
                text, percent = app.run_status(None)
                self.assertIn("Перервано", text)
                self.assertNotIn("Telegram", text)
                self.assertIsNone(percent)

    def test_finished_run_ignores_leftover_progress_with_same_id(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            now = datetime.now().astimezone().isoformat()
            with patch.multiple(app, LOCK=root / "lock", PROGRESS=root / "progress", LAST_RUN=root / "last-run"):
                app.PROGRESS.write_text(json.dumps({"run_id": "finished", "percent": 99}), encoding="utf-8")
                app.LAST_RUN.write_text(json.dumps({"run_id": "finished", "code": 0, "scheduled": True,
                                                    "detail": "нових VOD немає", "finished_at": now}), encoding="utf-8")
                text, percent = app.run_status(None)
                self.assertTrue(text.startswith("Очікує"))
                self.assertIn("за розкладом", text)
                self.assertIn("нових VOD немає", text)
                self.assertIsNone(percent)

    def test_first_run_and_invalid_progress_do_not_break_status(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.multiple(app, LOCK=root / "lock", PROGRESS=root / "progress", LAST_RUN=root / "last-run"):
                self.assertEqual(app.run_status(None), ("Очікує · ще не запускалась", None))
                app.PROGRESS.write_text("[]", encoding="utf-8")
                app.LAST_RUN.write_text("broken", encoding="utf-8")
                with patch.object(app, "worker_running", return_value=True):
                    self.assertEqual(app.run_status(None), ("Архіватор зайнятий · даних про поточний прогрес немає", None))
                    app.PROGRESS.write_text('{"run_id":"active","message":"Split","percent":true,"updated_at":7}',
                                            encoding="utf-8")
                    self.assertEqual(app.run_status(None), ("Працює · Split", None))

    def test_worker_interrupt_leaves_dated_progress_without_a_result(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def interrupted(*, scheduled, failure_times):
                self.assertTrue(scheduled)
                core.report_progress("Нарізання для Telegram")
                raise KeyboardInterrupt
            with patch.multiple(core, LOCK_FILE=root / "lock", PROGRESS_FILE=root / "progress",
                                LAST_RUN_FILE=root / "last-run"), patch.object(core, "setup_logging"), \
                    patch.multiple(core, CLIENT_ID='id', CLIENT_SECRET='secret', TG_API_ID='123', TG_API_HASH='test',
                                   TG_CHANNEL='@fixture', STREAMER_LOGIN='streamer'), \
                    patch.object(core, "run_locked", side_effect=interrupted), \
                    patch.multiple(app, LOCK=root / "lock", PROGRESS=root / "progress", LAST_RUN=root / "last-run"):
                with self.assertRaises(KeyboardInterrupt):
                    core.main(scheduled=True)
                self.assertIsNone(core.active_run_id)
                self.assertFalse(core.LAST_RUN_FILE.exists())
                payload = app.read_run_json(core.PROGRESS_FILE)
                self.assertTrue(payload["run_id"])
                self.assertTrue(datetime.fromisoformat(payload["updated_at"]).tzinfo)
                self.assertIn("Перервано", app.run_status(None)[0])


if __name__ == "__main__":
    unittest.main()
