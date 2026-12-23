"""Snapshot do sistema (início e fim) + avisos derivados. Coleta é bloqueante: rodar em thread."""
import glob
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

from ... import hardware, state, sysinfo, tweaks
from ...display import layout as L
from ...gpu import amd, nvidia
from .system import read_rapl


def _run(cmd, timeout=5):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def dir_size_mb(path, limit_s=4.0):
    import time
    total, t0 = 0, time.monotonic()
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
        if time.monotonic() - t0 > limit_s:
            break
    return round(total / 1e6, 1)


def shader_cache_sizes():
    out = {}
    home = Path.home()
    for p in list(home.glob(".cache/mesa_shader_cache*")):
        out[str(p)] = dir_size_mb(p)
    for steam in (home / ".steam/steam", home / ".local/share/Steam"):
        sc = steam / "steamapps" / "shadercache"
        if sc.is_dir():
            out[str(sc)] = dir_size_mb(sc)
            break
    return out


def monitors_info(monitors):
    out = []
    for m in monitors or []:
        best = L.max_refresh_mode(m) if m.enabled else None
        out.append({"connector": m.connector, "enabled": m.enabled, "primary": m.primary,
                    "mode": f"{m.current_mode.width}x{m.current_mode.height}" if m.current_mode else None,
                    "hz": round(m.current_mode.refresh, 2) if m.current_mode else None,
                    "max_hz": round(best.refresh, 2) if best else None})
    return out


def nvidia_snapshot(gpus):
    """Dados da NVIDIA com driver proprietário (None se não houver). Não consulta a dGPU se ela estiver suspensa."""
    bus = next((g["pci_bus"] for g in gpus if g["vendor"] == "nvidia" and g.get("driver") == "nvidia"), None)
    version = nvidia.driver_version()
    if not bus or not version:
        return None
    suspended = bool(nvidia.runtime_suspended(bus))
    value, source = nvidia.modeset(version=version)
    out = {"driver": version, "modeset": value, "modeset_source": source, "suspended": suspended,
           "prime": _run(["prime-select", "query"]).strip() if shutil.which("prime-select") else None}
    if not suspended:
        st = nvidia.read_stats(0, pci_bus=bus)
        if "error" not in st and not st.get("suspended"):
            out.update(name=st["name"], pstate=st["pstate"], power_limits=st["power_limits"],
                       power_requested=st["power_requested"])
    return out


