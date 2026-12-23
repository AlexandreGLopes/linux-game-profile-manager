"""Verificação do efeito de tudo o que está ativo (ajustes, máquina, perfil). Puro, sem Gtk.

Cada check_* devolve um dict {name, where, expected, observed, status} ou None (o item não está ativo).
"""
from . import launch as launch_mod
from . import rules

STATUS_TEXT = {"efetivo": "✓ efetivo", "parcial": "◐ parcial", "sem_efeito": "✗ sem efeito",
               "nao_verificavel": "? não verificável"}
ORDER = ("sem_efeito", "parcial", "nao_verificavel", "efetivo")


def _item(name, where, expected, observed, status):
    return {"name": name, "where": where, "expected": expected, "observed": observed, "status": status}


def _tw(snap):
    return (snap or {}).get("tweaks") or {}


def _gs(snap):
    return (_tw(snap).get("background") or {}).get("gs") or {}


# ------------------------------------------------------------ aba Ajustes
def check_thermald(snap_start, stats, events):
    th = _tw(snap_start).get("thermald") or {}
    mode = th.get("mode")
    if mode in (None, "padrao"):
        return None
    where = "Ajustes"
    if th.get("supported") is False:   # CPU AMD: resto de ajuste antigo, que o thermald nunca aplicou
        return _item("thermald", where, "sem ajuste do thermald (CPU AMD)",
                     "ajuste antigo do app presente, sem efeito: o thermald não controla CPU AMD", "sem_efeito")
    if mode == "no-adaptive":
        ok = not th.get("adaptive") and bool(th.get("active"))
        obs = ("sem --adaptive, thermald ativo" if ok else
               "thermald ainda com --adaptive" if th.get("adaptive") else "thermald parado")
        return _item("thermald sem --adaptive", where, "thermald rodando sem --adaptive", obs,
                     "efetivo" if ok else "sem_efeito")
    if mode == "stopped":
        ok = not th.get("active")
        return _item("thermald parado", where, "thermald parado", "parado" if ok else "thermald ativo",
                     "efetivo" if ok else "sem_efeito")
    if mode == "outro":
        return _item("thermald alterado fora do app", where, "sem --adaptive", th.get("execstart") or "(vazio)",
                     "nao_verificavel")
    if mode == "custom":
        temp = th.get("custom_temp_c")
        name = f"Meio-termo do thermald ({temp} °C)" if temp else "Meio-termo do thermald"
        expected = f"segurar a CPU perto de {temp} °C" if temp else "segurar a temperatura da CPU"
        if th.get("conf_outdated"):
            return _item(name, where, expected, "aplicado pela versão antiga (Preference PERFORMANCE): clique em "
                         "Aplicar de novo na aba Ajustes", "sem_efeito")
        thermal = (stats or {}).get("thermal")
        if not thermal:
            return _item(name, where, expected, "poucas amostras de temperatura", "nao_verificavel")
        t50 = thermal["pkg_temp_p50"]
        pmin, pmax = thermal.get("pl1_min"), thermal.get("pl1_max")
        pl1 = ("PL1 sem leitura" if pmin is None else
               f"PL1 fixo em {pmin:.0f} W" if pmin == pmax else f"PL1 {pmin:.0f}–{pmax:.0f} W")
        obs = f"mediana {t50:.0f} °C, {pl1}"
        warns = [e for e in events or [] if e.get("level") == "warn"]
        fixo = pmin is not None and pmin == pmax
        sem_aviso_pl1 = not any((e.get("data") or {}).get("kind") == "pl1" for e in warns)
        if rules.meio_termo_nao_agiu(th, thermal, warns) or (temp and fixo and sem_aviso_pl1 and t50 > temp):
            return _item(name, where, expected, obs, "sem_efeito")
        if pmin is not None and pmin < pmax:
            return _item(name, where, expected, f"mediana {t50:.0f} °C, PL1 entre {pmin:.0f} e {pmax:.0f} W", "efetivo")
        if temp and t50 <= temp:
            return _item(name, where, expected, f"a CPU não passou do alvo (mediana {t50:.0f} °C)", "nao_verificavel")
        return _item(name, where, expected, obs, "nao_verificavel")
    return None


