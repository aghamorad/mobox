"""MoBox paired phone and browser companion.

The default server is loopback-only. Sharing requires an explicit private Wi-Fi
listener and an ephemeral pairing link. Opening a page reads a snapshot; only
an authenticated, intentional command checks or changes a selected TV.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import secrets
import shlex
import os
import socket
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from . import __version__, catalog
from .adb import Adb, AdbError
from .discover import FirmwareReport, inspect_firmware
from .downloader import resolve_url
from .tasks import Fixer, Plan, Result
from .updater import check_for_updates, get_local_commit

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
ICON_PATH = (
    REPO_ROOT / "MoBoxApp" / "icon-preview.png"
    if (REPO_ROOT / "MoBoxApp" / "icon-preview.png").is_file()
    else REPO_ROOT / "MoBoxIcon.png"
)

REMOTE_KEYCODES: dict[str, int] = {
    "UP": 19,
    "DOWN": 20,
    "LEFT": 21,
    "RIGHT": 22,
    "OK": 23,
    "BACK": 4,
    "HOME": 3,
    "MENU": 82,
    "VOL_UP": 24,
    "VOL_DOWN": 25,
    "MUTE": 164,
    "PLAY_PAUSE": 85,
}


def get_lan_ip() -> str:
    """Return this computer's primary LAN IPv4 address for phone QR/links."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.168.0.1", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    return "127.0.0.1"


