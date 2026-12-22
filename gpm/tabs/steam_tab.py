"""Aba Steam: gerada a partir do registro declarativo de opções."""
import os
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from .. import hardware, paths, state
from ..options import profiles
from ..options.command import build_command, get_value, is_active, new_profile_defaults, vendor_relevant
from ..options.registry import OPTIONS, SECTIONS, SECTIONS_BY_ID, options_in
from ..ui.widgets import OptionWidget, SectionWidget, hbox, vbox

VENDOR_MODES = [("auto", "Auto"), ("amd", "AMD"), ("nvidia", "NVIDIA"), ("intel", "Intel híbrido")]


def _icon_button(label, icon, tooltip, cb):
    btn = Gtk.Button(label=label)
    btn.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
    btn.set_always_show_image(True)
    btn.set_tooltip_text(tooltip)
    btn.connect("clicked", cb)
    return btn


class SteamTab:
    def __init__(self, set_status, extra_collect=None, extra_apply=None, on_vendor=None):
        self.set_status = set_status
        self.on_vendor = on_vendor or (lambda vendor: None)
        self.extra_collect = extra_collect or (lambda: {})
        self.extra_apply = extra_apply or (lambda data: None)
        self.profile_extra = {}      # chaves desconhecidas do perfil carregado (preservadas ao salvar)
        self.widgets = {}            # key -> OptionWidget
        self.sections = {}           # id -> SectionWidget
        self._loading = False

        self.gpus = hardware.detect_gpus()
        self.auto_vendor = hardware.resolve_auto_vendor(self.gpus)
        self.gpu_name = None
        st = state.load()
        self.vendor_mode = st.get("gpu_vendor", "auto")
        if self.vendor_mode not in dict(VENDOR_MODES):
            self.vendor_mode = "auto"
        self.show_other = bool(st.get("show_other_vendors", False))
        self.expanded_state = dict(st.get("expanded_sections", {}))

        self.widget = vbox(6)
        self._build()
        self.apply_values(new_profile_defaults(self.vendor))
        self._apply_vendor_visibility()
        self.on_vendor(self.vendor)
        self.refresh_profiles_combo()
        self._detect_gpu_name_async()

    # ------------------------------------------------------------ propriedades
    @property
    def vendor(self):
        return self.auto_vendor if self.vendor_mode == "auto" else self.vendor_mode

    # ------------------------------------------------------------ construção
    def _build(self):
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        content = vbox(10)
        content.set_border_width(6)
        scroll.add(content)

        content.pack_start(self._build_profile_frame(), False, False, 0)
        content.pack_start(self._build_toolbar(), False, False, 0)

        for sec in SECTIONS:
            if sec.id == "profile" or sec.parent:
                continue
            content.pack_start(self._build_section(sec, 0).expander, False, False, 0)

        self.widget.pack_start(scroll, True, True, 0)

        btn = Gtk.Button(label="Gerar comando Steam")
        btn.connect("clicked", self.generate)
        self.widget.pack_start(btn, False, False, 0)

        out_box = hbox(8)
        self.output = Gtk.Entry()
        self.output.set_hexpand(True)
        self.output.set_tooltip_text("Copie este comando e cole nas opções de inicialização do jogo na Steam.")
        out_box.pack_start(self.output, True, True, 0)
        out_box.pack_start(_icon_button("Copiar", "edit-copy-symbolic", "Copiar comando", self.copy_to_clipboard),
                           False, False, 0)
        self.widget.pack_start(out_box, False, False, 0)

    def _build_profile_frame(self):
        frame = Gtk.Frame(label="Perfil")
        box = vbox(8)
        box.set_border_width(10)
        frame.add(box)

        name_box = hbox(8)
        name_box.pack_start(Gtk.Label(label="Nome do perfil:"), False, False, 0)
        self.profile_name_input = Gtk.Entry()
        self.profile_name_input.set_text("Elden Ring")
        name_box.pack_start(self.profile_name_input, True, True, 0)

        self.profile_combo = Gtk.ComboBoxText()

        buttons = hbox(8)
        buttons.pack_start(_icon_button("Salvar", "document-save-symbolic", "Salvar perfil", self.save_profile), False, False, 0)
        buttons.pack_start(_icon_button("Carregar", "document-open-symbolic", "Carregar perfil", self.load_profile), False, False, 0)
        buttons.pack_start(_icon_button("Padrões", "edit-undo-symbolic",
                                        "Voltar aos valores padrão de um perfil novo para o fabricante ativo",
                                        self.reset_defaults), False, False, 0)
        buttons.pack_start(Gtk.Label(), True, True, 0)
        buttons.pack_start(_icon_button("Excluir perfil", "user-trash-symbolic", "Excluir perfil selecionado",
                                        self.delete_profile), False, False, 0)

        box.pack_start(name_box, False, False, 0)
        box.pack_start(Gtk.Label(label="Perfis salvos:"), False, False, 0)
        box.pack_start(self.profile_combo, False, False, 0)
        box.pack_start(buttons, False, False, 0)
        return frame

    def _build_toolbar(self):
        box = vbox(6)
        row1 = hbox(8)
        row1.pack_start(Gtk.Label(label="GPU alvo:"), False, False, 0)
        self.vendor_combo = Gtk.ComboBoxText()
        for vid, label in VENDOR_MODES:
            self.vendor_combo.append(vid, label)
        self._refresh_auto_label()
        self.vendor_combo.set_active_id(self.vendor_mode)
        self.vendor_combo.set_tooltip_text(
            "Fabricante da GPU desta máquina. Só as opções dele (e as comuns) entram no comando. "
            "'Intel híbrido' = notebook Intel + NVIDIA: emite as opções NVIDIA e Intel/Mesa."
        )
        self.vendor_combo.connect("changed", self.on_vendor_changed)
        row1.pack_start(self.vendor_combo, False, False, 0)

        self.show_other_check = Gtk.CheckButton(label="Mostrar opções de outros fabricantes")
        self.show_other_check.set_active(self.show_other)
        self.show_other_check.connect("toggled", self.on_show_other_toggled)
        row1.pack_start(self.show_other_check, False, False, 12)

        row2 = hbox(8)
        row2.pack_start(_icon_button("Expandir tudo", "pan-down-symbolic", "Abre todas as seções",
                                     lambda *_: self.set_all_expanded(True)), False, False, 0)
        row2.pack_start(_icon_button("Recolher tudo", "pan-up-symbolic", "Fecha todas as seções",
                                     lambda *_: self.set_all_expanded(False)), False, False, 0)
        box.pack_start(row1, False, False, 0)
        box.pack_start(row2, False, False, 0)
        return box

    def _build_section(self, sec, level):
        sw = SectionWidget(sec, level)
        self.sections[sec.id] = sw
        for opt in options_in(sec.id):
            ow = OptionWidget(opt)
            ow.connect_changed(self.on_option_changed)
            self.widgets[opt.key] = ow
            sw.add_option(ow)
        for child in SECTIONS:
            if child.parent == sec.id:
                sw.add_child(self._build_section(child, level + 1))
        if sec.id == "mh_logging":
            btn = _icon_button("Preparar para diagnóstico", "utilities-system-monitor-symbolic",
                               "Liga o MangoHud e o logging com os valores padrão e regenera o comando",
                               self.prepare_diagnostics)
            btn.set_halign(Gtk.Align.START)
            sw.body.pack_start(btn, False, False, 0)
        sw.set_expanded(self.expanded_state.get(sec.id, sec.expanded))
        sw.expander.connect("notify::expanded", self.on_section_expanded, sec.id)
        return sw

    # ------------------------------------------------------------ vendor
    def _refresh_auto_label(self):
        name = self.gpu_name or hardware.VENDOR_LABELS.get(self.auto_vendor, self.auto_vendor)
        # reconstrói a entrada "auto" sem perder a seleção
        active = self.vendor_combo.get_active_id()
        self.vendor_combo.remove_all()
        for vid, label in VENDOR_MODES:
            self.vendor_combo.append(vid, f"Auto (detectado: {name})" if vid == "auto" else label)
        if active:
            self.vendor_combo.set_active_id(active)

    def _detect_gpu_name_async(self):
        def work():
            name = hardware.friendly_gpu_name()
            if name:
                GLib.idle_add(self._set_gpu_name, name)
        threading.Thread(target=work, daemon=True).start()

    def _set_gpu_name(self, name):
        self.gpu_name = name
        self._loading = True
        self._refresh_auto_label()
        self._loading = False
        return False

    def on_vendor_changed(self, combo):
        if self._loading:
            return
        self.vendor_mode = combo.get_active_id() or "auto"
        state.set_key("gpu_vendor", self.vendor_mode)
        self._apply_vendor_visibility()
        self.on_vendor(self.vendor)
        if self.output.get_text():
            self.generate(None)

    def on_show_other_toggled(self, check):
        self.show_other = check.get_active()
        state.set_key("show_other_vendors", self.show_other)
        self._apply_vendor_visibility()

    def _apply_vendor_visibility(self):
        vendor = self.vendor

        def apply(sw):
            """Retorna (visível, nº de ativas) e atualiza o estado da seção."""
            sec = sw.section
            relevant_sec = "any" in sec.vendors or bool(sec.vendors & hardware.active_vendors(vendor))
            active = 0
            any_visible = bool(sec.info)
            for ow in sw.options:
                rel = vendor_relevant(ow.opt, vendor)
                ow.set_state(rel or self.show_other, rel)
                any_visible = any_visible or rel or self.show_other
                if rel and is_active(ow.opt, ow.get()):
                    active += 1
            for child in sw.children:
                vis, n = apply(child)
                any_visible = any_visible or vis
                active += n
            visible = (relevant_sec or self.show_other) and any_visible
            # seção que só tem opções de outro fabricante nunca aparece sem o toggle
            sw.set_state(visible, relevant_sec)
            sw.set_count(active)
            return visible, active

        for sec in SECTIONS:
            if sec.id != "profile" and not sec.parent:
                apply(self.sections[sec.id])

    def refresh_counts(self):
        self._apply_vendor_visibility()

    # ------------------------------------------------------------ seções
    def on_section_expanded(self, expander, _pspec, section_id):
        self.expanded_state[section_id] = expander.get_expanded()
        state.set_key("expanded_sections", self.expanded_state)

    def set_all_expanded(self, value):
        for sw in self.sections.values():
            sw.expander.handler_block_by_func(self.on_section_expanded)
            sw.set_expanded(value)
            sw.expander.handler_unblock_by_func(self.on_section_expanded)
            self.expanded_state[sw.section.id] = value
        state.set_key("expanded_sections", self.expanded_state)

    # ------------------------------------------------------------ valores
    def on_option_changed(self, ow):
        if self._loading:
            return
        opt = ow.opt
        if opt.conflicts and opt.kind == "flag" and ow.get():
            self._loading = True
            for key in opt.conflicts:
                self.widgets[key].set(False)
            self._loading = False
        self.refresh_counts()

    def collect(self):
        data = {"profile_name": self.profile_name_input.get_text().strip()}
        for opt in OPTIONS:
            value = self.widgets[opt.key].get()
            if opt.kind == "flag_text":
                data[opt.key], data[opt.value_key] = value
            else:
                data[opt.key] = value
        data.update(self.extra_collect())
        return data

    def apply_values(self, data):
        self._loading = True
        try:
            self.profile_name_input.set_text(data.get("profile_name", self.profile_name_input.get_text()))
            for opt in OPTIONS:
                self.widgets[opt.key].set(get_value(opt, data))
            self.extra_apply(data)
        finally:
            self._loading = False
        self.refresh_counts()

    def reset_defaults(self, _w=None):
        self.apply_values(new_profile_defaults(self.vendor))
        self.profile_extra = {}
        self.set_status(f"Padrões aplicados para o fabricante: {hardware.VENDOR_SHORT.get(self.vendor, self.vendor)}.")

    def prepare_diagnostics(self, _w=None):
        folder = str(paths.mangologs_dir())
        paths.mangologs_dir().mkdir(parents=True, exist_ok=True)
        data = self.collect()
        data.update({
            "mangohud": True,
            "log_output_folder_enabled": True, "log_output_folder": folder,
            "log_interval_enabled": True, "log_interval": "0",
            "autostart_log_enabled": True, "autostart_log": "1",
            "log_duration_enabled": False,
            "toggle_logging_enabled": True, "toggle_logging": "Shift_L+F2",
        })
        self.apply_values(data)
        self.generate(None)
        self.set_status("Diagnóstico preparado. Cole o novo comando na Steam antes de abrir o jogo.")

    # ------------------------------------------------------------ comando
    @staticmethod
    def _ensure_log_folder(data):
        """O MangoHud não cria o output_folder e falha em silêncio; cria a pasta ao gerar o comando."""
        folder = str(data.get("log_output_folder") or "").strip()
        if data.get("log_output_folder_enabled") and folder:
            try:
                os.makedirs(os.path.expanduser(folder), exist_ok=True)
            except OSError:
                pass

    def generate(self, _w=None):
        data = self.collect()
        self._ensure_log_folder(data)
        result = build_command(data, self.vendor)
        self.output.set_text(result.command)
        msg = result.ignored_message(self.vendor)
        if msg:
            self.set_status(msg)

    def copy_to_clipboard(self, _w=None):
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(self.output.get_text(), -1)
        clipboard.store()
        self.set_status("Comando copiado para a área de transferência!")

    # ------------------------------------------------------------ perfis
    def refresh_profiles_combo(self):
        self.profile_combo.remove_all()
        files = sorted(paths.profiles_dir().glob("*.json"))
        for f in files:
            self.profile_combo.append_text(f.stem)
        if files:
            self.profile_combo.set_active(0)

    def save_profile(self, _w=None):
        data = self.collect()
        name = data.get("profile_name") or "Perfil sem nome"
        path = paths.profiles_dir() / f"{profiles.slugify(name)}.json"
        profiles.save_file(path, data, self.profile_extra)
        self.refresh_profiles_combo()
        self.set_status(f"Perfil salvo em: {path}")

    def load_profile(self, _w=None):
        selected = self.profile_combo.get_active_text()
        if not selected:
            self.set_status("Nenhum perfil selecionado.")
            return
        path = paths.profiles_dir() / f"{selected}.json"
        if not path.exists():
            self.set_status("Arquivo de perfil não encontrado.")
            return
        try:
            data = profiles.load_file(path)
        except Exception as exc:
            self.set_status(f"Erro ao ler o perfil: {exc}")
            return
        _known, self.profile_extra = profiles.split_extra(data)
        self.apply_values(data)
        self.generate(None)
        extra_msg = build_command(data, self.vendor).ignored_message(self.vendor)
        self.set_status(f"Perfil carregado: {path}" + (f" · {extra_msg}" if extra_msg else ""))

    def delete_profile(self, _w=None):
        selected = self.profile_combo.get_active_text()
        if not selected:
            self.set_status("Nenhum perfil selecionado para excluir.")
            return
        path = paths.profiles_dir() / f"{selected}.json"
        if not path.exists():
            self.set_status("Arquivo de perfil não encontrado.")
            self.refresh_profiles_combo()
            return
        path.unlink()
        self.refresh_profiles_combo()
        self.set_status(f"Perfil excluído: {selected}")
