"""summary.md. A versão completa (stutters, causas, recomendações) é estendida na fase 7."""
import bisect
import math
import statistics
import time
from collections import Counter

from .. import tweaks
from . import frametimes, rules, verify


def fmt_duration(seconds):
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _cell(value, limit=60):
    v = "" if value is None else str(value)
    v = v.replace("\n", " ")
    if len(v) > limit:
        v = v[:limit - 1] + "…"
    return v.replace("|", "\\|")


STATUS_TEXT = {"nao_chegou": "✗ não chegou", "diferente": "≠ diferente"}
WRAPPER_TEXT = {"confirmado": "✓ confirmado", "sem_evidencia": "? sem evidência", "nao_verificavel": "– não verificável"}


def launch_section(info):
    """Seção 'Configuração efetiva do jogo' (comando da Steam x ambiente do processo)."""
    lines = ["## Configuração efetiva do jogo", ""]
    appid = info.get("appid")
    env = info.get("env") or {}
    listar = lambda d: ", ".join(f"{k}={_cell(v, 100)}" for k, v in sorted(d.items()))  # noqa: E731
    if not appid:
        lines.append("- AppID não identificado (o processo do jogo não tem STEAM_COMPAT_APP_ID).")
        if env:
            lines.append(f"- Variáveis relevantes no processo: {listar(env)}")
        return lines + [""]
    if not info.get("found"):
        lines.append(f"- Comando da Steam não encontrado para o AppID {appid} (jogo sem opções de inicialização, "
                     "ou a Steam ainda não gravou o localconfig.vdf).")
        if env:
            lines.append(f"- Variáveis relevantes no processo: {listar(env)}")
        return lines + [""]
    lines += [f"- AppID: {appid} · comando lido da Steam (localconfig.vdf)", f"- Comando: `{info.get('options') or ''}`", ""]
    rows, wrappers = info.get("rows") or [], info.get("wrappers") or []
    if info.get("no_options"):
        lines += ["- O jogo não tem opções de inicialização na Steam.", ""]
    elif info.get("has_command") is False:
        lines += ["⚠ O comando não tem %command%: a Steam passa tudo como argumento do jogo e as variáveis não valem.", ""]
    elif rows or wrappers:
        lines += ["| Item | No comando | No processo do jogo | Situação |", "|---|---|---|---|"]
        for r in rows:
            sit = STATUS_TEXT.get(r["status"], "✓ aplicada")
            if r["status"] == "aplicada" and r.get("note"):
                sit += f" ({r['note']})"
            proc = "(ausente)" if r.get("proc") is None else r["proc"]
            lines.append(f"| {_cell(r['name'])} | {_cell(r['cmd'])} | {_cell(proc)} | {sit} |")
        for w in wrappers:
            lines.append(f"| {_cell(w['name'])} | wrapper | {_cell(w.get('evidence') or '–')} | "
                         f"{WRAPPER_TEXT.get(w['status'], w['status'])} |")
        lines.append("")
    else:
        lines += ["- O comando não define variáveis nem wrappers conhecidos.", ""]
    if info.get("external"):
        lines.append(f"- Outras variáveis relevantes no processo (não vieram do comando): {listar(info['external'])}")
    if info.get("options_end") is not None:
        lines.append("- ⚠ O comando salvo na Steam mudou durante a gravação. A comparação usa a versão lida quando "
                     f"o jogo abriu; a nova é: `{info['options_end']}`")
    if any(r["status"] in ("nao_chegou", "diferente") for r in rows):
        lines.append("- A Steam pode demorar a gravar o comando no localconfig.vdf; se você acabou de colar o comando, "
                     "a divergência pode ser só isso.")
    while lines and lines[-1] == "":
        lines.pop()
    return lines + [""]


def _nearest(series, keys, t, max_gap_s):
    """Valor da amostra (t, valor) de `series` mais próxima de t, se estiver a até max_gap_s; senão None."""
    i = bisect.bisect_left(keys, t)
    best = min((series[j] for j in (i - 1, i) if 0 <= j < len(series)), key=lambda x: abs(x[0] - t), default=None)
    return best[1] if best and abs(best[0] - t) <= max_gap_s else None