def check_pl1_max(snap_start, stats):
    rapl = _tw(snap_start).get("rapl") or {}
    if not rapl.get("raised"):
        return None
    mx = rapl.get("max_w")
    thermal = (stats or {}).get("thermal") or {}
    pmin = thermal.get("pl1_min")
    expected = f"PL1 em {mx:.0f} W" if mx else "PL1 no máximo"
    if pmin is None or not mx:
        return _item("PL1 no máximo", "Ajustes", expected, "sem leitura do PL1 na gameplay", "nao_verificavel")
    if pmin >= 0.95 * mx:
        return _item("PL1 no máximo", "Ajustes", expected, f"PL1 mínimo {pmin:.0f} W", "efetivo")
    return _item("PL1 no máximo", "Ajustes", expected, f"caiu para {pmin:.0f} W (firmware ou thermald)", "parcial")


def check_thp(snap_start, snap_end):
    thp = _tw(snap_start).get("thp") or {}
    if not thp:
        return None
    ativo = thp.get("persist") or (thp.get("original") and [thp.get("enabled"), thp.get("defrag")] != list(thp["original"]))
    if not ativo:
        return None
    start = snap_start.get("thp") or thp
    now = f"enabled={start.get('enabled')} defrag={start.get('defrag')}"
    end = (snap_end or {}).get("thp")
    if end and (end.get("enabled"), end.get("defrag")) != (start.get("enabled"), start.get("defrag")):
        return _item("THP", "Ajustes", now, "mudou durante a sessão", "parcial")
    return _item("THP", "Ajustes", now, "manteve-se até o fim", "efetivo")


def check_gs_updates(snap_start, snap_end):
    gs = _gs(snap_start)
    if not (gs.get("download_updates") is False and gs.get("download_updates_original") is True):
        return None
    end = _gs(snap_end).get("download_updates") if snap_end else False
    ok = end is False
    return _item("gnome-software sem baixar atualizações", "Ajustes", "download de atualizações desligado",
                 "desligado no início e no fim" if ok else "voltou a baixar atualizações", "efetivo" if ok else "parcial")


def gs_seen_in_session(events):
    """True se o gnome-software apareceu num aviso 'proc' (processos fora do jogo usando CPU) durante a sessão."""
    for e in events or []:
        if e.get("src") != "proc":
            continue
        top = (e.get("data") or {}).get("top") or []
        if any(isinstance(t, (list, tuple)) and t and t[0] == "gnome-software" for t in top):
            return True
    return False


def _gs_seen_downgrade(item, snap_start, events):
    """Início e fim fechados não bastam: se o gnome-software apareceu durante a sessão, o resultado é parcial."""
    if item is None or item["status"] not in ("efetivo", "nao_verificavel") or not gs_seen_in_session(events):
        return item
    obs = "apareceu durante a sessão (aberto pela busca do sistema ou pela loja)"
    if _gs(snap_start).get("search_disabled") is False:
        obs += "; ative 'Não abrir pela busca do sistema'"
    item["observed"], item["status"] = obs, "parcial"
    return item


def check_gs_session(snap_start, events=None):
    return _gs_seen_downgrade(_check_gs_session(snap_start), snap_start, events)


def _check_gs_session(snap_start):
    gs = _gs(snap_start)
    if not gs.get("autostart_hidden"):
        return None
    if gs.get("running") is False:
        return _item("gnome-software fora da sessão", "Ajustes", "gnome-software fechado ao iniciar", "fechado",
                     "efetivo")
    if gs.get("running") is None:
        return _item("gnome-software fora da sessão", "Ajustes", "gnome-software fechado ao iniciar",
                     "sem leitura do processo", "nao_verificavel")
    started, mtime = gs.get("started_at"), gs.get("autostart_mtime")
    if started is not None and mtime is not None and started < mtime:
        return _item("gnome-software fora da sessão", "Ajustes", "gnome-software fechado ao iniciar",
                     "aberto antes de ligar a opção (vale a partir do próximo login)", "parcial")
    return _item("gnome-software fora da sessão", "Ajustes", "gnome-software fechado ao iniciar",
                 "rodando (aberto manualmente ou por outro programa)", "parcial")


