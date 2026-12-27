#!/usr/bin/env python3
"""MoBox Harness Engineering drift & safety invariant check (Python stdlib only)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ERRORS: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"PASS  {msg}")
    else:
        print(f"FAIL  {msg}")
        ERRORS.append(msg)


def main() -> int:
    # 1. Version alignment across Python, pyproject.toml, AndroidManifest.xml, MoBoxApp/build.sh
    init_txt = (ROOT / "fixer" / "__init__.py").read_text()
    py_ver = re.search(r'__version__\s*=\s*"([^"]+)"', init_txt)
    ver = py_ver.group(1) if py_ver else ""
    check(bool(ver), f"fixer/__init__.py defines version ({ver})")

    toml_txt = (ROOT / "pyproject.toml").read_text()
    check(f'version = "{ver}"' in toml_txt, f"pyproject.toml matches version {ver}")

    manifest_txt = (ROOT / "AndroidApp" / "AndroidManifest.xml").read_text()
    check(f'android:versionName="{ver}"' in manifest_txt, f"AndroidManifest.xml matches version {ver}")

    mac_build_txt = (ROOT / "MoBoxApp" / "build.sh").read_text()
    check(f"<string>{ver}</string>" in mac_build_txt, f"MoBoxApp/build.sh matches version {ver}")

    # 2. GitHub repo rename alignment (aghamorad/mobox)
    updater_txt = (ROOT / "fixer" / "updater.py").read_text()
    check('REPO_NAME = "mobox"' in updater_txt, "fixer/updater.py targets aghamorad/mobox")

    model_txt = (ROOT / "MoBoxApp" / "Sources" / "Model.swift").read_text()
    check("aghamorad/mobox" in model_txt and "aghamorad/mibox-fixer" not in model_txt,
          "MoBoxApp/Sources/Model.swift targets aghamorad/mobox")

    # 3. Hardware safety invariants
    keep_awake_txt = (ROOT / "AndroidApp" / "src" / "com" / "morad" / "mobox" / "KeepAwakeService.java").read_text()
    check("hpd_state" not in keep_awake_txt or "FileReader" not in keep_awake_txt,
          "KeepAwakeService.java has no SELinux-denied FileReader(hpd_state)")
    check("ACTION_SCREEN_OFF" in keep_awake_txt, "KeepAwakeService.java intercepts ACTION_SCREEN_OFF")

    adb_txt = (ROOT / "fixer" / "adb.py").read_text()
    check("android.settings.BLUETOOTH_SETTINGS" not in adb_txt,
          "fixer/adb.py does not use broken android.settings.BLUETOOTH_SETTINGS")

    # 4. Failure memory notes structure
    failures_dir = ROOT / "docs" / "failures"
    notes = sorted(failures_dir.glob("*.md")) if failures_dir.is_dir() else []
    check(len(notes) >= 3, f"docs/failures/ contains {len(notes)} failure memory notes")
    for note in notes:
        txt = note.read_text()
        check("## Root Cause" in txt and "## Detection" in txt, f"{note.name} has Root Cause & Detection sections")

    # 5. Required deliverables & branding
    check((ROOT / "AGENTS.md").is_file(), "AGENTS.md exists")
    check(not (ROOT / "docs" / "downloads").exists(), "no shipped binaries in source; release artifact checks are separate")
    views_txt = (ROOT / "MoBoxApp" / "Sources" / "Views.swift").read_text()
    check("Made by Morad" in views_txt, "MoBox.app includes 'Made by Morad'")
    helper = ROOT / "MoBoxApp" / "Resources" / "update_helper.py"
    check("parseExpectedSha256" in model_txt and 'Bundle.main.url(forResource:"update_helper",withExtension:"py")' in model_txt
          and helper.is_file() and "renamex_np" in helper.read_text(),
          "MoBox.app has SHA-256 + bundled atomic swap self-updater")
    engine = (ROOT / "MoBoxApp" / "Sources" / "EngineSession.swift").read_text()
    web_engine = (ROOT / "fixer" / "web.py").read_text()
    check(all(word in engine and word in web_engine for word in ("MOBOX_SESSION_TOKEN", "MOBOX_READY")),
          "Mac and Python share private child readiness contract")
    check("package_verifier_enable" not in adb_txt and "install_past_play_protect" not in adb_txt,
          "ADB installer does not alter Play Protect to retry")
    check((ROOT / "AndroidApp" / "tests" / "run.sh").is_file() and
          (ROOT / "MoBoxApp" / "Tests" / "check-native.sh").is_file() and
          (ROOT / "tests" / "test_web_ownership.py").is_file(),
          "Offline runtime and ownership regression suites present")
    main_act_txt = (ROOT / "AndroidApp" / "src" / "com" / "morad" / "mobox" / "MainActivity.java").read_text()
    check("checkSelfUpdateAsync" in main_act_txt and "installSelfUpdateAsync" in main_act_txt,
          "MoBox.apk has native in-app self-updater")

    # 6. Mobile UX & zero-scroll invariants (future-build guard)
    for rel in ("web/index.html",):
        ui_txt = (ROOT / rel).read_text(encoding="utf-8")
        check("user-scalable=no" not in ui_txt and "maximum-scale=1" not in ui_txt,
              f"{rel} allows pinch zoom")
        check("viewport-fit=cover" in ui_txt, f"{rel} sets viewport-fit=cover")
        check("100dvh" in ui_txt, f"{rel} locks viewport to 100dvh")
        check("overscroll-behavior" in ui_txt, f"{rel} sets overscroll-behavior")
        check("prefers-reduced-motion" in ui_txt, f"{rel} honors prefers-reduced-motion")

    check((ROOT / "web/benign-monster-octopus.png").is_file() and (ROOT / "MoBoxApp/Resources/benign-monster-octopus.png").is_file(),
          "benign-monster-octopus.png bundled for web and macOS")
    check("/benign-monster-octopus.png" in (ROOT / "fixer/web.py").read_text(encoding="utf-8"),
          "fixer/web.py serves /benign-monster-octopus.png")
    check(("/Users/" + "Morad/") not in (ROOT / "MoBoxApp/Sources/Model.swift").read_text(encoding="utf-8"),
          "MoBoxApp Model.swift free of hardcoded user path")

    print(f"\nHarness check: {len(ERRORS)} failure(s).")
    return 1 if ERRORS else 0


if __name__ == "__main__":
    raise SystemExit(main())
