"""Leitores/parsers de informações do sistema (sysfs/proc). Sem Gtk; aceitam `root` para teste."""
import re
import subprocess
from pathlib import Path


def read(path, default=""):
    try:
        with open(path, "r", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return default


def bracketed(text: str) -> str:
    """'always [madvise] never' -> 'madvise'."""
    m = re.search(r"\[([^\]]+)\]", text or "")
    return m.group(1) if m else (text or "")


def parse_dpm_clock(text: str):
    """pp_dpm_sclk/mclk: linha com '*' -> MHz atual (int) ou None."""
    for line in (text or "").splitlines():
        if line.rstrip().endswith("*"):
            m = re.search(r":\s*(\d+)\s*[Mm][Hh]z", line)
            if m:
                return int(m.group(1))
    return None


def parse_power_profiles(text: str):
    """pp_power_profile_mode -> [(indice, nome, ativo)]."""
    out = []
    for line in (text or "").splitlines():
        m = re.match(r"^\s*(\d+)\s+([A-Za-z0-9_]+)(\*?)\s*:", line)
        if m:
            out.append((int(m.group(1)), m.group(2), m.group(3) == "*"))
    return out


def parse_rebar(vulkaninfo_text: str):
    """True/False/None. Usa o 1º dispositivo do bloco VkPhysicalDeviceMemoryProperties.

    ReBAR ligado = existe tipo DEVICE_LOCAL+HOST_VISIBLE cujo heap tem ~ o tamanho do maior heap DEVICE_LOCAL.
    """
    heaps, types = {}, []
    cur_heap, cur_type, section = None, None, None
    for line in vulkaninfo_text.splitlines():
        s = line.strip()
        if s.startswith("VkPhysicalDeviceMemoryProperties") and heaps:
            break  # só o primeiro dispositivo
        m = re.match(r"memoryHeaps\[(\d+)\]:", s)
        if m:
            cur_heap, cur_type, section = int(m.group(1)), None, "heap"
            heaps[cur_heap] = {"size": 0, "local": False}
            continue
        m = re.match(r"memoryTypes\[(\d+)\]:", s)
        if m:
            cur_type, cur_heap, section = {"heap": None, "flags": set()}, None, "type"
            types.append(cur_type)
            continue
        if cur_heap is not None:
            m = re.match(r"size\s*=\s*(\d+)", s)
            if m:
                heaps[cur_heap]["size"] = int(m.group(1))
            if s == "MEMORY_HEAP_DEVICE_LOCAL_BIT":
                heaps[cur_heap]["local"] = True
        elif cur_type is not None:
            m = re.match(r"heapIndex\s*=\s*(\d+)", s)
            if m:
                cur_type["heap"] = int(m.group(1))
            if s.startswith("MEMORY_PROPERTY_"):
                cur_type["flags"].add(s)
    local_sizes = [h["size"] for h in heaps.values() if h["local"]]
    if not local_sizes:
        return None
    biggest = max(local_sizes)
    for t in types:
        if {"MEMORY_PROPERTY_DEVICE_LOCAL_BIT", "MEMORY_PROPERTY_HOST_VISIBLE_BIT"} <= t["flags"]:
            if heaps.get(t["heap"], {"size": 0})["size"] >= 0.9 * biggest:
                return True
    return False


def ntsync_present() -> bool:
    return Path("/dev/ntsync").exists()


def swap_info(root="/proc/swaps"):
    lines = read(root).splitlines()[1:]
    zram = any("zram" in l for l in lines)
    return {"active": bool(lines), "zram": zram, "devices": [l.split()[0] for l in lines if l.split()]}


def cpu_info(cpu_root="/sys/devices/system/cpu/cpu0/cpufreq"):
    return {
        "governor": read(f"{cpu_root}/scaling_governor"),
        "epp": read(f"{cpu_root}/energy_performance_preference"),
    }


def thp_info(base="/sys/kernel/mm/transparent_hugepage"):
    return {"enabled": bracketed(read(f"{base}/enabled")), "defrag": bracketed(read(f"{base}/defrag"))}


def swappiness() -> str:
    return read("/proc/sys/vm/swappiness")


def power_profile() -> str:
    try:
        return subprocess.run(["powerprofilesctl", "get"], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------------------------------------------------------------- VRR (GNOME)
def parse_gsettings_list(text: str):
    return re.findall(r"'([^']+)'", text or "")


def vrr_enabled() -> bool:
    try:
        out = subprocess.run(["gsettings", "get", "org.gnome.mutter", "experimental-features"],
                             capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "variable-refresh-rate" in parse_gsettings_list(out)


def enable_vrr_flag() -> bool:
    """Adiciona variable-refresh-rate às experimental-features (sem root). Exige logout."""
    try:
        out = subprocess.run(["gsettings", "get", "org.gnome.mutter", "experimental-features"],
                             capture_output=True, text=True, timeout=3).stdout
        feats = parse_gsettings_list(out)
        if "variable-refresh-rate" not in feats:
            feats.append("variable-refresh-rate")
        value = "[" + ", ".join(f"'{f}'" for f in feats) + "]"
        return subprocess.run(["gsettings", "set", "org.gnome.mutter", "experimental-features", value],
                              capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
