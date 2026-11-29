"""Read-only local diagnostics. No user-provided shell commands are executed."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import time


def process_memory():
    import psutil
    samples = []
    for process in psutil.process_iter(["name", "memory_info"]):
        info = process.info
        if info["name"] and info["memory_info"] is not None:
            samples.append((info["memory_info"].rss, info["name"]))
    return sorted(samples, reverse=True)[:10]


def _disk_sample(psutil):
    try:
        return psutil.disk_io_counters(nowrap=False)
    except (AttributeError, OSError, RuntimeError, NotImplementedError):
        return None


def disk_interval(before, after, elapsed):
    """Observed aggregate counter deltas, not device health or request latency."""
    if before is None or after is None or not math.isfinite(elapsed) or elapsed <= 0:
        return None
    result = {}
    for name in ("read", "write"):
        try:
            count = getattr(after, name + "_count") - getattr(before, name + "_count")
            size = getattr(after, name + "_bytes") - getattr(before, name + "_bytes")
            duration = getattr(after, name + "_time") - getattr(before, name + "_time")
        except (AttributeError, TypeError):
            return None
        if min(count, size, duration) < 0:
            return None
        result[name] = {"iops": count / elapsed, "mib_s": size / elapsed / 1024**2,
                        "ms_per_io": duration / count if count else None}
    return result


def slowdown_report():
    """Two successive CPU samples and memory pressure, kept on the local HUD."""
    import psutil
    started = time.monotonic()
    disk_before = _disk_sample(psutil)
    cpu = [psutil.cpu_percent(interval=0.5) for _ in range(2)]
    disk_after = _disk_sample(psutil)
    disk = disk_interval(disk_before, disk_after, time.monotonic() - started)
    vm = psutil.virtual_memory()
    rows = [f"CPU (iki yarım saniyelik örnek): %{cpu[0]:.1f}, %{cpu[1]:.1f}",
            f"RAM: %{vm.percent:.1f} · Kullanılabilir {vm.available / 1024**3:.2f} GiB"]
    cpu_high = min(cpu) >= 90
    ram_high = vm.percent >= 90
    if cpu_high and ram_high:
        rows.append("İki örnekte de CPU yüksek ve bellek dolu. Yoğun uygulamayı duraklatıp tekrar ölçün.")
    elif cpu_high:
        rows.append("İki örnekte de CPU yüksek. Görev Yöneticisi'nde CPU sırasını inceleyip tekrar ölçün.")
    elif ram_high:
        rows.append("Bellek baskısı olası. Kullanılmayan uygulamayı kaydedip kapattıktan sonra tekrar ölçün.")
    else:
        rows.append("Örnekleme sırasında yüksek CPU veya RAM baskısı görülmedi. Yavaşlama anında tekrar ölçün.")
    rows.append("Disk G/Ç (tüm erişilebilir disklerin toplamı):")
    if disk is None:
        rows.append("Disk sayaçları kullanılamadı veya örnekleme sırasında sıfırlandı.")
    else:
        for key, label in (("read", "Okuma"), ("write", "Yazma")):
            value = disk[key]
            average = ("işlem başına sayaç süresi ölçülemedi" if value["ms_per_io"] is None
                       else f'{value["ms_per_io"]:.1f} ms/işlem (sayaç ortalaması)')
            rows.append(f'{label}: {value["iops"]:.1f} işlem/sn · {value["mib_s"]:.2f} MiB/sn · {average}')
        rows.append("Toplam sayaç ortalaması tek bir diskin gecikmesini veya arızasını kanıtlamaz.")
    rows.append("Anlık işlem belleği (paylaşılan sayfalar dahil olabilir):")
    rows.extend(f"{name} · {rss / 1024**2:.0f} MiB" for rss, name in process_memory()[:5])
    return "\n".join(rows)


def model_sharing_enabled():
    """Fail closed if settings are absent or cannot be read."""
    from core.hardware_privacy import model_sharing_enabled as allowed
    return allowed()


def model_metrics(snapshot):
    """Select aggregate metrics only; never send inventory or adapter names."""
    metrics = snapshot.get("metrics") or {}
    def percent(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return round(value, 1) if 0 <= value <= 100 else None
        return None
    result = {"cpu_percent": percent(metrics.get("cpu_percent"))}
    for name in ("memory", "system_disk", "battery"):
        value = metrics.get(name)
        result[name + "_percent"] = percent(value.get("percent")) if isinstance(value, dict) else None
    battery = metrics.get("battery")
    plugged = battery.get("plugged_in") if isinstance(battery, dict) else None
    result["battery_plugged_in"] = plugged if isinstance(plugged, bool) else None
    result["incomplete"] = bool(snapshot.get("errors"))
    return result


def local_analysis(snapshot):
    """Simple local thresholds, not a diagnosis or a prediction of failure."""
    values = model_metrics(snapshot)
    notices = []
    for key, label in (("cpu_percent", "CPU"), ("memory_percent", "RAM"),
                       ("system_disk_percent", "Sistem diski")):
        if values[key] is not None and values[key] >= 90:
            notices.append(f"{label} kullanımı bu ölçümde %90 veya üzerinde.")
    if (values["battery_percent"] is not None and values["battery_percent"] <= 20
            and values["battery_plugged_in"] is False):
        notices.append("Pil %20 veya altında ve şarja bağlı görünmüyor.")
    if values["incomplete"]:
        notices.append("Bazı kaynaklar ölçülemedi; aşağıdaki hatalara bakın.")
    return notices or ["Bu anlık ölçümde belirlenen eşik aşılmadı; bu, donanımın sağlıklı olduğunu kanıtlamaz."]

_CIM_SCRIPT = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$os = Get-CimInstance -ClassName Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber
$cpu = @(Get-CimInstance -ClassName Win32_Processor | Select-Object -Property Name, NumberOfCores, NumberOfLogicalProcessors -First 4)
$gpu = @(Get-CimInstance -ClassName Win32_VideoController | Select-Object -Property Name, AdapterRAM, DriverVersion -First 8)
$bios = @(Get-CimInstance -ClassName Win32_BIOS | Select-Object -Property Manufacturer, SMBIOSBIOSVersion -First 1)
[ordered]@{ operating_system = $os; processors = $cpu; graphics = $gpu; bios = $bios } | ConvertTo-Json -Compress -Depth 4
'''


_QUERIES = {
    "hardware": _CIM_SCRIPT,
    "startup": r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$items = @(Get-CimInstance Win32_StartupCommand | Select-Object -First 101 -ExpandProperty Name)
@{names=@($items | Select-Object -First 100); truncated=($items.Count -gt 100)} | ConvertTo-Json -Compress
""",
    "focus": r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
