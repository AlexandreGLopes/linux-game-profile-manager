"""Ajustes do sistema (thermald e THP): leitura do estado sem root e chamadas ao helper. Sem Gtk.

As escritas privilegiadas ficam em helpers/gpm-helper; aqui só se lê (aceita `root` e `run` para teste).
"""
import os
import subprocess
import xml.etree.ElementTree as ET

from . import sysinfo
from .gpu import helper

THERMALD_UNITS = ("/usr/lib/systemd/system/thermald.service", "/lib/systemd/system/thermald.service")
DROPIN = {"run": "/run/systemd/system/thermald.service.d/zz-gpm-tweak.conf",
          "etc": "/etc/systemd/system/thermald.service.d/zz-gpm-tweak.conf"}
THERMAL_CONF = {"run": "/run/gpm/thermal-conf.xml", "etc": "/etc/gpm/thermal-conf.xml"}
MASK_LINKS = {"run": "/run/systemd/system/thermald.service", "etc": "/etc/systemd/system/thermald.service"}
THP_DIR = "/sys/kernel/mm/transparent_hugepage"
TMPFILES = "/etc/tmpfiles.d/gpm-thp.conf"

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


def thermald_status(run=subprocess.run, root="/"):
    installed = any(os.path.exists(_p(root, u)) for u in THERMALD_UNITS)
    out = {"installed": installed, "active": False, "enabled": "", "execstart": "", "adaptive": False,
           "mode": "padrao", "persist": None, "custom_temp_c": _custom_temp(root)}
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
    return out


def tweaks_status(run=subprocess.run, root="/"):
    thp = sysinfo.thp_info(_p(root, THP_DIR))
    thp["persist"] = os.path.exists(_p(root, TMPFILES))
    return {"thermald": thermald_status(run, root), "thp": thp}


def active_summary(status):
    """Lista de textos dos ajustes ativos (vazia se tudo no padrão). Usada na aba e no resumo do diagnóstico."""
    if not status:
        return []
    items = []
    th = status.get("thermald") or {}
    when = {"run": "até reiniciar", "etc": "permanente"}.get(th.get("persist"))
    names = {"no-adaptive": "thermald sem --adaptive", "stopped": "thermald parado",
             "custom": f"thermald limitado a {th.get('custom_temp_c') or '?'} °C"}
    if th.get("mode") in names:
        items.append(names[th["mode"]] + (f" ({when})" if when else ""))
    elif th.get("mode") == "outro":
        items.append("thermald alterado fora do app (sem --adaptive)")
    thp = status.get("thp") or {}
    if thp.get("persist"):
        items.append(f"THP enabled={thp.get('enabled')} defrag={thp.get('defrag')} (permanente)")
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


def restore_all(enabled, defrag):
    return helper.run_helper(["tweaks-restore-all", enabled, defrag])
