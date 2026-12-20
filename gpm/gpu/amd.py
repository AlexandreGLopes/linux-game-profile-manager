"""AMD: leitura do sysfs (amdgpu) e escrita via helper root (pkexec). Sem Gtk."""
import glob
import os
import subprocess
from pathlib import Path

from .. import hardware
from ..sysinfo import parse_dpm_clock, parse_power_profiles, read

HELPER = "/usr/local/libexec/gpm-amd-helper"
LEVELS = [("auto", "auto"), ("high", "high"), ("profile_peak", "profile_peak"), ("manual", "manual")]
GAME_LEVEL = "high"
GAME_PROFILE_NAME = "3D_FULL_SCREEN"


def find_card(drm_root="/sys/class/drm"):
    for g in hardware.detect_gpus(drm_root):
        if g["vendor"] == "amd":
            return g["card"]
    return None


def helper_available() -> bool:
    return os.access(HELPER, os.X_OK)


def read_stats(card, drm_root="/sys/class/drm"):
    d = f"{drm_root}/{card}/device"
    stats = {
        "level": read(f"{d}/power_dpm_force_performance_level"),
        "sclk": parse_dpm_clock(read(f"{d}/pp_dpm_sclk")),
        "mclk": parse_dpm_clock(read(f"{d}/pp_dpm_mclk")),
        "busy": read(f"{d}/gpu_busy_percent"),
        "profiles": parse_power_profiles(read(f"{d}/pp_power_profile_mode")),
    }
    for key, f in (("vram_used", "mem_info_vram_used"), ("vram_total", "mem_info_vram_total"),
                   ("gtt_used", "mem_info_gtt_used")):
        v = read(f"{d}/{f}")
        stats[key] = int(v) if v.isdigit() else None
    stats["profile"] = next((n for i, n, a in stats["profiles"] if a), "")
    hw = sorted(glob.glob(f"{d}/hwmon/hwmon*"))
    temps, power, cap, fan = {}, None, None, None
    if hw:
        h = hw[0]
        for n in (1, 2, 3):
            label, val = read(f"{h}/temp{n}_label"), read(f"{h}/temp{n}_input")
            if label and val.isdigit():
                temps[label] = int(val) / 1000
        p, c, f = read(f"{h}/power1_average"), read(f"{h}/power1_cap"), read(f"{h}/fan1_input")
        power = int(p) / 1e6 if p.isdigit() else None
        cap = int(c) / 1e6 if c.isdigit() else None
        fan = int(f) if f.isdigit() else None
    stats.update(temps=temps, power=power, power_cap=cap, fan=fan)
    return stats


def profile_index(stats, name):
    for i, n, _a in stats["profiles"]:
        if n == name:
            return i
    return None


def run_helper(args, timeout=120):
    """Executa o helper via pkexec. Retorna (ok, mensagem). Bloqueante: chamar em thread."""
    if not helper_available():
        return False, "Helper não instalado. Rode o install.sh."
    try:
        res = subprocess.run(["pkexec", HELPER, *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, "pkexec não encontrado (instale o pacote 'pkexec')."
    except subprocess.TimeoutExpired:
        return False, "Tempo esgotado esperando o pkexec."
    if res.returncode == 0:
        return True, ""
    if res.returncode in (126, 127):
        return False, "Autenticação cancelada ou negada."
    return False, (res.stderr.strip() or f"Helper retornou código {res.returncode}.")
