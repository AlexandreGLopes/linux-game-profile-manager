"""Registro DECLARATIVO de todas as opções de launch options.

A ORDEM da lista OPTIONS é a ordem de emissão no comando final
(ENV... wrappers... %command%). A UI agrupa por `section`.
As chaves (`key`/`value_key`) são as do JSON de perfil e NÃO devem ser renomeadas.
"""
import os
import shlex
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

ANY = "any"


@dataclass
class Section:
    id: str
    title: str
    vendors: frozenset = frozenset({ANY})
    parent: Optional[str] = None
    info: str = ""
    expanded: bool = False  # aberta por padrão?


@dataclass
class Option:
    key: str
    label: str
    tooltip: str
    section: str
    vendors: frozenset
    kind: str  # "flag" | "choice" | "text" | "int" | "flag_text" | "multi"
    emit: Callable[[Any], list]
    default: Any = None            # valor em perfil NOVO
    absent: Any = None             # valor assumido quando a chave falta num perfil carregado
    defaults_by_vendor: dict = field(default_factory=dict)
    choices: Optional[list] = None  # [(id, label)]
    group: Optional[str] = None     # só o 1º ativo do grupo é emitido
    conflicts: tuple = ()           # chaves desmarcadas quando esta é marcada
    risk: str = "safe"              # safe | experimental | debug
    requires: Optional[str] = None
    emit_to: str = "env"            # "env" | "wrapper" | "AGG" | "AGG/sub"
    parent: Optional[str] = None    # só emite se a opção-pai (flag) estiver ativa
    value_key: Optional[str] = None  # kind=flag_text: chave do texto
    placeholder: str = ""
    value_label: str = ""
    width: int = 0

    def default_for(self, vendor):
        return self.defaults_by_vendor.get(vendor, self.default)


# Agregados: variável final -> (separador, quote)
AGGREGATES = {
    "MANGOHUD_CONFIG": ",",
    "VKD3D_CONFIG": ",",
}
AGGREGATES_QUOTED = {"MANGOHUD_CONFIG"}


def V(*vendors):
    return frozenset(vendors)


# ---------- helpers de emissão ----------
def _flag(token):
    return lambda v: [token] if v else []


def _text_env(name, quote=True):
    def emit(v):
        v = (v or "").strip()
        if not v:
            return []
        return [f"{name}={shlex.quote(v) if quote else v}"]
    return emit


def _text_token(fmt):
    def emit(v):
        v = (v or "").strip()
        return [fmt.format(v)] if v else []
    return emit


def _flag_text(fmt, quote=False):
    """Emite fmt.format(texto) só se marcado e com texto."""
    def emit(v):
        enabled, text = v
        text = (text or "").strip()
        if enabled and text:
            return [fmt.format(shlex.quote(text) if quote else text)]
        return []
    return emit


def _multi_env(name):
    def emit(v):
        v = (v or "").strip()
        return [f"{name}={v}"] if v else []
    return emit


def _choice_env(name):
    def emit(v):
        return [f"{name}={v}"] if v else []
    return emit


# ---------- seções ----------
_ALL = frozenset({ANY})
SECTIONS = [
    Section("profile", "Perfil", _ALL),  # tratada à parte (sempre aberta, fora de Expander)
    Section("amd", "GPU AMD (RADV / radeonsi)", V("amd"), info=(
        "Opções do driver RADV (Mesa). As marcadas [experimental]/[debug] podem piorar a "
        "estabilidade ou a qualidade de imagem: teste uma por vez.")),
    Section("nvidia", "GPU NVIDIA", V("nvidia")),
    Section("nvidia_prime", "PRIME / híbrido", V("nvidia"), parent="nvidia"),
    Section("nvidia_driver", "Driver / cache / VSync", V("nvidia"), parent="nvidia"),
    Section(
        "intel", "Intel híbrido", V("intel"),
        info=(
            "Opções úteis quando o notebook está em On-Demand/PRIME Render Offload: "
            "a Intel/Mesa controla a saída de vídeo, enquanto a NVIDIA renderiza o jogo. "
            "Teste uma por vez, porque em jogos VKD3D a opção do VKD3D costuma ser mais importante. "
            "As opções de Mesa (vblank_mode, present mode) estão na seção \"Mesa / Vulkan\"."
        ),
    ),
    Section("mesa", "Mesa / Vulkan (AMD e Intel)", _ALL),
    Section("mangohud", "MangoHud / Monitoramento / FPS", _ALL),
    Section("mh_overlay", "Overlay", _ALL, parent="mangohud"),
    Section("mh_sensors", "Sensores", _ALL, parent="mangohud"),
    Section("mh_fps", "Métricas de FPS / quedas", _ALL, parent="mangohud"),
    Section("mh_limiter", "Limitador / present mode", _ALL, parent="mangohud"),
    Section("mh_logging", "Logging (para diagnóstico de stutter)", _ALL, parent="mangohud"),
    Section("proton", "Proton / Wine", _ALL),
    Section("dxvk", "DXVK (DX9-11)", _ALL),
    Section("vkd3d", "VKD3D-Proton (DX12)", _ALL),
    Section("vkd3d_basic", "Básico", _ALL, parent="vkd3d"),
    Section("vkd3d_present", "Present mode / FPS", _ALL, parent="vkd3d"),
    Section("vkd3d_config", "VKD3D_CONFIG", _ALL, parent="vkd3d"),
    Section("vkd3d_advanced", "Avançado / debug", _ALL, parent="vkd3d"),
    Section("system", "Sistema / wrappers", _ALL),
]
SECTIONS_BY_ID = {s.id: s for s in SECTIONS}

