import ctypes as ct
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import app
import private_settings


class SettingsChecks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = self.root / "config.json"
        self.session = self.root / "tg.session"
        self.data = {**app.DEFAULTS, "ARCHIVE_DIR": str(self.root / "archive"), "STREAMER_LOGIN": "fixture",
                     "language": "uk", "TWITCH_CLIENT_ID": "fixture-id",
                     "TWITCH_CLIENT_SECRET": "fake-secret-123", "TG_API_ID": "123",
                     "TG_API_HASH": "fake-api-hash", "TG_PHONE": "+00000000000", "TG_CHANNEL": "@fixture"}
        self.core = SimpleNamespace(main=Mock(return_value=0))
        for setting in (patch.multiple(app, ROOT=self.root, CONFIG=self.config, STATE=self.root / "state.json"),
                        patch.dict(sys.modules, {"archiver_core": self.core}), patch.object(sys, "argv", ["app.py"]),
                        patch.dict(os.environ, dict.fromkeys(app.PRIVATE_FIELDS, "inherited-fixture")),
                        patch("ui_language.language", "uk"), patch("ui_language.system_language", return_value="uk")):
            setting.start()
            self.addCleanup(setting.stop)

    def test_linux_plaintext_and_foreign_protected_settings(self):
        with patch.object(app, "WINDOWS", False):
            app.save_config(self.data)
            self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), self.data)
            self.assertEqual(app.read_config(), self.data)
            foreign = '{"TG_PHONE":{"dpapi":"AAAA"}}'
            self.config.write_text(foreign, encoding="utf-8")
            with self.assertRaisesRegex(OSError, "Windows"):
                app.save_config(self.data)
            self.assertEqual(self.config.read_text(encoding="utf-8"), foreign)

    def test_connection_help_in_both_languages(self):
        help_ui = app.connection_help
        self.assertEqual(set(help_ui.HINTS), {*app.TWITCH_DISCOVERY_FIELDS, "TWITCH_COOKIES",
                                             "TG_PHONE", "TG_API_ID", "TG_API_HASH", "TG_CHANNEL"})
        for lang in ("uk", "en"):
            app.select_language(lang)
            for key in help_ui.HINTS:
                self.assertEqual(any("А" <= c <= "я" for c in help_ui.hint(key)), lang == "uk")
            for site in help_ui.SITES:
                intro, *steps, warning = help_ui.guide(site)
                self.assertEqual(len(steps), 5)
                self.assertTrue(intro and warning)
                self.assertEqual("ключі" in app.tr("Де отримати ключі?"), lang == "uk")

    def test_publishing_channels_only(self):
        def dialog(name, **props):
            return SimpleNamespace(name=name, entity=SimpleNamespace(**props), id=-100123)
        rights = SimpleNamespace(post_messages=True)
        dialogs = [dialog("User"), dialog("Group", broadcast=False, creator=True),
                   dialog("Private", broadcast=True, creator=True),
                   dialog("Public", broadcast=True, username="example", admin_rights=rights),
                   dialog("Reader", broadcast=True, admin_rights=SimpleNamespace(post_messages=False)),
                   dialog("Left", broadcast=True, left=True, creator=True)]
        self.assertEqual(app.connection_help.publishing_channels(dialogs),
                         [("Private", "", "-100123"), ("Public", "@example", "-100123")])

    def telegram_window(self):
        window = Mock(telegram_busy=False, vars={"TG_CHANNEL": Mock()})
        window._collect.return_value = self.data
        window.root.after.side_effect = lambda delay, callback: callback()
        self.client = AsyncMock()
        self.client.get_dialogs.return_value = [SimpleNamespace(name="Test", id=-100456,
                                              entity=SimpleNamespace(broadcast=True, creator=True))]
        self.enterContext(patch.dict(sys.modules, {"telethon": SimpleNamespace(TelegramClient=Mock(return_value=self.client))}))
        self.enterContext(patch.object(app, "worker_running", return_value=False))
        self.enterContext(patch.object(app.threading, "Thread", side_effect=lambda target, daemon: SimpleNamespace(start=target)))
        self.dialog = self.enterContext(patch.object(app, "ChannelDialog"))
        self.dialog.return_value.result = "-100456"
        return window

    def test_first_sign_in_before_channel_selection(self):
        self.data["TG_CHANNEL"] = ""
        self.assertIsNotNone(app.validate(self.data))
        window = self.telegram_window()
        window._save.side_effect = lambda: window.vars["TG_CHANNEL"].set.assert_called_once_with("-100456")
        app.App._login(window)
        self.client.start.assert_awaited_once()
        self.client.disconnect.assert_awaited_once()
        window._save.assert_called_once()
        self.assertFalse(window.telegram_busy)
        self.assertIsNotNone(app.validate(self.data))

    def test_choose_channel_needs_session_and_never_starts_login(self):
        window = self.telegram_window()
        app.App._login(window, choose=True)
        self.assertFalse(self.session.exists())
        self.client.connect.assert_not_awaited()
        self.session.touch()
        self.client.is_user_authorized.return_value = False
        app.App._login(window, choose=True)
        self.client.get_dialogs.assert_not_awaited()
        self.client.disconnect.assert_awaited_once()
        self.client.start.assert_not_awaited()
        window.vars["TG_CHANNEL"].set.assert_not_called()

    def test_cancel_empty_list_and_edited_credentials_preserve_destination(self):
        window = self.telegram_window()
        self.session.touch()
        self.client.is_user_authorized.return_value = True
        self.dialog.return_value.result = None
        app.App._login(window, choose=True)
        self.dialog.assert_called_once()
        self.dialog.return_value.result = "-100456"
        window._collect.side_effect = [self.data, {**self.data, "TG_CHANNEL": "@changed"}, self.data, self.data]
        app.App._login(window, choose=True)
        self.client.get_dialogs.return_value = []
        app.App._login(window, choose=True)
        self.dialog.assert_called_once()
        window.vars["TG_CHANNEL"].set.assert_not_called()
        window._save.assert_not_called()
        self.client.start.assert_not_awaited()

    def test_damaged_settings_never_fall_back_to_empty_config(self):
        self.assertEqual(app.read_config(), {})
        for raw in ('{', '[]', '{"TG_PHONE":{"dpapi":"!"}}', '{"TG_API_HASH":{}}',
                    '{"TG_PHONE":{"dpapi":null}}', '{"TWITCH_CLIENT_SECRET":{"dpapi":"AAAA"}}'):
            with self.subTest(raw=raw):
                self.config.write_text(raw, encoding="utf-8")
                with self.assertRaisesRegex(OSError, "config.json"):
                    app.read_config()
                with self.assertRaisesRegex(OSError, "config.json"):
                    app.save_config({"theme": "light"})
                self.assertEqual(self.config.read_text(encoding="utf-8"), raw)

    def test_broken_config_stops_gui_before_form_creation(self):
        self.config.write_text('{"TG_API_HASH":{"dpapi":"!!!"}}', encoding="utf-8")
        with patch.object(app.tk, "Tk") as root, patch.object(app.messagebox, "showerror") as notice, \
                patch.object(app, "WINDOWS", False), self.assertRaises(SystemExit) as stopped:
            app.App()
        self.assertEqual(stopped.exception.code, 2)
        root.assert_not_called()
        self.assertIn("config.json", notice.call_args.args[1])

    def test_already_open_form_cannot_overwrite_unreadable_config(self):
        original = b'{"TG_API_HASH":{"dpapi":"!!!"}}'
        self.config.write_bytes(original)
        window = Mock()
        window._collect.return_value = self.data
        self.assertFalse(app.App._save(window))
        self.assertIn("config.json", window._notice.call_args.args[1])
        self.assertEqual(self.config.read_bytes(), original)

    def test_failed_decryption_uses_worker_error_path_and_clears_old_secrets(self):
        self.config.write_text('{"TG_API_HASH":{"dpapi":"not-ciphertext"}}', encoding="utf-8")
        self.core.CLIENT_SECRET = self.core.TG_API_HASH = "stale-fixture"
        self.core.main.return_value = 2
        for scheduled in (False, True):
            self.assertEqual(app.run_once(scheduled=scheduled), 2)
            kwargs = self.core.main.call_args.kwargs
            self.assertEqual(kwargs["scheduled"], scheduled)
            self.assertIn("config.json", kwargs["configuration_error"])
            self.assertNotIn("not-ciphertext", kwargs["configuration_error"])
            self.assertIsNone(self.core.CLIENT_SECRET)
            self.assertIsNone(self.core.TG_API_HASH)
            self.assertTrue(set(app.PRIVATE_FIELDS).isdisjoint(os.environ))
        self.assertFalse(self.session.exists())

    def test_worker_only_passes_credentials_in_memory(self):
        app.save_config(self.data)
        self.assertEqual(app.run_once(scheduled=True), 0)
        self.core.main.assert_called_once_with(scheduled=True, configuration_error=None)
        self.assertEqual(self.core.CLIENT_SECRET, self.data["TWITCH_CLIENT_SECRET"])
        self.assertEqual(self.core.TG_API_HASH, self.data["TG_API_HASH"])
        self.assertFalse(hasattr(self.core, "TG_PHONE"))
        self.assertTrue(set(app.PRIVATE_FIELDS).isdisjoint(os.environ))
        self.assertEqual(os.environ["TG_API_ID"], "123")
        self.assertFalse(self.session.exists())

    def test_core_validates_injected_credentials_and_records_decryption_failure(self):
        app.save_config(self.data)
        app.prepare_environment(self.data)
        # Import the real worker only after pointing all of its paths at this fixture.
        del sys.modules["archiver_core"]
        import archiver_core as core
        self.assertEqual(core.BASE_DIR, self.root)
        with patch.object(core, "setup_logging"), patch.object(core, "log"), \
                patch.object(core, "run_locked", return_value=(0, None)) as work, \
                patch.object(core, "send_run_alert", new_callable=AsyncMock) as alert:
            self.assertEqual(app.run_once(scheduled=True), 0)
            work.assert_called_once_with(scheduled=True)
            self.config.write_text('{"TG_API_HASH":{"dpapi":"!!!"}}', encoding="utf-8")
            self.assertEqual(app.run_once(scheduled=True), 2)
            work.assert_called_once()
            alert.assert_not_awaited()
        result = json.loads((self.root / "last-run.json").read_text(encoding="utf-8"))
        self.assertEqual(result["code"], 2)
        self.assertTrue(result["scheduled"])
        self.assertIn("config.json", result["detail"])
        self.assertFalse(self.session.exists())

    def test_invalid_twitch_settings_keep_telegram_alert_credentials(self):
        app.save_config({**self.data, "TWITCH_CLIENT_SECRET": "", "PART_TARGET_MB": "invalid"})
        app.run_once(scheduled=True)
        self.assertTrue(self.core.main.call_args.kwargs["configuration_error"])
        self.assertEqual(self.core.TG_API_HASH, self.data["TG_API_HASH"])
        self.assertIsNone(self.core.CLIENT_SECRET)
        self.assertTrue(set(app.PRIVATE_FIELDS).isdisjoint(os.environ))
        self.assertEqual(os.environ["PART_TARGET_MB"], app.DEFAULTS["PART_TARGET_MB"])

    @unittest.skipUnless(app.WINDOWS, "Windows DPAPI")
    def test_legacy_settings_reprotected_on_each_save_without_mutation(self):
        legacy = {**self.data, "TG_API_HASH": "тест-хеш", "future_option": 7, "VOD_TRACK": "YES"}
        self.config.write_text(json.dumps(legacy), encoding="utf-8")
        data = app.read_config()
        expected = {**legacy, "VOD_TRACK": "true"}
        self.assertEqual(data, expected)
        app.save_config(data)
        raw = self.config.read_text(encoding="utf-8")
        first = json.loads(raw)
        self.assertEqual(data, expected)
        self.assertEqual(app.read_config(), expected)
        app.save_config({**app.read_config(), "theme": "dark"})
        second = json.loads(self.config.read_text(encoding="utf-8"))
        for key in app.PRIVATE_FIELDS:
            self.assertNotIn(expected[key], raw)
            self.assertNotEqual(first[key]["dpapi"], second[key]["dpapi"])
        second["TG_PHONE"] = first["TG_API_HASH"]
        self.config.write_text(json.dumps(second), encoding="utf-8")
        with self.assertRaisesRegex(OSError, "Windows"):
            app.read_config()
        with self.assertRaises(OSError):
            app.save_config(expected)
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), second)

    @unittest.skipUnless(app.WINDOWS, "Windows DPAPI")
    def test_encryption_or_replace_failure_preserves_old_file(self):
        app.save_config({"TG_PHONE": "", "language": "uk"})
        original = self.config.read_bytes()
        for failure in (patch.object(private_settings, "protect", side_effect=OSError("failure")),
                        patch.object(os, "replace", side_effect=PermissionError("busy"))):
            with failure, self.assertRaises(OSError):
                app.save_config(self.data)
            self.assertEqual(self.config.read_bytes(), original)
            self.assertEqual(list(self.root.iterdir()), [self.config])

    def assert_private_session(self):
        # GetFileSecurity returns a self-relative descriptor. Inspect the persisted ACL, not the setter.
        advapi = ct.WinDLL("advapi32")
        descriptor = ct.create_string_buffer(4096)
        size = ct.c_ulong()
        self.assertTrue(advapi.GetFileSecurityW(str(self.session), 4, descriptor, len(descriptor), ct.byref(size)))
        control, offset = struct.unpack_from("<2xH12xI", descriptor)
        self.assertTrue(control & 0x1000)  # SE_DACL_PROTECTED
        self.assertNotEqual(offset, 0)
        count, kind, flags, mask = struct.unpack_from("<4xH2xBB2xI", descriptor, offset)
        self.assertEqual((count, kind, flags, mask), (1, 0, 0, 0x1F01FF))
        user = ct.create_string_buffer(256)
        self.assertTrue(advapi.GetTokenInformation(ct.c_void_p(-4), 1, user, len(user), ct.byref(size)))
        self.assertTrue(advapi.EqualSid(ct.byref(descriptor, offset + 16), ct.c_void_p.from_buffer(user)))

    @unittest.skipUnless(app.WINDOWS, "Windows ACL")
    def test_missing_new_and_existing_sessions(self):
        self.assertFalse(private_settings.restrict_session(self.session))
        self.assertFalse(self.session.exists())
        self.assertTrue(private_settings.restrict_session(str(self.session), create=True))
        self.assert_private_session()
        self.session.unlink()
        self.session.write_bytes(b"fixture-session")
        app.save_config(self.data)
        app.run_once()
        self.assert_private_session()
        self.assertEqual(self.session.read_bytes(), b"fixture-session")

    @unittest.skipUnless(app.WINDOWS, "Windows ACL")
    def test_login_protects_file_before_client_and_stops_on_acl_failure(self):
        window = Mock(telegram_busy=False)
        window._collect.return_value = self.data
        window.root.after.side_effect = lambda delay, callback: callback()
        client = AsyncMock()
        def new_client(*args):
            self.assert_private_session()
            return client
        telegram = SimpleNamespace(TelegramClient=Mock(side_effect=new_client))
        with patch.dict(sys.modules, {"telethon": telegram}), patch.object(app, "worker_running", return_value=False), \
                patch.object(app.threading, "Thread", side_effect=lambda target, daemon: SimpleNamespace(start=target)):
            app.App._login(window)
            client.start.assert_awaited_once()
            self.assertTrue(set(app.PRIVATE_FIELDS).isdisjoint(os.environ))
            with patch.object(private_settings, "_secure_file", side_effect=PermissionError):
                app.App._login(window)
                app.save_config(self.data)
                app.run_once(scheduled=True)
            telegram.TelegramClient.assert_called_once()
            self.assertIn("tg.session", window._notice.call_args.args[1])
            self.assertIn("tg.session", self.core.main.call_args.kwargs["configuration_error"])
            self.assertIsNone(self.core.TG_API_HASH)

    @unittest.skipUnless(app.WINDOWS, "Windows ACL and DPAPI")
    def test_migration_stages_private_session_and_preserves_existing_files(self):
        source = self.root / "fixture"
        source.mkdir()
        (source / "tg.session").write_bytes(b"session-fixture")
        (source / "run.bat").write_text("set TG_API_HASH=imported-fixture\n", encoding="utf-8")
        window = Mock()
        window._collect.return_value = self.data
        window.vars = {"TG_API_HASH": Mock()}
        with patch.object(app.filedialog, "askdirectory", return_value=str(source)):
            self.config.write_text('{"TG_PHONE":{"dpapi":"!"}}', encoding="utf-8")
            app.App._migrate_from_folder(window)
            self.assertFalse(self.session.exists())
            self.assertIn("config.json", window._notice.call_args.args[1])
            self.config.unlink()
            with patch.object(app.shutil, "copyfileobj", side_effect=OSError("copy failed")):
                app.App._migrate_from_folder(window)
            self.assertFalse(self.session.exists())
            self.assertFalse(self.config.exists())
            app.App._migrate_from_folder(window)
            self.assert_private_session()
            self.assertEqual(app.read_config()["TG_API_HASH"], "imported-fixture")
            self.assertNotIn("imported-fixture", self.config.read_text(encoding="utf-8"))
            (source / "tg.session").write_bytes(b"do-not-import")
            app.App._migrate_from_folder(window)
            self.assertEqual(self.session.read_bytes(), b"session-fixture")
            self.assert_private_session()