$e = [System.Windows.Automation.AutomationElement]::FocusedElement
if ($null -eq $e) { throw 'No focused control' }
@{role=$e.Current.ControlType.ProgrammaticName; enabled=$e.Current.IsEnabled} | ConvertTo-Json -Compress
""",
}


def windows_query(name, timeout=15):
    script = _QUERIES[name]
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    exe = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not exe.is_file():
        raise RuntimeError("Windows PowerShell 5.1 bulunamadı")
    cmd = [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script]
    proc = subprocess.run(cmd, shell=False, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=timeout, encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        detail = " ".join((proc.stderr or "").split())[:200]
        raise RuntimeError(f"CIM sorgusu başarısız (çıkış kodu {proc.returncode}): {detail}")
    if len(proc.stdout.encode("utf-8")) > 200_000:
        raise RuntimeError("CIM yanıtı sınırı aştı")
    result = json.loads(proc.stdout.lstrip("\ufeff"))
    if not isinstance(result, dict):
        raise ValueError("Invalid Windows query response")
    if name == "focus" and not (isinstance(result.get("role"), str) and isinstance(result.get("enabled"), bool)):
        raise ValueError("Invalid accessibility response")
    if name == "startup" and not (isinstance(result.get("names"), list) and
                                  all(isinstance(x, str) for x in result["names"]) and
                                  isinstance(result.get("truncated"), bool)):
        raise ValueError("Invalid startup inventory")
    if name == "hardware" and not isinstance(result.get("operating_system"), dict):
        raise ValueError("CIM yanıt biçimi doğrulanamadı")
    return result


def _windows_cim(timeout=15):
    return windows_query("hardware", timeout)


def collect():
    """Observed values only; each missing source has an explicit error.

    Network interface state is local link state, not proof of internet access.
    No files, process lists, network addresses, credentials or commands are read.
    """
    result = {"observed_at": datetime.now(timezone.utc).isoformat(),
              "platform": platform.system(), "metrics": {}, "windows_cim": None, "errors": []}
    try:
        import psutil
    except ImportError:
        result["errors"].append("Sistem ölçüm kütüphanesi kullanılamıyor.")
        psutil = None
    if psutil is not None:
        def sample(name, fn):
            try:
                result["metrics"][name] = fn()
            except Exception as exc:
                result["metrics"][name] = None
                result["errors"].append(f"{name}: {type(exc).__name__}")
        sample("cpu_percent", lambda: psutil.cpu_percent(interval=0.2))
        def memory():
            value = psutil.virtual_memory()
            return {"percent": value.percent, "available_bytes": value.available, "total_bytes": value.total}
        sample("memory", memory)
        def disk():
            value = psutil.disk_usage(Path.home().anchor or "/")
            return {"percent": value.percent, "free_bytes": value.free, "total_bytes": value.total}
        sample("system_disk", disk)
        def battery():
            value = psutil.sensors_battery()
            if value is None:
                return None
            return {"percent": value.percent, "plugged_in": value.power_plugged}
        sample("battery", battery)
        sample("network_interfaces", lambda: [{"name": name, "up": stats.isup,
                                                "speed_mbps": stats.speed if stats.speed > 0 else None}
                                               for name, stats in list(psutil.net_if_stats().items())[:32]])
    if result["platform"] == "Windows":
        try:
            result["windows_cim"] = _windows_cim()
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
            result["errors"].append(f"Windows CIM: {type(exc).__name__}: {str(exc)[:120]}")
    return result
