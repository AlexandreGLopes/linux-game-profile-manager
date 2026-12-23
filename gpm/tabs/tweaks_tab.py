"""Aba Ajustes: thermald (controle térmico da CPU), PL1 da CPU e THP, com reversão completa.

Leitura sem root (gpm.tweaks.tweaks_status); toda escrita passa pelo helper root (pkexec) numa thread.
O padrão é valer até reiniciar; 'Manter após reiniciar' grava de forma permanente.
"""
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

from .. import background, state, tweaks
from ..gpu import helper
from ..ui.widgets import hbox, info_label, output_paned, section, vbox

THERMALD_AMD_TEXT = ("O thermald só controla CPUs Intel. Nesta CPU AMD ele sai logo depois de iniciar, e nenhum modo "
                     "teria efeito. A proteção térmica da CPU é feita pelo próprio processador e pelo firmware.")
THERMALD_LEFTOVER_WARN = "Há um ajuste antigo do thermald feito pelo app (modo: {modo})."


def _join_pt(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " e " + items[-1]


def build_intro(thermald, pl1):
    """Intro da aba só com o que existe na máquina (thermald instalado e suportado, PL1 exposto, THP sempre)."""
    items = (["thermald"] if thermald else []) + (["limite de potência PL1 da CPU"] if pl1 else []) + ["THP"]
    boot = "marque 'manter após reiniciar' para o sistema reaplicar no boot"
    if pl1:
        boot += " (o PL1 vale sempre só até reiniciar)"
    return (f"Ajustes do sistema ({_join_pt(items)}) que valem na hora, sem reiniciar. Por padrão duram até "
            f"reiniciar; {boot}. A seção 'Segundo plano' mexe só no seu usuário (sem senha) e já é permanente até "
            "você desmarcar. 'Restaurar tudo' desfaz tudo o que esta aba mudou.")


def build_persist_tip(thermald, pl1):
    """Tooltip de 'Manter após reiniciar', só com os botões Aplicar que existem na máquina."""
    botoes = "do thermald e do THP" if thermald else "do THP"
    plural = "os botões Aplicar" if thermald else "o botão Aplicar"
    return (f"Vale para {plural} {botoes}: o sistema reaplica o ajuste no boot. "
            + ("O PL1 vale sempre até reiniciar. " if pl1 else "")
            + "As opções do segundo plano já são permanentes até você desmarcar.")


NO_HELPER_TIP = "Rode o install.sh (helper root não instalado)."
OUTDATED_WARN = ("O meio-termo foi aplicado com uma versão antiga que não funcionava. Clique em Aplicar de novo.")
OUTRO_WARN = "O thermald foi alterado fora do app (sem --adaptive). 'Restaurar' remove só o que o app criou."
PL1_TEXT = ("O PL1 é a potência que a CPU pode sustentar por tempo longo. Alguns notebooks voltam do boot com o PL1 "
            "abaixo do máximo (modo econômico do firmware), e a CPU fica presa em clock baixo mesmo fria. Subir até o "
            "máximo aumenta calor e ruído da ventoinha; a proteção por temperatura do processador continua ativa. O "
            "firmware ou o thermald --adaptive podem baixar o PL1 de novo durante o jogo: o diagnóstico avisa quando "
            "isso acontece. Não persiste: o firmware redefine o valor a cada boot.")
PL1_MAX_TIP = ("Sobe o limite de potência sustentada da CPU até o máximo que o processador aceita. "
               "Vale até reiniciar.")
PL1_NO_ORIG_TIP = "Sem valor original salvo neste boot: nada para restaurar."
THP_TEXT = ("defer: o kernel compacta memória em segundo plano em vez de travar quem pediu memória "
            "(menos stalls em jogos). Vale na hora.")

MODE_TIPS = {
    "padrao": "O ExecStart original da unidade (normalmente com --adaptive). No notebook de teste (Lords of the Fallen 2): "
              "50,8 FPS de gameplay, CPU presa em 2,1 GHz a 76 °C.",
    "no-adaptive": "Remove o --adaptive do thermald. No notebook de teste, com limite de 60 fps: 58,9 FPS estáveis, "
                   "CPU a 92 °C.",
    "custom": "O app gera um thermal-conf.xml próprio: o thermald começa a reduzir a potência da CPU quando o pacote "
              "passa da temperatura escolhida.",
    "stopped": "O thermald fica parado e mascarado (nada o reativa por D-Bus no meio do jogo). No notebook de teste: "
               "69,6 FPS de gameplay, CPU a 3,2 GHz e 92 °C, com PROCHOT o tempo todo.",
}

BG_INTRO = ("Programas que rodam junto com o jogo e roubam CPU. Estas opções valem só para o seu usuário e não "
            "pedem senha.")
GS_QUIT_TIP = ("Encerra o gnome-software (loja de aplicativos). Ele volta no próximo login, ou quando você abrir a loja.")
GS_DL_TIP = "A loja continua avisando que há atualizações; só baixa quando você mandar."
GS_AUTOSTART_TIP = ("O gnome-software só abre quando você abrir a loja. Vale a partir do próximo login; use "
                    "'Fechar agora' para esta sessão.")
GS_SEARCH_TIP = ("A busca da visão geral (tecla Super) abre o gnome-software em segundo plano para procurar aplicativos "
                 "na loja. Isto tira a loja da busca; os aplicativos instalados continuam aparecendo.")
GM_NOTE = ("Só vale para jogos abertos com gamemoderun no comando, como os perfis do app fazem quando o gamemode está "
           "ligado. O gamemode recarrega a configuração sozinho, sem reiniciar nada.")
STEAM_TIP = ("A Steam inicia só com o ícone na bandeja, sem abrir a biblioteca: o steamwebhelper fica mais quieto. "
             "Vale na próxima vez que a Steam abrir.")
STEAM_REWRITTEN = "A Steam reescreveu o atalho (atualização) e removeu o -silent. Marque de novo para reaplicar."
STEAM_CHECKLIST = ("Lista de verificação da Steam (o app não lê nem altera a configuração da Steam):\n"
                   "• Configurações → Interface: aceleração por GPU nas visualizações web: teste ligada e desligada e "
                   "compare a linha 'Steam durante a gameplay' no resumo do diagnóstico. Desligada, a interface é "
                   "desenhada pela CPU; ligada, pela GPU integrada. A decodificação de vídeo por hardware só existe "
                   "com ela ligada.\n"
                   "• Configurações → Interface: rolagem suave desligada; 'Notify me about additions or changes…' "
                   "desligado.\n"
                   "• Configurações → Biblioteca: Modo de baixo desempenho ligado.\n"
                   "• Configurações → Amigos e conversas: avatares animados e molduras desligados; não entrar no chat "
                   "automaticamente.\n"
                   "• Configurações → Em jogo: overlay desligado, ou a opção 'Desativar overlay da Steam' no perfil "
                   "do jogo.\n"
                   "• Configurações → Downloads: desativar o processamento de shaders Vulkan em segundo plano "
                   "enquanto joga.\n"
                   "• Antes de jogar: feche a janela da Steam (ela fica na bandeja) ou deixe-a na Biblioteca ou no "
                   "modo pequeno, nunca na Loja. A Loja continua tocando vídeos com a janela minimizada.")
STEAM_MINI_TIP = ("Abre só a lista compacta de jogos, sem a Loja nem a página inicial. Se a Steam estiver fechada, "
                  "ela abre direto nesse modo.")
CACHE_RUNNING_TIP = "Feche a Steam (menu da bandeja → Sair) para limpar o cache."
CACHE_TIP = ("Apaga só os caches de páginas, scripts e shaders do navegador interno da Steam (ela recria). Logins e "
             "configurações ficam.")

DEFAULT_TEMP = 85


class TweaksTab:
    def __init__(self, set_status):
        self.set_status = set_status
        self._busy = False
        self._updating = False
        self._cache_busy = False
        self._cache_size = 0
        self.status = tweaks.tweaks_status()
        content_scroll = Gtk.ScrolledWindow()
        content_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        box = vbox(10)
        content_scroll.add(box)

        th0 = self.status["thermald"]
        self.thermald_supported = th0.get("supported", True)
        self.pl1_available = bool((self.status.get("rapl") or {}).get("available"))
        thermald_shown = self.thermald_supported and th0["installed"]
        box.pack_start(info_label(build_intro(thermald_shown, self.pl1_available)), False, False, 0)
        row = hbox(8)
        self.persist_check = Gtk.CheckButton(label="Manter após reiniciar")
        self.persist_check.set_tooltip_text(build_persist_tip(thermald_shown, self.pl1_available))
        self.restore_all_btn = Gtk.Button(label="Restaurar tudo")
        self.restore_all_btn.connect("clicked", self.on_restore_all)
        row.pack_start(self.persist_check, False, False, 0)
        row.pack_start(self.restore_all_btn, False, False, 0)
        box.pack_start(row, False, False, 0)
        self.overall_label = Gtk.Label(xalign=0)
        self.overall_label.set_line_wrap(True)
        self.overall_label.set_selectable(True)
        overall_inner = vbox(0)
        overall_inner.set_border_width(8)
        overall_inner.pack_start(self.overall_label, False, False, 0)
        overall_frame = Gtk.Frame()
        overall_frame.get_style_context().add_class("gpm-card")
        overall_frame.add(overall_inner)
        box.pack_start(overall_frame, False, False, 0)

        self.thermald_box = vbox(6)
        self.thermald_box.set_border_width(8)
        self._build_thermald()
        box.pack_start(section("thermald (controle térmico da CPU)", self.thermald_box,
                               expanded=self.thermald_supported)[0], False, False, 0)

        if self.pl1_available:
            self.pl1_box = vbox(6)
            self.pl1_box.set_border_width(8)
            self._build_pl1()
            box.pack_start(section("Limite de potência da CPU (PL1)", self.pl1_box, expanded=True)[0], False, False, 0)

        self.thp_box = vbox(6)
        self.thp_box.set_border_width(8)
        self._build_thp()
        box.pack_start(section("THP (páginas grandes de memória)", self.thp_box, expanded=True)[0], False, False, 0)

        self.bg_box = vbox(6)
        self.bg_box.set_border_width(8)
        self._build_background()
        box.pack_start(section("Segundo plano (antes de jogar)", self.bg_box, expanded=True)[0], False, False, 0)

        out_title = Gtk.Label(xalign=0)
        out_title.set_markup("<b>Saída dos comandos / status</b>")
        out_box = vbox(6)
        out_box.pack_start(out_title, False, False, 0)
        self.output = Gtk.TextView()
        self.output.set_editable(False)
        self.output.set_cursor_visible(False)
        self.output.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        scroll = Gtk.ScrolledWindow()
        scroll.set_min_content_height(50)
        scroll.add(self.output)
        out_box.pack_start(scroll, True, True, 0)
        self.widget = output_paned(content_scroll, out_box, "ui_output_h2_tweaks")

        self.widget.connect("map", lambda *_: self.refresh())
        self.refresh()

    def set_output(self, text):
        self.output.get_buffer().set_text(text)

    # ------------------------------------------------------------ construção
    def _build_thermald_unsupported(self):
        """CPU AMD: só explica o motivo e, se sobrou ajuste do app, oferece restaurar."""
        self.thermald_box.pack_start(info_label(THERMALD_AMD_TEXT), False, False, 0)
        self.thermald_leftover_warn = Gtk.Label(xalign=0)
        self.thermald_leftover_warn.set_line_wrap(True)
        self.thermald_leftover_warn.set_no_show_all(True)
        self.thermald_restore_btn = Gtk.Button(label="Restaurar thermald")
        self.thermald_restore_btn.set_no_show_all(True)
        self.thermald_restore_btn.connect("clicked", self.on_thermald_restore_leftover)
        self.thermald_box.pack_start(self.thermald_leftover_warn, False, False, 0)
        row = hbox(8)
        row.pack_start(self.thermald_restore_btn, False, False, 0)
        self.thermald_box.pack_start(row, False, False, 0)

    def _build_thermald(self):
        self.thermald_installed = self.status["thermald"]["installed"]
        if not self.thermald_supported:
            self._build_thermald_unsupported()
            return
        if not self.thermald_installed:
            self.thermald_box.pack_start(info_label("thermald não instalado."), False, False, 0)
            return
        self.thermald_state = Gtk.Label(xalign=0)
        self.thermald_state.set_line_wrap(True)
        self.thermald_state.set_selectable(True)
        self.thermald_warn = Gtk.Label(xalign=0)
        self.thermald_warn.set_line_wrap(True)
        self.thermald_warn.set_markup(f'<span foreground="#b36b00">{OUTRO_WARN}</span>')
        self.thermald_warn.set_no_show_all(True)
        self.thermald_outdated = Gtk.Label(xalign=0)
        self.thermald_outdated.set_line_wrap(True)
        self.thermald_outdated.set_markup(f'<span foreground="#b36b00">{OUTDATED_WARN}</span>')
        self.thermald_outdated.set_no_show_all(True)
        self.thermald_box.pack_start(self.thermald_state, False, False, 0)
        self.thermald_box.pack_start(self.thermald_outdated, False, False, 0)
        self.thermald_box.pack_start(self.thermald_warn, False, False, 0)

        self.radios = {}
        group = None
        labels = (("padrao", "Padrão do sistema"),
                  ("no-adaptive", "Sem --adaptive (ignora as tabelas térmicas da BIOS)"),
                  ("custom", None),
                  ("stopped", "Parado (sem controle do thermald; a CPU se protege sozinha perto de 100 °C)"))
        for key, text in labels:
            radio = Gtk.RadioButton.new_with_label_from_widget(group, text or "")
            group = group or radio
            radio.set_tooltip_text(MODE_TIPS[key])
            self.radios[key] = radio
            if key == "custom":   # rótulo com o SpinButton dentro
                line = hbox(4)
                line.pack_start(radio, False, False, 0)
                radio.set_label("Meio-termo: segurar a CPU a partir de")
                self.temp_spin = Gtk.SpinButton.new_with_range(60, 95, 1)
                self.temp_spin.set_value(DEFAULT_TEMP)
                self.temp_spin.set_tooltip_text(MODE_TIPS["custom"])
                line.pack_start(self.temp_spin, False, False, 0)
                line.pack_start(Gtk.Label(label="°C"), False, False, 0)
                self.thermald_box.pack_start(line, False, False, 0)
            else:
                self.thermald_box.pack_start(radio, False, False, 0)
        self.thermald_apply = Gtk.Button(label="Aplicar")
        self.thermald_apply.connect("clicked", self.on_thermald_apply)
        row = hbox(8)
        row.pack_start(self.thermald_apply, False, False, 0)
        self.thermald_box.pack_start(row, False, False, 0)

    def _build_pl1(self):
        self.pl1_state = Gtk.Label(xalign=0)
        self.pl1_state.set_line_wrap(True)
        self.pl1_state.set_selectable(True)
        self.pl1_box.pack_start(self.pl1_state, False, False, 0)
        self.pl1_max_btn = Gtk.Button(label="PL1 no máximo")
        self.pl1_max_btn.connect("clicked", self.on_pl1_max)
        self.pl1_restore = Gtk.Button(label="Restaurar PL1")
        self.pl1_restore.connect("clicked", self.on_pl1_restore)
        row = hbox(8)
        row.pack_start(self.pl1_max_btn, False, False, 0)
        row.pack_start(self.pl1_restore, False, False, 0)
        self.pl1_box.pack_start(row, False, False, 0)
        self.pl1_box.pack_start(info_label(PL1_TEXT), False, False, 0)

    def _build_thp(self):
        self.thp_state = Gtk.Label(xalign=0)
        self.thp_state.set_selectable(True)
        self.thp_box.pack_start(self.thp_state, False, False, 0)
        grid = Gtk.Grid(column_spacing=10, row_spacing=6)
        self.enabled_combo, self.defrag_combo = Gtk.ComboBoxText(), Gtk.ComboBoxText()
        for combo, values in ((self.enabled_combo, tweaks.THP_ENABLED), (self.defrag_combo, tweaks.THP_DEFRAG)):
            for v in values:
                combo.append(v, v)
        grid.attach(Gtk.Label(label="enabled:", xalign=0), 0, 0, 1, 1)
        grid.attach(self.enabled_combo, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label="defrag:", xalign=0), 0, 1, 1, 1)
        grid.attach(self.defrag_combo, 1, 1, 1, 1)
        self.thp_box.pack_start(grid, False, False, 0)
        self.thp_apply = Gtk.Button(label="Aplicar")
        self.thp_apply.connect("clicked", self.on_thp_apply)
        self.thp_restore = Gtk.Button(label="Restaurar THP")
        self.thp_restore.connect("clicked", self.on_thp_restore)
        row = hbox(8)
        row.pack_start(self.thp_apply, False, False, 0)
        row.pack_start(self.thp_restore, False, False, 0)
        self.thp_box.pack_start(row, False, False, 0)
        self.thp_box.pack_start(info_label(THP_TEXT), False, False, 0)

    def _build_background(self):
        bg = self.status.get("background") or {}
        gs = bg.get("gs") or {}
        self.bg_box.pack_start(info_label(BG_INTRO), False, False, 0)
        self.gs_group = vbox(6)
        self.gs_state = Gtk.Label(xalign=0)
        self.gs_quit_btn = Gtk.Button(label="Fechar agora")
        self.gs_quit_btn.set_tooltip_text(GS_QUIT_TIP)
        self.gs_quit_btn.connect("clicked", self.on_gs_quit)
        row = hbox(8)
        row.pack_start(self.gs_state, False, False, 0)
        row.pack_start(self.gs_quit_btn, False, False, 0)
        self.gs_group.pack_start(row, False, False, 0)
        self.gs_dl_check = Gtk.CheckButton(label="Não baixar atualizações sozinho")
        self.gs_dl_check.set_tooltip_text(GS_DL_TIP)
        self.gs_dl_check.set_no_show_all(True)
        self.gs_dl_check.connect("toggled", self.on_gs_dl_toggled)
        self.gs_auto_check = Gtk.CheckButton(label="Não iniciar com a sessão")
        self.gs_auto_check.set_tooltip_text(GS_AUTOSTART_TIP)
        self.gs_auto_check.connect("toggled", self.on_gs_auto_toggled)
        self.gs_search_check = Gtk.CheckButton(label="Não abrir pela busca do sistema")
        self.gs_search_check.set_tooltip_text(GS_SEARCH_TIP)
        self.gs_search_check.set_no_show_all(True)
        self.gs_search_check.connect("toggled", self.on_gs_search_toggled)
        self.gm_check = Gtk.CheckButton(label="Fechar o gnome-software ao abrir um jogo (gamemode)")
        self.gm_check.set_tooltip_text(GM_NOTE)
        self.gm_check.connect("toggled", self.on_gm_toggled)
        for w in (self.gs_dl_check, self.gs_auto_check, self.gs_search_check, self.gm_check):
            self.gs_group.pack_start(w, False, False, 0)
        self.gs_group.pack_start(info_label(GM_NOTE), False, False, 0)
        self.gs_group.show_all()
        self.gs_group.set_no_show_all(True)
        self.bg_box.pack_start(self.gs_group, False, False, 0)

        self.steam_check = Gtk.CheckButton(label="Abrir a Steam na bandeja (-silent)")
        self.steam_check.set_tooltip_text(STEAM_TIP)
        self.steam_check.connect("toggled", self.on_steam_toggled)
        self.steam_warn = Gtk.Label(xalign=0)
        self.steam_warn.set_line_wrap(True)
        self.steam_warn.set_markup(f'<span foreground="#b36b00">{STEAM_REWRITTEN}</span>')
        self.steam_warn.set_no_show_all(True)
        self.steam_settings_btn = Gtk.Button(label="Abrir configurações da Steam")
        self.steam_settings_btn.connect("clicked", self.on_steam_settings)
        self.bg_box.pack_start(self.steam_check, False, False, 0)
        self.bg_box.pack_start(self.steam_warn, False, False, 0)
        self.bg_box.pack_start(info_label(STEAM_CHECKLIST), False, False, 0)
        self.steam_mini_btn = Gtk.Button(label="Steam em modo pequeno")
        self.steam_mini_btn.set_tooltip_text(STEAM_MINI_TIP)
        self.steam_mini_btn.connect("clicked", self.on_steam_mini)
        self.cache_btn = Gtk.Button(label="Limpar cache do navegador da Steam")
        self.cache_btn.connect("clicked", self.on_cache_clear)
        self.cache_label = Gtk.Label(xalign=0)
        row = hbox(8)
        row.pack_start(self.steam_settings_btn, False, False, 0)
        row.pack_start(self.steam_mini_btn, False, False, 0)
        self.bg_box.pack_start(row, False, False, 0)
        row = hbox(8)
        row.pack_start(self.cache_btn, False, False, 0)
        row.pack_start(self.cache_label, False, False, 0)
        self.bg_box.pack_start(row, False, False, 0)
        self.gs_installed = bool(gs.get("installed"))

    # ------------------------------------------------------------ estado
    def _refresh_background(self):
        bg = self.status.get("background") or {}
        gs = bg.get("gs") or {}
        steam = bg.get("steam_silent") or {}
        self._updating = True
        try:
            installed = bool(gs.get("installed"))
            self.gs_group.set_visible(installed)
            if installed:
                running = bool(gs.get("running"))
                self.gs_state.set_text("gnome-software: " + ("rodando" if running else "não está rodando"))
                self.gs_quit_btn.set_sensitive(running)
                dl = gs.get("download_updates")
                self.gs_dl_check.set_visible(dl is not None)
                self.gs_dl_check.set_active(dl is False)
                self.gs_auto_check.set_active(bool(gs.get("autostart_hidden")))
                search = gs.get("search_disabled")
                self.gs_search_check.set_visible(search is not None)
                self.gs_search_check.set_active(bool(search))
                self.gm_check.set_active(bool(bg.get("gm_quit_gs")))
            self.steam_check.set_active(bool(steam.get("desktop")))
            rewritten = bool(steam.get("applied")) and not steam.get("desktop")
            self.steam_warn.set_visible(rewritten)
            self._cache_size = background.htmlcache_size()
            self.cache_label.set_text(f"cache: {self._cache_size / (1024 * 1024):.0f} MB")
        finally:
            self._updating = False

    def refresh(self):
        """Relê o estado (sem root) e atualiza a aba inteira: rádios e combos mostram o valor ATUAL."""
        if background.gm_block_outdated():   # o bloco é do app: atualiza sem perguntar
            st_gm = state.load()
            if background.gm_upgrade(None, st_gm)[0]:
                state.save(st_gm)
                self.set_output("Bloco do gamemode atualizado (pkill).")
        self.status = tweaks.tweaks_status()
        st = self.status
        items = tweaks.active_summary(st)
        title = "<b>Ajustes ativos</b>\n"
        self.overall_label.set_markup(
            title + "\n".join("• " + GLib.markup_escape_text(i) for i in items) if items
            else title + "<i>Nenhum ajuste ativo</i>")
        th = st["thermald"]
        if not self.thermald_supported:
            left = bool(th.get("leftover"))
            if left:
                label = GLib.markup_escape_text(tweaks.MODE_LABELS.get(th["mode"], th["mode"]))
                self.thermald_leftover_warn.set_markup(
                    '<span foreground="#b36b00">'
                    + THERMALD_LEFTOVER_WARN.format(modo=label) + "</span>")
            self.thermald_leftover_warn.set_visible(left)
            self.thermald_restore_btn.set_visible(left)
        elif self.thermald_installed and th["installed"]:
            mode = th["mode"]
            where = {"run": " · até reiniciar", "etc": " · permanente"}.get(th["persist"], "")
            self.thermald_state.set_text(
                f"Modo atual: {tweaks.MODE_LABELS.get(mode, mode)}"
                + (f" ({th['custom_temp_c']} °C)" if mode == "custom" and th["custom_temp_c"] else "")
                + f" · {'ativo' if th['active'] else 'parado'}{where}")
            self.radios[mode if mode in self.radios else "padrao"].set_active(True)
            if mode == "custom" and th["custom_temp_c"]:
                self.temp_spin.set_value(th["custom_temp_c"])
            self.thermald_warn.set_visible(mode == "outro")
            self.thermald_outdated.set_visible(mode == "custom" and tweaks.custom_conf_outdated())
        if self.pl1_available:
            rapl = st.get("rapl") or {}
            if rapl.get("effective_w") is not None:
                text = f"PL1 atual: {rapl['effective_w']:.0f} W"
                if rapl.get("max_w") is not None:
                    text += f" (máximo {rapl['max_w']:.0f} W)"
                if rapl.get("raised"):
                    text += " · no máximo até reiniciar"
                elif rapl.get("below_max"):
                    text += " · abaixo do máximo"
                self.pl1_state.set_text(text)
        thp = st["thp"]
        self.thp_state.set_text(f"enabled={thp['enabled']} · defrag={thp['defrag']} · "
                                + ("permanente" if thp["persist"] else "até reiniciar"))
        self.enabled_combo.set_active_id(thp["enabled"])
        self.defrag_combo.set_active_id(thp["defrag"])
        self._refresh_background()
        self._update_buttons()

    def _update_cache_button(self):
        running = background.steam_running(subprocess.run)
        self.cache_btn.set_sensitive(not running and not self._cache_busy and self._cache_size > 0)
        self.cache_btn.set_tooltip_text(CACHE_RUNNING_TIP if running else CACHE_TIP)

    def _update_buttons(self):
        self._update_cache_button()
        ok = helper.helper_available()
        sens = ok and not self._busy
        has_orig = tweaks.thp_original(state.load()) is not None
        buttons = [self.restore_all_btn, self.thp_apply, self.thp_restore]
        if not self.thermald_supported:
            buttons.append(self.thermald_restore_btn)
        elif self.thermald_installed:
            buttons.append(self.thermald_apply)
        for b in buttons:
            b.set_sensitive(sens)
            b.set_tooltip_text(None if ok else NO_HELPER_TIP)
        if self.pl1_available:
            rapl = self.status.get("rapl") or {}
            has_pl1 = tweaks.rapl_original(state.load(), tweaks.read_boot_id()) is not None
            for b in (self.pl1_max_btn, self.pl1_restore):
                b.set_sensitive(sens)
                b.set_tooltip_text(None if ok else NO_HELPER_TIP)
            if ok:
                self.pl1_max_btn.set_tooltip_text(PL1_MAX_TIP)
                self.pl1_max_btn.set_sensitive(sens and bool(rapl.get("below_max")))
                self.pl1_restore.set_tooltip_text(None if has_pl1 else PL1_NO_ORIG_TIP)
                self.pl1_restore.set_sensitive(sens and has_pl1)
        if ok and not has_orig:
            self.thp_restore.set_sensitive(False)
            self.thp_restore.set_tooltip_text("Sem valor original salvo: nada para restaurar.")
        elif ok:
            self.thp_restore.set_tooltip_text("Volta o THP aos valores que estavam antes da primeira mudança feita por aqui.")

    # ------------------------------------------------------------ ações (helper root, em thread)
    def _run(self, label, fn, ok_msg, after=None):
        self._busy = True
        self._update_buttons()

        def work():
            ok, msg = fn()
            GLib.idle_add(self._done, label, ok, msg, ok_msg, after)
        threading.Thread(target=work, daemon=True).start()

    def _done(self, label, ok, msg, ok_msg, after):
        self._busy = False
        if ok:
            if after:
                after()
            self.set_status(ok_msg)
            self.set_output(f"$ gpm-helper {label}\n{ok_msg}")
        else:
            self.set_status(f"Ajustes: {msg}")
            self.set_output(f"$ gpm-helper {label}\nErro: {msg}")
        self.refresh()
        return False

    def _persist(self):
        return "etc" if self.persist_check.get_active() else "run"

    def _selected_mode(self):
        return next(k for k, r in self.radios.items() if r.get_active())

    def on_thermald_restore_leftover(self, *_):
        self._run("thermald-restore", tweaks.thermald_restore, "Ajuste antigo do thermald removido.")

    def on_thermald_apply(self, *_):
        mode, persist = self._selected_mode(), self._persist()
        when = "permanente" if persist == "etc" else "até reiniciar"
        if mode == "padrao":
            self._run("thermald-restore", tweaks.thermald_restore, "thermald restaurado ao padrão do sistema.")
            return
        temp = int(self.temp_spin.get_value()) if mode == "custom" else None
        label = f"thermald-mode {mode} {persist}" + (f" {temp}" if temp is not None else "")
        text = {"no-adaptive": "thermald sem --adaptive", "stopped": "thermald parado",
                "custom": f"thermald segurando a CPU a partir de {temp} °C"}[mode]
        self._run(label, lambda: tweaks.thermald_mode(mode, persist, temp), f"{text} ({when}).")

    def on_thp_apply(self, *_):
        enabled, defrag = self.enabled_combo.get_active_id(), self.defrag_combo.get_active_id()
        if not enabled or not defrag:
            return
        persist = self._persist()
        st = state.load()
        tweaks.remember_thp_original(st, tweaks.tweaks_status()["thp"])
        state.save(st)
        when = "permanente" if persist == "etc" else "até reiniciar"
        self._run(f"thp-set {enabled} {defrag} {persist}", lambda: tweaks.thp_set(enabled, defrag, persist),
                  f"THP: enabled={enabled}, defrag={defrag} ({when}).")

    def _forget_thp(self):
        st = state.load()
        tweaks.forget_thp_original(st)
        state.save(st)

    def on_thp_restore(self, *_):
        orig = tweaks.thp_original(state.load())
        if orig is None:
            return
        self._run(f"thp-restore {orig[0]} {orig[1]}", lambda: tweaks.thp_restore(*orig),
                  f"THP restaurado: enabled={orig[0]}, defrag={orig[1]}.", after=self._forget_thp)

    def on_pl1_max(self, *_):
        rapl = tweaks.rapl_status()
        if not rapl["available"]:
            return
        st = state.load()
        tweaks.remember_rapl_original(st, rapl, tweaks.read_boot_id())
        state.save(st)
        mx = f"{rapl['max_w']:.0f}" if rapl.get("max_w") is not None else "?"
        self._run("rapl-pl1-max", tweaks.rapl_pl1_max, f"PL1 no máximo ({mx} W) até reiniciar.")

    def _forget_pl1(self):
        st = state.load()
        tweaks.forget_rapl_original(st)
        state.save(st)

    def on_pl1_restore(self, *_):
        orig = tweaks.rapl_original(state.load(), tweaks.read_boot_id())
        if orig is None:
            return
        self._run(f"rapl-pl1-restore {orig[0] or '-'} {orig[1] or '-'}", lambda: tweaks.rapl_pl1_restore(*orig),
                  "PL1 restaurado ao valor original deste boot.", after=self._forget_pl1)

    # ------------------------------------------------------------ segundo plano (sem helper, sem pkexec)
    def _bg_done(self, label, ok, msg):
        self.set_status(msg if ok else f"Ajustes: {msg}")
        self.set_output(f"$ {label}\n" + ("" if ok else "Erro: ") + msg)
        self.refresh()

    def _bg_state_action(self, label, fn):
        """Roda fn(state_dict) -> (ok, msg) na thread principal e salva o estado."""
        st = state.load()
        ok, msg = fn(st)
        if ok:
            state.save(st)
        self._bg_done(label, ok, msg)

    def on_gs_quit(self, *_):
        self.gs_quit_btn.set_sensitive(False)

        def work():
            ok, msg = background.gs_quit()
            GLib.idle_add(lambda: self._bg_done("pkill -TERM -x gnome-software", ok, msg) or False)
        threading.Thread(target=work, daemon=True).start()

    def on_gs_dl_toggled(self, check):
        if self._updating:
            return
        if check.get_active():
            def fn(st):
                background.remember_gs_original(st, background.gs_download_updates())
                return background.gs_set_download_updates(False)
            self._bg_state_action("gsettings set org.gnome.software download-updates false", fn)
        else:
            def fn(st):
                orig = background.gs_original(st)
                ok, msg = background.gs_set_download_updates(True if orig is None else orig)
                if ok:
                    background.forget_gs_original(st)
                return ok, msg
            self._bg_state_action("gsettings set org.gnome.software download-updates (original)", fn)

    def on_gs_search_toggled(self, check):
        if self._updating:
            return
        if check.get_active():
            def fn(st):
                already = bool(background.gs_search_disabled())   # já estava fora da busca: não é do app
                ok, msg = background.gs_search_set(True)
                if ok and not already:
                    st.setdefault("background", {})["gs_search_added"] = True
                return ok, msg
        else:
            def fn(st):
                ok, msg = background.gs_search_set(False)
                if ok:
                    (st.get("background") or {}).pop("gs_search_added", None)
                return ok, msg
        self._bg_state_action("gsettings set org.gnome.desktop.search-providers disabled", fn)

    def on_gs_auto_toggled(self, check):
        if self._updating:
            return
        if check.get_active():
            ok, msg = background.gs_autostart_disable_apply()
        else:
            ok, msg = background.gs_autostart_disable_restore()
        self._bg_done("autostart do gnome-software", ok, msg)

    def on_gm_toggled(self, check):
        if self._updating:
            return
        fn = background.gm_apply if check.get_active() else background.gm_restore
        self._bg_state_action("gamemode.ini", lambda st: fn(None, st))

    def on_steam_toggled(self, check):
        if self._updating:
            return
        if check.get_active():
            def fn(st):
                ok, msg = background.steam_silent_apply()
                if ok:
                    st.setdefault("background", {})["steam_silent"] = True
                return ok, msg
        else:
            def fn(st):
                ok, msg = background.steam_silent_restore()
                if ok:
                    (st.get("background") or {}).pop("steam_silent", None)
                return ok, msg
        self._bg_state_action("atalho da Steam", fn)

    def on_steam_settings(self, *_):
        try:
            Gio.AppInfo.launch_default_for_uri("steam://open/settings", None)
        except GLib.Error as exc:
            self.set_status(f"Não foi possível abrir as configurações da Steam: {exc.message}")

    def on_steam_mini(self, *_):
        try:
            Gio.AppInfo.launch_default_for_uri("steam://open/minigameslist", None)
        except GLib.Error as exc:
            self.set_status(f"Não foi possível abrir o modo pequeno da Steam: {exc.message}")

    def on_cache_clear(self, *_):
        self._cache_busy = True
        self._update_cache_button()

        def work():
            ok, msg = background.htmlcache_clear()
            GLib.idle_add(self._cache_done, ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _cache_done(self, ok, msg):
        self._cache_busy = False
        self._bg_done("limpar cache do navegador da Steam", ok, msg)
        return False

    def on_restore_all(self, *_):
        st = state.load()
        bg_ok, bg_msgs = background.background_restore_all(None, subprocess.run, st)
        state.save(st)
        bg_note = "Segundo plano já desfeito (sem senha)."
        if not bg_ok:
            bg_note += " Falhas: " + "; ".join(bg_msgs)
        self.set_output(bg_note)
        orig = tweaks.thp_original(state.load())
        note = ""
        if orig is None:
            thp = tweaks.tweaks_status()["thp"]
            orig = (thp["enabled"], thp["defrag"])
            note = " Sem THP original salvo: mantive os valores atuais do THP."
        if orig[0] not in tweaks.THP_ENABLED or orig[1] not in tweaks.THP_DEFRAG:
            self.set_status("Ajustes: não consegui ler o estado do THP.")
            return
        rapl = tweaks.rapl_original(state.load(), tweaks.read_boot_id())

        def after():
            self._forget_thp()
            if rapl is not None:
                self._forget_pl1()
        label = f"tweaks-restore-all {orig[0]} {orig[1]}" + (f" {rapl[0] or '-'} {rapl[1] or '-'}" if rapl else "")

        def call():
            ok, msg = tweaks.restore_all(*orig, rapl=rapl)
            return (ok, msg) if ok else (False, f"{msg} (o segundo plano já foi desfeito)")
        self._run(label, call, "Tudo restaurado." + note, after=after)
