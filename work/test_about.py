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
