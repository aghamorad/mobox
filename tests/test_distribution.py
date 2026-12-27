import hashlib, plistlib, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from script.check_release_artifacts import validate
from fixer import updater

class DistributionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
    def put(self, legacy=False):
        names=["MoBox.apk", "MoBox-Mac-universal.zip"]
        if legacy:names+=["HumeLauncher-MoBox.apk","ZLT-X28.apk"]
        sums=[]
        for n in names:
            with ZipFile(self.d/n,"w") as z:
                if n.endswith(".apk"):
                    z.writestr("classes.dex",b"offline-test-not-installable")
                    z.writestr("AndroidManifest.xml",b"offline-fixture")
                else:
                    z.writestr("MoBox.app/Contents/Info.plist",plistlib.dumps({"CFBundleIdentifier":"com.morad.mobox"}))
            sums.append(hashlib.sha256((self.d/n).read_bytes()).hexdigest()+"  "+n)
        (self.d/"SHA256SUMS.txt").write_text("\n".join(sums)+"\n")
    def test_source_is_not_a_release_and_wrong_identity_rejected(self):
        with self.assertRaises(ValueError):validate(self.d)
        self.put();self.assertTrue(validate(self.d))
        (self.d/"extra.apk").touch()
        with self.assertRaises(ValueError):validate(self.d)
    def test_modified_bytes_rejected(self):
        self.put();(self.d/"MoBox.apk").write_bytes(b"fixture substitution")
        with self.assertRaisesRegex(ValueError,"digest"):validate(self.d)
    def test_legacy_pages_does_not_count_as_mobox_only(self):
        self.put(legacy=True)
        self.assertTrue(validate(self.d,True))
        with self.assertRaises(ValueError):validate(self.d)
    def test_duplicate_checksum_rejected(self):
        self.put();p=self.d/"SHA256SUMS.txt";s=p.read_text();p.write_text(s+s)
        with self.assertRaisesRegex(ValueError,"duplicate"):validate(self.d)
    def test_no_automatic_preview_git_switch(self):
        with patch("fixer.updater.get_local_commit",return_value="fixture"),patch("fixer.updater.subprocess.run",side_effect=AssertionError),patch("fixer.updater.urlopen",side_effect=AssertionError):
            self.assertFalse(updater.check_for_updates(self.d).update_available)
            self.assertFalse(updater.apply_update(self.d)[0])
    def test_no_device_or_tk_launch_from_cli_list_and_gui_alias(self):
        from fixer import __main__, gui
        with patch.object(sys,"argv",["mobox"]),patch.object(gui,"launch",return_value=0) as display:
            self.assertEqual(__main__.main(),0);display.assert_called_once()
