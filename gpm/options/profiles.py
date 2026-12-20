"""Salvar/carregar/migrar perfis (JSON). Sem Gtk."""
import json
import re
from pathlib import Path

from .registry import known_keys

SCHEMA_VERSION = 2
_MONITOR_KEYS = ("primary_monitor", "secondary_monitor", "monitor_position")


def migrate_v1_to_v2(data: dict) -> dict:
    """Migra um perfil sem schema_version (v1.x) para o schema 2. Pura: não altera o original."""
    out = dict(data)
    if out.get("schema_version", 1) >= 2:
        return out

    # mesa_vk_immediate (flag) -> mesa_vk_present_mode (choice)
    immediate = out.pop("mesa_vk_immediate", False)
    if "mesa_vk_present_mode" not in out:
        out["mesa_vk_present_mode"] = "immediate" if immediate else ""

    # campo legado vkd3d_present_mode (string) -> 3 flags (como a v1.8 fazia ao carregar)
    legacy = out.pop("vkd3d_present_mode", "")
    for name, flag_key in (("IMMEDIATE", "vkd3d_present_immediate"),
                           ("MAILBOX", "vkd3d_present_mailbox"),
                           ("FIFO", "vkd3d_present_fifo")):
        out.setdefault(flag_key, legacy == name)

    for key in _MONITOR_KEYS:
        out.pop(key, None)

    out["schema_version"] = SCHEMA_VERSION
    return out


def split_extra(data: dict):
    """Separa (chaves conhecidas, chaves desconhecidas a preservar ao salvar)."""
    known = known_keys()
    known_part = {k: v for k, v in data.items() if k in known}
    extra = {k: v for k, v in data.items() if k not in known}
    return known_part, extra


def load_file(path: Path) -> dict:
    return migrate_v1_to_v2(json.loads(Path(path).read_text(encoding="utf-8")))


def save_file(path: Path, data: dict, extra: dict = None) -> None:
    merged = dict(extra or {})
    merged.update(data)
    merged["schema_version"] = SCHEMA_VERSION
    Path(path).write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")


def slugify(text: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", text.strip().lower())
    return text.strip("-") or "profile"
