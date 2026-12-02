"""Thin, dependency-free ADB wrapper.

We deliberately shell out to the `adb` binary instead of using a Python
binding: it is what actually ships with the Android platform tools and it
behaves identically on macOS, Linux and Windows.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


class AdbError(RuntimeError):
    pass


# Play Protect refuses most APKs that are not in the Play catalogue, which is
# every app this tool installs. The failure looks alarming and says nothing
# useful, so it is worth spelling out what to do about it.
PLAY_PROTECT_HINT = (
    "Play Protect blocked this install (INSTALL_FAILED_VERIFICATION_FAILURE). "
    "The APK is not the problem -- Play Protect flags any app it does not know. "
    "Allow it on the box (Play Store > your profile > Play Protect > settings, "
    "turn scanning off) and install again, or turn the verifier off for the "
    "install over adb: adb shell settings put global package_verifier_enable 0"
)

# The verifier setting is global and permanent, so leaving it off would quietly
# weaken every later install on the box. Remember what it was and put it back.
VERIFIER_SETTING = "package_verifier_enable"


def explain_install_failure(text: str) -> str:
    """Turn a raw adb failure into something the user can act on."""
    if "INSTALL_FAILED_VERIFICATION_FAILURE" in text:
        return PLAY_PROTECT_HINT
    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in text:
        return (
            "The box already has this app under a different signing key (a Play "
            "Store or F-Droid build, usually), so it can neither be replaced nor "
            "installed alongside. Uninstall the copy on the box first."
        )
    if "INSTALL_FAILED_VERSION_DOWNGRADE" in text:
        return "The box already has a newer version of this app."
    if "INSTALL_FAILED_INSUFFICIENT_STORAGE" in text:
        return "The box ran out of free space while installing."
    return text


def _default_search_paths() -> list[Path]:
    here = Path(__file__).resolve().parent.parent
    candidates: list[Path] = [
        here / "vendor" / "platform-tools",
        Path.home() / "bin" / "scrcpy",
        Path("/private/tmp/platform-tools"),
        Path("/usr/local/bin"),
        Path("/opt/homebrew/bin"),
    ]
    env = os.environ.get("ADB_PATH")
    if env:
        candidates.insert(0, Path(env).expanduser())
    return candidates


def find_adb() -> Optional[str]:
    """Locate an adb binary: explicit env var, bundled copy, then PATH."""
    env = os.environ.get("ADB_PATH")
    if env and Path(env).expanduser().is_file():
        return str(Path(env).expanduser())
    for base in _default_search_paths():
        exe = base / ("adb.exe" if os.name == "nt" else "adb")
        if exe.is_file() and os.access(exe, os.X_OK):
            return str(exe)
    return shutil.which("adb")


@dataclass(frozen=True)
class Device:
    serial: str
    state: str
    model: str = ""
    product: str = ""

    @property
    def is_ready(self) -> bool:
        return self.state == "device"

    @property
    def is_network(self) -> bool:
        return ":" in self.serial and not self.serial.startswith("emulator-")

    def __str__(self) -> str:
        label = self.model or self.product or "Android device"
        kind = "Wi-Fi" if self.is_network else "USB"
        return f"{label} [{kind} {self.serial}]"


class Adb:
    """A connected adb client, optionally pinned to one device serial."""

    def __init__(
        self,
        binary: Optional[str] = None,
        serial: Optional[str] = None,
        server_port: Optional[str] = None,
    ):
        self.binary = binary or find_adb()
        self.serial = serial
        self.server_port = server_port or os.environ.get("ANDROID_ADB_SERVER_PORT")
        if not self.binary:
            raise AdbError(
                "Could not find the 'adb' binary. Install Android platform-tools, "
                "or set the ADB_PATH environment variable to the adb executable."
            )

    # ------------------------------------------------------------------ low level

    def _env(self) -> Optional[dict[str, str]]:
        if not self.server_port:
            return None
        env = os.environ.copy()
        env["ANDROID_ADB_SERVER_PORT"] = str(self.server_port)
        return env

    def _base(self) -> list[str]:
        cmd = [self.binary]
        if self.serial:
            cmd += ["-s", self.serial]
        return cmd

    def run(
        self,
        args: Iterable[str],
        *,
        timeout: int = 60,
        check: bool = False,
        binary_out: bool = False,
    ):
        args = [str(a) for a in args]
        cmd = self._base() + args
        proc = self._run_with_recovery(cmd, args, timeout)
        if binary_out:
            out = proc.stdout
        else:
            out = proc.stdout.decode("utf-8", "replace")
        err = proc.stderr.decode("utf-8", "replace").strip()
        if check and proc.returncode != 0:
            raise AdbError(err or f"adb {' '.join(args)} failed")
        return proc.returncode, out, err

    # Wi-Fi adb drops out for a second or two fairly often on these boxes.
    # When that happens we transparently reconnect and replay the command,
    # so a one-second blip does not turn into a failed install.
    _TRANSIENT = (
        "device offline",
        "device not found",
        "no devices/emulators found",
        "connection closed",
        "connection reset",
        "cannot connect to daemon",
        "adb: closed",
    )

    def _run_with_recovery(self, cmd: list[str], args: list[str], timeout: int):
        attempts = 4 if not self._is_session_command(args) else 1
        last = None
        for attempt in range(attempts):
            last = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                env=self._env(),
            )
            blob = (last.stdout + last.stderr).decode("utf-8", "replace").lower()
            if not any(t in blob for t in self._TRANSIENT):
                return last
            if attempt == attempts - 1:
                break
            self._reconnect()
        return last

    @staticmethod
    def _is_session_command(args: list[str]) -> bool:
        """Commands that manage the connection itself must not be retried."""
        return bool(args) and args[0] in {
            "connect", "disconnect", "kill-server", "start-server", "devices",
        }

    def _reconnect(self) -> None:
        if self.serial and ":" in self.serial:
            host = self.serial
            subprocess.run(
                [self.binary, "disconnect", host],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                env=self._env(),
            )
            subprocess.run(
                [self.binary, "connect", host],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
                env=self._env(),
            )
        time.sleep(1.0)

    def shell(self, command: str, *, timeout: int = 60, check: bool = False) -> str:
        rc, out, err = self.run(["shell", command], timeout=timeout)
        if check and rc != 0 and not out.strip():
            raise AdbError(err or f"shell failed: {command}")
        return out

    def shell_ok(self, command: str, *, timeout: int = 60) -> bool:
        """True when the command's own output/exit status indicates success."""
        try:
            out = self.shell(command, timeout=timeout)
        except (AdbError, subprocess.TimeoutExpired):
            return False
        low = out.lower()
        return "exception" not in low and "error" not in low and "failure" not in low

    # ------------------------------------------------------------------ discovery

    @classmethod
    def devices(
        cls, binary: Optional[str] = None, server_port: Optional[str] = None
    ) -> list[Device]:
        client = cls(binary=binary, server_port=server_port)
        rc, out, _ = client.run(["devices", "-l"], timeout=30)
        found: list[Device] = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            kv = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
            found.append(
                Device(
                    serial=serial,
                    state=state,
                    model=kv.get("model", ""),
                    product=kv.get("product", ""),
                )
            )
        return found

    def connect(self, host: str, port: int = 5555, *, timeout: int = 25) -> bool:
        """Connect over Wi-Fi. `host` may already include a port."""
        target = host if ":" in host else f"{host}:{port}"
        try:
            _, out, err = self.run(["connect", target], timeout=timeout)
        except (AdbError, subprocess.TimeoutExpired):
            return False
        # On macOS, a pre-existing adb daemon on 5037 launched from another app
        # can lack Local Network permission and report "No route to host".
        # Retry once on an isolated daemon port (5038) owned by this process.
        if "no route to host" in (out + err).lower() and not self.server_port:
            self.server_port = "5038"
            try:
                self.run(["connect", target], timeout=timeout)
            except (AdbError, subprocess.TimeoutExpired):
                return False
        deadline = time.time() + 6
        while time.time() < deadline:
            for dev in self.devices(self.binary, server_port=self.server_port):
                if dev.serial == target and dev.is_ready:
                    self.serial = target
                    return True
            time.sleep(0.5)
        return False

    def enable_matvt_service(self) -> bool:
        """Grant MATVT + MoBox Pointer overlay & AccessibilityService permissions."""
        pkg = "io.github.virresh.matvt"
        svc = f"{pkg}/.services.MouseEventService"
        mobox_svc = "com.morad.mobox/.PointerService"
        self.shell_ok(f"appops set {pkg} SYSTEM_ALERT_WINDOW allow")
        self.shell_ok("appops set com.morad.mobox SYSTEM_ALERT_WINDOW allow")
        cur = self.shell("settings get secure enabled_accessibility_services").strip()
        parts = [p for p in cur.split(":") if p and p != "null"]
        for target in (svc, mobox_svc):
            if target not in parts:
                parts.append(target)
        ok1 = self.put_setting("secure", "enabled_accessibility_services", ":".join(parts))
        ok2 = self.put_setting("secure", "accessibility_enabled", 1)
        return ok1 and ok2

    def open_bluetooth_settings(self) -> bool:
        """Launch MoBox's built-in Magic Mouse Classic BT pairer (auto PIN 0000),
        falling back to Android TV's real AddAccessoryActivity (CONNECT_INPUT)."""
        if self.is_installed("com.morad.mobox"):
            self.put_setting("secure", "location_mode", 3)
            self.shell_ok("pm grant com.morad.mobox android.permission.ACCESS_FINE_LOCATION")
            self.shell_ok("pm grant com.morad.mobox android.permission.ACCESS_COARSE_LOCATION")
            if self.shell_ok(
                "am start -a com.morad.mobox.ACTION_PAIR_MAGIC_MOUSE "
                "-n com.morad.mobox/.MainActivity --activity-clear-top"
            ):
                return True
        return self.open_tv_accessories()

    def open_tv_accessories(self) -> bool:
        """Open Android TV's real Add Accessory screen (CONNECT_INPUT)."""
        if self.shell_ok("am start -a com.google.android.intent.action.CONNECT_INPUT"):
            return True
        return self.shell_ok(
            "am start -n com.android.tv.settings/.accessories.AddAccessoryActivity"
        )

    def get_media_volume(self) -> tuple[Optional[int], int]:
        """Read Android STREAM_MUSIC (stream 3) current and max volume."""
        out = self.shell("media volume --stream 3 --get 2>&1", timeout=10)
        m = re.search(r"volume is (\d+) in range \[0\.\.(\d+)\]", out)
        if m:
            return int(m.group(1)), int(m.group(2))
        raw = self.get_setting("system", "volume_music_hdmi")
        if raw.isdigit():
            return int(raw), 15
        return None, 15

    def set_media_volume(self, level: int = 15) -> bool:
        """Set Android STREAM_MUSIC (stream 3) volume (0..15)."""
        clamped = max(0, min(15, int(level)))
        ok = self.shell_ok(f"media volume --stream 3 --set {clamped}", timeout=10)
        self.put_setting("system", "volume_music_hdmi", clamped)
        self.put_setting("system", "volume_music", clamped)
        return ok

    def is_keep_awake_running(self) -> bool:
        """True only when MoBox's foreground KeepAwakeService is actually alive."""
        out = self.shell("dumpsys activity services com.morad.mobox", timeout=10)
        return "KeepAwakeService" in out and "isForeground=true" in out

    def enable_aerial_views_screensaver(self) -> bool:
        """Register Aerial Views as the DreamService (launched manually or via MoBox)."""
        pkg = "com.neilturner.aerialviews"
        dream = f"{pkg}/.ui.screensaver.DreamActivity"
        self.shell_ok(f"pm grant {pkg} android.permission.READ_EXTERNAL_STORAGE")
        self.shell_ok(f"pm grant {pkg} android.permission.WRITE_EXTERNAL_STORAGE")
        self.shell_ok(f"appops set {pkg} SYSTEM_ALERT_WINDOW allow")
        ok1 = self.put_setting("secure", "screensaver_components", dream)
        ok2 = self.put_setting("secure", "screensaver_default_component", dream)
        return ok1 and ok2

    def start_screensaver_now(self) -> bool:
        """Launch Aerial Views 4K Space & Nature slideshow on the TV (Android 9+ safe)."""
        out = self.shell("cmd dreams start-dreaming").strip().lower()
        if out and "no shell command" not in out and "error" not in out:
            return True
        # Android 9 (MIBOX4) has no `cmd dreams start-dreaming`; open Aerial Views directly.
        return self.launch("com.neilturner.aerialviews/.ui.MainActivity")

    def disconnect(self, target: Optional[str] = None) -> None:
        self.run(["disconnect"] + ([target] if target else []), timeout=15)

    def start_server(self) -> None:
        self.run(["start-server"], timeout=25)

    def enable_tcpip(self, port: int = 5555) -> bool:
        """Switch a USB-connected device into Wi-Fi adb mode."""
        return self.shell_ok(f"setprop service.adb.tcp.port {port}") and self.shell_ok(
            "stop adbd; start adbd"
        )

    # ------------------------------------------------------------------ device info

    def prop(self, name: str) -> str:
        return self.shell(f"getprop {name}").strip()

    def wlan_ip(self) -> Optional[str]:
        out = self.shell("ip -f inet addr show wlan0 2>/dev/null")
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
        return m.group(1) if m else None

    def info(self) -> dict:
        return {
            "model": self.prop("ro.product.model"),
            "product": self.prop("ro.product.name"),
            "sdk": self.prop("ro.build.version.sdk"),
            "release": self.prop("ro.build.version.release"),
            "abi": self.prop("ro.product.cpu.abi"),
            "build": self.prop("ro.build.version.incremental")
            or self.prop("ro.build.display.id"),
        }

    def abis(self) -> list[str]:
        """All ABIs the device supports, best first."""
        raw = self.prop("ro.product.cpu.abilist") or self.prop("ro.product.cpu.abi")
        return [a.strip() for a in raw.split(",") if a.strip()]

    def mem_available_kb(self) -> Optional[int]:
        out = self.shell("cat /proc/meminfo")
        m = re.search(r"MemAvailable:\s+(\d+)", out)
        return int(m.group(1)) if m else None

    def is_installed(self, package: str) -> bool:
        return package in self.shell(f"pm list packages -u {package}").strip()

    def is_enabled(self, package: str) -> bool:
        out = self.shell(f"dumpsys package {package}")
        m = re.search(r"enabled=(\d+)", out)
        if not m:
            return self.is_installed(package) and package not in self.shell(
                "pm list packages -d"
            )
        return m.group(1) == "0"

    def launcher_activity(self, package: str) -> Optional[str]:
        """Find a MAIN/LAUNCHER component for a package, if it has one."""
        out = self.shell(
            "cmd package query-activities --brief "
            "-a android.intent.action.MAIN -c android.intent.category.LAUNCHER"
        )
        for line in out.splitlines():
            line = line.strip()
            if line.startswith(package + "/"):
                return line
        return None

    # ------------------------------------------------------------------ mutations

    def disable(self, package: str) -> tuple[bool, str]:
        out = self.shell(f"pm disable-user --user 0 {package}").strip()
        ok = "new state: disabled" in out or "disabled-user" in out
        if ok and self.shell(f"pm list packages -d {package}").strip():
            return True, "disabled"
        return False, out or "no-op"

    def enable(self, package: str) -> tuple[bool, str]:
        out = self.shell(f"pm enable --user 0 {package}").strip()
        ok = "new state: enabled" in out
        return ok, out or "no-op"

    def set_home(self, component: str) -> bool:
        return self.shell_ok(f"cmd package set-home-activity --user 0 {component}")

    def launch(self, component: str) -> bool:
        out = self.shell(f"am start -n {component} 2>&1")
        return "Error" not in out and "Exception" not in out

    def put_setting(self, namespace: str, key: str, value) -> bool:
        return self.shell_ok(f"settings put {namespace} {key} {value}")

    def get_setting(self, namespace: str, key: str) -> str:
        return self.shell(f"settings get {namespace} {key}").strip()

    def push(self, local: Path, remote: str) -> bool:
        rc, _, err = self.run(["push", str(local), remote], timeout=300)
        return rc == 0

    def install(self, apk: Path, *, reinstall: bool = True, downgrade: bool = True) -> tuple[bool, str]:
        args = ["install"]
        if reinstall:
            args.append("-r")
        if downgrade:
            args.append("-d")
        args.append(str(apk))
        try:
            rc, out, err = self.run(args, timeout=600)
        except subprocess.TimeoutExpired:
            return False, "timed out"
        text = (out + err).strip()
        if "Success" in text:
            return True, text
        return False, explain_install_failure(text)

    def allow_install_packages(self, package: str) -> bool:
        """Let an app launch the installer itself, so its own updater works.

        Apps that ship their own updater (the Beam launcher, for one) cannot
        start the package installer on Android TV until this is granted.
        """
        return self.shell_ok(
            f"appops set {package} REQUEST_INSTALL_PACKAGES allow"
        )

    def install_past_play_protect(
        self, apk: Path, *, reinstall: bool = True, downgrade: bool = True
    ) -> tuple[bool, str]:
        """Install with the package verifier off, then restore the old setting.

        Play Protect rejects sideloaded APKs with
        INSTALL_FAILED_VERIFICATION_FAILURE before the installer ever looks at
        the file. Turning `package_verifier_enable` off for the length of one
        install gets past it; the previous value goes back in a `finally`, so a
        failed or interrupted install cannot leave the box unprotected.
        """
        previous = ""
        try:
            previous = self.get_setting("global", VERIFIER_SETTING)
        except (AdbError, subprocess.TimeoutExpired):
            pass
        self.shell(f"settings put global {VERIFIER_SETTING} 0")
        try:
            return self.install(apk, reinstall=reinstall, downgrade=downgrade)
        finally:
            restore = previous if previous in {"0", "1"} else "1"
            try:
                self.shell(f"settings put global {VERIFIER_SETTING} {restore}")
            except (AdbError, subprocess.TimeoutExpired):
                pass

    def wake(self) -> None:
        self.shell("input keyevent KEYCODE_WAKEUP")

    def go_home(self) -> None:
        self.shell("input keyevent KEYCODE_HOME")


def current_platform_tools_hint() -> str:
    if sys.platform == "darwin":
        return "brew install --cask android-platform-tools"
    if sys.platform.startswith("linux"):
        return "sudo apt install adb"
    return "Download platform-tools from developer.android.com/tools/releases/platform-tools"