NV = V("nvidia")
OPTIONS: list = []


def _add(**kw):
    kw.setdefault("vendors", _ALL)
    kw.setdefault("tooltip", "")
    kw.setdefault("emit", lambda v: [])
    opt = Option(**kw)
    if opt.kind == "flag":
        opt.default = bool(opt.default)
        opt.absent = bool(opt.absent)
    elif opt.kind == "flag_text":
        if opt.default is None:
            opt.default = (False, "")
        if opt.absent is None:
            opt.absent = (False, "")
    else:
        if opt.default is None:
            opt.default = ""
        if opt.absent is None:
            opt.absent = ""
    OPTIONS.append(opt)
    return opt


def flag(key, label, section, token, tooltip="", **kw):
    return _add(key=key, label=label, section=section, kind="flag",
                emit=_flag(token), tooltip=tooltip, **kw)


# ---------------------------------------------------------------- NVIDIA / PRIME
flag("nvidia_prime", "NVIDIA Prime Render Offload", "nvidia_prime", "__NV_PRIME_RENDER_OFFLOAD=1",
     "Força o jogo a rodar na GPU NVIDIA em notebooks híbridos, sem precisar trocar o sistema inteiro para modo PRIME.",
     vendors=NV)
flag("glx_vendor", "GLX Vendor NVIDIA", "nvidia_prime", "__GLX_VENDOR_LIBRARY_NAME=nvidia",
     "Define __GLX_VENDOR_LIBRARY_NAME=nvidia. Necessário junto com Prime Render Offload para usar a NVIDIA em apps OpenGL/Proton.",
     vendors=NV)
flag("nv_optimus", "VK_LAYER_NV_optimus=NVIDIA_only", "nvidia_prime", "VK_LAYER_NV_optimus=NVIDIA_only",
     "Força o Vulkan a preferir a GPU NVIDIA quando há mais de uma GPU no sistema.", vendors=NV)

# ---------------------------------------------------------------- Mesa / Vulkan
flag("mesa_vblank_off", "vblank_mode=0", "mesa", "vblank_mode=0",
     "Tenta desativar a espera por VBlank no Mesa, principalmente para OpenGL. "
     "Pode ajudar em apps/jogos que passam pela Intel/Mesa, mas pode causar tearing.")
_add(key="mesa_vk_present_mode", label="MESA_VK_WSI_PRESENT_MODE:", section="mesa", kind="choice",
     tooltip=("Força o modo de apresentação Vulkan no WSI do Mesa. immediate é o mais próximo de VSync off: "
              "pode reduzir latência, mas pode causar tearing ou não ter efeito dependendo do compositor."),
     choices=[("", "Não forçar"), ("immediate", "immediate"), ("mailbox", "mailbox"),
              ("fifo", "fifo"), ("relaxed", "relaxed")],
     emit=_choice_env("MESA_VK_WSI_PRESENT_MODE"))

_add(key="mesa_shader_cache_max_size", label="MESA_SHADER_CACHE_MAX_SIZE:", section="mesa", kind="text",
     vendors=V("amd", "intel"), defaults_by_vendor={"amd": "10G"}, width=8, placeholder="ex: 10G",
     tooltip=("Tamanho máximo do cache de shaders do Mesa (número + K/M/G; sem unidade = GB; padrão 1 GB). "
              "Cache cheio = recompilação = stutter."),
     emit=_text_env("MESA_SHADER_CACHE_MAX_SIZE"))
_add(key="mesa_shader_cache_dir", label="MESA_SHADER_CACHE_DIR:", section="mesa", kind="text",
     vendors=V("amd", "intel"), placeholder="ex: /home/user/.cache/mesa-jogos",
     tooltip="Pasta do cache (o Mesa cria <pasta>/mesa_shader_cache). Vazio = ~/.cache/mesa_shader_cache.",
     emit=_text_env("MESA_SHADER_CACHE_DIR"))

