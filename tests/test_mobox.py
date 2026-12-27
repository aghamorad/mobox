"""Tests for MoBox 2.3 auto-discovery, firmware inspection, wake/audio/BT regressions, updater, and GUI."""

import unittest
from pathlib import Path

from fixer import __version__, catalog
from fixer.adb import Adb
from fixer.discover import DiscoveredBox, FirmwareReport
from fixer.tasks import Fixer, Plan
from fixer.updater import REPO_NAME, UpdateStatus, get_local_commit


class _FakeAdb(Adb):
    def __init__(self, installed=None):
        self.binary = "/fake/adb"
        self.serial = "192.168.0.117:5555"
        self.server_port = None
        self._installed = set(installed or ())
        self.commands = []
        self.settings = {}

    def shell(self, command: str, *, timeout: int = 60, check: bool = False) -> str:
        self.commands.append(command)
        if command.startswith("media volume --stream 3 --get"):
            return "[v] volume is 5 in range [0..15]\n"
        if command.startswith("dumpsys activity services com.morad.mobox"):
            return "* ServiceRecord{u0 com.morad.mobox/.KeepAwakeService}\n  isForeground=true\n"
        return ""

    def shell_ok(self, command: str, *, timeout: int = 60) -> bool:
        self.commands.append(command)
        return True

    def put_setting(self, namespace: str, key: str, value) -> bool:
        self.settings[(namespace, key)] = value
        return True

    def is_installed(self, package: str) -> bool:
        return package in self._installed


