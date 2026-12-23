"""Janela principal: Notebook com as abas e barra de status."""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from .tabs.machine_tab import MachineTabMixin
from .tabs.monitors_tab import MonitorsTab
from .tabs.diagnostics_tab import DiagnosticsTab
from .tabs.steam_tab import SteamTab
from .tabs.tools_tab import ToolsTab
from .tabs.tweaks_tab import TweaksTab
from .tools import deps
from .ui.widgets import install_css, install_no_scroll_inputs

POWER_PROFILES = ["balanced", "power-saver", "performance"]


class App(MachineTabMixin, Gtk.Window):
    def __init__(self):
        super().__init__(title="Game Profile Manager")
        self.set_default_size(840, 760)
        install_css()
        install_no_scroll_inputs()

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        main_box.set_border_width(12)
        self.add(main_box)

        self.infobar_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        main_box.pack_start(self.infobar_slot, False, False, 0)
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
            on_vendor=self._on_vendor,
        )
        self.notebook.append_page(self.steam.widget, Gtk.Label(label="Steam"))
        self.notebook.append_page(machine_tab, Gtk.Label(label="Máquina"))
        self.tweaks = TweaksTab(set_status=self.status_label.set_text)
        self.notebook.append_page(self.tweaks.widget, Gtk.Label(label="Ajustes"))
        self.monitors = MonitorsTab(set_status=self.status_label.set_text)
        self.notebook.append_page(self.monitors.widget, Gtk.Label(label="Monitores"))
        self.monitors.listeners.append(lambda _m: self.kernel_panel.refresh())
        self.diag = DiagnosticsTab(
            set_status=self.status_label.set_text,
            context=lambda: {"get_monitors": lambda: self.monitors.monitors,
                             "get_profile": (lambda prof=self.steam.collect(): prof),
                             "vendor": self.steam.vendor,
                             "mangohud_dir": None})
        self.notebook.append_page(self.diag.widget, Gtk.Label(label="Diagnóstico"))
        self.monitors.listeners.append(self.diag.on_monitors_changed)
        self.tools = ToolsTab(set_status=self.status_label.set_text, get_vendor=lambda: self.steam.vendor)
        self.tools_page = self.notebook.append_page(self.tools.widget, Gtk.Label(label="Ferramentas"))
        self._maybe_show_tools_bar()

    def _on_vendor(self, vendor):
        """Fabricante ativo mudou: painel da aba Máquina e lista de ferramentas passam a mostrar só o dele."""
        self.update_machine_vendor(vendor)
        if hasattr(self, "tools"):
            self.tools.refresh()

    def _maybe_show_tools_bar(self):
        faltam = deps.missing({deps.REQUIRED, deps.RECOMMENDED}, vendor=self.steam.vendor)
        if not faltam:
            return
        bar = Gtk.InfoBar()
        bar.set_message_type(Gtk.MessageType.WARNING)
        bar.get_content_area().add(Gtk.Label(
            label=f"Faltam {len(faltam)} ferramentas recomendadas: " + ", ".join(t.label for t in faltam[:4])
                  + ("…" if len(faltam) > 4 else "")))
        bar.add_button("Ver ferramentas", 1)
        bar.set_show_close_button(True)

        def on_response(b, resp):
            if resp == 1:
                self.notebook.set_current_page(self.tools_page)
            b.destroy()
        bar.connect("response", on_response)
        self.infobar_slot.pack_start(bar, False, False, 0)
        bar.show_all()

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
