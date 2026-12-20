"""Escolhe o backend de display."""
import os

from gi.repository import Gio, GLib

from .base import DisplayError


def detect_backend():
    """Retorna (backend, None) ou (None, mensagem de por que não há suporte)."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        has_mutter = bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
            GLib.Variant("(s)", ("org.gnome.Mutter.DisplayConfig",)),
            None, Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    except Exception:
        has_mutter = False
    if has_mutter:
        from .mutter import MutterBackend
        try:
            return MutterBackend(), None
        except DisplayError as exc:
            return None, str(exc)
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session == "x11":
        from .xrandr import XrandrBackend
        return XrandrBackend(), None
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "desconhecido")
    return None, (f"Compositor não suportado ainda: {desktop}. "
                  "Dica: no KDE use `kscreen-doctor`; em wlroots use `wlr-randr`.")
