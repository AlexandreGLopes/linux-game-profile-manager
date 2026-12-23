"""Liga cada stutter ao que acontecia na máquina em [t-750 ms, t+250 ms]. Puro."""
BEFORE, AFTER = 0.75, 0.25

CAUSES = ("shader", "io/streaming", "memória", "cpu", "gpu", "kernel", "desconhecida")


def _window(ring, t_mono):
    return [v for (m, v) in ring if t_mono - BEFORE <= m <= t_mono + AFTER] if ring else []


def _max(vals, key, default=0.0):
    xs = [v.get(key) for v in vals if isinstance(v.get(key), (int, float))]
    return max(xs) if xs else default


def correlate(t_mono, rings, events, th):
    """-> (causas, contexto_texto). causas = [{'cause', 'score', 'detail'}] ordenadas, no máx. 3."""
    w = {src: _window(r, t_mono) for src, r in rings.items()}
    found = {}   # cause -> (score, [detalhes])
    details = []

    def add(cause, score, detail):
        sc, dts = found.get(cause, (0.0, []))
        found[cause] = (sc + score, dts + [detail])
        details.append(detail)

    # --- shader
    fos = _max(w.get("proc", []), "fossilize_pct")
    if fos > 5:
        add("shader", 0.8, f"fossilize_replay {fos:.0f}% CPU")
    shader_lines = sum(v.get("shader_lines", 0) for v in w.get("protonlog", []))
    if shader_lines:
        add("shader", 0.7, f"{shader_lines:.0f} linhas de shader/pipeline no log do Proton")
    # --- IO
    rd = _max(w.get("disk", []), "read_mb_s")
    if rd >= th.disk_read_mb_s / 2:
        add("io/streaming", min(1.0, rd / th.disk_read_mb_s) * 0.8, f"IO leitura {rd:.0f} MB/s")
    if _max(w.get("psi", []), "io_some_avg10") > th.psi_io:
        add("io/streaming", 0.3, "pressão de IO (PSI)")
    # --- memória
    mj = _max(w.get("mem", []), "pgmajfault_s")
    if mj > th.majfault_s / 2:
        add("memória", 0.6, f"major faults +{mj / 1000:.1f}k/s" if mj >= 1000 else f"major faults {mj:.0f}/s")
    sw = _max(w.get("mem", []), "pswpin_s") + _max(w.get("mem", []), "pswpout_s")
    if sw > th.swap_pages_s / 2:
        add("memória", 0.6, f"swap {sw:.0f} páginas/s")
    if _max(w.get("mem", []), "compact_stall_s") > 0 or _max(w.get("mem", []), "allocstall_s") > 0:
        add("memória", 0.5, "compaction/allocation stall")
    gtt = [v.get("gtt_mb") for v in w.get("gpu", []) if v.get("gtt_mb") is not None]
    if gtt and max(gtt) - min(gtt) > th.gtt_growth_mb / 2:
        add("memória", 0.7, f"GTT subindo +{max(gtt) - min(gtt)} MB (VRAM estourando)")
    if _max(w.get("psi", []), "memory_some_avg10") > th.psi_memory:
        add("memória", 0.3, "pressão de memória (PSI)")
    # --- CPU
    core = _max(w.get("cpu", []), "max_core_pct")
    if core >= th.cpu_core_pct:
        add("cpu", 0.5, f"núcleo a {core:.0f}%")
    top = _max(w.get("proc", []), "top_pct")
    if top > th.external_cpu_pct:
        name = next((v.get("top_name") for v in w.get("proc", []) if v.get("top_pct") == top), "?")
        add("cpu", 0.6, f"processo externo {name} {top:.0f}% CPU")
    if _max(w.get("psi", []), "cpu_some_avg10") > th.psi_cpu:
        add("cpu", 0.3, "pressão de CPU (PSI)")
    # --- GPU
    if _max(w.get("gpu", []), "busy") >= 98:
        add("gpu", 0.5, "GPU a 100%")
    if _max(w.get("gpu", []), "junction_c") > th.junction_c or _max(w.get("gpu", []), "gpu_temp_c") > th.nvidia_temp_c:
        add("gpu", 0.5, "GPU quente")
    limited = [e for e in events if e["src"] == "gpu" and e["level"] == "warn"
               and e.get("data", {}).get("kind") in ("powercap", "temp", "temp_shared") and t_mono - BEFORE <= e["mono"] <= t_mono + AFTER]
    if limited:
        add("gpu", 0.6, "GPU limitada (potência/térmico)")
    # --- kernel
    kern = [e for e in events if e["src"] == "kernel" and t_mono - BEFORE <= e["mono"] <= t_mono + AFTER]
    if kern:
        add("kernel", 0.9, f"journal: {kern[0]['msg'][:70]}")

    ranked = sorted(((s, c, d) for c, (s, d) in found.items() if s >= 0.3), reverse=True)[:3]
    if not ranked:
        return [{"cause": "desconhecida", "score": 0.0, "detail": ""}], ""
    causes = [{"cause": c, "score": round(s, 2), "detail": "; ".join(d)} for s, c, d in ranked]
    context = ", ".join(x for c in causes for x in c["detail"].split("; "))
    return causes, "no mesmo instante: " + context
