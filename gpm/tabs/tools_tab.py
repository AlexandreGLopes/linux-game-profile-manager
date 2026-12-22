"""Aba Ferramentas: verificação e instalação (apt via pkexec) das dependências."""
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

from ..tools import deps
from ..ui.widgets import hbox, vbox

OK_ICON, MISSING_ICON = "✅", "❌"


class ToolsTab:
    def __init__(self, set_status, get_vendor=lambda: None):
        self.set_status = set_status
        self.get_vendor = get_vendor   # fabricante ativo: só as ferramentas dele (e as gerais) aparecem
        self.widget = vbox(8)
        self.widget.set_border_width(12)
        self.apt_ok = {}   # tool.id -> instalável via apt? (preenchido em thread)
        self.busy = False

        title = Gtk.Label(xalign=0)
        title.set_markup("<b>Ferramentas</b>")
        self.widget.pack_start(title, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(260)
        self.list_box = vbox(6)
        scroll.add(self.list_box)
        self.widget.pack_start(scroll, True, True, 0)

        row = hbox(8)
        self.btn_all = Gtk.Button(label="Instalar todas as que faltam (apt)")
        self.btn_all.connect("clicked", lambda *_: self.install(deps.missing(vendor=self.get_vendor())))
        self.btn_rec = Gtk.Button(label="Instalar recomendadas")
        self.btn_rec.connect("clicked", lambda *_: self.install(
            deps.missing({deps.REQUIRED, deps.RECOMMENDED}, vendor=self.get_vendor())))
        btn_check = Gtk.Button(label="Reverificar")
        btn_check.connect("clicked", lambda *_: self.refresh())
        for b in (self.btn_all, self.btn_rec, btn_check):
            row.pack_start(b, False, False, 0)
        self.widget.pack_start(row, False, False, 0)

        self.output = Gtk.TextView()
        self.output.set_editable(False)
        self.output.set_cursor_visible(False)
        self.output.set_monospace(True)
        out_scroll = Gtk.ScrolledWindow()
        out_scroll.set_min_content_height(140)
        out_scroll.add(self.output)
        self.out_scroll = out_scroll
        self.widget.pack_start(out_scroll, False, False, 0)

        self.refresh()
        threading.Thread(target=self._probe_apt, daemon=True).start()

    def _probe_apt(self):
        for t in deps.CATALOG:
            if t.apt:
                self.apt_ok[t.id] = all(deps.apt_candidate(p) for p in t.apt)
        GLib.idle_add(self.refresh)

    # ------------------------------------------------------------ lista
    def refresh(self):
        for c in self.list_box.get_children():
            self.list_box.remove(c)
        for t in deps.catalog_for(self.get_vendor()):
            present = deps.status(t)
            row = hbox(10)
            row.pack_start(Gtk.Label(label=OK_ICON if present else MISSING_ICON), False, False, 0)
            info = vbox(1)
            name = Gtk.Label(xalign=0)
            name.set_markup(f"<b>{GLib.markup_escape_text(t.label)}</b>  <span foreground='#888888'>({t.level})</span>")
            why = Gtk.Label(label=f"{t.why}  Usada em: {', '.join(t.needed_by)}", xalign=0)
            why.set_line_wrap(True)
            info.pack_start(name, False, False, 0)
            info.pack_start(why, False, False, 0)
            row.pack_start(info, True, True, 0)
            btn = self._row_button(t, present)
            if btn:
                row.pack_end(btn, False, False, 0)
            self.list_box.pack_start(row, False, False, 0)
        self.list_box.show_all()
        self._update_footer()
        return False

    def _row_button(self, t, present):
        if present:
            return None
        if t.apt and self.apt_ok.get(t.id, True):
            b = Gtk.Button(label="Instalar")
            b.connect("clicked", lambda *_: self.install([t]))
            b.set_sensitive(not self.busy)
            return b
        if t.manual_url or (t.apt and not self.apt_ok.get(t.id, True)):
            url = t.manual_url or ""
            b = Gtk.Button(label="Abrir página")
            b.set_tooltip_text("Instalação manual (nunca baixamos .deb automaticamente)")
            b.set_sensitive(bool(url))
            b.connect("clicked", lambda *_: Gio.AppInfo.launch_default_for_uri(url, None))
            return b
        if t.note:
            lbl = Gtk.Label(label=t.note)
            return lbl
        return None

    def _update_footer(self):
        vendor = self.get_vendor()
        pend_all = [t for t in deps.missing(vendor=vendor) if t.apt and self.apt_ok.get(t.id, True)]
        pend_rec = [t for t in deps.missing({deps.REQUIRED, deps.RECOMMENDED}, vendor=vendor)
                    if t.apt and self.apt_ok.get(t.id, True)]
        self.btn_all.set_sensitive(bool(pend_all) and not self.busy)
        self.btn_rec.set_sensitive(bool(pend_rec) and not self.busy)

    # ------------------------------------------------------------ instalação
    def _append(self, text):
        buf = self.output.get_buffer()
        buf.insert(buf.get_end_iter(), text + "\n")
        adj = self.out_scroll.get_vadjustment()
        adj.set_value(adj.get_upper())
        return False

    def install(self, tools):
        ok, manual = deps.installable(tools, candidate_fn=lambda p: self.apt_ok.get(self._owner(p), True))
        cmd = deps.apt_command(ok)
        if not cmd:
            self.set_status("Nada para instalar via apt (itens manuais: use 'Abrir página').")
            return
        self.busy = True
        self._update_footer()
        self.output.get_buffer().set_text("$ " + " ".join(cmd) + "\n")
        self.set_status("Instalando… (o pkexec vai pedir a senha)")

        def work():
            rc = deps.run_streaming(cmd, lambda line: GLib.idle_add(self._append, line))
            GLib.idle_add(self._install_done, rc)
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _owner(pkg):
        for t in deps.CATALOG:
            if t.apt and pkg in t.apt:
                return t.id
        return ""

    def _install_done(self, rc):
        self.busy = False
        self._append(f"\nConcluído (código {rc}).")
        self.set_status("Instalação concluída." if rc == 0 else f"Instalação falhou (código {rc}).")
        self.refresh()
        return False
