"""Backend X11 (não-GNOME) via xrandr."""
import re
import subprocess

from .base import DisplayError, Mode, Monitor

_OUT_RE = re.compile(r"^(\S+) (connected|disconnected)(?: (primary))?(?: (\d+)x(\d+)\+(\d+)\+(\d+))?")
_MODE_RE = re.compile(r"^\s+(\d+)x(\d+)i?\s+(.*)$")


def parse_xrandr(text: str):
    """Parser puro de `xrandr --query`."""
    monitors, cur = [], None
    for line in text.splitlines():
        m = _OUT_RE.match(line)
        if m and not line.startswith(" "):
            if m.group(2) != "connected":
                cur = None
                continue
            cur = Monitor(connector=m.group(1), display_name=m.group(1), enabled=m.group(4) is not None,
                          primary=bool(m.group(3)))
            if m.group(4):
                cur.x, cur.y = int(m.group(6)), int(m.group(7))
            monitors.append(cur)
            continue
        if cur is None:
            continue
        mm = _MODE_RE.match(line)
        if not mm:
            continue
        w, h = int(mm.group(1)), int(mm.group(2))
        first = True
        for tok in mm.group(3).split():
            rm = re.match(r"^(\d+(?:\.\d+)?)([*+]*)$", tok)
            if not rm:
                continue
            rate = float(rm.group(1))
            mode = Mode(id=f"{w}x{h}@{rate:.2f}", width=w, height=h, refresh=rate,
                        preferred="+" in rm.group(2), current="*" in rm.group(2))
            cur.modes.append(mode)
            if mode.current:
                cur.current_mode = mode
            first = False
    return monitors


class XrandrBackend:
    name = "xrandr (X11)"

    def list_monitors(self):
        try:
            out = subprocess.run(["xrandr", "--query"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise DisplayError(f"xrandr falhou: {exc}")
        return parse_xrandr(out)

    @property
    def layout_mode(self):
        return 2

    def apply(self, layout, persistent):
        cmd = ["xrandr"]
        for m in layout:
            cmd += ["--output", m.connector]
            if not m.enabled:
                cmd += ["--off"]
                continue
            cmd += ["--mode", f"{m.current_mode.width}x{m.current_mode.height}",
                    "--rate", f"{m.current_mode.refresh:.2f}", "--pos", f"{m.x}x{m.y}"]
            if m.primary:
                cmd += ["--primary"]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            raise DisplayError(res.stderr.strip() or "xrandr retornou erro.")

    def subscribe_changes(self, callback):
        pass  # sem sinal no X11 simples; a UI tem o botão Atualizar
