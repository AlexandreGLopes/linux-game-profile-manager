"""Ajustes do sistema (thermald e THP): leitura do estado sem root e chamadas ao helper. Sem Gtk.

As escritas privilegiadas ficam em helpers/gpm-helper; aqui só se lê (aceita `root` e `run` para teste).
"""
import os
import subprocess
import xml.etree.ElementTree as ET

from . import background, state, sysinfo
from .hardware import cpu_vendor, thermald_supported
from .gpu import helper

THERMALD_UNITS = ("/usr/lib/systemd/system/thermald.service", "/lib/systemd/system/thermald.service")
DROPIN = {"run": "/run/systemd/system/thermald.service.d/zz-gpm-tweak.conf",
          "etc": "/etc/systemd/system/thermald.service.d/zz-gpm-tweak.conf"}
THERMAL_CONF = {"run": "/run/gpm/thermal-conf.xml", "etc": "/etc/gpm/thermal-conf.xml"}
MASK_LINKS = {"run": "/run/systemd/system/thermald.service", "etc": "/etc/systemd/system/thermald.service"}
THP_DIR = "/sys/kernel/mm/transparent_hugepage"
TMPFILES = "/etc/tmpfiles.d/gpm-thp.conf"
RAPL_DOMAINS = {"mmio": "/sys/class/powercap/intel-rapl-mmio:0", "msr": "/sys/class/powercap/intel-rapl:0"}
ZRAM_CONF = "/etc/systemd/zram-generator.conf"
ZRAM_MARK = "# gerado pelo game-profile-manager"
BOOT_ID = "/proc/sys/kernel/random/boot_id"

THP_ENABLED = ("always", "madvise", "never")
THP_DEFRAG = ("always", "defer", "defer+madvise", "madvise", "never")

MODE_LABELS = {"padrao": "padrão do sistema", "no-adaptive": "sem --adaptive", "custom": "meio-termo",
               "stopped": "parado", "outro": "alterado fora do app"}


def _p(root, path):
    return os.path.join(root, path.lstrip("/"))


