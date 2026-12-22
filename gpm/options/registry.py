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
    emit_to: str = "env"            # "env" | "wrapper" | "args:<wrapper>" | "AGG" | "AGG/sub"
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

# Wrappers que recebem argumentos de outras opções (emit_to="args:<chave do wrapper>"):
# chave -> token que fecha os argumentos.
WRAPPER_ARGS_END = {"gamescope": "--"}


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
    Section("gamescope", "gamescope", _ALL, info=(
        "O gamescope é um compositor da Valve que roda o jogo dentro de uma janela própria. Serve para forçar "
        "resolução e taxa, fazer upscale (FSR/NIS) de uma resolução menor, limitar FPS, ligar VRR e HDR, e "
        "isolar jogos que brigam com o desktop (tela cheia, mouse, alt-tab).\n\n"
        "Como usar: marque \"Usar gamescope\" e escolha as opções nas subseções; elas só entram no comando com "
        "ele marcado. O app gera \"gamescope <opções> -- %command%\". Passe o mouse sobre cada opção para ver "
        "o que ela faz e os valores aceitos.\n\n"
        "Exemplo de upscale: resolução de saída 1920x1080 + resolução do jogo 1280x720 + filtro FSR.\n\n"
        "Atalhos durante o jogo: Super+F tela cheia, Super+U liga/desliga FSR, Super+Y NIS, Super+N "
        "nearest, Super+I/Super+O nitidez do FSR, Super+S captura de tela, Super+G prende o teclado.\n\n"
        "Opções raras (VR, Steam Deck, modo embedded) não têm caixa própria: use \"Argumentos extras\".")),
    Section("gs_display", "Resolução e janela", _ALL, parent="gamescope"),
    Section("gs_scale", "Upscale e nitidez", _ALL, parent="gamescope"),
    Section("gs_fps", "FPS e sincronia", _ALL, parent="gamescope"),
    Section("gs_hdr", "HDR", _ALL, parent="gamescope"),
    Section("gs_input", "Mouse e teclado", _ALL, parent="gamescope"),
    Section("gs_advanced", "Avançado / debug", _ALL, parent="gamescope"),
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
flag("proton_dlss_indicator", "PROTON_DLSS_INDICATOR=1", "nvidia", "PROTON_DLSS_INDICATOR=1",
     "Mostra na tela o indicador do DLSS e do Frame Generation (o Proton define "
     "DXVK_NVAPI_SET_NGX_DEBUG_OPTIONS=DLSSIndicator=1024,DLSSGIndicator=2). Útil para conferir se o DLSS está ativo. "
     "Fonte: scripts do GE-Proton10-34 e do proton-cachyos-11.0 (PROTON_DLSS_INDICATOR); o Proton da Valve não foi verificado.",
     vendors=NV)
flag("proton_dlss_upgrade", "PROTON_DLSS_UPGRADE=1", "nvidia", "PROTON_DLSS_UPGRADE=1",
     "Atualiza automaticamente os DLLs do DLSS do jogo para a versão padrão do Proton (baixa os arquivos na primeira "
     "execução: precisa de internet) e pode mudar a imagem ou quebrar jogos; teste um de cada vez. "
     "Fonte: protonfixes/upscalers.py do GE-Proton10-34 e do proton-cachyos-11.0 (PROTON_DLSS_UPGRADE); "
     "o Proton da Valve não foi verificado.",
     vendors=NV)
_add(key="nvapi_drs_enabled", value_key="nvapi_drs_settings", label="DXVK_NVAPI_DRS_SETTINGS",
     value_label="Valor:", section="nvidia", kind="flag_text",
     default=(False, ""), absent=(False, ""), width=30, vendors=NV,
     tooltip=("Passa configurações do driver (DRS) ao dxvk-nvapi, no formato configuração=valor separadas por vírgula. "
              "Exemplo: NGX_DLSS_FG_OVERRIDE=on (nome e valor sem diferenciar maiúsculas). Os nomes aceitos estão no "
              "README do dxvk-nvapi. Fonte: README do dxvk-nvapi (jp7677/dxvk-nvapi). Presente no nvapi do "
              "proton-cachyos-11.0; o do GE-Proton10-34 não tem esta variável (só as dedicadas DXVK_NVAPI_DRS_<nome>)."),
     emit=_flag_text("DXVK_NVAPI_DRS_SETTINGS={}", quote=True))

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

