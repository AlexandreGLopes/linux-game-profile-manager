"""Detecção de GPU (fabricante), sessão gráfica e nome amigável. Sem Gtk."""
import os
import re
import shutil
import subprocess
from pathlib import Path

VENDOR_IDS = {"0x1002": "amd", "0x10de": "nvidia", "0x8086": "intel"}
VENDOR_LABELS = {"amd": "AMD", "nvidia": "NVIDIA", "intel": "Intel híbrido"}
VENDOR_SHORT = {"amd": "AMD", "nvidia": "NVIDIA", "intel": "Intel"}


def cpu_vendor(cpuinfo="/proc/cpuinfo") -> str:
    """Fabricante da CPU pelo primeiro vendor_id: 'intel', 'amd' ou '' (desconhecido ou ilegível)."""
    try:
        with open(cpuinfo, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("vendor_id"):
                    value = line.partition(":")[2].strip()
                    return {"GenuineIntel": "intel", "AuthenticAMD": "amd"}.get(value, "")
    except OSError:
        pass
    return ""


def thermald_supported(vendor) -> bool:
    """O thermald só funciona em CPU Intel; fabricante desconhecido mantém o comportamento padrão."""
    return vendor != "amd"


def gpu_driver(card, drm_root="/sys/class/drm") -> str:
    """Nome do driver do kernel da GPU (nvidia, nouveau, amdgpu, i915, xe) ou '' se desconhecido."""
    try:
        return os.path.basename(os.readlink(f"{drm_root}/{card}/device/driver"))
    except OSError:
        return ""


def detect_gpus(drm_root="/sys/class/drm"):
    """Retorna [{'card': 'card1', 'vendor': 'amd', 'pci_id': '0x1002', 'driver': 'amdgpu', 'pci_bus': '0000:06:00.0'}...]."""
    gpus = []
    root = Path(drm_root)
    if not root.is_dir():
        return gpus
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if not re.fullmatch(r"card[0-9]+", entry.name):
            continue
        try:
            pci_id = (entry / "device" / "vendor").read_text().strip().lower()
        except OSError:
            continue
        vendor = VENDOR_IDS.get(pci_id)
        if vendor:
            gpus.append({
                "card": entry.name, "vendor": vendor, "pci_id": pci_id,
                "driver": gpu_driver(entry.name, drm_root),
                "pci_bus": os.path.basename(os.path.realpath(entry / "device")),
            })
    return gpus


def resolve_auto_vendor(gpus) -> str:
    """Escolhe o fabricante 'ativo' para o modo Auto.

    Intel + NVIDIA => 'intel' (notebook híbrido: emite opções NVIDIA e Intel/Mesa).
    """
    vendors = {g["vendor"] for g in gpus}
    if "intel" in vendors and "nvidia" in vendors:
        return "intel"
    for v in ("amd", "nvidia", "intel"):
        if v in vendors:
            return v
    return "nvidia"  # comportamento da v1.8 quando nada é detectado


def active_vendors(vendor: str) -> set:
    """Conjunto de fabricantes cujas opções são emitidas (além de 'any')."""
    if vendor == "intel":
        return {"intel", "nvidia", "any"}
    return {vendor, "any"}


def session_info() -> dict:
    return {
        "session_type": os.environ.get("XDG_SESSION_TYPE", "").lower(),
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP", ""),
    }


def friendly_gpu_name(timeout=3):
    """Nome amigável da GPU via vulkaninfo/glxinfo. Bloqueante (até `timeout` s): chamar em thread."""
    attempts = []
    if shutil.which("vulkaninfo"):
        attempts.append((["vulkaninfo", "--summary"], r"deviceName\s*=\s*(.+)"))
    if shutil.which("glxinfo"):
        attempts.append((["glxinfo", "-B"], r"Device:\s*(.+?)\s*\("))
    for cmd, pattern in attempts:
        try:
            out = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout,
                env={**os.environ, "LC_ALL": "C"},
            ).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        names = [m.strip() for m in re.findall(pattern, out) if "llvmpipe" not in m]
        if names:
            return names[0]
    return None
