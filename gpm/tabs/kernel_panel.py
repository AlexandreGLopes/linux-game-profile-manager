"""Checklist 'Kernel / sistema para jogos': leitura + ações pontuais."""
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from .. import hardware, sysinfo, tweaks
from ..diag.collectors.system import parse_meminfo
from ..display import layout as L
from ..gpu import amd, helper, nvidia
from ..tools import deps
from ..ui.widgets import hbox, vbox

OK, WARN, INFO = "✅", "⚠️", "ℹ️"
NO_HELPER_TIP = "Rode o install.sh (helper root não instalado)."
RAM_COMFORT_GB = 16
ZRAM_TIP = ("zram cria um swap comprimido dentro da própria RAM (zstd, cerca de 3:1), sem usar o disco. Manualmente: "
            "sudo apt install systemd-zram-generator; crie /etc/systemd/zram-generator.conf com [zram0] "
            "zram-size = min(ram / 2, 8192) e compression-algorithm = zstd; depois sudo systemctl daemon-reload e "
            "sudo systemctl start systemd-zram-setup@zram0.service.")


def mem_total_gb(path="/proc/meminfo"):
    """RAM total em GB (0 se não conseguir ler)."""
    kb = parse_meminfo(sysinfo.read(path)).get("MemTotal", 0)
    return kb / 1024 / 1024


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

    def _helper_btn(self, label, cb):
        b = self._btn(label, cb)
        if not helper.helper_available():
            b.set_sensitive(False)
            b.set_tooltip_text(NO_HELPER_TIP)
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
            btn = None
            if swap["zram"] and tweaks.zram_managed():
                btn = self._helper_btn("Desativar zram", self.on_zram_disable)
            self._row(INFO, f"swappiness={sw} · swap ativo ({'zram' if swap['zram'] else ', '.join(swap['devices'])})",
                      button=btn)
        else:
            ram = mem_total_gb()
            if deps.status(deps.CATALOG_BY_ID["zram"]):
                btn = self._helper_btn("Ativar zram", self.on_zram_enable)
            else:
                btn = self._helper_btn("Instalar zram", self.on_zram_install)
            if ram < RAM_COMFORT_GB:
                self._row(WARN, f"swappiness={sw} · nenhum swap/zram ativo: com pouca RAM livre o kernel não tem onde paginar (travadas e OOM)",
                          ZRAM_TIP, btn)
            else:
                self._row(INFO, f"swappiness={sw} · sem swap/zram: com {ram:.0f} GB de RAM não é urgente, mas o zram "
                                "serve de reserva para picos de memória", ZRAM_TIP, btn)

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

    def _zram_call(self, fn, ok_msg):
        def work():
            ok, msg = fn()
            GLib.idle_add(self._helper_done, ok, msg, ok_msg)
        threading.Thread(target=work, daemon=True).start()

    def on_zram_enable(self, *_):
        self._zram_call(tweaks.zram_enable, "zram ativado (zstd, até 8 GB, prioridade 100). Persiste após reiniciar.")

    def on_zram_disable(self, *_):
        self._zram_call(tweaks.zram_disable, "zram desativado e configuração removida.")

    def on_zram_install(self, *_):
        tool = deps.CATALOG_BY_ID["zram"]
        cmd = deps.apt_command([tool])
        lines = [f"$ {' '.join(cmd)}"]
        self.set_status("Instalando systemd-zram-generator…")
        self.set_output(lines[0])

        def on_line(line):
            lines.append(line)
            GLib.idle_add(self.set_output, "\n".join(lines[-200:]))

        def work():
            rc = deps.run_streaming(cmd, on_line)
            if rc != 0:
                GLib.idle_add(self._helper_done, False, f"apt terminou com código {rc}", "")
                return
            ok, msg = tweaks.zram_enable()
            GLib.idle_add(self._helper_done, ok, msg, "zram instalado e ativado (zstd, até 8 GB). Persiste após reiniciar.")
        threading.Thread(target=work, daemon=True).start()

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