flag("steam_overlay_off", "Desativar overlay da Steam (DISABLE_VK_LAYER_VALVE_steam_overlay_1=1)", "system",
     "DISABLE_VK_LAYER_VALVE_steam_overlay_1=1",
     "Desliga a camada Vulkan do overlay da Steam só neste jogo (jogos via Proton/DXVK/VKD3D e Vulkan nativo). "
     "O overlay é uma das fontes de uso de CPU do steamwebhelper durante o jogo. "
     "Perde-se o Shift+Tab da Steam; as conquistas continuam.",
     default=False)

_add(key="gamescope", label="Usar gamescope", section="gamescope", kind="flag", risk="experimental",
     tooltip=("Roda o jogo dentro do gamescope (compositor de jogos da Valve). Sem isso marcado, nenhuma opção "
              "desta seção entra no comando. Só habilita se o binário existir (veja a aba Ferramentas). "
              "Na NVIDIA o gamescope exige nvidia-drm.modeset=1 (veja o checklist de kernel na aba Máquina)."),
     emit=_flag("gamescope"), emit_to="wrapper", requires="bin:gamescope")


# ---------------------------------------------------------------- gamescope (argumentos)
def _gs_res(width_flag, height_flag):
    def emit(v):
        v = (v or "").strip()
        if not v:
            return []
        w, _, h = v.partition("x")
        return [f"{width_flag} {w} {height_flag} {h}"]
    return emit


def _gs_choice(fmt):
    def emit(v):
        v = (v or "").strip()
        return [fmt.format(v)] if v else []
    return emit


def _gs_raw(v):
    v = (v or "").strip()
    return [v] if v else []


_RESOLUTIONS = [("", "Não definir"), ("1280x720", "1280x720 (720p)"), ("1280x800", "1280x800 (16:10)"),
                ("1366x768", "1366x768"), ("1600x900", "1600x900"), ("1920x1080", "1920x1080 (1080p)"),
                ("1920x1200", "1920x1200 (16:10)"), ("2560x1080", "2560x1080 (ultrawide)"),
                ("2560x1440", "2560x1440 (1440p)"), ("3440x1440", "3440x1440 (ultrawide)"),
                ("3840x2160", "3840x2160 (4K)")]
_GAME_RESOLUTIONS = _RESOLUTIONS[:1] + [("960x540", "960x540 (1/4 de 1080p)"), ("1024x576", "1024x576")] \
    + _RESOLUTIONS[1:]


def gs(key, label, section, tooltip, **kw):
    """Opção de argumento do gamescope: só emite com 'Usar gamescope' marcado."""
    kw.setdefault("emit_to", "args:gamescope")
    kw.setdefault("parent", "gamescope")
    kw.setdefault("requires", "bin:gamescope")
    return _add(key=key, label=label, section=section, tooltip=tooltip, **kw)


def gs_flag(key, label, section, token, tooltip, **kw):
    return gs(key, label, section, tooltip, kind="flag", emit=_flag(token), **kw)


def gs_value(key, label, section, fmt, tooltip, placeholder, quote=True, width=8, **kw):
    return gs(key, label, section, tooltip, kind="flag_text", value_key=f"{key}_value",
              emit=_flag_text(fmt, quote=quote), placeholder=placeholder, width=width, **kw)


# Resolução e janela
gs("gs_output_res", "Resolução de saída (-W/-H):", "gs_display", kind="choice", choices=_RESOLUTIONS,
   emit=_gs_res("-W", "-H"),
   tooltip=("Tamanho da janela/tela do gamescope. Normalmente a resolução nativa do monitor "
            "(ex: 1920x1080). Sem valor, o gamescope usa 1280x720."))
gs("gs_game_res", "Resolução do jogo (-w/-h):", "gs_display", kind="choice", choices=_GAME_RESOLUTIONS,
   emit=_gs_res("-w", "-h"),
   tooltip=("Resolução em que o jogo renderiza. Se for menor que a de saída, o gamescope faz o upscale "
            "(escolha o filtro em \"Upscale e nitidez\"). Sem valor, o jogo usa a resolução de saída."))
gs("gs_window", "Modo de janela:", "gs_display", kind="choice",
   choices=[("", "Janela normal"), ("-f", "Tela cheia (-f)"), ("-b", "Sem borda (-b)")],
   emit=_gs_choice("{}"),
   tooltip=("Tela cheia (-f) ocupa o monitor inteiro; sem borda (-b) é uma janela sem decoração. "
            "Super+F alterna a tela cheia durante o jogo."))
