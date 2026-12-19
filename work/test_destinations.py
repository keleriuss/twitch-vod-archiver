import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import archiver_core as core


class DestinationTests(unittest.TestCase):
    def test_queue_modes_survive_pause_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(core, 'save_state'), patch.object(core, 'REQUEST_DIR', Path(tmp)):
            state = {'seen': {}, 'primed': True}
            for num, mode in enumerate(('disk', 'telegram', 'both'), 123):
                (Path(tmp) / f'{num}.json').write_text(json.dumps({'archive_mode': mode, 'unmute': True}), encoding='utf-8')
            jobs = core.merge_queue(state, [], False)
            self.assertEqual(len(jobs), 3)
            for num, mode in enumerate(('disk', 'telegram', 'both'), 123):
                entry = state['seen'][str(num)]
                self.assertEqual(core.destination_for(str(num), entry), mode)
                self.assertEqual(entry['stream_options'], {'unmute': True})
                entry['status'] = 'paused'
                (Path(tmp) / f'{num}.json').write_text('{"resume_paused":true}', encoding='utf-8')
                core.merge_queue(state, [], False)
                self.assertEqual(entry['status'], 'queued')
                self.assertEqual(core.destination_for(str(num), entry), mode)

    def test_sequential_worker_restores_default_including_after_error(self):
        async def recording(*args, **kwargs):
            if core.ARCHIVE_MODE == 'telegram':
                raise RuntimeError('delivery failure')
            return core.ARCHIVE_MODE

        with tempfile.TemporaryDirectory() as tmp, patch.object(core, 'ARCHIVE_MODE', 'both'), \
                patch.object(core, 'ARCHIVE_DIR', Path(tmp) / 'archive'), \
                patch.object(core, 'DOWNLOAD_DIR', Path(tmp) / 'downloads'), \
                patch.object(core, 'process_recording', recording):
            for mode in ('disk', 'telegram', 'both'):
                job = core.process_vod(None, {'id': '123'}, {'archive_mode': mode}, {})
                if mode == 'telegram':
                    with self.assertRaisesRegex(RuntimeError, 'delivery failure'):
                        asyncio.run(job)
                else:
                    self.assertEqual(asyncio.run(job), mode)
                self.assertEqual(core.ARCHIVE_MODE, 'both')
            self.assertEqual(core.destination_for('file_abc', {}), 'telegram')
            self.assertEqual(core.destination_for('123', {}), 'both')
