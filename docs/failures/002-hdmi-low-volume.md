# 002 — Low Audio Volume in TV Bro & Streaming Apps

## Summary
Streaming video in TV Bro (and other apps on the Mi Box 4) sounded much quieter than expected even at high TV volume.

## Root Cause
`STREAM_MUSIC` (Android stream 3, `volume_music_hdmi`) on the Mi Box 4 was stuck at `5 / 15` (33%). Because Morad uses the Samsung TV remote via HDMI-CEC, volume keys only adjust the TV's own speakers and never raise the Mi Box's internal Android media volume.

## Detection & Prevention
- `fixer/adb.py` (`get_media_volume` / `set_media_volume`), `fixer/tasks.py` (`do_tune`), and `KeepAwakeService.enforceFullMediaVolume()` enforce `STREAM_MUSIC = 15/15` on boot and HDMI audio plug.
- `MoBox.app` and `MoBox.apk` surface live HDMI Media Volume (`X/15`) with a 1-tap `100% (15/15)` button.
- Unit tests: `test_firmware_report_detects_sleep_bug_and_low_audio`, `test_tune_sets_otp_zero_location_mode_and_max_volume`.

## Evidence
Live `adb shell media volume --stream 3 --get` on `192.168.0.117:5555` returned `volume is 5 in range [0..15]`, fixed to `15 in range [0..15]` and verified persisted across reboot.