AMDV = V("amd")
_add(key="radv_perftest", label="RADV_PERFTEST:", section="amd", kind="multi", vendors=AMDV, risk="experimental",
     choices=[("sam", "sam"), ("nosam", "nosam"), ("nggc", "nggc"), ("cswave32", "cswave32"),
              ("gewave32", "gewave32"), ("pswave32", "pswave32"), ("rtwave64", "rtwave64")],
     tooltip=("Flags de desempenho do RADV (docs do Mesa). sam: move mais objetos internos para a VRAM; "
              "nosam: desativa otimizações de VRAM visível pela CPU; nggc: culling NGG (GFX11+); "
              "cswave32/gewave32/pswave32: wave32 por estágio; rtwave64: wave64 em ray tracing. "
              "Vão para RADV_PERFTEST separadas por vírgula."),
     emit=_multi_env("RADV_PERFTEST"))
_add(key="radv_debug", label="RADV_DEBUG:", section="amd", kind="multi", vendors=AMDV, risk="debug",
     choices=[("nodcc", "nodcc"), ("nohiz", "nohiz"), ("nocache", "nocache"), ("nofastclears", "nofastclears"),
              ("syncshaders", "syncshaders"), ("info", "info")],
     tooltip=("Só para diagnóstico. nodcc/nohiz/nofastclears desligam otimizações para isolar artefatos; "
              "nocache desativa o cache de shaders (muito stutter); syncshaders serializa; info mostra dados da GPU."),
     emit=_multi_env("RADV_DEBUG"))
_add(key="radv_force_vrs", label="RADV_FORCE_VRS:", section="amd", kind="choice", vendors=AMDV, risk="experimental",
     choices=[("", "Não forçar"), ("2x2", "2x2"), ("2x1", "2x1"), ("1x2", "1x2")],
     tooltip=("Força Variable Rate Shading no RADV (GFX10.3+). Ganha FPS e piora a qualidade da imagem. "
              "Segundo a doc do Mesa, é só para testes."),
     emit=_choice_env("RADV_FORCE_VRS"))
_add(key="proton_fsr4_upgrade", label="PROTON_FSR4_UPGRADE=1", section="amd", kind="flag", vendors=AMDV,
     risk="experimental", requires="proton-ge",
     tooltip=("Troca o FSR 3.1 do jogo pelo FSR4 (RDNA4). Presente no GE-Proton e no proton-cachyos; "
              "não existe no Proton oficial da Valve."),
     emit=_flag("PROTON_FSR4_UPGRADE=1"))

# ---------------------------------------------------------------- MangoHud
_add(key="mangohud", label="Ativar MangoHud", section="mangohud", kind="flag", default=True,
     tooltip="Ativa o MangoHud. Pode mostrar FPS, frametime, uso de RAM/VRAM e limitar FPS.",
     emit=_flag("MANGOHUD=1"))

MH = "MANGOHUD_CONFIG"


def mh_flag(key, label, section, token, tooltip, default=True, **kw):
    kw.setdefault("emit_to", MH)
    return _add(key=key, label=label, section=section, kind="flag", default=default,
                emit=_flag(token), tooltip=tooltip, parent="mangohud", **kw)


_add(key="mangohud_visible", label="Mostrar overlay", section="mh_overlay", kind="flag",
     default=True, absent=True,
     tooltip="Se marcado, o MangoHud aparece na tela. Se desmarcado, usa no_display=1.",
     emit=lambda v: ["no_display=0"] if v else ["no_display=1"], emit_to=MH, parent="mangohud")
mh_flag("vram", "Mostrar VRAM", "mh_sensors", "vram=1", "Mostra uso de VRAM no MangoHud.")
mh_flag("ram", "Mostrar RAM", "mh_sensors", "ram=1", "Mostra uso de RAM no MangoHud.")
mh_flag("cpu_temp", "Mostrar temperatura CPU", "mh_sensors", "cpu_temp=1", "Mostra temperatura da CPU no MangoHud.")
mh_flag("gpu_temp", "Mostrar temperatura GPU", "mh_sensors", "gpu_temp=1", "Mostra temperatura da GPU no MangoHud.")
mh_flag("cpu_mhz", "Mostrar frequência CPU (cpu_mhz)", "mh_sensors", "cpu_mhz",
        "Mostra a frequência/clock atual da CPU no MangoHud. Útil para ver se a CPU está reduzindo clock por economia, temperatura ou limite de energia.")
mh_flag("gpu_core_clock", "Mostrar clock GPU core (gpu_core_clock)", "mh_sensors", "gpu_core_clock",
        "Mostra o clock do núcleo da GPU no MangoHud. Ajuda a ver se a placa realmente subiu clock durante o jogo.")