class MoBoxTests(unittest.TestCase):
    def test_preview_version(self):
        self.assertEqual(__version__, "2.3.2")

    def test_repo_renamed_to_mobox(self):
        self.assertEqual(REPO_NAME, "mobox")

    def test_simple_apps_exist_in_catalog(self):
        for key in Fixer.MOBOX_SIMPLE_APPS:
            self.assertIn(key, catalog.APPS_BY_KEY, f"missing simple app {key}")

    def test_firmware_report_requires_running_wake_guard_and_otp_off(self):
        # Regression: must NEVER claim tv_wake_ready unless KeepAwakeService is actually running
        # AND hdmi_control_one_touch_play_enabled is 0 (False) so wake never turns TV back on.
        fw_missing_service = FirmwareReport(
            hdmi_cec_enabled=True,
            hdmi_auto_device_off=False,
            hdmi_one_touch_play=False,
            sleep_timeout_ms=-1,
            wake_guard_running=False,
        )
        self.assertFalse(fw_missing_service.tv_wake_ready)

        fw_otp_on = FirmwareReport(
            hdmi_cec_enabled=True,
            hdmi_auto_device_off=False,
            hdmi_one_touch_play=True,
            sleep_timeout_ms=-1,
            wake_guard_running=True,
        )
        self.assertFalse(fw_otp_on.tv_wake_ready)

        fw_ready = FirmwareReport(
            model="MIBOX4",
            android_release="9",
            sdk="28",
            build_id="PI.3933",
            abis=["armeabi-v7a", "armeabi"],
            free_storage_mb=780,
            hdmi_cec_enabled=True,
            hdmi_auto_device_off=False,
            hdmi_auto_tv_off=False,
            hdmi_one_touch_play=False,
            wake_guard_running=True,
            sleep_timeout_ms=-1,
            media_volume=15,
            media_volume_max=15,
            hid_drivers=["apple", "hid-generic"],
            matvt_active=True,
        )
        self.assertTrue(fw_ready.tv_wake_ready)
        self.assertTrue(fw_ready.audio_full_volume)
        self.assertFalse(fw_ready.has_magicmouse_driver)
        self.assertEqual(fw_ready.arch_label, "32-bit (armeabi-v7a)")
        summary = fw_ready.plain_summary()
        self.assertIn("MIBOX4", summary)
        self.assertIn("Ready", summary)
        self.assertIn("Active", summary)

    def test_firmware_report_detects_sleep_bug_and_low_audio(self):
        fw = FirmwareReport(
            hdmi_cec_enabled=True,
            hdmi_auto_device_off=True,
            sleep_timeout_ms=10800000,
            media_volume=5,
            media_volume_max=15,
        )
        self.assertFalse(fw.tv_wake_ready)
        self.assertFalse(fw.audio_full_volume)

    def test_tune_sets_otp_zero_location_mode_and_max_volume(self):
        adb = _FakeAdb(installed={"com.morad.mobox", "com.neilturner.aerialviews"})
        fixer = Fixer(adb, Path("/tmp/mobox-test-cache"))
        fixer.do_tune(Plan(tune_animations=False, stay_awake=True, clear_recommendations=False, set_home=False))
        self.assertEqual(adb.settings[("global", "hdmi_control_one_touch_play_enabled")], 0)
        self.assertEqual(adb.settings[("global", "hdmi_control_auto_tv_off_enabled")], 0)
        self.assertEqual(adb.settings[("global", "hdmi_control_auto_device_off_enabled")], 0)
        self.assertEqual(adb.settings[("secure", "location_mode")], 3)
        self.assertTrue(any("media volume --stream 3 --set 15" in c for c in adb.commands))
        self.assertTrue(any("KeepAwakeService" in c for c in adb.commands))

    def test_bluetooth_pairing_never_uses_broken_android_settings_bluetooth_intent(self):
        adb = _FakeAdb(installed={"com.morad.mobox"})
        adb.open_bluetooth_settings()
        self.assertFalse(any("android.settings.BLUETOOTH_SETTINGS" in c for c in adb.commands))
        self.assertTrue(any("ACTION_PAIR_MAGIC_MOUSE" in c for c in adb.commands))

        adb_no_mobox = _FakeAdb(installed=set())
        adb_no_mobox.open_bluetooth_settings()
        self.assertFalse(any("android.settings.BLUETOOTH_SETTINGS" in c for c in adb_no_mobox.commands))
        self.assertTrue(any("CONNECT_INPUT" in c for c in adb_no_mobox.commands))

    def test_keep_awake_service_has_no_selinux_denied_sysfs_read(self):
        root = Path(__file__).resolve().parent.parent
        src = (root / "AndroidApp" / "src" / "com" / "morad" / "mobox" / "KeepAwakeService.java").read_text()
        self.assertNotIn("new FileReader(", src)
        self.assertIn("ACTION_SCREEN_OFF", src)
        self.assertIn("ACTION_HDMI_AUDIO_PLUG", src)

    def test_discovered_box_serial(self):
        box = DiscoveredBox(ip="192.168.0.117", has_adb=True, has_remote_v2=True)
        self.assertEqual(box.serial, "192.168.0.117:5555")

    def test_updater_local_commit(self):
        sha = get_local_commit()
        self.assertTrue(len(sha) >= 7)
        st = UpdateStatus(
            local_commit=sha,
            remote_commit=sha,
            remote_message="test",
            update_available=False,
        )
        self.assertEqual(st.short_local, sha[:7])
        self.assertFalse(st.update_available)

    def test_gui_imports_cleanly(self):
        from fixer import gui

        self.assertTrue(hasattr(gui, "MoBoxApp"))
        self.assertIs(gui.FixerApp, gui.MoBoxApp)
        self.assertIn("MoBox", gui.APP_TITLE)

    def test_web_app_and_icon_assets_exist(self):
        from fixer import web

        root = Path(web.__file__).resolve().parent.parent
        self.assertTrue((root / "web" / "index.html").is_file())
        self.assertTrue((root / "docs" / "index.html").is_file())
        self.assertFalse((root / "docs" / "downloads" / "MoBox.apk").exists())
        self.assertFalse((root / "docs" / "downloads" / "ZLT-X28.apk").exists())
        self.assertTrue((root / "AndroidApp" / "build_apk.sh").is_file())
        self.assertTrue((root / "MoBoxApp" / "make_icon.py").is_file())
        self.assertIn("UP", web.REMOTE_KEYCODES)
        self.assertEqual(web.REMOTE_KEYCODES["OK"], 23)


if __name__ == "__main__":
    unittest.main()
