"""Private synthetic signed bundles. Never invoke open on a real app or change an installation."""
import importlib.util
import os
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import tempfile
import unittest
import zipfile

spec=importlib.util.spec_from_file_location('up',Path(__file__).resolve().parents[1]/'Resources/update_helper.py')
up=importlib.util.module_from_spec(spec); spec.loader.exec_module(up)

def bundle(root,version):
    app=root/"MoBox.app"; exe=app/"Contents/MacOS/MoBox"
    exe.parent.mkdir(parents=True)
    shutil.copyfile("/bin/echo",exe); exe.chmod(0o755)
    with (app/"Contents/Info.plist").open("xb") as f:
        plistlib.dump({"CFBundleIdentifier":"com.morad.mobox","CFBundlePackageType":"APPL",
                       "CFBundleExecutable":"MoBox","CFBundleShortVersionString":version},f)
    subprocess.run(["/usr/bin/codesign","--force","--sign","-",str(app)],check=True,capture_output=True)
    return app

class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name).resolve()
        self.target=bundle(self.base,"1.0")
        src=bundle(self.base/"new","2.0")
        self.zip=self.base/"release.zip"
        subprocess.run(["/usr/bin/ditto","-c","-k","--keepParent",str(src),str(self.zip)],check=True)
        self.stage=self.base/".MoBox-update-test";self.stage.mkdir(mode=0o700)
    def tearDown(self): self.temp.cleanup()
    def prepare(self): up.prepare(self.zip,self.target,self.stage,"2.0")
    def test_swap_preserves_original(self):
        old=up.identity(self.target); self.prepare()
        called=[]; up.apply(self.target,self.stage,0,called.append)
        self.assertEqual(called,[self.target]); self.assertEqual(up.identity(self.stage/"MoBox.app"),old)
        self.assertTrue(up.identity(self.target,"2.0"))
    def test_rejected_open_rolls_back(self):
        old=up.identity(self.target); self.prepare()
        with self.assertRaises(RuntimeError): up.apply(self.target,self.stage,0,lambda _: (_ for _ in ()).throw(RuntimeError()))
        self.assertEqual(up.identity(self.target),old)
    def test_running_pid_refuses_swap(self):
        self.prepare()
        with self.assertRaises(ValueError): up.apply(self.target,self.stage,os.getpid(),lambda _:None,timeout=.01)
        self.assertTrue(up.identity(self.target,"1.0"))
    def test_new_target_refused(self):
        self.prepare(); original=self.base/"saved"; self.target.rename(original); bundle(self.base,"1.0")
        with self.assertRaises(ValueError): up.apply(self.target,self.stage,0,lambda _:None)
        self.assertTrue(up.identity(self.target,"1.0"))
    def test_wrong_version_rejected(self):
        with self.assertRaises(ValueError): up.prepare(self.zip,self.target,self.stage,"2.1")
        self.assertTrue(up.identity(self.target,"1.0"))
    def test_archive_shape(self):
        for name in ("../outside", "Wrong.app/Contents/MacOS/MoBox","MoBox.app/../x","/MoBox.app"):
            with zipfile.ZipFile(self.zip,"w") as z: z.writestr(name,"x")
            with self.assertRaises(ValueError): up.archive_shape(self.zip)
        with zipfile.ZipFile(self.zip,"w") as z:
            link=zipfile.ZipInfo("MoBox.app/link"); link.external_attr=(stat.S_IFLNK|0o777)<<16; z.writestr(link,"outside")
        with self.assertRaises(ValueError): up.archive_shape(self.zip)
    def test_occupied_stage(self):
        (self.stage/"MoBox.app").mkdir()
        with self.assertRaises(ValueError): self.prepare()
    def test_private_stage(self):
        self.stage.chmod(0o755)
        with self.assertRaises(ValueError): self.prepare()
    def test_changed_resource_refused(self):
        self.prepare(); app=self.stage/"MoBox.app"
        resources=app/"Contents/Resources"; resources.mkdir(exist_ok=True)
        (resources/"changed").write_text("new")
        with self.assertRaises((ValueError,subprocess.CalledProcessError)): up.apply(self.target,self.stage,0,lambda _:None)
        self.assertTrue(up.identity(self.target,"1.0"))
if __name__=="__main__": unittest.main()