def check_gm_quit_gs(snap_start, snap_end, launch_info, session_started=None, events=None):
    return _gs_seen_downgrade(_check_gm_quit_gs(snap_start, snap_end, launch_info, session_started), snap_start, events)


def _check_gm_quit_gs(snap_start, snap_end, launch_info, session_started=None):
    bg = _tw(snap_start).get("background") or {}
    if not bg.get("gm_quit_gs"):
        return None
    wr = (launch_info or {}).get("wrappers") or []
    if not any(w.get("name") == "gamemoderun" and w.get("status") == "confirmado" for w in wr):
        return None   # o gamemode não estava ativo no jogo: não há o que verificar
    running = _gs(snap_end).get("running") if snap_end else None
    if running is None:
        return _item("gamemode fecha o gnome-software", "Ajustes", "gnome-software fechado durante o jogo",
                     "sem leitura no fim da sessão", "nao_verificavel")
    if running is False:
        return _item("gamemode fecha o gnome-software", "Ajustes", "gnome-software fechado durante o jogo", "fechado",
                     "efetivo")
    started = _gs(snap_start).get("started_at")
    if started is not None and session_started is not None and started < session_started:
        return _item("gamemode fecha o gnome-software", "Ajustes", "gnome-software fechado durante o jogo",
                     "ainda rodando no fim. O script só roda quando o gamemode entra; se ele já estava ativo antes "
                     "do jogo, não roda de novo. Use 'Fechar agora' antes de jogar.", "sem_efeito")
    return _item("gamemode fecha o gnome-software", "Ajustes", "gnome-software fechado durante o jogo",
                 "ainda rodando no fim da sessão", "sem_efeito")


def check_steam_silent(snap_start, probe):
    bg = _tw(snap_start).get("background") or {}
    if not (bg.get("steam_silent") or {}).get("desktop"):
        return None
    silent = (probe or {}).get("steam_silent")
    exp = "Steam aberta com -silent"
    if silent is True:
        return _item("Steam abre na bandeja", "Ajustes", exp, "-silent na linha de comando da Steam", "efetivo")
    if silent is False:
        return _item("Steam abre na bandeja", "Ajustes", exp,
                     "Steam aberta sem -silent (por outro atalho, ou o atalho foi reescrito)", "sem_efeito")
    return _item("Steam abre na bandeja", "Ajustes", exp, "processo da Steam não encontrado", "nao_verificavel")


# ------------------------------------------------------------ aba Máquina
def check_zram(snap_start):
    managed = bool((_tw(snap_start).get("zram") or {}).get("managed"))
    active = bool((snap_start.get("swap") or {}).get("zram"))
    if not (managed or active):
        return None
    if active:
        return _item("zram", "Máquina", "swap em zram ativo", "zram ativo", "efetivo")
    return _item("zram", "Máquina", "swap em zram ativo", "gerenciado pelo app, mas sem zram ativo", "sem_efeito")


def check_power_profile(snap_start, state):
    if not (state or {}).get("system_power_profile_previous"):
        return None
    now = snap_start.get("powerprofile")
    ok = now == "performance"
    return _item("Perfil de energia", "Máquina", "performance", now or "sem leitura", "efetivo" if ok else "sem_efeito")


def check_nvidia_lock(state, stats):
    locked = ((state or {}).get("nvidia_previous") or {}).get("locked")
    if not locked or len(locked) != 2:
        return None
    lo, hi = locked
    name, exp = "NVIDIA: clocks travados", f"clock gráfico entre {lo} e {hi} MHz"
    clk = (stats or {}).get("gpu_clock")
    if not clk:
        return _item(name, "Máquina", exp, "poucas amostras com a GPU ocupada", "nao_verificavel")
    p50 = clk["sclk_p50"]
    obs = f"mediana {p50:.0f} MHz"
    if lo - 30 <= p50 <= hi + 30:
        return _item(name, "Máquina", exp, obs, "efetivo")
    if p50 < lo - 30:
        return _item(name, "Máquina", exp, obs + ": abaixo do mínimo travado (limite de potência ou térmico)", "parcial")
    return _item(name, "Máquina", exp, obs + ": acima do máximo travado", "sem_efeito")


