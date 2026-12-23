"""Widgets reutilizáveis: Section (Expander com contador) e OptionWidget."""
import html
import shutil

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk

from .. import state

RISK_BADGES = {
    "experimental": ("experimental", "#b36b00"),
    "debug": ("debug", "#6a6a6a"),
}


def hbox(spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)


def vbox(spacing=6):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def info_label(text):
    lbl = Gtk.Label()
    lbl.set_xalign(0)
    lbl.set_line_wrap(True)
    lbl.set_text(text)
    return lbl


CARD_CSS = b"""
.gpm-card {
  border: 1px solid alpha(@theme_fg_color, 0.12);
  border-radius: 8px;
  background-color: alpha(@theme_fg_color, 0.035);
  padding: 8px 12px;
}
.gpm-card-sep { margin: 4px 0 2px 0; opacity: 0.6; }
"""
_css_installed = False


def install_css():
    """Instala (uma vez) o CSS dos cartões na tela padrão. Idempotente."""
    global _css_installed
    if _css_installed:
        return
    screen = Gdk.Screen.get_default()
    if screen is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(CARD_CSS)
    Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _css_installed = True


def section(title, child, expanded=False):
    """Seção recolhível em cartão. Retorna (card, expander); visibilidade vale para o card."""
    card = vbox(0)
    card.get_style_context().add_class("gpm-card")
    exp = Gtk.Expander()
    lbl = Gtk.Label()
    lbl.set_markup(f'<span weight="bold" size="large">{html.escape(title)}</span>')
    exp.set_label_widget(lbl)
    body = vbox(8)
    sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
    sep.get_style_context().add_class("gpm-card-sep")
    body.pack_start(sep, False, False, 0)
    body.pack_start(child, False, False, 0)
    exp.add(body)
    exp.set_expanded(expanded)
    card.pack_start(exp, False, False, 0)
    return card, exp


def _set_visible(widget, visible):
    """Mostra/oculta de forma que show_all() do pai não reexiba o que foi ocultado."""
    if visible:
        widget.set_no_show_all(False)
        widget.show_all()
    else:
        widget.hide()
        widget.set_no_show_all(True)


class OptionWidget:
    """Liga uma Option do registro a um widget Gtk. get()/set() usam o mesmo formato de valor do registro."""

    def __init__(self, opt):
        self.opt = opt
        self.row = hbox(8)
        self._callbacks = []
        kind = opt.kind
        tip = opt.tooltip or None

        if kind == "flag":
            self.check = Gtk.CheckButton(label=opt.label)
            self.row.pack_start(self.check, False, False, 0)
            self.check.connect("toggled", self._emit_changed)
        elif kind == "flag_text":
            self.check = Gtk.CheckButton(label=opt.label)
            self.row.pack_start(self.check, False, False, 0)
            if opt.value_label:
                self.row.pack_start(Gtk.Label(label=opt.value_label), False, False, 0)
            self.entry = self._make_entry(opt)
            self.row.pack_start(self.entry, False, False, 0)
            self.check.connect("toggled", self._emit_changed)
        elif kind == "multi":
            self.row = vbox(2)
            self.row.pack_start(Gtk.Label(label=opt.label, xalign=0), False, False, 0)
            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_max_children_per_line(4)
            flow.set_homogeneous(False)
            self.multi_checks = {}
            for cid, clabel in opt.choices:
                cb = Gtk.CheckButton(label=clabel)
                cb.connect("toggled", self._emit_changed)
                self.multi_checks[cid] = cb
                flow.add(cb)
            self.row.pack_start(flow, False, False, 0)
        elif kind == "choice":
            self.row.pack_start(Gtk.Label(label=opt.label), False, False, 0)
            self.combo = Gtk.ComboBoxText()
            for cid, clabel in opt.choices:
                self.combo.append(cid, clabel)
            self.combo.set_active(0)
            self.row.pack_start(self.combo, False, False, 0)
            self.combo.connect("changed", self._emit_changed)
        else:  # text / int
            self.row.pack_start(Gtk.Label(label=opt.label), False, False, 0)
            self.entry = self._make_entry(opt)
            self.row.pack_start(self.entry, opt.width == 0, opt.width == 0, 0)

        self.unavailable = False
        if opt.requires and opt.requires.startswith("bin:"):
            binary = opt.requires[4:]
            if not shutil.which(binary):
                self.unavailable = True
                tip = (tip or "") + f"\n(indisponível: '{binary}' não está instalado)"
        if tip:
            self.row.set_tooltip_text(tip)
            self._decorate_risk()

    def _make_entry(self, opt):
        entry = Gtk.Entry()
        if opt.width:
            entry.set_width_chars(opt.width)
        if opt.placeholder:
            entry.set_placeholder_text(opt.placeholder)
        entry.connect("changed", self._emit_changed)
        return entry

    def _decorate_risk(self):
        badge = RISK_BADGES.get(self.opt.risk)
        if not badge:
            return
        lbl = Gtk.Label()
        lbl.set_markup(f'<span foreground="{badge[1]}" size="small">[{badge[0]}]</span>')
        self.row.pack_end(lbl, False, False, 0)

    def _emit_changed(self, *_):
        for cb in self._callbacks:
            cb(self)

    def connect_changed(self, cb):
        self._callbacks.append(cb)

    def get(self):
        kind = self.opt.kind
        if kind == "flag":
            return self.check.get_active()
        if kind == "flag_text":
            return (self.check.get_active(), self.entry.get_text().strip())
        if kind == "choice":
            return self.combo.get_active_id() or ""
        if kind == "multi":
            return ",".join(c for c, cb in self.multi_checks.items() if cb.get_active())
        return self.entry.get_text().strip()

    def set(self, value):
        kind = self.opt.kind
        if kind == "flag":
            self.check.set_active(bool(value))
        elif kind == "flag_text":
            self.check.set_active(bool(value[0]))
            self.entry.set_text(value[1] or "")
        elif kind == "multi":
            wanted = {v for v in (value or "").split(",") if v}
            for c, cb in self.multi_checks.items():
                cb.set_active(c in wanted)
        elif kind == "choice":
            if not self.combo.set_active_id(value or ""):
                self.combo.set_active(0)
        else:
            self.entry.set_text(value or "")

    def set_state(self, visible, sensitive):
        _set_visible(self.row, visible)
        self.row.set_sensitive(sensitive and not self.unavailable)


