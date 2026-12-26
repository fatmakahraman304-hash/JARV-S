"""
core/adb_control.py — FRIDAY drives an Android projector or TV over Wi-Fi.

The Magcubic HY320 (and any Android / Google TV box or projector) can be
controlled from this computer with ADB, Android's own remote-control channel:
open apps and web pages, type text, press the remote's keys, connect it to
Wi-Fi, take a picture of its screen so FRIDAY can see what is on it, and read
what it is (model, Android version, installed apps) so FRIDAY knows it.

One-time setup on the projector, either way works:
  * Android 11+ (the HY320): Settings → Developer options → "Wireless
    debugging" (Kablosuz hata ayıklama) → "Pair device with pairing code".
    FRIDAY finds it on the network by itself (mDNS) — the user only says the
    six-digit code shown on the projector.
  * older boxes: "USB debugging" / "Network ADB" on port 5555; FRIDAY scans
    the home network for it.
The first connection shows "Allow debugging?" on the projector — accept it
with the remote ("Always allow").

The projector's address changes whenever the router hands out a new one, and
wireless debugging picks a new port each time it is switched on. So a device
is remembered by its serial number, and when its old address stops answering
FRIDAY finds it again (mDNS, then a quick scan of the home network) and
updates the record by itself.

`adb` comes from Google's platform-tools; if it is not on this computer it is
downloaded once into tools/platform-tools (Google's official zip).

No Qt; nothing raises — functions return (ok, text) or text.
"""

from __future__ import annotations
from core.swallowed import note as _swallowed

import io
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
TOOLS = BASE_DIR / "tools" / "platform-tools"
_STATE = BASE_DIR / "config" / "android_devices.json"
PT_URL = {"win32": "https://dl.google.com/android/repository/platform-tools-latest-windows.zip",
          "darwin": "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip",
          "linux": "https://dl.google.com/android/repository/platform-tools-latest-linux.zip"}
_NOWIN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}

KEYS = {"home": 3, "back": 4, "up": 19, "down": 20, "left": 21, "right": 22, "ok": 23, "enter": 66,
        "volume_up": 24, "volume_down": 25, "mute": 164, "power": 26, "sleep": 223, "wake": 224,
        "menu": 82, "play_pause": 85, "play": 126, "pause": 127, "stop": 86, "next": 87, "previous": 88,
        "rewind": 89, "fast_forward": 90, "settings": 176, "search": 84, "delete": 67, "tab": 61,
        "channel_up": 166, "channel_down": 167, "apps": 284}
KEY_WORDS = {"ev": "home", "ana ekran": "home", "geri": "back", "yukarı": "up", "aşağı": "down", "sol": "left",
             "sağ": "right", "tamam": "ok", "seç": "ok", "ses aç": "volume_up", "sesi aç": "volume_up",
             "ses kıs": "volume_down", "sesi kıs": "volume_down", "sessiz": "mute", "kapat": "power",
             "oynat": "play_pause", "durdur": "play_pause", "duraklat": "pause", "ileri": "fast_forward",
             "sonraki": "next", "önceki": "previous", "ayarlar": "settings", "menü": "menu", "sil": "delete"}

# well-known apps on Android TV boxes/projectors: words → package
APPS = {"youtube": ["com.google.android.youtube.tv", "com.google.android.youtube.tvkids", "com.google.android.youtube"],
        "netflix": ["com.netflix.ninja", "com.netflix.mediaclient"], "prime": ["com.amazon.amazonvideo.livingroom"],
        "disney": ["com.disney.disneyplus"], "chrome": ["com.android.chrome"], "spotify": ["com.spotify.tv.android", "com.spotify.music"],
        "play store": ["com.android.vending"], "ayarlar": ["com.android.tv.settings", "com.android.settings"],
        "settings": ["com.android.tv.settings", "com.android.settings"], "dosya": ["com.softwinner.TvdFileManager", "com.android.documentsui"],
        "miracast": ["com.softwinner.miracastReceiver"], "airplay": ["com.waxrain.airplaydmr", "com.ionitech.airscreen"],
        "galeri": ["com.android.gallery3d"], "müzik": ["com.android.music"], "tubi": ["com.tubitv"], "twitch": ["tv.twitch.android.app"]}


