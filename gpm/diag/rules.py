"""Heurísticas -> recomendações em português (puro, testável)."""
from collections import Counter

from . import launch as launch_mod

# processos da sessão gráfica: não faz sentido recomendar "feche o Xorg"
SYSTEM_PROCS = {"Xorg", "Xwayland", "gnome-shell", "kwin_x11", "kwin_wayland", "plasmashell", "pipewire",
                "pipewire-pulse", "wireplumber", "pulseaudio", "systemd", "kworker", "irq", "nvidia-smi", "ibus-daemon", "ibus-x11", "ibus-extension-gtk3",
                "ibus-engine-simple"}

# processos necessários para o jogo rodar: não adianta recomendar fechar
STEAM_PROCS = {"steam"}


def top_cause(stutter_events):
    c = Counter(e["data"]["causes"][0]["cause"] for e in stutter_events if e.get("data", {}).get("causes"))
    return c.most_common()


def pl1_limit(cp):
    """cp = snapshot['cpu_power'] -> {'effective_w', 'max_w', 'low'} ou None se faltar dado.
    Vale o menor PL1 entre os domínios (MMIO e MSR); 'low' quando está abaixo de 80% do máximo."""
    cp = cp or {}
    doms = [d for d in (cp.get("rapl_mmio"), cp.get("rapl_msr")) if d]
    effs = [d["pl1_w"] for d in doms if d.get("pl1_w") is not None]
    maxs = [d["pl1_max_w"] for d in doms if d.get("pl1_max_w")]
    if not effs or not maxs:
        return None
    eff, mx = min(effs), min(maxs)
    return {"effective_w": eff, "max_w": mx, "low": eff < 0.8 * mx}


PL1_ACTION = ("Na aba Ajustes, use 'PL1 no máximo' (vale até reiniciar) e compare numa nova sessão. Se o PL1 voltar a "
              "cair sozinho, verifique o modo de desempenho do notebook (tecla ou aplicativo do fabricante) e desligue "
              "o notebook por completo, com o carregador ligado, antes de ligar de novo.")
PL1_ADAPTIVE = " O thermald --adaptive também pode baixar o PL1: prefira o modo sem --adaptive."


def _fps_limit_ativo(launch, profile):
    """Limite de FPS efetivo (> 0) ou None: do MANGOHUD_CONFIG do jogo; sem launch, do perfil."""
    if launch is not None and launch.get("env") is not None:
        lim = launch_mod.mangohud_fps_limit(launch["env"])
    elif profile.get("fps_limit_enabled"):
        try:
            lim = float(profile.get("fps_limit"))
        except (TypeError, ValueError):
            lim = None
    else:
        lim = None
    return lim if lim and lim > 0 else None


def meio_termo_nao_agiu(tw_th, cpu_thermal, warns):
    """True se o meio-termo do thermald estava ativo e não agiu: o conf foi gerado pela versão antiga (sempre), ou a
    mediana da temperatura passou do alvo + 3 °C, sem aviso de PL1 e com o PL1 fixo. Usada pela recomendação e pela
    verificação dos ajustes."""
    if not (tw_th and tw_th.get("mode") == "custom"):
        return False
    if tw_th.get("conf_outdated"):
        return True
    if not (cpu_thermal and tw_th.get("custom_temp_c")):
        return False
    return (cpu_thermal["pkg_temp_p50"] > tw_th["custom_temp_c"] + 3
            and not any(e["data"].get("kind") == "pl1" for e in warns)
            and cpu_thermal.get("pl1_min") is not None and cpu_thermal.get("pl1_min") == cpu_thermal.get("pl1_max"))


