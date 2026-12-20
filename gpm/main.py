"""Janela principal: Notebook com as abas e barra de status."""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from .tabs.machine_tab import MachineTabMixin
from .tabs.monitors_tab import MonitorsTab
from .tabs.steam_tab import SteamTab

POWER_PROFILES = ["balanced", "power-saver", "performance"]


class App(MachineTabMixin, Gtk.Window):
    def __init__(self):
        super().__init__(title="Game Profile Manager")
        self.set_default_size(840, 760)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        main_box.set_border_width(12)
        self.add(main_box)

        self.notebook = Gtk.Notebook()
        main_box.pack_start(self.notebook, True, True, 0)

        self.status_label = Gtk.Label(label="")
        self.status_label.set_xalign(0)
        self.status_label.set_line_wrap(True)
        self.status_label.set_selectable(True)
        main_box.pack_start(self.status_label, False, False, 0)

        # A aba Máquina precisa existir antes da Steam (default_power_profile_combo).
        machine_tab = self.build_machine_tab()
        self.steam = SteamTab(
            set_status=self.status_label.set_text,
            extra_collect=self._collect_machine_fields,
            extra_apply=self._apply_machine_fields,
            on_vendor=self.update_machine_vendor,
        )
        self.notebook.append_page(self.steam.widget, Gtk.Label(label="Steam"))
        self.notebook.append_page(machine_tab, Gtk.Label(label="Máquina"))
        self.monitors = MonitorsTab(set_status=self.status_label.set_text)
        self.notebook.append_page(self.monitors.widget, Gtk.Label(label="Monitores"))
        self.monitors.listeners.append(lambda _m: self.kernel_panel.refresh())

    # campos de perfil que vivem na aba Máquina (compatibilidade com a v1.8)
    def _collect_machine_fields(self):
        combo = getattr(self, "default_power_profile_combo", None)
        return {"default_power_profile": combo.get_active_text() or "balanced"} if combo else {}

    def _apply_machine_fields(self, data):
        combo = getattr(self, "default_power_profile_combo", None)
        if combo is None:
            return
        value = data.get("default_power_profile", "balanced")
        combo.set_active(POWER_PROFILES.index(value) if value in POWER_PROFILES else 0)


def main():
    win = App()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
