"""Aba Diagnóstico: gravação de sessão com log em tempo real."""
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from .. import paths
from ..diag import format as fmt
from ..diag import rules
from ..diag.config import Thresholds
from ..diag.report import fmt_duration
from ..diag.session import Session
from ..ui.widgets import hbox, vbox

MAX_LINES = 5000


class DiagnosticsTab:
    def __init__(self, set_status, context):
        self.set_status = set_status
        self.context = context
        self.session = None
        self.view_events = deque(maxlen=MAX_LINES)
        self.thresholds = Thresholds()
        self.stutters = 0
        self._last_gpu_line = 0
        self._summary_ready = False      # gravação terminou e o summary.md foi escrito
        self._summary_dialog = None
        self._summary_view = None
        self.widget = vbox(6)
        self.widget.set_border_width(10)

        bar = hbox(8)
        self.btn_start = Gtk.Button(label="● Iniciar gravação")
        self.btn_stop = Gtk.Button(label="■ Parar")
        self.btn_export = Gtk.Button(label="⇩ Exportar...")
        self.btn_summary = Gtk.Button(label="📄 Ver resumo")
        self.btn_mark = Gtk.Button(label="Marcar momento (F9)")
        self.btn_start.connect("clicked", self.on_start)
        self.btn_stop.connect("clicked", self.on_stop)
        self.btn_export.connect("clicked", self.on_export)
        self.btn_summary.connect("clicked", self.on_summary)
        self.btn_mark.connect("clicked", self.on_mark)
        self.btn_mark.set_tooltip_text(
            "Grava um evento MARK. Atalho global não é viável no Wayland: dentro do jogo use o "
            "toggle_logging do MangoHud (Shift_L+F2).")
        for b in (self.btn_start, self.btn_stop, self.btn_export, self.btn_summary, self.btn_mark):
            bar.pack_start(b, False, False, 0)
        self.counter = Gtk.Label(label="Sessão: 00:00:00 · Stutters: 0")
        bar.pack_end(self.counter, False, False, 0)
        self.widget.pack_start(bar, False, False, 0)

        self.display_label = Gtk.Label(xalign=0)
        self.widget.pack_start(self.display_label, False, False, 0)

        row = hbox(8)
        row.pack_start(Gtk.Label(label="Processo do jogo:"), False, False, 0)
        self.proc_combo = Gtk.ComboBoxText()
        self.proc_combo.append("auto", "auto (aguardando jogo)")
        self.proc_combo.set_active(0)
        self._updating_combo = False
        self._auto_label = None
        self.proc_combo.connect("changed", self.on_proc_changed)
        row.pack_start(self.proc_combo, False, False, 0)
        row.pack_start(Gtk.Label(label="Filtro:"), False, False, 6)
        self.filter_combo = Gtk.ComboBoxText()
        for fid, label in fmt.FILTERS:
            self.filter_combo.append(fid, label)
        self.filter_combo.set_active(0)
        self.filter_combo.connect("changed", lambda *_: self.rerender())
        row.pack_start(self.filter_combo, False, False, 0)
        self.warn_check = Gtk.CheckButton(label="Só avisos")
        self.warn_check.connect("toggled", lambda *_: self.rerender())
        row.pack_start(self.warn_check, False, False, 6)
        self.widget.pack_start(row, False, False, 0)

        self.textview = Gtk.TextView()
        self.textview.set_editable(False)
        self.textview.set_cursor_visible(False)
        self.textview.set_monospace(True)
        self.textview.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        buf = self.textview.get_buffer()
        buf.create_tag("stutter", foreground="#d12b2b", weight=700)
        buf.create_tag("warn", foreground="#d98200")
        buf.create_tag("info", foreground="#808080")
        buf.create_tag("mark", foreground="#2b6fd1", weight=700)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_min_content_height(280)
        self.scroll.add(self.textview)
        self.widget.pack_start(self.scroll, True, True, 0)

        self.summary_label = Gtk.Label(xalign=0)
        self.summary_label.set_line_wrap(True)
        self.widget.pack_start(self.summary_label, False, False, 0)

        exp = Gtk.Expander(label="Limiares (valem para a próxima gravação)")
        grid = Gtk.Grid(column_spacing=10, row_spacing=4)
        grid.set_border_width(6)
        for r, (label, attr, lo, hi, step, tip) in enumerate([
            ("Leitura de disco alta (MB/s):", "disk_read_mb_s", 10, 5000, 10, "Acima disso o coletor de disco emite aviso."),
            ("Stutter: fator sobre a mediana:", "stutter_factor", 1.2, 10, 0.1, "frametime > fator × mediana móvel (120 frames)."),
            ("Stutter: mínimo acima da mediana (ms):", "stutter_extra_ms", 1, 100, 1, "…e também > mediana + este valor."),
            ("Pacing irregular (desvio/mediana):", "pacing_ratio", 0.05, 2, 0.05, "Acima disso sem picos = pacing irregular."),
        ]):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, r, 1, 1)
            spin = Gtk.SpinButton.new_with_range(lo, hi, step)
            spin.set_digits(2 if step < 1 else 0)
            spin.set_value(getattr(self.thresholds, attr))
            spin.set_tooltip_text(tip)
            spin.connect("value-changed", lambda w, a=attr: setattr(self.thresholds, a, w.get_value()))
            grid.attach(spin, 1, r, 1, 1)
        exp.add(grid)
        self.widget.pack_start(exp, False, False, 0)

        self._update_buttons()
        GLib.timeout_add(200, self._drain)
        GLib.timeout_add(1000, self._tick)

    # ------------------------------------------------------------ controle
    def _update_buttons(self):
        running = bool(self.session and self.session.running)
        self.btn_start.set_sensitive(not running)
        self.btn_stop.set_sensitive(running)
        self.btn_mark.set_sensitive(running)
        self.btn_export.set_sensitive(self.session is not None)
        self.btn_summary.set_sensitive(self._summary_path() is not None)

    def _summary_path(self):
        """summary.md da sessão encerrada, ou None."""
        s = self.session
        if not (s and self._summary_ready and not s.running and s.dir):
            return None
        p = Path(s.dir) / "summary.md"
        return p if p.is_file() else None

    def on_start(self, *_):
        self._summary_ready = False
        self.session = Session(context=self.context(), thresholds=self.thresholds)
        self.view_events.clear()
        self.stutters = 0
        self._auto_label = None
        self.rerender()
        self.session.start()
        self.on_monitors_changed(self.context().get("get_monitors", lambda: [])())
        self._update_buttons()
        self.set_status(f"Gravando em {self.session.dir}")

    def on_stop(self, *_):
        s = self.session
        self.btn_stop.set_sensitive(False)
        import threading

        def work():
            s.stop()
            GLib.idle_add(self._stopped)
        threading.Thread(target=work, daemon=True).start()

    def _stopped(self):
        self._drain()
        self._summary_ready = True
        self._update_buttons()
        self.set_status(f"Gravação encerrada. Arquivos em {self.session.dir}")
        self.show_summary()
        return False

    # ------------------------------------------------------------ resumo
    def on_summary(self, *_):
        self.show_summary()

    def show_summary(self):
        """Diálogo não modal com o texto do summary.md (texto puro). Reaproveita o diálogo aberto."""
        path = self._summary_path()
        if path is None:
            return
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            self.set_status(f"Não foi possível ler o resumo: {exc}")
            return
        if self._summary_dialog is None:
            parent = self.widget.get_toplevel()
            dlg = Gtk.Dialog(title="Resumo da sessão", transient_for=parent if isinstance(parent, Gtk.Window) else None)
            dlg.set_modal(False)
            dlg.set_resizable(True)
            dlg.set_default_size(820, 640)
            view = Gtk.TextView()
            view.set_editable(False)
            view.set_monospace(True)
            view.set_wrap_mode(Gtk.WrapMode.WORD)
            sw = Gtk.ScrolledWindow()
            sw.add(view)
            dlg.get_content_area().pack_start(sw, True, True, 0)
            dlg.add_button("Copiar tudo", Gtk.ResponseType.ACCEPT)
            dlg.add_button("Abrir pasta da sessão", Gtk.ResponseType.APPLY)
            dlg.add_button("Fechar", Gtk.ResponseType.CLOSE)
            dlg.connect("response", self._on_summary_response)
            dlg.connect("destroy", self._on_summary_destroy)
            self._summary_dialog, self._summary_view = dlg, view
            dlg.show_all()
        self._summary_view.get_buffer().set_text(text)
        self._summary_dialog.present()

    def _on_summary_response(self, dlg, response):
        if response == Gtk.ResponseType.ACCEPT:
            buf = self._summary_view.get_buffer()
            text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
            clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clip.set_text(text, -1)
            clip.store()
            self.set_status("Resumo copiado para a área de transferência.")
        elif response == Gtk.ResponseType.APPLY:
            try:
                Gio.AppInfo.launch_default_for_uri(Path(self.session.dir).as_uri(), None)
            except GLib.Error as exc:
                self.set_status(f"Não foi possível abrir a pasta: {exc.message}")
        else:
            dlg.destroy()

    def _on_summary_destroy(self, *_):
        self._summary_dialog = self._summary_view = None

    def on_mark(self, *_):
        if self.session and self.session.running:
            self.session.mark("marcador manual")

    def on_export(self, *_):
        if not self.session:
            return
        dialog = Gtk.FileChooserDialog(title="Exportar diagnóstico", action=Gtk.FileChooserAction.SAVE)
        dialog.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Salvar", Gtk.ResponseType.OK)
        dialog.set_do_overwrite_confirmation(True)
        dialog.set_current_name(f"diagnostico-{datetime.now():%Y-%m-%d_%H-%M-%S}.zip")
        flt = Gtk.FileFilter()
        flt.set_name("Zip")
        flt.add_pattern("*.zip")
        dialog.add_filter(flt)
        if dialog.run() == Gtk.ResponseType.OK:
            path = dialog.get_filename()
            try:
                self.session.export(path)
                self.set_status(f"Diagnóstico exportado: {path}")
            except Exception as exc:
                self.set_status(f"Falha ao exportar: {exc}")
        dialog.destroy()

    def on_proc_changed(self, combo):
        if not self.session:
            return
        if self._updating_combo:
            return  # troca do rótulo "auto: ..." feita pelo _tick, não pelo usuário
        pid = combo.get_active_id()
        was_override = self.session.game_override is not None
        self.session.game_override = int(pid) if pid and pid.isdigit() else None
        if self.session.game_override is None and was_override:
            self.session.game_pid = None  # volta ao automático: o detector reavalia

    def on_monitors_changed(self, monitors):
        """Chamado pela aba Monitores (thread GTK). Atualiza o rótulo e alimenta o coletor j2."""
        parts, warn = [], False
        from ..display import layout as L
        for m in monitors or []:
            if m.enabled and m.current_mode:
                low = L.is_below_max(m)
                warn = warn or low
                parts.append(f"{m.connector} {m.current_mode.refresh:.0f} Hz " + ("⚠" if low else "✓"))
            else:
                parts.append(f"{m.connector} desligado")
        text = "Tela: " + "   ".join(parts)
        self.display_label.set_markup(
            f'<span foreground="#e08a00">{GLib.markup_escape_text(text)}</span>' if warn else GLib.markup_escape_text(text))
        if self.session and self.session.running:
            self.session.on_monitors(monitors)

    # ------------------------------------------------------------ view
    def _view_allows(self, ev):
        return fmt.matches(ev, self.filter_combo.get_active_id() or "all", self.warn_check.get_active())

    def _at_bottom(self):
        adj = self.scroll.get_vadjustment()
        return adj.get_value() >= adj.get_upper() - adj.get_page_size() - 24

    def _append_text(self, text, tag):
        buf = self.textview.get_buffer()
        buf.insert_with_tags_by_name(buf.get_end_iter(), text + "\n", tag)

    def _trim(self):
        buf = self.textview.get_buffer()
        extra = buf.get_line_count() - MAX_LINES - 1
        if extra > 0:
            buf.delete(buf.get_start_iter(), buf.get_iter_at_line(extra))

    def _drain(self):
        """Esvazia a fila em lote (≤ a cada 200 ms)."""
        if not self.session:
            return True
        batch = []
        try:
            while len(batch) < 500:
                batch.append(self.session.ui_queue.get_nowait())
        except Exception:
            pass
        if not batch:
            return True
        stick = self._at_bottom()
        for ev in batch:
            self.view_events.append(ev)
            if ev["level"] == "stutter":
                self.stutters += 1
            if self._view_allows(ev):
                self._append_text(*fmt.format_event(ev))
        self._trim()
        if stick:
            GLib.idle_add(self._scroll_end)
        return True

    def _scroll_end(self):
        adj = self.scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    def rerender(self):
        self.textview.get_buffer().set_text("")
        for ev in self.view_events:
            if self._view_allows(ev):
                self._append_text(*fmt.format_event(ev))
        GLib.idle_add(self._scroll_end)

    def _tick(self):
        s = self.session
        if not s:
            return True
        end = s.ended or time.time()
        self.counter.set_text(f"Sessão: {fmt_duration(end - s.started)} · Stutters: {self.stutters}")
        if s.running:
            # lista de processos candidatos (a cada tick, barato)
            label = f"auto: {s.game_name} (pid {s.game_pid})"
            if s.game_pid and self.proc_combo.get_active_id() == "auto" and label != self._auto_label:
                self._auto_label = label
                self._updating_combo = True
                try:
                    self.proc_combo.remove(0)
                    self.proc_combo.insert(0, "auto", label)
                    self.proc_combo.set_active(0)
                finally:
                    self._updating_combo = False
            if time.monotonic() - self._last_gpu_line >= 5 and self.filter_combo.get_active_id() in ("all", "gpu"):
                self._last_gpu_line = time.monotonic()
                g = s.latest.get("gpu", {})
                if g and not self.warn_check.get_active():
                    parts = [f"sclk {g.get('sclk')} MHz", f"busy {g.get('busy')}%",
                             f"VRAM {g.get('vram_used_mb', 0) / 1024:.1f}/{g.get('vram_total_mb', 0) / 1024:.1f} GB"]
                    if g.get("gtt_mb") is not None:
                        parts.append(f"GTT {g['gtt_mb'] / 1024:.1f} GB")
                    if g.get("pstate"):
                        parts.append(g["pstate"])
                    temp = g.get("gpu_temp_c", g.get("junction_c"))
                    if temp is not None:
                        parts.append(f"{temp:.0f}°C")
                    self._append_text(f"{time.strftime('%H:%M:%S')} GPU    " + "  ".join(parts), "info")
        self._update_summary()
        self._update_buttons()
        return True

    def _update_summary(self):
        s = self.session
        st = getattr(s, "frame_stats", None)
        if not st:
            return
        stutters = [e for e in s.events if e["level"] == "stutter"]
        ranking = rules.top_cause(stutters)
        top = f" · Top causa: {ranking[0][0]} ({ranking[0][1]} de {len(stutters)})" if ranking else ""
        self.summary_label.set_text(
            f"Resumo ao vivo: p50 {st['p50']:.1f} ms · p99 {st['p99']:.1f} ms · 1% low {st['low1_fps']:.0f} fps · "
            f"0.1% low {st['low01_fps']:.0f} fps · stutters/min {st.get('stutters_min', 0)}{top}")
