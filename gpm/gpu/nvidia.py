"""NVIDIA: leitura via nvidia-smi e /proc, escrita via helper root (pkexec). Sem Gtk.

Regra de ouro: com a dGPU em runtime suspend (RTD3, notebook híbrido) NUNCA chamar o nvidia-smi,
porque isso a acorda e gasta bateria. Todo caminho de leitura passa por runtime_suspended().
"""
import functools
import glob
import os
import re
import shutil
import subprocess

from .. import hardware
from .helper import run_helper

SMI = "nvidia-smi"
PROC_VERSION = "/proc/driver/nvidia/version"
MODESET_PARAM = "/sys/module/nvidia_drm/parameters/modeset"
PCI_ROOT = "/sys/bus/pci/devices"
MODPROBE_DIRS = ("/etc/modprobe.d", "/run/modprobe.d", "/usr/lib/modprobe.d", "/lib/modprobe.d")

BASE_FIELDS = ["index", "name", "driver_version", "pci.bus_id", "pstate", "utilization.gpu", "utilization.memory",
               "clocks.gr", "clocks.mem", "clocks.max.gr", "clocks.max.mem", "memory.used", "memory.total",
               "temperature.gpu", "power.draw", "power.limit", "enforced.power.limit", "power.default_limit",
               "power.min_limit", "power.max_limit", "clocks.default_applications.graphics", "fan.speed"]
# Drivers novos usam o nome 'event'; antigos, 'throttle'.
THROTTLE_FIELDS = ["clocks_event_reasons.active", "clocks_throttle_reasons.active"]
STRING_FIELDS = {"name", "driver_version", "pci.bus_id", "pstate"}
NA_VALUES = {"", "n/a", "[n/a]", "[not supported]", "not supported", "[unknown error]", "[insufficient permissions]"}

# nvmlClocksEventReasons: bit -> (nome, texto)
REASONS = {
    0x1: ("GpuIdle", "ociosa"),
    0x2: ("ApplicationsClocksSetting", "clock de aplicação"),
    0x4: ("SwPowerCap", "limite de potência"),
    0x8: ("HwSlowdown", "slowdown de hardware"),
    0x10: ("SyncBoost", "sync boost"),
    0x20: ("SwThermalSlowdown", "térmico (software)"),
    0x40: ("HwThermalSlowdown", "térmico (hardware)"),
    0x80: ("HwPowerBrakeSlowdown", "freio de potência"),
    0x100: ("DisplayClockSetting", "clock do display"),
}
REASON_TEXT = {name: text for name, text in REASONS.values()}
THERMAL_REASONS = {"SwThermalSlowdown", "HwThermalSlowdown"}
POWER_REASONS = {"SwPowerCap", "HwPowerBrakeSlowdown"}

NOUVEAU_MSG = "Driver proprietário NVIDIA não carregado (nouveau). Instale com `sudo ubuntu-drivers install`."


# ---- disponibilidade, driver, modeset ----

def available(proc_version=PROC_VERSION) -> bool:
    return bool(shutil.which(SMI)) and os.path.exists(proc_version)


def driver_version(proc_version=PROC_VERSION) -> str:
    """Versão do módulo do kernel ('580.196.07') ou '' se o driver proprietário não está carregado."""
    try:
        with open(proc_version) as f:
            text = f.read()
    except OSError:
        return ""
    # Módulo fechado: 'Kernel Module  580.196.07'; aberto: 'Open Kernel Module for x86_64  570.153.02'.
    for line in text.splitlines():
        if line.startswith("NVRM version"):
            m = re.search(r"\b(\d+\.\d+(?:\.\d+)?)\b", line)
            return m.group(1) if m else ""
    return ""


def _version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:2])


def modeset(param=MODESET_PARAM, cmdline="/proc/cmdline", modprobe_dirs=MODPROBE_DIRS, version=None):
    """nvidia-drm.modeset -> (valor, origem); valor True/False/None.

    O parâmetro do sysfs não é legível sem root no driver 580 (e o helper root não é usado só para ler).
    Ordem, parando na primeira que responder: sysfs, linha de comando do kernel, modprobe.d, padrão do
    driver (>= 560 liga o modeset). `version` é a versão do driver (padrão: lê de /proc).
    """
    try:
        with open(param) as f:
            v = f.read().strip().upper()
        if v in ("Y", "1"):
            return True, "sysfs"
        if v in ("N", "0"):
            return False, "sysfs"
    except OSError:
        pass
    try:
        with open(cmdline) as f:
            m = re.findall(r"\bnvidia[-_]drm\.modeset=(\w+)", f.read())
        if m:
            return m[-1] in ("1", "y", "Y"), "cmdline"
    except OSError:
        pass
    # Precedência do modprobe: para o mesmo nome de arquivo vale o da pasta de maior prioridade
    # (modprobe_dirs vem em ordem de prioridade); os arquivos são lidos em ordem alfabética do nome
    # e a última opção modeset= vence.
    confs = {}
    for d in modprobe_dirs:
        for path in glob.glob(os.path.join(d, "*.conf")):
            confs.setdefault(os.path.basename(path), path)
    found = None
    for name in sorted(confs):
        try:
            with open(confs[name]) as f:
                for line in f:
                    line = line.split("#", 1)[0]
                    m = re.match(r"\s*options\s+nvidia[-_]drm\b.*\bmodeset=(\w+)", line)
                    if m:
                        found = m.group(1) in ("1", "y", "Y")
        except OSError:
            continue
    if found is not None:
        return found, "modprobe.d"
    ver = driver_version() if version is None else version
    if ver and _version_tuple(ver) >= (560,):
        return True, "padrão do driver"
    return None, "desconhecido"