def build_recommendations(events, snapshot=None, profile=None, launch=None, game_names=None, cpu_freq=None,
                         mem_stats=None, cpu_thermal=None):
    """-> [{'title','why','action'}]"""
    snapshot = snapshot or {}
    profile = profile or {}
    recs = []
    stutters = [e for e in events if e["level"] == "stutter"]
    warns = [e for e in events if e["level"] == "warn"]
    causes = Counter(c for c, n in top_cause(stutters) for _ in range(n))
    total = len(stutters)

    below = [m for m in snapshot.get("monitors", []) if m.get("enabled") and m.get("hz") and m.get("max_hz")
             and m["max_hz"] - m["hz"] > 1]
    if below or any(e["src"] == "display" and "suporte a" in e["msg"] for e in warns):
        m = below[0] if below else None
        name = m["connector"] if m else "o monitor"
        mx = f"{m['max_hz']:.0f} Hz" if m else "a taxa máxima"
        recs.append({"title": f"Monitor abaixo da taxa máxima ({name})",
                     "why": "Com a tela em taxa menor, o jogo é limitado/sincronizado nela e o frame pacing piora.",
                     "action": f"Aba Monitores → Usar {mx}."})
    if total >= 3 and causes["shader"] / total >= 0.4:
        recs.append({"title": "Stutter dominado por compilação de shaders",
                     "why": f"{causes['shader']} de {total} stutters coincidem com fossilize_replay / linhas de shader no log.",
                     "action": "Ative o Shader Pre-Caching da Steam e deixe terminar; aumente MESA_SHADER_CACHE_MAX_SIZE (aba Steam → Mesa); "
                               "em jogos DX11 teste o DXVK do GE com DXVK_ASYNC."})
    if any("GTT" in c.get("detail", "") for e in stutters for c in e["data"].get("causes", [])):
        recs.append({"title": "VRAM estourando",
                     "why": "A GTT (RAM usada pela GPU) cresceu durante os stutters: faltou VRAM.",
                     "action": "Reduza texturas/resolução ou desligue ray tracing."})
    ram_folgada = False
    if mem_stats and mem_stats.get("min_avail_mb") is not None:
        limite = 2048
        if mem_stats.get("total_mb"):
            limite = max(2048, 0.10 * mem_stats["total_mb"])
        ram_folgada = mem_stats["min_avail_mb"] >= limite
    if causes["memória"] and not ram_folgada \
            and not any(c.get("detail", "").startswith("GTT") for e in stutters for c in e["data"].get("causes", [])[:1]):
        sw = snapshot.get("swap", {})
        why = "Major faults/swap/compaction coincidiram com stutters."
        if not sw.get("active"):
            why += " Não há swap/zram ativo e pouca RAM livre faz o kernel descartar páginas do jogo."
        recs.append({"title": "Pressão de memória", "why": why,
                     "action": "Feche programas pesados, ative zram/swap e reduza swappiness; veja a aba Máquina → Kernel."})
    elif ram_folgada:
        livre_gb = mem_stats["min_avail_mb"] / 1024
        def tem(e, prefixo):  # o detail junta vários textos com '; '
            return any(c.get("cause") == "memória" and p.startswith(prefixo)
                       for c in e["data"].get("causes", []) for p in c.get("detail", "").split("; "))
        n_compact = sum(1 for e in stutters if tem(e, "compaction/allocation stall"))
        n_major = sum(1 for e in stutters if tem(e, "major faults"))
        if n_compact:
            defrag = (snapshot.get("thp") or {}).get("defrag")
            if defrag not in ("never", "defer"):
                action = (f"O THP está com defrag={defrag}. Teste defrag=defer (o kernel compacta em segundo plano em "
                          "vez de travar quem pediu memória): echo defer | sudo tee /sys/kernel/mm/transparent_hugepage/defrag. "
                          "Vale até o próximo boot.")
            else:
                action = f"O defrag do THP já está em {defrag}; acompanhe se os stalls continuam."
            recs.append({"title": "Stalls de compactação de memória (com RAM sobrando)",
                         "why": f"{n_compact} stutters coincidiram com o kernel compactando memória para montar páginas grandes "
                                f"(THP). Havia {livre_gb:.0f} GB livres: é fragmentação, não falta de RAM.",
                         "action": action})
        if n_major:
            recs.append({"title": "Leituras dos arquivos do jogo durante o jogo (major faults)",
                         "why": f"{n_major} stutters coincidiram com o jogo lendo dados do disco por páginas mapeadas "
                                "(major faults). Havia RAM sobrando, então não é falta de memória: é o jogo carregando "
                                "o mundo (streaming).",
                         "action": "Não há o que ajustar na RAM. O que ajuda é CPU com folga para descomprimir esses dados "
                                   "(veja as recomendações de CPU) e o jogo instalado num SSD NVMe."})
    jogo = {n.lower() for n in (game_names or ()) if n}
    ext = Counter()
    for e in warns:
        if e["src"] == "proc" and "fora do jogo" in e["msg"]:
            for name, pct in e["data"].get("top", [])[:2]:
                if name.lower().endswith(".exe") and name.lower() in jogo:
                    continue  # o próprio jogo (ou o lançador dele) visto antes da detecção
                if name not in SYSTEM_PROCS and name not in STEAM_PROCS and pct >= 10:
                    ext[name] += 1
    if ext:
        names = [n for n, _c in ext.most_common(3)]
        top = ", ".join(names)
        acoes = []
        for n in names:
            if n == "steamwebhelper":
                acoes.append("Use a aba Ajustes → Segundo plano: Steam na bandeja (-silent) ou modo pequeno, e siga a "
                             "lista de verificação da Steam. Compare a linha 'Steam durante a gameplay' entre sessões "
                             "para saber o que ajudou.")
            elif n.startswith("fossilize"):
                acoes.append("Espere o processamento de shaders da Steam terminar antes de jogar (ou desative "
                             "'Permitir processamento de shaders Vulkan em segundo plano' nas configurações da Steam → Downloads).")
            else:
                acoes.append(f"Feche {n} antes de jogar.")
        recs.append({"title": f"Processos externos consumindo CPU ({top})",
                     "why": "Picos de CPU fora do jogo roubam tempo da thread principal.",
                     "action": " ".join(acoes)})
    cp = snapshot.get("cpu_power") or {}
    pl1 = pl1_limit(cp)
    pl1_low = bool(pl1 and pl1["low"])
    td = cp.get("thermald") or {}
    pl1_action = PL1_ACTION + (PL1_ADAPTIVE if td.get("active") and td.get("adaptive") else "")
    presa = False
    if cpu_freq and cpu_freq.get("max_mhz") and cpu_freq["gameplay_max_mhz_p50"] < 0.6 * cpu_freq["max_mhz"] \
            and cpu_freq["gpu_busy_p50"] < 85:
        p50, mx = cpu_freq["gameplay_max_mhz_p50"], cpu_freq["max_mhz"]
        n_pl1 = sum(1 for e in warns if e["data"].get("kind") == "pl1")
        n_thr = sum(1 for e in warns if e["data"].get("kind") == "throttle")
        presa = True
        if pl1_low:
            why = (f"O FPS fica limitado pela CPU. O limite de potência da CPU (PL1) estava em {pl1['effective_w']:.0f} W, "
                   f"abaixo do máximo de {pl1['max_w']:.0f} W que o processador aceita: é ele que segura o clock.")
        else:
            why = "O FPS fica limitado pela CPU. " + (
                "O Linux não limita a frequência; quem baixa o clock costuma ser o limite de potência do notebook "
                "(thermald/firmware)." if n_thr else
                "A CPU não está no limite de temperatura nem de frequência do Linux; quem baixa o clock costuma ser "
                "o limite de potência do notebook (thermald/firmware).")
        if n_pl1:
            why += f" O PL1 baixou durante a sessão ({n_pl1} avisos)."
        if n_thr:
            why += f" Houve limitação térmica (PROCHOT) {n_thr} vezes."
        if pl1_low:
            action = pl1_action
        elif td.get("active") and td.get("adaptive"):
            action = ("Teste uma sessão com o thermald parado (sudo systemctl stop thermald; depois sudo systemctl "
                      "start thermald) e compare. Se mudar, o thermald --adaptive está aplicando as tabelas térmicas "
                      "da BIOS. Também ajuda limitar o FPS nos menus para não acumular calor.")
        else:
            action = ("Verifique o modo de desempenho do notebook (tecla/aplicativo do fabricante, carregador ligado) "
                      "e limite o FPS nos menus para não acumular calor.")
        if cp.get("cpu_vendor") == "amd":
            why = ("O FPS fica limitado pela CPU, que ficou bem abaixo do clock máximo com a GPU folgada. Em CPUs AMD "
                   "isso costuma vir da temperatura (Tctl alto), do perfil de energia (governor ou EPP fora de "
                   "performance) ou de limites da BIOS (PPT/Eco Mode).")
            action = ("Confira na aba Máquina o governor e o EPP da CPU (o esperado para jogar é performance), veja a "
                      "temperatura da CPU nesta sessão e, se a BIOS tiver Eco Mode ou limite de PPT ligado, teste sem "
                      "ele. Também ajuda limitar o FPS nos menus.")
        recs.append({"title": f"CPU presa em ~{p50 / 1000:.1f} GHz durante o jogo (máximo da CPU: {mx / 1000:.1f} GHz), "
                              "com a GPU folgada", "why": why, "action": action})
    if pl1_low and not presa:   # nunca as duas na mesma sessão
        recs.append({"title": f"Limite de potência da CPU abaixo do máximo (PL1 {pl1['effective_w']:.0f} W "
                              f"de {pl1['max_w']:.0f} W)",
                     "why": "Com o PL1 baixo a CPU não sustenta clock alto em carga, e jogos limitados pela CPU perdem FPS.",
                     "action": pl1_action})
    tw_th = (snapshot.get("tweaks") or {}).get("thermald")
    if tw_th is not None:
        th_mode = tw_th.get("mode")
    elif td.get("active") is False:
        th_mode = "stopped"
    elif td.get("active") and td.get("adaptive") is False:
        th_mode = "no-adaptive"
    else:
        th_mode = None
    meio_termo_falhou = False
    if meio_termo_nao_agiu(tw_th, cpu_thermal, warns):
        meio_termo_falhou = True
        alvo = tw_th.get("custom_temp_c")
        if tw_th.get("conf_outdated"):
            recs.append({"title": f"O meio-termo do thermald não agiu (alvo {alvo} °C)" if alvo
                         else "O meio-termo do thermald não agiu",
                         "why": "O meio-termo foi aplicado por uma versão antiga do app, que não funcionava.",
                         "action": "Na aba Ajustes, clique em Aplicar no meio-termo de novo."})
        else:
            t50 = cpu_thermal["pkg_temp_p50"]
            recs.append({"title": f"O meio-termo do thermald não agiu (alvo {alvo} °C, mediana {t50:.0f} °C)",
                         "why": "A CPU passou do alvo e o thermald não reduziu o limite de potência nem a frequência.",
                         "action": "Na aba Ajustes, aplique o meio-termo de novo. Se continuar, rode o thermald com log "
                                   "detalhado (sudo systemctl stop thermald; sudo /usr/sbin/thermald --no-daemon "
                                   "--loglevel=debug --config-file=/run/gpm/thermal-conf.xml) durante o jogo e verifique "
                                   "se algum cooling device é acionado."})
    if cpu_thermal and cpu_thermal["throttle_frac"] >= 0.5 and cpu_thermal["pkg_temp_p50"] >= 88:
        t50, frac = cpu_thermal["pkg_temp_p50"], cpu_thermal["throttle_frac"]
        why = ("A CPU passou boa parte do tempo se limitando pela temperatura (PROCHOT). O hardware se protege sozinho "
               "e isso não danifica a CPU no curto prazo, mas o clock oscila e o notebook trabalha no limite.")
        if th_mode == "stopped":
            why += " O thermald estava parado nesta sessão."
        fps_lim = _fps_limit_ativo(launch, profile)
        if fps_lim:
            n = int(fps_lim)
            partes = [f"O FPS já está limitado a {n}. Para aquecer menos, teste um limite menor (por exemplo, {n - 10})."]
        else:
            partes = ["Limite o FPS (aba Steam → MangoHud → Limitador), principalmente nos menus, onde o jogo roda "
                      "muito acima do necessário."]
        if th_mode == "stopped":
            partes.append("O thermald estava parado: use o modo sem --adaptive ou o meio-termo na aba Ajustes em vez de "
                          "pará-lo.")
        elif th_mode == "no-adaptive":
            partes.append("Para segurar a temperatura sem perder muito desempenho, teste o meio-termo na aba Ajustes "
                          "(por exemplo, 85 °C).")
        elif th_mode == "custom" and not meio_termo_falhou:
            alvo = (tw_th or {}).get("custom_temp_c")
            if alvo:
                partes.append(f"O meio-termo estava em {alvo} °C; para menos calor, baixe o alvo.")
        partes.append("Melhore a refrigeração (notebook elevado ou base com ventoinha).")
        recs.append({"title": f"CPU no limite térmico durante a sessão (mediana {t50:.0f}°C, "
                              f"limitação térmica em {frac * 100:.0f}% do tempo)",
                     "why": why, "action": " ".join(partes)})
    if any(e["src"] == "kernel" and "split lock" in e["msg"].lower() for e in events):
        recs.append({"title": "Split lock detectado no kernel",
                     "why": "O kernel penaliza (trava) processos que fazem split locks, comum em jogos Windows/Proton.",
                     "action": "O parâmetro de kernel split_lock_detect=off evita a penalidade. O app NÃO aplica isso sozinho."})
    pac = [e for e in warns if e["data"].get("kind") == "pacing"]
    if pac and total < 5:
        recs.append({"title": "Frame pacing irregular sem picos",
                     "why": "Variação constante de frametime sem stutters isolados é sintoma de VSync/present mode/limitador.",
                     "action": "Teste present mode mailbox/fifo (VKD3D_SWAPCHAIN_PRESENT_MODE) + limitador do MangoHud a Hz-1, ou ative VRR."})
    if launch is not None and launch.get("env") is not None:  # configuração efetiva: o perfil aberto pode não ser o do jogo
        ntsync_on, onde = launch["env"].get("PROTON_USE_NTSYNC") == "1", "no processo do jogo"
    else:
        ntsync_on, onde = bool(profile.get("proton_ntsync")), "no perfil"
    if not snapshot.get("ntsync", True) and ntsync_on:
        recs.append({"title": f"PROTON_USE_NTSYNC=1 {onde}, mas /dev/ntsync não existe",
                     "why": "Sem o módulo ntsync carregado o Proton cai para outro método de sincronização.",
                     "action": "Aba Máquina → Kernel → Carregar ntsync."})
    mons = [m for m in snapshot.get("monitors", []) if m.get("enabled")]
    prim = next((m for m in mons if m.get("primary")), None)
    if prim and any(m is not prim and m.get("hz") and prim.get("hz") and abs(m["hz"] - prim["hz"]) > 1 for m in mons):
        recs.append({"title": "Segundo monitor ligado com taxa diferente",
                     "why": "O compositor pode sincronizar tudo pela taxa mais baixa.",
                     "action": "Teste o Modo jogo na aba Monitores (só o principal)."})
    if snapshot.get("rebar") is False:
        recs.append({"title": "Resizable BAR desligado",
                     "why": "Sem ReBAR a CPU só enxerga 256 MB da VRAM por vez, o que pode custar desempenho.",
                     "action": "Ative 'Resizable BAR / Above 4G Decoding' na BIOS."})
    return recs
