# AGENTS.md — MoBox (`aghamorad/mobox`)

## Purpose & Platforms
MoBox turns a Xiaomi Mi Box 4 (`MIBOX4`, Android 9 / SDK 28, `armeabi-v7a`) or other Android TV box into a clean, reliable living-room player with:
- **Android TV & Phone Companion (`AndroidApp/` → `docs/downloads/MoBox.apk`)**: `KeepAwakeService` (sync `SCREEN_OFF` pre-suspend guard + 100% HDMI audio lock), `MagicMousePairer` (Classic BT discovery + automatic `0000` PIN for AA-Battery Apple Magic Mouse 1), `PointerService` (UDP 8766 Air Mouse/Trackpad), and 1-click app installer.
- **Python ADB Engine & Phone Web App (`fixer/`, `web/`)**: Wi-Fi discovery, real hardware diagnostics, app catalog, debloat, and couch web server (`:8765`).
- **Native Universal macOS App (`MoBoxApp/` → `/Applications/MoBox.app`, `docs/downloads/MoBox-Mac-universal.zip`)**: Swift/SwiftUI app (`arm64` + `x86_64`) bundling the Python engine and Mac-to-TV native Trackpad/Magic Mouse bridge.

## Commands
- **Unit tests**: `python3 -m unittest discover -s tests -v`
- **Harness drift check**: `python3 script/check_harness.py`
- **Build Android APK**: `bash AndroidApp/build_apk.sh` (requires JDK 17 + Android SDK build-tools 34)
- **Build macOS App**: `bash MoBoxApp/build.sh`

## Hardware-Verified Safety Invariants (Never Regress)
1. **Never poll `/sys/class/amhdmitx/amhdmitx0/hpd_state` from an app** — SELinux denies `untrusted_app` access to `sysfs_amhdmitx` (`avc: denied`). See `docs/failures/001-amlogic-deep-sleep-coma.md`.
2. **Never rely on `PARTIAL_WAKE_LOCK` alone to stop Mi Box 4 suspend** — on `MIBOX4` (`mDecoupleHalAutoSuspendModeFromDisplayConfig=false`), entering `Display Power: state=OFF` triggers Amlogic hardware suspend-to-RAM and cuts Wi-Fi. `KeepAwakeService` must synchronously intercept `ACTION_SCREEN_OFF` and wake the display while `hdmi_control_one_touch_play_enabled=0` prevents turning the TV back on.
3. **Never show `tv_wake_ready=True` unless `KeepAwakeService` is actually running in foreground AND `hdmi_control_one_touch_play_enabled=0`.**
4. **Always keep Android `STREAM_MUSIC` (stream 3) at `15/15` (`100%`)** — Samsung TV remotes adjust TV speakers only, leaving the Mi Box stuck quiet (`5/15`) if untouched. See `docs/failures/002-hdmi-low-volume.md`.
5. **Never launch `android.settings.BLUETOOTH_SETTINGS` on Android TV 9** — it resolves to `No activity found`. Always launch `com.morad.mobox.ACTION_PAIR_MAGIC_MOUSE` or `com.google.android.intent.action.CONNECT_INPUT`, and keep `secure/location_mode=3` so Classic Bluetooth discovery works. See `docs/failures/003-magic-mouse-bluetooth-pairing.md`.
6. **TV Bro must always use `geckoExcluded`** — never `geckoIncluded` (installs a duplicate `.gecko` package).
7. **Always keep `"Made by Morad"` visible in both `MoBox.app` and `MoBox.apk`.**