gs_flag("gs_force_win_fullscreen", "Forçar janelas do jogo em tela cheia", "gs_display",
        "--force-windows-fullscreen",
        "Faz as janelas do jogo ocuparem toda a área do gamescope. Ajuda jogos que abrem em janela pequena "
        "ou com borda dentro do gamescope.")
gs_value("gs_display_index", "Monitor (--display-index)", "gs_display", "--display-index {}",
         "Força o monitor em que a janela do gamescope abre. Número do monitor começando em 0 "
         "(ex: 0 = primeiro, 1 = segundo).", "ex: 0", width=4)

# Upscale e nitidez
gs("gs_filter", "Filtro de upscale (-F):", "gs_scale", kind="choice",
   choices=[("", "Padrão (linear)"), ("fsr", "FSR 1.0 (AMD)"), ("nis", "NIS (NVIDIA Image Scaling)"),
            ("linear", "linear"), ("nearest", "nearest (pixels nítidos)"), ("pixel", "pixel (pixel art)")],
   emit=_gs_choice("-F {}"),
   tooltip=("Como a imagem do jogo é ampliada até a resolução de saída. FSR e NIS dão imagem mais nítida "
            "ao renderizar abaixo da nativa e funcionam em qualquer GPU. nearest e pixel são para jogos "
            "retrô/pixel art. Só faz diferença se a resolução do jogo for menor que a de saída."))
gs("gs_scaler", "Modo de escala (-S):", "gs_scale", kind="choice",
   choices=[("", "Padrão (auto)"), ("auto", "auto"), ("integer", "integer (múltiplos inteiros)"),
            ("fit", "fit (mantém proporção)"), ("fill", "fill (preenche, corta bordas)"),
            ("stretch", "stretch (estica)")],
   emit=_gs_choice("-S {}"),
   tooltip=("Como encaixar a imagem do jogo na saída. fit mantém a proporção com barras pretas; fill preenche "
            "cortando as bordas; stretch distorce; integer só amplia em múltiplos inteiros (bom para pixel art)."))
gs_value("gs_sharpness", "Nitidez FSR/NIS (--sharpness)", "gs_scale", "--sharpness {}",
         "Nitidez do upscaler: de 0 (máxima) a 20 (mínima). O padrão do gamescope é 2. "
         "Também ajusta durante o jogo com Super+I/Super+O.", "0 a 20", width=7)
gs_value("gs_max_scale", "Escala máxima (-m)", "gs_scale", "-m {}",
         "Fator máximo de ampliação (número decimal, ex: 2 ou 1.5). Limita o quanto a imagem pode ser "
         "esticada; o resto vira borda preta.", "ex: 2", width=5)

# FPS e sincronia
gs_value("gs_refresh", "Taxa/limite de FPS do jogo (-r)", "gs_fps", "-r {}",
         "Taxa de atualização do jogo dentro do gamescope, que na prática limita o FPS. Valores comuns: "
         "30, 40, 60, 75, 90, 120, 144, 165. Use a taxa do monitor (ex: 144) ou um divisor dela "
         "(72, 48) para frame pacing uniforme.", "ex: 60", width=5)
gs_value("gs_framerate_limit", "Limite por divisor (--framerate-limit)", "gs_fps", "--framerate-limit {}",
         "Limite simples de FPS calculado como divisor da taxa do monitor, arredondando para baixo. "
         "Ex.: em 144 Hz, 72 dá 72 FPS, 50 também dá 72 (144/2) e 40 dá 48 (144/3). 0 desativa. Prefira o -r acima para limitar.",
         "ex: 72", width=5)
gs_value("gs_unfocused_refresh", "FPS sem foco (-o)", "gs_fps", "-o {}",
         "Taxa do jogo quando a janela do gamescope perde o foco (alt-tab). Economiza GPU/energia com o jogo "
         "em segundo plano. Valores comuns: 5, 10, 15, 30.", "ex: 10", width=5)
gs_flag("gs_adaptive_sync", "VRR / FreeSync (--adaptive-sync)", "gs_fps", "--adaptive-sync",
        "Liga a taxa variável (VRR/FreeSync) se o monitor e o compositor suportarem. No GNOME, o VRR precisa "
        "estar ligado no Mutter (recurso experimental do GNOME) e geralmente só funciona em tela cheia.")