def _load() -> dict:
    from core import statefile
    return statefile.read(_STATE, {}, {"devices": {}, "last": statefile.Maybe("")})


def _save(d: dict) -> None:
    from core import statefile
    statefile.write(_STATE, d)


# ── adb itself ───────────────────────────────────────────────────────────────

def adb_path(download: bool = True) -> str:
    exe = "adb.exe" if sys.platform == "win32" else "adb"
    found = shutil.which(exe)
    if found:
        return found
    local = TOOLS / exe
    if local.is_file():
        return str(local)
    if not download:
        return ""
    url = PT_URL.get("win32" if sys.platform == "win32" else "darwin" if sys.platform == "darwin" else "linux")
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(TOOLS.parent)
        if sys.platform != "win32":
            os.chmod(local, 0o755)
        return str(local) if local.is_file() else ""
    except Exception:
        return ""


def _run(args: list[str], timeout: int = 20, binary: bool = False):
    exe = adb_path()
    if not exe:
        return 1, (b"" if binary else "adb indirilemedi (internet?)")
    try:
        r = subprocess.run([exe, *args], capture_output=True, timeout=timeout, **_NOWIN)
        if binary:
            return r.returncode, r.stdout
        out = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        return r.returncode, out
    except subprocess.TimeoutExpired:
        return 1, (b"" if binary else "zaman aşımı")
    except Exception as exc:
        return 1, (b"" if binary else str(exc))


# ── devices ──────────────────────────────────────────────────────────────────

def devices() -> dict:
    return _load().get("devices", {})


def resolve(name: str = "") -> tuple[str, dict] | tuple[None, None]:
    """('projeksiyon', {ip, ...}) for a name or kind; the only/last one when empty."""
    devs = devices()
    if not devs:
        return None, None
    n = str(name or "").casefold().strip()
    if n:
        for k, v in devs.items():
            if n in k.casefold() or k.casefold() in n or n in str(v.get("model", "")).casefold():
                return k, v
        kind = "tv" if any(w in n for w in ("tv", "televizyon")) else "projector" if "projek" in n else ""
        for k, v in devs.items():
            if kind and v.get("kind") == kind:
                return k, v
    last = _load().get("last")
    if last in devs:
        return last, devs[last]
    k = next(iter(devs))
    return k, devs[k]


def _addr(ip: str) -> str:
    return ip if ":" in str(ip) else f"{ip}:5555"


def connect(ip: str) -> tuple[bool, str]:
    target = _addr(ip)
    code, out = _run(["connect", target], timeout=15)
    ok = code == 0 and ("connected" in out.lower()) and "failed" not in out.lower() and "unable" not in out.lower()
    if ok:
        code2, state = _run(["-s", target, "get-state"], timeout=8)
        if "unauthorized" in state.lower() or code2 != 0:
            return False, ("Projeksiyonun ekranında 'USB hata ayıklamaya izin verilsin mi?' çıktı; kumandayla "
                           "'Her zaman izin ver'i işaretleyip Tamam'a bas, sonra tekrar dene.")
    return ok, out


def _target(name: str = "") -> tuple[str | None, str]:
    key, dev = resolve(name)
    if not dev:
        return None, ("Kayıtlı projeksiyon/TV yok. 'Projeksiyonu bul' de: ağda kendim ararım "
                      "(projeksiyonda Geliştirici seçenekleri → USB ya da kablosuz hata ayıklama açık olmalı; "
                      "FRIDAY Alıcı'daki 'Geliştirici ayarlarını aç' düğmesi oraya götürür).")
    target = _addr(dev["ip"])
    state_code, state = _run(["-s", target, "get-state"], timeout=6)
    if state_code != 0 or "device" not in state:
        ok, msg = connect(dev["ip"])
        if not ok:
            moved = relocate(key, dev)                 # new IP or new wireless-debugging port?
            if not moved:
                return None, (f"{key} bağlanamadı: {msg}. Projeksiyon açık ve aynı Wi-Fi'de mi? "
                              "Açıksa Geliştirici seçeneklerinde hata ayıklama kapanmış olabilir.")
            target = moved
    from core import statefile
    with statefile.changing(_STATE):
        d = _load()
        d["last"] = key
        _save(d)
    return target, key