def normalize_bus(bus: str) -> str:
    """'00000000:01:00.0' (nvidia-smi) e '0000:01:00.0' (sysfs) -> '0000:01:00.0'."""
    return bus.strip().lower()[-12:]


def find_pci_bus(drm_root="/sys/class/drm"):
    """pci_bus da primeira GPU NVIDIA com driver 'nvidia' (ou None)."""
    for g in hardware.detect_gpus(drm_root):
        if g["vendor"] == "nvidia" and g.get("driver") == "nvidia":
            return g["pci_bus"]
    return None


def uses_nouveau(gpus) -> bool:
    return any(g["vendor"] == "nvidia" and g.get("driver") == "nouveau" for g in gpus)


def runtime_suspended(pci_bus, pci_root=PCI_ROOT):
    """True se a dGPU está em runtime suspend; False se ativa; None se não deu para ler."""
    if not pci_bus:
        return None
    try:
        with open(f"{pci_root}/{normalize_bus(pci_bus)}/power/runtime_status") as f:
            return f.read().strip() == "suspended"
    except OSError:
        return None


def runtime_control(pci_bus, pci_root=PCI_ROOT):
    """'auto' (RTD3 permitido) ou 'on' (sempre ligada), de power/control; None se ilegível."""
    if not pci_bus:
        return None
    try:
        with open(f"{pci_root}/{normalize_bus(pci_bus)}/power/control") as f:
            return f.read().strip() or None
    except OSError:
        return None


# ---- campos e parsing do nvidia-smi ----

def select_fields(help_text: str):
    """Campos a consultar, conforme o --help-query-gpu. Campo ausente é removido, não falha.

    Help inválido (vazio ou sem 'index') não permite filtrar: devolve a lista cheia com o nome novo do throttle.
    """
    if '"index"' not in help_text:
        return BASE_FIELDS + THROTTLE_FIELDS[:1]
    fields = [f for f in BASE_FIELDS if f'"{f}"' in help_text]
    for t in THROTTLE_FIELDS:
        if f'"{t}"' in help_text:
            fields.append(t)
            break
    return fields


def run_smi(args, timeout=5):
    """Executa nvidia-smi e devolve a saída. Levanta OSError/CalledProcessError/TimeoutExpired."""
    res = subprocess.run([SMI, *args], capture_output=True, text=True, timeout=timeout, check=True)
    return res.stdout


@functools.lru_cache(maxsize=1)
def query_fields():
    """Campos suportados pelo nvidia-smi instalado (cache: o help não muda durante a execução)."""
    try:
        return tuple(select_fields(run_smi(["--help-query-gpu"], timeout=10)))
    except (OSError, subprocess.SubprocessError):
        return tuple(BASE_FIELDS + THROTTLE_FIELDS[:1])


def _num(text):
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return None


def parse_query(line, fields):
    """Linha CSV (noheader,nounits) -> dict campo->valor. N/A, [Not Supported] e vazio viram None.

    Motivos de throttle viram int (máscara). Campos de texto ficam str; os demais int/float.
    """
    parts = [p.strip() for p in line.strip().split(",")]
    out = {}
    for f, raw in zip(fields, parts):
        if raw.lower() in NA_VALUES:
            out[f] = None
        elif f in STRING_FIELDS:
            out[f] = raw
        elif f in THROTTLE_FIELDS:
            try:
                out[f] = int(raw, 16)
            except ValueError:
                out[f] = None
        else:
            out[f] = _num(raw)
    return out


def decode_reasons(mask):
    """Máscara de motivos de throttle -> lista de nomes (ordem crescente de bit). None/0 -> []."""
    if not mask:
        return []
    return [name for bit, (name, _t) in REASONS.items() if mask & bit]


def reason_texts(names):
    return [REASON_TEXT.get(n, n) for n in names]


