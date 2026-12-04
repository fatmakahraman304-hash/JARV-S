"""
dashboard/server.py — FRIDAY Local HTTP Dashboard

LAN dashboard with bearer sessions and optional HTTPS. An explicit HTTPS
configuration must have a usable local certificate before serving controls.

Install deps:  pip install fastapi "uvicorn[standard]" cryptography
"""

import asyncio
import base64
import hashlib
import re
import secrets
import socket
import string
import threading
import time
from pathlib import Path

_DEPS_OK = False
try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
    import uvicorn
    _DEPS_OK = True
except ImportError:
    pass

# python-multipart is required for file uploads — optional dependency
_UPLOAD_OK = False
try:
    from importlib.metadata import version
    from fastapi import UploadFile, File as FastAPIFile
    version("python-multipart")
    _UPLOAD_OK = True
except Exception:
    pass

BASE_DIR    = Path(__file__).resolve().parent.parent
STATIC_DIR  = Path(__file__).parent / "static"
# The port people TYPE, and the port the app actually runs on.
#
# They are not the same, and that is the fix for the most confusing failure
# this dashboard had. A bare `192.168.1.108:8000` typed into a phone browser is
# tried over HTTP; against a TLS listener that means the connection is accepted,
# found to carry no handshake, and closed — which Chrome reports as "refused to
# connect". The server is running perfectly and the user is told it is off.
#
# So the port people reach for answers in the protocol they reach for it with,
# and sends them one hop to the secure one. The QR code carries the secure URL
# directly, so it never takes the hop.
PORT        = 8000      # HTTP, redirects to SECURE_PORT
SECURE_PORT = 8001      # HTTPS, the dashboard itself
MAX_UPLOAD_MB = 500

# What the phone can put on a paired TV screen.
_SCREEN_KINDS = ("video", "url", "image", "text", "clear", "home")

# The running server, for plugins that show things on the TV (see send_to_screen).
ACTIVE = None


def _app_version() -> str:
    """Which version of FRIDAY is running (the commit), so open phone and TV
    pages can notice an update and reload themselves."""
    try:
        import json as _json
        st = BASE_DIR / ".aether-update.json"
        if st.exists():
            sha = _json.loads(st.read_text("utf-8")).get("sha", "")
            if sha:
                return sha[:12]
    except Exception:
        pass
    try:
        head = (BASE_DIR / ".git" / "HEAD").read_text("utf-8").strip()
        if head.startswith("ref:"):
            ref = BASE_DIR / ".git" / head.split(" ", 1)[1]
            if ref.exists():
                return ref.read_text("utf-8").strip()[:12]
            packed = BASE_DIR / ".git" / "packed-refs"
            for line in packed.read_text("utf-8").splitlines() if packed.exists() else []:
                if line.endswith(head.split(" ", 1)[1]):
                    return line.split(" ", 1)[0][:12]
        return head[:12]
    except Exception:
        return ""


def _make_uploads_dir() -> Path:
    """Return (and create) the cross-platform uploads folder."""
    for candidate in [
        Path.home() / "Downloads" / "FRIDAY Uploads",
        Path.home() / "Documents" / "FRIDAY Uploads",
        BASE_DIR / "uploads",
    ]:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            pass
    return BASE_DIR / "uploads"


UPLOADS_DIR = _make_uploads_dir()

def _get_gemini_key() -> str | None:
    try:
        from memory.config_manager import read_config
        return read_config(BASE_DIR / "config" / "api_keys.json").get("gemini_api_key")
    except Exception:
        return None

_KEY_CHARS = [c for c in (string.ascii_uppercase + string.digits)
              if c not in ('O', 'I', 'L', '0', '1')]

# ── AES-256-CBC ───────────────────────────────────────────────────────────────
from core.identity import LEGACY_AES_SALT
_AES_SALT = LEGACY_AES_SALT


# Rounds for the pairing key -> AES key derivation.
#
# WHY THIS IS NOT ONE ROUND OF SHA-256, WHICH IS WHAT IT WAS
#     The pairing key is short because a person has to read it off a screen and
#     type it into a phone. Eight characters from a 31-letter alphabet is about
#     forty bits — fine against someone guessing at the login endpoint, which
#     is rate limited below, and NOT fine against someone who captured one
#     encrypted command and can guess offline as fast as their GPU allows.
#
#     At one round of SHA-256 that offline search is seconds. PBKDF2 at 200k
#     rounds makes each guess about five orders of magnitude more expensive
#     while costing this server ~80 ms once per session, at pairing time, where
#     nobody is waiting on a millisecond.
_KDF_ROUNDS = 200_000


def _derive_key(session_key: str) -> bytes:
    """Pairing key → 32-byte AES-256 key, deliberately slowly. See _KDF_ROUNDS."""
    return hashlib.pbkdf2_hmac(
        "sha256", session_key.encode("utf-8"), _AES_SALT, _KDF_ROUNDS, dklen=32
    )


