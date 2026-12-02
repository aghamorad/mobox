# 001 — Mi Box 4 Amlogic Deep-Sleep Coma & SELinux HPD Denial

## Summary
After turning off the Samsung TV, the Mi Box 4 (`MIBOX4`, Android 9, `PI.3933`) still failed to wake when the TV turned back on, forcing Morad to unplug and replug the power cable despite MoBox v2.2.0 showing "Protected".

## Root Cause
1. `KeepAwakeService` polled `/sys/class/amhdmitx/amhdmitx0/hpd_state` every 2 seconds, which Android 9 SELinux blocked with `avc: denied { search } ... tcontext=u:object_r:sysfs_amhdmitx:s0` and the code silently swallowed in `catch (Throwable ignored)`.
2. On Mi Box 4 (`mDecoupleHalAutoSuspendModeFromDisplayConfig=false`, `persist.sys.hdmi.keep_awake=false`), once `Display Power` enters `OFF` (`mWakefulness=Asleep`), Amlogic's `PowerHAL` ignores `PARTIAL_WAKE_LOCK`, cuts Wi-Fi (`100%` packet loss), and freezes the SoC into suspend-to-RAM.
3. `discover.py` reported `tv_wake_ready=True` solely from three settings without verifying `KeepAwakeService` was running or that `hdmi_control_one_touch_play_enabled=0`.

## Detection & Prevention
- `KeepAwakeService.java` synchronously intercepts `Intent.ACTION_SCREEN_OFF` (while `PowerManagerService.Broadcasts` holds the suspend blocker) and acquires `FULL_WAKE_LOCK | ACQUIRE_CAUSES_WAKEUP`, paired with `hdmi_control_one_touch_play_enabled=0`, `hdmi_control_auto_tv_off_enabled=0`, and `hdmi_control_auto_device_off_enabled=0` (verified in live `dumpsys hdmi_control` to send zero `<Image View On>` packets).
- `PointerService.onServiceConnected()` also calls `KeepAwakeService.ensureStarted(this)` for double-redundant boot start.
- Unit tests: `test_keep_awake_service_has_no_selinux_denied_sysfs_read`, `test_firmware_report_requires_running_wake_guard_and_otp_off`, `test_tune_sets_otp_zero_location_mode_and_max_volume`.
- Drift check: `script/check_harness.py` forbids `hpd_state` FileReader access in `KeepAwakeService.java`.

## Evidence
Live verification on `192.168.0.117:5555` (`2026-12-02`): `KEYCODE_SLEEP` intercepted in `1ms` (`14:45:10.644` → `14:45:10.645`), `mWakefulness=Awake`, `Display Power: state=ON`, zero SELinux `avc: denied`, zero `<Image View On>` CEC messages.