mh_flag("gpu_mem_clock", "Mostrar clock memória GPU (gpu_mem_clock)", "mh_sensors", "gpu_mem_clock",
        "Mostra o clock da memória/VRAM da GPU no MangoHud. Ajuda a diagnosticar se a GPU está em estado de performance ou economia.")
mh_flag("gpu_name", "Mostrar nome da GPU (gpu_name)", "mh_sensors", "gpu_name",
        "Mostra o nome da GPU que o MangoHud está associando ao jogo. Útil em notebooks híbridos para confirmar se aparece NVIDIA ou Intel.")
mh_flag("gpu_stats", "Mostrar uso da GPU (gpu_stats)", "mh_sensors", "gpu_stats",
        "Mostra estatísticas de uso da GPU. Em PRIME On-Demand pode depender da versão do MangoHud; se ficar 0%, confirme com nvidia-smi.")
mh_flag("gpu_power", "Mostrar consumo da GPU (gpu_power)", "mh_sensors", "gpu_power",
        "Mostra consumo de energia da GPU quando o MangoHud consegue ler esse sensor.")
mh_flag("present_mode", "Mostrar present mode (present_mode)", "mh_limiter", "present_mode",
        "Mostra o modo de apresentação usado pela swapchain Vulkan, como FIFO, MAILBOX ou IMMEDIATE. "
        "É útil para verificar se o VKD3D_SWAPCHAIN_PRESENT_MODE realmente foi aplicado.")
_add(key="mangohud_vsync_mode", label="Forçar present mode pelo MangoHud:", section="mh_limiter", kind="choice",
     tooltip=("Força o modo de apresentação via MangoHud usando a opção vsync=N. "
              "No seu teste: 1=IMMEDIATE, 2=MAILBOX, 3=FIFO, 4=SHARED_DEMAND_REFRESH, 5=SHARED_CONTINUOUS_REFRESH e 0=FIFO_RELAXED. "
              "Deixe 'Mostrar present mode' ativado para confirmar o modo realmente usado pelo jogo."),
     choices=[("", "Não forçar"),
              ("1", "IMMEDIATE / VSync off (vsync=1)"),
              ("2", "MAILBOX / baixa latência sem tearing (vsync=2)"),
              ("3", "FIFO / VSync clássico (vsync=3)"),
              ("0", "FIFO_RELAXED / VSync relaxado (vsync=0)"),
              ("4", "SHARED_DEMAND_REFRESH (vsync=4)"),
              ("5", "SHARED_CONTINUOUS_REFRESH (vsync=5)")],
     emit=_text_token("vsync={}"), emit_to=MH, parent="mangohud")
_add(key="gpu_list_enabled", value_key="gpu_list", label="Forçar lista de GPUs no MangoHud (gpu_list)",
     section="mh_sensors", kind="flag_text", default=(True, "1"), absent=(False, "1"),
     defaults_by_vendor={"amd": (True, "0")}, width=8,
     tooltip="Permite informar qual GPU o MangoHud deve monitorar. Ex.: 0, 1 ou 0,1. "
             "Em PRIME, às vezes a NVIDIA aparece como 1 para o MangoHud. Em GPU única (AMD) use 0.",
     emit=_flag_text("gpu_list={}"), emit_to=MH, parent="mangohud")
mh_flag("cpu_load", "Mostrar uso da CPU (cpu_load)", "mh_sensors", "cpu_load",
        "Mostra uso geral da CPU. Mais seguro que cpu_power porque não precisa liberar leitura dos contadores RAPL.")
mh_flag("core_load", "Mostrar uso por núcleo (core_load)", "mh_sensors", "core_load",
        "Mostra carga por núcleo/thread. Ajuda a identificar gargalo em um núcleo específico.")
FM = MH + "/fps_metrics"
mh_flag("fps_metric_avg", "Mostrar FPS médio (fps_metrics=avg)", "mh_fps", "avg",
        "Adiciona avg dentro de fps_metrics. Mostra a média de FPS no período medido pelo MangoHud.",
        emit_to=FM)
mh_flag("fps_metric_1_low", "Mostrar 1% low (fps_metrics=0.01)", "mh_fps", "0.01",
        "Adiciona 0.01 dentro de fps_metrics. No MangoHud 0.8.x isso representa o 1% low, útil para detectar quedas e stutter.",
        emit_to=FM)
mh_flag("fps_metric_01_low", "Mostrar 0.1% low (fps_metrics=0.001)", "mh_fps", "0.001",
        "Adiciona 0.001 dentro de fps_metrics. No MangoHud 0.8.x isso representa o 0.1% low, útil para detectar travadas curtas e fortes.",
        emit_to=FM)
