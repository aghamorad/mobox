# 003 — Apple Magic Mouse Pairing Broken on Android TV 9

## Summary
Clicking "Pair Apple Magic Mouse" in MoBox did nothing on the Mi Box 4, and Morad had no reliable way to pair his AA-Battery Apple Magic Mouse 1 (A1296) independently.

## Root Cause
1. `fixer/adb.py` and `MainActivity.java` launched `android.settings.BLUETOOTH_SETTINGS`, which resolves to `No activity found` on Android TV 9 (`MIBOX4`). The real system intent is `com.google.android.intent.action.CONNECT_INPUT` (`com.android.tv.settings/.accessories.AddAccessoryActivity`).
2. Android TV's Leanback accessory picker frequently fails on the AA-Battery Magic Mouse 1's legacy Bluetooth 2.0 `0000` PIN pairing.
3. On Android 9 (SDK 28), `BluetoothAdapter.startDiscovery()` silently delivers zero devices unless `secure/location_mode` is enabled (`3`) and `ACCESS_FINE_LOCATION` is granted.

## Detection & Prevention
- Added `MagicMousePairer.java` inside `MoBox.apk` (placed at card #1 of `MainActivity` so zero scrolling is needed on TV) with Classic Bluetooth discovery, `ACTION_STATE_CHANGED` handling when BT is booting, high-priority `ACTION_PAIRING_REQUEST` auto-PIN `0000`, and `HID_HOST` profile connect.
- `fixer/adb.py` launches `com.morad.mobox.ACTION_PAIR_MAGIC_MOUSE` (or falls back to `CONNECT_INPUT`), never `android.settings.BLUETOOTH_SETTINGS`.
- Unit test: `test_bluetooth_pairing_never_uses_broken_android_settings_bluetooth_intent`.
- Drift check: `script/check_harness.py` checks `fixer/adb.py` never calls `android.settings.BLUETOOTH_SETTINGS`.

## Evidence
Live verification on `192.168.0.117:5555` (`2026-12-02`): `cmd package resolve-activity -a android.settings.BLUETOOTH_SETTINGS` returned `No activity found`; `CONNECT_INPUT` resolved to `AddAccessoryActivity`; `MagicMousePairer` with `location_mode=3` returned `startDiscovery() -> true` and discovered 9 nearby BT devices.
