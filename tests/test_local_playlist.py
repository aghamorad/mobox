import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from fixer.local_playlist import MAX_BYTES, push_local_playlist
from fixer.tasks import Fixer, Plan

class LocalPlaylistTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "example list.m3u8"
        self.path.write_bytes(b"#EXTM3U\n# fixture only; no entries\n")
        self.sent = []
    def capture(self, path, remote):
        self.sent.append((path.read_bytes(), remote, path)); return True
    def test_explicit_and_opaque(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError):
            for _ in range(2):
                ok, remote = push_local_playlist(self.path, self.capture)
                self.assertTrue(ok)
                self.assertRegex(remote, r"^/sdcard/Download/MoBox-[a-f0-9]{32}\.m3u8$")
        self.assertNotEqual(self.sent[0][1], self.sent[1][1])
        self.assertEqual(self.sent[0][0], self.path.read_bytes())
        self.assertFalse(self.sent[0][2].exists())
    def test_url_or_unselected_refused(self):
        for name in ("", "file:///missing.m3u", "https://example.invalid/nonexistent.m3u"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                push_local_playlist(name, self.capture)
        self.assertEqual(self.sent, [])
    def test_link_or_missing_refused(self):
        link = self.root / "link.m3u"; link.symlink_to(self.path)
        for f in (link, self.root / "missing.m3u"):
            with self.assertRaises((ValueError, OSError)): push_local_playlist(f, self.capture)
        self.assertEqual(self.sent, [])
    def test_empty_large_wrong_extension_refused(self):
        for name, length in (("x.m3u",0),("big.m3u",MAX_BYTES+1),("no.txt",2)):
            f = self.root / name
            with f.open("wb") as s: s.truncate(length)
            with self.assertRaises(ValueError): push_local_playlist(f, self.capture)
        self.assertEqual(self.sent, [])
    def test_device_failure_surfaces(self):
        adb=Mock(); adb.push.return_value=False
        result=Fixer(adb,self.root).do_push_iptv(Plan(push_iptv=True,iptv_playlist=str(self.path)))
        self.assertFalse(result.ok); adb.push.assert_called_once()
    def test_installed_only_package_never_downloaded(self):
        adb=Mock(); adb.is_installed.return_value=False; adb.abis.return_value=[]
        with patch("fixer.tasks.fetch_apk",side_effect=AssertionError):
            for key in ("hume","mobox"):
                self.assertFalse(Fixer(adb,self.root).do_install([key])[0].ok)
            adb.is_installed.return_value=True
            self.assertTrue(Fixer(adb,self.root).do_install(["hume"])[0].ok)