gs_flag("gs_immediate_flips", "Flips imediatos (--immediate-flips)", "gs_fps", "--immediate-flips",
        "Apresenta os quadros sem esperar o VBlank: menos latência, mas pode ter tearing. Só vale no modo "
        "embedded (gamescope como sessão, backend drm); em janela no GNOME não tem efeito.", risk="experimental")
gs_flag("gs_rt", "Prioridade de tempo real (--rt)", "gs_fps", "--rt",
        "Usa escalonamento em tempo real para o gamescope, o que pode reduzir travadas do compositor. "
        "Exige permissão (cap_sys_nice no binário); sem ela, a opção é ignorada com um aviso.",
        risk="experimental")

# HDR
gs_flag("gs_hdr", "HDR (--hdr-enabled)", "gs_hdr", "--hdr-enabled",
        "Liga a saída HDR do gamescope. Precisa de monitor HDR e de compositor com HDR: em janela no GNOME 46 "
        "normalmente não funciona (funciona no KDE Plasma 6 ou com o gamescope como sessão). Marque também "
        "\"Variáveis HDR do jogo\". Sem HDR ativo, conteúdo HDR vira SDR por tone mapping.", risk="experimental")
_add(key="gs_hdr_env", label="Variáveis HDR do jogo (ENABLE_GAMESCOPE_WSI=1 DXVK_HDR=1)", section="gs_hdr",
     kind="flag", parent="gamescope", requires="bin:gamescope", risk="experimental",
     tooltip=("Liga a camada WSI do gamescope e o HDR do DXVK para o jogo conseguir mandar imagem HDR ao "
              "gamescope. Use junto com --hdr-enabled. Jogos DX12 (VKD3D) também usam essa camada."),
     emit=lambda v: ["ENABLE_GAMESCOPE_WSI=1", "DXVK_HDR=1"] if v else [])
gs_value("gs_hdr_sdr_nits", "Brilho do SDR no HDR (--hdr-sdr-content-nits)", "gs_hdr", "--hdr-sdr-content-nits {}",
         "Brilho, em nits, do conteúdo SDR (menus, overlay) mostrado com HDR ligado. Padrão 400. "
         "Faixa útil: 100 a 600.", "ex: 400", width=7)
gs_flag("gs_hdr_itm", "SDR → HDR (--hdr-itm-enabled)", "gs_hdr", "--hdr-itm-enabled",
        "Inverse tone mapping: converte jogos SDR em HDR. Ajuste com as duas opções abaixo.")
gs_value("gs_hdr_itm_sdr_nits", "ITM: brilho de entrada SDR (--hdr-itm-sdr-nits)", "gs_hdr",
         "--hdr-itm-sdr-nits {}",
         "Brilho, em nits, que o SDR de entrada representa no inverse tone mapping. Padrão 100, máximo 1000.",
         "ex: 100", width=5)
gs_value("gs_hdr_itm_target_nits", "ITM: brilho alvo (--hdr-itm-target-nits)", "gs_hdr", "--hdr-itm-target-nits {}",
         "Brilho máximo, em nits, do resultado do inverse tone mapping. Padrão 1000, máximo 10000. "
         "Use o pico do seu monitor (ex: 400, 600, 1000).", "ex: 1000", width=6)
gs_value("gs_sdr_gamut", "Largura do gamut SDR (--sdr-gamut-wideness)", "gs_hdr", "--sdr-gamut-wideness {}",
         "Quanto expandir as cores do conteúdo SDR: número de 0 (cores fiéis) a 1 (mais saturadas).",
         "0 a 1", width=5)

# Mouse e teclado
gs_flag("gs_grab", "Prender o teclado (-g)", "gs_input", "-g",
        "Captura o teclado: atalhos do sistema (Super, Alt+Tab) vão para o jogo. Super+G alterna durante o jogo.")
gs_flag("gs_force_grab_cursor", "Mouse sempre relativo (--force-grab-cursor)", "gs_input", "--force-grab-cursor",
        "Mantém o mouse sempre em modo relativo. Resolve câmera que gira errado, cursor que escapa da janela ou "
        "mira travando em jogos de tiro.")
gs_value("gs_mouse_sens", "Sensibilidade do mouse (-s)", "gs_input", "-s {}",
         "Multiplica o movimento do mouse por um número decimal (ex: 0.5 = metade, 1.5 = 50% mais rápido).",
         "ex: 1.0", width=5)
