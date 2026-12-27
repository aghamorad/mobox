"""Separate distribution gate: cannot pass a source checkout or missing/mixed assets."""
import argparse, hashlib, re
from pathlib import Path
from zipfile import ZipFile, BadZipFile
import plistlib

def validate(folder, legacy=False):
    expected = {"MoBox.apk", "MoBox-Mac-universal.zip"}
    if legacy: expected.update({"ZLT-X28.apk", "HumeLauncher-MoBox.apk"})
    sums = {}
    manifest = folder / "SHA256SUMS.txt"
    if not manifest.is_file() or manifest.is_symlink(): raise ValueError("Missing or linked SHA256SUMS.txt")
    for line in manifest.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?([^/\\\s]+)", line)
        if not m or m[2] in sums: raise ValueError("Malformed or duplicate SHA256SUMS entry")
        sums[m[2]] = m[1].lower()
    if set(sums) != expected: raise ValueError("Missing or unrelated checksums")
    if set(p.name for p in folder.iterdir()) != expected|{"SHA256SUMS.txt"}: raise ValueError("Missing or unrelated assets")
    for name in expected:
        p = folder / name
        if not p.is_file() or p.is_symlink(): raise ValueError("Missing/linked release file: "+name)
        sha = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1024*1024), b""): sha.update(chunk)
        if sums[name] != sha.hexdigest(): raise ValueError("Wrong digest: "+name)
        with ZipFile(p) as z:
            members = z.namelist()
            if name.endswith(".apk"):
                if not {"AndroidManifest.xml", "classes.dex"} <= set(members): raise ValueError("Not an APK: "+name)
            else:
                pl = plistlib.loads(z.read("MoBox.app/Contents/Info.plist"))
                if pl.get("CFBundleIdentifier") != "com.morad.mobox": raise ValueError("Wrong Mac app identity")
    return True
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("directory",type=Path)
    ap.add_argument("--legacy-pages",action="store_true",help="Validate the original cross-product Pages deployment separately")
    a=ap.parse_args()
    try: validate(a.directory,a.legacy_pages)
    except (OSError,ValueError,KeyError,BadZipFile) as e: ap.exit(1,f"Distribution not verified: {e}\n")
    print("Release file set and digests match; native device, real package/signature/version checks still required.")
