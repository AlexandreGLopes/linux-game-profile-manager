"""Caminhos de configuração e dados do app."""
from pathlib import Path

APP_ID = "game-profile-manager"


def config_dir() -> Path:
    path = Path.home() / ".config" / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def profiles_dir() -> Path:
    path = config_dir() / "profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path


def state_file() -> Path:
    return config_dir() / "machine_state.json"


def data_dir() -> Path:
    path = Path.home() / ".local" / "share" / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def sessions_dir() -> Path:
    path = data_dir() / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def mangologs_dir() -> Path:
    return data_dir() / "mangologs"
