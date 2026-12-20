"""Operações PURAS sobre o layout de monitores (normalização, ligar/desligar, taxas). Sem Gtk."""
from typing import Dict, List, Optional

from .base import DisplayError, Monitor, Mode


# ---------------------------------------------------------------- geometria
def _rect(m: Monitor, layout_mode=2):
    w, h = m.size(layout_mode)
    return (m.x, m.y, m.x + w, m.y + h)


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _touching(a, b) -> bool:
    horiz = (a[2] == b[0] or b[2] == a[0]) and min(a[3], b[3]) > max(a[1], b[1])
    vert = (a[3] == b[1] or b[3] == a[1]) and min(a[2], b[2]) > max(a[0], b[0])
    return horiz or vert


def is_valid_layout(monitors: List[Monitor], layout_mode=2) -> bool:
    """Sem sobreposição e todos conectados por bordas (exigência do Mutter)."""
    en = [m for m in monitors if m.enabled]
    rects = [_rect(m, layout_mode) for m in en]
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if _overlap(a, b):
                return False
    if len(rects) <= 1:
        return True
    seen, todo = {0}, [0]
    while todo:
        i = todo.pop()
        for j in range(len(rects)):
            if j not in seen and _touching(rects[i], rects[j]):
                seen.add(j)
                todo.append(j)
    return len(seen) == len(rects)


def normalize_layout(monitors: List[Monitor], layout_mode=2) -> List[Monitor]:
    """Desloca os monitores ligados para min x = min y = 0. Retorna cópias."""
    out = [m.copy() for m in monitors]
    en = [m for m in out if m.enabled]
    if not en:
        return out
    dx, dy = min(m.x for m in en), min(m.y for m in en)
    for m in en:
        m.x -= dx
        m.y -= dy
    return out


# ---------------------------------------------------------------- ligar/desligar
def snapshot(m: Monitor) -> dict:
    """O que guardamos de um monitor para poder religá-lo igual."""
    return {
        "x": m.x, "y": m.y, "scale": m.scale, "transform": m.transform,
        "mode_id": m.current_mode.id if m.current_mode else None,
        "primary": m.primary,
    }


def _find(monitors, key) -> Monitor:
    for m in monitors:
        if m.key == key:
            return m
    raise DisplayError(f"Monitor não encontrado: {key}")


def _mode_by_id(m: Monitor, mode_id) -> Optional[Mode]:
    for mode in m.modes:
        if mode.id == mode_id:
            return mode
    return None


def preferred_mode(m: Monitor) -> Optional[Mode]:
    for mode in m.modes:
        if mode.preferred:
            return mode
    return m.modes[0] if m.modes else None


def disable(monitors: List[Monitor], key: str, layout_mode=2) -> List[Monitor]:
    out = [m.copy() for m in monitors]
    target = _find(out, key)
    if sum(1 for m in out if m.enabled) <= 1 and target.enabled:
        raise DisplayError("Não é possível desligar o único monitor ativo.")
    if not target.enabled:
        return out
    target.enabled = False
    if target.primary:
        target.primary = False
        nxt = next(m for m in out if m.enabled)
        nxt.primary = True
    return normalize_layout(out, layout_mode)


def enable(monitors: List[Monitor], key: str, saved: Optional[dict] = None, layout_mode=2) -> List[Monitor]:
    """Liga o monitor usando o estado salvo (posição/modo/escala). Sem estado: modo preferido, à esquerda do principal."""
    out = [m.copy() for m in monitors]
    target = _find(out, key)
    if target.enabled:
        return out
    saved = saved or {}
    mode = _mode_by_id(target, saved.get("mode_id")) or preferred_mode(target)
    if mode is None:
        raise DisplayError(f"{target.connector} não tem modos disponíveis.")
    target.current_mode = mode
    target.scale = saved.get("scale", 1.0)
    target.transform = saved.get("transform", 0)
    target.enabled = True
    others = [m for m in out if m.enabled and m is not target]
    w, h = target.size(layout_mode)

    if not others:
        target.x = target.y = 0
        target.primary = True
        return out

    primary = next((m for m in others if m.primary), others[0])
    if "x" in saved:
        target.x, target.y = saved["x"], saved["y"]
        rect = _rect(target, layout_mode)
        if any(_overlap(rect, _rect(o, layout_mode)) for o in others):
            min_other_x = min(o.x for o in others)
            if target.x <= min_other_x:
                # estava à esquerda: empurra os outros para a direita
                shift = target.x + w - min_other_x
                for o in others:
                    o.x += shift
            else:
                max_right = max(_rect(o, layout_mode)[2] for o in others)
                target.x = max_right
    else:
        target.x, target.y = primary.x - w, primary.y

    if not is_valid_layout(out, layout_mode):
        # estado salvo inconsistente: encosta à esquerda do principal
        target.x, target.y = primary.x - w, primary.y
    target.primary = False
    return normalize_layout(out, layout_mode)


# ---------------------------------------------------------------- modos / taxa
def modes_same_resolution(m: Monitor, ref: Optional[Mode] = None) -> List[Mode]:
    ref = ref or m.current_mode
    if ref is None:
        return []
    modes = [x for x in m.modes if x.width == ref.width and x.height == ref.height]
    return sorted(modes, key=lambda x: -x.refresh)


def max_refresh_mode(m: Monitor, ref: Optional[Mode] = None) -> Optional[Mode]:
    modes = modes_same_resolution(m, ref)
    return modes[0] if modes else None


def is_below_max(m: Monitor) -> bool:
    best = max_refresh_mode(m)
    return bool(m.enabled and m.current_mode and best and best.refresh - m.current_mode.refresh > 1.0)


def set_mode(monitors: List[Monitor], key: str, mode_id: str, layout_mode=2) -> List[Monitor]:
    out = [m.copy() for m in monitors]
    target = _find(out, key)
    mode = _mode_by_id(target, mode_id)
    if mode is None:
        raise DisplayError(f"Modo inexistente: {mode_id}")
    target.current_mode = mode
    return normalize_layout(out, layout_mode)


def set_primary(monitors: List[Monitor], key: str) -> List[Monitor]:
    out = [m.copy() for m in monitors]
    target = _find(out, key)
    if not target.enabled:
        raise DisplayError("Só um monitor ligado pode ser o principal.")
    for m in out:
        m.primary = m is target
    return out


def game_mode(monitors: List[Monitor], layout_mode=2):
    """Desliga todos menos o principal e põe o principal na maior taxa.

    Retorna (novo_layout, {key: snapshot dos desligados}, snapshot_do_principal_antes).
    """
    out = [m.copy() for m in monitors]
    primary = next((m for m in out if m.enabled and m.primary), None) or next(m for m in out if m.enabled)
    saved = {m.key: snapshot(m) for m in out if m.enabled}
    for m in out:
        if m is not primary and m.enabled:
            m.enabled = False
    primary.primary = True
    best = max_refresh_mode(primary)
    if best:
        primary.current_mode = best
    return normalize_layout(out, layout_mode), saved


def preview_all_enabled(monitors: List[Monitor], saved: Dict[str, dict], layout_mode=2) -> List[Monitor]:
    """Layout hipotético com todos ligados (para desenhar os desligados no lugar certo)."""
    out = [m.copy() for m in monitors]
    for m in list(out):
        if not m.enabled:
            try:
                out = enable(out, m.key, saved.get(m.key), layout_mode)
            except DisplayError:
                pass
    return out
