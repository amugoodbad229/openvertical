"""Cross-platform OS, CPU, GPU (NVIDIA, AMD, Intel, Apple) and RAM detection.

Kept free of internal backend imports so both toolbox.py (OS/GPU-aware downloads) and
agents.py / gpu_dispatcher.py can call detect() without circular imports.
"""

from functools import cache
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_VIRTUAL_GPU = re.compile(r"microsoft basic|virtual|remote|parsec|citrix|iddcx|meta |mirror|luminon", re.I)
_DISCRETE_HINT = re.compile(r"\b(rtx|gtx|quadro|tesla|titan|rx\s*\d|radeon pro|instinct|arc\s*[ab]\d|apple m\d)\b", re.I)


def system_id() -> str:
    """Normalized platform tag used by toolbox.json: win32-x64, linux-x64, darwin-arm64, etc."""
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    return f"{sys.platform}-{arch}"


def short_cpu(model: str) -> str:
    """Short human-readable CPU model: 'AMD Ryzen 5 5600H with Radeon Graphics' -> 'Ryzen 5 5600H'."""
    text = re.sub(r"\(R\)|\(TM\)|\(tm\)|\(r\)", "", model or "")
    text = re.sub(r"\s+with\s+.*$", "", text, flags=re.I)
    text = re.sub(r"\s+w/\s+.*$", "", text, flags=re.I)
    text = re.sub(r"\s+@\s*[\d.]+\s*[GM]Hz.*$", "", text, flags=re.I)
    text = re.sub(r"\b\d+-Core\b", "", text, flags=re.I)
    text = re.sub(r"\b(CPU|Processor|Mobile|Desktop|APU)\b", "", text, flags=re.I)
    text = re.sub(r"^\d+(?:st|nd|rd|th)\s+Gen\s+", "", text.strip(), flags=re.I)
    text = re.sub(r"^(AMD|Intel)\s+", "", text.strip(), flags=re.I)
    text = re.sub(r"^Core\s+(i[3579]-)", r"\1", text.strip())
    return re.sub(r"\s+", " ", text).strip()