_add(key="position", label="Posição:", section="mh_overlay", kind="choice", default="top-right", absent="top-right",
     choices=[(p, p) for p in ["top-right", "top-left", "bottom-right", "bottom-left"]],
     emit=_text_token("position={}"), emit_to=MH, parent="mangohud")
_add(key="background_alpha", label="Background alpha:", section="mh_overlay", kind="text",
     default="0.5", absent="0.5", width=8,
     emit=_text_token("background_alpha={}"), emit_to=MH, parent="mangohud")
mh_flag("frametime", "Mostrar frametime", "mh_fps", "frametime=1",
        "Mostra gráfico/linha de frametime. Útil para enxergar stutters.")
mh_flag("frame_timing", "Mostrar frame timing", "mh_fps", "frame_timing=1",
        "Mostra informações de timing dos frames no MangoHud.")
mh_flag("fps_method_early", "fps_limit_method=early", "mh_limiter", "fps_limit_method=early",
        "Usa o método early do limitador do MangoHud. Pode melhorar frame pacing em alguns jogos, mas em outros pode causar judder.",
        default=False)
_add(key="fps_limit_enabled", value_key="fps_limit", label="Limitar FPS", value_label="FPS:",
     section="mh_limiter", kind="flag_text", default=(True, "60"), absent=(False, "60"), width=8,
     tooltip="Ativa fps_limit no MangoHud.",
     emit=_flag_text("fps_limit={}"), emit_to=MH, parent="mangohud")

_add(key="log_output_folder_enabled", value_key="log_output_folder", label="output_folder", value_label="",
     section="mh_logging", kind="flag_text", default=(False, "~/.local/share/game-profile-manager/mangologs"),
     absent=(False, ""), width=36,
     tooltip="Pasta onde o MangoHud grava os CSVs de frametime (obrigatório para logging). ~ é expandido ao gerar o comando.",
     emit=lambda v: ["output_folder=" + os.path.expanduser(v[1].strip())] if v[0] and v[1].strip() else [],
     emit_to=MH, parent="mangohud")
_add(key="log_interval_enabled", value_key="log_interval", label="log_interval", section="mh_logging",
     kind="flag_text", default=(False, "0"), absent=(False, "0"), width=6,
     tooltip="Intervalo do log em ms. 0 = todo frame (necessário para detectar stutter).",
     emit=_flag_text("log_interval={}"), emit_to=MH, parent="mangohud")
_add(key="autostart_log_enabled", value_key="autostart_log", label="autostart_log (segundos)",
     section="mh_logging", kind="flag_text", default=(False, "1"), absent=(False, "1"), width=6,
     tooltip="Começa a gravar o log automaticamente X segundos depois de abrir o jogo.",
     emit=_flag_text("autostart_log={}"), emit_to=MH, parent="mangohud")
_add(key="log_duration_enabled", value_key="log_duration", label="log_duration (segundos)",
     section="mh_logging", kind="flag_text", default=(False, ""), absent=(False, ""), width=6,
     tooltip="Duração do log em segundos. Desmarcado = grava até parar.",
     emit=_flag_text("log_duration={}"), emit_to=MH, parent="mangohud")
_add(key="toggle_logging_enabled", value_key="toggle_logging", label="toggle_logging (atalho)",
     section="mh_logging", kind="flag_text", default=(False, "Shift_L+F2"), absent=(False, "Shift_L+F2"), width=12,
     tooltip="Atalho (dentro do jogo) para iniciar/parar o log. Padrão do MangoHud: Shift_L+F2.",
     emit=_flag_text("toggle_logging={}"), emit_to=MH, parent="mangohud")
flag("log_versioning", "log_versioning", "mh_logging", "log_versioning",
     "Adiciona cabeçalhos/versionamento ao log (formato não aceito no flightlessmango.com).",
     default=False, emit_to=MH, parent="mangohud")

# ---------------------------------------------------------------- DXVK
flag("dxvk_async", "DXVK_ASYNC=1", "dxvk", "DXVK_ASYNC=1",
     "Compila shaders de forma assíncrona. No DXVK 2.x (que usa Graphics Pipeline Library) a variável é "
     "ignorada no DXVK oficial; só forks (proton-cachyos/GE) ainda a leem. Não afeta jogos DX12/VKD3D.")
flag("dxvk_state_cache", "DXVK_STATE_CACHE=1", "dxvk", "DXVK_STATE_CACHE=1",
     "Cache de estado do DXVK. Nos scripts do GE-Proton10-34 e do proton-cachyos instalados esta variável "
     "não é lida (removida no DXVK 2.x); mantida só por compatibilidade com perfis antigos.")
