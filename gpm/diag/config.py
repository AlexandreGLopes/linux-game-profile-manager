"""Limiares e intervalos configuráveis do Diagnóstico."""
from dataclasses import dataclass


@dataclass
class Thresholds:
    # coletores
    gpu_interval: float = 0.25
    cpu_interval: float = 0.25
    psi_interval: float = 0.5
    mem_interval: float = 0.5
    disk_interval: float = 0.5
    proc_interval: float = 2.0
    game_interval: float = 0.25
    # avisos
    disk_read_mb_s: float = 150.0
    vram_pct: float = 90.0
    gtt_growth_mb: float = 256.0
    junction_c: float = 100.0
    nvidia_temp_c: float = 87.0
    cpu_core_pct: float = 99.0
    cpu_temp_c: float = 90.0
    psi_memory: float = 5.0
    psi_io: float = 10.0
    psi_cpu: float = 20.0
    majfault_s: float = 500.0
    swap_pages_s: float = 256.0
    external_cpu_pct: float = 30.0
    nolog_warn_s: float = 30.0  # jogo rodando sem CSV do MangoHud
    # stutter (fase 7)
    stutter_factor: float = 2.0
    stutter_extra_ms: float = 8.0
    stutter_window: int = 120
    stutter_ignore_s: float = 5.0
    stutter_merge_ms: float = 100.0
    pacing_ratio: float = 0.25
    fps60_window_s: float = 10.0    # janela do aviso "FPS colado em ~60"
    fps60_min_frames: int = 300
    # fase de carregamento (separada da gameplay no resumo)
    loading_peak_ms: float = 250.0
    loading_pad_s: float = 5.0
    loading_initial_s: float = 180.0
    loading_chain_gap_s: float = 30.0   # janelas de carregamento até este intervalo da anterior fazem parte da fase inicial
