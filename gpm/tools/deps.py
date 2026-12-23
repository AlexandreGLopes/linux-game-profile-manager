"""Catálogo de ferramentas, verificação e instalação via apt. Sem Gtk."""
import importlib.util
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, FrozenSet, List, Optional

from .. import hardware

HELPER_PATH = "/usr/local/libexec/gpm-helper"
REQUIRED, RECOMMENDED, OPTIONAL = "obrigatória", "recomendada", "opcional"
AMD, NVIDIA, HYBRID = frozenset({"amd"}), frozenset({"nvidia"}), frozenset({"intel"})  # 'intel' = híbrido Intel + NVIDIA


def _which(name):
    return lambda: shutil.which(name) is not None


def _module(name):
    return lambda: importlib.util.find_spec(name) is not None


@dataclass
class Tool:
    id: str
    label: str
    why: str
    check: Callable[[], bool]
    apt: Optional[List[str]]
    manual_url: Optional[str]
    needed_by: List[str]
    level: str
    note: str = ""    # dica quando não há botão de instalação
    vendors: FrozenSet[str] = frozenset({"any"})   # fabricantes para os quais a ferramenta vale


CATALOG = [
    Tool("pygobject", "PyGObject + GTK3", "Interface gráfica do app.", _module("gi"),
         ["python3-gi", "gir1.2-gtk-3.0"], None, ["app"], REQUIRED),
    Tool("cairo", "cairo para Python", "Desenha o diagrama de monitores.", _module("cairo"),
         ["python3-gi-cairo"], None, ["diagrama de monitores"], REQUIRED),
    Tool("mangohud", "MangoHud", "Overlay e log de frametimes (base do Diagnóstico).", _which("mangohud"),
         ["mangohud"], None, ["overlay", "diagnóstico"], RECOMMENDED),
    Tool("gamemode", "GameMode", "Perfil de desempenho enquanto o jogo roda.", _which("gamemoderun"),
         ["gamemode"], None, ["wrapper gamemoderun"], RECOMMENDED),
    Tool("pkexec", "pkexec (polkit)", "Pede a senha de administrador para o helper root.", _which("pkexec"),
         ["pkexec"], None, ["helper root (AMD, ntsync, apt)"], REQUIRED),
    Tool("amd_helper", "Helper root do app", "Escreve nível/perfil/clocks da GPU (AMD e NVIDIA) e carrega o ntsync.",
         lambda: os.access(HELPER_PATH, os.X_OK), None, None, ["aba Máquina"], RECOMMENDED,
         note="Instalado pelo install.sh."),
    Tool("ppd", "power-profiles-daemon", "Perfis de energia do sistema.", _which("powerprofilesctl"),
         ["power-profiles-daemon"], None, ["aba Máquina"], RECOMMENDED),
    Tool("vulkan_tools", "vulkan-tools", "vulkaninfo: nome da GPU e detecção de Resizable BAR.", _which("vulkaninfo"),
         ["vulkan-tools"], None, ["snapshot", "ReBAR"], RECOMMENDED),
    Tool("mesa_utils", "mesa-utils", "glxinfo: versão do Mesa e nome da GPU.", _which("glxinfo"),
         ["mesa-utils"], None, ["snapshot"], RECOMMENDED),
    Tool("lm_sensors", "lm-sensors", "Sensores de temperatura extras.", _which("sensors"),
         ["lm-sensors"], None, ["temperaturas"], OPTIONAL),
    Tool("sysstat", "sysstat", "pidstat/iostat para análise manual.", _which("pidstat"),
         ["sysstat"], None, ["análise manual"], OPTIONAL),
    Tool("radeontop", "radeontop", "Monitor de uso da GPU AMD no terminal.", _which("radeontop"),
         ["radeontop"], None, ["monitor AMD"], OPTIONAL, vendors=AMD),
    Tool("corectrl", "CoreCtrl", "GUI de clocks/fan da AMD.", _which("corectrl"),
         ["corectrl"], None, ["clocks/fan AMD"], OPTIONAL, vendors=AMD),
    Tool("lact", "LACT", "Overclock/undervolt/curva de fan da AMD.", _which("lact"),
         None, "https://github.com/ilya-zlobintsev/LACT/releases", ["OC/undervolt AMD"], OPTIONAL, vendors=AMD),
    Tool("amdgpu_top", "amdgpu_top", "Métricas detalhadas da GPU AMD.", _which("amdgpu_top"),
         None, "https://github.com/Umio-Yasuno/amdgpu_top/releases", ["métricas AMD"], OPTIONAL, vendors=AMD),
    Tool("nvidia_driver", "Driver proprietário NVIDIA", "Necessário para o painel NVIDIA, o Diagnóstico da GPU e o DLSS.",
         lambda: os.path.exists("/proc/driver/nvidia/version"), None, None, ["aba Máquina", "Diagnóstico"], REQUIRED,
         note="Instale com: sudo ubuntu-drivers install (e reinicie).", vendors=NVIDIA),
    Tool("nvidia_smi", "nvidia-smi", "Telemetria e controle de clocks/potência da GPU NVIDIA.", _which("nvidia-smi"),
         None, None, ["painel NVIDIA", "Diagnóstico"], RECOMMENDED,
         note="Vem junto com o driver NVIDIA (pacote nvidia-utils).", vendors=NVIDIA),
    Tool("nvidia_settings", "nvidia-settings", "PowerMizer, SyncToVBlank e AllowFlipping (só em sessão X11).",
         _which("nvidia-settings"), ["nvidia-settings"], None, ["aba Máquina (X11)"], OPTIONAL, vendors=NVIDIA),
    Tool("nvidia_prime", "nvidia-prime", "prime-select: alterna o modo PRIME (só notebook híbrido).",
         _which("prime-select"), ["nvidia-prime"], None, ["aba Máquina (híbrido)"], OPTIONAL, vendors=HYBRID),
    Tool("nvtop", "nvtop", "Monitor de uso da GPU no terminal (NVIDIA, AMD e Intel).", _which("nvtop"),
         ["nvtop"], None, ["monitor de GPU"], OPTIONAL),
    Tool("zram", "zram (systemd-zram-generator)", "Swap comprimido na RAM: reserva para picos de memória sem usar o disco.",
         lambda: os.path.exists("/usr/lib/systemd/system-generators/zram-generator"),
         ["systemd-zram-generator"], None, ["aba Máquina (zram)"], OPTIONAL),
    Tool("gamescope", "gamescope", "Compositor de jogos (wrapper opcional). Sem pacote no Ubuntu 24.04.",
         _which("gamescope"), None, "https://github.com/ValveSoftware/gamescope", ["wrapper gamescope"], OPTIONAL),
    Tool("xrandr", "xrandr", "Controle de monitores em X11 não-GNOME.", _which("xrandr"),
         ["x11-xserver-utils"], None, ["monitores (X11)"], OPTIONAL),
    Tool("ntsync", "Módulo ntsync", "Sincronização rápida de threads para o Proton.", lambda: os.path.exists("/dev/ntsync"),
         None, None, ["Proton"], RECOMMENDED, note='Use "Carregar ntsync" na aba Máquina.'),
]
CATALOG_BY_ID = {t.id: t for t in CATALOG}


