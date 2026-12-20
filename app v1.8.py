#!/usr/bin/env python3
import json
import re
import shlex
import subprocess
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk


class App(Gtk.Window):
    def __init__(self):
        super().__init__(title="Game Profile Manager")
        self.set_default_size(840, 760)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        main_box.set_border_width(12)
        self.add(main_box)

        # =========================
        # NVIDIA / PRIME
        # =========================
        nvidia_frame = Gtk.Frame(label="NVIDIA / PRIME")
        nvidia_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        nvidia_box.set_border_width(10)
        nvidia_frame.add(nvidia_box)

        self.check_prime = Gtk.CheckButton(label="NVIDIA Prime Render Offload")
        self.check_prime.set_tooltip_text(
            "Força o jogo a rodar na GPU NVIDIA em notebooks híbridos, sem precisar trocar o sistema inteiro para modo PRIME."
        )

        self.check_glx_vendor = Gtk.CheckButton(label="GLX Vendor NVIDIA")
        self.check_glx_vendor.set_tooltip_text(
            "Define __GLX_VENDOR_LIBRARY_NAME=nvidia. Necessário junto com Prime Render Offload para usar a NVIDIA em apps OpenGL/Proton."
        )

        self.check_nv_optimus = Gtk.CheckButton(label="VK_LAYER_NV_optimus=NVIDIA_only")
        self.check_nv_optimus.set_tooltip_text(
            "Força o Vulkan a preferir a GPU NVIDIA quando há mais de uma GPU no sistema."
        )

        nvidia_box.pack_start(self.check_prime, False, False, 0)
        nvidia_box.pack_start(self.check_glx_vendor, False, False, 0)
        nvidia_box.pack_start(self.check_nv_optimus, False, False, 0)

        # =========================
        # Intel / Mesa
        # =========================
        intel_mesa_frame = Gtk.Frame(label="Intel / Mesa / VBlank")
        intel_mesa_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        intel_mesa_box.set_border_width(10)
        intel_mesa_frame.add(intel_mesa_box)

        intel_mesa_info = Gtk.Label()
        intel_mesa_info.set_xalign(0)
        intel_mesa_info.set_line_wrap(True)
        intel_mesa_info.set_text(
            "Opções úteis quando o notebook está em On-Demand/PRIME Render Offload: "
            "a Intel/Mesa controla a saída de vídeo, enquanto a NVIDIA renderiza o jogo. "
            "Teste uma por vez, porque em jogos VKD3D a opção do VKD3D costuma ser mais importante."
        )

        self.check_mesa_vblank_off = Gtk.CheckButton(label="vblank_mode=0")
        self.check_mesa_vblank_off.set_tooltip_text(
            "Tenta desativar a espera por VBlank no Mesa, principalmente para OpenGL. "
            "Pode ajudar em apps/jogos que passam pela Intel/Mesa, mas pode causar tearing."
        )

        self.check_mesa_vk_immediate = Gtk.CheckButton(label="MESA_VK_WSI_PRESENT_MODE=immediate")
        self.check_mesa_vk_immediate.set_tooltip_text(
            "Tenta forçar modo de apresentação Vulkan immediate no WSI do Mesa. "
            "É um teste para quando a Intel/Mesa controla a saída de vídeo no modo On-Demand. "
            "Pode reduzir latência, mas pode causar tearing ou não ter efeito dependendo do compositor."
        )

        intel_mesa_box.pack_start(intel_mesa_info, False, False, 0)
        intel_mesa_box.pack_start(self.check_mesa_vblank_off, False, False, 0)
        intel_mesa_box.pack_start(self.check_mesa_vk_immediate, False, False, 0)

        # =========================
        # MangoHud
        # =========================
        mango_frame = Gtk.Frame(label="MangoHud / Monitoramento / FPS")
        mango_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        mango_box.set_border_width(10)
        mango_frame.add(mango_box)

        self.check_mangohud = Gtk.CheckButton(label="Ativar MangoHud")
        self.check_mangohud.set_tooltip_text(
            "Ativa o MangoHud. Pode mostrar FPS, frametime, uso de RAM/VRAM e limitar FPS."
        )

        self.check_mangohud_visible = Gtk.CheckButton(label="Mostrar overlay")
        self.check_mangohud_visible.set_tooltip_text(
            "Se marcado, o MangoHud aparece na tela. Se desmarcado, usa no_display=1."
        )

        self.check_vram = Gtk.CheckButton(label="Mostrar VRAM")
        self.check_vram.set_tooltip_text("Mostra uso de VRAM no MangoHud.")

        self.check_ram = Gtk.CheckButton(label="Mostrar RAM")
        self.check_ram.set_tooltip_text("Mostra uso de RAM no MangoHud.")

        self.check_cpu_temp = Gtk.CheckButton(label="Mostrar temperatura CPU")
        self.check_cpu_temp.set_tooltip_text("Mostra temperatura da CPU no MangoHud.")

        self.check_gpu_temp = Gtk.CheckButton(label="Mostrar temperatura GPU")
        self.check_gpu_temp.set_tooltip_text("Mostra temperatura da GPU no MangoHud.")

        self.check_cpu_mhz = Gtk.CheckButton(label="Mostrar frequência CPU (cpu_mhz)")
        self.check_cpu_mhz.set_tooltip_text(
            "Mostra a frequência/clock atual da CPU no MangoHud. Útil para ver se a CPU está reduzindo clock por economia, temperatura ou limite de energia."
        )

        self.check_gpu_core_clock = Gtk.CheckButton(label="Mostrar clock GPU core (gpu_core_clock)")
        self.check_gpu_core_clock.set_tooltip_text(
            "Mostra o clock do núcleo da GPU no MangoHud. Na NVIDIA ajuda a ver se a placa realmente subiu clock durante o jogo."
        )

        self.check_gpu_mem_clock = Gtk.CheckButton(label="Mostrar clock memória GPU (gpu_mem_clock)")
        self.check_gpu_mem_clock.set_tooltip_text(
            "Mostra o clock da memória/VRAM da GPU no MangoHud. Ajuda a diagnosticar se a GPU está em estado de performance ou economia."
        )

        self.check_gpu_name = Gtk.CheckButton(label="Mostrar nome da GPU (gpu_name)")
        self.check_gpu_name.set_tooltip_text(
            "Mostra o nome da GPU que o MangoHud está associando ao jogo. Útil em notebooks híbridos para confirmar se aparece NVIDIA ou Intel."
        )

        self.check_gpu_stats = Gtk.CheckButton(label="Mostrar uso da GPU (gpu_stats)")
        self.check_gpu_stats.set_tooltip_text(
            "Mostra estatísticas de uso da GPU. Em PRIME On-Demand pode depender da versão do MangoHud; se ficar 0%, confirme com nvidia-smi."
        )

        self.check_gpu_power = Gtk.CheckButton(label="Mostrar consumo da GPU (gpu_power)")
        self.check_gpu_power.set_tooltip_text(
            "Mostra consumo de energia da GPU quando o MangoHud consegue ler esse sensor. Na NVIDIA ajuda a ver se a placa saiu do estado econômico."
        )

        self.check_present_mode = Gtk.CheckButton(label="Mostrar present mode (present_mode)")
        self.check_present_mode.set_tooltip_text(
            "Mostra o modo de apresentação usado pela swapchain Vulkan, como FIFO, MAILBOX ou IMMEDIATE. É útil para verificar se o VKD3D_SWAPCHAIN_PRESENT_MODE realmente foi aplicado."
        )

        mangohud_vsync_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mangohud_vsync_box.pack_start(Gtk.Label(label="Forçar present mode pelo MangoHud:"), False, False, 0)
        self.mangohud_vsync_combo = Gtk.ComboBoxText()
        self.mangohud_vsync_combo.append("", "Não forçar")
        self.mangohud_vsync_combo.append("1", "IMMEDIATE / VSync off (vsync=1)")
        self.mangohud_vsync_combo.append("2", "MAILBOX / baixa latência sem tearing (vsync=2)")
        self.mangohud_vsync_combo.append("3", "FIFO / VSync clássico (vsync=3)")
        self.mangohud_vsync_combo.append("0", "FIFO_RELAXED / VSync relaxado (vsync=0)")
        self.mangohud_vsync_combo.append("4", "SHARED_DEMAND_REFRESH (vsync=4)")
        self.mangohud_vsync_combo.append("5", "SHARED_CONTINUOUS_REFRESH (vsync=5)")
        self.mangohud_vsync_combo.set_active(0)
        self.mangohud_vsync_combo.set_tooltip_text(
            "Força o modo de apresentação via MangoHud usando a opção vsync=N. "
            "No seu teste: 1=IMMEDIATE, 2=MAILBOX, 3=FIFO, 4=SHARED_DEMAND_REFRESH, 5=SHARED_CONTINUOUS_REFRESH e 0=FIFO_RELAXED. "
            "Deixe 'Mostrar present mode' ativado para confirmar o modo realmente usado pelo jogo."
        )
        mangohud_vsync_box.pack_start(self.mangohud_vsync_combo, False, False, 0)

        gpu_list_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.check_gpu_list = Gtk.CheckButton(label="Forçar lista de GPUs no MangoHud (gpu_list)")
        self.check_gpu_list.set_tooltip_text(
            "Permite informar qual GPU o MangoHud deve monitorar. Ex.: 0, 1 ou 0,1. Em PRIME, às vezes a NVIDIA aparece como 1 para o MangoHud."
        )
        self.gpu_list_input = Gtk.Entry()
        self.gpu_list_input.set_text("1")
        self.gpu_list_input.set_width_chars(8)
        self.gpu_list_input.set_tooltip_text("Exemplos: 0, 1 ou 0,1. Use o valor que faz o MangoHud mostrar os sensores corretos.")
        gpu_list_box.pack_start(self.check_gpu_list, False, False, 0)
        gpu_list_box.pack_start(self.gpu_list_input, False, False, 0)

        self.check_cpu_load = Gtk.CheckButton(label="Mostrar uso da CPU (cpu_load)")
        self.check_cpu_load.set_tooltip_text(
            "Mostra uso geral da CPU. Mais seguro que cpu_power porque não precisa liberar leitura dos contadores RAPL."
        )

        self.check_core_load = Gtk.CheckButton(label="Mostrar uso por núcleo (core_load)")
        self.check_core_load.set_tooltip_text(
            "Mostra carga por núcleo/thread. Ajuda a identificar gargalo em um núcleo específico."
        )

        fps_metrics_title = Gtk.Label()
        fps_metrics_title.set_markup("<b>Métricas de FPS / quedas</b>")
        fps_metrics_title.set_xalign(0)

        self.check_fps_metric_avg = Gtk.CheckButton(label="Mostrar FPS médio (fps_metrics=avg)")
        self.check_fps_metric_avg.set_tooltip_text(
            "Adiciona avg dentro de fps_metrics. Mostra a média de FPS no período medido pelo MangoHud."
        )

        self.check_fps_metric_1_low = Gtk.CheckButton(label="Mostrar 1% low (fps_metrics=0.01)")
        self.check_fps_metric_1_low.set_tooltip_text(
            "Adiciona 0.01 dentro de fps_metrics. No MangoHud 0.8.x isso representa o 1% low, útil para detectar quedas e stutter."
        )

        self.check_fps_metric_01_low = Gtk.CheckButton(label="Mostrar 0.1% low (fps_metrics=0.001)")
        self.check_fps_metric_01_low.set_tooltip_text(
            "Adiciona 0.001 dentro de fps_metrics. No MangoHud 0.8.x isso representa o 0.1% low, útil para detectar travadas curtas e fortes."
        )

        self.check_frametime = Gtk.CheckButton(label="Mostrar frametime")
        self.check_frametime.set_tooltip_text(
            "Mostra gráfico/linha de frametime. Útil para enxergar stutters."
        )

        self.check_frame_timing = Gtk.CheckButton(label="Mostrar frame timing")
        self.check_frame_timing.set_tooltip_text(
            "Mostra informações de timing dos frames no MangoHud."
        )

        self.check_fps_limit = Gtk.CheckButton(label="Limitar FPS")
        self.check_fps_limit.set_tooltip_text("Ativa fps_limit no MangoHud.")

        fps_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        fps_label = Gtk.Label(label="FPS:")
        self.fps_input = Gtk.Entry()
        self.fps_input.set_text("60")
        self.fps_input.set_width_chars(8)
        fps_box.pack_start(fps_label, False, False, 0)
        fps_box.pack_start(self.fps_input, False, False, 0)

        self.check_fps_method_early = Gtk.CheckButton(label="fps_limit_method=early")
        self.check_fps_method_early.set_tooltip_text(
            "Usa o método early do limitador do MangoHud. Pode melhorar frame pacing em alguns jogos, mas em outros pode causar judder."
        )

        self.position_combo = Gtk.ComboBoxText()
        for pos in ["top-right", "top-left", "bottom-right", "bottom-left"]:
            self.position_combo.append_text(pos)
        self.position_combo.set_active(0)

        position_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        position_box.pack_start(Gtk.Label(label="Posição:"), False, False, 0)
        position_box.pack_start(self.position_combo, False, False, 0)

        alpha_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        alpha_box.pack_start(Gtk.Label(label="Background alpha:"), False, False, 0)
        self.alpha_input = Gtk.Entry()
        self.alpha_input.set_text("0.5")
        self.alpha_input.set_width_chars(8)
        alpha_box.pack_start(self.alpha_input, False, False, 0)

        mango_box.pack_start(self.check_mangohud, False, False, 0)
        mango_box.pack_start(self.check_mangohud_visible, False, False, 0)
        mango_box.pack_start(self.check_vram, False, False, 0)
        mango_box.pack_start(self.check_ram, False, False, 0)
        mango_box.pack_start(self.check_cpu_temp, False, False, 0)
        mango_box.pack_start(self.check_gpu_temp, False, False, 0)
        mango_box.pack_start(self.check_cpu_mhz, False, False, 0)
        mango_box.pack_start(self.check_gpu_core_clock, False, False, 0)
        mango_box.pack_start(self.check_gpu_mem_clock, False, False, 0)
        mango_box.pack_start(self.check_gpu_name, False, False, 0)
        mango_box.pack_start(self.check_gpu_stats, False, False, 0)
        mango_box.pack_start(self.check_gpu_power, False, False, 0)
        mango_box.pack_start(self.check_present_mode, False, False, 0)
        mango_box.pack_start(mangohud_vsync_box, False, False, 0)
        mango_box.pack_start(gpu_list_box, False, False, 0)
        mango_box.pack_start(self.check_cpu_load, False, False, 0)
        mango_box.pack_start(self.check_core_load, False, False, 0)
        mango_box.pack_start(fps_metrics_title, False, False, 5)
        mango_box.pack_start(self.check_fps_metric_avg, False, False, 0)
        mango_box.pack_start(self.check_fps_metric_1_low, False, False, 0)
        mango_box.pack_start(self.check_fps_metric_01_low, False, False, 0)
        mango_box.pack_start(self.check_frametime, False, False, 0)
        mango_box.pack_start(self.check_frame_timing, False, False, 0)
        mango_box.pack_start(self.check_fps_limit, False, False, 0)
        mango_box.pack_start(fps_box, False, False, 0)
        mango_box.pack_start(self.check_fps_method_early, False, False, 0)
        mango_box.pack_start(position_box, False, False, 0)
        mango_box.pack_start(alpha_box, False, False, 0)

        # =========================
        # GameMode
        # =========================
        system_frame = Gtk.Frame(label="Sistema")
        system_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        system_box.set_border_width(10)
        system_frame.add(system_box)

        self.check_gamemode = Gtk.CheckButton(label="GameMode")
        self.check_gamemode.set_tooltip_text(
            "Usa o Feral GameMode para colocar o sistema em perfil de maior desempenho enquanto o jogo roda."
        )

        system_box.pack_start(self.check_gamemode, False, False, 0)

        # =========================
        # DXVK
        # =========================
        dxvk_frame = Gtk.Frame(label="DXVK / DirectX 9, 10 e 11")
        dxvk_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        dxvk_box.set_border_width(10)
        dxvk_frame.add(dxvk_box)

        self.check_dxvk_async = Gtk.CheckButton(label="DXVK_ASYNC=1")
        self.check_dxvk_async.set_tooltip_text(
            "Compila shaders de forma assíncrona no DXVK. Pode reduzir stutter em jogos DirectX 9/10/11. Não é o principal para Elden Ring, que usa DX12/VKD3D."
        )

        self.check_dxvk_state_cache = Gtk.CheckButton(label="DXVK_STATE_CACHE=1")
        self.check_dxvk_state_cache.set_tooltip_text(
            "Ativa cache de estado do DXVK. Ajuda em jogos DXVK, mas tem impacto limitado em jogos DX12."
        )

        dxvk_box.pack_start(self.check_dxvk_async, False, False, 0)
        dxvk_box.pack_start(self.check_dxvk_state_cache, False, False, 0)

        # =========================
        # VKD3D-Proton / DirectX 12
        # =========================
        vkd3d_frame = Gtk.Frame(label="VKD3D-Proton / DirectX 12")
        vkd3d_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        vkd3d_box.set_border_width(10)
        vkd3d_frame.add(vkd3d_box)

        self.check_vkd3d_shader_cache = Gtk.CheckButton(label="VKD3D_SHADER_CACHE=1")
        self.check_vkd3d_shader_cache.set_tooltip_text(
            "Ativa/força cache de shader do VKD3D. Em Proton moderno normalmente já vem ativo."
        )

        self.check_proton_ntsync = Gtk.CheckButton(label="PROTON_USE_NTSYNC=1")
        self.check_proton_ntsync.set_tooltip_text(
            "Usa NTSYNC no Proton quando disponível. Pode melhorar sincronização de threads em alguns jogos."
        )

        self.check_vkd3d_heap = Gtk.CheckButton(label="PROTON_VKD3D_HEAP=1")
        self.check_vkd3d_heap.set_tooltip_text(
            "Ajuste de heap/memória do VKD3D usado por alguns usuários para estabilidade."
        )

        self.check_proton_no_32bit = Gtk.CheckButton(label="PROTON_NVIDIA_LIBS_NO_32BIT=1")
        self.check_proton_no_32bit.set_tooltip_text(
            "Evita bibliotecas NVIDIA 32-bit no Proton. Use apenas se souber que o jogo não precisa delas."
        )

        self.check_proton_seccomp = Gtk.CheckButton(label="PROTON_USE_SECCOMP=1")
        self.check_proton_seccomp.set_tooltip_text(
            "Opção experimental/legada do Proton. Não é específica do VKD3D."
        )

        # VKD3D_DEBUG
        debug_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        debug_box.pack_start(Gtk.Label(label="VKD3D_DEBUG:"), False, False, 0)

        self.vkd3d_debug_combo = Gtk.ComboBoxText()
        for value in ["", "none", "err", "warn", "info", "fixme", "trace"]:
            self.vkd3d_debug_combo.append_text(value)
        self.vkd3d_debug_combo.set_active(1)
        self.vkd3d_debug_combo.set_tooltip_text(
            "Controla logs do VKD3D-Proton. none desativa logs; trace gera muito log."
        )
        debug_box.pack_start(self.vkd3d_debug_combo, False, False, 0)

        # VKD3D_SHADER_DEBUG
        shader_debug_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        shader_debug_box.pack_start(Gtk.Label(label="VKD3D_SHADER_DEBUG:"), False, False, 0)

        self.vkd3d_shader_debug_combo = Gtk.ComboBoxText()
        for value in ["", "none", "err", "warn", "info", "fixme", "trace"]:
            self.vkd3d_shader_debug_combo.append_text(value)
        self.vkd3d_shader_debug_combo.set_active(0)
        self.vkd3d_shader_debug_combo.set_tooltip_text(
            "Controla logs dos compiladores de shader. Use só para diagnóstico."
        )
        shader_debug_box.pack_start(self.vkd3d_shader_debug_combo, False, False, 0)

        # VKD3D_SWAPCHAIN_PRESENT_MODE
        present_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        present_title = Gtk.Label()
        present_title.set_markup("<b>VKD3D_SWAPCHAIN_PRESENT_MODE</b>")
        present_title.set_xalign(0)
        present_title.set_tooltip_text(
            "Controla como o VKD3D-Proton tenta apresentar frames Vulkan em jogos DirectX 12. "
            "Teste uma opção por vez. IMMEDIATE tende a ser o mais próximo de VSync off."
        )
        present_box.pack_start(present_title, False, False, 0)

        self.check_vkd3d_present_immediate = Gtk.CheckButton(label="VKD3D_SWAPCHAIN_PRESENT_MODE=IMMEDIATE")
        self.check_vkd3d_present_immediate.set_tooltip_text(
            "Apresenta o frame imediatamente quando possível. É o teste mais parecido com VSync off: "
            "pode reduzir latência, mas pode causar tearing ou piorar frame pacing dependendo do compositor."
        )

        self.check_vkd3d_present_mailbox = Gtk.CheckButton(label="VKD3D_SWAPCHAIN_PRESENT_MODE=MAILBOX")
        self.check_vkd3d_present_mailbox.set_tooltip_text(
            "Modo de baixa latência com descarte de frames antigos quando suportado. "
            "Pode suavizar melhor que IMMEDIATE em alguns cenários, mas depende do driver/compositor."
        )

        self.check_vkd3d_present_fifo = Gtk.CheckButton(label="VKD3D_SWAPCHAIN_PRESENT_MODE=FIFO")
        self.check_vkd3d_present_fifo.set_tooltip_text(
            "Modo sincronizado com a fila de apresentação, geralmente equivalente a VSync ligado. "
            "Útil para comparar estabilidade/frame pacing contra IMMEDIATE e MAILBOX."
        )

        for check in [self.check_vkd3d_present_immediate, self.check_vkd3d_present_mailbox, self.check_vkd3d_present_fifo]:
            check.set_margin_start(20)
            check.connect("toggled", self.on_vkd3d_present_mode_toggled)
            present_box.pack_start(check, False, False, 0)

        # VKD3D_FRAME_RATE
        frame_rate_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        frame_rate_box.pack_start(Gtk.Label(label="VKD3D_FRAME_RATE:"), False, False, 0)

        self.vkd3d_frame_rate_input = Gtk.Entry()
        self.vkd3d_frame_rate_input.set_width_chars(8)
        self.vkd3d_frame_rate_input.set_tooltip_text(
            "Limita FPS pelo VKD3D. 0 destrava; valor positivo limita."
        )
        frame_rate_box.pack_start(self.vkd3d_frame_rate_input, False, False, 0)

        # Entradas avançadas
        self.vkd3d_log_file_input = Gtk.Entry()
        self.vkd3d_log_file_input.set_placeholder_text("VKD3D_LOG_FILE, ex: /tmp/vkd3d.log")
        self.vkd3d_log_file_input.set_tooltip_text(
            "Redireciona logs do VKD3D para um arquivo."
        )

        self.vkd3d_vulkan_device_input = Gtk.Entry()
        self.vkd3d_vulkan_device_input.set_placeholder_text("VKD3D_VULKAN_DEVICE, ex: 0")
        self.vkd3d_vulkan_device_input.set_tooltip_text(
            "Índice zero-based do dispositivo Vulkan."
        )

        self.vkd3d_filter_device_input = Gtk.Entry()
        self.vkd3d_filter_device_input.set_placeholder_text("VKD3D_FILTER_DEVICE_NAME, ex: NVIDIA")
        self.vkd3d_filter_device_input.set_tooltip_text(
            "Filtra dispositivos Vulkan pelo nome."
        )

        self.vkd3d_disable_extensions_input = Gtk.Entry()
        self.vkd3d_disable_extensions_input.set_placeholder_text("VKD3D_DISABLE_EXTENSIONS, separado por vírgula")
        self.vkd3d_disable_extensions_input.set_tooltip_text(
            "Lista de extensões Vulkan que o VKD3D-Proton não deve usar."
        )

        self.vkd3d_shader_cache_path_input = Gtk.Entry()
        self.vkd3d_shader_cache_path_input.set_placeholder_text("VKD3D_SHADER_CACHE_PATH, ex: /home/user/cache ou 0")
        self.vkd3d_shader_cache_path_input.set_tooltip_text(
            "Diretório customizado do cache. Use 0 para desabilitar cache interno."
        )

        self.vkd3d_profile_path_input = Gtk.Entry()
        self.vkd3d_profile_path_input.set_placeholder_text("VKD3D_PROFILE_PATH")
        self.vkd3d_profile_path_input.set_tooltip_text(
            "Usado apenas em builds com profiling habilitado."
        )

        self.vkd3d_shader_dump_path_input = Gtk.Entry()
        self.vkd3d_shader_dump_path_input.set_placeholder_text("VKD3D_SHADER_DUMP_PATH")
        self.vkd3d_shader_dump_path_input.set_tooltip_text(
            "Debug avançado: caminho para dump de shaders."
        )

        self.vkd3d_shader_override_input = Gtk.Entry()
        self.vkd3d_shader_override_input.set_placeholder_text("VKD3D_SHADER_OVERRIDE")
        self.vkd3d_shader_override_input.set_tooltip_text(
            "Debug avançado: caminho para shaders substitutos."
        )

        self.vkd3d_auto_capture_shader_input = Gtk.Entry()
        self.vkd3d_auto_capture_shader_input.set_placeholder_text("VKD3D_AUTO_CAPTURE_SHADER")
        self.vkd3d_auto_capture_shader_input.set_tooltip_text(
            "Debug avançado/RenderDoc: captura ao encontrar shader específico."
        )

        self.vkd3d_auto_capture_counts_input = Gtk.Entry()
        self.vkd3d_auto_capture_counts_input.set_placeholder_text("VKD3D_AUTO_CAPTURE_COUNTS")
        self.vkd3d_auto_capture_counts_input.set_tooltip_text(
            "Debug avançado/RenderDoc: lista de submissões para capturar."
        )

        # VKD3D_CONFIG
        title_vkd3d = Gtk.Label()
        title_vkd3d.set_markup("<b>Opções VKD3D_CONFIG oficiais</b>")
        title_vkd3d.set_xalign(0)

        self.check_vkd3d_vk_debug = Gtk.CheckButton(label="vk_debug")
        self.check_vkd3d_vk_debug.set_tooltip_text(
            "Ativa extensões Vulkan de debug e camada de validação. Use só para diagnóstico."
        )

        self.check_vkd3d_skip_workarounds = Gtk.CheckButton(label="skip_application_workarounds")
        self.check_vkd3d_skip_workarounds.set_tooltip_text(
            "Ignora workarounds específicos por jogo. Use só para teste/debug."
        )

        self.check_vkd3d_nodxr = Gtk.CheckButton(label="nodxr")
        self.check_vkd3d_nodxr.set_tooltip_text(
            "Desativa suporte a DXR/Ray Tracing."
        )

        self.check_vkd3d_dxr = Gtk.CheckButton(label="dxr")
        self.check_vkd3d_dxr.set_tooltip_text(
            "Força DXR mesmo quando considerado inseguro."
        )

        self.check_vkd3d_dxr12 = Gtk.CheckButton(label="dxr12")
        self.check_vkd3d_dxr12.set_tooltip_text(
            "Ativa suporte experimental a DXR 1.2 se VK_EXT_opacity_micromap estiver disponível."
        )

        self.check_vkd3d_force_static_cbv = Gtk.CheckButton(label="force_static_cbv")
        self.check_vkd3d_force_static_cbv.set_tooltip_text(
            "Speed hack inseguro em NVIDIA. Pode melhorar performance em alguns jogos, mas pode causar bugs."
        )

        self.check_vkd3d_single_queue = Gtk.CheckButton(label="single_queue")
        self.check_vkd3d_single_queue.set_tooltip_text(
            "Não usa filas assíncronas de compute/transfer."
        )

        self.check_vkd3d_no_upload_hvv = Gtk.CheckButton(label="no_upload_hvv")
        self.check_vkd3d_no_upload_hvv.set_tooltip_text(
            "Bloqueia uso de VRAM host-visible/ReBAR para UPLOAD heap. Pode poupar VRAM, mas pode reduzir performance."
        )

        self.check_vkd3d_force_host_cached = Gtk.CheckButton(label="force_host_cached")
        self.check_vkd3d_force_host_cached.set_tooltip_text(
            "Força alocações host-visible como CACHED. Mais útil para captures/debug."
        )

        self.check_vkd3d_no_invariant_position = Gtk.CheckButton(label="no_invariant_position")
        self.check_vkd3d_no_invariant_position.set_tooltip_text(
            "Evita workaround de invariant position, que é ativado por padrão."
        )

        self.check_vkd3d_pipeline_library_app_cache = Gtk.CheckButton(label="pipeline_library_app_cache")
        self.check_vkd3d_pipeline_library_app_cache.set_tooltip_text(
            "Usa cache de pipeline gerenciado pela aplicação em vez do cache interno do vkd3d-proton."
        )

        self.check_vkd3d_breadcrumbs = Gtk.CheckButton(label="breadcrumbs")
        self.check_vkd3d_breadcrumbs.set_tooltip_text(
            "Debug de GPU hangs. Instrumenta command lists e escreve informações em logs em caso de crash/timeout."
        )

        self.check_vkd3d_descriptor_qa_checks = Gtk.CheckButton(label="descriptor_qa_checks")
        self.check_vkd3d_descriptor_qa_checks.set_tooltip_text(
            "Somente builds com descriptor QA habilitado. Instrumenta shaders para checar acessos inválidos."
        )

        # Conflitos DXR
        self.check_vkd3d_nodxr.connect("toggled", self.on_nodxr_toggled)
        self.check_vkd3d_dxr.connect("toggled", self.on_dxr_toggled)
        self.check_vkd3d_dxr12.connect("toggled", self.on_dxr_toggled)

        self.vkd3d_config_checks = [
            self.check_vkd3d_vk_debug,
            self.check_vkd3d_skip_workarounds,
            self.check_vkd3d_nodxr,
            self.check_vkd3d_dxr,
            self.check_vkd3d_dxr12,
            self.check_vkd3d_force_static_cbv,
            self.check_vkd3d_single_queue,
            self.check_vkd3d_no_upload_hvv,
            self.check_vkd3d_force_host_cached,
            self.check_vkd3d_no_invariant_position,
            self.check_vkd3d_pipeline_library_app_cache,
            self.check_vkd3d_breadcrumbs,
            self.check_vkd3d_descriptor_qa_checks,
        ]

        for check in self.vkd3d_config_checks:
            check.set_margin_start(20)

        vkd3d_box.pack_start(self.check_vkd3d_shader_cache, False, False, 0)
        vkd3d_box.pack_start(self.check_proton_ntsync, False, False, 0)
        vkd3d_box.pack_start(self.check_vkd3d_heap, False, False, 0)
        vkd3d_box.pack_start(self.check_proton_no_32bit, False, False, 0)
        vkd3d_box.pack_start(self.check_proton_seccomp, False, False, 0)
        vkd3d_box.pack_start(debug_box, False, False, 0)
        vkd3d_box.pack_start(shader_debug_box, False, False, 0)
        vkd3d_box.pack_start(present_box, False, False, 0)
        vkd3d_box.pack_start(frame_rate_box, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_log_file_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_vulkan_device_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_filter_device_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_disable_extensions_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_shader_cache_path_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_profile_path_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_shader_dump_path_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_shader_override_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_auto_capture_shader_input, False, False, 0)
        vkd3d_box.pack_start(self.vkd3d_auto_capture_counts_input, False, False, 0)

        vkd3d_box.pack_start(title_vkd3d, False, False, 5)
        for check in self.vkd3d_config_checks:
            vkd3d_box.pack_start(check, False, False, 0)

        # =========================
        # NVIDIA Driver Cache / OpenGL
        # =========================
        gl_frame = Gtk.Frame(label="NVIDIA Driver / Cache / VSync")
        gl_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        gl_box.set_border_width(10)
        gl_frame.add(gl_box)

        self.check_gl_shader_cache = Gtk.CheckButton(label="__GL_SHADER_DISK_CACHE=1")
        self.check_gl_shader_cache.set_tooltip_text(
            "Ativa cache de shaders do driver NVIDIA em disco."
        )

        self.check_gl_shader_cache_size = Gtk.CheckButton(label="__GL_SHADER_DISK_CACHE_SIZE")
        self.check_gl_shader_cache_size.set_tooltip_text(
            "Define o tamanho máximo do cache de shader da NVIDIA."
        )

        cache_size_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cache_size_box.pack_start(Gtk.Label(label="Tamanho cache:"), False, False, 0)
        self.cache_size_input = Gtk.Entry()
        self.cache_size_input.set_text("1000000000")
        self.cache_size_input.set_width_chars(14)
        cache_size_box.pack_start(self.cache_size_input, False, False, 0)

        self.check_gl_skip_cleanup = Gtk.CheckButton(label="__GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1")
        self.check_gl_skip_cleanup.set_tooltip_text(
            "Evita limpeza automática do cache de shader NVIDIA. Pode ocupar mais disco, mas preserva cache."
        )

        self.check_gl_threaded = Gtk.CheckButton(label="__GL_THREADED_OPTIMIZATIONS=1")
        self.check_gl_threaded.set_tooltip_text(
            "Ativa otimizações multithread do driver NVIDIA. Pode ajudar em alguns jogos."
        )

        self.check_gl_vsync_off = Gtk.CheckButton(label="__GL_SYNC_TO_VBLANK=0")
        self.check_gl_vsync_off.set_tooltip_text(
            "Desativa VSync no driver NVIDIA. Pode reduzir input lag, mas pode causar tearing se não houver VRR/limitador."
        )

        self.check_gl_max_frames = Gtk.CheckButton(label="__GL_MaxFramesAllowed=1")
        self.check_gl_max_frames.set_tooltip_text(
            "Limita o número de frames em fila no driver NVIDIA. Pode melhorar frame pacing e reduzir stutter."
        )

        gl_box.pack_start(self.check_gl_shader_cache, False, False, 0)
        gl_box.pack_start(self.check_gl_shader_cache_size, False, False, 0)
        gl_box.pack_start(cache_size_box, False, False, 0)
        gl_box.pack_start(self.check_gl_skip_cleanup, False, False, 0)
        gl_box.pack_start(self.check_gl_threaded, False, False, 0)
        gl_box.pack_start(self.check_gl_vsync_off, False, False, 0)
        gl_box.pack_start(self.check_gl_max_frames, False, False, 0)

        # =========================
        # Perfil
        # =========================
        profile_frame = Gtk.Frame(label="Perfil")
        profile_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        profile_box.set_border_width(10)
        profile_frame.add(profile_box)

        name_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name_box.pack_start(Gtk.Label(label="Nome do perfil:"), False, False, 0)

        self.profile_name_input = Gtk.Entry()
        self.profile_name_input.set_text("Elden Ring")
        name_box.pack_start(self.profile_name_input, True, True, 0)

        self.profile_combo = Gtk.ComboBoxText()

        buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        left_buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        right_buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        btn_save_profile = Gtk.Button(label="Salvar")
        btn_save_profile.set_image(
            Gtk.Image.new_from_icon_name("document-save-symbolic", Gtk.IconSize.BUTTON)
        )
        btn_save_profile.set_always_show_image(True)
        btn_save_profile.set_tooltip_text("Salvar perfil")
        btn_save_profile.connect("clicked", self.save_profile)

        btn_load_profile = Gtk.Button(label="Carregar")
        btn_load_profile.set_image(
            Gtk.Image.new_from_icon_name("document-open-symbolic", Gtk.IconSize.BUTTON)
        )
        btn_load_profile.set_always_show_image(True)
        btn_load_profile.set_tooltip_text("Carregar perfil")
        btn_load_profile.connect("clicked", self.load_profile)

        btn_delete_profile = Gtk.Button(label="Excluir perfil")
        btn_delete_profile.set_image(
            Gtk.Image.new_from_icon_name("user-trash-symbolic", Gtk.IconSize.BUTTON)
        )
        btn_delete_profile.set_always_show_image(True)
        btn_delete_profile.set_tooltip_text("Excluir perfil selecionado")
        btn_delete_profile.connect("clicked", self.delete_profile)

        left_buttons_box.pack_start(btn_save_profile, False, False, 0)
        left_buttons_box.pack_start(btn_load_profile, False, False, 0)

        right_buttons_box.pack_start(btn_delete_profile, False, False, 0)

        buttons_box.pack_start(left_buttons_box, False, False, 0)
        buttons_box.pack_start(Gtk.Label(), True, True, 0)
        buttons_box.pack_start(right_buttons_box, False, False, 0)

        profile_box.pack_start(name_box, False, False, 0)
        profile_box.pack_start(Gtk.Label(label="Perfis salvos:"), False, False, 0)
        profile_box.pack_start(self.profile_combo, False, False, 0)
        profile_box.pack_start(buttons_box, False, False, 0)

        self.status_label = Gtk.Label(label="")
        self.status_label.set_xalign(0)
        profile_box.pack_start(self.status_label, False, False, 0)

        # =========================
        # Layout em abas
        # =========================
        notebook = Gtk.Notebook()
        main_box.pack_start(notebook, True, True, 0)

        steam_tab = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        steam_tab.set_border_width(6)

        steam_scroll = Gtk.ScrolledWindow()
        steam_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        steam_content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        steam_content_box.set_border_width(6)

        steam_content_box.pack_start(profile_frame, False, False, 0)
        steam_content_box.pack_start(nvidia_frame, False, False, 0)
        steam_content_box.pack_start(intel_mesa_frame, False, False, 0)
        steam_content_box.pack_start(mango_frame, False, False, 0)
        steam_content_box.pack_start(system_frame, False, False, 0)
        steam_content_box.pack_start(dxvk_frame, False, False, 0)
        steam_content_box.pack_start(vkd3d_frame, False, False, 0)
        steam_content_box.pack_start(gl_frame, False, False, 0)

        steam_scroll.add(steam_content_box)
        steam_tab.pack_start(steam_scroll, True, True, 0)

        # =========================
        # Botão e output da aba Steam
        # =========================
        btn = Gtk.Button(label="Gerar comando Steam")
        btn.connect("clicked", self.generate)
        steam_tab.pack_start(btn, False, False, 0)

        output_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.output = Gtk.Entry()
        self.output.set_hexpand(True)
        self.output.set_tooltip_text("Copie este comando e cole nas opções de inicialização do jogo na Steam.")

        btn_copy = Gtk.Button(label="Copiar")
        btn_copy.set_image(
            Gtk.Image.new_from_icon_name("edit-copy-symbolic", Gtk.IconSize.BUTTON)
        )
        btn_copy.set_always_show_image(True)
        btn_copy.set_tooltip_text("Copiar comando")
        btn_copy.connect("clicked", self.copy_to_clipboard)

        output_box.pack_start(self.output, True, True, 0)
        output_box.pack_start(btn_copy, False, False, 0)

        steam_tab.pack_start(output_box, False, False, 0)

        machine_tab = self.build_machine_tab()

        notebook.append_page(steam_tab, Gtk.Label(label="Steam"))
        notebook.append_page(machine_tab, Gtk.Label(label="Máquina"))

        # Defaults úteis para Elden Ring
        self.set_defaults()
        self.refresh_profiles_combo()

    def build_machine_tab(self):
        machine_scroll = Gtk.ScrolledWindow()
        machine_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        machine_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        machine_box.set_border_width(12)
        machine_scroll.add(machine_box)

        monitor_frame = Gtk.Frame(label="Monitores / xrandr")
        monitor_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        monitor_box.set_border_width(10)
        monitor_frame.add(monitor_box)

        info = Gtk.Label()
        info.set_xalign(0)
        info.set_line_wrap(True)
        info.set_text(
            "Use estes botões para mexer diretamente na máquina. "
            "No seu caso atual, o monitor principal é DP-0 e o monitor secundário é HDMI-0 à esquerda. "
            "Para jogar só no principal, o HDMI-0 é desligado. Para voltar, ele é reativado à esquerda do DP-0."
        )
        monitor_box.pack_start(info, False, False, 0)

        grid = Gtk.Grid()
        grid.set_column_spacing(10)
        grid.set_row_spacing(8)

        self.primary_monitor_input = Gtk.Entry()
        self.primary_monitor_input.set_text("DP-0")
        self.primary_monitor_input.set_tooltip_text("Monitor principal. No seu xrandr atual é DP-0.")

        self.secondary_monitor_input = Gtk.Entry()
        self.secondary_monitor_input.set_text("HDMI-0")
        self.secondary_monitor_input.set_tooltip_text("Monitor que será desligado/reativado. No seu xrandr atual é HDMI-0.")

        self.monitor_position_combo = Gtk.ComboBoxText()
        for pos in ["left-of", "right-of", "above", "below"]:
            self.monitor_position_combo.append_text(pos)
        self.monitor_position_combo.set_active(0)
        self.monitor_position_combo.set_tooltip_text("Posição do monitor secundário quando for reativado.")

        grid.attach(Gtk.Label(label="Monitor principal:"), 0, 0, 1, 1)
        grid.attach(self.primary_monitor_input, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label="Monitor secundário:"), 0, 1, 1, 1)
        grid.attach(self.secondary_monitor_input, 1, 1, 1, 1)
        grid.attach(Gtk.Label(label="Voltar secundário:"), 0, 2, 1, 1)
        grid.attach(self.monitor_position_combo, 1, 2, 1, 1)

        monitor_box.pack_start(grid, False, False, 0)

        commands_title = Gtk.Label()
        commands_title.set_markup("<b>Comandos que serão executados</b>")
        commands_title.set_xalign(0)
        monitor_box.pack_start(commands_title, False, False, 0)

        self.disable_monitor_command_label = Gtk.Label()
        self.disable_monitor_command_label.set_xalign(0)
        self.disable_monitor_command_label.set_selectable(True)

        self.restore_monitor_command_label = Gtk.Label()
        self.restore_monitor_command_label.set_xalign(0)
        self.restore_monitor_command_label.set_selectable(True)

        monitor_box.pack_start(self.disable_monitor_command_label, False, False, 0)
        monitor_box.pack_start(self.restore_monitor_command_label, False, False, 0)

        self.primary_monitor_input.connect("changed", self.update_monitor_command_preview)
        self.secondary_monitor_input.connect("changed", self.update_monitor_command_preview)
        self.monitor_position_combo.connect("changed", self.update_monitor_command_preview)

        buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        btn_detect = Gtk.Button(label="Detectar pelo xrandr")
        btn_detect.set_image(Gtk.Image.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON))
        btn_detect.set_always_show_image(True)
        btn_detect.set_tooltip_text("Lê o xrandr atual e tenta preencher monitor principal e secundário automaticamente.")
        btn_detect.connect("clicked", self.detect_monitors)

        btn_disable = Gtk.Button(label="Deixar só o principal")
        btn_disable.set_image(Gtk.Image.new_from_icon_name("video-display-symbolic", Gtk.IconSize.BUTTON))
        btn_disable.set_always_show_image(True)
        btn_disable.set_tooltip_text("Executa: xrandr --output HDMI-0 --off, usando o monitor secundário configurado.")
        btn_disable.connect("clicked", self.disable_secondary_monitor)

        btn_restore = Gtk.Button(label="Voltar secundário")
        btn_restore.set_image(Gtk.Image.new_from_icon_name("view-dual-symbolic", Gtk.IconSize.BUTTON))
        btn_restore.set_always_show_image(True)
        btn_restore.set_tooltip_text("Executa: xrandr --output HDMI-0 --auto --left-of DP-0, usando os campos configurados.")
        btn_restore.connect("clicked", self.restore_secondary_monitor)

        buttons_box.pack_start(btn_detect, False, False, 0)
        buttons_box.pack_start(btn_disable, False, False, 0)
        buttons_box.pack_start(btn_restore, False, False, 0)
        monitor_box.pack_start(buttons_box, False, False, 0)

        query_title = Gtk.Label()
        query_title.set_markup("<b>Saída do xrandr/status</b>")
        query_title.set_xalign(0)
        monitor_box.pack_start(query_title, False, False, 0)

        self.machine_output = Gtk.TextView()
        self.machine_output.set_editable(False)
        self.machine_output.set_cursor_visible(False)
        self.machine_output.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.machine_output.set_size_request(-1, 220)

        output_scroll = Gtk.ScrolledWindow()
        output_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        output_scroll.add(self.machine_output)
        monitor_box.pack_start(output_scroll, True, True, 0)

        machine_box.pack_start(monitor_frame, False, False, 0)

        performance_frame = self.build_performance_tab_section()
        machine_box.pack_start(performance_frame, False, False, 0)

        self.update_monitor_command_preview()
        self.update_performance_command_preview()
        return machine_scroll

    def build_performance_tab_section(self):
        performance_frame = Gtk.Frame(label="Energia / Performance")
        performance_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        performance_box.set_border_width(10)
        performance_frame.add(performance_box)

        info = Gtk.Label()
        info.set_xalign(0)
        info.set_line_wrap(True)
        info.set_text(
            "Use estes botões antes de abrir o jogo e depois restaure ao padrão/anterior. "
            "O PowerMizer usa nvidia-settings e o perfil do sistema usa powerprofilesctl."
        )
        performance_box.pack_start(info, False, False, 0)

        grid = Gtk.Grid()
        grid.set_column_spacing(10)
        grid.set_row_spacing(8)

        self.nvidia_gpu_label = Gtk.Label(label="GPU NVIDIA: detectar automaticamente")
        self.nvidia_gpu_label.set_xalign(0)
        self.nvidia_gpu_label.set_selectable(True)
        self.nvidia_gpu_label.set_line_wrap(True)

        self.default_power_profile_combo = Gtk.ComboBoxText()
        for profile in ["balanced", "power-saver", "performance"]:
            self.default_power_profile_combo.append_text(profile)
        self.default_power_profile_combo.set_active(0)
        self.default_power_profile_combo.set_tooltip_text(
            "Fallback usado ao restaurar o perfil do sistema se o perfil anterior não tiver sido salvo."
        )

        grid.attach(self.nvidia_gpu_label, 0, 0, 2, 1)
        grid.attach(Gtk.Label(label="Fallback energia:"), 0, 1, 1, 1)
        grid.attach(self.default_power_profile_combo, 1, 1, 1, 1)

        performance_box.pack_start(grid, False, False, 0)

        commands_title = Gtk.Label()
        commands_title.set_markup("<b>Comandos principais</b>")
        commands_title.set_xalign(0)
        performance_box.pack_start(commands_title, False, False, 0)

        self.nvidia_performance_command_label = Gtk.Label()
        self.nvidia_performance_command_label.set_xalign(0)
        self.nvidia_performance_command_label.set_selectable(True)

        self.nvidia_restore_command_label = Gtk.Label()
        self.nvidia_restore_command_label.set_xalign(0)
        self.nvidia_restore_command_label.set_selectable(True)

        self.system_performance_command_label = Gtk.Label()
        self.system_performance_command_label.set_xalign(0)
        self.system_performance_command_label.set_selectable(True)

        self.system_restore_command_label = Gtk.Label()
        self.system_restore_command_label.set_xalign(0)
        self.system_restore_command_label.set_selectable(True)

        performance_box.pack_start(self.nvidia_performance_command_label, False, False, 0)
        performance_box.pack_start(self.nvidia_restore_command_label, False, False, 0)
        performance_box.pack_start(self.system_performance_command_label, False, False, 0)
        performance_box.pack_start(self.system_restore_command_label, False, False, 0)

        self.default_power_profile_combo.connect("changed", self.update_performance_command_preview)

        nvidia_buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        btn_nvidia_performance = Gtk.Button(label="NVIDIA máxima performance")
        btn_nvidia_performance.set_image(Gtk.Image.new_from_icon_name("go-up-symbolic", Gtk.IconSize.BUTTON))
        btn_nvidia_performance.set_always_show_image(True)
        btn_nvidia_performance.set_tooltip_text("Salva o modo atual e aplica GpuPowerMizerMode=1.")
        btn_nvidia_performance.connect("clicked", self.set_nvidia_powermizer_performance)

        btn_nvidia_restore = Gtk.Button(label="Restaurar NVIDIA")
        btn_nvidia_restore.set_image(Gtk.Image.new_from_icon_name("edit-undo-symbolic", Gtk.IconSize.BUTTON))
        btn_nvidia_restore.set_always_show_image(True)
        btn_nvidia_restore.set_tooltip_text("Restaura o modo PowerMizer salvo antes da alteração. Se não existir, usa Adaptive/0.")
        btn_nvidia_restore.connect("clicked", self.restore_nvidia_powermizer)

        nvidia_buttons_box.pack_start(btn_nvidia_performance, False, False, 0)
        nvidia_buttons_box.pack_start(btn_nvidia_restore, False, False, 0)
        performance_box.pack_start(nvidia_buttons_box, False, False, 0)

        system_buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        btn_system_performance = Gtk.Button(label="Sistema em performance")
        btn_system_performance.set_image(Gtk.Image.new_from_icon_name("go-up-symbolic", Gtk.IconSize.BUTTON))
        btn_system_performance.set_always_show_image(True)
        btn_system_performance.set_tooltip_text("Salva o perfil atual e aplica: powerprofilesctl set performance.")
        btn_system_performance.connect("clicked", self.set_system_power_performance)

        btn_system_restore = Gtk.Button(label="Restaurar energia")
        btn_system_restore.set_image(Gtk.Image.new_from_icon_name("edit-undo-symbolic", Gtk.IconSize.BUTTON))
        btn_system_restore.set_always_show_image(True)
        btn_system_restore.set_tooltip_text("Restaura o perfil salvo antes da alteração. Se não existir, usa o fallback selecionado.")
        btn_system_restore.connect("clicked", self.restore_system_power_profile)

        system_buttons_box.pack_start(btn_system_performance, False, False, 0)
        system_buttons_box.pack_start(btn_system_restore, False, False, 0)
        performance_box.pack_start(system_buttons_box, False, False, 0)

        display_title = Gtk.Label()
        display_title.set_markup("<b>NVIDIA Display / VSync / PRIME</b>")
        display_title.set_xalign(0)
        performance_box.pack_start(display_title, False, False, 8)

        display_info = Gtk.Label()
        display_info.set_xalign(0)
        display_info.set_line_wrap(True)
        display_info.set_text(
            "Estes botões só funcionam quando a sessão está em PRIME NVIDIA completo "
            "e existe um alvo screen da NVIDIA. Em On-Demand, a Intel controla a tela, então o app bloqueia estes comandos."
        )
        performance_box.pack_start(display_info, False, False, 0)

        self.nvidia_screen_label = Gtk.Label(label="NVIDIA screen: ainda não verificado")
        self.nvidia_screen_label.set_xalign(0)
        self.nvidia_screen_label.set_selectable(True)
        self.nvidia_screen_label.set_line_wrap(True)
        performance_box.pack_start(self.nvidia_screen_label, False, False, 0)

        self.nvidia_vblank_command_label = Gtk.Label(label='nvidia-settings -a "[screen NVIDIA]/SyncToVBlank=0"')
        self.nvidia_vblank_command_label.set_xalign(0)
        self.nvidia_vblank_command_label.set_selectable(True)
        self.nvidia_flipping_command_label = Gtk.Label(label='nvidia-settings -a "[screen NVIDIA]/AllowFlipping=1"')
        self.nvidia_flipping_command_label.set_xalign(0)
        self.nvidia_flipping_command_label.set_selectable(True)
        performance_box.pack_start(self.nvidia_vblank_command_label, False, False, 0)
        performance_box.pack_start(self.nvidia_flipping_command_label, False, False, 0)

        nvidia_display_buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        btn_check_nvidia_screen = Gtk.Button(label="Verificar PRIME/screen")
        btn_check_nvidia_screen.set_image(Gtk.Image.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON))
        btn_check_nvidia_screen.set_always_show_image(True)
        btn_check_nvidia_screen.set_tooltip_text(
            "Verifica se prime-select está em nvidia e se o nvidia-settings possui um alvo screen disponível."
        )
        btn_check_nvidia_screen.connect("clicked", self.check_nvidia_prime_screen)

        btn_nvidia_vblank_off = Gtk.Button(label="Desativar VBlank NVIDIA")
        btn_nvidia_vblank_off.set_image(Gtk.Image.new_from_icon_name("media-playback-pause-symbolic", Gtk.IconSize.BUTTON))
        btn_nvidia_vblank_off.set_always_show_image(True)
        btn_nvidia_vblank_off.set_tooltip_text(
            "Salva o valor atual de SyncToVBlank e aplica SyncToVBlank=0. "
            "Só funciona em PRIME NVIDIA completo com screen NVIDIA."
        )
        btn_nvidia_vblank_off.connect("clicked", self.set_nvidia_vblank_off)

        btn_nvidia_vblank_restore = Gtk.Button(label="Restaurar VBlank NVIDIA")
        btn_nvidia_vblank_restore.set_image(Gtk.Image.new_from_icon_name("edit-undo-symbolic", Gtk.IconSize.BUTTON))
        btn_nvidia_vblank_restore.set_always_show_image(True)
        btn_nvidia_vblank_restore.set_tooltip_text("Restaura o valor anterior salvo de SyncToVBlank.")
        btn_nvidia_vblank_restore.connect("clicked", self.restore_nvidia_vblank)

        btn_nvidia_flipping_on = Gtk.Button(label="Ativar Allow Flipping")
        btn_nvidia_flipping_on.set_image(Gtk.Image.new_from_icon_name("go-up-symbolic", Gtk.IconSize.BUTTON))
        btn_nvidia_flipping_on.set_always_show_image(True)
        btn_nvidia_flipping_on.set_tooltip_text(
            "Salva o valor atual de AllowFlipping e aplica AllowFlipping=1. "
            "Page flipping normalmente é melhor para latência/performance, mas depende da sessão."
        )
        btn_nvidia_flipping_on.connect("clicked", self.set_nvidia_allow_flipping_on)

        btn_nvidia_flipping_restore = Gtk.Button(label="Restaurar Allow Flipping")
        btn_nvidia_flipping_restore.set_image(Gtk.Image.new_from_icon_name("edit-undo-symbolic", Gtk.IconSize.BUTTON))
        btn_nvidia_flipping_restore.set_always_show_image(True)
        btn_nvidia_flipping_restore.set_tooltip_text("Restaura o valor anterior salvo de AllowFlipping.")
        btn_nvidia_flipping_restore.connect("clicked", self.restore_nvidia_allow_flipping)

        nvidia_display_buttons_box.pack_start(btn_check_nvidia_screen, False, False, 0)
        nvidia_display_buttons_box.pack_start(btn_nvidia_vblank_off, False, False, 0)
        nvidia_display_buttons_box.pack_start(btn_nvidia_vblank_restore, False, False, 0)
        nvidia_display_buttons_box.pack_start(btn_nvidia_flipping_on, False, False, 0)
        nvidia_display_buttons_box.pack_start(btn_nvidia_flipping_restore, False, False, 0)
        performance_box.pack_start(nvidia_display_buttons_box, False, False, 0)

        return performance_frame

    def get_machine_state_path(self):
        config_dir = Path.home() / ".config" / "game-profile-manager"
        config_dir.mkdir(parents=True, exist_ok=True)
        return config_dir / "machine_state.json"

    def load_machine_state(self):
        path = self.get_machine_state_path()
        if not path.exists():
            return {}

        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def save_machine_state(self, data):
        path = self.get_machine_state_path()
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def update_performance_command_preview(self, widget=None):
        fallback_profile = self.default_power_profile_combo.get_active_text() if hasattr(self, "default_power_profile_combo") else "balanced"

        if not fallback_profile:
            fallback_profile = "balanced"

        nvidia_perf_cmd = 'nvidia-settings -a "[GPU NVIDIA detectada]/GpuPowerMizerMode=1"'
        nvidia_restore_cmd = 'nvidia-settings -a "[GPU NVIDIA detectada]/GpuPowerMizerMode=<valor anterior>"'
        system_perf_cmd = "powerprofilesctl set performance"
        system_restore_cmd = f"powerprofilesctl set <perfil anterior ou {fallback_profile}>"

        self.nvidia_performance_command_label.set_text(nvidia_perf_cmd)
        self.nvidia_restore_command_label.set_text(nvidia_restore_cmd)
        self.system_performance_command_label.set_text(system_perf_cmd)
        self.system_restore_command_label.set_text(system_restore_cmd)

        if hasattr(self, "nvidia_vblank_command_label"):
            self.nvidia_vblank_command_label.set_text('nvidia-settings -a "[screen NVIDIA detectada]/SyncToVBlank=0"')
        if hasattr(self, "nvidia_flipping_command_label"):
            self.nvidia_flipping_command_label.set_text('nvidia-settings -a "[screen NVIDIA detectada]/AllowFlipping=1"')

    def run_machine_command(self, args, success_message, error_label="Erro ao executar comando."):
        try:
            completed = subprocess.run(
                args,
                check=False,
                text=True,
                capture_output=True,
            )

            command = " ".join(shlex.quote(part) for part in args)
            output = [f"$ {command}"]

            if completed.stdout.strip():
                output.append(completed.stdout.strip())

            if completed.stderr.strip():
                output.append(completed.stderr.strip())

            if completed.returncode == 0:
                output.append(success_message)
                self.status_label.set_text(success_message)
            else:
                output.append(f"Erro ao executar comando. Código: {completed.returncode}")
                self.status_label.set_text(error_label)

            self.set_machine_output("\n\n".join(output))
            return completed.returncode == 0, completed.stdout.strip(), completed.stderr.strip()
        except FileNotFoundError:
            command_name = args[0] if args else "comando"
            message = f"Comando {command_name} não encontrado. Verifique se ele está instalado."
            self.set_machine_output(message)
            self.status_label.set_text(message)
            return False, "", message
        except Exception as exc:
            message = f"Erro inesperado: {exc}"
            self.set_machine_output(message)
            self.status_label.set_text(message)
            return False, "", message

    def detect_nvidia_gpu_target(self):
        try:
            completed = subprocess.run(
                ["nvidia-settings", "-q", "gpus"],
                check=False,
                text=True,
                capture_output=True,
            )
        except FileNotFoundError:
            return None, "Comando nvidia-settings não encontrado."
        except Exception as exc:
            return None, f"Erro ao executar nvidia-settings -q gpus: {exc}"

        text = "\n".join([completed.stdout or "", completed.stderr or ""])

        if completed.returncode != 0:
            return None, text.strip() or "nvidia-settings retornou erro ao detectar GPUs."

        # Exemplo esperado:
        # [0] AleNote:1[gpu:0] (NVIDIA GeForce RTX 4050 Laptop GPU)
        for line in text.splitlines():
            match = re.search(r"\[\d+\]\s+(.+?\[gpu:\d+\])\s+\((.*?)\)", line)
            if not match:
                continue

            display_target = match.group(1).strip()
            gpu_name = match.group(2).strip()
            gpu_name_upper = gpu_name.upper()
            gpu_target_match = re.search(r"(gpu:\d+)", display_target)
            gpu_target = gpu_target_match.group(1) if gpu_target_match else display_target

            if any(token in gpu_name_upper for token in ["NVIDIA", "GEFORCE", "RTX", "GTX"]):
                if hasattr(self, "nvidia_gpu_label"):
                    self.nvidia_gpu_label.set_text(f"GPU NVIDIA detectada: {display_target} ({gpu_name})")
                return gpu_target, gpu_name

        # Fallback: pega qualquer target gpu listado pelo nvidia-settings.
        match = re.search(r"\[\d+\]\s+(.+?\[gpu:\d+\])\s+\((.*?)\)", text)
        if match:
            display_target = match.group(1).strip()
            gpu_name = match.group(2).strip()
            gpu_target_match = re.search(r"(gpu:\d+)", display_target)
            gpu_target = gpu_target_match.group(1) if gpu_target_match else display_target
            if hasattr(self, "nvidia_gpu_label"):
                self.nvidia_gpu_label.set_text(f"GPU detectada: {display_target} ({gpu_name})")
            return gpu_target, gpu_name

        return None, text.strip() or "Nenhuma GPU encontrada pelo nvidia-settings."

    def query_nvidia_powermizer_mode(self, gpu_target):
        try:
            completed = subprocess.run(
                ["nvidia-settings", "-q", f"[{gpu_target}]/GpuPowerMizerMode"],
                check=False,
                text=True,
                capture_output=True,
            )
        except Exception:
            return None

        text = "\n".join([completed.stdout or "", completed.stderr or ""])

        # Exemplo:
        # Attribute 'GPUPowerMizerMode' (AleNote:1[gpu:0]): 1.
        match = re.search(r"GPUPowerMizerMode.*?:\s*(\d+)\.", text, re.IGNORECASE)
        if match:
            return match.group(1)

        match = re.search(r"Attribute.*?:\s*(\d+)\.", text)
        if match:
            return match.group(1)

        return None

    def set_nvidia_powermizer_performance(self, widget):
        gpu_target, gpu_name_or_error = self.detect_nvidia_gpu_target()

        if not gpu_target:
            message = f"Não consegui detectar a GPU NVIDIA.\n\n{gpu_name_or_error}"
            self.set_machine_output(message)
            self.status_label.set_text("Não consegui detectar a GPU NVIDIA.")
            return

        previous = self.query_nvidia_powermizer_mode(gpu_target)
        state = self.load_machine_state()

        # Salva o anterior apenas se o valor atual ainda não é 1.
        # Assim, clicar em "NVIDIA máxima performance" várias vezes não sobrescreve
        # o estado original com 1 e não quebra o botão de restaurar.
        if previous is not None and previous != "1":
            state["nvidia_powermizer_previous"] = previous
            state["nvidia_gpu_target"] = gpu_target
            state["nvidia_gpu_name"] = gpu_name_or_error
            self.save_machine_state(state)
        elif "nvidia_powermizer_previous" not in state and previous is not None:
            state["nvidia_powermizer_previous"] = previous
            state["nvidia_gpu_target"] = gpu_target
            state["nvidia_gpu_name"] = gpu_name_or_error
            self.save_machine_state(state)

        ok, stdout, stderr = self.run_machine_command(
            ["nvidia-settings", "-a", f"[{gpu_target}]/GpuPowerMizerMode=1"],
            "NVIDIA PowerMizer aplicado em Prefer Maximum Performance.",
            "Erro ao aplicar PowerMizer da NVIDIA.",
        )

        if ok:
            current_text = self.get_machine_output_text()
            saved_previous = state.get("nvidia_powermizer_previous", previous)

            extra = [
                f"GPU usada: {gpu_target}",
                f"GPU nome: {gpu_name_or_error}",
            ]

            if saved_previous is not None:
                extra.append(f"Valor anterior salvo: GpuPowerMizerMode={saved_previous}")
            else:
                extra.append("Não consegui ler o valor anterior do PowerMizer.")

            self.set_machine_output(current_text + "\n\n" + "\n".join(extra))

    def restore_nvidia_powermizer(self, widget):
        state = self.load_machine_state()

        previous = state.get("nvidia_powermizer_previous")
        gpu_target = state.get("nvidia_gpu_target")

        if not gpu_target:
            gpu_target, gpu_name_or_error = self.detect_nvidia_gpu_target()

            if not gpu_target:
                message = f"Não consegui detectar a GPU NVIDIA para restaurar.\n\n{gpu_name_or_error}"
                self.set_machine_output(message)
                self.status_label.set_text("Não consegui detectar a GPU NVIDIA.")
                return

        if previous is None:
            previous = "0"

        ok, stdout, stderr = self.run_machine_command(
            ["nvidia-settings", "-a", f"[{gpu_target}]/GpuPowerMizerMode={previous}"],
            f"NVIDIA PowerMizer restaurado para GpuPowerMizerMode={previous}.",
            "Erro ao restaurar PowerMizer da NVIDIA.",
        )

        if ok:
            # Depois de restaurar, remove o valor salvo.
            # Assim, na próxima vez que aplicar performance, ele salva novamente
            # o estado real daquele momento.
            state.pop("nvidia_powermizer_previous", None)
            state.pop("nvidia_gpu_target", None)
            state.pop("nvidia_gpu_name", None)
            self.save_machine_state(state)

    def query_prime_select_mode(self):
        try:
            completed = subprocess.run(
                ["prime-select", "query"],
                check=False,
                text=True,
                capture_output=True,
            )
        except FileNotFoundError:
            return None, "prime-select não encontrado."
        except Exception as exc:
            return None, f"Erro ao executar prime-select query: {exc}"

        text = "\n".join([completed.stdout or "", completed.stderr or ""]).strip()
        if completed.returncode != 0:
            return None, text or "prime-select retornou erro."

        return (completed.stdout or "").strip(), text

    def detect_nvidia_screen_target(self):
        try:
            completed = subprocess.run(
                ["nvidia-settings", "-q", "screens"],
                check=False,
                text=True,
                capture_output=True,
            )
        except FileNotFoundError:
            return None, "Comando nvidia-settings não encontrado."
        except Exception as exc:
            return None, f"Erro ao executar nvidia-settings -q screens: {exc}"

        text = "\n".join([completed.stdout or "", completed.stderr or ""]).strip()

        # Em PRIME NVIDIA completo costuma aparecer algo contendo [screen:0].
        match = re.search(r"([^\s]+\[screen:\d+\])", text)
        if match:
            return match.group(1).strip(), text

        # Fallback: alguns drivers permitem consultar os atributos no display padrão sem listar screens.
        # Porém, para segurança, ainda exigimos que o prime-select esteja em nvidia antes de aplicar.
        return None, text or "Nenhum alvo screen NVIDIA foi encontrado."

    def ensure_nvidia_prime_screen_available(self):
        prime_mode, prime_text = self.query_prime_select_mode()

        if prime_mode is not None and prime_mode.strip().lower() != "nvidia":
            message = (
                "Estes botões só devem ser usados em PRIME NVIDIA completo.\n\n"
                f"Modo atual do prime-select: {prime_mode}\n\n"
                "Use sudo prime-select nvidia e reinicie a sessão/notebook para habilitar estes comandos."
            )
            if hasattr(self, "nvidia_screen_label"):
                self.nvidia_screen_label.set_text("NVIDIA screen indisponível: prime-select não está em nvidia")
            self.set_machine_output(message)
            self.status_label.set_text("Indisponível: sessão não está em PRIME NVIDIA.")
            return None

        screen_target, screen_text = self.detect_nvidia_screen_target()
        if not screen_target:
            message = (
                "Não encontrei um alvo screen da NVIDIA no nvidia-settings.\n\n"
                f"prime-select: {prime_mode or prime_text}\n\n"
                f"Saída de nvidia-settings -q screens:\n{screen_text}\n\n"
                "Isso é esperado em modo On-Demand, porque a Intel/Mesa controla a tela."
            )
            if hasattr(self, "nvidia_screen_label"):
                self.nvidia_screen_label.set_text("NVIDIA screen: não encontrado")
            self.set_machine_output(message)
            self.status_label.set_text("NVIDIA screen não encontrado.")
            return None

        if hasattr(self, "nvidia_screen_label"):
            self.nvidia_screen_label.set_text(f"NVIDIA screen detectada: {screen_target}")
        return screen_target

    def check_nvidia_prime_screen(self, widget):
        prime_mode, prime_text = self.query_prime_select_mode()
        screen_target, screen_text = self.detect_nvidia_screen_target()

        output = ["Verificação PRIME/NVIDIA screen"]
        output.append(f"prime-select: {prime_mode or prime_text}")
        output.append(f"screen NVIDIA: {screen_target or 'não encontrado'}")

        if screen_text:
            output.append("\nSaída de nvidia-settings -q screens:\n" + screen_text)

        if prime_mode and prime_mode.strip().lower() == "nvidia" and screen_target:
            self.status_label.set_text("PRIME NVIDIA com screen disponível.")
            if hasattr(self, "nvidia_screen_label"):
                self.nvidia_screen_label.set_text(f"NVIDIA screen detectada: {screen_target}")
        else:
            self.status_label.set_text("NVIDIA Display/VSync indisponível nesta sessão.")
            if hasattr(self, "nvidia_screen_label"):
                self.nvidia_screen_label.set_text("NVIDIA screen indisponível nesta sessão")

        self.set_machine_output("\n".join(output))

    def query_nvidia_screen_attribute(self, screen_target, attribute_name):
        try:
            completed = subprocess.run(
                ["nvidia-settings", "-q", f"[{screen_target}]/{attribute_name}"],
                check=False,
                text=True,
                capture_output=True,
            )
        except Exception:
            return None

        text = "\n".join([completed.stdout or "", completed.stderr or ""])
        match = re.search(rf"{re.escape(attribute_name)}.*?:\s*(\d+)\.", text, re.IGNORECASE)
        if match:
            return match.group(1)

        match = re.search(r"Attribute.*?:\s*(\d+)\.", text)
        if match:
            return match.group(1)

        return None

    def set_nvidia_screen_attribute_with_restore(self, attribute_name, value, state_key, success_message, error_message):
        screen_target = self.ensure_nvidia_prime_screen_available()
        if not screen_target:
            return

        previous = self.query_nvidia_screen_attribute(screen_target, attribute_name)
        state = self.load_machine_state()

        if previous is not None and previous != str(value):
            state[state_key] = previous
            state[f"{state_key}_screen_target"] = screen_target
            self.save_machine_state(state)
        elif state_key not in state and previous is not None:
            state[state_key] = previous
            state[f"{state_key}_screen_target"] = screen_target
            self.save_machine_state(state)

        ok, stdout, stderr = self.run_machine_command(
            ["nvidia-settings", "-a", f"[{screen_target}]/{attribute_name}={value}"],
            success_message,
            error_message,
        )

        if ok:
            current_text = self.get_machine_output_text()
            saved_previous = state.get(state_key, previous)
            extra = [f"Screen usado: {screen_target}"]
            if saved_previous is not None:
                extra.append(f"Valor anterior salvo: {attribute_name}={saved_previous}")
            else:
                extra.append(f"Não consegui ler o valor anterior de {attribute_name}.")
            self.set_machine_output(current_text + "\n\n" + "\n".join(extra))

    def restore_nvidia_screen_attribute(self, attribute_name, state_key, fallback_value, success_prefix, error_message):
        state = self.load_machine_state()
        previous = state.get(state_key, str(fallback_value))
        screen_target = state.get(f"{state_key}_screen_target")

        if not screen_target:
            screen_target = self.ensure_nvidia_prime_screen_available()
            if not screen_target:
                return

        ok, stdout, stderr = self.run_machine_command(
            ["nvidia-settings", "-a", f"[{screen_target}]/{attribute_name}={previous}"],
            f"{success_prefix} restaurado para {attribute_name}={previous}.",
            error_message,
        )

        if ok:
            state.pop(state_key, None)
            state.pop(f"{state_key}_screen_target", None)
            self.save_machine_state(state)

    def set_nvidia_vblank_off(self, widget):
        self.set_nvidia_screen_attribute_with_restore(
            "SyncToVBlank",
            0,
            "nvidia_sync_to_vblank_previous",
            "VBlank NVIDIA desativado com SyncToVBlank=0.",
            "Erro ao desativar VBlank NVIDIA.",
        )

    def restore_nvidia_vblank(self, widget):
        self.restore_nvidia_screen_attribute(
            "SyncToVBlank",
            "nvidia_sync_to_vblank_previous",
            1,
            "VBlank NVIDIA",
            "Erro ao restaurar VBlank NVIDIA.",
        )

    def set_nvidia_allow_flipping_on(self, widget):
        self.set_nvidia_screen_attribute_with_restore(
            "AllowFlipping",
            1,
            "nvidia_allow_flipping_previous",
            "Allow Flipping ativado com AllowFlipping=1.",
            "Erro ao ativar Allow Flipping.",
        )

    def restore_nvidia_allow_flipping(self, widget):
        self.restore_nvidia_screen_attribute(
            "AllowFlipping",
            "nvidia_allow_flipping_previous",
            1,
            "Allow Flipping",
            "Erro ao restaurar Allow Flipping.",
        )

    def query_system_power_profile(self):
        try:
            completed = subprocess.run(
                ["powerprofilesctl", "get"],
                check=False,
                text=True,
                capture_output=True,
            )
        except Exception:
            return None

        if completed.returncode == 0:
            profile = completed.stdout.strip()
            return profile or None

        return None

    def set_system_power_performance(self, widget):
        previous = self.query_system_power_profile()
        state = self.load_machine_state()

        # Salva o perfil anterior apenas se ele ainda NÃO for performance.
        # Isso evita o mesmo problema do PowerMizer: clicar de novo no botão
        # enquanto já está em performance e sobrescrever o valor original.
        if previous and previous != "performance":
            state["system_power_profile_previous"] = previous
            self.save_machine_state(state)

        ok, stdout, stderr = self.run_machine_command(
            ["powerprofilesctl", "set", "performance"],
            "Perfil de energia do sistema aplicado em performance.",
            "Erro ao aplicar perfil de energia performance.",
        )

        if ok:
            current_text = self.get_machine_output_text()
            saved_previous = state.get("system_power_profile_previous")

            if saved_previous:
                self.set_machine_output(current_text + f"\n\nPerfil anterior salvo: {saved_previous}")
            elif previous == "performance":
                self.set_machine_output(
                    current_text
                    + "\n\nO sistema já estava em performance. Nenhum perfil anterior foi sobrescrito."
                )
            else:
                self.set_machine_output(
                    current_text
                    + "\n\nNão consegui ler o perfil anterior do sistema."
                )

    def restore_system_power_profile(self, widget):
        fallback = self.default_power_profile_combo.get_active_text() or "balanced"
        state = self.load_machine_state()
        previous = state.get("system_power_profile_previous", fallback)

        ok, stdout, stderr = self.run_machine_command(
            ["powerprofilesctl", "set", previous],
            f"Perfil de energia do sistema restaurado para {previous}.",
            "Erro ao restaurar perfil de energia do sistema.",
        )

        if ok:
            # Limpa o estado salvo após restaurar. Na próxima vez que aplicar
            # performance, o app salva novamente o perfil real daquele momento.
            state.pop("system_power_profile_previous", None)
            self.save_machine_state(state)

    def get_machine_output_text(self):
        if not hasattr(self, "machine_output"):
            return ""

        buffer = self.machine_output.get_buffer()
        start = buffer.get_start_iter()
        end = buffer.get_end_iter()
        return buffer.get_text(start, end, True)

    def update_monitor_command_preview(self, widget=None):
        primary = self.primary_monitor_input.get_text().strip() if hasattr(self, "primary_monitor_input") else "DP-0"
        secondary = self.secondary_monitor_input.get_text().strip() if hasattr(self, "secondary_monitor_input") else "HDMI-0"
        position = self.monitor_position_combo.get_active_text() if hasattr(self, "monitor_position_combo") else "left-of"

        if not primary:
            primary = "DP-0"

        if not secondary:
            secondary = "HDMI-0"

        if not position:
            position = "left-of"

        disable_cmd = f"xrandr --output {secondary} --off"
        restore_cmd = f"xrandr --output {secondary} --auto --{position} {primary}"

        self.disable_monitor_command_label.set_text(disable_cmd)
        self.restore_monitor_command_label.set_text(restore_cmd)

    def set_machine_output(self, text):
        if not hasattr(self, "machine_output"):
            return

        buffer = self.machine_output.get_buffer()
        buffer.set_text(text)

    def run_xrandr_command(self, args, success_message):
        try:
            completed = subprocess.run(
                args,
                check=False,
                text=True,
                capture_output=True,
            )

            command = " ".join(shlex.quote(part) for part in args)
            output = [f"$ {command}"]

            if completed.stdout.strip():
                output.append(completed.stdout.strip())

            if completed.stderr.strip():
                output.append(completed.stderr.strip())

            if completed.returncode == 0:
                output.append(success_message)
                self.status_label.set_text(success_message)
            else:
                output.append(f"Erro ao executar comando. Código: {completed.returncode}")
                self.status_label.set_text("Erro ao executar comando xrandr.")

            self.set_machine_output("\n\n".join(output))
        except FileNotFoundError:
            message = "Comando xrandr não encontrado. Instale com: sudo apt install x11-xserver-utils"
            self.set_machine_output(message)
            self.status_label.set_text(message)
        except Exception as exc:
            message = f"Erro inesperado: {exc}"
            self.set_machine_output(message)
            self.status_label.set_text(message)

    def disable_secondary_monitor(self, widget):
        secondary = self.secondary_monitor_input.get_text().strip()

        if not secondary:
            self.status_label.set_text("Informe o monitor secundário.")
            return

        self.run_xrandr_command(
            ["xrandr", "--output", secondary, "--off"],
            f"Monitor {secondary} desligado. Apenas o monitor principal deve ficar ativo.",
        )

    def restore_secondary_monitor(self, widget):
        primary = self.primary_monitor_input.get_text().strip()
        secondary = self.secondary_monitor_input.get_text().strip()
        position = self.monitor_position_combo.get_active_text() or "left-of"

        if not primary or not secondary:
            self.status_label.set_text("Informe o monitor principal e o secundário.")
            return

        self.run_xrandr_command(
            ["xrandr", "--output", secondary, "--auto", f"--{position}", primary],
            f"Monitor {secondary} reativado com --{position} {primary}.",
        )

    def detect_monitors(self, widget):
        try:
            completed = subprocess.run(
                ["xrandr", "--query"],
                check=False,
                text=True,
                capture_output=True,
            )
        except FileNotFoundError:
            message = "Comando xrandr não encontrado. Instale com: sudo apt install x11-xserver-utils"
            self.set_machine_output(message)
            self.status_label.set_text(message)
            return

        text = completed.stdout
        connected = []
        primary = ""

        for line in text.splitlines():
            match = re.match(r"^(\S+) connected( primary)?(?: (\d+)x(\d+)\+(\d+)\+(\d+))?", line)
            if not match:
                continue

            name = match.group(1)
            is_primary = bool(match.group(2))
            x = int(match.group(5)) if match.group(5) is not None else None
            y = int(match.group(6)) if match.group(6) is not None else None

            connected.append({"name": name, "primary": is_primary, "x": x, "y": y})

            if is_primary:
                primary = name

        if not connected:
            self.set_machine_output(text or completed.stderr or "Nenhum monitor conectado encontrado pelo xrandr.")
            self.status_label.set_text("Não consegui detectar monitores conectados.")
            return

        if not primary:
            primary = connected[0]["name"]

        secondary_candidates = [item for item in connected if item["name"] != primary]
        secondary = secondary_candidates[0]["name"] if secondary_candidates else ""

        self.primary_monitor_input.set_text(primary)
        if secondary:
            self.secondary_monitor_input.set_text(secondary)

        primary_info = next((item for item in connected if item["name"] == primary), None)
        secondary_info = next((item for item in connected if item["name"] == secondary), None)

        if primary_info and secondary_info and primary_info["x"] is not None and secondary_info["x"] is not None:
            if secondary_info["x"] < primary_info["x"]:
                self.monitor_position_combo.set_active(0)  # left-of
            elif secondary_info["x"] > primary_info["x"]:
                self.monitor_position_combo.set_active(1)  # right-of
            elif secondary_info["y"] is not None and primary_info["y"] is not None and secondary_info["y"] < primary_info["y"]:
                self.monitor_position_combo.set_active(2)  # above
            elif secondary_info["y"] is not None and primary_info["y"] is not None and secondary_info["y"] > primary_info["y"]:
                self.monitor_position_combo.set_active(3)  # below

        self.update_monitor_command_preview()
        self.set_machine_output(text)
        self.status_label.set_text(f"Detectado: principal={primary}, secundário={secondary or 'nenhum'}.")

    def set_defaults(self):
        self.check_mangohud.set_active(True)
        self.check_mangohud_visible.set_active(True)
        self.check_vram.set_active(True)
        self.check_ram.set_active(True)
        self.check_cpu_temp.set_active(True)
        self.check_gpu_temp.set_active(True)
        self.check_cpu_mhz.set_active(True)
        self.check_gpu_core_clock.set_active(True)
        self.check_gpu_mem_clock.set_active(True)
        self.check_gpu_name.set_active(True)
        self.check_gpu_stats.set_active(True)
        self.check_gpu_power.set_active(True)
        self.check_present_mode.set_active(True)
        self.mangohud_vsync_combo.set_active_id("")
        self.check_gpu_list.set_active(True)
        self.gpu_list_input.set_text("1")
        self.check_cpu_load.set_active(True)
        self.check_core_load.set_active(True)
        self.check_fps_metric_avg.set_active(True)
        self.check_fps_metric_1_low.set_active(True)
        self.check_fps_metric_01_low.set_active(True)
        self.check_frametime.set_active(True)
        self.check_frame_timing.set_active(True)
        self.check_fps_limit.set_active(True)

        self.check_gamemode.set_active(True)

        self.check_gl_shader_cache.set_active(True)
        self.check_gl_shader_cache_size.set_active(True)
        self.check_gl_skip_cleanup.set_active(True)
        self.check_gl_threaded.set_active(True)
        self.check_gl_vsync_off.set_active(True)
        self.check_gl_max_frames.set_active(True)

        self.check_proton_ntsync.set_active(True)
        self.check_vkd3d_heap.set_active(True)
        self.check_proton_no_32bit.set_active(True)
        self.check_vkd3d_shader_cache.set_active(True)

        self.vkd3d_debug_combo.set_active(1)  # none

    def on_vkd3d_present_mode_toggled(self, widget):
        if not widget.get_active():
            return

        checks = [
            getattr(self, "check_vkd3d_present_immediate", None),
            getattr(self, "check_vkd3d_present_mailbox", None),
            getattr(self, "check_vkd3d_present_fifo", None),
        ]

        for check in checks:
            if check is not None and check is not widget:
                check.set_active(False)

    def on_nodxr_toggled(self, widget):
        if widget.get_active():
            self.check_vkd3d_dxr.set_active(False)
            self.check_vkd3d_dxr12.set_active(False)

    def on_dxr_toggled(self, widget):
        if widget.get_active():
            self.check_vkd3d_nodxr.set_active(False)

    def build_mangohud_config(self):
        configs = []

        if self.check_mangohud_visible.get_active():
            configs.append("no_display=0")
        else:
            configs.append("no_display=1")

        if self.check_vram.get_active():
            configs.append("vram=1")

        if self.check_ram.get_active():
            configs.append("ram=1")

        if self.check_cpu_temp.get_active():
            configs.append("cpu_temp=1")

        if self.check_gpu_temp.get_active():
            configs.append("gpu_temp=1")

        if self.check_cpu_mhz.get_active():
            configs.append("cpu_mhz")

        if self.check_gpu_core_clock.get_active():
            configs.append("gpu_core_clock")

        if self.check_gpu_mem_clock.get_active():
            configs.append("gpu_mem_clock")

        if self.check_gpu_name.get_active():
            configs.append("gpu_name")

        if self.check_gpu_stats.get_active():
            configs.append("gpu_stats")

        if self.check_gpu_power.get_active():
            configs.append("gpu_power")

        if self.check_present_mode.get_active():
            configs.append("present_mode")

        mangohud_vsync = self.mangohud_vsync_combo.get_active_id() if hasattr(self, "mangohud_vsync_combo") else ""
        if mangohud_vsync:
            configs.append(f"vsync={mangohud_vsync}")

        if self.check_gpu_list.get_active():
            gpu_list = self.gpu_list_input.get_text().strip()
            if gpu_list:
                configs.append(f"gpu_list={gpu_list}")

        if self.check_cpu_load.get_active():
            configs.append("cpu_load")

        if self.check_core_load.get_active():
            configs.append("core_load")

        fps_metrics = []
        if self.check_fps_metric_avg.get_active():
            fps_metrics.append("avg")
        if self.check_fps_metric_1_low.get_active():
            fps_metrics.append("0.01")
        if self.check_fps_metric_01_low.get_active():
            fps_metrics.append("0.001")
        if fps_metrics:
            configs.append(f"fps_metrics={'+'.join(fps_metrics)}")

        position = self.position_combo.get_active_text()
        if position:
            configs.append(f"position={position}")

        alpha = self.alpha_input.get_text().strip()
        if alpha:
            configs.append(f"background_alpha={alpha}")

        if self.check_frametime.get_active():
            configs.append("frametime=1")

        if self.check_frame_timing.get_active():
            configs.append("frame_timing=1")

        if self.check_fps_method_early.get_active():
            configs.append("fps_limit_method=early")

        if self.check_fps_limit.get_active():
            fps_limit = self.fps_input.get_text().strip()
            if fps_limit:
                configs.append(f"fps_limit={fps_limit}")

        return ",".join(configs)

    def q(self, value):
        return shlex.quote(value)

    def append_env(self, env_vars, key, value):
        if value:
            env_vars.append(f"{key}={self.q(value)}")

    def generate(self, widget):
        env_vars = []
        wrappers = []

        # NVIDIA / PRIME
        if self.check_prime.get_active():
            env_vars.append("__NV_PRIME_RENDER_OFFLOAD=1")

        if self.check_glx_vendor.get_active():
            env_vars.append("__GLX_VENDOR_LIBRARY_NAME=nvidia")

        if self.check_nv_optimus.get_active():
            env_vars.append("VK_LAYER_NV_optimus=NVIDIA_only")

        # Intel / Mesa
        if self.check_mesa_vblank_off.get_active():
            env_vars.append("vblank_mode=0")

        if self.check_mesa_vk_immediate.get_active():
            env_vars.append("MESA_VK_WSI_PRESENT_MODE=immediate")

        # MangoHud
        if self.check_mangohud.get_active():
            env_vars.append("MANGOHUD=1")
            mangohud_config = self.build_mangohud_config()
            if mangohud_config:
                env_vars.append(f"MANGOHUD_CONFIG={self.q(mangohud_config)}")

        # DXVK
        if self.check_dxvk_async.get_active():
            env_vars.append("DXVK_ASYNC=1")

        if self.check_dxvk_state_cache.get_active():
            env_vars.append("DXVK_STATE_CACHE=1")

        # VKD3D / Proton
        if self.check_vkd3d_shader_cache.get_active():
            env_vars.append("VKD3D_SHADER_CACHE=1")

        if self.check_proton_ntsync.get_active():
            env_vars.append("PROTON_USE_NTSYNC=1")

        if self.check_vkd3d_heap.get_active():
            env_vars.append("PROTON_VKD3D_HEAP=1")

        if self.check_proton_no_32bit.get_active():
            env_vars.append("PROTON_NVIDIA_LIBS_NO_32BIT=1")

        if self.check_proton_seccomp.get_active():
            env_vars.append("PROTON_USE_SECCOMP=1")

        debug_value = self.vkd3d_debug_combo.get_active_text()
        if debug_value:
            env_vars.append(f"VKD3D_DEBUG={debug_value}")

        shader_debug_value = self.vkd3d_shader_debug_combo.get_active_text()
        if shader_debug_value:
            env_vars.append(f"VKD3D_SHADER_DEBUG={shader_debug_value}")

        if self.check_vkd3d_present_immediate.get_active():
            env_vars.append("VKD3D_SWAPCHAIN_PRESENT_MODE=IMMEDIATE")
        elif self.check_vkd3d_present_mailbox.get_active():
            env_vars.append("VKD3D_SWAPCHAIN_PRESENT_MODE=MAILBOX")
        elif self.check_vkd3d_present_fifo.get_active():
            env_vars.append("VKD3D_SWAPCHAIN_PRESENT_MODE=FIFO")

        frame_rate = self.vkd3d_frame_rate_input.get_text().strip()
        if frame_rate:
            env_vars.append(f"VKD3D_FRAME_RATE={frame_rate}")

        self.append_env(env_vars, "VKD3D_LOG_FILE", self.vkd3d_log_file_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_VULKAN_DEVICE", self.vkd3d_vulkan_device_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_FILTER_DEVICE_NAME", self.vkd3d_filter_device_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_DISABLE_EXTENSIONS", self.vkd3d_disable_extensions_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_SHADER_CACHE_PATH", self.vkd3d_shader_cache_path_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_PROFILE_PATH", self.vkd3d_profile_path_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_SHADER_DUMP_PATH", self.vkd3d_shader_dump_path_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_SHADER_OVERRIDE", self.vkd3d_shader_override_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_AUTO_CAPTURE_SHADER", self.vkd3d_auto_capture_shader_input.get_text().strip())
        self.append_env(env_vars, "VKD3D_AUTO_CAPTURE_COUNTS", self.vkd3d_auto_capture_counts_input.get_text().strip())

        vkd3d_config = []

        if self.check_vkd3d_vk_debug.get_active():
            vkd3d_config.append("vk_debug")

        if self.check_vkd3d_skip_workarounds.get_active():
            vkd3d_config.append("skip_application_workarounds")

        if self.check_vkd3d_nodxr.get_active():
            vkd3d_config.append("nodxr")

        if self.check_vkd3d_dxr.get_active():
            vkd3d_config.append("dxr")

        if self.check_vkd3d_dxr12.get_active():
            vkd3d_config.append("dxr12")

        if self.check_vkd3d_force_static_cbv.get_active():
            vkd3d_config.append("force_static_cbv")

        if self.check_vkd3d_single_queue.get_active():
            vkd3d_config.append("single_queue")

        if self.check_vkd3d_no_upload_hvv.get_active():
            vkd3d_config.append("no_upload_hvv")

        if self.check_vkd3d_force_host_cached.get_active():
            vkd3d_config.append("force_host_cached")

        if self.check_vkd3d_no_invariant_position.get_active():
            vkd3d_config.append("no_invariant_position")

        if self.check_vkd3d_pipeline_library_app_cache.get_active():
            vkd3d_config.append("pipeline_library_app_cache")

        if self.check_vkd3d_breadcrumbs.get_active():
            vkd3d_config.append("breadcrumbs")

        if self.check_vkd3d_descriptor_qa_checks.get_active():
            vkd3d_config.append("descriptor_qa_checks")

        if vkd3d_config:
            env_vars.append(f"VKD3D_CONFIG={','.join(vkd3d_config)}")

        # NVIDIA GL / Cache
        if self.check_gl_shader_cache.get_active():
            env_vars.append("__GL_SHADER_DISK_CACHE=1")

        if self.check_gl_shader_cache_size.get_active():
            cache_size = self.cache_size_input.get_text().strip()
            if cache_size:
                env_vars.append(f"__GL_SHADER_DISK_CACHE_SIZE={cache_size}")

        if self.check_gl_threaded.get_active():
            env_vars.append("__GL_THREADED_OPTIMIZATIONS=1")

        if self.check_gl_vsync_off.get_active():
            env_vars.append("__GL_SYNC_TO_VBLANK=0")

        if self.check_gl_skip_cleanup.get_active():
            env_vars.append("__GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1")

        if self.check_gl_max_frames.get_active():
            env_vars.append("__GL_MaxFramesAllowed=1")

        # Wrappers
        if self.check_gamemode.get_active():
            wrappers.append("gamemoderun")

        cmd_parts = env_vars + wrappers + ["%command%"]
        cmd = " ".join(cmd_parts)

        self.output.set_text(cmd)

    def get_profiles_dir(self):
        profiles_dir = Path.home() / ".config" / "game-profile-manager" / "profiles"
        profiles_dir.mkdir(parents=True, exist_ok=True)
        return profiles_dir

    def slugify(self, text):
        text = text.strip().lower()
        text = re.sub(r"[^a-z0-9]+", "-", text)
        return text.strip("-") or "profile"

    def combo_get(self, combo):
        return combo.get_active_text() or ""

    def combo_get_id(self, combo):
        return combo.get_active_id() or ""

    def combo_set_id(self, combo, value, fallback_index=0):
        value = value or ""
        if combo.set_active_id(value):
            return
        combo.set_active(fallback_index)

    def combo_set(self, combo, value, values):
        value = value or ""
        for i, item in enumerate(values):
            if item == value:
                combo.set_active(i)
                return
        combo.set_active(0)

    def collect_profile(self):
        return {
            "profile_name": self.profile_name_input.get_text().strip(),

            "nvidia_prime": self.check_prime.get_active(),
            "glx_vendor": self.check_glx_vendor.get_active(),
            "nv_optimus": self.check_nv_optimus.get_active(),

            "mesa_vblank_off": self.check_mesa_vblank_off.get_active(),
            "mesa_vk_immediate": self.check_mesa_vk_immediate.get_active(),

            "mangohud": self.check_mangohud.get_active(),
            "mangohud_visible": self.check_mangohud_visible.get_active(),
            "vram": self.check_vram.get_active(),
            "ram": self.check_ram.get_active(),
            "cpu_temp": self.check_cpu_temp.get_active(),
            "gpu_temp": self.check_gpu_temp.get_active(),
            "cpu_mhz": self.check_cpu_mhz.get_active(),
            "gpu_core_clock": self.check_gpu_core_clock.get_active(),
            "gpu_mem_clock": self.check_gpu_mem_clock.get_active(),
            "gpu_name": self.check_gpu_name.get_active(),
            "gpu_stats": self.check_gpu_stats.get_active(),
            "gpu_power": self.check_gpu_power.get_active(),
            "present_mode": self.check_present_mode.get_active(),
            "mangohud_vsync_mode": self.combo_get_id(self.mangohud_vsync_combo),
            "gpu_list_enabled": self.check_gpu_list.get_active(),
            "gpu_list": self.gpu_list_input.get_text().strip(),
            "cpu_load": self.check_cpu_load.get_active(),
            "core_load": self.check_core_load.get_active(),
            "fps_metric_avg": self.check_fps_metric_avg.get_active(),
            "fps_metric_1_low": self.check_fps_metric_1_low.get_active(),
            "fps_metric_01_low": self.check_fps_metric_01_low.get_active(),
            "frametime": self.check_frametime.get_active(),
            "frame_timing": self.check_frame_timing.get_active(),
            "fps_limit_enabled": self.check_fps_limit.get_active(),
            "fps_limit": self.fps_input.get_text().strip(),
            "fps_method_early": self.check_fps_method_early.get_active(),
            "position": self.position_combo.get_active_text(),
            "background_alpha": self.alpha_input.get_text().strip(),

            "gamemode": self.check_gamemode.get_active(),

            "dxvk_async": self.check_dxvk_async.get_active(),
            "dxvk_state_cache": self.check_dxvk_state_cache.get_active(),

            "vkd3d_shader_cache": self.check_vkd3d_shader_cache.get_active(),
            "proton_ntsync": self.check_proton_ntsync.get_active(),
            "vkd3d_heap": self.check_vkd3d_heap.get_active(),
            "proton_no_32bit": self.check_proton_no_32bit.get_active(),
            "proton_seccomp": self.check_proton_seccomp.get_active(),

            "vkd3d_debug": self.combo_get(self.vkd3d_debug_combo),
            "vkd3d_shader_debug": self.combo_get(self.vkd3d_shader_debug_combo),
            "vkd3d_present_immediate": self.check_vkd3d_present_immediate.get_active(),
            "vkd3d_present_mailbox": self.check_vkd3d_present_mailbox.get_active(),
            "vkd3d_present_fifo": self.check_vkd3d_present_fifo.get_active(),
            "vkd3d_frame_rate": self.vkd3d_frame_rate_input.get_text().strip(),
            "vkd3d_log_file": self.vkd3d_log_file_input.get_text().strip(),
            "vkd3d_vulkan_device": self.vkd3d_vulkan_device_input.get_text().strip(),
            "vkd3d_filter_device": self.vkd3d_filter_device_input.get_text().strip(),
            "vkd3d_disable_extensions": self.vkd3d_disable_extensions_input.get_text().strip(),
            "vkd3d_shader_cache_path": self.vkd3d_shader_cache_path_input.get_text().strip(),
            "vkd3d_profile_path": self.vkd3d_profile_path_input.get_text().strip(),
            "vkd3d_shader_dump_path": self.vkd3d_shader_dump_path_input.get_text().strip(),
            "vkd3d_shader_override": self.vkd3d_shader_override_input.get_text().strip(),
            "vkd3d_auto_capture_shader": self.vkd3d_auto_capture_shader_input.get_text().strip(),
            "vkd3d_auto_capture_counts": self.vkd3d_auto_capture_counts_input.get_text().strip(),

            "vkd3d_vk_debug": self.check_vkd3d_vk_debug.get_active(),
            "vkd3d_skip_workarounds": self.check_vkd3d_skip_workarounds.get_active(),
            "vkd3d_nodxr": self.check_vkd3d_nodxr.get_active(),
            "vkd3d_dxr": self.check_vkd3d_dxr.get_active(),
            "vkd3d_dxr12": self.check_vkd3d_dxr12.get_active(),
            "vkd3d_force_static_cbv": self.check_vkd3d_force_static_cbv.get_active(),
            "vkd3d_single_queue": self.check_vkd3d_single_queue.get_active(),
            "vkd3d_no_upload_hvv": self.check_vkd3d_no_upload_hvv.get_active(),
            "vkd3d_force_host_cached": self.check_vkd3d_force_host_cached.get_active(),
            "vkd3d_no_invariant_position": self.check_vkd3d_no_invariant_position.get_active(),
            "vkd3d_pipeline_library_app_cache": self.check_vkd3d_pipeline_library_app_cache.get_active(),
            "vkd3d_breadcrumbs": self.check_vkd3d_breadcrumbs.get_active(),
            "vkd3d_descriptor_qa_checks": self.check_vkd3d_descriptor_qa_checks.get_active(),

            "gl_shader_cache": self.check_gl_shader_cache.get_active(),
            "gl_shader_cache_size_enabled": self.check_gl_shader_cache_size.get_active(),
            "gl_shader_cache_size": self.cache_size_input.get_text().strip(),
            "gl_skip_cleanup": self.check_gl_skip_cleanup.get_active(),
            "gl_threaded": self.check_gl_threaded.get_active(),
            "gl_vsync_off": self.check_gl_vsync_off.get_active(),
            "gl_max_frames": self.check_gl_max_frames.get_active(),

            "primary_monitor": self.primary_monitor_input.get_text().strip() if hasattr(self, "primary_monitor_input") else "DP-0",
            "secondary_monitor": self.secondary_monitor_input.get_text().strip() if hasattr(self, "secondary_monitor_input") else "HDMI-0",
            "monitor_position": self.monitor_position_combo.get_active_text() if hasattr(self, "monitor_position_combo") else "left-of",
            "default_power_profile": self.default_power_profile_combo.get_active_text() if hasattr(self, "default_power_profile_combo") else "balanced",
        }

    def apply_profile(self, data):
        self.profile_name_input.set_text(data.get("profile_name", ""))

        self.check_prime.set_active(data.get("nvidia_prime", False))
        self.check_glx_vendor.set_active(data.get("glx_vendor", False))
        self.check_nv_optimus.set_active(data.get("nv_optimus", False))

        self.check_mesa_vblank_off.set_active(data.get("mesa_vblank_off", False))
        self.check_mesa_vk_immediate.set_active(data.get("mesa_vk_immediate", False))

        self.check_mangohud.set_active(data.get("mangohud", False))
        self.check_mangohud_visible.set_active(data.get("mangohud_visible", True))
        self.check_vram.set_active(data.get("vram", False))
        self.check_ram.set_active(data.get("ram", False))
        self.check_cpu_temp.set_active(data.get("cpu_temp", False))
        self.check_gpu_temp.set_active(data.get("gpu_temp", False))
        self.check_cpu_mhz.set_active(data.get("cpu_mhz", False))
        self.check_gpu_core_clock.set_active(data.get("gpu_core_clock", False))
        self.check_gpu_mem_clock.set_active(data.get("gpu_mem_clock", False))
        self.check_gpu_name.set_active(data.get("gpu_name", False))
        self.check_gpu_stats.set_active(data.get("gpu_stats", False))
        self.check_gpu_power.set_active(data.get("gpu_power", False))
        self.check_present_mode.set_active(data.get("present_mode", False))
        self.combo_set_id(self.mangohud_vsync_combo, data.get("mangohud_vsync_mode", ""))
        self.check_gpu_list.set_active(data.get("gpu_list_enabled", False))
        self.gpu_list_input.set_text(data.get("gpu_list", "1"))
        self.check_cpu_load.set_active(data.get("cpu_load", False))
        self.check_core_load.set_active(data.get("core_load", False))
        self.check_fps_metric_avg.set_active(data.get("fps_metric_avg", False))
        self.check_fps_metric_1_low.set_active(data.get("fps_metric_1_low", False))
        self.check_fps_metric_01_low.set_active(data.get("fps_metric_01_low", False))
        self.check_frametime.set_active(data.get("frametime", False))
        self.check_frame_timing.set_active(data.get("frame_timing", False))
        self.check_fps_limit.set_active(data.get("fps_limit_enabled", False))
        self.fps_input.set_text(data.get("fps_limit", "60"))
        self.check_fps_method_early.set_active(data.get("fps_method_early", False))
        self.alpha_input.set_text(data.get("background_alpha", "0.5"))

        self.combo_set(
            self.position_combo,
            data.get("position", "top-right"),
            ["top-right", "top-left", "bottom-right", "bottom-left"],
        )

        self.check_gamemode.set_active(data.get("gamemode", False))

        self.check_dxvk_async.set_active(data.get("dxvk_async", False))
        self.check_dxvk_state_cache.set_active(data.get("dxvk_state_cache", False))

        self.check_vkd3d_shader_cache.set_active(data.get("vkd3d_shader_cache", False))
        self.check_proton_ntsync.set_active(data.get("proton_ntsync", False))
        self.check_vkd3d_heap.set_active(data.get("vkd3d_heap", False))
        self.check_proton_no_32bit.set_active(data.get("proton_no_32bit", False))
        self.check_proton_seccomp.set_active(data.get("proton_seccomp", False))

        self.combo_set(
            self.vkd3d_debug_combo,
            data.get("vkd3d_debug", "none"),
            ["", "none", "err", "warn", "info", "fixme", "trace"],
        )
        self.combo_set(
            self.vkd3d_shader_debug_combo,
            data.get("vkd3d_shader_debug", ""),
            ["", "none", "err", "warn", "info", "fixme", "trace"],
        )
        legacy_present_mode = data.get("vkd3d_present_mode", "")
        self.check_vkd3d_present_immediate.set_active(data.get("vkd3d_present_immediate", legacy_present_mode == "IMMEDIATE"))
        self.check_vkd3d_present_mailbox.set_active(data.get("vkd3d_present_mailbox", legacy_present_mode == "MAILBOX"))
        self.check_vkd3d_present_fifo.set_active(data.get("vkd3d_present_fifo", legacy_present_mode == "FIFO"))

        self.vkd3d_frame_rate_input.set_text(data.get("vkd3d_frame_rate", ""))
        self.vkd3d_log_file_input.set_text(data.get("vkd3d_log_file", ""))
        self.vkd3d_vulkan_device_input.set_text(data.get("vkd3d_vulkan_device", ""))
        self.vkd3d_filter_device_input.set_text(data.get("vkd3d_filter_device", ""))
        self.vkd3d_disable_extensions_input.set_text(data.get("vkd3d_disable_extensions", ""))
        self.vkd3d_shader_cache_path_input.set_text(data.get("vkd3d_shader_cache_path", ""))
        self.vkd3d_profile_path_input.set_text(data.get("vkd3d_profile_path", ""))
        self.vkd3d_shader_dump_path_input.set_text(data.get("vkd3d_shader_dump_path", ""))
        self.vkd3d_shader_override_input.set_text(data.get("vkd3d_shader_override", ""))
        self.vkd3d_auto_capture_shader_input.set_text(data.get("vkd3d_auto_capture_shader", ""))
        self.vkd3d_auto_capture_counts_input.set_text(data.get("vkd3d_auto_capture_counts", ""))

        self.check_vkd3d_vk_debug.set_active(data.get("vkd3d_vk_debug", False))
        self.check_vkd3d_skip_workarounds.set_active(data.get("vkd3d_skip_workarounds", False))
        self.check_vkd3d_nodxr.set_active(data.get("vkd3d_nodxr", False))
        self.check_vkd3d_dxr.set_active(data.get("vkd3d_dxr", False))
        self.check_vkd3d_dxr12.set_active(data.get("vkd3d_dxr12", False))
        self.check_vkd3d_force_static_cbv.set_active(data.get("vkd3d_force_static_cbv", False))
        self.check_vkd3d_single_queue.set_active(data.get("vkd3d_single_queue", False))
        self.check_vkd3d_no_upload_hvv.set_active(data.get("vkd3d_no_upload_hvv", False))
        self.check_vkd3d_force_host_cached.set_active(data.get("vkd3d_force_host_cached", False))
        self.check_vkd3d_no_invariant_position.set_active(data.get("vkd3d_no_invariant_position", False))
        self.check_vkd3d_pipeline_library_app_cache.set_active(data.get("vkd3d_pipeline_library_app_cache", False))
        self.check_vkd3d_breadcrumbs.set_active(data.get("vkd3d_breadcrumbs", False))
        self.check_vkd3d_descriptor_qa_checks.set_active(data.get("vkd3d_descriptor_qa_checks", False))

        self.check_gl_shader_cache.set_active(data.get("gl_shader_cache", False))
        self.check_gl_shader_cache_size.set_active(data.get("gl_shader_cache_size_enabled", False))
        self.cache_size_input.set_text(data.get("gl_shader_cache_size", "1000000000"))
        self.check_gl_skip_cleanup.set_active(data.get("gl_skip_cleanup", False))
        self.check_gl_threaded.set_active(data.get("gl_threaded", False))
        self.check_gl_vsync_off.set_active(data.get("gl_vsync_off", False))
        self.check_gl_max_frames.set_active(data.get("gl_max_frames", False))

        if hasattr(self, "primary_monitor_input"):
            self.primary_monitor_input.set_text(data.get("primary_monitor", "DP-0"))
        if hasattr(self, "secondary_monitor_input"):
            self.secondary_monitor_input.set_text(data.get("secondary_monitor", "HDMI-0"))
        if hasattr(self, "monitor_position_combo"):
            self.combo_set(
                self.monitor_position_combo,
                data.get("monitor_position", "left-of"),
                ["left-of", "right-of", "above", "below"],
            )
        if hasattr(self, "default_power_profile_combo"):
            self.combo_set(
                self.default_power_profile_combo,
                data.get("default_power_profile", "balanced"),
                ["balanced", "power-saver", "performance"],
            )
        if hasattr(self, "disable_monitor_command_label"):
            self.update_monitor_command_preview()
        if hasattr(self, "nvidia_performance_command_label"):
            self.update_performance_command_preview()

    def refresh_profiles_combo(self):
        self.profile_combo.remove_all()

        profiles_dir = self.get_profiles_dir()
        profiles = sorted(profiles_dir.glob("*.json"))

        for profile in profiles:
            self.profile_combo.append_text(profile.stem)

        if profiles:
            self.profile_combo.set_active(0)

    def save_profile(self, widget):
        data = self.collect_profile()
        profile_name = data.get("profile_name") or "Perfil sem nome"
        slug = self.slugify(profile_name)

        path = self.get_profiles_dir() / f"{slug}.json"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

        self.refresh_profiles_combo()
        self.status_label.set_text(f"Perfil salvo em: {path}")

    def load_profile(self, widget):
        selected = self.profile_combo.get_active_text()

        if not selected:
            self.status_label.set_text("Nenhum perfil selecionado.")
            return

        path = self.get_profiles_dir() / f"{selected}.json"

        if not path.exists():
            self.status_label.set_text("Arquivo de perfil não encontrado.")
            return

        data = json.loads(path.read_text(encoding="utf-8"))
        self.apply_profile(data)
        self.generate(None)
        self.status_label.set_text(f"Perfil carregado: {path}")

    def delete_profile(self, widget):
        selected = self.profile_combo.get_active_text()

        if not selected:
            self.status_label.set_text("Nenhum perfil selecionado para excluir.")
            return

        path = self.get_profiles_dir() / f"{selected}.json"

        if not path.exists():
            self.status_label.set_text("Arquivo de perfil não encontrado.")
            self.refresh_profiles_combo()
            return

        path.unlink()

        self.refresh_profiles_combo()
        self.status_label.set_text(f"Perfil excluído: {selected}")

    def copy_to_clipboard(self, widget):
        text = self.output.get_text()

        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(text, -1)
        clipboard.store()

        self.status_label.set_text("Comando copiado para a área de transferência!")


if __name__ == "__main__":
    win = App()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