def shell(cmd: str, name: str = "", timeout: int = 20) -> tuple[bool, str]:
    target, info = _target(name)
    if not target:
        return False, info
    code, out = _run(["-s", target, "shell", cmd], timeout=timeout)
    return code == 0, out


# ── finding it on the network ────────────────────────────────────────────────

def mdns_services() -> list[dict]:
    """Devices announcing wireless debugging: [{"name", "kind": connect|pairing, "addr"}]."""
    code, out = _run(["mdns", "services"], timeout=8)
    found = []
    for line in (out or "").splitlines():
        m = re.search(r"^(\S+)\s+_adb-tls-(connect|pairing)\._tcp\.?\s+(\d+\.\d+\.\d+\.\d+:\d+)", line.strip())
        if m:
            found.append({"name": m.group(1), "kind": m.group(2), "addr": m.group(3)})
    return found


def _local_subnets() -> list[str]:
    """'192.168.1.' style prefixes of this computer's private IPv4 addresses."""
    import socket
    prefixes = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("10.255.255.255", 1))           # no packet is sent; picks the LAN interface
        ip = probe.getsockname()[0]
        probe.close()
        if re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)", ip):
            prefixes.append(ip.rsplit(".", 1)[0] + ".")
    except OSError as _swallowed_exc:
        _swallowed(_swallowed_exc)
    return prefixes


def scan_port(prefix: str, port: int = 5555, timeout: float = 0.35, workers: int = 64) -> list[str]:
    """Hosts on prefix.1-254 with `port` open (legacy network ADB)."""
    import socket
    from concurrent.futures import ThreadPoolExecutor

    def probe(i):
        host = f"{prefix}{i}"
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return f"{host}:{port}"
        except OSError:
            return None
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [h for h in pool.map(probe, range(1, 255)) if h]