def _gameplay_times(rings):
    """Tempos (monotônicos) das amostras de gameplay: game.cpu_pct >= 100."""
    return [t for t, v in rings.get("game", []) if (v.get("cpu_pct") or 0) >= 100]


def cpu_freq_stats(rings, max_mhz, min_samples=30, max_gap_s=0.5):
    """Mediana de cpu.max_mhz e de gpu.busy nas amostras de gameplay (game.cpu_pct >= 100), alinhadas pelo tempo
    monotônico (até max_gap_s de diferença). Sem alinhamento seguro da GPU, usa as amostras com busy >= 10.
    -> dict para rules.build_recommendations(cpu_freq=...) ou None se houver menos de min_samples amostras."""
    if not max_mhz:
        return None
    game = _gameplay_times(rings)
    cpu = [(t, v["max_mhz"]) for t, v in rings.get("cpu", []) if v.get("max_mhz")]
    gpu = [(t, v["busy"]) for t, v in rings.get("gpu", []) if v.get("busy") is not None]
    nearest = lambda series, keys, t: _nearest(series, keys, t, max_gap_s)  # noqa: E731

    cpu_keys, gpu_keys = [x[0] for x in cpu], [x[0] for x in gpu]
    freqs = [f for f in (nearest(cpu, cpu_keys, t) for t in game) if f is not None]
    if len(freqs) < min_samples:
        return None
    busy = [b for b in (nearest(gpu, gpu_keys, t) for t in game) if b is not None]
    if len(busy) < min_samples:
        busy = [b for _t, b in gpu if b >= 10]
    if len(busy) < min_samples:
        return None
    return {"gameplay_max_mhz_p50": statistics.median(freqs), "max_mhz": max_mhz, "gpu_busy_p50": statistics.median(busy)}


def steam_cpu_stats(rings, min_samples=10, max_gap_s=2.5):
    """CPU da Steam (steamwebhelper e steam, em % de um núcleo) nas amostras do ring proc próximas de gameplay
    (game.cpu_pct >= 100). -> dict ou None com menos de min_samples amostras."""
    game = _gameplay_times(rings)
    if not game:
        return None
    series = [(g, True) for g in game]
    rows = [v for t, v in rings.get("proc", []) if _nearest(series, game, t, max_gap_s)]
    web = [v.get("steamweb_pct") or 0 for v in rows]
    st = [v.get("steam_pct") or 0 for v in rows]
    if len(rows) < min_samples:
        return None
    web_sorted = sorted(web)
    p95 = web_sorted[min(len(web_sorted) - 1, math.ceil(0.95 * len(web_sorted)) - 1)]
    return {"n": len(rows), "web_avg": statistics.fmean(web), "web_p95": p95, "web_max": max(web),
            "steam_avg": statistics.fmean(st), "steam_max": max(st)}


def steam_cpu_line(st):
    return (f"- Steam durante a gameplay: steamwebhelper média {st['web_avg']:.0f}%, p95 {st['web_p95']:.0f}%, "
            f"pico {st['web_max']:.0f}% · steam média {st['steam_avg']:.0f}% (100% = 1 núcleo, {st['n']} amostras)")


def mem_stats_from(rings, min_samples=10):
    """Resumo da RAM da sessão para rules.build_recommendations(mem_stats=...) ou None com poucas amostras."""
    from .. import sysinfo
    from .collectors.system import parse_meminfo
    mem = [v for _t, v in rings.get("mem", [])]
    avail = [v["avail_mb"] for v in mem if v.get("avail_mb") is not None]
    if len(mem) < min_samples or not avail:
        return None
    total = parse_meminfo(sysinfo.read("/proc/meminfo")).get("MemTotal")
    return {"min_avail_mb": min(avail), "total_mb": total // 1024 if total else None,
            "swap_activity": any((v.get("pswpin_s") or 0) > 0 or (v.get("pswpout_s") or 0) > 0 for v in mem)}


