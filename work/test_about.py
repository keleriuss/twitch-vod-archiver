import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import about


class AboutTests(unittest.TestCase):
    def test_feedback_templates(self):
        for lang in ("uk", "en"):
            for kind in ("idea", "bug"):
                link = urlsplit(about.feedback_url(kind, lang, "1.1.0", 68))
                self.assertEqual((link.scheme, link.netloc, link.path),
                                 ("https", "github.com", "/keleriuss/twitch-vod-archiver/issues/new"))
                params = parse_qs(link.query)
                self.assertEqual(set(params), {"title", "body"})
                body = params["body"][0]
                self.assertIn("1.1.0", body)
                self.assertIn("збірка 68" if lang == "uk" else "build 68", body)
                self.assertEqual(body.count("### "), 4 if kind == "bug" else 3)
                self.assertNotIn("config.json", body)
                self.assertNotIn("tg.session", body)

    def test_localized_guides(self):
        self.assertTrue(about.guide_url("uk").endswith("/work/README.md"))
        self.assertTrue(about.guide_url("en").endswith("/work/GUIDE.en.md"))

    def release(self, tag="v1.10.0", **changes):
        return dict({"tag_name": tag, "draft": False, "prerelease": False}, **changes)

    def test_numeric_versions(self):
        self.assertEqual(about.parse_release(self.release(), "1.9.9").version, "1.10.0")
        for current in ("1.10.0", "1.11.0", "2.0.0"):
            self.assertIsNone(about.parse_release(self.release(), current))

    def test_invalid_or_unpublished_release(self):
        for data in [self.release(draft=True), self.release(prerelease=True), None, {},
                     self.release("r67"), self.release("v2.0.0-rc1"), self.release("v2.0.0/other")]:
            with self.assertRaises(ValueError):
                about.parse_release(data, "1.0.0")

    def test_platform_specific_downloads(self):
        for os_name, suffix in [("win32", "Windows-x64.zip"), ("linux", "Linux-x86_64.tar.gz")]:
            name = f"TwitchVODArchiver-v1.10.0-{suffix}"
            url = f"{about.REPO}/releases/download/v1.10.0/{name}"
            asset = {"name": name, "state": "uploaded", "browser_download_url": url}
            with patch.object(sys, "platform", os_name), patch("platform.machine", return_value="AMD64"):
                parsed = about.parse_release(self.release(assets=[asset]), "1.1.0")
                self.assertEqual(parsed.download, url)
                self.assertEqual(parsed.url, about.REPO + "/releases/tag/v1.10.0")
                asset["browser_download_url"] = "https://example.invalid/app"
                self.assertIsNone(about.parse_release(self.release(assets=[asset]), "1.1.0").download)

    def test_missing_package_leaves_release_link(self):
        result = about.parse_release(self.release(assets=[]), "1.0.0")
        self.assertIsNone(result.download)
        self.assertTrue(result.url.endswith("v1.10.0"))

    def test_localized_excerpt(self):
        text = "## Українська\r\n- **Приклад**\r\n## English\r\n- [Example](https://example.org)"
        self.assertEqual(about.summary(text, "uk"), "Приклад")
        self.assertEqual(about.summary(text, "en"), "Example")
        self.assertLessEqual(len(about.summary("abc " * 200, "en")), 136)

    @patch("about.requests.get")
    def test_manual_latest_request(self, get):
        get.return_value.status_code = 200
        get.return_value.json.return_value = self.release()
        self.assertTrue(about.check_update("1.0.0"))
        self.assertEqual(get.call_args.args[0], about.LATEST)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        self.assertIn("timeout", get.call_args.kwargs)

    @patch("about.requests.get")
    def test_failed_check_is_not_up_to_date(self, get):
        get.return_value.status_code = 403
        with self.assertRaises(ValueError):
            about.check_update("1.1.0")


class StartupChecks(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock
        import app
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        root_patch = patch.object(app, "ROOT", self.folder)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.ui = app.App.__new__(app.App)
        self.ui._installing = self.ui._update_pending = self.ui._startup_offer = False
        self.ui.root = Mock()
        self.ui.update_notice = Mock()
        self.ui._render_update = Mock()
        self.release = about.Release("1.2.0", "", "https://github.com/test", "sha256:" + "0"*64, 123)
        worker = patch("app.threading.Thread", side_effect=lambda target, daemon: Mock(start=target))
        worker.start()
        self.addCleanup(worker.stop)

    def finish(self):
        self.ui.root.after.call_args.args[1]()

    def test_rolling_day_and_clock_changes(self):
        with patch("about.time.time", side_effect=[1000, 87399.8, 87400, 300]):
            self.assertTrue(about.claim_startup_check(self.folder))
            self.assertFalse(about.claim_startup_check(self.folder))
            self.assertTrue(about.claim_startup_check(self.folder))
            self.assertTrue(about.claim_startup_check(self.folder))

    def test_broken_marker_and_unwritable_directory(self):
        stamp = self.folder / ".update-check"
        stamp.write_text("broken")
        self.assertTrue(about.claim_startup_check(self.folder))
        self.assertFalse(about.claim_startup_check(self.folder / "missing"))

    @patch("about.check_update")
    def test_offline_is_silent_and_counts_as_an_attempt(self, check):
        check.side_effect = OSError("offline")
        self.ui._startup_update()
        self.finish()
        self.ui._startup_update()
        self.ui._render_update.assert_not_called()
        self.assertFalse(self.ui._startup_offer)
        check.assert_called_once()
        self.ui._check_update()
        self.finish()
        self.assertIs(self.ui._update_result, False)
        self.assertEqual(check.call_count, 2)

    @patch("about.check_update", return_value=None)
    def test_no_new_version_no_notification(self, check):
        self.ui._startup_update()
        self.finish()
        self.ui._render_update.assert_not_called()
        self.assertFalse(self.ui._startup_offer)
        self.assertFalse(self.ui._update_pending)

    @patch("app.updater.portable", return_value=True)
    @patch("about.check_update")
    def test_offer_is_optional_and_later_retains_manual_install(self, check, portable):
        check.return_value = self.release
        self.ui._startup_update()
        self.finish()
        self.assertTrue(self.ui._startup_offer)
        self.assertFalse(self.ui._installing)
        self.ui._dismiss_update()
        self.assertFalse(self.ui._startup_offer)
        self.assertIs(self.ui._update_result, self.release)
        import app
        if not app.WINDOWS:
            self.ui.update_notice.pack_forget.assert_called_once()

    @patch("app.updater.portable", return_value=True)
    @patch("about.check_update")
    def test_incomplete_asset_cannot_offer_an_install(self, check, portable):
        check.return_value = about.Release("1.2.0", "", "https://github.com/test")
        self.ui._startup_update()
        self.finish()
        self.assertFalse(self.ui._startup_offer)

    @patch("about.check_update")
    def test_manual_joins_running_startup_check(self, check):
        check.return_value = self.release
        self.ui._startup_update()
        self.ui._check_update()
        self.finish()
        self.assertIs(self.ui._update_result, self.release)
        self.assertFalse(self.ui._startup_offer)
        check.assert_called_once()

    @patch("about.check_update", return_value=None)
    def test_manual_check_before_startup_timer(self, check):
        self.ui._check_update()
        self.finish()
        self.ui._startup_update()
        check.assert_called_once()