def status(tool: Tool) -> bool:
    try:
        return bool(tool.check())
    except Exception:
        return False


def relevant(tool: Tool, vendor: Optional[str]) -> bool:
    """A ferramenta vale para o fabricante ativo? vendor=None: sem filtro. 'intel' (híbrido) inclui NVIDIA."""
    if vendor is None or "any" in tool.vendors:
        return True
    return bool(tool.vendors & hardware.active_vendors(vendor))


def catalog_for(vendor: Optional[str], catalog=None) -> List[Tool]:
    return [t for t in (catalog or CATALOG) if relevant(t, vendor)]


def missing(levels=None, catalog=None, vendor=None) -> List[Tool]:
    return [t for t in catalog_for(vendor, catalog) if not status(t) and (levels is None or t.level in levels)]


def apt_candidate(pkg: str) -> bool:
    """True se o apt conhece um candidato de instalação para o pacote."""
    try:
        out = subprocess.run(["apt-cache", "policy", pkg], capture_output=True, text=True, timeout=10,
                             env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    for line in out.splitlines():
        if line.strip().startswith("Candidate:"):
            return "(none)" not in line
    return False


def installable(tools, candidate_fn=apt_candidate):
    """Divide em (instaláveis_via_apt, manuais). Pacote sem candidato vira manual."""
    ok, manual = [], []
    for t in tools:
        if t.apt and all(candidate_fn(p) for p in t.apt):
            ok.append(t)
        else:
            manual.append(t)
    return ok, manual


def apt_command(tools) -> List[str]:
    pkgs = []
    for t in tools:
        for p in (t.apt or []):
            if p not in pkgs:
                pkgs.append(p)
    return ["pkexec", "apt-get", "install", "-y", *pkgs] if pkgs else []


def run_streaming(cmd, on_line, timeout=1800):
    """Executa cmd transmitindo cada linha a on_line. Retorna o código de saída. Bloqueante."""
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    except OSError as exc:
        on_line(f"Erro ao executar: {exc}")
        return 127
    try:
        for line in proc.stdout:
            on_line(line.rstrip("\n"))
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        on_line("Tempo esgotado.")
        return 124