def short_gpu(name: str) -> str:
    """Short human-readable GPU model across NVIDIA, AMD, Intel and Apple."""
    text = re.sub(r"\(R\)|\(TM\)|\(tm\)|\(r\)", "", name or "")
    text = re.sub(r"^NVIDIA\s+", "", text.strip(), flags=re.I)
    text = re.sub(r"^GeForce\s+", "", text.strip(), flags=re.I)
    text = re.sub(r"^AMD\s+Radeon\s+(?=RX\b)", "", text.strip(), flags=re.I)
    text = re.sub(r"^AMD\s+", "", text.strip(), flags=re.I)
    text = re.sub(r"^Intel\s+(?=Arc\b|Iris\b|UHD\b|HD\b)", "", text.strip(), flags=re.I)
    text = re.sub(r"\s+Laptop\s+GPU\b", "", text, flags=re.I)
    text = re.sub(r"\s+Graphics$", "", text, flags=re.I)
    text = re.sub(r"\s+Series$", "", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def _vendor_from_text(text: str) -> str:
    low = (text or "").lower()
    if "nvidia" in low or "ven_10de" in low or "0x10de" in low or re.search(r"\b(rtx|gtx|quadro|tesla)\b", low):
        return "nvidia"
    if "amd" in low or "radeon" in low or "ven_1002" in low or "0x1002" in low or "instinct" in low:
        return "amd"
    if "apple" in low:
        return "apple"
    if "intel" in low or "ven_8086" in low or "0x8086" in low:
        return "intel"
    if "moore threads" in low or "ven_1ed5" in low or "0x1ed5" in low or re.search(r"\bmtt s\d", low):
        return "moore"
    return "unknown"


def _backend_for(vendor: str) -> str:
    if sys.platform == "darwin":
        return "Metal" if vendor in ("apple", "amd", "intel") else "CPU"
    if vendor == "nvidia":
        return "Vulkan / CUDA"
    if vendor == "amd":
        return "Vulkan / HIP" if sys.platform.startswith("linux") else "Vulkan / OpenCL"
    if vendor in ("intel", "moore"):
        return "Vulkan / OpenCL"
    return "CPU"


def _run(args: list[str], timeout: float = 5.0) -> str:
    try:
        done = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
        return done.stdout if done.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _rounded_ram_gb(total_bytes: int) -> int:
    if total_bytes <= 0:
        return 0
    gib = total_bytes / (1024 ** 3)
    return math.ceil(gib) if (gib - int(gib)) >= 0.125 else max(1, int(gib))


def detect_os() -> dict:
    sys_id = system_id()
    arch = sys_id.split("-", 1)[1]
    name, version = platform.system(), platform.release()
    if sys.platform == "win32":
        name = "Windows"
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
                product = str(winreg.QueryValueEx(key, "ProductName")[0] or "Windows")
                build = int(str(winreg.QueryValueEx(key, "CurrentBuildNumber")[0] or "0"))
                try:
                    disp = str(winreg.QueryValueEx(key, "DisplayVersion")[0] or "")
                except OSError:
                    disp = ""
            base = "Windows 11" if build >= 22000 else re.sub(r"^Microsoft\s+", "", product).split(" Home")[0].split(" Pro")[0].split(" Enterprise")[0]
            name = base.strip() or "Windows"
            version = f"{disp} ({build})".strip() if disp else str(build)
        except OSError:
            pass
    elif sys.platform == "darwin":
        mac = platform.mac_ver()[0]
        major = mac.split(".")[0] if mac else ""
        name = f"macOS {major}".strip()
        version = mac
    elif sys.platform.startswith("linux"):
        try:
            fields = {}
            for line in Path("/etc/os-release").read_text(encoding="utf-8", errors="replace").splitlines():
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    fields[k.strip()] = v.strip().strip('"')
            distro = fields.get("NAME") or "Linux"
            ver = fields.get("VERSION_ID") or ""
            name = f"{distro} {ver}".strip() if ver and ver not in distro else (fields.get("PRETTY_NAME") or distro)
            version = ver
        except OSError:
            name = "Linux"
    return {
        "system": sys_id,
        "arch": arch,
        "name": name,
        "version": version,
        "short": f"{name} {arch}".strip(),
    }


def detect_ram() -> dict:
    total = 0
    if psutil is not None:
        try:
            total = int(psutil.virtual_memory().total)
        except Exception:
            total = 0
    if total <= 0 and sys.platform == "win32":
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total = int(stat.ullTotalPhys)
    elif total <= 0 and Path("/proc/meminfo").is_file():
        m = re.search(r"^MemTotal:\s*(\d+)\s*kB", Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace"), re.M)
        if m:
            total = int(m.group(1)) * 1024
    elif total <= 0 and sys.platform == "darwin":
        out = _run(["sysctl", "-n", "hw.memsize"]).strip()
        if out.isdigit():
            total = int(out)
    gib = round(total / (1024 ** 3), 1) if total else 0.0
    gb = _rounded_ram_gb(total)
    return {"bytes": total, "gib": gib, "gb": gb, "short": f"{gb} GB RAM" if gb else ""}


def detect_cpu() -> dict:
    threads = os.cpu_count() or 1
    cores = (psutil.cpu_count(logical=False) if psutil is not None else None) or 0
    model = ""
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                model = str(winreg.QueryValueEx(key, "ProcessorNameString")[0] or "").strip()
        except OSError:
            pass
    elif sys.platform == "darwin":
        model = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
        if not cores:
            c = _run(["sysctl", "-n", "hw.physicalcpu"]).strip()
            cores = int(c) if c.isdigit() else 0
    elif Path("/proc/cpuinfo").is_file():
        text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^(?:model name|Model)\s*:\s*(.+)$", text, re.M)
        if m:
            model = m.group(1).strip()
    model = model or platform.processor() or "Processor"
    cores = cores or threads
    short = short_cpu(model) or "CPU"
    count = f"{cores}c/{threads}t" if cores != threads else f"{cores}c"
    return {
        "model": model,
        "short": short,
        "cores": cores,
        "threads": threads,
        "summary": f"{short} {count}".strip(),
    }


def _nvidia_gpus() -> list[dict]:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return []
    out = _run([smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"], timeout=8.0)
    gpus = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        try:
            total_gb = round(float(parts[1]) / 1024.0, 1)
            free_gb = round(float(parts[2]) / 1024.0, 1) if len(parts) >= 3 else total_gb
        except ValueError:
            continue
        name = parts[0]
        gpus.append({
            "vendor": "nvidia",
            "model": name,
            "short": short_gpu(name),
            "vram_gb": total_gb,
            "vram_free_gb": free_gb,
            "discrete": True,
            "backend": _backend_for("nvidia"),
        })
    return gpus


def _windows_registry_gpus() -> list[dict]:
    if sys.platform != "win32":
        return []
    import winreg

    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    gpus = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            idx = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, idx)
                    idx += 1
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub) as key:
                        name = str(winreg.QueryValueEx(key, "DriverDesc")[0] or "").strip()
                        if not name or _VIRTUAL_GPU.search(name):
                            continue
                        try:
                            match_id = str(winreg.QueryValueEx(key, "MatchingDeviceId")[0] or "")
                        except OSError:
                            match_id = ""
                        vram_bytes = 0
                        for field in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw = winreg.QueryValueEx(key, field)[0]
                                if isinstance(raw, int):
                                    vram_bytes = raw
                                elif isinstance(raw, (bytes, bytearray)) and len(raw) in (4, 8):
                                    vram_bytes = int.from_bytes(raw, "little", signed=False)
                                if vram_bytes > 0:
                                    break
                            except OSError:
                                continue
                        vendor = _vendor_from_text(match_id + " " + name)
                        vram_gb = round(vram_bytes / (1024 ** 3), 1) if vram_bytes else 0.0
                        discrete = bool(_DISCRETE_HINT.search(name) or vram_gb >= 2.0)
                        gpus.append({
                            "vendor": vendor,
                            "model": name,
                            "short": short_gpu(name),
                            "vram_gb": vram_gb,
                            "vram_free_gb": round(vram_gb * 0.85, 1) if vram_gb else 0.0,
                            "discrete": discrete,
                            "backend": _backend_for(vendor),
                        })
                except OSError:
                    continue
    except OSError:
        return []
    return gpus


def _macos_gpus(ram_gb: int) -> list[dict]:
    if sys.platform != "darwin":
        return []
    raw = _run(["system_profiler", "SPDisplaysDataType", "-json"], timeout=8.0)
    try:
        items = json.loads(raw).get("SPDisplaysDataType", [])
    except ValueError:
        return []
    gpus = []
    for item in items:
        name = str(item.get("sppci_model") or item.get("_name") or "").strip()
        if not name:
            continue
        vendor = _vendor_from_text(str(item.get("spdisplays_vendor") or "") + " " + name)
        vram_text = str(item.get("spdisplays_vram") or item.get("spdisplays_vram_shared") or "")
        m = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB)", vram_text, re.I)
        if m:
            vram_gb = round(float(m.group(1)) / (1024.0 if m.group(2).upper() == "MB" else 1.0), 1)
        elif vendor == "apple" and ram_gb:
            vram_gb = float(ram_gb)  # Apple Silicon unified memory
        else:
            vram_gb = 0.0
        gpus.append({
            "vendor": vendor,
            "model": name,
            "short": short_gpu(name),
            "vram_gb": vram_gb,
            "vram_free_gb": round(vram_gb * 0.75, 1) if vram_gb else 0.0,
            "discrete": vendor == "apple" or vram_gb >= 2.0 or bool(_DISCRETE_HINT.search(name)),
            "backend": _backend_for(vendor),
        })
    return gpus


def _linux_drm_gpus() -> list[dict]:
    if not sys.platform.startswith("linux"):
        return []
    drm = Path("/sys/class/drm")
    if not drm.is_dir():
        return []
    lspci_lines = _run(["lspci", "-nn"], timeout=5.0).splitlines() if shutil.which("lspci") else []
    gpus = []
    for card in sorted(drm.glob("card[0-9]*")):
        dev = card / "device"
        if not (dev / "vendor").is_file():
            continue
        vendor_hex = (dev / "vendor").read_text(encoding="utf-8", errors="replace").strip().lower()
        vendor = _vendor_from_text(vendor_hex)
        if vendor == "unknown":
            continue
        slot = ""
        try:
            slot = dev.resolve().name.removeprefix("0000:")
        except OSError:
            pass
        name = ""
        if slot:
            for line in lspci_lines:
                if line.lower().startswith(slot.lower()):
                    m = re.search(r":\s*(.+?)(?:\s*\[[0-9a-f]{4}:[0-9a-f]{4}\])?(?:\s*\(rev .*\))?$", line, re.I)
                    if m:
                        name = re.sub(r"^[^:]+:\s*", "", m.group(1)).strip()
                    break
        name = name or f"{vendor.upper()} GPU"
        vram_gb, free_gb = 0.0, 0.0
        vram_file = dev / "mem_info_vram_total"
        used_file = dev / "mem_info_vram_used"
        if vram_file.is_file():
            try:
                total = int(vram_file.read_text(encoding="utf-8").strip())
                vram_gb = round(total / (1024 ** 3), 1)
                used = int(used_file.read_text(encoding="utf-8").strip()) if used_file.is_file() else 0
                free_gb = round(max(0, total - used) / (1024 ** 3), 1)
            except (OSError, ValueError):
                pass
        gpus.append({
            "vendor": vendor,
            "model": name,
            "short": short_gpu(name),
            "vram_gb": vram_gb,
            "vram_free_gb": free_gb or round(vram_gb * 0.85, 1),
            "discrete": bool(_DISCRETE_HINT.search(name) or vram_gb >= 2.0),
            "backend": _backend_for(vendor),
        })
    return gpus


def pick_primary_gpu(gpus: list[dict]) -> dict | None:
    """Choose the primary compute GPU: discrete before integrated, then highest VRAM, then vendor order."""
    if not gpus:
        return None
    rank = {"nvidia": 3, "amd": 3, "apple": 3, "moore": 3, "intel": 2, "unknown": 1}
    return max(gpus, key=lambda g: (bool(g.get("discrete")), float(g.get("vram_gb") or 0.0), rank.get(g.get("vendor", ""), 0)))


def detect_gpus(ram_gb: int = 0) -> list[dict]:
    found = _nvidia_gpus()
    seen = {g["short"].lower() for g in found}
    extra = _windows_registry_gpus() if sys.platform == "win32" else (_macos_gpus(ram_gb) if sys.platform == "darwin" else _linux_drm_gpus())
    for g in extra:
        key = g["short"].lower()
        if key in seen or (g["vendor"] == "nvidia" and any(x["vendor"] == "nvidia" for x in found)):
            continue
        seen.add(key)
        found.append(g)
    return found


def format_vram(gb: float) -> str:
    if gb <= 0:
        return ""
    return f"{gb:.0f} GB" if abs(gb - round(gb)) < 0.15 or gb >= 2.0 else f"{gb:.1f} GB"


@cache
def detect() -> dict:
    """Full hardware & OS snapshot, cached once per process."""
    os_info = detect_os()
    ram_info = detect_ram()
    cpu_info = detect_cpu()
    gpus = detect_gpus(ram_info["gb"])
    primary = pick_primary_gpu(gpus)
    if primary:
        vram = format_vram(primary["vram_gb"])
        gpu_summary = f"{primary['short']} {vram}".strip()
        gpu_info = primary | {"summary": gpu_summary, "found": True}
    else:
        gpu_info = {
            "vendor": "none",
            "model": "No dedicated GPU",
            "short": "CPU only",
            "vram_gb": 0.0,
            "vram_free_gb": 0.0,
            "discrete": False,
            "backend": "CPU",
            "summary": "CPU only",
            "found": False,
        }
    return {
        "os": os_info,
        "cpu": cpu_info,
        "gpu": gpu_info,
        "gpus": gpus,
        "ram": ram_info,
    }


def gpu_vendor() -> str:
    """Primary GPU vendor: 'nvidia', 'amd', 'intel', 'apple', or 'none'."""
    return detect()["gpu"]["vendor"]