_add(key="dxvk_frame_rate", label="DXVK_FRAME_RATE:", section="dxvk", kind="text", width=8,
     tooltip="Limitador de FPS interno do DXVK (DX9-11). O Proton o repassa ao DXVK. 0 = sem limite.",
     emit=_text_env("DXVK_FRAME_RATE", quote=False))
_add(key="dxvk_hud", label="DXVK_HUD:", section="dxvk", kind="text", width=18, risk="debug", placeholder="ex: compiler",
     tooltip="HUD do DXVK. 'compiler' mostra na tela quando um shader está sendo compilado: prova direta de stutter de shader.",
     emit=_text_env("DXVK_HUD"))

# ---------------------------------------------------------------- VKD3D / Proton
flag("vkd3d_shader_cache", "VKD3D_SHADER_CACHE=1", "vkd3d_basic", "VKD3D_SHADER_CACHE=1",
     "Ativa/força cache de shader do VKD3D. Em Proton moderno normalmente já vem ativo.",
     default=True, defaults_by_vendor={"amd": False})
flag("proton_ntsync", "PROTON_USE_NTSYNC=1", "proton", "PROTON_USE_NTSYNC=1",
     "Pede NTSYNC ao Proton. Só funciona com /dev/ntsync (módulo do kernel carregado). Nos scripts do GE-Proton10-34 "
     "esta variável não é lida: o ntsync é usado automaticamente quando /dev/ntsync existe (PROTON_NO_NTSYNC=1 desativa).",
     default=True)
flag("vkd3d_heap", "PROTON_VKD3D_HEAP=1", "proton", "PROTON_VKD3D_HEAP=1",
     "Ajuste de heap/memória do VKD3D usado por alguns usuários para estabilidade.",
     default=True, defaults_by_vendor={"amd": False})
flag("proton_no_32bit", "PROTON_NVIDIA_LIBS_NO_32BIT=1", "nvidia", "PROTON_NVIDIA_LIBS_NO_32BIT=1",
     "Evita bibliotecas NVIDIA 32-bit no Proton. Use apenas se souber que o jogo não precisa delas.",
     default=True, vendors=NV)
flag("proton_seccomp", "PROTON_USE_SECCOMP=1", "proton", "PROTON_USE_SECCOMP=1",
     "Opção experimental/legada do Proton. Não é específica do VKD3D.", risk="experimental")

flag("proton_enable_wayland", "PROTON_ENABLE_WAYLAND=1", "proton", "PROTON_ENABLE_WAYLAND=1",
     "Driver Wayland nativo do Wine (GE-Proton e proton-cachyos). Pode melhorar o frame pacing no Wayland; experimental.",
     risk="experimental", requires="proton-ge")
flag("proton_enable_hdr", "PROTON_ENABLE_HDR=1", "proton", "PROTON_ENABLE_HDR=1",
     "HDR (define DXVK_HDR=1). Exige Wayland nativo e monitor/compositor com HDR. Presente no GE-Proton; "
     "não encontrado no proton-cachyos instalado.", risk="experimental", requires="proton-ge")
flag("proton_log", "PROTON_LOG=1", "proton", "PROTON_LOG=1",
     "Gera ~/steam-<appid>.log (usado pela aba Diagnóstico). Deixa o jogo mais lento: use só para diagnóstico.",
     risk="debug")

_LOG_LEVELS = [("", "(não definir)")] + [(v, v) for v in ["none", "err", "warn", "info", "fixme", "trace"]]
_add(key="vkd3d_debug", label="VKD3D_DEBUG:", section="vkd3d_basic", kind="choice",
     default="none", absent="none", choices=_LOG_LEVELS,
     tooltip="Controla logs do VKD3D-Proton. none desativa logs; trace gera muito log.",
     emit=_choice_env("VKD3D_DEBUG"))
_add(key="vkd3d_shader_debug", label="VKD3D_SHADER_DEBUG:", section="vkd3d_advanced", kind="choice",
     choices=_LOG_LEVELS, risk="debug",
     tooltip="Controla logs dos compiladores de shader. Use só para diagnóstico.",
     emit=_choice_env("VKD3D_SHADER_DEBUG"))

_PRESENT_GROUP = ("vkd3d_present_immediate", "vkd3d_present_mailbox", "vkd3d_present_fifo")
_add(key="vkd3d_present_immediate", label="VKD3D_SWAPCHAIN_PRESENT_MODE=IMMEDIATE", section="vkd3d_present",
     kind="flag", group="vkd3d_present", conflicts=("vkd3d_present_mailbox", "vkd3d_present_fifo"),
     tooltip=("Apresenta o frame imediatamente quando possível. É o teste mais parecido com VSync off: "
              "pode reduzir latência, mas pode causar tearing ou piorar frame pacing dependendo do compositor."),
     emit=_flag("VKD3D_SWAPCHAIN_PRESENT_MODE=IMMEDIATE"))