class MoBoxWebState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.operation = threading.Lock()
        self.draining = False
        self.result_ok: Optional[bool] = None
        self.commit = "local"
        self.lan_ip = "127.0.0.1"
        self.disabled = frozenset()
        self.disabled_known = False
        self.adb: Optional[Adb] = None
        self.fw: Optional[FirmwareReport] = None
        self.busy: bool = False
        self.step_idx: int = 0
        self.step_total: int = 5
        self.step_label: str = "Ready"
        self.logs: deque[str] = deque(maxlen=250)
        self.last_refresh: float = 0.0
        self.cache_dir = Path(
            os.environ.get("MIBOX_FIXER_CACHE")
            or Path.home() / ".cache" / "mibox-fixer"
        )

    def log(self, line: str) -> None:
        with self.lock:
            # A verbose helper must not retain an unbounded line in a visible progress log.
            self.logs.append(line if len(line) <= 2048 else line[:2047] + "…")

    def clear_device(self) -> None:
        with self.lock:
            self.adb = self.fw = None
            self.disabled = frozenset()
            self.disabled_known = False
            self.last_refresh = 0

    def inspect_selected(self, adb: Adb) -> None:
        """Publish one complete, explicitly requested read; never substitute a target."""
        try:
            if "feature:android.software.leanback" not in adb.shell("pm list features", check=True).splitlines():
                raise AdbError("The selected device is not reporting Android TV support.")
            fw = inspect_firmware(adb)
            if fw.model in ("", "Unknown") or fw.sdk in ("", "?"):
                raise AdbError("The TV did not return a readable model and firmware.")
            pkg_lines = adb.shell("pm list packages -d", timeout=10, check=True).splitlines()
            disabled = frozenset(line[8:].strip() for line in pkg_lines if line.startswith("package:"))
        except Exception:
            self.clear_device()
            raise
        with self.lock:
            self.adb, self.fw, self.disabled = adb, fw, disabled
            self.disabled_known = True
            self.last_refresh = time.time()

    def connect_selected(self, host: str = "") -> None:
        if host:
            try:
                ip = ipaddress.IPv4Address(host)
            except ValueError:
                raise ValueError("Enter the TV’s private IPv4 address without a port.") from None
            if not any(ip in block for block in PRIVATE_NETWORKS):
                raise ValueError("Enter the TV’s private Wi-Fi address.")
            self.clear_device()
            adb = Adb()
            if not adb.connect(str(ip)):
                raise AdbError("The selected TV did not connect.")
        else:
            with self.lock:
                adb = self.adb
            if adb is None:
                # Read only already-paired known TV models; ambiguity requires a human choice.
                adb = Adb()
                matches = [d for d in Adb.devices(adb.binary, server_port=adb.server_port)
                           if d.is_ready and d.model.upper().replace("_", "") in {"MIBOX4", "MIBOX3", "MIBOX", "MIBOXS"}]
                if len(matches) != 1:
                    raise AdbError("Enter the IP of the TV you want to control.")
                adb.serial = matches[0].serial
        self.inspect_selected(adb)

    def progress(self) -> dict[str, Any]:
        with self.lock:
            return dict(busy=self.busy, step=self.step_idx, total=self.step_total,
                        label=self.step_label, ok=self.result_ok, logs=list(self.logs)[-60:])

    def set_step(self, i: int, n: int, text: str) -> None:
        with self.lock:
            self.step_idx, self.step_total, self.step_label = i, n, text

    def to_dict(self) -> dict[str, Any]:
        with self.lock:
            adb, fw = self.adb, self.fw
            disabled_set, known = self.disabled, self.disabled_known
            progress = self.progress()
            inspected = self.last_refresh
        abis = fw.abis if fw else ["armeabi-v7a"]
        apps_payload = []
        for a in catalog.APPS:
            try:
                url, asset_name = resolve_url(a, abis)
            except Exception:  # noqa: BLE001
                url, asset_name = "", a.asset or ""
            apps_payload.append({
                "key": a.key,
                "title": a.title,
                "package": a.package,
                "detail": a.detail,
                "version": a.version,
                "asset": asset_name,
                "download_url": url,
                "installed": bool(fw and fw.installed_apps.get(a.key)),
                "simple_default": a.key in Fixer.MOBOX_SIMPLE_APPS,
                "can_launch": bool(a.component),
            })

        bloat_payload = [
            {
                "package": b.package,
                "title": b.title,
                "category": b.category,
                "detail": b.detail,
                "default": b.default,
                "danger": b.danger,
                "disabled": b.package in disabled_set,
                "state_known": known,
            }
            for b in catalog.BLOAT
        ]

        return {
            "version": __version__,
            "commit": self.commit,
            "lan_ip": self.lan_ip,
            "inspected_at": inspected,
            "connected": bool(adb and adb.serial and fw),
            "serial": adb.serial if adb else None,
            "busy": progress["busy"],
            "progress": progress,
            "logs": progress["logs"],
            "firmware": {
                "model": fw.model,
                "product": fw.product,
                "android_release": fw.android_release,
                "sdk": fw.sdk,
                "build_id": fw.build_id,
                "security_patch": fw.security_patch,
                "kernel": fw.kernel,
                "arch_label": fw.arch_label,
                "abis": fw.abis,
                "free_storage_mb": fw.free_storage_mb,
                "free_ram_mb": fw.free_ram_mb,
                "hdmi_cec_enabled": fw.hdmi_cec_enabled,
                "hdmi_auto_device_off": fw.hdmi_auto_device_off,
                "hdmi_auto_tv_off": fw.hdmi_auto_tv_off,
                "hdmi_one_touch_play": fw.hdmi_one_touch_play,
                "wake_guard_running": fw.wake_guard_running,
                "sleep_timeout_ms": fw.sleep_timeout_ms,
                "tv_wake_ready": fw.tv_wake_ready,
                "media_volume": fw.media_volume,
                "media_volume_max": fw.media_volume_max,
                "audio_full_volume": fw.audio_full_volume,
                "hid_drivers": fw.hid_drivers,
                "bonded_bluetooth": fw.bonded_bluetooth,
                "has_magicmouse_driver": fw.has_magicmouse_driver,
                "matvt_active": fw.matvt_active,
                "aerialviews_active": fw.aerialviews_active,
                "plain_summary": fw.plain_summary(),
            } if fw else None,
            "apps": apps_payload,
            "bloat": bloat_payload,
        }


STATE = MoBoxWebState()