def cpu_thermal_stats(rings, min_samples=30):
    """Temperatura e limitação térmica da CPU na sessão para rules.build_recommendations(cpu_thermal=...)."""
    cp = [v for _t, v in rings.get("cpupower", [])]
    temps = [v["pkg_temp_c"] for v in cp if v.get("pkg_temp_c") is not None]
    if len(cp) < min_samples or not temps:
        return None
    thr = sum(1 for v in cp if (v.get("pkg_throttle_s") or 0) > 0)
    pl1 = [v["pl1_w"] for v in cp if v.get("pl1_w") is not None]
    return {"pkg_temp_p50": statistics.median(temps), "throttle_frac": thr / len(cp), "samples": len(cp),
            "pl1_min": min(pl1) if pl1 else None, "pl1_max": max(pl1) if pl1 else None}


def gpu_clock_stats(rings, min_samples=10, max_gap_s=0.5):
    """Mediana do clock gráfico (sclk) nas amostras de gameplay com a GPU a 50% ou mais.
    -> {'sclk_p50', 'n'} ou None com menos de min_samples amostras."""
    game = _gameplay_times(rings)
    if not game:
        return None
    series = [(g, True) for g in game]
    clocks = [v["sclk"] for t, v in rings.get("gpu", [])
              if v.get("sclk") and (v.get("busy") or 0) >= 50 and _nearest(series, game, t, max_gap_s)]
    if len(clocks) < min_samples:
        return None
    return {"sclk_p50": statistics.median(clocks), "n": len(clocks)}


def gpu_power_requested_stats(rings, min_samples=1):
    """Limite de potência pedido (power_requested_w) mais frequente nas amostras com a GPU a 50% ou mais.
    -> o valor em W, ou None sem amostras."""
    vals = [v["power_requested_w"] for _t, v in rings.get("gpu", [])
            if v.get("power_requested_w") is not None and (v.get("busy") or 0) >= 50]
    if len(vals) < min_samples:
        return None
    return Counter(vals).most_common(1)[0][0]


def verify_section(checks):
    lines = ["## Verificação dos ajustes", "", "| Ajuste | Onde | Esperado | Observado | Situação |", "|---|---|---|---|---|"]
    for c in checks:
        lines.append(f"| {_cell(c['name'])} | {_cell(c['where'])} | {_cell(c['expected'])} | {_cell(c['observed'], 80)} | "
                     f"{verify.STATUS_TEXT[c['status']]} |")
    return lines + [""]


def verify_failures(checks):
    bad = [c for c in checks if c["status"] in ("sem_efeito", "parcial")]
    if not bad:
        return []
    lines = ["## Ajustes que não surtiram efeito", ""]
    for c in bad:
        mark = "✗" if c["status"] == "sem_efeito" else "◐"
        lines.append(f"- {mark} {c['name']}: {c['observed']}")
    return lines + [""]


