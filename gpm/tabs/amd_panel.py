"""Painel AMD da aba Máquina: telemetria ao vivo + ações (via helper root)."""
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from .. import state
from ..gpu import amd
from ..ui.widgets import hbox, info_label, vbox

GIB = 1024 ** 3


class AmdPanel:
    def __init__(self, set_status, set_output):
        self.set_status = set_status
        self.set_output = set_output
        self.card = amd.find_card()
        self.stats = None
        self.widget = vbox(8)
        self.widget.set_border_width(8)

        if self.card is None:
            self.widget.pack_start(info_label("Nenhuma GPU AMD detectada."), False, False, 0)
            return

        self.live = Gtk.Label(xalign=0)
        self.live.set_selectable(True)
        self.live.set_line_wrap(True)
        self.widget.pack_start(self.live, False, False, 0)

        grid = Gtk.Grid(column_spacing=10, row_spacing=6)
        self.level_combo = Gtk.ComboBoxText()
        for lid, label in amd.LEVELS:
            self.level_combo.append(lid, label)
        self.level_combo.set_active(0)
        self.level_combo.set_tooltip_text(
            "power_dpm_force_performance_level. auto = padrão; high = clocks no máximo; "
            "profile_peak = clocks de pico estáveis (bom para benchmark); manual = permite escolher o perfil de energia.")
        self.profile_combo = Gtk.ComboBoxText()
        self.profile_combo.set_tooltip_text(
            "pp_power_profile_mode. Em alguns kernels o perfil só 'pega' com o nível em manual.")
        grid.attach(Gtk.Label(label="Nível de performance:", xalign=0), 0, 0, 1, 1)
        grid.attach(self.level_combo, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label="Perfil de energia da GPU:", xalign=0), 0, 1, 1, 1)
        grid.attach(self.profile_combo, 1, 1, 1, 1)
        self.widget.pack_start(grid, False, False, 0)

        row = hbox(8)
        self.buttons = []
        for label, cb, tip in [
            ("Aplicar nível", self.on_apply_level, "Escreve o nível escolhido (pede senha)."),
            ("Aplicar perfil", self.on_apply_profile, "Escreve o perfil de energia escolhido (pede senha)."),
            ("AMD modo jogo", self.on_game_mode, "high + 3D_FULL_SCREEN com um único pedido de senha."),
            ("Restaurar AMD", self.on_restore, "Volta ao nível e perfil salvos antes da alteração."),
        ]:
            b = Gtk.Button(label=label)
            b.set_tooltip_text(tip)
            b.connect("clicked", cb)
            row.pack_start(b, False, False, 0)
            self.buttons.append(b)
        self.widget.pack_start(row, False, False, 0)

        if not amd.helper_available():
            for b in self.buttons:
                b.set_sensitive(False)
                b.set_tooltip_text("Rode o install.sh (helper root não instalado).")

        self._profiles_filled = False
        self._shown = (None, None)   # (nível, perfil) que a placa tinha na última vez que os combos foram sincronizados
        self._force_sync = True
        self.refresh()
        GLib.timeout_add(1000, self._tick)

    # ------------------------------------------------------------ telemetria
    def _tick(self):
        if self.widget.get_mapped():  # só enquanto a aba/seção estiver visível
            self.refresh()
        return True

    def _sync_controls(self, s):
        """Os combos mostram o valor atual da placa, não o último escolhido.

        Sincroniza na primeira leitura, depois de cada ação e quando o valor muda por fora. Numa leitura
        periódica sem mudança não mexe, para não desfazer uma escolha que o usuário ainda não aplicou.
        """
        now = (s["level"], s["profile"])
        if self._force_sync or now != self._shown:
            if s["level"] and self.level_combo.set_active_id(s["level"]) is False:
                self.level_combo.set_active(-1)   # nível fora da lista: não mostra um valor que não é o da placa
            if s["profile"]:
                self.profile_combo.set_active_id(s["profile"])
            self._shown = now
            self._force_sync = False

    def refresh(self):
        s = amd.read_stats(self.card)
        self.stats = s
        if not self._profiles_filled and s["profiles"]:
            for idx, name, _a in s["profiles"]:
                self.profile_combo.append(name, name)
            self._profiles_filled = True
        self._sync_controls(s)

        def gib(v):
            return f"{v / GIB:.1f}" if v is not None else "?"
        temps = " · ".join(f"{k} {v:.0f}°C" for k, v in s["temps"].items()) or "sem sensores"
        power = f"{s['power']:.0f} W" + (f" / {s['power_cap']:.0f} W" if s["power_cap"] else "") if s["power"] is not None else "?"
        fan = f"{s['fan']} RPM" if s["fan"] is not None else "?"
        self.live.set_markup(
            f"<b>{self.card}</b>  nível: <b>{s['level'] or '?'}</b> · perfil: <b>{s['profile'] or '?'}</b>\n"
            f"SCLK {s['sclk'] or '?'} MHz · MCLK {s['mclk'] or '?'} MHz · uso {s['busy'] or '?'}%\n"
            f"VRAM {gib(s['vram_used'])}/{gib(s['vram_total'])} GB · GTT {gib(s['gtt_used'])} GB\n"
            f"{temps} · potência {power} · fan {fan}"
        )

    # ------------------------------------------------------------ ações
    def _run(self, pairs, ok_msg, save_previous=True):
        if save_previous and self.stats:
            st = state.load()
            if "amd_level_previous" not in st:  # preserva o valor ORIGINAL em cliques repetidos
                st["amd_level_previous"] = self.stats["level"]
                st["amd_profile_previous"] = self.stats["profile"]
                state.save(st)
        args = ["set", self.card] + [x for p in pairs for x in p]
        self._set_busy(True)

        def work():
            ok, msg = amd.run_helper(args)
            GLib.idle_add(self._done, ok, msg, ok_msg, pairs)
        threading.Thread(target=work, daemon=True).start()

    def _set_busy(self, busy):
        for b in self.buttons:
            b.set_sensitive(not busy and amd.helper_available())

    def _done(self, ok, msg, ok_msg, pairs):
        self._set_busy(False)
        self._force_sync = True   # depois de cada ação, os combos voltam a mostrar o valor real da placa
        self.refresh()
        if ok:
            self.set_status(ok_msg)
            self.set_output(f"$ gpm-helper set {self.card} " + " ".join(x for p in pairs for x in p) + f"\n{ok_msg}")
        else:
            extra = ""
            if any(a == "pp_power_profile_mode" for a, _ in pairs) and "errno 22" in msg:
                extra = " Neste kernel o perfil só pega com o nível em 'manual': aplique o nível manual primeiro."
            self.set_status(f"AMD: {msg}{extra}")
            self.set_output(f"Erro: {msg}{extra}")
        return False

    def on_apply_level(self, *_):
        level = self.level_combo.get_active_id()
        self._run([("power_dpm_force_performance_level", level)], f"Nível AMD definido: {level}")

    def on_apply_profile(self, *_):
        idx = amd.profile_index(self.stats, self.profile_combo.get_active_id())
        if idx is None:
            self.set_status("Perfil de energia inválido.")
            return
        self._run([("pp_power_profile_mode", str(idx))], f"Perfil AMD definido: {self.profile_combo.get_active_id()}")

    def on_game_mode(self, *_):
        idx = amd.profile_index(self.stats, amd.GAME_PROFILE_NAME)
        pairs = [("power_dpm_force_performance_level", amd.GAME_LEVEL)]
        if idx is not None:
            pairs.append(("pp_power_profile_mode", str(idx)))
        self._run(pairs, "AMD modo jogo aplicado (high + 3D_FULL_SCREEN)")

    def on_restore(self, *_):
        st = state.load()
        level = st.get("amd_level_previous") or "auto"
        pairs = [("power_dpm_force_performance_level", level)]
        prev_profile = st.get("amd_profile_previous")
        idx = amd.profile_index(self.stats, prev_profile) if prev_profile else None
        if idx is not None:
            pairs.append(("pp_power_profile_mode", str(idx)))
        self._run(pairs, f"AMD restaurada (nível {level})", save_previous=False)
        st.pop("amd_level_previous", None)
        st.pop("amd_profile_previous", None)
        state.save(st)
