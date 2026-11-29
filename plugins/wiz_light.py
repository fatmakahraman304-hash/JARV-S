"""Local WiZ control; no cloud credentials or extra dependencies."""
import ipaddress
import json
import socket
import time

PLUGIN = {
    "name": "wiz_light",
    "description": "Control the user's WiZ room light (ampul, oda ışığı): discover, status, on, off, brightness, RGB, white temperature, film/game/sleep presets. Use only when the user requests light control. If multiple devices are found, ask which IP to use.",
    "parameters": {"type": "OBJECT", "properties": {
        "action": {"type": "STRING", "enum": ["discover", "status", "on", "off", "brightness", "rgb", "white", "film", "game", "sleep"]},
        "ip": {"type": "STRING", "description": "Optional local bulb IPv4 address"},
        "brightness": {"type": "INTEGER"},
        "red": {"type": "INTEGER"}, "green": {"type": "INTEGER"}, "blue": {"type": "INTEGER"},
        "kelvin": {"type": "INTEGER"}
    }, "required": ["action"]}
}

def _packet(method, params=None):
    return json.dumps({"method": method, "params": params or {}}).encode()

def _query(ip, method, params=None):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.7)
        s.connect((ip, 38899))
        s.send(_packet(method, params))
        reply = json.loads(s.recv(4096))
        if reply.get("method") != method or "error" in reply:
            raise ValueError("Ampul komutu reddetti.")
        return reply["result"]

def _discover():
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(_packet("getPilot"), ("255.255.255.255", 38899))
        deadline = time.monotonic() + 0.8
        while time.monotonic() < deadline:
            s.settimeout(max(0.01, deadline - time.monotonic()))
            try:
                raw, addr = s.recvfrom(4096)
            except socket.timeout:
                break
            try:
                msg = json.loads(raw)
                data = msg["result"]
                if msg.get("method") == "getPilot" and "mac" in data and "state" in data:
                    found[addr[0]] = data
            except (ValueError, KeyError, TypeError):
                continue
    return found

def _number(p, key, low, high):
    n = p[key]
    if type(n) is not int or not low <= n <= high:
        raise ValueError(f"{key}: {low}-{high} arasında tam sayı gerekli.")
    return n

def run(parameters, player=None, session_memory=None):
    try:
        p = parameters
        action = p["action"]
        ip = p.get("ip")
        if ip:
            addr = ipaddress.IPv4Address(ip)
            if not any(addr in ipaddress.IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
                return "Yalnızca özel yerel ağ IP adresleri desteklenir."
            ip = str(addr)
        if action == "discover" or not ip:
            found = _discover()
            if not found:
                return "WiZ ampul bulunamadı. Aynı Wi-Fi ağına, yerel iletişim ayarına ve ampulün elektriğine bak."
            if action == "discover" or len(found) != 1:
                result = "Bulunan WiZ cihazları: " + ", ".join(sorted(found))
                if player:
                    player.show_content("WiZ cihazları", result)
                return result
            ip = next(iter(found))
        if action == "status":
            state = _query(ip, "getPilot")
            return f"Ampul {ip}: " + ("açık" if state.get("state") else "kapalı") + f", parlaklık: {state.get('dimming', '?')}."
        presets = {"film": {"state": True, "dimming": 20, "temp": 2700}, "game": {"state": True, "dimming": 50, "r": 0, "g": 0, "b": 255}, "sleep": {"state": True, "dimming": 10, "temp": 2700}}
        if action in presets:
            values = presets[action]
        elif action in ("on", "off"):
            values = {"state": action == "on"}
        elif action == "brightness":
            n = _number(p, "brightness", 0, 100)
            values = {"state": False} if n == 0 else {"state": True, "dimming": max(10, n)}
        elif action == "rgb":
            values = {"state": True, **{k: _number(p, name, 0, 255) for k, name in zip("rgb", ("red", "green", "blue"))}}
        elif action == "white":
            values = {"state": True, "temp": _number(p, "kelvin", 2200, 6500)}
        else:
            return "Bilinmeyen WiZ işlemi."
        if _query(ip, "setPilot", values).get("success") is not True:
            return "Ampul komutu onaylamadı."
        time.sleep(0.15)
        actual = _query(ip, "getPilot")
        if not all(actual.get(k) == v for k, v in values.items()):
            return "Ampul komutu aldı ancak istenen durum henüz doğrulanamadı."
        result = f"WiZ ampul: {action} uygulandı ve doğrulandı."
        if player:
            player.write_log(result)
        return result
    except (socket.timeout, OSError):
        return "WiZ ampule erişilemiyor. Aynı ağda olduğundan ve yerel kontrollerin açık olduğundan emin ol."
    except Exception as exc:
        return f"WiZ işlemi tamamlanamadı: {exc}"