_add(key="vkd3d_present_mailbox", label="VKD3D_SWAPCHAIN_PRESENT_MODE=MAILBOX", section="vkd3d_present",
     kind="flag", group="vkd3d_present", conflicts=("vkd3d_present_immediate", "vkd3d_present_fifo"),
     tooltip=("Modo de baixa latência com descarte de frames antigos quando suportado. "
              "Pode suavizar melhor que IMMEDIATE em alguns cenários, mas depende do driver/compositor."),
     emit=_flag("VKD3D_SWAPCHAIN_PRESENT_MODE=MAILBOX"))
_add(key="vkd3d_present_fifo", label="VKD3D_SWAPCHAIN_PRESENT_MODE=FIFO", section="vkd3d_present",
     kind="flag", group="vkd3d_present", conflicts=("vkd3d_present_immediate", "vkd3d_present_mailbox"),
     tooltip=("Modo sincronizado com a fila de apresentação, geralmente equivalente a VSync ligado. "
              "Útil para comparar estabilidade/frame pacing contra IMMEDIATE e MAILBOX."),
     emit=_flag("VKD3D_SWAPCHAIN_PRESENT_MODE=FIFO"))
_add(key="vkd3d_frame_rate", label="VKD3D_FRAME_RATE:", section="vkd3d_present", kind="text", width=8,
     tooltip="Limita FPS pelo VKD3D. 0 destrava; valor positivo limita.",
     emit=_text_env("VKD3D_FRAME_RATE", quote=False))


def adv(key, name, example, tooltip):
    _add(key=key, label=name + ":", section="vkd3d_advanced", kind="text", placeholder=example,
         tooltip=tooltip, emit=_text_env(name), risk="debug")


adv("vkd3d_log_file", "VKD3D_LOG_FILE", "ex: /tmp/vkd3d.log", "Redireciona logs do VKD3D para um arquivo.")
adv("vkd3d_vulkan_device", "VKD3D_VULKAN_DEVICE", "ex: 0", "Índice zero-based do dispositivo Vulkan.")
adv("vkd3d_filter_device", "VKD3D_FILTER_DEVICE_NAME", "ex: NVIDIA", "Filtra dispositivos Vulkan pelo nome.")
adv("vkd3d_disable_extensions", "VKD3D_DISABLE_EXTENSIONS", "separado por vírgula",
    "Lista de extensões Vulkan que o VKD3D-Proton não deve usar.")
adv("vkd3d_shader_cache_path", "VKD3D_SHADER_CACHE_PATH", "ex: /home/user/cache ou 0",
    "Diretório customizado do cache. Use 0 para desabilitar cache interno.")
adv("vkd3d_profile_path", "VKD3D_PROFILE_PATH", "", "Usado apenas em builds com profiling habilitado.")
adv("vkd3d_shader_dump_path", "VKD3D_SHADER_DUMP_PATH", "", "Debug avançado: caminho para dump de shaders.")
adv("vkd3d_shader_override", "VKD3D_SHADER_OVERRIDE", "", "Debug avançado: caminho para shaders substitutos.")
adv("vkd3d_auto_capture_shader", "VKD3D_AUTO_CAPTURE_SHADER", "",
    "Debug avançado/RenderDoc: captura ao encontrar shader específico.")
adv("vkd3d_auto_capture_counts", "VKD3D_AUTO_CAPTURE_COUNTS", "",
    "Debug avançado/RenderDoc: lista de submissões para capturar.")

VC = "VKD3D_CONFIG"


def vc(key, token, tooltip, **kw):
    kw.setdefault("emit_to", VC)
    return _add(key=key, label=token, section="vkd3d_config", kind="flag",
                emit=_flag(token), tooltip=tooltip, **kw)


vc("vkd3d_vk_debug", "vk_debug", "Ativa extensões Vulkan de debug e camada de validação. Use só para diagnóstico.", risk="debug")
vc("vkd3d_skip_workarounds", "skip_application_workarounds", "Ignora workarounds específicos por jogo. Use só para teste/debug.", risk="debug")
vc("vkd3d_nodxr", "nodxr", "Desativa suporte a DXR/Ray Tracing.", conflicts=("vkd3d_dxr", "vkd3d_dxr12"))
vc("vkd3d_dxr", "dxr", "Força DXR mesmo quando considerado inseguro.", conflicts=("vkd3d_nodxr",))
vc("vkd3d_dxr12", "dxr12", "Ativa suporte experimental a DXR 1.2 se VK_EXT_opacity_micromap estiver disponível.",
   conflicts=("vkd3d_nodxr",), risk="experimental")
