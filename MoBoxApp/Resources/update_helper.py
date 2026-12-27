"""Private, explicitly requested native update handoff. No discovery, deletes or installation on import."""
import ctypes
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import time
import zipfile


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def archive_shape(archive):
    seen = set()
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        require(0 < len(entries) <= 50000, "invalid archive file count")
        require(sum(i.file_size for i in entries) <= 2 * 1024**3, "archive too large for this utility")
        for i in entries:
            raw = i.filename.rstrip("/")
            parts = raw.split("/")
            require(raw and "\\" not in raw and not any(p in {"", ".", ".."} for p in parts), "invalid archive path")
            require(parts[0] in {"MoBox.app", "__MACOSX"}, "unexpected archive root")
            require(not (i.flag_bits & 1), "encrypted archive")
            mode = (i.external_attr >> 16) & 0xFFFF
            require(stat.S_IFMT(mode) in {0,stat.S_IFDIR,stat.S_IFREG}, "non-regular archive member")
            folded = raw.casefold()
            require(folded not in seen, "duplicate archive entry")
            seen.add(folded)
        require("mobox.app/contents/info.plist" in seen and "mobox.app/contents/macos/mobox" in seen, "missing app")


def identity(app, version=None):
    require(app.name == "MoBox.app" and app.is_dir() and app.resolve() == app, "unexpected update target")
    p = app/"Contents/Info.plist"
    exe = app/"Contents/MacOS/MoBox"
    require(p.resolve() == p and exe.resolve() == exe and exe.is_file() and os.access(exe,os.X_OK), "invalid executable")
    with p.open("rb") as f: info = plistlib.load(f)
    require(info.get("CFBundleIdentifier") == "com.morad.mobox" and info.get("CFBundleExecutable") == "MoBox", "wrong app")
    if version is not None: require(info.get("CFBundleShortVersionString") == version, "wrong release version")
    subprocess.run(["/usr/bin/codesign","--verify","--deep","--strict",str(app)],check=True,timeout=60)
    detail = subprocess.run(["/usr/bin/codesign","-dvvv",str(app)],capture_output=True,check=True,timeout=15).stderr.decode("utf8","replace")
    cdhash = next((line[7:] for line in detail.splitlines() if line.startswith("CDHash=")),None)
    require(cdhash is not None, "missing signed identity")
    return [cdhash,app.stat().st_dev,app.stat().st_ino,exe.stat().st_ino,exe.stat().st_size,exe.stat().st_mtime_ns]


def verified_stage(target, stage):
    require(stage.parent == target.parent and stage.name.startswith(".MoBox-update-"), "invalid stage location")
    require(stage.resolve() == stage and stage.is_dir() and stage.stat().st_uid == os.getuid()
            and stage.stat().st_mode & 0o077 == 0, "stage is not private")


def prepare(archive, target, stage, version):
    verified_stage(target,stage)
    require(not (stage/"MoBox.app").exists(), "stage occupied")
    original = identity(target)
    archive_shape(archive)
    subprocess.run(["/usr/bin/ditto","-x","-k",str(archive),str(stage)],check=True,timeout=90)
    candidate = stage/"MoBox.app"
    incoming = identity(candidate,version)
    with (stage/"receipt.plist").open("xb") as f: plistlib.dump({"original":original,"incoming":incoming,"version":version},f)


def swap(a,b):
    lib = ctypes.CDLL(None,use_errno=True)
    if lib.renamex_np(os.fsencode(a),os.fsencode(b),2) != 0:
        n = ctypes.get_errno(); raise OSError(n,os.strerror(n))


def apply(target,stage,pid,opener=None,timeout=12):
    verified_stage(target,stage)
    with (stage/"receipt.plist").open("rb") as f: r=plistlib.load(f)
    incoming=stage/"MoBox.app"
    if pid > 0:
        end=time.monotonic()+timeout
        while True:
            try: os.kill(pid,0)
            except ProcessLookupError: break
            require(time.monotonic()<end, "old app is still running; left both copies in place")
            time.sleep(.15)
    require(identity(target)==r["original"] and identity(incoming,r["version"])==r["incoming"],"bundle changed since review")
    swap(target,incoming)
    try:
        if opener is None: subprocess.run(["/usr/bin/open","-n",str(target)],check=True,timeout=15)
        else: opener(target)
    except Exception:
        if identity(target,r["version"])==r["incoming"] and identity(incoming)==r["original"]: swap(target,incoming)
        raise
    # A successful open request is not a health check. Retain the old app at its recorded path.


if __name__=="__main__":
    try:
        if sys.argv[1]=="prepare":
            prepare(Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]),sys.argv[5])
        elif sys.argv[1]=="apply":
            apply(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4]))
        else: raise ValueError("unknown update command")
    except Exception as exc:
        print(exc,file=sys.stderr); sys.exit(1)
