"""Aba Monitores: diagrama (cairo) + liga/desliga + taxa de atualização, via backend de display."""
import os

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo

from .. import state
from ..display import layout as L
from ..display.base import DisplayError
from ..display.detect import detect_backend
from ..ui.widgets import hbox, info_label, vbox

MARGIN = 16
AREA_H = 230


def fmt_hz(r: float) -> str:
    return f"{round(r)} Hz" if abs(r - round(r)) < 0.06 else f"{r:.1f} Hz"


class MonitorsTab:
    def __init__(self, set_status):
        self.set_status = set_status
        self.widget = vbox(8)
        self.widget.set_border_width(12)
        self.backend, self.unsupported = detect_backend()
        self.monitors = []
        self.layout_mode = 2
        self.selected = None
        self._busy = False
        self._refresh_pending = False
        self.listeners = []   # callbacks(monitors) chamados a cada releitura (usado pelo Diagnóstico)

        if self.backend is None:
            self.widget.pack_start(info_label(self.unsupported), False, False, 0)
            return

        session = (os.environ.get("XDG_SESSION_TYPE") or "?").capitalize()
        self.title = Gtk.Label(xalign=0)
        self.title.set_markup(f"<b>Monitores</b> (backend: {self.backend.name} · {session})")
        self.widget.pack_start(self.title, False, False, 0)

        self.area = Gtk.DrawingArea()
        self.area.set_size_request(-1, AREA_H)
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.area.connect("draw", self.on_draw)
        self.area.connect("button-press-event", self.on_click)
        self.area.connect("size-allocate", lambda *_: self._place_controls())
        self.widget.pack_start(self.area, False, False, 0)

        self.fixed = Gtk.Fixed()
        self.fixed.set_size_request(-1, 150)
        self.widget.pack_start(self.fixed, False, False, 0)

        row = hbox(8)
        for label, cb, tip in [
            ("Atualizar", lambda *_: self.refresh(), "Relê o estado atual dos monitores"),
            ("Definir como principal", self.on_set_primary, "Torna o monitor selecionado o principal"),
            ("Modo jogo: só o principal", self.on_game_mode, "Desliga os outros e põe o principal na maior taxa"),
            ("Restaurar todos", self.on_restore_all, "Religa os monitores desligados e volta às taxas anteriores"),
        ]:
            b = Gtk.Button(label=label)
            b.set_tooltip_text(tip)
            b.connect("clicked", cb)
            row.pack_start(b, False, False, 0)
        self.persist_check = Gtk.CheckButton(label="Salvar permanentemente")
        self.persist_check.set_tooltip_text(
            "Desmarcado: a configuração é temporária (volta ao normal no próximo login). Marcado: persiste.")
        row.pack_end(self.persist_check, False, False, 0)
        self.widget.pack_start(row, False, False, 0)

        self.backend.subscribe_changes(self._on_backend_changed)
        self.refresh()

    # ------------------------------------------------------------ estado
    def _saved(self) -> dict:
        return state.get("monitor_layouts", {})

    def _save_snapshots(self):
        saved = self._saved()
        changed = False
        for m in self.monitors:
            if m.enabled:
                snap = L.snapshot(m)
                if saved.get(m.key) != snap:
                    saved[m.key] = snap
                    changed = True
        if changed:
            state.set_key("monitor_layouts", saved)

    def _on_backend_changed(self):
        if not self._refresh_pending:
            self._refresh_pending = True
            GLib.timeout_add(200, self._deferred_refresh)

    def _deferred_refresh(self):
        self._refresh_pending = False
        self.refresh()
        return False

    def refresh(self):
        if self.backend is None:
            return
        try:
            self.monitors = self.backend.list_monitors()
            self.layout_mode = self.backend.layout_mode
        except DisplayError as exc:
            self.set_status(f"Monitores: {exc}")
            return
        if self.selected not in [m.key for m in self.monitors]:
            self.selected = next((m.key for m in self.monitors if m.primary), None)
        self._save_snapshots()
        self._rebuild_controls()
        self.area.queue_draw()
        for cb in list(self.listeners):
            cb(self.monitors)

    def summary(self) -> str:
        parts = []
        for m in self.monitors:
            parts.append(f"{m.connector} {fmt_hz(m.current_mode.refresh)}" if m.enabled and m.current_mode
                         else f"{m.connector} desligado")
        return " · ".join(parts)

    # ------------------------------------------------------------ aplicar
    def apply_layout(self, new_layout, what):
        try:
            self.backend.apply(new_layout, self.persist_check.get_active())
        except DisplayError as exc:
            self.set_status(f"Monitores: {exc}")
            self.refresh()
            return False
        self.refresh()  # estado real, sem presumir sucesso
        self.set_status(f"{what}. Resultado real: {self.summary()}")
        return True

    def _snap_for(self, key):
        return self._saved().get(key)

    def on_toggle(self, key, want):
        if self._busy:
            return
        try:
            if want:
                new = L.enable(self.monitors, key, self._snap_for(key), self.layout_mode)
            else:
                m = next(x for x in self.monitors if x.key == key)
                saved = self._saved()
                saved[key] = L.snapshot(m)
                state.set_key("monitor_layouts", saved)
                new = L.disable(self.monitors, key, self.layout_mode)
        except DisplayError as exc:
            self.set_status(f"Monitores: {exc}")
            GLib.idle_add(self.refresh)
            return
        self.apply_layout(new, "Monitor " + ("ligado" if want else "desligado"))

    def on_mode(self, key, mode_id):
        if self._busy or not mode_id:
            return
        try:
            new = L.set_mode(self.monitors, key, mode_id, self.layout_mode)
        except DisplayError as exc:
            self.set_status(f"Monitores: {exc}")
            return
        self.apply_layout(new, "Taxa alterada")

    def on_set_primary(self, *_):
        if not self.selected:
            return
        try:
            new = L.set_primary(self.monitors, self.selected)
        except DisplayError as exc:
            self.set_status(f"Monitores: {exc}")
            return
        self.apply_layout(new, "Monitor principal definido")

    def on_game_mode(self, *_):
        try:
            new, saved_all = L.game_mode(self.monitors, self.layout_mode)
        except DisplayError as exc:
            self.set_status(f"Monitores: {exc}")
            return
        state.set_key("monitor_game_restore", saved_all)
        self.apply_layout(new, "Modo jogo")

    def on_restore_all(self, *_):
        saved = state.get("monitor_game_restore") or self._saved()
        new = [m.copy() for m in self.monitors]
        try:
            for m in list(new):
                if not m.enabled:
                    new = L.enable(new, m.key, saved.get(m.key), self.layout_mode)
            for m in new:
                snap = saved.get(m.key)
                if snap and snap.get("mode_id") and any(x.id == snap["mode_id"] for x in m.modes):
                    new = L.set_mode(new, m.key, snap["mode_id"], self.layout_mode)
        except DisplayError as exc:
            self.set_status(f"Monitores: {exc}")
            return
        if self.apply_layout(new, "Monitores restaurados"):
            state.set_key("monitor_game_restore", {})

    # ------------------------------------------------------------ geometria
    def _preview(self):
        return L.preview_all_enabled(self.monitors, self._saved(), self.layout_mode)

    def _transform(self, width, height):
        prev = self._preview()
        rects = {}
        for m in prev:
            w, h = m.size(self.layout_mode)
            rects[m.key] = (m.x, m.y, w, h)
        if not rects:
            return {}, 1.0, 0, 0
        x0 = min(r[0] for r in rects.values())
        y0 = min(r[1] for r in rects.values())
        x1 = max(r[0] + r[2] for r in rects.values())
        y1 = max(r[1] + r[3] for r in rects.values())
        bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
        s = min((width - 2 * MARGIN) / bw, (height - 2 * MARGIN) / bh)
        ox = (width - bw * s) / 2 - x0 * s
        oy = (height - bh * s) / 2 - y0 * s
        return rects, s, ox, oy

    def _screen_rect(self, r, s, ox, oy):
        return (ox + r[0] * s, oy + r[1] * s, r[2] * s, r[3] * s)

    # ------------------------------------------------------------ desenho
    def on_draw(self, area, cr):
        width, height = area.get_allocated_width(), area.get_allocated_height()
        rects, s, ox, oy = self._transform(width, height)
        ctx = area.get_style_context()
        fg = ctx.get_color(Gtk.StateFlags.NORMAL)
        for m in self.monitors:
            r = rects.get(m.key)
            if not r:
                continue
            x, y, w, h = self._screen_rect(r, s, ox, oy)
            cr.save()
            if m.enabled:
                cr.set_source_rgba(0.20, 0.42, 0.72, 0.85)
                cr.rectangle(x, y, w, h)
                cr.fill_preserve()
                cr.set_dash([])
            else:
                cr.set_source_rgba(0.5, 0.5, 0.5, 0.18)
                cr.rectangle(x, y, w, h)
                cr.fill_preserve()
                cr.set_dash([6, 4])
            if m.key == self.selected:
                cr.set_source_rgba(0.95, 0.75, 0.1, 1)
                cr.set_line_width(3)
            else:
                cr.set_source_rgba(0.5, 0.5, 0.5, 1)
                cr.set_line_width(1.5)
            cr.stroke()
            cr.restore()

            lines = [(m.connector + ("  ★" if m.primary else ""), True), (m.display_name, False)]
            if m.enabled and m.current_mode:
                mode = m.current_mode
                lines.append((f"{mode.width}x{mode.height} @ {fmt_hz(mode.refresh)}" + ("  ⚠" if L.is_below_max(m) else ""), False))
            else:
                lines.append(("desligado", False))
            if m.enabled:
                cr.set_source_rgba(1, 1, 1, 1)
            else:
                cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.7)
            total = len(lines) * 18
            ty = y + (h - total) / 2
            for text, bold in lines:
                layout = PangoCairo.create_layout(cr)
                layout.set_font_description(Pango.FontDescription("Sans %s %d" % ("Bold" if bold else "", 11 if bold else 9)))
                layout.set_text(text, -1)
                tw = layout.get_pixel_size()[0]
                cr.move_to(x + (w - tw) / 2, ty)
                PangoCairo.show_layout(cr, layout)
                ty += 18
        return False

    def on_click(self, area, event):
        rects, s, ox, oy = self._transform(area.get_allocated_width(), area.get_allocated_height())
        for key, r in rects.items():
            x, y, w, h = self._screen_rect(r, s, ox, oy)
            if x <= event.x <= x + w and y <= event.y <= y + h:
                self.selected = key
                self.area.queue_draw()
                break
        return True

    # ------------------------------------------------------------ controles por monitor
    def _rebuild_controls(self):
        for child in self.fixed.get_children():
            self.fixed.remove(child)
        self.control_boxes = {}
        self._busy = True
        for m in self.monitors:
            box = vbox(3)
            head = Gtk.Label(xalign=0.5)
            head.set_markup(f"<b>{m.connector}</b>")
            box.pack_start(head, False, False, 0)

            row = hbox(6)
            row.set_halign(Gtk.Align.CENTER)
            sw = Gtk.Switch()
            sw.set_active(m.enabled)
            sw.set_tooltip_text("Ligar/desligar este monitor")
            sw.connect("notify::active", lambda w, _p, key=m.key: self.on_toggle(key, w.get_active()))
            row.pack_start(sw, False, False, 0)

            if m.enabled and m.current_mode:
                combo = Gtk.ComboBoxText()
                modes = L.modes_same_resolution(m)
                labels = [fmt_hz(x.refresh) for x in modes]
                for mode, label in zip(modes, labels):
                    combo.append(mode.id, label if labels.count(label) == 1 else f"{mode.refresh:.3f} Hz")
                combo.set_active_id(m.current_mode.id)
                combo.set_tooltip_text("Taxa de atualização (aplica o modo exato)")
                combo.connect("changed", lambda w, key=m.key: self.on_mode(key, w.get_active_id()))
                row.pack_start(combo, False, False, 0)
            box.pack_start(row, False, False, 0)

            status = Gtk.Label()
            if m.enabled and m.current_mode:
                best = L.max_refresh_mode(m)
                text = f"Agora: {fmt_hz(m.current_mode.refresh)} · máx. {fmt_hz(best.refresh)}"
                if L.is_below_max(m):
                    status.set_markup(f'<span foreground="#e08a00">⚠ {text}</span>')
                    box.pack_start(status, False, False, 0)
                    btn = Gtk.Button(label=f"Usar {fmt_hz(best.refresh)}")
                    btn.connect("clicked", lambda _b, key=m.key, mid=best.id: self.on_mode(key, mid))
                    box.pack_start(btn, False, False, 0)
                else:
                    status.set_text(text)
                    box.pack_start(status, False, False, 0)
            else:
                status.set_text("Desligado")
                box.pack_start(status, False, False, 0)

            box.show_all()
            self.fixed.put(box, 0, 0)
            self.control_boxes[m.key] = box
        self._busy = False
        GLib.idle_add(self._place_controls)

    def _place_controls(self):
        if not getattr(self, "control_boxes", None):
            return False
        width = self.area.get_allocated_width()
        rects, s, ox, oy = self._transform(width, AREA_H)
        for key, box in self.control_boxes.items():
            r = rects.get(key)
            if not r:
                continue
            x, _y, w, _h = self._screen_rect(r, s, ox, oy)
            bw = box.get_preferred_width()[1]
            self.fixed.move(box, max(0, int(x + w / 2 - bw / 2)), 0)
        return False