def requested_power_limit(stats):
    """Limite de potência PEDIDO (o que vale restaurar): power.limit, ou o padrão da placa se vier N/A.

    Nunca o enforced.power.limit: ele cai sozinho com calor/bateria e restaurar para ele deixaria um limite
    reduzido permanente.
    """
    req = stats.get("power_requested")
    if req is not None:
        return req
    return (stats.get("power_limits") or {}).get("default")


def stats_from_values(v):
    """dict de parse_query -> forma de read_stats (mesmas chaves do AmdPanel quando faz sentido)."""
    mib = 1024 * 1024
    mask = next((v[t] for t in THROTTLE_FIELDS if t in v), None)
    used, total = v.get("memory.used"), v.get("memory.total")
    temp = v.get("temperature.gpu")
    return {
        "index": v.get("index"),
        "name": v.get("name") or "",
        "driver": v.get("driver_version") or "",
        "pstate": v.get("pstate") or "",
        "busy": v.get("utilization.gpu"),
        "mem_busy": v.get("utilization.memory"),
        "sclk": v.get("clocks.gr"),
        "mclk": v.get("clocks.mem"),
        "sclk_max": v.get("clocks.max.gr"),
        "mclk_max": v.get("clocks.max.mem"),
        "vram_used": int(used * mib) if used is not None else None,
        "vram_total": int(total * mib) if total is not None else None,
        "temps": {"gpu": float(temp)} if temp is not None else {},
        "power": v.get("power.draw"),
        # limite em vigor; o pedido (power.limit) é [N/A] em muitos notebooks
        "power_cap": v.get("enforced.power.limit") if v.get("enforced.power.limit") is not None else v.get("power.limit"),
        "power_requested": v.get("power.limit"),
        "base_clock": v.get("clocks.default_applications.graphics"),
        "power_limits": {"min": v.get("power.min_limit"), "default": v.get("power.default_limit"),
                         "max": v.get("power.max_limit")},
        "fan": v.get("fan.speed"),
        "reasons": decode_reasons(mask),
    }