def cpu_power_snapshot(root="/sys", cpuinfo="/proc/cpuinfo"):
    """Limites de potência da CPU Intel (RAPL) + estado do thermald. Só leitura. Em CPU AMD o thermald não se
    aplica: fica None, para as regras não deduzirem 'thermald parado'."""
    vendor = hardware.cpu_vendor(cpuinfo)
    thermald = None
    if vendor != "amd" and shutil.which("systemctl"):
        ativo = _run(["systemctl", "is-active", "thermald"], timeout=3).strip() == "active"
        exec_start = _run(["systemctl", "show", "thermald", "-p", "ExecStart", "--value"], timeout=3)
        thermald = {"active": ativo, "adaptive": "--adaptive" in exec_start}
    # maior entre os núcleos: em CPUs híbridas os núcleos P preferenciais vão além do cpu0
    khz = [int(v) for v in (sysinfo.read(f) for f in glob.glob(f"{root}/devices/system/cpu/cpu[0-9]*/cpufreq/cpuinfo_max_freq"))
           if v.isdigit()]
    return {"thermald": thermald, "cpu_vendor": vendor, "rapl_mmio": read_rapl("intel-rapl-mmio:0", root),
            "rapl_msr": read_rapl("intel-rapl:0", root), "max_mhz": max(khz) // 1000 if khz else None}


def take_snapshot(ctx=None, rebar=True):
    ctx = ctx or {}
    gpus = hardware.detect_gpus()
    card = amd.find_card()
    snap = {
        "kernel": platform.release(),
        "cmdline": sysinfo.read("/proc/cmdline"),
        "session": hardware.session_info(),
        "gpu_name": hardware.friendly_gpu_name(),
        "gpus": gpus,
        "monitors": monitors_info(ctx["get_monitors"]() if ctx.get("get_monitors") else []),
        "cpu": sysinfo.cpu_info(),
        "powerprofile": sysinfo.power_profile(),
        "thp": sysinfo.thp_info(),
        "swappiness": sysinfo.swappiness(),
        "swap": sysinfo.swap_info(),
        "ntsync": sysinfo.ntsync_present(),
        "vrr": sysinfo.vrr_enabled(),
        "cpu_power": cpu_power_snapshot(),
        "shader_caches_mb": shader_cache_sizes(),
        "profile": ctx["get_profile"]() if ctx.get("get_profile") else {},
        "profile_note": "perfil aberto na aba Steam ao iniciar a gravação; pode não ser o do jogo",
    }
    glx = _run(["glxinfo", "-B"]) if shutil.which("glxinfo") else ""
    m = re.search(r"OpenGL version string:\s*(.+)", glx)
    snap["mesa"] = m.group(1).strip() if m else None
    gm = _run(["gamemoded", "-s"]) if shutil.which("gamemoded") else ""
    snap["gamemode"] = gm.strip().splitlines()[0] if gm.strip() else None
    if card:
        st = amd.read_stats(card)
        snap["amd"] = {"card": card, "level": st["level"], "profile": st["profile"]}
    try:
        snap["tweaks"] = tweaks.tweaks_status()
    except Exception:
        snap["tweaks"] = None
    try:   # só o que a verificação dos ajustes usa (o estado inteiro tem preferências da interface)
        st = state.load()
        snap["machine_state"] = {k: st[k] for k in ("system_power_profile_previous",) if k in st}
        nv_prev = tweaks.nvidia_previous_current(st)   # só o registro deste boot
        if nv_prev:
            snap["machine_state"]["nvidia_previous"] = nv_prev
    except Exception:
        snap["machine_state"] = {}
    snap_nv = nvidia_snapshot(gpus)
    if snap_nv:
        snap["nvidia"] = snap_nv
    if rebar and shutil.which("vulkaninfo"):
        snap["rebar"] = sysinfo.parse_rebar(_run(["vulkaninfo"], timeout=20))
    return snap


def snapshot_warnings(snap):
    """Lista de textos de aviso derivados do snapshot (pura)."""
    w = []
    mons = [m for m in snap.get("monitors", []) if m["enabled"]]
    primary = next((m for m in mons if m["primary"]), mons[0] if mons else None)
    for m in mons:
        if m["hz"] and m["max_hz"] and m["max_hz"] - m["hz"] > 1:
            w.append(f"monitor {m['connector']} em {m['hz']:.0f} Hz com suporte a {m['max_hz']:.0f} Hz")
    if primary:
        for m in mons:
            if m is not primary and m["hz"] and primary["hz"] and abs(m["hz"] - primary["hz"]) > 1:
                w.append(f"segundo monitor ({m['connector']}) em {m['hz']:.0f} Hz difere do principal ({primary['hz']:.0f} Hz)")
    if not snap.get("vrr"):
        w.append("VRR desligado")
    if not snap.get("ntsync"):
        w.append("/dev/ntsync ausente")
    nv = snap.get("nvidia")
    if nv:
        if nv.get("modeset") is False:
            w.append("nvidia-drm.modeset desligado (necessário para Wayland e gamescope)")
        req, default = nv.get("power_requested"), (nv.get("power_limits") or {}).get("default")
        if req is not None and default is not None and req < default:
            w.append(f"limite de potência da NVIDIA em {req:.0f} W, abaixo do padrão ({default:.0f} W)")
    if any(g.get("vendor") == "nvidia" and g.get("driver") == "nouveau" for g in snap.get("gpus", [])):
        w.append("GPU NVIDIA usando nouveau (driver proprietário não carregado)")
    amd_info = snap.get("amd")
    if amd_info and amd_info.get("level") == "auto":
        w.append("DPM da GPU em 'auto' (clocks podem demorar a subir)")
    if snap.get("powerprofile") and snap["powerprofile"] != "performance":
        w.append(f"powerprofilesctl em '{snap['powerprofile']}' (não é performance)")
    if snap.get("rebar") is False:
        w.append("Resizable BAR desligado")
    return w
