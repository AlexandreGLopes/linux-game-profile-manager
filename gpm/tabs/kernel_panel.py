"""Checklist 'Kernel / sistema para jogos': leitura + ações pontuais."""
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from .. import hardware, sysinfo
from ..display import layout as L
from ..gpu import amd, nvidia
from ..ui.widgets import hbox, vbox

OK, WARN, INFO = "✅", "⚠️", "ℹ️"


class KernelPanel:
    def __init__(self, set_status, set_output, get_monitors):
        self.set_status = set_status
        self.set_output = set_output
        self.get_monitors = get_monitors   # callable -> list[Monitor] (vem da aba Monitores)
        self.rebar = None                  # None = desconhecido / calculando
        self.widget = vbox(6)
        self.widget.set_border_width(8)
        self.rows_box = vbox(4)
        self.widget.pack_start(self.rows_box, False, False, 0)
        refresh = Gtk.Button(label="Reverificar")
        refresh.connect("clicked", lambda *_: self.refresh(rebar=True))
        refresh.set_halign(Gtk.Align.START)
        self.widget.pack_start(refresh, False, False, 0)
        self.refresh(rebar=True)

    def _row(self, icon, text, tip="", button=None):
        row = hbox(8)
        row.pack_start(Gtk.Label(label=icon), False, False, 0)
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.set_line_wrap(True)
        lbl.set_selectable(True)
        if tip:
            lbl.set_tooltip_text(tip)
        row.pack_start(lbl, True, True, 0)
        if button:
            row.pack_end(button, False, False, 0)
        self.rows_box.pack_start(row, False, False, 0)
        return row

    def _btn(self, label, cb):
        b = Gtk.Button(label=label)
        b.connect("clicked", cb)
        return b

    def refresh(self, rebar=False):
        for c in self.rows_box.get_children():
            self.rows_box.remove(c)

        # ntsync
        if sysinfo.ntsync_present():
            self._row(OK, "ntsync: /dev/ntsync presente")
        else:
            box = hbox(6)
            box.pack_start(self._btn("Carregar ntsync", self.on_load_ntsync), False, False, 0)
            self.boot_check = Gtk.CheckButton(label="carregar no boot")
            self.boot_check.connect("toggled", self.on_boot_toggled)
            box.pack_start(self.boot_check, False, False, 0)
            self._row(WARN, "ntsync: /dev/ntsync não existe (o módulo não está carregado)",
                      "Proton/Wine usam ntsync para sincronização mais rápida de threads.", box)

        # monitor principal na maior taxa
        mons = [m for m in (self.get_monitors() or []) if m.enabled and m.primary and m.current_mode]
        if mons:
            m = mons[0]
            best = L.max_refresh_mode(m)
            if L.is_below_max(m):
                self._row(WARN, f"Monitor principal {m.connector} em {m.current_mode.refresh:.0f} Hz "
                                f"(suporta {best.refresh:.0f} Hz): aba Monitores → Usar {best.refresh:.0f} Hz")
            else:
                self._row(OK, f"Monitor principal {m.connector} na taxa máxima ({m.current_mode.refresh:.0f} Hz)")

        # VRR
        if sysinfo.vrr_enabled():
            self._row(OK, "VRR: flag variable-refresh-rate ativa no Mutter (exige monitor/cabo compatível e logout após ativar)")
        else:
            self._row(WARN, "VRR desligado (GNOME 46: precisa da flag experimental variable-refresh-rate e de logout depois)",
                      "Habilita Adaptive-Sync/FreeSync no Mutter; reduz tearing e stutter com FPS variável.",
                      self._btn("Ativar flag VRR", self.on_enable_vrr))

        # NVIDIA: driver proprietário, versão e nvidia-drm.modeset
        icons = {"ok": OK, "warn": WARN, "info": INFO}
        driver_version = nvidia.driver_version()
        for level, text, tip in nvidia.kernel_checks(hardware.detect_gpus(), driver_version,
                                                      nvidia.modeset(version=driver_version)):
            self._row(icons[level], text, tip)

        cpu = sysinfo.cpu_info()
        gov = cpu["governor"] or "?"
        self._row(OK if gov == "performance" else INFO, f"CPU governor: {gov} · EPP: {cpu['epp'] or 'n/d'}")
        pp = sysinfo.power_profile()
        self._row(OK if pp == "performance" else INFO, f"powerprofilesctl: {pp or 'n/d'}")
        thp = sysinfo.thp_info()
        self._row(INFO, f"THP: enabled={thp['enabled']} · defrag={thp['defrag']}")
        sw = sysinfo.swappiness()
        swap = sysinfo.swap_info()
        if swap["active"]:
            self._row(INFO, f"swappiness={sw} · swap ativo ({'zram' if swap['zram'] else ', '.join(swap['devices'])})")
        else:
            self._row(WARN, f"swappiness={sw} · nenhum swap/zram ativo: com pouca RAM livre o kernel não tem onde paginar (travadas e OOM)")

        if rebar:
            self._row(INFO, "Resizable BAR: verificando (vulkaninfo)…")
            threading.Thread(target=self._detect_rebar, daemon=True).start()
        elif self.rebar is True:
            self._row(OK, "Resizable BAR: ligado")
        elif self.rebar is False:
            self._row(WARN, "Resizable BAR: desligado (heap host-visible pequeno). Ative 'Resizable BAR/Above 4G Decoding' na BIOS")
        self.rows_box.show_all()

    def _detect_rebar(self):
        try:
            out = subprocess.run(["vulkaninfo"], capture_output=True, text=True, timeout=20).stdout
            result = sysinfo.parse_rebar(out)
        except (OSError, subprocess.SubprocessError):
            result = None
        GLib.idle_add(self._rebar_done, result)

    def _rebar_done(self, result):
        self.rebar = result
        self.refresh(rebar=False)
        return False

    # ---- ações
    def _helper(self, args, ok_msg):
        def work():
            ok, msg = amd.run_helper(args)
            GLib.idle_add(self._helper_done, ok, msg, ok_msg)
        threading.Thread(target=work, daemon=True).start()

    def _helper_done(self, ok, msg, ok_msg):
        self.set_status(ok_msg if ok else f"Erro: {msg}")
        self.set_output(ok_msg if ok else f"Erro: {msg}")
        self.refresh()
        return False

    def on_load_ntsync(self, *_):
        self._helper(["modprobe-ntsync"], "Módulo ntsync carregado.")

    def on_boot_toggled(self, check):
        on = check.get_active()
        self._helper(["ntsync-boot", "on" if on else "off"],
                     "ntsync será carregado no boot." if on else "ntsync removido do carregamento no boot.")

    def on_enable_vrr(self, *_):
        ok = sysinfo.enable_vrr_flag()
        msg = ("Flag variable-refresh-rate adicionada. Faça logout/login para valer e depois habilite VRR "
               "em Configurações → Telas.") if ok else "Não consegui alterar o gsettings."
        self.set_status(msg)
        self.set_output(msg)
        self.refresh()