def check_nvidia_power(snap_start, state, stats=None, snap_end=None):
    prev = ((state or {}).get("nvidia_previous") or {}).get("power_limit")
    if prev is None:
        return None
    nv = snap_start.get("nvidia") or {}
    req = (stats or {}).get("gpu_power_requested")   # moda das amostras com a GPU a 50% ou mais
    if req is None:
        req = nv.get("power_requested")
    default = (nv.get("power_limits") or {}).get("default")
    if default is None:
        default = ((snap_end or {}).get("nvidia") or {}).get("power_limits", {}).get("default")
    if default is None:
        default = prev   # referência do valor anterior
    name, exp = "NVIDIA: limite de potência", "limite diferente do padrão"
    if req is None or default is None:
        return _item(name, "Máquina", exp, "sem leitura do limite pedido", "nao_verificavel")
    if req == default:
        return _item(name, "Máquina", exp, f"limite pedido {req:.0f} W igual ao padrão (o ajuste foi desfeito ou "
                     "não aplicou)", "sem_efeito")
    return _item(name, "Máquina", exp, f"pedido {req:.0f} W (padrão {default:.0f} W)", "efetivo")


def check_ntsync(snap_start, probe):
    if not snap_start.get("ntsync"):
        return None
    fd = (probe or {}).get("ntsync_fd")
    exp = "o jogo usa /dev/ntsync"
    if fd is True:
        return _item("ntsync", "Máquina", exp, "/dev/ntsync aberto pelo jogo", "efetivo")
    if fd is False:
        return _item("ntsync", "Máquina", exp,
                     "o jogo não abriu /dev/ntsync (versão do Proton sem ntsync ou desligado)", "sem_efeito")
    return _item("ntsync", "Máquina", exp, "processo do jogo não lido", "nao_verificavel")


def check_amd(snap_start):
    amd = snap_start.get("amd")
    if not amd or amd.get("level") in (None, "auto"):
        return None
    return _item("AMD: DPM da GPU", "Máquina", f"nível {amd['level']}", f"nível {amd['level']}, perfil {amd.get('profile')}",
                 "nao_verificavel")


# ------------------------------------------------------------ perfil (aba Steam)
def _cmd_env(launch_info):
    return {r["name"]: r.get("cmd") for r in (launch_info or {}).get("rows") or []}


def check_launch_vars(launch_info):
    info = launch_info or {}
    rows, wrappers = info.get("rows") or [], info.get("wrappers") or []
    if not (rows or wrappers):
        return None
    bad = [r["name"] for r in rows if r.get("status") != "aplicada"]
    bad += [w["name"] for w in wrappers if w.get("status") == "sem_evidencia"]
    n_ok = sum(1 for r in rows if r.get("status") == "aplicada") + sum(1 for w in wrappers if w.get("status") == "confirmado")
    return _item(f"Variáveis do comando: {n_ok} aplicadas, {len(bad)} com problema", "Steam (perfil)",
                 "tudo chega ao processo do jogo", ", ".join(bad) if bad else "todas chegaram",
                 "sem_efeito" if bad else "efetivo")


def _probe_item(name, ok, probe_val, exp, obs_ok, obs_bad):
    if probe_val is None:
        return _item(name, "Steam (perfil)", exp, "processo do jogo não lido", "nao_verificavel")
    return _item(name, "Steam (perfil)", exp, obs_ok if ok else obs_bad, "efetivo" if ok else "sem_efeito")


ONE_READING = "só houve uma leitura, no início do jogo"


def check_mangohud(launch_info, probe, probe_count=None):
    env = _cmd_env(launch_info)
    wr = [w.get("name") for w in (launch_info or {}).get("wrappers") or []]
    if env.get("MANGOHUD") != "1" and "mangohud" not in wr:
        return None
    val = ((probe or {}).get("libs") or {}).get("mangohud")
    if val is False and probe_count is not None and probe_count < 2:
        return _item("MangoHud", "Steam (perfil)", "libMangoHud carregada no jogo", ONE_READING, "nao_verificavel")
    return _probe_item("MangoHud", val is True, val, "libMangoHud carregada no jogo", "libMangoHud carregada",
                       "libMangoHud não está carregada no processo")


