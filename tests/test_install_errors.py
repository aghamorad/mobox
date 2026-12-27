"""The failure messages a user actually sees when an install is refused."""

import unittest
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory
from fixer.tasks import Fixer
from pathlib import Path

from fixer import catalog
from fixer.adb import PLAY_PROTECT_HINT, Adb, explain_install_failure


class InstallFailureMessages(unittest.TestCase):
    def test_play_protect_failure_gets_a_way_forward(self):
        raw = (
            "Performing Streamed Install\n"
            "adb: failed to install tvbro-3.0.5.apk: Failure "
            "[INSTALL_FAILED_VERIFICATION_FAILURE]"
        )
        message = explain_install_failure(raw)
        self.assertEqual(message, PLAY_PROTECT_HINT)
        # A refusal is actionable without disabling the platform verifier.
        self.assertIn("Play Protect", message)
        self.assertIn("Keep protection on", message)

    def test_signing_mismatch_is_explained(self):
        message = explain_install_failure("Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE]")
        self.assertIn("signing key", message)

    def test_downgrade_is_explained(self):
        message = explain_install_failure("Failure [INSTALL_FAILED_VERSION_DOWNGRADE]")
        self.assertIn("newer version", message)

    def test_storage_is_explained(self):
        message = explain_install_failure(
            "Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]"
        )
        self.assertIn("free space", message)

    def test_unknown_failures_are_passed_through_untouched(self):
        raw = "Failure [INSTALL_FAILED_SOMETHING_NEW]"
        self.assertEqual(explain_install_failure(raw), raw)


class SelfUpdatingApps(unittest.TestCase):
    def test_only_apps_that_ship_an_updater_are_flagged(self):
        flagged = {a.key for a in catalog.APPS if a.self_updates}
        self.assertEqual(flagged, set())

    def test_flagged_apps_have_a_package_to_grant(self):
        for app in catalog.APPS:
            if app.self_updates:
                with self.subTest(app=app.key):
                    self.assertTrue(app.package)


class RefusedInstall(unittest.TestCase):
    def test_refusal_is_final_and_leaves_device_protections_untouched(self):
        adb = Mock(spec=Adb)
        adb.abis.return_value = ["armeabi-v7a"]
        adb.install.return_value = (False, PLAY_PROTECT_HINT)
        with TemporaryDirectory() as d:
            apk = Path(d) / "fixture.apk"
            apk.write_bytes(b"fixture")
            with patch("fixer.tasks.fetch_apk", return_value=apk):
                results = Fixer(adb, Path(d)).do_install(["tvbro"])
        self.assertFalse(results[0].ok)
        self.assertEqual([c[0] for c in adb.method_calls], ["abis", "install"])


if __name__ == "__main__":
    unittest.main()
