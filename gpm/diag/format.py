"""Formatação e filtro de eventos para a view. Puro (sem Gtk)."""
import time

FILTERS = [
    ("all", "Tudo"), ("stutter", "Stutter"), ("gpu", "GPU"), ("cpu", "CPU"), ("memio", "Memória / IO"),
    ("kernel", "Kernel"), ("proc", "Processos"), ("mark", "Marcas"),
]
_SRC = {"gpu": {"gpu"}, "cpu": {"cpu"}, "memio": {"mem", "disk", "psi"}, "kernel": {"kernel"},
        "proc": {"proc", "game"}}


def matches(ev, flt, only_warn=False):
    if only_warn and ev["level"] == "info":
        return False
    if flt == "all":
        return True
    if flt == "stutter":
        return ev["level"] == "stutter"
    if flt == "mark":
        return ev["level"] == "mark"
    return ev["src"] in _SRC.get(flt, set())


def format_event(ev):
    """-> (texto, tag) onde tag ∈ stutter|warn|info|mark."""
    ts = time.strftime("%H:%M:%S", time.localtime(ev["t"])) + f".{int(ev['t'] % 1 * 1000):03d}"
    level = ev["level"]
    label = {"stutter": "STUTTER", "warn": "WARN", "mark": "MARK"}.get(level, "INFO")
    src = f"({ev['src']})" if level in ("warn", "info") else ""
    text = f"{ts} {label}{src}  {ev['msg']}"
    causes = ev.get("data", {}).get("context")
    if causes:
        text += f"\n             ↳ {causes}"
    return text, level if level in ("stutter", "warn", "mark") else "info"
