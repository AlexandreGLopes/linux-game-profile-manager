"""summary.md. A versão completa (stutters, causas, recomendações) é estendida na fase 7."""
import time
from collections import Counter


def fmt_duration(seconds):
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def build_summary(session):
    end = session.ended or time.time()
    dur = end - (session.started or end)
    events = list(session.events)
    levels = Counter(e["level"] for e in events)
    lines = ["# Resumo da sessão de diagnóstico", "",
             f"- Início: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(session.started or end))}",
             f"- Duração: {fmt_duration(dur)}",
             f"- Jogo detectado: {session.game_name or 'nenhum'}",
             f"- Eventos: {len(events)} (stutter: {levels.get('stutter', 0)}, avisos: {levels.get('warn', 0)}, marcas: {levels.get('mark', 0)})",
             ""]
    snap_warn = [e["msg"] for e in events if e["src"] == "snapshot" and e["level"] == "warn"]
    if snap_warn:
        lines += ["## Avisos do snapshot", ""] + [f"- {w}" for w in snap_warn] + [""]
    warns = Counter((e["src"], e["msg"].split(":")[0][:60]) for e in events if e["level"] == "warn" and e["src"] != "snapshot")
    if warns:
        lines += ["## Avisos durante a gravação", ""]
        lines += [f"- [{src}] {msg} (×{n})" for (src, msg), n in warns.most_common(20)]
        lines.append("")
    return "\n".join(lines)
