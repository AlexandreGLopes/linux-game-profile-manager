"""Leitura/escrita do machine_state.json (estado da máquina e preferências de UI)."""
import json

from . import paths


def load() -> dict:
    path = paths.state_file()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save(data: dict) -> None:
    paths.state_file().write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def get(key, default=None):
    return load().get(key, default)


def set_key(key, value) -> None:
    data = load()
    data[key] = value
    save(data)