def discover(scan: bool = True) -> list[dict]:
    """Every projector/TV FRIDAY could talk to right now.
    [{"addr", "how": mdns|pairing|port5555|attached, "name"}] — pairing ones need a code."""
    out, seen = [], set()
    code, listing = _run(["devices"], timeout=6)
    for line in (listing or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device" and ":" in parts[0]:
            out.append({"addr": parts[0], "how": "attached", "name": ""})
            seen.add(parts[0])
    for svc in mdns_services():
        if svc["addr"] in seen:
            continue
        out.append({"addr": svc["addr"], "how": "mdns" if svc["kind"] == "connect" else "pairing",
                    "name": svc["name"]})
        seen.add(svc["addr"])
    if scan:
        for prefix in _local_subnets():
            for host in scan_port(prefix):
                if host not in seen:
                    out.append({"addr": host, "how": "port5555", "name": ""})
                    seen.add(host)
    return out


def pair(addr: str, code: str) -> tuple[bool, str]:
    """Android 11+ wireless debugging: pair once with the six-digit code shown on
    the projector. `addr` may be empty — the pairing service is found by mDNS."""
    code = re.sub(r"\D", "", str(code or ""))
    if len(code) != 6:
        return False, "Eşleştirme kodu 6 haneli olmalı (projeksiyonda 'Eşleştirme koduyla eşle' ekranında yazar)."
    if not addr:
        cands = [s["addr"] for s in mdns_services() if s["kind"] == "pairing"]
        if not cands:
            return False, ("Eşleştirme ekranını ağda göremedim. Projeksiyonda Kablosuz hata ayıklama → "
                           "'Eşleştirme koduyla cihaz eşle' ekranı açıkken tekrar söyle.")
        addr = cands[0]
    rc, out = _run(["pair", addr, code], timeout=20)
    ok = rc == 0 and "success" in (out or "").lower()
    return ok, ("Eşleşti." if ok else f"Eşleşmedi: {out[:160]}")


def _serial(target: str) -> str:
    return _run(["-s", target, "shell", "getprop ro.serialno"], timeout=8)[1].strip()


def relocate(key: str, dev: dict) -> str:
    """The device stopped answering at its old address: find it again by serial
    (mDNS first, then a scan of the home network) and update the record.
    Returns the new target, or ''."""
    want = str(dev.get("serial") or "")
    for cand in discover(scan=True):
        if cand["how"] == "pairing":
            continue
        ok, _ = connect(cand["addr"])
        if not ok:
            continue
        if want and _serial(cand["addr"]) != want:
            continue
        from core import statefile
        with statefile.changing(_STATE):
            d = _load()
            rec = d.setdefault("devices", {}).get(key) or dict(dev)
            rec["ip"] = cand["addr"]
            d["devices"][key] = rec
            d["last"] = key
            _save(d)
        return cand["addr"]
    return ""


def learn(name: str, ip: str, kind: str = "projector") -> tuple[bool, str]:
    """Connect and learn the device: model, maker, Android, screen, apps."""
    ok, msg = connect(ip)
    if not ok:
        return False, msg
    target = _addr(ip)

    def sh(c):
        return _run(["-s", target, "shell", c], timeout=20)[1]
    info = {"ip": ip, "kind": kind, "model": sh("getprop ro.product.model"),
            "maker": sh("getprop ro.product.manufacturer"), "android": sh("getprop ro.build.version.release"),
            "chip": sh("getprop ro.board.platform") or sh("getprop ro.hardware"),
            "screen": sh("wm size").replace("Physical size:", "").strip(),
            "serial": sh("getprop ro.serialno")}
    pk = sh("pm list packages -3") + "\n" + sh("pm list packages -s")
    pkgs = sorted({ln.split(":", 1)[1].strip() for ln in pk.splitlines() if ln.startswith("package:")})
    info["apps"] = [p for p in pkgs if not p.startswith(("com.android.providers", "android.", "com.android.internal"))][:300]
    info["learned"] = time.strftime("%Y-%m-%d %H:%M")
    from core import statefile
    with statefile.changing(_STATE):
        d = _load()
        d.setdefault("devices", {})[name] = info
        d["last"] = name
        _save(d)
    known = [w for w, cands in APPS.items() if any(c in info["apps"] for c in cands)]
    return True, (f"{name} öğrenildi: {info['maker']} {info['model']}, Android {info['android']}, işlemci {info['chip']}, "
                  f"ekran {info['screen']}, {len(info['apps'])} uygulama" + (f" (tanıdıklarım: {', '.join(known)})" if known else "") + ".")


# ── what FRIDAY does with it ─────────────────────────────────────────────────

def press(key: str, name: str = "", times: int = 1) -> tuple[bool, str]:
    k = KEY_WORDS.get(str(key).casefold().strip(), str(key).casefold().strip())
    code = KEYS.get(k)
    if code is None:
        return False, f"Bilinmeyen tuş: {key}"
    ok, out = True, ""
    for _ in range(max(1, min(20, int(times or 1)))):
        ok, out = shell(f"input keyevent {code}", name)
        if not ok:
            break
    return ok, (f"{k} tuşuna basıldı." if ok else out)


# ── pointer: tap, long press, swipe, scroll, drag (screen pixels of the projector) ──

_SIZE: dict = {}


def screen_size(name: str = "") -> tuple[int, int]:
    hit = _SIZE.get(name)
    if hit and time.time() - hit[1] < 300:
        return hit[0]
    ok, out = shell("wm size", name)
    m = re.findall(r"(\d{3,5})x(\d{3,5})", out or "") if ok else []
    size = (int(m[-1][0]), int(m[-1][1])) if m else (1920, 1080)   # "Override size" wins
    if m:
        _SIZE[name] = (size, time.time())
    return size


def _xy(x, y, name: str = "") -> tuple[int, int]:
    w, h = screen_size(name)
    return max(0, min(w - 1, int(round(float(x))))), max(0, min(h - 1, int(round(float(y)))))


def tap(x, y, name: str = "") -> tuple[bool, str]:
    x, y = _xy(x, y, name)
    ok, out = shell(f"input tap {x} {y}", name)
    return ok and "Error" not in out, (f"Dokundum ({x},{y})." if ok else out)


def long_press(x, y, name: str = "", ms: int = 900) -> tuple[bool, str]:
    x, y = _xy(x, y, name)
    ok, out = shell(f"input swipe {x} {y} {x} {y} {int(ms)}", name)
    return ok and "Error" not in out, (f"Basılı tuttum ({x},{y})." if ok else out)


def swipe(x1, y1, x2, y2, name: str = "", ms: int = 350) -> tuple[bool, str]:
    x1, y1 = _xy(x1, y1, name)
    x2, y2 = _xy(x2, y2, name)
    ok, out = shell(f"input swipe {x1} {y1} {x2} {y2} {max(50, min(3000, int(ms)))}", name)
    return ok and "Error" not in out, ("Kaydırdım." if ok else out)


def drag(x1, y1, x2, y2, name: str = "") -> tuple[bool, str]:
    """Press, hold, move, release — for sliders and moving things."""
    x1, y1 = _xy(x1, y1, name)
    x2, y2 = _xy(x2, y2, name)
    ok, out = shell(f"input draganddrop {x1} {y1} {x2} {y2} 900", name)
    if not ok or "Error" in out or "Unknown" in out:
        ok, out = shell(f"input swipe {x1} {y1} {x2} {y2} 1200", name)
    return ok and "Error" not in out, ("Sürükledim." if ok else out)


def scroll(direction: str = "down", name: str = "", amount: float = 0.5) -> tuple[bool, str]:
    w, h = screen_size(name)
    cx, cy = w // 2, h // 2
    d = max(0.1, min(0.9, float(amount))) / 2
    moves = {"down": (cx, int(h * (0.5 + d)), cx, int(h * (0.5 - d))),
             "up": (cx, int(h * (0.5 - d)), cx, int(h * (0.5 + d))),
             "right": (int(w * (0.5 + d)), cy, int(w * (0.5 - d)), cy),
             "left": (int(w * (0.5 - d)), cy, int(w * (0.5 + d)), cy)}
    x1, y1, x2, y2 = moves.get(str(direction).lower(), moves["down"])
    return swipe(x1, y1, x2, y2, name, 400)


def show_pointer(on: bool = True, name: str = "") -> tuple[bool, str]:
    """A visible dot where FRIDAY touches the projector, so you can follow her 'mouse'."""
    ok, out = shell(f"settings put system show_touches {1 if on else 0}", name)
    return ok, ("İmleç gösteriliyor." if on else "İmleç gizlendi.") if ok else out


def _ascii(text: str) -> str:
    tr = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    return str(text).translate(tr)


def type_text(text: str, name: str = "", enter: bool = False) -> tuple[bool, str]:
    """Type into the field that has focus. With the free 'ADB Keyboard' app on
    the device Turkish letters go through intact; otherwise they are written
    without their marks (Android's input tool takes plain letters only)."""
    key, dev = resolve(name)
    if "com.android.adbkeyboard" in ((dev or {}).get("apps") or []):
        import base64
        b64 = base64.b64encode(str(text).encode("utf-8")).decode()
        ok, out = shell(f"am broadcast -a ADB_INPUT_B64 --es msg {b64}", name)
        if ok and "result=0" in out.replace(" ", "").lower() or (ok and "Broadcast completed" in out):
            if enter:
                shell("input keyevent 66", name)
            return True, "Yazıldı."
    t = _ascii(text)
    t = re.sub(r"([\\\"'`$&|;<>()*?!#~{}\[\]])", r"\\\1", t).replace(" ", "%s")
    ok, out = shell(f"input text \"{t}\"", name)
    if ok and enter:
        shell("input keyevent 66", name)
    return ok, ("Yazıldı." if ok else out)


def open_url(url: str, name: str = "") -> tuple[bool, str]:
    if not re.match(r"^https?://", url or ""):
        return False, "Geçerli bir adres değil."
    safe = url.replace("&", "\\&").replace("'", "%27")
    ok, out = shell(f"am start -a android.intent.action.VIEW -d '{safe}'", name)
    return ok and "Error" not in out, ("Açıldı." if ok and "Error" not in out else out)


ALICI_APK = "https://github.com/fatmakahraman304-hash/FRIDAY/releases/download/alici/aether-alici.apk"
ALICI_PKG = "com.aether.alici"
ALICI_A11Y = "com.aether.alici/com.aether.alici.RemoteAccessibility"


ALICI_MANIFEST = "https://github.com/fatmakahraman304-hash/FRIDAY/releases/download/alici/friday-alici.signed.json"
ALICI_KEYRING = "https://github.com/fatmakahraman304-hash/FRIDAY/releases/download/alici/friday-keyring.json"


def _download(url: str, limit: int) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as r:
        blob = r.read(limit + 1)
    if len(blob) > limit:
        raise ValueError("dosya beklenenden büyük")
    return blob


def _verify_alici(blob: bytes, installed_code: int = 0) -> tuple[bool, str]:
    """(verified, note). With a pinned publisher root the APK must match a signed manifest
    (size, SHA-256 and signing certificate); any failure refuses the install."""
    from core import update_security as us
    if not us.enrolled():
        return False, "DOĞRULANMAMIŞ (yayıncı güven kökü kurulu değil)"
    try:
        keyring = us.verify_keyring(_download(ALICI_KEYRING, us.MAX_DOC))
        doc = us.verify_manifest(_download(ALICI_MANIFEST, us.MAX_DOC), keyring,
                                 expect={"channel": "alici", "platform": "android", "architecture": "any",
                                         "artifact_name": "friday-alici.apk", "max_size": 64 * 1024 * 1024},
                                 # never an older Alıcı than the one installed (audit M-4)
                                 installed_version=max(int(installed_code or 0) - 1, 0))
        us.check_artifact(doc, blob)
        want = str((doc.get("security") or {}).get("android_cert_sha256", "")).lower()
        if not want or us.apk_signer_certs(blob) != [want]:
            raise us.UpdateSecurityError("APK imzacı sertifikası beklenen değil")
    except (us.UpdateSecurityError, OSError, ValueError) as exc:
        us.log_event("apk_rejected", reason=exc)
        raise us.UpdateSecurityError(f"Alıcı güvenlik doğrulaması başarısız: {exc}") from None
    us.log_event("apk_verified", version=doc["version"])
    return True, f"imza doğrulandı (sürüm {doc['version']})"


def _fetch_alici(installed_code: int = 0) -> tuple[str | None, str, bool]:
    """(path, why, verified)."""
    import tempfile
    from core import update_security as us
    try:
        blob = _download(ALICI_APK.replace("aether-alici.apk", "friday-alici.apk"), 64 * 1024 * 1024)
    except Exception:
        try:
            blob = _download(ALICI_APK, 64 * 1024 * 1024)
        except Exception as exc:
            return None, f"Alıcı indirilemedi: {exc}", False
    if len(blob) < 50_000 or not blob.startswith(b"PK"):
        return None, "İndirilen Alıcı dosyası bozuk görünüyor.", False
    try:
        verified, _note = _verify_alici(blob, installed_code)
    except us.UpdateSecurityError as exc:
        return None, str(exc) + " Kurulum yapılmadı.", False
    fd, path = tempfile.mkstemp(prefix="friday-alici-", suffix=".apk")
    with os.fdopen(fd, "wb") as f:
        f.write(blob)
    return path, "", verified


ALICI_VERSION_URL = "https://github.com/fatmakahraman304-hash/FRIDAY/releases/download/alici/alici-version.txt"


def receiver_versions(name: str = "") -> tuple[int, int]:
    """(installed versionCode on the projector or 0, latest published or 0)."""
    installed = latest = 0
    ok, out = shell(f"dumpsys package {ALICI_PKG} | grep versionCode", name, timeout=15)
    m = re.search(r"versionCode=(\d+)", out or "") if ok else None
    if m:
        installed = int(m.group(1))
    try:
        with urllib.request.urlopen(ALICI_VERSION_URL, timeout=20) as r:
            latest = int((r.read(32) or b"0").decode("ascii", "ignore").strip() or 0)
    except Exception:
        latest = 0
    return installed, latest


def auto_update_receiver(name: str = "") -> str:
    """When the projector has an older Alıcı than the published one, put the new one on
    quietly over ADB (the user no longer has to press 'Güncelle'). '' when nothing to do."""
    key, dev = resolve(name)
    if not dev:
        return ""
    target, _why = _target(name)
    if not target:
        return ""
    installed, latest = receiver_versions(name)
    if not installed or not latest or latest <= installed:
        return ""
    # Unattended: never removes an installed copy whose signature differs (replace=False).
    ok, msg = install_receiver(name, launch=False, replace=False)
    return f"Projeksiyondaki FRIDAY Alıcı güncellendi ({installed} → {latest})." if ok else ""


def install_receiver(name: str = "", launch: bool = True, replace: bool = True) -> tuple[bool, str]:
    """Put the signed FRIDAY Alıcı on the projector over ADB (one time; afterwards the
    projector works without the laptop). An old copy signed with the retired key is
    replaced, which is what the owner chose when the key was rotated."""
    target, why = _target(name)
    if not target:
        return False, why
    ok_v, out_v = shell(f"dumpsys package {ALICI_PKG} | grep versionCode", name, timeout=15)
    m_v = re.search(r"versionCode=(\d+)", out_v or "") if ok_v else None
    path, why, verified = _fetch_alici(int(m_v.group(1)) if m_v else 0)
    if not path:
        return False, why
    try:
        code, out = _run(["-s", target, "install", "-r", path], timeout=240)
        if code or "Success" not in out:
            mismatch = "UPDATE_INCOMPATIBLE" in out or "signatures do not match" in out.lower()
            if mismatch and not (replace and verified):
                # Android refused because the signer changed. Removing the installed copy to
                # force it would defeat that protection, so only a publisher-signed APK the
                # user asked for may replace it.
                return False, ("Alıcı kurulamadı: yüklü sürümün imzası farklı. İmzası doğrulanmış bir sürüm "
                               "olmadan yüklü uygulamayı silip değiştirmiyorum.")
            if mismatch:
                _run(["-s", target, "uninstall", ALICI_PKG], timeout=60)
                code, out = _run(["-s", target, "install", path], timeout=240)
            if code or "Success" not in out:
                return False, "Alıcı kurulamadı: " + (out.splitlines()[-1] if out else "bilinmeyen hata")
    finally:
        try:
            os.remove(path)
        except OSError as _swallowed_exc:
            _swallowed(_swallowed_exc)
    # Some projector ROMs switch the service off when Settings closes; with this one-time
    # grant the Alıcı turns it back on by itself (SelfHeal.java).
    shell(f"pm grant {ALICI_PKG} android.permission.WRITE_SECURE_SETTINGS", name)
    # Turn on its accessibility service (it presses the remote's keys) and open it.
    ok, cur = shell("settings get secure enabled_accessibility_services", name)
    cur = "" if not ok or cur.strip() in ("", "null") else cur.strip()
    if ALICI_A11Y not in cur:
        shell("settings put secure enabled_accessibility_services '" + (cur + ":" if cur else "") + ALICI_A11Y + "'", name)
        shell("settings put secure accessibility_enabled 1", name)
    if launch:
        shell(f"monkey -p {ALICI_PKG} -c android.intent.category.LAUNCHER 1", name)
    else:
        shell(f"am startservice -n {ALICI_PKG}/.ReceiverService", name)   # keep listening, don't cover the screen
    if not launch:
        return True, "FRIDAY Alıcı projeksiyonda güncellendi."
    return True, ("FRIDAY Alıcı projeksiyona kuruldu ve açıldı. Şimdi telefonda 'Alıcıyı bağla'ya bas; "
                  "bundan sonra laptop kapalıyken de çalışır.")


ALICI_HOME = "com.aether.alici/.HomeActivity"


def _stock_home(name: str = "") -> str:
    """The projector's own launcher component ('pkg/.Activity'), not FRIDAY's, not FallbackHome."""
    ok, out = shell("cmd package query-activities --brief -a android.intent.action.MAIN "
                    "-c android.intent.category.HOME", name)
    for line in (out or "").splitlines():
        line = line.strip()
        if "/" in line and not line.startswith("com.aether.alici") and "FallbackHome" not in line \
                and re.fullmatch(r"[\w.]+/[\w.$]+", line):
            return line
    return ""


def friday_home(on: bool = True, name: str = "") -> tuple[bool, str]:
    """Make FRIDAY's home screen the projector's home (or give the stock one back)."""
    if on:
        # The Alıcı covers the stock home itself (accessibility); setting the default helps
        # where the ROM allows it.
        shell(f"cmd package set-home-activity {ALICI_HOME}", name)
        ok, out = shell(f"am start -n {ALICI_HOME} --ez friday_home true", name)
        if not ok or "Error" in out:
            return False, "FRIDAY ana ekranı açılamadı: Alıcı 3.9 kurulu mu?"
        return True, "Projeksiyonun ana ekranı artık FRIDAY; ev tuşu da onu açar."
    stock = _stock_home(name)
    shell(f"am start -W -n {ALICI_HOME} --ez friday_home false", name)   # switches the cover off and closes
    time.sleep(1.5)                     # let that launch settle, or it lands on top of the stock home
    if stock:
        shell(f"cmd package set-home-activity {stock}", name)
        shell(f"am start -W -a android.intent.action.MAIN -c android.intent.category.HOME -n {stock}", name)
    else:
        shell("input keyevent 3", name)
    return True, "Projeksiyonun kendi ana ekranına döndüm."


def store(query: str, name: str = "") -> tuple[bool, str]:
    """Play Store search for an app on the projector."""
    from urllib.parse import quote
    q = quote(str(query or "").strip())
    if not q:
        return False, "Hangi uygulama?"
    ok, out = shell(f"am start -a android.intent.action.VIEW -d 'market://search?q={q}&c=apps'", name)
    if ok and "Error" not in out:
        return True, "Play Store'da aranıyor."
    return open_url(f"https://play.google.com/store/search?q={q}&c=apps", name)


def open_app(app: str, name: str = "") -> tuple[bool, str]:
    key, dev = resolve(name)
    apps = (dev or {}).get("apps") or []
    a = str(app).casefold().strip()
    cands = APPS.get(a) or next((v for k, v in APPS.items() if k in a), [])
    pkg = next((c for c in cands if not apps or c in apps), None)
    if not pkg:                                   # not a known one: look in what is installed
        pkg = next((p for p in apps if a.replace(" ", "") in p.casefold()), None)
    if not pkg:
        return False, f"'{app}' uygulaması bu cihazda bulunamadı."
    ok, out = shell(f"monkey -p {pkg} -c android.intent.category.LEANBACK_LAUNCHER 1", name)
    if not ok or "No activities" in out:
        ok, out = shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1", name)
    return ok and "No activities" not in out, (f"{app} açıldı." if ok and "No activities" not in out else out)


def search(query: str, where: str = "youtube", name: str = "") -> tuple[bool, str]:
    from urllib.parse import quote_plus
    w = str(where or "youtube").casefold()
    if "youtube" in w:
        key, dev = resolve(name)
        if "com.google.android.youtube.tv" in ((dev or {}).get("apps") or []):
            ok, out = shell("am start -a android.intent.action.SEARCH -n com.google.android.youtube.tv/"
                            f"com.google.android.apps.youtube.tv.activity.ShellActivity --es query '{_ascii(query)}'", name)
            if ok and "Error" not in out:
                return True, f"YouTube'da '{query}' aranıyor."
        return open_url(f"https://www.youtube.com/results?search_query={quote_plus(query)}", name)
    return open_url(f"https://www.google.com/search?q={quote_plus(query)}", name)


def wifi(ssid: str, password: str = "", name: str = "") -> tuple[bool, str]:
    sec = "wpa2" if password else "open"
    pw = f" '{password}'" if password else ""
    ok, out = shell(f"cmd wifi connect-network '{ssid}' {sec}{pw}", name, timeout=30)
    if ok and "rror" not in out:
        return True, f"'{ssid}' ağına bağlanıyor."
    shell("svc wifi enable", name)
    return False, f"Wi-Fi bağlanamadı: {out[:200]}"


def screenshot(name: str = "") -> tuple[bytes | None, str]:
    target, info = _target(name)
    if not target:
        return None, info
    code, data = _run(["-s", target, "exec-out", "screencap", "-p"], timeout=25, binary=True)
    if code != 0 or not data or not data.startswith(b"\x89PNG"):
        return None, "Ekran görüntüsü alınamadı."
    return data, info


def now_playing(name: str = "") -> str:
    ok, out = shell("dumpsys activity activities | grep -m1 -E 'mResumedActivity|topResumedActivity'", name)
    m = re.search(r"([a-z][\w.]+)/", out or "")
    return m.group(1) if m else ""