PRIVATE_NETWORKS = tuple(ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


class MoBoxHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        super().end_headers()

    def error_json(self, message: str, status: int) -> None:
        self._send_json({"ok": False, "error": message}, status)

    def trusted(self, api: bool) -> bool:
        hosts = self.headers.get_all("Host") or []
        origin = self.headers.get_all("Origin") or []
        if (len(hosts) != 1 or hosts[0] not in self.server.allowed_hosts
                or (origin and origin != ["http://" + hosts[0]])
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            self.error_json("This address or origin is not allowed.", 403)
            return False
        if api:
            auth = self.headers.get_all("Authorization") or []
            if len(auth) != 1 or not secrets.compare_digest(auth[0].encode("latin-1"), ("Bearer " + self.server.session_token).encode("ascii")):
                self.error_json("Reopen the private link from MoBox on your Mac.", 401)
                return False
        return True

    def _send_json(self, data: dict[str, Any], status: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: Path, content_type: str) -> None:
        if not path.is_file():
            self.send_error(404)
            return
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(403)
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if not self.trusted(parsed.path.startswith("/api/")):
            return
        if parsed.path in ("/", "/index.html"):
            self._send_file(WEB_DIR / "index.html", "text/html; charset=utf-8")
        elif parsed.path == "/icon.png":
            self._send_file(ICON_PATH, "image/png")
        elif parsed.path == "/benign-monster-octopus.png":
            self._send_file(WEB_DIR / "benign-monster-octopus.png", "image/png")
        elif parsed.path == "/api/status":
            if parsed.query:
                self.error_json("Use the explicit scan button.", 405)
            else:
                self._send_json(STATE.to_dict())
        elif parsed.path == "/api/progress":
            self._send_json(STATE.progress())
        elif parsed.path == "/api/update-check":
            st = check_for_updates()
            self._send_json({
                "local": st.short_local,
                "remote": st.short_remote,
                "message": st.remote_message,
                "update_available": st.update_available,
            })
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self.trusted(True):
            return
        if path not in {"/api/connect", "/api/scan", "/api/simple-setup", "/api/action", "/api/quiesce"}:
            self.error_json("Unknown command.", 404)
            return
        if self.headers.get_content_type() != "application/json":
            self.error_json("A JSON request is required.", 415)
            return
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,6}", lengths[0]) or self.headers.get("Transfer-Encoding"):
            self.error_json("A bounded request length is required.", 400)
            return
        length = int(lengths[0])
        if length > 8192:
            self.error_json("Request is too large.", 413)
            return
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, RecursionError, OSError):
            self.error_json("Expected one JSON object.", 400)
            return
        if not STATE.operation.acquire(blocking=False):
            self.error_json("Another operation is in progress.", 409)
            return
        handed_to_worker = False
        try:
            # Atomically deny future commands before the native owner restarts a child
            # to change sharing mode. A cached "not busy" status alone is not a barrier.
            if path == "/api/quiesce":
                if self.server.server_address[0] != "127.0.0.1" or self.client_address[0] != "127.0.0.1":
                    self.error_json("Only the Mac can stop this helper.", 403)
                else:
                    STATE.draining = True
                    self._send_json({"ok": True})
                return
            if STATE.draining:
                self.error_json("MoBox is restarting. Wait for the new session.", 409)
                return
            if path in {"/api/connect", "/api/scan"}:
                if path == "/api/connect" and (not isinstance(body.get("host"), str) or not body["host"].strip()):
                    raise ValueError("Enter the IP of your TV.")
                STATE.connect_selected(body.get("host","").strip() if path == "/api/connect" else "")
                st = STATE.to_dict()
                self._send_json({"ok": True, "state": st} if path == "/api/connect" else {**st,"ok":True})
                return
            with STATE.lock:
                adb = STATE.adb
                matches_selection = bool(adb and STATE.fw and adb.serial and adb.serial == body.get("serial"))
            if not matches_selection:
                self.error_json("The selected TV changed. Refresh and choose it again.", 409)
                return
            kind = "simple_setup" if path == "/api/simple-setup" else body.get("kind")
            if kind in {"simple_setup", "install_app", "debloat_safe"}:
                if kind == "install_app" and body.get("app") not in catalog.APPS_BY_KEY:
                    raise ValueError("Unknown app.")
                with STATE.lock:
                    STATE.busy = True
                    STATE.result_ok = None
                    STATE.set_step(0, 5 if kind == "simple_setup" else 1, "Starting…")
                try:
                    threading.Thread(target=self.worker, args=(adb,kind,body.get("app","")), daemon=True).start()
                    handed_to_worker = True
                except RuntimeError:
                    with STATE.lock:
                        STATE.busy = False
                        STATE.result_ok = False
                        STATE.step_label = "Could not start."
                    raise
                self._send_json({"ok": True, "queued": True, "message": "Started."}, 202)
            else:
                result = self.action(adb,kind,body)
                self._send_json({"ok": result.ok, "message": result.message, **({} if result.ok else {"error":result.message})},
                                200 if result.ok else 422)
        except (ValueError, TypeError):
            self.error_json("Invalid command or selection.", 400)
        except Exception as exc:
            message = str(exc) if isinstance(exc, AdbError) else "The TV did not confirm the requested operation."
            self.error_json(message, 409)
        finally:
            if not handed_to_worker:
                STATE.operation.release()

    @staticmethod
    def worker(adb: Adb, kind: str, key: str) -> None:
        ok, label = False, "Operation failed. Refresh the TV and try again."
        try:
            fixer = Fixer(adb, STATE.cache_dir, report=STATE.log)
            if kind == "simple_setup":
                results = fixer.do_mobox_simple_setup(progress=STATE.set_step)
            elif kind == "install_app":
                results = list(fixer.do_install([key]))
                if results and all(r.ok for r in results):
                    if key == "matvt":
                        results.append(fixer.do_enable_matvt())
                    elif key == "aerialviews":
                        results.append(fixer.do_enable_aerialviews())
            else:
                results = fixer.do_debloat([b.package for b in catalog.BLOAT if b.default and not b.danger])
            failed = next((r.message for r in results if not r.ok), None)
            ok = bool(results) and failed is None
            label = "Completed." if ok else (failed or "No result was returned.")
            if ok:
                try:
                    STATE.inspect_selected(adb)
                except Exception:
                    ok, label = False,"Operation finished but the TV state could not be verified."
        except Exception:
            pass
        finally:
            with STATE.lock:
                STATE.result_ok, STATE.step_label, STATE.busy = ok, label, False
                if ok:
                    STATE.step_idx = STATE.step_total
            STATE.operation.release()

    @staticmethod
    def action(adb: Adb, kind: str, body: dict[str, Any]) -> Result:
        refresh = False
        if kind == "key":
            key = body.get("key")
            if key not in REMOTE_KEYCODES:
                raise ValueError
            ok = adb.shell_ok(f"input keyevent {REMOTE_KEYCODES[key]}")
        elif kind == "pointer":
            msg = body.get("cmd")
            if not isinstance(msg, str) or len(msg) > 80 or not re.fullmatch(r"(?:C|R|CENTER|M -?\d{1,4}(?:\.\d{1,3})? -?\d{1,4}(?:\.\d{1,3})?|S -?\d{1,4}(?:\.\d{1,3})?)", msg):
                raise ValueError
            host = ipaddress.IPv4Address((adb.serial or "").split(":")[0])
            if not any(host in block for block in PRIVATE_NETWORKS):
                raise ValueError
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.sendto(msg.encode("ascii"), (str(host), 8766))
            return Result(True,"Pointer request sent; TV delivery is not confirmed.")
        elif kind == "text":
            text = body.get("text")
            if not isinstance(text,str) or not text or len(text)>1024 or any(not 32 <= ord(c) < 127 for c in text) or "%s" in text:
                raise ValueError
            ok = adb.shell_ok("input text " + shlex.quote(text.replace(" ", "%s")))
        elif kind == "slideshow":
            ok = adb.enable_aerial_views_screensaver() and adb.start_screensaver_now()
        elif kind == "bluetooth":
            ok = adb.open_bluetooth_settings()
        elif kind == "tv_accessories":
            ok = adb.open_tv_accessories()
        elif kind in {"max_volume", "set_volume"}:
            level = 15 if kind == "max_volume" else body.get("level")
            if type(level) is not int or not 0 <= level <= 15:
                raise ValueError
            ok = adb.set_media_volume(level)
            refresh = True
        elif kind == "tv_wake_fix":
            results = Fixer(adb, STATE.cache_dir, report=STATE.log).do_tune(
                Plan(tune_animations=True,stay_awake=True,clear_recommendations=False,set_home=False))
            ok = bool(results) and all(r.ok for r in results)
            refresh = True
        elif kind == "enable_matvt":
            ok = adb.enable_matvt_service()
            refresh = True
        elif kind == "launch_app":
            app = catalog.APPS_BY_KEY.get(body.get("app"))
            if not app or not app.component:
                raise ValueError
            ok = adb.launch(app.component)
        elif kind == "set_home":
            key = body.get("app")
            if key not in catalog.APPS_BY_KEY:
                raise ValueError
            result = Fixer(adb, STATE.cache_dir, report=STATE.log).do_set_home(key)
            return result
        elif kind == "toggle_package":
            pkg, disable = body.get("package"), body.get("disable")
            item = catalog.BLOAT_BY_PACKAGE.get(pkg)
            if not item or (disable and item.danger) or type(disable) is not bool:
                raise ValueError
            ok, _ = adb.disable(pkg) if disable else adb.enable(pkg)
            refresh = True
        else:
            raise ValueError
        if ok and refresh:
            STATE.inspect_selected(adb)
            if kind == "tv_wake_fix":
                ok = bool(STATE.fw and STATE.fw.tv_wake_ready)
            elif kind in {"max_volume","set_volume"}:
                ok = bool(STATE.fw and STATE.fw.media_volume == level)
            elif kind == "toggle_package":
                ok = (pkg in STATE.disabled) == disable
            elif kind == "enable_matvt":
                ok = bool(STATE.fw and STATE.fw.matvt_active)
        return Result(ok, "Request accepted." if ok else "The TV did not confirm the requested change.")