def warn_group_key(msg):
    """Chave de agrupamento dos avisos: corta no primeiro ':' ou ' [' e, se passar de 80 caracteres, no último
    espaço antes de 80 (com reticências). O detalhe entre colchetes varia e já aparece nos eventos."""
    cuts = [i for i in (msg.find(":"), msg.find(" [")) if i >= 0]
    key = (msg[:min(cuts)] if cuts else msg).strip()
    if len(key) > 80:
        cut = key.rfind(" ", 0, 81)
        key = key[:cut if cut > 0 else 80].rstrip() + "…"
    return key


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
    ajustes = tweaks.active_summary((getattr(session, "snapshot_start", None) or {}).get("tweaks"))
    if ajustes:
        lines.insert(5, "- Ajustes ativos: " + "; ".join(ajustes))   # logo depois de 'Jogo detectado'
    pl1 = rules.pl1_limit((getattr(session, "snapshot_start", None) or {}).get("cpu_power"))
    if pl1:
        lines.insert(6 if ajustes else 5, f"- Limite de potência da CPU (PL1): {pl1['effective_w']:.0f} W "
                                          f"(máximo {pl1['max_w']:.0f} W)" + (" — abaixo do máximo" if pl1["low"] else ""))
    hdr_idx = 5 + bool(ajustes) + bool(pl1)   # onde entra a linha 'Verificação'
    info = getattr(session, "launch_info", None)
    if info:
        lines += launch_section(info)
    verify_idx = len(lines)
    with session._lock:
        rings = {k: list(v) for k, v in session.rings.items()}
    steam_cpu = steam_cpu_stats(rings)
    det = getattr(session, "detector", None)
    all_stutters = [e for e in events if e["level"] == "stutter"]
    phases = frametimes.split_phases(det.all_times, det.all_frametimes, all_stutters, session.thresholds) \
        if det and det.all_frametimes else None
    has_gameplay = bool(phases and len(phases["gameplay_ft"]) >= 300)
    gp = None
    steam_line = [steam_cpu_line(steam_cpu)] if steam_cpu else []
    if det and det.all_frametimes:
        st = frametimes.compute_stats(det.all_frametimes)
        lines += ["## Estatísticas de frametime", "",
                  f"- Frames: {st['frames']} · FPS médio: {st['avg_fps']:.1f}",
                  f"- p50: {st['p50']:.1f} ms · p99: {st['p99']:.1f} ms · p99.9: {st['p999']:.1f} ms",
                  f"- 1% low: {st['low1_fps']:.0f} fps · 0.1% low: {st['low01_fps']:.0f} fps"]
        lines += ([] if has_gameplay else steam_line) + [""]
    if has_gameplay:
        gp = frametimes.compute_stats(phases["gameplay_ft"])
        lines += ["## Gameplay (sem menus/carregamento inicial e telas de carregamento)", "",
                  f"- Frames: {gp['frames']} · FPS médio: {gp['avg_fps']:.1f}",
                  f"- p50: {gp['p50']:.1f} ms · p99: {gp['p99']:.1f} ms · p99.9: {gp['p999']:.1f} ms",
                  f"- 1% low: {gp['low1_fps']:.0f} fps · 0.1% low: {gp['low01_fps']:.0f} fps"] + steam_line + [
                  f"- Excluídos: {phases['excluded_s']:.0f} s de menus/carregamento", ""]
    stutters = phases["gameplay_events"] if phases else all_stutters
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
    if phases and phases["loading_events"]:
        le = phases["loading_events"]
        worst_ms = max(e["data"].get("peak_ms", 0) for e in le)
        lines += ["## Carregamento", "",
                  f"- {len(le)} travadas de carregamento (pior: {worst_ms:.0f} ms), fora do ranking acima", ""]
    snap_warn = [e["msg"] for e in events if e["src"] == "snapshot" and e["level"] == "warn"]
    if snap_warn:
        lines += ["## Avisos do snapshot", ""] + [f"- {w}" for w in snap_warn] + [""]
    cpu_thermal = cpu_thermal_stats(rings)
    cpu_freq = cpu_freq_stats(rings, ((session.snapshot_start or {}).get("cpu_power") or {}).get("max_mhz"))
    nomes_jogo = set(session.game_seen) | ({session.game_name} - {None})
    recs = rules.build_recommendations(events, session.snapshot_start, session.context.get("get_profile", lambda: {})(),
                                       getattr(session, "launch_info", None), game_names=nomes_jogo, cpu_freq=cpu_freq,
                                       mem_stats=mem_stats_from(rings), cpu_thermal=cpu_thermal)
    stats = {"thermal": cpu_thermal, "freq": cpu_freq, "frame": gp, "gpu_clock": gpu_clock_stats(rings),
             "gpu_power_requested": gpu_power_requested_stats(rings)}
    checks = verify.build_checks(session.snapshot_start, getattr(session, "snapshot_end", None), info,
                                 getattr(session, "launch_probe", None), stats, events,
                                 (session.snapshot_start or {}).get("machine_state"),
                                 getattr(session, "launch_probe_count", None), session.started)
    session.verify_checks = checks
    if checks:
        lines[verify_idx:verify_idx] = verify_section(checks)
        lines.insert(hdr_idx, verify.count_line(checks))
    if recs:
        lines += ["## Recomendações", ""]
        for r in recs:
            lines += [f"### {r['title']}", f"- Por quê: {r['why']}", f"- O que fazer: {r['action']}", ""]
    warns = Counter((e["src"], warn_group_key(e["msg"])) for e in events if e["level"] == "warn" and e["src"] != "snapshot")
    if warns:
        lines += ["## Avisos durante a gravação", ""]
        lines += [f"- [{src}] {msg} (×{n})" for (src, msg), n in warns.most_common(20)]
        lines.append("")
    lines += verify_failures(checks)
    return "\n".join(lines)