def check_steam_overlay(launch_info, probe, probe_count=None):
    if _cmd_env(launch_info).get("DISABLE_VK_LAYER_VALVE_steam_overlay_1") != "1":
        return None
    val = ((probe or {}).get("libs") or {}).get("steam_overlay")
    if val is False and probe_count is not None and probe_count < 2:
        return _item("Overlay da Steam desligado", "Steam (perfil)", "camada do overlay fora do jogo", ONE_READING,
                     "nao_verificavel")
    return _probe_item("Overlay da Steam desligado", val is False, val, "camada do overlay fora do jogo",
                       "camada do overlay não carregada", "camada do overlay carregada no processo")


def check_fps_limit(launch_info, stats):
    lim = launch_mod.mangohud_fps_limit({"MANGOHUD_CONFIG": _cmd_env(launch_info).get("MANGOHUD_CONFIG")})
    if not lim or lim <= 0:
        return None
    name, exp = f"Limitador de FPS ({lim:g})", f"FPS médio perto de {lim:g}"
    fr = (stats or {}).get("frame")
    if not fr:
        return _item(name, "Steam (perfil)", exp, "sem gameplay suficiente", "nao_verificavel")
    avg, p50 = fr["avg_fps"], fr["p50"]
    obs = f"média {avg:.0f} fps, p50 {p50:.1f} ms"
    if avg < 0.9 * lim:
        return _item(name, "Steam (perfil)", exp, f"média {avg:.0f} fps: o jogo não chegou ao limite (CPU ou GPU)",
                     "parcial")
    if avg > 1.03 * lim:
        return _item(name, "Steam (perfil)", exp, obs, "sem_efeito")
    if abs(p50 - 1000 / lim) <= 0.05 * 1000 / lim:
        return _item(name, "Steam (perfil)", exp, obs, "efetivo")
    return _item(name, "Steam (perfil)", exp, obs + ": frametime fora do ritmo do limite", "parcial")


# ------------------------------------------------------------ conjunto
def build_checks(snap_start, snap_end, launch_info, probe, stats, events, state_dict, probe_count=None,
                 session_started=None):
    """Lista ordenada (sem_efeito, parcial, nao_verificavel, efetivo; dentro de cada grupo, a ordem do roteiro)."""
    snap_start, snap_end = snap_start or {}, snap_end or {}
    state = state_dict or snap_start.get("machine_state") or {}
    items = [
        check_thermald(snap_start, stats, events),
        check_pl1_max(snap_start, stats),
        check_thp(snap_start, snap_end),
        check_gs_updates(snap_start, snap_end),
        check_gs_session(snap_start, events),
        check_gm_quit_gs(snap_start, snap_end, launch_info, session_started, events),
        check_steam_silent(snap_start, probe),
        check_zram(snap_start),
        check_power_profile(snap_start, state),
        check_nvidia_lock(state, stats),
        check_nvidia_power(snap_start, state, stats, snap_end),
        check_ntsync(snap_start, probe),
        check_amd(snap_start),
        check_launch_vars(launch_info),
        check_mangohud(launch_info, probe, probe_count),
        check_steam_overlay(launch_info, probe, probe_count),
        check_fps_limit(launch_info, stats),
    ]
    items = [i for i in items if i]
    return sorted(items, key=lambda i: ORDER.index(i["status"]))   # sorted é estável


def count_line(checks):
    """Linha do cabeçalho do resumo, ou None sem itens."""
    if not checks:
        return None
    n = {s: sum(1 for c in checks if c["status"] == s) for s in ORDER}
    parts = [f"{len(checks)} itens"]
    labels = (("efetivo", "efetivo", "efetivos"), ("sem_efeito", "sem efeito", "sem efeito"),
              ("parcial", "parcial", "parciais"), ("nao_verificavel", "não verificável", "não verificáveis"))
    for key, one, many in labels:
        if n[key]:
            parts.append(f"{n[key]} {one if n[key] == 1 else many}")
    return "- Verificação: " + " · ".join(parts)