class SectionWidget:
    """Gtk.Expander com título em negrito e contador '(N ativas)'."""

    def __init__(self, section, level=0):
        self.section = section
        self.level = level
        self.expander = Gtk.Expander()
        self.title_label = Gtk.Label()
        self.title_label.set_xalign(0)
        self.expander.set_label_widget(self.title_label)
        self.body = vbox(6)
        self.body.set_border_width(8)
        self.body.set_margin_start(12 if level else 4)
        self.expander.add(self.body)
        self.options = []      # OptionWidget diretas
        self.children = []     # SectionWidget filhas
        self.set_count(0)
        if section.info:
            self.body.pack_start(info_label(section.info), False, False, 0)

    def set_count(self, n):
        title = html.escape(self.section.title)
        size = "" if self.level else ' size="large"'
        self.title_label.set_markup(
            f'<span weight="bold"{size}>{title}</span>  <span foreground="#888888">({n} ativas)</span>'
        )

    def add_option(self, ow):
        self.options.append(ow)
        self.body.pack_start(ow.row, False, False, 0)

    def add_child(self, sw):
        self.children.append(sw)
        self.body.pack_start(sw.expander, False, False, 0)

    def set_expanded(self, value):
        self.expander.set_expanded(value)

    def set_state(self, visible, sensitive):
        _set_visible(self.expander, visible)
        self.expander.set_sensitive(sensitive)


_NO_SCROLL_TYPES = (Gtk.ComboBox, Gtk.SpinButton, Gtk.Range)
_no_scroll_installed = False


def _block_scroll(widget, _event):
    """Impede o handler de classe de tratar a roda; o evento sobe para o ScrolledWindow."""
    widget.stop_emission_by_name("scroll-event")
    return False


def _on_realize_hook(widget, *_):
    if isinstance(widget, _NO_SCROLL_TYPES) and not getattr(widget, "_gpm_no_scroll", False):
        widget._gpm_no_scroll = True
        widget.connect("scroll-event", _block_scroll)
    return True


def install_no_scroll_inputs():
    """Impede que a roda do mouse altere combos, spins e escalas. Idempotente."""
    global _no_scroll_installed
    if _no_scroll_installed:
        return
    _no_scroll_installed = True
    GObject.add_emission_hook(Gtk.Widget, "realize", _on_realize_hook)


def output_paned(content, output_box, state_key, default_h=80):
    """Paned vertical: conteúdo em cima, saída embaixo com altura ajustável e lembrada."""
    try:
        saved = int(state.get(state_key, default_h))
    except (TypeError, ValueError):
        saved = default_h
    height = max(50, min(600, saved))

    paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
    paned.set_wide_handle(True)
    paned.set_border_width(12)
    paned.pack1(content, True, False)
    paned.pack2(output_box, False, False)

    ctl = {"ready": False, "timer": 0}

    def save():
        ctl["timer"] = 0
        out_h = paned.get_allocated_height() - 2 * 12 - paned.get_position()
        state.set_key(state_key, max(50, min(600, out_h)))
        return False

    def on_position(*_):
        if not ctl["ready"]:
            return
        if ctl["timer"]:
            GLib.source_remove(ctl["timer"])
        ctl["timer"] = GLib.timeout_add(500, save)

    def on_allocate(widget, alloc):
        if alloc.height <= 1:
            return
        paned.disconnect(ctl["alloc_id"])
        paned.set_position(max(0, alloc.height - 2 * 12 - height))
        ctl["ready"] = True

    paned.connect("notify::position", on_position)
    ctl["alloc_id"] = paned.connect("size-allocate", on_allocate)
    return paned