class BoundedHTTPServer(ThreadingHTTPServer):
    """Slow or overlapping clients cannot allocate an unbounded thread per request."""
    def __init__(self, address, handler):
        self.slots = threading.BoundedSemaphore(16)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        try:
            request.settimeout(8)
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def start_background_server(preferred_port: int = 8765, *, share=False, token=None) -> tuple[ThreadingHTTPServer, int]:
    token = token if token is not None else secrets.token_urlsafe(32)
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise ValueError("Invalid session token.")
    lan = get_lan_ip() if share else "127.0.0.1"
    if share and not any(ipaddress.IPv4Address(lan) in block for block in PRIVATE_NETWORKS):
        raise ValueError("Private Wi-Fi is not available; sharing stayed off.")
    # Two exact interfaces. No wildcard listen, port hunting, or public/VPN aliases.
    httpd = BoundedHTTPServer(("127.0.0.1", preferred_port), MoBoxHTTPHandler)
    port = httpd.server_port
    servers = [httpd]
    try:
        if share:
            servers.append(BoundedHTTPServer((lan, port), MoBoxHTTPHandler))
        for srv in servers:
            srv.session_token = token
            srv.lan_ip = lan
            srv.allowed_hosts = {f"{h}:{port}" for h in (("127.0.0.1","localhost") if srv is httpd else (lan,))}
        STATE.commit = get_local_commit()[:7] or "local"
        STATE.lan_ip = lan
        httpd.phone_server = servers[1] if share else None
        for srv in servers:
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        return httpd, port
    except BaseException:
        for srv in servers:
            srv.server_close()
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="MoBox local web helper")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--share", action="store_true", help="explicitly share on trusted private Wi-Fi (HTTP, not encrypted)")
    args = parser.parse_args()
    managed = os.environ.get("MOBOX_SESSION_TOKEN")
    httpd, port = start_background_server(args.port, share=args.share, token=managed)
    if managed:
        print(f"MOBOX_READY {port}", flush=True)
    else:
        print(f"Open this private link: http://{httpd.lan_ip}:{port}/#token={httpd.session_token}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        for srv in (httpd.phone_server, httpd):
            if srv:
                srv.shutdown()
                srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
