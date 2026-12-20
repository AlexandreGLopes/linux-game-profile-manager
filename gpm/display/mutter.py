"""Backend GNOME (Mutter) via D-Bus: funciona em Wayland e X11."""
from gi.repository import Gio, GLib

from .base import DisplayError, DisplayState, Mode, Monitor
from .layout import normalize_layout

BUS = "org.gnome.Mutter.DisplayConfig"
PATH = "/org/gnome/Mutter/DisplayConfig"


def parse_state(raw) -> DisplayState:
    """Converte o resultado desempacotado de GetCurrentState (puro, testável)."""
    serial, monitors_raw, logical_raw, props = raw
    layout_mode = int(props.get("layout-mode", 1))
    can_change = bool(props.get("supports-changing-layout-mode", False))

    placement = {}
    for (x, y, scale, transform, primary, specs, _p) in logical_raw:
        for spec in specs:
            placement[spec[0]] = (x, y, scale, transform, primary)

    monitors = []
    for (spec, modes_raw, mprops) in monitors_raw:
        connector, vendor, product, mserial = spec
        modes, current = [], None
        for (mid, w, h, refresh, _pref_scale, scales, mmprops) in modes_raw:
            mode = Mode(
                id=mid, width=w, height=h, refresh=float(refresh),
                preferred=bool(mmprops.get("is-preferred", False)),
                current=bool(mmprops.get("is-current", False)),
                scales=list(scales),
            )
            modes.append(mode)
            if mode.current:
                current = mode
        mon = Monitor(
            connector=connector, vendor=vendor, product=product, serial=mserial,
            display_name=str(mprops.get("display-name", connector)),
            modes=modes, current_mode=current,
        )
        if connector in placement:
            mon.enabled = True
            mon.x, mon.y, mon.scale, mon.transform, mon.primary = placement[connector]
        else:
            mon.enabled = False
        monitors.append(mon)
    return DisplayState(int(serial), layout_mode, can_change, monitors)


def build_apply_payload(monitors, layout_mode):
    """Lista de logical monitors para ApplyMonitorsConfig: [(x,y,scale,transform,primary,[(conn,mode_id,{})])]."""
    lms = []
    for m in normalize_layout(monitors, layout_mode):
        if not m.enabled:
            continue
        if m.current_mode is None:
            raise DisplayError(f"{m.connector} está sem modo definido.")
        lms.append((m.x, m.y, float(m.scale), int(m.transform), bool(m.primary),
                    [(m.connector, m.current_mode.id, {})]))
    if not lms:
        raise DisplayError("Pelo menos um monitor precisa ficar ligado.")
    if not any(lm[4] for lm in lms):
        x, y, s, t, _p, mons = lms[0]
        lms[0] = (x, y, s, t, True, mons)
    return lms


class MutterBackend:
    name = "GNOME/Mutter"

    def __init__(self):
        try:
            self.proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None, BUS, PATH, BUS, None)
        except GLib.Error as exc:
            raise DisplayError(f"Não consegui falar com o Mutter: {exc.message}")
        self._callbacks = []
        self.state = None

    def _get_state(self) -> DisplayState:
        try:
            raw = self.proxy.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, 3000, None).unpack()
        except GLib.Error as exc:
            raise DisplayError(f"GetCurrentState falhou: {exc.message}")
        self.state = parse_state(raw)
        return self.state

    def list_monitors(self):
        return self._get_state().monitors

    @property
    def layout_mode(self):
        return (self.state or self._get_state()).layout_mode

    def apply(self, layout, persistent):
        state = self._get_state()  # serial atual
        lms = build_apply_payload(layout, state.layout_mode)
        props = {}
        if state.can_change_layout_mode:
            props["layout-mode"] = GLib.Variant("u", state.layout_mode)
        sig = "(uua(iiduba(ssa{sv}))a{sv})"
        for method in (0, 2 if persistent else 1):  # 0 = verify antes
            args = GLib.Variant(sig, (state.serial, method, lms, props))
            try:
                self.proxy.call_sync("ApplyMonitorsConfig", args, Gio.DBusCallFlags.NONE, 8000, None)
            except GLib.Error as exc:
                raise DisplayError(
                    ("O Mutter recusou a configuração: " if method == 0 else "Falha ao aplicar: ") + exc.message)

    def subscribe_changes(self, callback):
        self._callbacks.append(callback)
        if len(self._callbacks) == 1:
            self.proxy.connect("g-signal", self._on_signal)

    def _on_signal(self, _proxy, _sender, signal_name, _params):
        if signal_name == "MonitorsChanged":
            for cb in list(self._callbacks):
                cb()