gs_value("gs_hide_cursor", "Esconder cursor após (-C, ms)", "gs_input", "-C {}",
         "Esconde o cursor depois de parado por esse tempo, em milissegundos (ex: 1000 = 1 s, 3000 = 3 s).",
         "ex: 3000", width=6)

# Avançado / debug
gs_flag("gs_mangoapp", "Overlay MangoHud do gamescope (--mangoapp)", "gs_advanced", "--mangoapp",
        "Mostra o MangoHud pelo próprio gamescope. Com o gamescope, a doc recomenda isso no lugar de MANGOHUD=1: "
        "desmarque \"Ativar MangoHud\" para não ter dois overlays. O MANGOHUD_CONFIG gerado continua valendo.")
gs_flag("gs_steam", "Integração com a Steam (-e)", "gs_advanced", "-e",
        "Ativa a integração com a Steam (usada quando a própria Steam roda dentro do gamescope, como no Steam "
        "Deck). Para um jogo isolado normalmente não é preciso.")
gs_flag("gs_expose_wayland", "Clientes Wayland (--expose-wayland)", "gs_advanced", "--expose-wayland",
        "Aceita apps Wayland nativos dentro do gamescope, além do XWayland. Jogos via Proton usam X11, "
        "então em geral não muda nada.", risk="experimental")
gs("gs_backend", "Backend (--backend):", "gs_advanced", kind="choice",
   choices=[("", "Padrão (auto)"), ("auto", "auto"), ("sdl", "sdl (janela)"), ("wayland", "wayland (janela)"),
            ("drm", "drm (sessão própria, só fora do desktop)"), ("headless", "headless (sem janela)")],
   emit=_gs_choice("--backend {}"),
   tooltip=("Como o gamescope mostra a imagem. auto escolhe sozinho; sdl e wayland abrem uma janela no desktop "
            "(tente trocar se a janela não abrir ou travar); drm só funciona fora do GNOME (TTY/sessão própria); "
            "headless não mostra nada (testes)."), risk="experimental")
gs_value("gs_vk_device", "GPU do compositor (--prefer-vk-device)", "gs_advanced", "--prefer-vk-device {}",
         "Escolhe a GPU que o gamescope usa para compor, no formato vendor:device em hexadecimal (veja lspci -nn). "
         "Ex.: 1002:7590 (AMD RX 9060 XT). Útil em notebook híbrido.", "ex: 1002:7590", width=10)
gs_value("gs_reshade", "Shader ReShade (--reshade-effect)", "gs_advanced", "--reshade-effect {}",
         "Nome do arquivo de efeito ReShade (.fx) em /usr/share/gamescope/reshade/Shaders ou "
         "~/.local/share/gamescope/reshade/Shaders.", "ex: CAS.fx", width=16, risk="experimental")
gs_value("gs_reshade_idx", "Técnica ReShade (--reshade-technique-idx)", "gs_advanced", "--reshade-technique-idx {}",
         "Índice da técnica dentro do efeito ReShade (começa em 0). Só com um efeito escolhido acima.",
         "ex: 0", width=4, risk="experimental")
gs_flag("gs_force_composition", "Forçar composição (--force-composition)", "gs_advanced", "--force-composition",
        "Desliga o scan-out direto: o gamescope sempre compõe a imagem. Pode resolver flicker/artefatos, "
        "com um pouco mais de latência.", risk="debug")
gs_flag("gs_disable_layers", "Sem planos de hardware (--disable-layers)", "gs_advanced", "--disable-layers",
        "Desativa os planos de hardware (libliftoff). Para isolar bugs de imagem.", risk="debug")
gs_flag("gs_debug_hud", "HUD de debug (--debug-hud)", "gs_advanced", "--debug-hud",
        "Desenha um HUD com informações internas do gamescope.", risk="debug")

# Opção livre (fica no topo da seção gamescope; emitida por último)
gs("gs_extra_args", "Argumentos extras:", "gamescope", kind="text", emit=_gs_raw,
   placeholder="ex: --xwayland-count 2 --cursor-scale-height 720",
   tooltip=("Qualquer outro argumento do gamescope, digitado como no terminal. Entra antes do \"--\". "
            "Veja todos com: gamescope --help. Não repita aqui o que já marcou nas subseções."))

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
