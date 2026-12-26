"""Desktop pipe updates without a native host, files or network."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from desktop_bridge import Desktop


class BridgeUpdates(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('ui_language.language', 'uk'))
        self.messages = []
        self.bridge = Desktop.__new__(Desktop)
        self.bridge.send = self.messages.append
        self.bridge.last, self.bridge.ids, self.bridge.last_list = {}, {}, None
        self.bridge.thumb_keys = set()
        values = dict(ARCHIVE_DIR='archive', TG_CHANNEL='@current', VOD_QUALITY='720p')
        self.ui = self.bridge.u = SimpleNamespace(
            language='uk', table=SimpleNamespace(), _now_key=None,
            active_display=None, paused_display=None, pending_requests=(),
            vars={k: Mock(get=Mock(return_value=v)) for k, v in values.items()},
            _collect=lambda: {'ARCHIVE_MODE': 'disk'}, log_text='', log_file_id=None)

    def library(self, entries):
        self.ui.state_snapshot = {'seen': entries}
        self.ui.table.rows = {k: ('', k, v['status'], None, '—') for k, v in entries.items()}
        self.bridge.library()

    def test_sent_destinations_are_historical_even_after_disk_retry(self):
        entries = {
            '1': dict(status='ok', archive_mode='disk', original_path='one.mp4', telegram_peer_id=-100123),
            '2': dict(status='ok'),
            '3': dict(status='clip_sent'),
            '4': dict(status='queued', archive_mode='telegram'),
            '5': dict(status='local', original_path='five.mp4'),
            '6': dict(status='queued', archive_mode='disk', telegram_done=True, telegram_peer_id=-100456),
        }
        self.library(entries)
        both, legacy, clip, queued, local, restoring = self.messages.pop()['records']
        self.assertTrue(both['disk'] and both['tg'] and both['file'])
        self.assertEqual((both['target'], both['folder']), ('-100123', 'one.mp4'))
        for row in (legacy, clip):
            self.assertTrue(row['tg'])
            self.assertFalse(row['disk'])
            self.assertEqual(row['target'], 'Канал невідомий')
        self.assertEqual(queued['target'], '@current')
        self.assertFalse(local['tg'])
        self.assertTrue(restoring['tg'] and restoring['disk'])
        self.assertEqual(restoring['target'], '-100456')
        self.ui.vars['TG_CHANNEL'].get.return_value = '@changed'
        self.bridge.library()
        self.assertNotIn(both['id'], [r['id'] for r in self.messages.pop()['recordsPatch']['upsert']])
        with patch('ui_language.language', 'en'):
            self.ui.language = 'en'
            self.bridge.library()
            self.assertEqual(self.messages.pop()['records'][1]['target'], 'Unknown channel')

    def test_only_changed_rows_are_formatted_and_sent(self):
        entries = {str(i): dict(status='queued') for i in range(200)}
        self.library(entries)
        first = self.messages.pop()['records']
        self.bridge.thumb_keys.add((first[0]['id'], 'pending.mp4'))
        with patch('desktop_bridge.duration_text', return_value='') as duration:
            self.library({k: v.copy() for k, v in entries.items()})
            self.assertEqual(self.messages, [])
            entries['42'] = dict(status='failed', error='x')
            self.library(entries)
            duration.assert_called_once()
        delta = self.messages.pop()['recordsPatch']
        self.assertNotIn('order', delta)
        self.assertEqual([(r['id'], r['state']) for r in delta['upsert']], [(first[42]['id'], 'error')])
        self.assertTrue(self.bridge.thumb_keys)
        self.library({'999': dict(status='queued'), '42': entries['42']})
        delta = self.messages.pop()['recordsPatch']
        self.assertEqual(len(delta['removed']), 199)
        self.assertEqual(delta['order'], [delta['upsert'][0]['id'], first[42]['id']])
        self.library({})
        self.assertEqual(self.messages.pop()['recordsPatch']['order'], [])

    def log(self, text, inode=1, skipped=0):
        self.ui.log_text = text
        self.ui.log_file_id = (1, inode, skipped + len(text.encode()), 0)
        self.bridge.logs()

    def test_log_append_and_sliding_utf8_window(self):
        one = '12:00:01 INFO перший\r\ncontinued\r\n'
        two = '12:00:02,123 WARNING другий\r\n'
        three = '12:00:03 ERROR третій\r\nmore\r\n'
        self.log(one)
        self.assertEqual(self.messages.pop()['logs'][0][2], 'перший\ncontinued')
        self.log(one)
        self.assertFalse(self.messages)
        self.log(one + two)
        self.assertEqual(self.messages.pop()['logsPatch'], {'prepend': [['12:00:02', 'warn', 'другий']], 'drop': 0})
        self.log(two + three, skipped=len(one.encode()))
        self.assertEqual(self.messages.pop()['logsPatch'], {'prepend': [['12:00:03', 'error', 'третій\nmore']], 'drop': 1})

    def test_full_log_after_rotation_truncation_continuation_or_language_change(self):
        line = '12:00:00 INFO start\n'
        self.log(line)
        self.log(line + 'continued\n')
        self.assertEqual(self.messages.pop()['logs'][0][2], 'start\ncontinued')
        self.log(line)
        self.assertIn('logs', self.messages.pop())
        self.log(line + line, inode=2)
        self.assertEqual(len(self.messages.pop()['logs']), 2)
        self.ui.language = 'en'
        self.log(line + line, inode=2)
        self.assertEqual(len(self.messages.pop()['logs']), 2)
        self.log('', inode=2)
        self.assertEqual(self.messages.pop(), {'logs': []})