def _decrypt(aes_key: bytes, enc_b64: str) -> str:
    """Decrypt base64(nonce[12] ‖ ciphertext‖tag) with AES-256-GCM.

    GCM RATHER THAN THE CBC THIS REPLACES
        CBC has no authentication. It hides a message and does nothing to stop
        one being CHANGED: an attacker on the same network can flip bits in the
        ciphertext and the server decrypts whatever falls out, with no way to
        tell. For a channel whose whole purpose is carrying commands to an
        assistant that opens applications and sends messages, "the text was
        secret" is the smaller half of what matters — "the text is the one that
        was sent" is the other half, and CBC never provided it.

        GCM authenticates as it decrypts. A single altered byte raises
        InvalidTag and the request is refused rather than obeyed.

    The old CBC path is not kept as a fallback on purpose. An attacker who can
    choose which format the server accepts can simply choose the weak one, and
    a downgrade left available is a downgrade that will be used.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = base64.b64decode(enc_b64)
    if len(raw) < 13:
        raise ValueError("ciphertext too short to contain a nonce")
    nonce, payload = raw[:12], raw[12:]
    return AESGCM(aes_key).decrypt(nonce, payload, None).decode("utf-8")


_BLOCK_CACHE = None


def blocking_firewall_rules() -> list:
    """Inbound Windows BLOCK rules aimed at the interpreter running this app.

    Public, read-only and never elevated, so the interface can warn about the
    one failure that is invisible from inside the app: a block rule overrides
    every allow rule, so the server listens correctly and the phone still
    cannot reach it. Empty on every other platform and whenever nothing is
    blocked.

    -> [(rule name, program path), ...]
    """
    import sys
    if sys.platform != "win32":
        return []

    # Cached for the process. Reading every inbound rule costs about a second,
    # and this is called from the Qt thread when the Remote Control panel
    # opens — a second of frozen interface every time, for an answer that only
    # changes when somebody edits their firewall.
    global _BLOCK_CACHE
    if _BLOCK_CACHE is not None:
        return _BLOCK_CACHE
    import os
    import subprocess

    py_exe = sys.executable
    sibling = os.path.join(
        os.path.dirname(py_exe),
        "pythonw.exe" if py_exe.lower().endswith("python.exe") else "python.exe")
    wanted = {py_exe.lower()}
    if os.path.exists(sibling):
        wanted.add(sibling.lower())

    found: list = []
    try:
        r = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule",
             "name=all", "dir=in", "verbose"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=20,
        )
        name = program = None
        for line in r.stdout.splitlines():
            if line.startswith("Rule Name:"):
                name = line.split(":", 1)[1].strip()
                program = None
            elif line.startswith("Program:"):
                program = line.split(":", 1)[1].strip().lower()
            elif line.startswith("Action:"):
                if (name and program and program in wanted
                        and line.split(":", 1)[1].strip().lower() == "block"
                        and (name, program) not in found):
                    found.append((name, program))
    except Exception as exc:
        print(f"[Dashboard] could not read the firewall rules: {exc}")
    _BLOCK_CACHE = found
    return found


_ACCESS_ASKED = False


def report_network_access(*ports: int) -> bool:
    """Read-only, never elevated: can a phone reach the dashboard? Prints why
    not. Called at startup instead of fixing anything.

    WHY STARTUP NO LONGER FIXES IT
        It used to repair the firewall on every launch, and repairing it needs
        administrator rights — so the app greeted people with Windows' "allow
        this app to make changes to your device?" dialog before it had done
        anything. On a machine where a Windows firewall popup had once been
        cancelled, that block rule came back and so did the dialog, every
        single start. For an open-source app that is the worst first
        impression available: an unexplained request for admin. The repair now
        happens only when somebody opens REMOTE CONTROL — the one feature that
        needs it — where the dialog has an obvious reason.
    """
    import sys
    if sys.platform != "win32":
        return True
    try:
        blocked = blocking_firewall_rules()
    except Exception:
        return True
    if blocked:
        print("[Dashboard] Windows Firewall is blocking this Python from the "
              "network — the phone dashboard will not connect until that is "
              "fixed. Open REMOTE CONTROL to fix it (Windows will ask once).")
        return False
    return True


def fix_network_access(*ports: int) -> None:
    """Make the dashboard reachable from the phone — at most once per run,
    and only because the user asked for the phone dashboard."""
    global _ACCESS_ASKED
    if _ACCESS_ASKED:
        return
    _ACCESS_ASKED = True
    _ensure_network_access(*ports)


def _ensure_network_access(*ports: int) -> None:
    """Cross-platform, best-effort: open port in the OS firewall for LAN access.

    Runs in a background thread. Only ever reached through fix_network_access,
    i.e. from the user opening REMOTE CONTROL — never at startup.

    Windows : writes a .bat file, runs it elevated via Windows ShellExecuteW
              (native UAC dialog, guaranteed to appear). One-time setup.
    macOS   : osascript admin dialog if the Application Firewall is on.
    Linux   : pkexec GUI → sudo -n → prints manual command as fallback.
    """
    import sys, subprocess, os, tempfile, threading

    # ── Windows ──────────────────────────────────────────────────────────────
    if sys.platform == "win32":
        import ctypes, time

        # Every port in one pass. Called once per port, this asked for
        # elevation once per port — two UAC dialogs for one dashboard, and two
        # racing .bat files whose output interleaved into contradictory
        # messages on the console.
        port_rules = {pt: f"FRIDAY Dashboard Port {pt}" for pt in ports}
        prog_rule  = "FRIDAY Dashboard Python"

        # BOTH interpreters, because the app runs under either one.
        #
        # THIS IS THE BUG THAT MADE THE PHONE UNREACHABLE FROM THE SHORTCUT.
        #     Started from an editor the app runs under `python.exe`. The
        #     desktop shortcut targets `pythonw.exe`, so that there is no
        #     console window — a different executable, and Windows Firewall
        #     rules are per-executable. Allowing one said nothing about the
        #     other, and the symptom was a dashboard that worked when launched
        #     one way and "refused to connect" when launched the other, on the
        #     same machine and the same network.
        py_exe = sys.executable
        _sibling = os.path.join(os.path.dirname(py_exe),
                                "pythonw.exe" if py_exe.lower().endswith("python.exe")
                                else "python.exe")
        py_exes = [py_exe] + ([_sibling] if os.path.exists(_sibling) else [])

        def _netsh_rule_exists(name: str) -> bool:
            try:
                r = subprocess.run(
                    ["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                )
                return r.returncode == 0 and "No rules match" not in r.stdout
            except Exception:
                return False

        def _network_is_public() -> bool:
            try:
                r = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "(Get-NetConnectionProfile | "
                     "Where-Object {$_.NetworkCategory -eq 'Public'} | "
                     "Measure-Object).Count"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6,
                )
                return r.stdout.strip() not in ("", "0")
            except Exception:
                return False

        # One implementation, at module scope — see blocking_firewall_rules().
        # There were briefly two, and they disagreed about their return type,
        # which surfaced as 'too many values to unpack' in the error path.
        blocked      = blocking_firewall_rules()
        missing_ports = [pt for pt, nm in port_rules.items()
                         if not _netsh_rule_exists(nm)]
        need_prog    = not _netsh_rule_exists(prog_rule)
        if _network_is_public():
            print("[Dashboard] This network is set to Public in Windows, which "
                  "blocks phones on it. If it is your own network, set it to "
                  "Private in Settings > Network & internet. FRIDAY will not "
                  "change that for you — on public Wi-Fi it would expose this "
                  "computer.")
        need_private = False

        if blocked:
            print(f"[Dashboard] Windows is BLOCKING inbound connections to "
                  f"{', '.join(sorted(set(os.path.basename(e) for e in py_exes)))} "
                  f"({len(blocked)} block rule(s)). Your phone cannot reach the "
                  f"dashboard until those are removed — asking for permission "
                  f"to do that now.")

        if not missing_ports and not need_prog and not need_private and not blocked:
            return  # already fully configured

        # Build a .bat file — netsh + powershell, runs fast when elevated
        bat_lines = ["@echo off"]
        if need_private:
            bat_lines.append(
                'powershell -NoProfile -NonInteractive -Command "'
                'Get-NetConnectionProfile | '
                "Where-Object {$_.NetworkCategory -eq 'Public'} | "
                'Set-NetConnectionProfile -NetworkCategory Private"'
            )
        for pt in missing_ports:
            bat_lines.append(
                f'netsh advfirewall firewall add rule '
                f'name="{port_rules[pt]}" protocol=TCP dir=in '
                f'localport={pt} action=allow'
            )
        # Remove the blocks FIRST. Adding an allow rule beside a block rule
        # changes nothing at all — Windows resolves the conflict in the block's
        # favour — so this is the line that actually fixes the connection.
        for rule_name in blocked:
            bat_lines.append(
                f'netsh advfirewall firewall delete rule '
                f'name="{rule_name}" dir=in'
            )

        if need_prog or blocked:
            # One allow rule per interpreter. `add rule` with an existing name
            # appends rather than replacing, so deleting first keeps this from
            # accumulating a new copy on every launch.
            bat_lines.append(
                f'netsh advfirewall firewall delete rule name="{prog_rule}" dir=in'
            )
            for exe in py_exes:
                bat_lines.append(
                    f'netsh advfirewall firewall add rule '
                    f'name="{prog_rule}" dir=in action=allow '
                    f'program="{exe}" enable=yes'
                )

        # Say what will be attempted, so a UAC prompt nobody expected has a
        # reason attached to it in the terminal.
        if blocked:
            print("[Dashboard] The Windows prompt about to appear is FRIDAY "
                  "removing those block rules. Declining it leaves the phone "
                  "dashboard unreachable, and nothing else is affected.")

        bat_body = "\r\n".join(bat_lines) + "\r\n"
        fd, bat_path = tempfile.mkstemp(suffix=".bat", prefix="aether_fw_")
        try:
            os.write(fd, bat_body.encode("mbcs"))   # Windows cmd.exe expects ANSI
            os.close(fd)
        except Exception:
            try:
                os.close(fd)
            except Exception:
                pass
            return

        # ── Try running directly (succeeds when already admin) ────────────────
        try:
            r = subprocess.run(
                [bat_path], capture_output=True, timeout=8, shell=True
            )
            if r.returncode == 0:
                print(f"[Dashboard] Firewall configured for {', '.join(str(pt) for pt in ports)}.")
                try:
                    os.unlink(bat_path)
                except Exception:
                    pass
                return
        except Exception:
            pass

        # ── ShellExecuteW: native UAC elevation (most reliable on Windows) ────
        # ShellExecuteW with verb "runas" always shows the UAC dialog regardless
        # of UAC level settings. Non-blocking — uvicorn is already running.
        print("[Dashboard] One-time network setup required.")
        print("[Dashboard] >>> A Windows security dialog will appear — click 'Yes' <<<")
        try:
            ret = ctypes.windll.shell32.ShellExecuteW(
                None,       # hwnd  (no parent window)
                "runas",    # verb  (request elevation)
                bat_path,   # file  (our .bat)
                None,       # params
                None,       # working dir
                0,          # SW_HIDE (run without a visible cmd window)
            )
            if int(ret) > 32:
                # ShellExecuteW returns immediately; bat finishes in ~1 second.
                # Sleep briefly so the rules are in place before the first retry.
                time.sleep(2)
                # CHECK, DO NOT ASSUME. ShellExecuteW succeeding means the
                # dialog was accepted, not that netsh did what was asked — and
                # the whole point of this release is not to report an outcome
                # nobody looked at.
                still = blocking_firewall_rules()
                if still:
                    print("[Dashboard] ⚠️  Windows is STILL blocking inbound "
                          "connections to this interpreter.")
                    print("[Dashboard] ⚠️  Remove these by hand in Windows "
                          "Defender Firewall > Inbound Rules: "
                          + ", ".join(sorted({n for n, _ in still})))
                else:
                    print(f"[Dashboard] Network setup complete — "
                          f"{', '.join(str(pt) for pt in ports)} open.")
                    print("[Dashboard] Refresh your phone browser to connect.")
            else:
                print("[Dashboard] Setup was not allowed.")
                if blocked:
                    print("[Dashboard] Your phone CANNOT reach the dashboard "
                          "until this is done: Windows has block rules for "
                          + ", ".join(sorted({n for n, _ in blocked}))
                          + " which override every allow rule.")
                    print("[Dashboard] Either restart FRIDAY and accept the "
                          "prompt, or delete those rules in Windows Defender "
                          "Firewall > Inbound Rules.")
                else:
                    print("[Dashboard] Phone connections may fail until FRIDAY "
                          "is run as Administrator.")
        except Exception as e:
            print(f"[Dashboard] Firewall setup error: {e}")
        finally:
            # Cleanup after the bat has had time to run
            def _cleanup(path: str) -> None:
                time.sleep(5)
                try:
                    os.unlink(path)
                except Exception:
                    pass
            threading.Thread(target=_cleanup, args=(bat_path,), daemon=True).start()
        return

    # ── macOS ─────────────────────────────────────────────────────────────────
    if sys.platform == "darwin":
        fw_ctl = "/usr/libexec/ApplicationFirewall/socketfilterfw"
        try:
            r = subprocess.run(
                [fw_ctl, "--getglobalstate"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            )
            if "disabled" in r.stdout.lower():
                return  # firewall off — nothing to do

            py = sys.executable
            listed = subprocess.run(
                [fw_ctl, "--listapps"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            )
            if py in listed.stdout:
                return  # already allowed

            print("[Dashboard] One-time network setup — enter your password in the macOS dialog.")
            subprocess.run(
                ["osascript", "-e",
                 f'do shell script "{fw_ctl} --add {py} && {fw_ctl} --unblockapp {py}"'
                 f' with administrator privileges'],
                timeout=60,
            )
        except Exception:
            pass  # macOS firewall is off by default — silent failure is fine
        return

    # ── Linux ─────────────────────────────────────────────────────────────────
    def _privileged(cmd: list[str]) -> bool:
        for prefix in (["pkexec"], ["sudo", "-n"]):
            try:
                r = subprocess.run(prefix + cmd, capture_output=True, timeout=30)
                if r.returncode == 0:
                    return True
            except Exception:
                pass
        return False

    if not ports:
        return

    def _check(command):
        try:
            return subprocess.run(command, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            return None

    ufw = _check(["ufw", "status"])
    if ufw and ufw.returncode == 0 and "status: active" in ufw.stdout.lower():
        for port in ports:
            if _privileged(["ufw", "allow", f"{port}/tcp"]):
                print(f"[Dashboard] ufw: port {port} allowed.")
            else:
                print(f"[Dashboard] Run manually: sudo ufw allow {port}/tcp")
        return

    firewalld = _check(["firewall-cmd", "--state"])
    if firewalld and firewalld.returncode == 0 and firewalld.stdout.strip() == "running":
        opened = []
        for port in ports:
            if _privileged(["firewall-cmd", "--add-port", f"{port}/tcp", "--permanent"]):
                opened.append(port)
            else:
                print(f"[Dashboard] firewalld: could not configure port {port}.")
        if opened and _privileged(["firewall-cmd", "--reload"]):
            print(f"[Dashboard] firewalld: ports {', '.join(map(str, opened))} allowed.")
        elif opened:
            print("[Dashboard] firewalld: configured rules could not be reloaded.")
        return

    iptables = _check(["iptables", "-L", "INPUT", "-n"])
    if iptables and iptables.returncode == 0:
        for port in ports:
            if _privileged(["iptables", "-A", "INPUT", "-p", "tcp", "--dport", str(port), "-j", "ACCEPT"]):
                print(f"[Dashboard] iptables: port {port} opened.")
            else:
                print(f"[Dashboard] iptables: could not open port {port}.")


# ── helpers ───────────────────────────────────────────────────────────────────

def _local_ip() -> str:
    """Return the best LAN-facing IPv4 address, no internet required."""
    # Method 1: route trick (fast, works when internet is available)
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.5)
                s.connect((probe, 80))
                ip = s.getsockname()[0]
            if not ip.startswith("127."):
                return ip
        except Exception:
            pass

    # Method 2: hostname resolution (works offline on most systems)
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if not ip.startswith("127."):
            return ip
    except Exception:
        pass

    # Method 3: enumerate all interfaces (fully offline, no external deps)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass

    return "127.0.0.1"


def _ensure_certs() -> bool:
    """
    Make sure config/certs holds a TLS key pair, generating a self-signed one the
    first time the dashboard runs.

    The pair is deliberately NOT shipped in the repository. A private key that
    every user downloads is the same as having no private key at all: anyone can
    present a certificate that matches it. Generating locally gives each install
    its own key, costs about a second, and happens exactly once.

    Returns True when a usable pair exists afterwards; False leaves the caller on
    plain HTTP, which still works — the QR code simply encodes http:// instead.
    """
    certs = BASE_DIR / "config" / "certs"
    key_p = certs / "aether.key"
    crt_p = certs / "aether.crt"
    if key_p.exists() and crt_p.exists():
        return True

    try:
        import datetime
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        print("[Dashboard] cryptography not installed — HTTPS unavailable.")
        print("[Dashboard] For HTTPS run:  pip install cryptography")
        return False

    try:
        certs.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        who = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, "FRIDAY Dashboard"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "FRIDAY"),
        ])

        # The SAN has to cover every address the phone might use: the LAN IP the
        # QR code encodes, plus localhost when testing on the machine itself.
        alt = [x509.DNSName("localhost"),
               x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
        try:
            lan = _local_ip()
            if not lan.startswith("127."):
                alt.append(x509.IPAddress(ipaddress.IPv4Address(lan)))
        except Exception:
            pass          # no LAN address resolvable — localhost entries still work

        # Timezone-aware UTC: datetime.utcnow() is deprecated from Python 3.12 on,
        # and the builder normalises aware values to UTC itself.
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(who)
            .issuer_name(who)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )

        key_p.write_bytes(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
        crt_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

        try:
            import os as _os
            _os.chmod(key_p, 0o600)   # best effort — largely a no-op on Windows
        except Exception:
            pass

        print(f"[Dashboard] Generated a self-signed certificate for this machine: {certs}")
        return True
    except Exception as e:
        print(f"[Dashboard] Certificate generation failed ({e}) — HTTPS unavailable.")
        return False


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


# ── DashboardServer ───────────────────────────────────────────────────────────

# How long an auth token stays valid, and how many failed logins an address
# gets before it has to wait.
#
# The old code had neither. A token, once issued, worked until the process
# ended — no expiry, no logout — and /login accepted unlimited guesses at the
# pairing key as fast as a script could send them. Eight characters is a large
# space, but "large" is not the same as "let them try forever": the point of a
# limit is that an attacker's cost grows while a person who mistypes their key
# twice never notices it exists.
_TOKEN_TTL_SECONDS = 12 * 3600
_LOGIN_MAX_TRIES   = 6
_LOGIN_WINDOW      = 300.0      # seconds the counter looks back over
_LOGIN_LOCKOUT     = 300.0      # seconds an address waits after using them up


class _Throttle:
    """Failed-attempt counter, per client address.

    Deliberately tiny and in memory: it protects a pairing key that is itself
    only alive for ten minutes, so nothing here needs to survive a restart.
    Successful logins clear the count, which keeps a household on one address
    from locking itself out because somebody fumbled the code once.
    """

    def __init__(self):
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked_for(self, who: str) -> float:
        """Seconds this address must wait, or 0."""
        now = time.time()
        with self._lock:
            tries = [t for t in self._fails.get(who, []) if now - t < _LOGIN_WINDOW]
            self._fails[who] = tries
            if len(tries) < _LOGIN_MAX_TRIES:
                return 0.0
            return max(0.0, _LOGIN_LOCKOUT - (now - tries[-1]))

    def record_failure(self, who: str) -> None:
        with self._lock:
            self._fails.setdefault(who, []).append(time.time())

    def clear(self, who: str) -> None:
        with self._lock:
            self._fails.pop(who, None)


class DashboardServer:

    def __init__(self):
        self._ip                          = _local_ip()
        # token -> issued-at. A set had no way to expire anything; this does,
        # and `_auth` sweeps as it reads so nothing has to run a timer.
        self._tokens: dict[str, float]    = {}
        self._token_keys: dict[str, str]  = {}   # auth_token → session_key
        self._aes_cache:  dict[str, bytes]= {}   # session_key → AES bytes
        self._clients: dict[WebSocket, str] = {}
        self._history: list[dict]         = []
        self._command_queue               = asyncio.Queue()
        self._wake_callback               = None
        self._realtime_active             = lambda: False
        self._realtime_phone_command      = None
        self._phone_audio_allowed         = lambda token: False
        self._realtime_phone_audio         = None
        self._realtime_recording          = False
        self._connect_callback            = None
        self._scan_callback               = None
        self._pending_keys: dict[str, float] = {}
        self._throttle                    = _Throttle()
        self._hello_throttle              = _Throttle()   # TV pairing requests
        self._device_sessions: dict[str, dict] = {}  # device_token → {session_key}
        self._phone_audio_queue: asyncio.Queue    = asyncio.Queue(maxsize=200)
        self._uploads_dir                 = UPLOADS_DIR
        # Set by serve() when the port could not be taken, so the UI can say
        # why the QR code leads nowhere instead of showing it regardless.
        self._bind_error: str = ""
        self._login_html                  = _read("login.html")
        self._app_html                    = _read("app.html")
        self._tv_html                     = _read("tv.html")
        # Devices: the other computers running FRIDAY (found by broadcast) and
        # the big screens paired to this one. See dashboard/devices.py.
        from dashboard.devices import Discovery, ScreenRegistry, self_info
        self._self_info                   = lambda: self_info(self.get_url())
        self._discovery                   = Discovery(self._self_info)
        self._screens                     = ScreenRegistry()
        self._screen_ws: dict             = {}   # websocket -> screen id
        self._loop                        = None
        self._state                       = "idle"    # idle | thinking | speaking | sleeping
        self._last_level_at               = 0.0
        self._update_callback             = None
        self.version                      = _app_version()
        self.app                          = self._build_app()
        global ACTIVE
        ACTIVE = self

    def set_scan_callback(self, callback):
        self._scan_callback = callback

    # ── one-time key management ───────────────────────────────────────────

    def new_key(self, expiry_secs: int = 600) -> str:
        now = time.time()
        self._pending_keys = {k: v for k, v in self._pending_keys.items() if v > now}
        key = ''.join(secrets.choice(_KEY_CHARS) for _ in range(8))
        self._pending_keys[key] = now + expiry_secs
        return key

    @staticmethod
    def _ssl_enabled() -> bool:
        """Is HTTPS switched on? Off unless the user asked for it.

        WHY THE DEFAULT IS PLAIN HTTP, AFTER A RELEASE THAT MADE TLS MANDATORY
            The certificate has to be self-signed — there is no certificate
            authority on earth that will vouch for 192.168.1.108 — and a phone
            treats a self-signed certificate as an attack. Chrome shows a
            full-page interstitial; a QR scanner that opens links in its own
            in-app browser often shows nothing at all and offers no way to
            proceed, because those views deliberately have no "Advanced" button.

            So the practical result of requiring TLS was a dashboard nobody
            could reach, which is not a more secure product than one they can.
            The pairing key, the rate limit, the token expiry and the
            revoke-all-devices fix are all unaffected and all still apply.

            What IS lost over plain HTTP is the AES-GCM layer, because
            `crypto.subtle` does not exist outside a secure context. The page
            says so on its own badge rather than pretending, and commands then
            travel the local network in clear — which is what this dashboard
            did for every release before this one.

            Turn it on with "dashboard_https": true in config/api_keys.json if
            the network is one where that matters; the certificate is generated
            automatically and you will have to accept it once per device.
        """
        try:
            from memory.config_manager import read_config
            if not read_config(BASE_DIR / "config" / "api_keys.json").get("dashboard_https"):
                return False
        except Exception:
            return False
        certs = BASE_DIR / "config" / "certs"
        return (certs / "aether.key").exists() and (certs / "aether.crt").exists()

    def get_url(self) -> str:
        """The full URL the QR code carries — always with its scheme, so a
        scanner never has to guess."""
        if self._ssl_enabled():
            return f"https://{self._ip}:{SECURE_PORT}"
        return f"http://{self._ip}:{PORT}"

    def get_manual_url(self) -> str:
        """What to type into a phone browser by hand.

        Points at the redirect port when TLS is on, because a bare `ip:port`
        typed into a browser is tried over HTTP — and HTTP against the TLS port
        looks exactly like the server being switched off. The redirector speaks
        HTTP, so it answers, and sends the browser on to the secure page.
        """
        return f"{self._ip}:{PORT}"

    def _aes_key(self, session_key: str) -> bytes:
        if session_key not in self._aes_cache:
            self._aes_cache[session_key] = _derive_key(session_key)
        return self._aes_cache[session_key]

    def _decrypt(self, token: str, enc_b64: str) -> str | None:
        sk = self._token_keys.get(token)
        if not sk:
            return None
        try:
            return _decrypt(self._aes_key(sk), enc_b64)
        except Exception:
            return None

    # ── callbacks ────────────────────────────────────────────────────────

    def set_wake_callback(self, fn) -> None:
        self._wake_callback = fn

    def set_realtime_phone_callbacks(self, active, command, *, audio_allowed=None, audio_command=None) -> None:
        self._realtime_active = active
        self._realtime_phone_command = command
        self._phone_audio_allowed = audio_allowed or (lambda token: False)
        self._realtime_phone_audio = audio_command

    def _route_realtime_phone(self, token, text):
        if not self._valid(token) or not isinstance(text, str) or not 0 < len(text.strip()) <= 4000:
            return {"ok": False, "status": "rejected"}
        if self._realtime_phone_command is None:
            return {"ok": False, "status": "unavailable"}
        return self._realtime_phone_command(token, text.strip())

    async def _record_realtime_phone(self, websocket, token):
        from providers.realtime_recall import MAX_PHONE_BYTES, valid_phone_pcm
        def allowed():
            return (self._realtime_active() and self._valid(token)
                    and self._phone_audio_allowed(token))
        if (websocket.url.scheme != "wss" or self._realtime_recording
                or self._realtime_phone_audio is None or not allowed()):
            await websocket.close(code=4003)
            return
        self._realtime_recording = True
        pcm = bytearray()
        try:
            await websocket.accept()
            await websocket.send_json({"type": "realtime_recording", "max_seconds": 15})
            async with asyncio.timeout(25):
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    if not allowed():
                        await websocket.close(code=4003)
                        return
                    if message.get("text") == "submit":
                        result = (self._realtime_phone_audio(token, bytes(pcm)) if valid_phone_pcm(bytes(pcm))
                                  else {"ok": False, "status": "rejected"})
                        await websocket.send_json({"type": "realtime_command_status", **result})
                        await websocket.close(code=1000)
                        return
                    chunk = message.get("bytes")
                    if not isinstance(chunk, bytes) or not chunk or len(chunk) % 2 or len(pcm) + len(chunk) > MAX_PHONE_BYTES:
                        await websocket.close(code=1009)
                        return
                    pcm.extend(chunk)
        except (TimeoutError, WebSocketDisconnect):
            try:
                await websocket.close(code=1000)
            except Exception:
                pass
        finally:
            pcm.clear()
            self._realtime_recording = False

    def set_connect_callback(self, fn) -> None:
        self._connect_callback = fn

    def set_update_callback(self, fn) -> None:
        """fn() presses GÜNCELLE on this computer (thread-safe)."""
        self._update_callback = fn

    # ── broadcast ────────────────────────────────────────────────────────

    def _valid(self, tok: str) -> bool:
        """Is this token live? Expired ones are dropped as they are found,
        which keeps the sweep free and needs no background timer."""
        if not tok:
            return False
        issued = self._tokens.get(tok)
        if issued is None:
            return False
        if time.time() - issued > _TOKEN_TTL_SECONDS:
            self._tokens.pop(tok, None)
            self._token_keys.pop(tok, None)
            return False
        return True

    def private_phone_socket(self, token):
        """Require one live secure controller socket, never a TV or a token fanout."""
        if not self._valid(token):
            return None
        matches = [ws for ws, tok in list(self._clients.items())
                   if tok == token and ws not in self._screen_ws
                   and getattr(ws.url, "scheme", "") == "wss"]
        return matches[0] if len(matches) == 1 else None

    async def deliver_private_phone_reply(self, socket, token, pcm, allowed):
        from providers.realtime_phone_reply import reply_message
        if not allowed() or self.private_phone_socket(token) is not socket:
            return False
        message = reply_message(pcm)
        if not allowed() or self.private_phone_socket(token) is not socket:
            return False
        try:
            await asyncio.wait_for(socket.send_json(message), timeout=5)
        except Exception:
            return False
        return True

    async def broadcast(self, msg: dict, history: bool = True) -> None:
        if history:
            self._history.append(msg)
            if len(self._history) > 300:
                self._history = self._history[-300:]
        dead: set[WebSocket] = set()
        for ws, token in list(self._clients.items()):
            try:
                screen = self._screen_ws.get(ws)
                if not screen and not self._valid(token):
                    dead.add(ws)
                    await ws.close(code=4001)
                    continue
                if screen and msg.get("type") == "screen" and msg.get("target") not in ("all", screen):
                    continue
                await ws.send_json(msg)
            except Exception:
                dead.add(ws)
        for ws in dead:
            self._clients.pop(ws, None)
            self._screen_ws.pop(ws, None)

    # ── thread-safe hooks for the rest of the app ────────────────────────

    def notify(self, msg: dict, history: bool = False) -> None:
        """Send to every phone and screen from ANY thread."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.broadcast(msg, history)))
        except Exception:
            pass

    def set_state(self, state: str) -> None:
        """idle | thinking | speaking | sleeping — drives the phone's reactor,
        status line and waveform, and the TV screen."""
        if state == self._state:
            return
        self._state = state
        self.notify({"type": "state", "state": state})

    def level(self, value: float) -> None:
        """FRIDAY's voice level while speaking, at most ~8 times a second."""
        now = time.monotonic()
        if now - self._last_level_at < 0.12:
            return
        self._last_level_at = now
        self.notify({"type": "level", "v": round(max(0.0, min(1.0, float(value))), 3)})

    def send_to_screen(self, kind: str, value: str = "", title: str = "",
                       screen: str = "all") -> str:
        """Show something on the paired TV screens. Returns a short sentence."""
        if kind not in _SCREEN_KINDS:
            return "Ekrana bu tür içerik gönderilemiyor."
        if not self._screen_ws:
            return ("Bağlı bir TV ekranı yok. Televizyonun tarayıcısında "
                    f"{self.get_manual_url()}/tv adresini aç ve kodu telefondan gir.")
        self.notify({"type": "screen", "target": screen or "all", "kind": kind,
                     "value": str(value)[:2000], "title": str(title)[:200]})
        return "Televizyona gönderildi."

    def devices(self) -> dict:
        online = set(self._screen_ws.values())
        return {"self": {**self._self_info(), "online": True, "state": self._state},
                "peers": self._discovery.peers(),
                "screens": self._screens.listing(online)}

    # ── FastAPI app ───────────────────────────────────────────────────────

    def _build_app(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None)
        # The phone page of one computer talks to the other FRIDAY computers'
        # dashboards directly. Auth is a bearer token in a header (no cookies),
        # so allowing any origin exposes nothing a token does not already gate.
        try:
            from fastapi.middleware.cors import CORSMiddleware
            app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                               allow_headers=["*"])
        except Exception:
            pass

        def _auth(req: Request) -> bool:
            return self._valid(req.headers.get("authorization", "")
                          .removeprefix("Bearer ").strip())

        def _who(req: Request) -> str:
            """The client address a throttle counts against."""
            return (getattr(getattr(req, "client", None), "host", "") or "unknown")

        @app.get("/login", response_class=HTMLResponse)
        async def login_page():
            return HTMLResponse(self._login_html)

        @app.get("/", response_class=HTMLResponse)
        async def index():
            # Auth is handled client-side via sessionStorage bearer token.
            # Server-side header auth can't work here because browser navigations
            # don't send custom headers (location.href doesn't carry Authorization).
            html = (self._app_html
                    .replace("__IP__", self._ip)
                    .replace("__PORT__", str(PORT)))
            return HTMLResponse(html)

        @app.post("/login")
        async def login(req: Request):
            who  = _who(req)
            wait = self._throttle.blocked_for(who)
            if wait > 0:
                # 429 rather than 401 on purpose: it tells an honest user why
                # their correct key was refused, and it tells a script that
                # guessing is not working.
                return JSONResponse(
                    {"ok": False,
                     "error": f"Too many attempts. Try again in "
                              f"{int(wait) + 1} seconds."},
                    status_code=429,
                )
            body    = await req.json()
            entered = str(body.get("pin", "")).strip().upper()
            now     = time.time()
            if entered in self._pending_keys and self._pending_keys[entered] > now:
                self._throttle.clear(who)
                del self._pending_keys[entered]          # one-time use
                tok = secrets.token_urlsafe(32)
                self._tokens[tok] = time.time()
                self._token_keys[tok] = entered
                self._aes_key(entered)                   # pre-derive & cache
                if self._connect_callback:
                    self._connect_callback()
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": "Remote connection established."}
                ))
                dev_tok = secrets.token_urlsafe(32)
                self._device_sessions[dev_tok] = {"session_key": entered}
                # Bearer token in response body — no cookies needed (works on any browser/HTTP)
                return JSONResponse({"ok": True, "token": tok, "device_token": dev_tok,
                                     "device": self._self_info()})
            self._throttle.record_failure(who)
            return JSONResponse({"ok": False, "error": "Invalid or expired key"},
                                status_code=401)

        @app.get("/auto-login")
        async def auto_login(key: str = ""):
            """QR code target — validates one-time key, creates session, redirects phone."""
            now = time.time()
            if not key or key not in self._pending_keys or self._pending_keys[key] <= now:
                return HTMLResponse("""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">
<style>
  body{background:#07090f;color:#dde3ed;font-family:sans-serif;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}
  h2{color:#f87171;margin-bottom:12px}p{color:#5e6a7e;font-size:14px}
</style></head>
<body><div><h2>Link Expired</h2>
<p>Press <strong style="color:#dde3ed">Remote Control</strong> in FRIDAY to get a new QR code.</p>
</div></body></html>""")

            del self._pending_keys[key]
            tok     = secrets.token_urlsafe(32)
            dev_tok = secrets.token_urlsafe(32)
            self._tokens[tok] = time.time()
            self._token_keys[tok] = key
            self._aes_key(key)
            self._device_sessions[dev_tok] = {"session_key": key}

            if self._connect_callback:
                self._connect_callback()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Remote connection established via QR code."}
            ))

            return HTMLResponse(f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">
<style>
  body{{background:#07090f;color:#dde3ed;font-family:sans-serif;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}}
  p{{color:#5e6a7e;font-size:14px}}
</style></head>
<body>
<script>
  sessionStorage.setItem('aether_token','{tok}');
  sessionStorage.setItem('aether_key','{key}');
  localStorage.setItem('aether_device_token','{dev_tok}');
  setTimeout(function(){{location.replace('/')}},400);
</script>
<p>Connecting to FRIDAY…</p>
</body></html>""")

        @app.post("/api/device-login")
        async def device_login_ep(req: Request):
            """Return a fresh auth token for a previously paired device token."""
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False}, status_code=400)
            dev_tok = (body.get("device_token") or "").strip()
            if not dev_tok or dev_tok not in self._device_sessions:
                return JSONResponse({"ok": False}, status_code=401)
            session_key = self._device_sessions[dev_tok]["session_key"]
            tok = secrets.token_urlsafe(32)
            self._tokens[tok] = time.time()
            self._token_keys[tok] = session_key
            self._aes_key(session_key)
            if self._connect_callback:
                self._connect_callback()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Known device reconnected automatically."}
            ))
            return JSONResponse({"ok": True, "token": tok, "key": session_key})

        @app.post("/api/revoke-devices")
        async def revoke_devices(req: Request):
            """Invalidate all persistent device tokens (admin action)."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            # ALSO drop the live tokens, which this did not do.
            #
            # It cleared the remembered devices and left every session those
            # devices had already opened working until the app restarted — so
            # "revoke all devices" revoked nothing anybody was currently using,
            # which is the one case somebody presses it for.
            #
            # The caller's own token is kept, or pressing the button would log
            # out the person who pressed it.
            mine  = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            count = len(self._device_sessions)
            live  = len(self._tokens) - (1 if mine in self._tokens else 0)
            self._device_sessions.clear()
            keep = self._tokens.get(mine)
            self._tokens.clear()
            self._token_keys = {k: v for k, v in self._token_keys.items() if k == mine}
            if keep is not None:
                self._tokens[mine] = keep
            return JSONResponse({"ok": True, "revoked": count, "sessions_ended": live})

        @app.post("/api/command")
        async def command(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body  = await req.json()
            token = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            enc   = body.get("enc", "")
            if enc:
                text = self._decrypt(token, enc)
                if text is None:
                    return JSONResponse({"error": "Decryption failed"}, status_code=400)
            else:
                text = (body.get("text") or "").strip()
            if self._realtime_active():
                result = self._route_realtime_phone(token, text)
                return JSONResponse(result, status_code=202 if result.get("ok") else 403)
            if text:
                await self._command_queue.put(text)
                self.set_state("thinking")
                asyncio.create_task(self.broadcast({
                    "type": "log", "speaker": "user", "text": text,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}))
                if self._wake_callback:
                    self._wake_callback()
            return JSONResponse({"ok": True})

        from core import camera_photo
        from dashboard import coffee_fortune

        fortune_lock = asyncio.Lock()

        @app.post("/api/coffee-fortune")
        async def fortune(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Oturum sona erdi. QR koduyla yeniden bağlan."}, status_code=401)
            content_type = req.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type not in camera_photo.PHOTO_TYPES:
                return JSONResponse({"error": "JPEG, PNG veya WebP fotoğrafı seç."}, status_code=415)
            if fortune_lock.locked():
                return JSONResponse({"error": "Bir fincan yorumlanıyor. Biraz sonra tekrar dene."}, status_code=429)
            async with fortune_lock:
                try:
                    data = bytearray()
                    async with asyncio.timeout(30):
                        async for chunk in req.stream():
                            if len(data) + len(chunk) > camera_photo.MAX_PHOTO_BYTES:
                                return JSONResponse({"error": "Fotoğraf 8 MB sınırını aşıyor."}, status_code=413)
                            data.extend(chunk)
                    result = await asyncio.to_thread(coffee_fortune.read_fortune, bytes(data))
                except camera_photo.InvalidPhoto as exc:
                    return JSONResponse({"error": str(exc)}, status_code=400)
                except TimeoutError:
                    return JSONResponse({"error": "Fotoğraf yüklenirken süre doldu."}, status_code=408)
                except Exception:
                    return JSONResponse(
                        {"error": "Gemini fotoğrafı yorumlayamadı. FRIDAY’ın API anahtarını, bağlantısını ve kotasını kontrol et."},
                        status_code=502,
                    )
                return JSONResponse({"reading": result}, headers={"Cache-Control": "no-store"})

        @app.post("/api/camera-scan")
        async def scan_camera(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Oturum sona erdi. QR koduyla yeniden bağlan."}, status_code=401)
            content_type = req.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type not in camera_photo.PHOTO_TYPES:
                return JSONResponse({"error": "JPEG, PNG veya WebP fotoğrafı seç."}, status_code=415)
            if self._scan_callback is None:
                return JSONResponse({"error": "FRIDAY masaüstü bağlantısı hazır değil."}, status_code=503)

            from core.camera_scan import analyze, ScanBusy

            data = bytearray()
            try:
                async with asyncio.timeout(30):
                    async for chunk in req.stream():
                        if len(data) + len(chunk) > camera_photo.MAX_PHOTO_BYTES:
                            return JSONResponse({"error": "Fotoğraf 8 MB sınırını aşıyor."}, status_code=413)
                        data.extend(chunk)
                jpeg, result = await asyncio.to_thread(analyze, bytes(data), "Telefon kamerası")
            except camera_photo.InvalidPhoto as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            except ScanBusy as exc:
                return JSONResponse({"error": str(exc)}, status_code=429)
            except TimeoutError:
                return JSONResponse({"error": "Fotoğraf yüklenirken süre doldu."}, status_code=408)
            if not _auth(req):
                return JSONResponse({"error": "Oturum sona erdi. QR koduyla yeniden bağlan."}, status_code=401)
            self._scan_callback(jpeg, result)
            return JSONResponse(result, headers={"Cache-Control": "no-store"})

        # ── devices: computers, screens, quick controls ──────────────────────

        @app.get("/api/info")
        async def info_ep():
            return JSONResponse({**self._self_info(), "state": self._state,
                                 "version": self.version})

        @app.post("/api/update")
        async def update_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if not self._update_callback:
                return JSONResponse({"ok": False, "message": "Güncelleme bu bilgisayarda başlatılamıyor"})
            try:
                self._update_callback()
            except Exception as exc:
                return JSONResponse({"ok": False, "message": f"Güncelleme başlatılamadı: {exc}"})
            asyncio.create_task(self.broadcast({"type": "sys", "text": "Güncelleme başladı."}))
            return JSONResponse({"ok": True, "message": "Güncelleme başladı; FRIDAY kendini yeniden açacak."})

        @app.post('/api/workspace')
        async def workspace_command(req: Request):
            headers={'Cache-Control':'no-store'}
            if req.url.scheme!='https' or not req.headers.get('authorization','').startswith('Bearer ') or not _auth(req):
                return JSONResponse({'error':'Secure controller session required'},status_code=403,headers=headers)
            raw=await req.body()
            if len(raw)>60000:return JSONResponse({'error':'Command too large'},status_code=413,headers=headers)
            try:
                import json
                from core.workspace_commands import dispatch
                command=json.loads(raw)
                result=await asyncio.to_thread(dispatch,command)
                return JSONResponse(result,headers=headers)
            except (ValueError,TypeError,KeyError):
                return JSONResponse({'error':'Invalid FRIDAY command'},status_code=400,headers=headers)
            except Exception:
                return JSONResponse({'error':'FRIDAY command center unavailable'},status_code=503,headers=headers)

        @app.get('/api/workspace/artifact/{name}')
        async def workspace_artifact(req: Request,name: str):
            if req.url.scheme!='https' or not req.headers.get('authorization','').startswith('Bearer ') or not _auth(req):
                return JSONResponse({'error':'Secure controller session required'},status_code=403)
            try:
                from core.workspace_service import ensure
                from integrations.workspace.engine.media import output_path
                controller=await asyncio.to_thread(ensure)
                path=output_path(controller.server.store,name)
                if not path.is_file():raise ValueError('not found')
                return FileResponse(path,filename=path.name,headers={'Cache-Control':'no-store'})
            except (ValueError,OSError):return JSONResponse({'error':'Artifact unavailable'},status_code=404)

        @app.get('/assets/workspace.js')
        async def workspace_script():
            from fastapi.responses import Response
            path=Path(__file__).resolve().parent.parent/'web'/'workspace.js'
            return Response(path.read_text(encoding='utf-8'),media_type='application/javascript',headers={'Cache-Control':'no-cache'})

        @app.get("/api/task-status")
        async def task_status(req: Request):
            if req.url.scheme != "https" or not _auth(req):
                return JSONResponse({"error": "Secure controller session required"}, status_code=403)
            from core.tasks import desktop
            engine = desktop.engine()
            if engine is None:
                return JSONResponse({"error": "Task engine unavailable"}, status_code=503)
            return JSONResponse({"tasks": engine.store.recent_statuses()}, headers={"Cache-Control": "no-store"})

        @app.post("/api/task-status/{task_id}/cancel")
        async def cancel_pending_task(req: Request, task_id: str):
            headers = {"Cache-Control": "no-store"}
            if (req.url.scheme != "https"
                    or not req.headers.get("authorization", "").startswith("Bearer ")
                    or not _auth(req)):
                return JSONResponse({"error": "Secure controller session required"},
                                    status_code=403, headers=headers)
            from core.tasks import desktop
            engine = desktop.engine()
            if engine is None:
                return JSONResponse({"error": "Task engine unavailable"},
                                    status_code=503, headers=headers)
            try:
                cancelled = engine.cancel_pending_from_controller(task_id)
            except Exception:
                # A write may have succeeded before a later notification failed.
                return JSONResponse({"error": "Outcome unavailable; refresh task status"},
                                    status_code=503, headers=headers)
            if not cancelled:
                return JSONResponse({"error": "Task is not eligible for remote cancellation"},
                                    status_code=409, headers=headers)
            return JSONResponse({"id": task_id, "status": "cancelled"}, headers=headers)

        @app.get("/api/devices")
        async def devices_ep(req: Request):
            screen_tok = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not _auth(req) and not self._screens.screen_for_token(screen_tok):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            return JSONResponse(self.devices())

        @app.post("/api/quick")
        async def quick_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                body = await req.json()
            except Exception:
                body = {}
            from core import remote_control
            action = str(body.get("action") or "")
            if action not in remote_control.ACTIONS:
                return JSONResponse({"ok": False, "message": "Bilinmeyen komut"}, status_code=400)
            ok, message, extra = await asyncio.get_running_loop().run_in_executor(
                None, remote_control.perform, action, int(body.get("times") or 1))
            return JSONResponse({"ok": ok, "message": message, **extra})

        _ASSETS = {"reactor.js": "application/javascript", "friday-theme.css": "text/css"}

        @app.get("/assets/{name}")
        async def asset(name: str):
            if name not in _ASSETS:
                return JSONResponse({"error": "Not found"}, status_code=404)
            from fastapi.responses import Response
            return Response(_read(name), media_type=_ASSETS[name],
                            headers={"Cache-Control": "no-cache"})

        @app.get("/tv", response_class=HTMLResponse)
        async def tv_page():
            return HTMLResponse(self._tv_html)

        @app.post("/api/screen/hello")
        async def screen_hello(req: Request):
            who = _who(req)
            if self._hello_throttle.blocked_for(who) > 0:
                return JSONResponse({"error": "Çok fazla deneme, birkaç dakika sonra yenile"},
                                    status_code=429)
            try:
                body = await req.json()
            except Exception:
                body = {}
            if body.get("local") and who in ("127.0.0.1", "::1"):
                got = self._screens.add_local()
                return JSONResponse({"state": "paired", **got})
            self._hello_throttle.record_failure(who)   # counts hellos: stops code farming
            got = self._screens.hello(str(body.get("name") or ""))
            return JSONResponse({"state": "waiting", **got,
                                 "device": self._self_info()["name"]})

        @app.get("/api/screen/poll")
        async def screen_poll(id: str = ""):
            return JSONResponse(self._screens.poll(id))

        @app.post("/api/screen/pair")
        async def screen_pair(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            got = self._screens.approve(str(body.get("code") or ""), str(body.get("name") or ""))
            if not got:
                return JSONResponse({"ok": False, "error": "Kod yanlış ya da süresi doldu"},
                                    status_code=400)
            asyncio.create_task(self.broadcast({"type": "sys", "text": f"{got['name']} bağlandı."}))
            return JSONResponse({"ok": True, **got})

        @app.post("/api/screen/remove")
        async def screen_remove(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            sid = str(body.get("id") or "")
            ok = self._screens.remove(sid)
            for ws, s_id in list(self._screen_ws.items()):
                if s_id == sid:
                    try:
                        await ws.close(code=4003)
                    except Exception:
                        pass
            return JSONResponse({"ok": ok})

        @app.post("/api/screen/send")
        async def screen_send(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            kind = str(body.get("kind") or "")
            value = str(body.get("value") or "").strip()
            title = str(body.get("title") or "")
            if kind == "youtube":
                from core import remote_control
                vid, vt = await asyncio.get_running_loop().run_in_executor(
                    None, remote_control.youtube_id, value)
                if not vid:
                    return JSONResponse({"ok": False, "message": "Video bulunamadı"})
                kind, value, title = "video", vid, title or vt
            msg = self.send_to_screen(kind, value, title, str(body.get("screen") or "all"))
            return JSONResponse({"ok": msg.startswith("Televizyona"), "message": msg})

        @app.post("/api/screen/open-local")
        async def screen_open_local(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                body = await req.json()
            except Exception:
                body = {}
            from core import remote_control
            port = SECURE_PORT if self._ssl_enabled() else PORT
            scheme = "https" if self._ssl_enabled() else "http"
            url = f"{scheme}://127.0.0.1:{port}/tv?local=1"
            ok, message = await asyncio.get_running_loop().run_in_executor(
                None, remote_control.open_screen_page, url, int(body.get("monitor") or 0))
            return JSONResponse({"ok": ok, "message": message})

        @app.post("/api/wake")
        async def wake_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if self._wake_callback:
                self._wake_callback()
            return JSONResponse({"ok": True})

        # ── Phone mic real-time audio → Gemini Live ──────────────────────────

        @app.websocket("/ws/phone-audio")
        async def phone_audio_ws(websocket: WebSocket, token: str = ""):
            tok = token.strip()
            if not self._valid(tok):
                await websocket.close(code=4001)
                return
            if self._realtime_active():
                await self._record_realtime_phone(websocket, tok)
                return
            await websocket.accept()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Phone microphone live."}
            ))
            try:
                while True:
                    data = await websocket.receive_bytes()
                    if self._realtime_active():
                        await websocket.close(code=4003)
                        break
                    if not self._valid(tok):
                        await websocket.close(code=4001)
                        break
                    try:
                        self._phone_audio_queue.put_nowait(
                            {"data": data, "mime_type": "audio/pcm"}
                        )
                    except asyncio.QueueFull:
                        pass  # drop frame rather than block
            except WebSocketDisconnect:
                pass
            finally:
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": "Phone microphone stopped."}
                ))

        # ── File sharing ──────────────────────────────────────────────────────

        def _safe_filename(raw: str) -> str:
            name = Path(raw).name                          # strip path components
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(". ")
            return name or "upload"

        if _UPLOAD_OK:
            @app.post("/api/upload")
            async def upload_file(req: Request, file: UploadFile = FastAPIFile(...)):
                if not _auth(req):
                    return JSONResponse({"error": "Unauthorized"}, status_code=401)

                safe = _safe_filename(file.filename or "upload")
                dest = self._uploads_dir / safe
                stem, suffix = Path(safe).stem, Path(safe).suffix
                counter = 1
                while dest.exists():
                    dest = self._uploads_dir / f"{stem}_{counter}{suffix}"
                    counter += 1

                size = 0
                max_bytes = MAX_UPLOAD_MB * 1024 * 1024
                try:
                    with open(dest, "wb") as fout:
                        while True:
                            chunk = await file.read(65536)
                            if not chunk:
                                break
                            size += len(chunk)
                            if size > max_bytes:
                                fout.close()
                                dest.unlink(missing_ok=True)
                                return JSONResponse(
                                    {"error": f"File too large (max {MAX_UPLOAD_MB} MB)"},
                                    status_code=413,
                                )
                            fout.write(chunk)
                except Exception as exc:
                    try:
                        dest.unlink(missing_ok=True)
                    except Exception:
                        pass
                    return JSONResponse({"error": str(exc)}, status_code=500)

                asyncio.create_task(self.broadcast({
                    "type": "file_received",
                    "name": dest.name,
                    "size": size,
                    "saved_to": str(self._uploads_dir),
                }))
                return JSONResponse({"ok": True, "name": dest.name, "size": size})
        else:
            @app.post("/api/upload")
            async def upload_unavailable(req: Request):
                return JSONResponse(
                    {"error": "File uploads require: pip install python-multipart"},
                    status_code=503,
                )

        @app.get("/api/files")
        async def list_files(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            files = []
            try:
                for f in sorted(
                    (p for p in self._uploads_dir.iterdir() if p.is_file()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                ):
                    files.append({"name": f.name, "size": f.stat().st_size})
            except Exception:
                pass
            return JSONResponse({"files": files})

        @app.get("/uploads/{filename}")
        async def download_file(filename: str, token: str = ""):
            # Auth via query param — browser <a download> can't send custom headers
            tok = token.strip()
            if not self._valid(tok):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            safe = re.sub(r'[/\\]', '', filename)
            path = self._uploads_dir / safe
            if not path.exists() or not path.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            return FileResponse(str(path), filename=safe)

        @app.websocket("/ws")
        async def ws_ep(websocket: WebSocket, token: str = ""):
            tok = token.strip()
            screen_id = None
            if not self._valid(tok):
                screen_id = self._screens.screen_for_token(tok)
                if not screen_id:
                    await websocket.close(code=4001)
                    return
            await websocket.accept()
            self._clients[websocket] = tok
            if screen_id:
                self._screen_ws[websocket] = screen_id
            try:
                await websocket.send_json({"type": "hello", "device": self._self_info(),
                                           "state": self._state, "screen": screen_id or ""})
            except Exception:
                pass
            for entry in self._history[-50:]:
                if screen_id and entry.get("type") == "screen" and entry.get("target") not in ("all", screen_id):
                    continue
                try:
                    await websocket.send_json(entry)
                except Exception:
                    break
            try:
                while True:
                    data = await websocket.receive_json()
                    if screen_id:
                        continue                     # a screen only watches
                    if not self._valid(tok):
                        await websocket.close(code=4001)
                        break
                    if data.get("type") == "command":
                        enc = data.get("enc", "")
                        t   = self._decrypt(tok, enc) if enc else (data.get("text") or "").strip()
                        if self._realtime_active():
                            await websocket.send_json({"type": "realtime_command_status", **self._route_realtime_phone(tok, t)})
                            continue
                        if t:
                            await self._command_queue.put(t)
                            self.set_state("thinking")
                            if self._wake_callback:
                                self._wake_callback()
            except WebSocketDisconnect:
                pass
            finally:
                self._clients.pop(websocket, None)
                self._screen_ws.pop(websocket, None)

        return app

    # ── serve ─────────────────────────────────────────────────────────────

    async def _serve_redirector(self) -> None:
        """A plain-HTTP listener whose only job is to send people to HTTPS.

        THE PROBLEM THIS SOLVES, WHICH LOOKED LIKE THE SERVER BEING DOWN
            Type `192.168.1.108:8000` into a phone browser and it tries HTTP.
            The TLS server accepts the connection, finds no handshake and
            closes it — which Chrome reports as "This site can't be reached,
            192.168.1.108 refused to connect". The server is running perfectly
            and the user is told it is off.

            The port that used to sit here was a SECOND HTTPS server, added on
            the belief that browsers upgrade a bare `ip:port` to https. Some
            do. Android Chrome does not, so the second port had exactly the
            same failure as the first.

        So this speaks HTTP, and answers everything with a redirect to the same
        path on the HTTPS port. Typing the address by hand now works, which is
        what people do when a QR code is inconvenient.
        """
        from fastapi.responses import RedirectResponse

        bounce = FastAPI(docs_url=None, redoc_url=None)

        @bounce.get("/{path:path}")
        async def _to_https(path: str, request: Request):
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(
                f"https://{self._ip}:{SECURE_PORT}/{path}{query}",
                status_code=307)

        cfg = uvicorn.Config(bounce, host="0.0.0.0", port=PORT,
                             log_level="warning")
        print(f"[Dashboard] Type by hand:  {self._ip}:{PORT}  "
              f"(sends you to the secure page)")
        await uvicorn.Server(cfg).serve()

    async def serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        if _DEPS_OK:
            self._discovery.start()
        if not _DEPS_OK:
            print("[Dashboard] fastapi/uvicorn not installed — dashboard disabled.")
            print("[Dashboard] Run:  pip install fastapi 'uvicorn[standard]' cryptography")
            return

        # Startup only CHECKS — see report_network_access for why it never
        # asks for administrator rights here. In a thread: reading the
        # firewall rules takes about a second.
        asyncio.get_running_loop().run_in_executor(
            None, report_network_access, PORT, SECURE_PORT)

        import json
        settings = BASE_DIR / "config" / "api_keys.json"
        try:
            from memory.config_manager import read_config
            config = read_config(settings)
            use_ssl = bool(config.get("dashboard_https"))
            if use_ssl and not _ensure_certs():
                raise ValueError("HTTPS sertifikası hazırlanamadı")
        except (OSError, ValueError, AttributeError, RuntimeError) as exc:
            self._bind_error = f"Dashboard başlatılamadı: {type(exc).__name__}. HTTPS ve ayar dosyasını kontrol edin."
            print(self._bind_error)
            return

        ssl_key = BASE_DIR / "config" / "certs" / "aether.key"
        ssl_cert = BASE_DIR / "config" / "certs" / "aether.crt"
        if use_ssl:
            asyncio.create_task(self._serve_redirector())
        else:
            print("[Dashboard] Plain HTTP on your local network. Commands are "
                  "not encrypted; the pairing key still gates access.")
            print('[Dashboard] For HTTPS set "dashboard_https": true in '
                  'config/api_keys.json (your phone will ask you to trust the '
                  'certificate once).')

        cfg = uvicorn.Config(
            self.app, host="0.0.0.0",
            port=SECURE_PORT if use_ssl else PORT, log_level="warning",
            **({"ssl_keyfile": str(ssl_key), "ssl_certfile": str(ssl_cert)}
               if use_ssl else {}),
        )

        # CAN THIS PORT ACTUALLY BE TAKEN?
        #
        # uvicorn raises when the port is busy, and under pythonw.exe there is
        # no console for that to be seen in — so a second FRIDAY, or anything
        # else already on 8000, produced a dashboard that was silently dead
        # while the HUD went on showing a QR code pointing at it. The phone
        # then reports ERR_CONNECTION_REFUSED, which is true and impossible to
        # act on.
        #
        # Asking first costs a millisecond and turns that into a sentence.
        import socket as _socket
        # No SO_REUSEADDR. On Windows that option lets a second socket bind a
        # port another socket already holds — which is exactly the condition
        # being tested for, so setting it made the probe always succeed.
        _probe = _socket.socket()
        try:
            _probe.bind(("0.0.0.0", SECURE_PORT if use_ssl else PORT))
        except OSError as exc:
            _probe.close()
            self._bind_error = (
                f"port {SECURE_PORT if use_ssl else PORT} is already in use — "
                f"another copy of FRIDAY is probably running. Close it and "
                f"restart, or the phone dashboard will stay unreachable "
                f"({exc.__class__.__name__})")
            print(f"[Dashboard] {self._bind_error}")
            return
        _probe.close()

        print(f"[Dashboard] {self.get_url()}")
        print("[Dashboard] Press 'Remote Control' in FRIDAY UI to get the QR code.")
        await uvicorn.Server(cfg).serve()
