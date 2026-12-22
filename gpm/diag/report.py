"""summary.md. A versão completa (stutters, causas, recomendações) é estendida na fase 7."""
import time
from collections import Counter

from . import frametimes, rules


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
             f"- Jogo detectado: {session.main_game_name() or 'nenhum'}",
             f"- Eventos: {len(events)} (stutter: {levels.get('stutter', 0)}, avisos: {levels.get('warn', 0)}, marcas: {levels.get('mark', 0)})",
             ""]
    det = getattr(session, "detector", None)
    if det and det.all_frametimes:
        st = frametimes.compute_stats(det.all_frametimes)
        lines += ["## Estatísticas de frametime", "",
                  f"- Frames: {st['frames']} · FPS médio: {st['avg_fps']:.1f}",
                  f"- p50: {st['p50']:.1f} ms · p99: {st['p99']:.1f} ms · p99.9: {st['p999']:.1f} ms",
                  f"- 1% low: {st['low1_fps']:.0f} fps · 0.1% low: {st['low01_fps']:.0f} fps", ""]
    stutters = [e for e in events if e["level"] == "stutter"]
    if stutters:
        ranking = rules.top_cause(stutters)
        lines += ["## Stutters por causa", ""] + [f"- {c}: {n} de {len(stutters)}" for c, n in ranking] + [""]
        worst = sorted(stutters, key=lambda e: -e["data"].get("peak_ms", 0))[:20]
        lines += ["## Os 20 piores stutters", ""]
        for e in worst:
            when = time.strftime("%H:%M:%S", time.localtime(e["t"]))
            lines.append(f"- {when} · {e['msg']}")
            if e["data"].get("context"):
                lines.append(f"  - {e['data']['context']}")
        lines.append("")
    snap_warn = [e["msg"] for e in events if e["src"] == "snapshot" and e["level"] == "warn"]
    if snap_warn:
        lines += ["## Avisos do snapshot", ""] + [f"- {w}" for w in snap_warn] + [""]
    recs = rules.build_recommendations(events, session.snapshot_start, session.context.get("get_profile", lambda: {})())
    if recs:
        lines += ["## Recomendações", ""]
        for r in recs:
            lines += [f"### {r['title']}", f"- Por quê: {r['why']}", f"- O que fazer: {r['action']}", ""]
    warns = Counter((e["src"], e["msg"].split(":")[0][:60]) for e in events if e["level"] == "warn" and e["src"] != "snapshot")
    if warns:
        lines += ["## Avisos durante a gravação", ""]
        lines += [f"- [{src}] {msg} (×{n})" for (src, msg), n in warns.most_common(20)]
        lines.append("")
    return "\n".join(lines)