def _systemctl(run, *args):
    try:
        res = run(["systemctl", *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (res.stdout or "").strip()


def _is_devnull(path):
    try:
        return os.readlink(path) == "/dev/null"
    except OSError:
        return False


def _custom_temp(root):
    for key in ("etc", "run"):
        path = _p(root, THERMAL_CONF[key])
        if os.path.exists(path):
            try:
                node = ET.parse(path).getroot().find(".//Temperature")
                return int(node.text.strip()) // 1000
            except (OSError, ET.ParseError, AttributeError, ValueError):
                return None
    return None


def custom_conf_outdated(root="/"):
    """True se o thermal-conf.xml do meio-termo foi gerado por versão antiga (Preference PERFORMANCE, que não agia)."""
    for key in ("etc", "run"):
        path = _p(root, THERMAL_CONF[key])
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    return "<Preference>PERFORMANCE</Preference>" in fh.read()
            except OSError:
                return False
    return False


def thermald_status(run=subprocess.run, root="/"):
    installed = any(os.path.exists(_p(root, u)) for u in THERMALD_UNITS)
    out = {"installed": installed, "active": False, "enabled": "", "execstart": "", "adaptive": False,
           "mode": "padrao", "persist": None, "custom_temp_c": _custom_temp(root), "conf_outdated": False,
           "supported": thermald_supported(cpu_vendor(_p(root, "/proc/cpuinfo"))),
           "leftover": any(os.path.exists(_p(root, d[k])) for d in (DROPIN, THERMAL_CONF) for k in d)
           or any(_is_devnull(_p(root, MASK_LINKS[k])) for k in MASK_LINKS)}
    if not installed:
        return out
    out["active"] = _systemctl(run, "is-active", "thermald") == "active"
    out["enabled"] = _systemctl(run, "is-enabled", "thermald")
    out["execstart"] = _systemctl(run, "show", "thermald", "-p", "ExecStart", "--value")
    out["adaptive"] = "--adaptive" in out["execstart"]
    dropins = {k: os.path.exists(_p(root, DROPIN[k])) for k in DROPIN}
    masks = {k: _is_devnull(_p(root, MASK_LINKS[k])) for k in MASK_LINKS}
    has_dropin = any(dropins.values())
    if out["enabled"].startswith("masked"):
        out["mode"] = "stopped"
    elif has_dropin:
        out["mode"] = "custom" if "--config-file" in out["execstart"] else "no-adaptive"
    elif out["execstart"] and not out["adaptive"]:
        out["mode"] = "outro"
    for key in ("etc", "run"):
        if dropins[key] or masks[key]:
            out["persist"] = key
            break
    out["conf_outdated"] = custom_conf_outdated(root) if out["mode"] == "custom" else False
    return out


def _read_int(path):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read().strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def _rapl_domain(base):
    """{'pl1_uw', 'max_uw'} do constraint long_term (sem root) ou None se o domínio não existe."""
    for n in range(4):
        try:
            with open(f"{base}/constraint_{n}_name", encoding="utf-8") as fh:
                if fh.read().strip() != "long_term":
                    continue
        except OSError:
            continue
        pl1 = _read_int(f"{base}/constraint_{n}_power_limit_uw")
        if pl1 is None:
            return None
        mx = _read_int(f"{base}/constraint_{n}_max_power_uw")
        return {"pl1_uw": pl1, "max_uw": mx or None}
    return None


def read_boot_id(root="/"):
    try:
        with open(_p(root, BOOT_ID), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def nvidia_previous_current(state_dict, root="/"):
    """nvidia_previous só se gravado neste boot (o limite e o travamento de clock da NVIDIA voltam ao padrão a cada
    boot). Registro sem boot_id (anterior a esta regra) conta como de outro boot."""
    prev = (state_dict or {}).get("nvidia_previous")
    boot = read_boot_id(root)
    if not prev or not boot or prev.get("boot_id") != boot:
        return None
    return prev


def rapl_status(root="/", state_dict=None):
    """PL1 (RAPL Intel) por domínio, o efetivo (menor), o máximo e se está abaixo dele. Leitura sem root."""
    domains = {}
    for key, path in RAPL_DOMAINS.items():
        d = _rapl_domain(_p(root, path))
        if d:
            domains[key] = d
    out = {"available": bool(domains), "domains": domains, "effective_w": None, "max_w": None,
           "below_max": False, "raised": False}
    if not domains:
        return out
    out["effective_w"] = min(d["pl1_uw"] for d in domains.values()) / 1e6
    maxs = [d["max_uw"] for d in domains.values() if d["max_uw"]]
    if maxs:
        out["max_w"] = min(maxs) / 1e6
        out["below_max"] = out["effective_w"] < 0.95 * out["max_w"]
    orig = rapl_original(state_dict if state_dict is not None else state.load(), read_boot_id(root))
    if orig:
        out["raised"] = any(o is not None and key in domains and domains[key]["pl1_uw"] > o
                            for key, o in zip(("mmio", "msr"), orig))
    return out


def tweaks_status(run=subprocess.run, root="/", state_dict=None, home=None):
    """`home` padrão: o home real com root='/', senão o próprio `root` (testes não tocam o home real)."""
    state_dict = state_dict if state_dict is not None else state.load()
    if home is None:
        home = None if root == "/" else root
    thp = sysinfo.thp_info(_p(root, THP_DIR))
    thp["persist"] = os.path.exists(_p(root, TMPFILES))
    orig = thp_original(state_dict)
    thp["original"] = list(orig) if orig else None
    bg = background.background_status(home, run, root)
    bg["gs"]["download_updates_original"] = background.gs_original(state_dict)
    bg["steam_silent"]["applied"] = bool((state_dict.get("background") or {}).get("steam_silent"))
    return {"thermald": thermald_status(run, root), "thp": thp, "rapl": rapl_status(root, state_dict),
            "background": bg, "zram": {"managed": zram_managed(root)}}


def active_summary(status):
    """Lista de textos dos ajustes ativos (vazia se tudo no padrão). Usada na aba e no resumo do diagnóstico."""
    if not status:
        return []
    items = []
    th = status.get("thermald") or {}
    when = {"run": "até reiniciar", "etc": "permanente"}.get(th.get("persist"))
    names = {"no-adaptive": "thermald sem --adaptive", "stopped": "thermald parado",
             "custom": f"thermald limitado a {th.get('custom_temp_c') or '?'} °C"}
    if th.get("supported") is False:
        if th.get("leftover"):
            items.append("thermald: ajuste antigo do app sem efeito (CPU AMD; use Restaurar)")
    elif th.get("mode") in names:
        items.append(names[th["mode"]] + (f" ({when})" if when else ""))
    elif th.get("mode") == "outro":
        items.append("thermald alterado fora do app (sem --adaptive)")
    thp = status.get("thp") or {}
    thp_now = f"THP enabled={thp.get('enabled')} defrag={thp.get('defrag')}"
    if thp.get("persist"):
        items.append(thp_now + " (permanente)")
    elif thp.get("original") and [thp.get("enabled"), thp.get("defrag")] != list(thp["original"]):
        items.append(thp_now + " (até reiniciar)")
    rapl = status.get("rapl") or {}
    if rapl.get("raised"):
        items.append(f"PL1 da CPU no máximo ({rapl['effective_w']:.0f} W, até reiniciar)")
    bg = status.get("background") or {}
    gs = bg.get("gs") or {}
    if gs.get("download_updates") is False and gs.get("download_updates_original") is True:
        items.append("gnome-software sem baixar atualizações")
    if gs.get("autostart_hidden"):
        items.append("gnome-software fora da sessão")
    if gs.get("search_disabled"):
        items.append("gnome-software fora da busca")
    if (bg.get("steam_silent") or {}).get("desktop"):
        items.append("Steam abre na bandeja")
    if bg.get("gm_quit_gs"):
        items.append("gamemode fecha o gnome-software")
    return items


# ---------------------------------------------------------------- THP original (estado do app)
def remember_thp_original(state_dict, thp):
    """Guarda os valores atuais do THP só se ainda não houver original salvo. Devolve o mesmo dict."""
    tw = state_dict.setdefault("tweaks", {})
    if "thp_original" not in tw and thp.get("enabled") and thp.get("defrag"):
        tw["thp_original"] = {"enabled": thp["enabled"], "defrag": thp["defrag"]}
    return state_dict


def thp_original(state_dict):
    """(enabled, defrag) salvos ou None."""
    orig = (state_dict.get("tweaks") or {}).get("thp_original") or {}
    if orig.get("enabled") in THP_ENABLED and orig.get("defrag") in THP_DEFRAG:
        return orig["enabled"], orig["defrag"]
    return None


def forget_thp_original(state_dict):
    (state_dict.get("tweaks") or {}).pop("thp_original", None)
    return state_dict


# ---------------------------------------------------------------- PL1 original (estado do app, vale só no mesmo boot)
def remember_rapl_original(state_dict, status, boot_id):
    """Guarda o PL1 atual dos domínios que o helper vai subir (atual < máximo). Não sobrescreve o original do mesmo boot."""
    tw = state_dict.setdefault("tweaks", {})
    if (tw.get("rapl_original") or {}).get("boot_id") == boot_id:
        return state_dict
    doms = status.get("domains") or {}

    def below(key):
        d = doms.get(key) or {}
        return d["pl1_uw"] if d.get("max_uw") and d["pl1_uw"] < d["max_uw"] else None
    tw["rapl_original"] = {"boot_id": boot_id, "mmio_uw": below("mmio"), "msr_uw": below("msr")}
    return state_dict


def rapl_original(state_dict, boot_id):
    """(mmio_uw|None, msr_uw|None) do original deste boot, ou None."""
    orig = (state_dict.get("tweaks") or {}).get("rapl_original") or {}
    if not boot_id or orig.get("boot_id") != boot_id:
        return None
    vals = tuple(orig.get(k) if isinstance(orig.get(k), int) and not isinstance(orig.get(k), bool) else None
                 for k in ("mmio_uw", "msr_uw"))
    return vals if any(v is not None for v in vals) else None


def forget_rapl_original(state_dict):
    (state_dict.get("tweaks") or {}).pop("rapl_original", None)
    return state_dict


# ---------------------------------------------------------------- chamadas ao helper (bloqueantes: usar em thread)
def thermald_mode(mode, persist, temp_c=None):
    args = ["thermald-mode", mode, persist]
    if temp_c is not None:
        args.append(str(int(temp_c)))
    return helper.run_helper(args)


def thermald_restore():
    return helper.run_helper(["thermald-restore"])


def thp_set(enabled, defrag, persist):
    return helper.run_helper(["thp-set", enabled or "-", defrag or "-", persist])


def thp_restore(enabled, defrag):
    return helper.run_helper(["thp-restore", enabled, defrag])


def rapl_pl1_max():
    return helper.run_helper(["rapl-pl1-max"])


def _uw(value):
    return "-" if value is None else str(int(value))


def rapl_pl1_restore(mmio_uw, msr_uw):
    return helper.run_helper(["rapl-pl1-restore", _uw(mmio_uw), _uw(msr_uw)])


def restore_all(enabled, defrag, rapl=None):
    args = ["tweaks-restore-all", enabled, defrag]
    if rapl is not None:
        args += [_uw(rapl[0]), _uw(rapl[1])]
    return helper.run_helper(args)


def zram_enable():
    return helper.run_helper(["zram-enable"])


def zram_disable():
    return helper.run_helper(["zram-disable"])


def zram_managed(root="/"):
    """True se o zram-generator.conf existe e foi criado pelo app (leitura sem root)."""
    try:
        with open(_p(root, ZRAM_CONF)) as fh:
            return fh.readline().rstrip("\n") == ZRAM_MARK
    except OSError:
        return False
