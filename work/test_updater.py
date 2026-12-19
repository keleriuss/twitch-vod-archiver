import hashlib
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import about
import updater as u


class PortableUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = u._workdir(self.root, 'a' * 32)
        self.work.mkdir()
        self.stage = self.work / "incoming"

    def package(self, extras=()):
        f = self.work / "archive.zip"
        with zipfile.ZipFile(f, "w") as z:
            for path in ("TwitchVODArchiver.exe", "bin/ffmpeg.exe", "bin/ffprobe.exe",
                         "_internal/main.dll", "licenses/package", "LICENSE", "README.md", "GUIDE.en.md"):
                z.writestr(u.NAME + "/" + path, b"program")
            for path in extras:
                z.writestr(path, b"invalid")
        return f

    def transaction(self):
        for folder, label in ((self.root, "old"), (self.stage, "new")):
            folder.mkdir(exist_ok=True)
            (folder / u.EXE).write_text(label)
            (folder / "_internal").mkdir()
            (folder / "_internal" / "library").write_text(label)
            (folder / "bin").mkdir()
        for name in (*u.PRIVATE, "cookies.txt", "requests/queue.stopped", "requests/vod.json",
                     "downloads/work", "archive/clip", "personal.txt"):
            p = self.root / name
            p.parent.mkdir(exist_ok=True)
            p.write_text("original")
            self.addCleanup(self.assert_data, p)

    def assert_data(self, p):
        self.assertEqual(p.read_text(), "original")

    def test_previous_public_version_is_not_an_update(self):
        for t in ["v1.0.0", "v1.1.0"]:
            self.assertIsNone(about.parse_release(dict(tag_name=t, draft=False, prerelease=False), "1.1.0"))

    def test_download_with_digest(self):
        raw = b"zip contents"
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        response = Mock(url="https://release-assets.githubusercontent.com/test")
        response.iter_content.return_value = [raw[:3], raw[3:]]
        url = about.REPO + "/releases/download/v1.2.0/test.zip"
        payload = about.Release("1.2.0", "", url, digest, len(raw))
        dest = self.work / "zip"
        with patch("updater.requests.get") as get:
            get.return_value.__enter__.return_value = response
            u._download(payload, dest, Mock())
        self.assertEqual(dest.read_bytes(), raw)

    def test_bad_download_never_replaces_data(self):
        response = Mock(url="https://release-assets.githubusercontent.com/file")
        response.iter_content.return_value = [b"broken"]
        with patch("updater.requests.get") as get:
            get.return_value.__enter__.return_value = response
            for digest, size in [(None, 6), ("sha256:" + "0"*64, 6), ("sha256:" + "0"*64, 4)]:
                with self.assertRaises(u.UpdateError):
                    u.prepare(self.root, about.Release("1.2.0", "", "test", digest, size), Mock())
        self.assertEqual(list(self.root.iterdir()), [self.work])

    def test_release_archive(self):
        u.unpack(self.package(), self.stage, True)
        self.assertTrue((self.stage / "bin" / "ffprobe.exe").is_file())

    def test_zip_rejects_user_data_and_unsafe_paths(self):
        for i, path in enumerate(("config.json", "tg.session", "requests/queue.stopped", "state.json",
                                  "bin/../config.json", "_internal/a:b", "bin/..\\state.json",
                                  "bin/CON", "/windows")):
            with self.subTest(path=path), self.assertRaises(u.UpdateError):
                u.unpack(self.package([u.NAME + "/" + path]), self.root / str(i), True)

    def test_tar_rejects_external_links(self):
        archive = self.work / "linux.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            link = tarfile.TarInfo(u.NAME + "/_internal/link")
            link.type = tarfile.SYMTYPE
            link.linkname = "../../tg.session"
            tar.addfile(link)
        with self.assertRaises(u.UpdateError):
            u.unpack(archive, self.stage, False)

    def test_installs_program_and_preserves_queue(self):
        self.transaction()
        u.replace_program(self.root, self.work, lambda: None)
        self.assertEqual((self.root / u.EXE).read_text(), "new")
        self.assertEqual((self.work / "previous" / u.EXE).read_text(), "old")
        self.assertEqual((self.work / "data-backup" / "tg.session").read_text(), "original")

    def test_rolls_back_when_startup_fails(self):
        self.transaction()
        with self.assertRaises(OSError):
            u.replace_program(self.root, self.work, Mock(side_effect=OSError("failed startup")))
        self.assertEqual((self.root / u.EXE).read_text(), "old")
        self.assertEqual((self.root / "_internal" / "library").read_text(), "old")

    def test_rolls_back_partial_swap(self):
        self.transaction()
        move = u._move
        def fail_one(src, dst):
            if src == self.stage / u.EXE:
                raise PermissionError()
            move(src, dst)
        with patch("updater._move", fail_one), self.assertRaises(PermissionError):
            u.replace_program(self.root, self.work, self.fail)
        self.assertEqual((self.root / u.EXE).read_text(), "old")
        self.assertEqual((self.root / "_internal" / "library").read_text(), "old")

    def test_running_instances_prevent_update(self):
        with u.session(self.root), u.session(self.root):
            with self.assertRaises(OSError):
                u.session(self.root, exclusive=True, timeout=0)
        with u.session(self.root, exclusive=True, timeout=0):
            with self.assertRaises(OSError):
                u.session(self.root, timeout=0)

    def test_staged_config_is_refused(self):
        self.transaction()
        (self.stage / "config.json").write_text("overwrite")
        with self.assertRaises(u.UpdateError):
            u.replace_program(self.root, self.work, self.fail)
        self.assertEqual((self.root / u.EXE).read_text(), "old")

    def test_rejects_invalid_handoff_path(self):
        with self.assertRaises(u.UpdateError):
            u.cleanup(self.root, "../other")