def read_stats(index=0, pci_bus=None, runner=run_smi, drm_root="/sys/class/drm", pci_root=PCI_ROOT, check_suspended=True):
    """Leitura única da GPU. Bloqueante: chamar em thread.

    dGPU suspensa -> {"suspended": True} sem chamar o nvidia-smi. Falha -> {"error": mensagem}.
    check_suspended=False só para leitura pedida explicitamente pelo usuário (botão "Ler agora").
    """
    bus = pci_bus or find_pci_bus(drm_root)
    if check_suspended and runtime_suspended(bus, pci_root):
        return {"suspended": True}
    fields = list(query_fields())
    try:
        out = runner(["-i", str(index), f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"])
    except FileNotFoundError:
        return {"error": "nvidia-smi não encontrado."}
    except subprocess.CalledProcessError as e:
        return {"error": (e.stderr or e.stdout or f"nvidia-smi retornou {e.returncode}").strip()}
    except (OSError, subprocess.SubprocessError) as e:
        return {"error": str(e)}
    lines = [ln for ln in out.splitlines() if ln.strip()]
    if not lines:
        return {"error": "nvidia-smi não devolveu dados."}
    return stats_from_values(parse_query(lines[0], fields))


# ---- clocks suportados (para o 'modo jogo') ----

def parse_supported_clocks(text):
    """CSV de `nvidia-smi --query-supported-clocks=mem,gr --format=csv[,noheader,nounits]` -> [(mem_mhz, gr_mhz)]."""
    pairs = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)(?:\s*MHz)?\s*,\s*(\d+)(?:\s*MHz)?\s*$", line)
        if m:
            pairs.append((int(m.group(1)), int(m.group(2))))
    return pairs


def graphics_clocks_at_max_memory(pairs):
    """Clocks gráficos (MHz, decrescente) suportados no maior clock de memória: opções do combo do modo jogo."""
    if not pairs:
        return []
    top = max(m for m, _g in pairs)
    return sorted({g for m, g in pairs if m == top}, reverse=True)


def read_supported_clocks(index=0, runner=run_smi):
    """Clocks gráficos suportados no maior clock de memória (MHz, decrescente); [] se falhar. Consulta a GPU."""
    try:
        out = runner(["-i", str(index), "--query-supported-clocks=mem,gr", "--format=csv,noheader,nounits"])
    except (OSError, subprocess.SubprocessError):
        return []
    return graphics_clocks_at_max_memory(parse_supported_clocks(out))


def game_lock_range(max_gr, base_clock=None, chosen_min=None):
    """(min, max) MHz do 'modo jogo', ou None (ação desabilitada).

    Mínimo = clocks.default_applications.graphics (clock base) quando preenchido; senão o valor escolhido
    pelo usuário. Sem nenhum dos dois, ou com mínimo >= máximo, devolve None: não se inventa mínimo.
    """
    lo = base_clock if base_clock else chosen_min
    if not max_gr or not lo or lo >= max_gr:
        return None
    return int(lo), int(max_gr)


# ---- escrita (via helper root; comandos do helper chegam na fase 3) ----

def lock_clocks(min_mhz, max_mhz, index=0):
    return run_helper(["nvidia-lock-clocks", str(int(index)), str(int(min_mhz)), str(int(max_mhz))])


def reset_clocks(index=0):
    return run_helper(["nvidia-reset-clocks", str(int(index))])


def restore(index=0, watts=None):
    """-rgc e, se houver watts, -pl: uma execução do helper (um único pedido de senha)."""
    args = ["nvidia-restore", str(int(index))]
    if watts is not None:
        args.append(str(int(watts)))
    return run_helper(args)


def set_power_limit(watts, index=0):
    return run_helper(["nvidia-power-limit", str(int(index)), str(int(watts))])


# ---- apresentação (pura, usada pelo painel) ----

def format_stats(s, static=None):
    """Linhas de texto do estado da GPU. `static` = dict com session, prime, modeset (valor, origem), control."""
    static = static or {}
    if s.get("suspended"):
        lines = ["dGPU em repouso (economia de energia). Ler agora acorda a placa."]
    elif s.get("error"):
        lines = [f"Erro ao ler a GPU: {s['error']}"]
    else:
        def n(v, fmt="{}", unit=""):
            return fmt.format(v) + unit if v is not None else "?"
        gib = 1024 ** 3
        temp = s["temps"].get("gpu")
        power = n(s["power"], "{:.0f}", " W") + (f" / {s['power_cap']:.0f} W" if s["power_cap"] is not None else "")
        reasons = ", ".join(reason_texts(s["reasons"])) or "nenhum"
        lines = [
            f"{s['name']}  ·  driver {s['driver']}  ·  pstate {s['pstate'] or '?'}",
            f"clock gráfico {n(s['sclk'])} MHz (máx. {n(s['sclk_max'])}) · memória {n(s['mclk'])} MHz · uso {n(s['busy'])}%",
            f"VRAM {n(s['vram_used'] and s['vram_used'] / gib, '{:.1f}')}/{n(s['vram_total'] and s['vram_total'] / gib, '{:.1f}')} GB"
            f" · temperatura {n(temp, '{:.0f}', ' °C')} · potência {power}",
            f"motivos de throttle: {reasons}",
        ]
    extra = format_static(static)
    if extra:
        lines.append(extra)
    return lines


def format_static(static):
    """Linha com modeset, sessão, prime-select e power/control (ou '' se não houver nada)."""
    extra = []
    if "modeset" in static:
        value, source = static["modeset"]
        shown = {True: "ligado", False: "desligado", None: "não verificado"}[value]
        extra.append(f"nvidia-drm.modeset: {shown} ({source})")
    if static.get("session"):
        extra.append(f"sessão: {static['session']}")
    if static.get("prime"):
        extra.append(f"prime-select: {static['prime']}")
    if static.get("control"):
        extra.append(f"power/control: {static['control']}")
    return " · ".join(extra)


MODESET_HOWTO = ("Para ativar: crie /etc/modprobe.d/nvidia-drm.conf com a linha `options nvidia-drm modeset=1`, rode "
                 "`sudo update-initramfs -u` e reinicie. O app não edita esses arquivos.")


def kernel_checks(gpus, version, modeset_result):
    """Linhas do checklist de kernel para NVIDIA: [(nível, texto, dica)] com nível ok|warn|info. Vazio sem GPU NVIDIA."""
    nv = [g for g in gpus if g["vendor"] == "nvidia"]
    if not nv:
        return []
    rows = []
    if any(g.get("driver") == "nouveau" for g in nv):
        rows.append(("warn", "Driver proprietário NVIDIA não carregado (nouveau). Instale com `sudo ubuntu-drivers install`.", ""))
        return rows
    if not version:
        rows.append(("warn", "Driver proprietário NVIDIA não carregado (/proc/driver/nvidia/version ausente)",
                     "Instale com `sudo ubuntu-drivers install` e reinicie."))
        return rows
    rows.append(("ok", f"Driver proprietário NVIDIA carregado (versão {version})", ""))
    value, source = modeset_result
    if value is True:
        rows.append(("ok", f"nvidia-drm.modeset=1 ({source})",
                     "Necessário para Wayland e gamescope."))
    elif value is False:
        rows.append(("warn", f"nvidia-drm.modeset desligado ({source}): necessário para Wayland e gamescope. {MODESET_HOWTO}", ""))
    else:
        rows.append(("info", "nvidia-drm.modeset: não verificado (o parâmetro do sysfs só é legível como root). "
                             f"Necessário para Wayland e gamescope. {MODESET_HOWTO}", ""))
    return rows