vc("vkd3d_force_static_cbv", "force_static_cbv",
   "Speed hack inseguro em NVIDIA. Pode melhorar performance em alguns jogos, mas pode causar bugs.",
   vendors=NV, risk="experimental")
vc("vkd3d_single_queue", "single_queue", "Não usa filas assíncronas de compute/transfer.")
vc("vkd3d_no_upload_hvv", "no_upload_hvv",
   "Bloqueia uso de VRAM host-visible/ReBAR para UPLOAD heap. Pode poupar VRAM, mas pode reduzir performance.")
vc("vkd3d_force_host_cached", "force_host_cached", "Força alocações host-visible como CACHED. Mais útil para captures/debug.", risk="debug")
vc("vkd3d_no_invariant_position", "no_invariant_position",
   "Evita workaround de invariant position, que é ativado por padrão.")
vc("vkd3d_pipeline_library_app_cache", "pipeline_library_app_cache",
   "Usa cache de pipeline gerenciado pela aplicação em vez do cache interno do vkd3d-proton.")
vc("vkd3d_breadcrumbs", "breadcrumbs",
   "Debug de GPU hangs. Instrumenta command lists e escreve informações em logs em caso de crash/timeout.", risk="debug")
vc("vkd3d_descriptor_qa_checks", "descriptor_qa_checks",
   "Somente builds com descriptor QA habilitado. Instrumenta shaders para checar acessos inválidos.", risk="debug")

flag("dxvk_enable_nvapi", "DXVK_ENABLE_NVAPI=1", "nvidia", "DXVK_ENABLE_NVAPI=1",
     "Habilita o NVAPI no DXVK (necessário para DLSS em alguns jogos). Lido pelos scripts do Proton instalados.",
     vendors=NV)

# ---------------------------------------------------------------- NVIDIA driver / cache / VSync
flag("gl_shader_cache", "__GL_SHADER_DISK_CACHE=1", "nvidia_driver", "__GL_SHADER_DISK_CACHE=1",
     "Ativa cache de shaders do driver NVIDIA em disco.", default=True, vendors=NV)
_add(key="gl_shader_cache_size_enabled", value_key="gl_shader_cache_size", label="__GL_SHADER_DISK_CACHE_SIZE",
     value_label="Tamanho cache:", section="nvidia_driver", kind="flag_text",
     default=(True, "1000000000"), absent=(False, "1000000000"), width=14, vendors=NV,
     tooltip="Define o tamanho máximo do cache de shader da NVIDIA.",
     emit=_flag_text("__GL_SHADER_DISK_CACHE_SIZE={}"))
flag("gl_threaded", "__GL_THREADED_OPTIMIZATIONS=1", "nvidia_driver", "__GL_THREADED_OPTIMIZATIONS=1",
     "Ativa otimizações multithread do driver NVIDIA. Pode ajudar em alguns jogos.", default=True, vendors=NV)
flag("gl_vsync_off", "__GL_SYNC_TO_VBLANK=0", "nvidia_driver", "__GL_SYNC_TO_VBLANK=0",
     "Desativa VSync no driver NVIDIA. Pode reduzir input lag, mas pode causar tearing se não houver VRR/limitador.",
     default=True, vendors=NV)
flag("gl_skip_cleanup", "__GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1", "nvidia_driver",
     "__GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1",
     "Evita limpeza automática do cache de shader NVIDIA. Pode ocupar mais disco, mas preserva cache.",
     default=True, vendors=NV)
flag("gl_max_frames", "__GL_MaxFramesAllowed=1", "nvidia_driver", "__GL_MaxFramesAllowed=1",
     "Limita o número de frames em fila no driver NVIDIA. Pode melhorar frame pacing e reduzir stutter.",
     default=True, vendors=NV)

# ---------------------------------------------------------------- Sistema / wrappers
_add(key="gamemode", label="GameMode", section="system", kind="flag", default=True,
     tooltip="Usa o Feral GameMode para colocar o sistema em perfil de maior desempenho enquanto o jogo roda.",
     emit=_flag("gamemoderun"), emit_to="wrapper")

_add(key="gamescope", label="gamescope", section="system", kind="flag", risk="experimental",
     tooltip=("Roda o jogo dentro do gamescope (compositor de jogos). Sem pacote no Ubuntu 24.04: "
              "só habilita se o binário existir (veja a aba Ferramentas)."),
     emit=_flag("gamescope --"), emit_to="wrapper", requires="bin:gamescope")

OPTIONS_BY_KEY = {o.key: o for o in OPTIONS}


def known_keys() -> set:
    keys = {"profile_name", "schema_version"}
    for o in OPTIONS:
        keys.add(o.key)
        if o.value_key:
            keys.add(o.value_key)
    return keys


def options_in(section_id):
    return [o for o in OPTIONS if o.section == section_id]
