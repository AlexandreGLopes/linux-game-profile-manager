#!/usr/bin/env python3
import json
import re
from pathlib import Path
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk


class App(Gtk.Window):
    def __init__(self):
        super().__init__(title="Game Profile Manager")
        self.set_default_size(760, 720)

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

        self.check_frametime = Gtk.CheckButton(label="Mostrar frametime")
        self.check_frametime.set_tooltip_text(
            "Mostra gráfico/linha de frametime. Útil para enxergar stutters."
        )

        self.check_frame_timing = Gtk.CheckButton(label="Mostrar frame timing")
        self.check_frame_timing.set_tooltip_text(
            "Mostra informações de timing dos frames no MangoHud."
        )

        self.check_fps_limit = Gtk.CheckButton(label="Limitar FPS")
        self.check_fps_limit.set_tooltip_text(
            "Ativa fps_limit no MangoHud."
        )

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
        # VKD3D / Proton DX12
        # =========================
        vkd3d_frame = Gtk.Frame(label="VKD3D / Proton / DirectX 12")
        vkd3d_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        vkd3d_box.set_border_width(10)
        vkd3d_frame.add(vkd3d_box)

        self.check_vkd3d_shader_cache = Gtk.CheckButton(label="VKD3D_SHADER_CACHE=1")
        self.check_vkd3d_shader_cache.set_tooltip_text(
            "Tenta garantir cache de shader do VKD3D. Em Proton moderno geralmente já vem ativo, mas pode ser testado."
        )

        self.check_proton_ntsync = Gtk.CheckButton(label="PROTON_USE_NTSYNC=1")
        self.check_proton_ntsync.set_tooltip_text(
            "Usa NTSYNC no Proton quando disponível. Pode melhorar sincronização de threads em alguns jogos."
        )

        self.check_vkd3d_heap = Gtk.CheckButton(label="PROTON_VKD3D_HEAP=1")
        self.check_vkd3d_heap.set_tooltip_text(
            "Ajuste de heap/memória do VKD3D. Alguns usuários relatam melhora de estabilidade em NVIDIA."
        )

        self.check_proton_no_32bit = Gtk.CheckButton(label="PROTON_NVIDIA_LIBS_NO_32BIT=1")
        self.check_proton_no_32bit.set_tooltip_text(
            "Evita carregar bibliotecas NVIDIA 32-bit no Proton. Pode ajudar em alguns setups, mas não é obrigatório."
        )

        self.check_proton_seccomp = Gtk.CheckButton(label="PROTON_USE_SECCOMP=1")
        self.check_proton_seccomp.set_tooltip_text(
            "Ativa uso de seccomp no Proton. É uma opção experimental/legada que alguns usuários testam."
        )

        self.check_vkd3d_debug_none = Gtk.CheckButton(label="VKD3D_DEBUG=none")
        self.check_vkd3d_debug_none.set_tooltip_text(
            "Desativa logs do VKD3D. Não deveria mudar renderização, mas pode reduzir overhead de log e ruído."
        )

        title_vkd3d = Gtk.Label(label="Opções VKD3D_CONFIG")
        title_vkd3d.set_xalign(0)

        self.check_vkd3d_no_upload_hvv = Gtk.CheckButton(label="no_upload_hvv")
        self.check_vkd3d_no_upload_hvv.set_tooltip_text(
            "Altera forma de upload de memória. Pode melhorar estabilidade/performance em alguns casos."
        )

        self.check_vkd3d_upload_hvv = Gtk.CheckButton(label="upload_hvv")
        self.check_vkd3d_upload_hvv.set_tooltip_text(
            "Comportamento padrão moderno de upload de memória."
        )

        self.check_vkd3d_force_static_cbv = Gtk.CheckButton(label="force_static_cbv")
        self.check_vkd3d_force_static_cbv.set_tooltip_text(
            "Força buffers constantes estáticos. Pode melhorar performance em alguns jogos."
        )

        self.check_vkd3d_force_host_cached = Gtk.CheckButton(label="force_host_cached")
        self.check_vkd3d_force_host_cached.set_tooltip_text(
            "Usa memória host-cached. Pode ajudar em CPUs mais fracas."
        )

        self.check_vkd3d_single_queue = Gtk.CheckButton(label="single_queue")
        self.check_vkd3d_single_queue.set_tooltip_text(
            "Força uso de uma única fila. Pode melhorar consistência de frame pacing."
        )

        self.check_vkd3d_no_upload_hvv.connect(
            "toggled", self.on_no_upload_hvv_toggled
        )
        self.check_vkd3d_upload_hvv.connect(
            "toggled", self.on_upload_hvv_toggled
        )

        self.check_vkd3d_no_upload_hvv.set_margin_start(20)
        self.check_vkd3d_upload_hvv.set_margin_start(20)
        self.check_vkd3d_force_static_cbv.set_margin_start(20)
        self.check_vkd3d_force_host_cached.set_margin_start(20)
        self.check_vkd3d_single_queue.set_margin_start(20)

        vkd3d_box.pack_start(self.check_vkd3d_shader_cache, False, False, 0)
        vkd3d_box.pack_start(self.check_proton_ntsync, False, False, 0)
        vkd3d_box.pack_start(self.check_vkd3d_heap, False, False, 0)
        vkd3d_box.pack_start(self.check_proton_no_32bit, False, False, 0)
        vkd3d_box.pack_start(self.check_proton_seccomp, False, False, 0)
        vkd3d_box.pack_start(self.check_vkd3d_debug_none, False, False, 0)

        vkd3d_box.pack_start(title_vkd3d, False, False, 5)
        vkd3d_box.pack_start(self.check_vkd3d_no_upload_hvv, False, False, 0)
        vkd3d_box.pack_start(self.check_vkd3d_upload_hvv, False, False, 0)
        vkd3d_box.pack_start(self.check_vkd3d_force_static_cbv, False, False, 0)
        vkd3d_box.pack_start(self.check_vkd3d_force_host_cached, False, False, 0)
        vkd3d_box.pack_start(self.check_vkd3d_single_queue, False, False, 0)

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
        btn_delete_profile.connect("clicked", self.delete_profile)

        left_buttons_box.pack_start(btn_save_profile, False, False, 0)
        left_buttons_box.pack_start(btn_load_profile, False, False, 0)

        btn_delete_profile.set_image(
            Gtk.Image.new_from_icon_name("user-trash-symbolic", Gtk.IconSize.BUTTON)
        )
        btn_delete_profile.set_always_show_image(True)
        btn_delete_profile.set_tooltip_text("Excluir perfil selecionado")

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
        # Layout com scroll
        # =========================
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content_box.set_border_width(6)

        content_box.pack_start(profile_frame, False, False, 0)
        content_box.pack_start(nvidia_frame, False, False, 0)
        content_box.pack_start(mango_frame, False, False, 0)
        content_box.pack_start(system_frame, False, False, 0)
        content_box.pack_start(dxvk_frame, False, False, 0)
        content_box.pack_start(vkd3d_frame, False, False, 0)
        content_box.pack_start(gl_frame, False, False, 0)

        scroll.add(content_box)
        main_box.pack_start(scroll, True, True, 0)

        # =========================
        # Botão e output
        # =========================
        btn = Gtk.Button(label="Gerar comando Steam")
        btn.connect("clicked", self.generate)
        main_box.pack_start(btn, False, False, 0)

        output_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.output = Gtk.Entry()
        self.output.set_hexpand(True)

        btn_copy = Gtk.Button(label="Copiar")
        btn_copy.set_image(
            Gtk.Image.new_from_icon_name("edit-copy-symbolic", Gtk.IconSize.BUTTON)
        )
        btn_copy.set_always_show_image(True)
        btn_copy.set_tooltip_text("Copiar comando")
        btn_copy.connect("clicked", self.copy_to_clipboard)

        output_box.pack_start(self.output, True, True, 0)
        output_box.pack_start(btn_copy, False, False, 0)

        main_box.pack_start(output_box, False, False, 0)

        # Defaults úteis para Elden Ring
        self.set_defaults()
        self.refresh_profiles_combo()

    def set_defaults(self):
        self.check_mangohud.set_active(True)
        self.check_mangohud_visible.set_active(True)
        self.check_vram.set_active(True)
        self.check_ram.set_active(True)
        self.check_cpu_temp.set_active(True)
        self.check_gpu_temp.set_active(True)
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
        self.check_vkd3d_debug_none.set_active(True)

    def on_no_upload_hvv_toggled(self, widget):
        if widget.get_active():
            self.check_vkd3d_upload_hvv.set_active(False)

    def on_upload_hvv_toggled(self, widget):
        if widget.get_active():
            self.check_vkd3d_no_upload_hvv.set_active(False)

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

        # MangoHud
        if self.check_mangohud.get_active():
            env_vars.append("MANGOHUD=1")
            mangohud_config = self.build_mangohud_config()
            if mangohud_config:
                env_vars.append(f'MANGOHUD_CONFIG="{mangohud_config}"')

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

        vkd3d_config = []

        if self.check_vkd3d_no_upload_hvv.get_active():
            vkd3d_config.append("no_upload_hvv")

        if self.check_vkd3d_upload_hvv.get_active():
            vkd3d_config.append("upload_hvv")

        if self.check_vkd3d_force_static_cbv.get_active():
            vkd3d_config.append("force_static_cbv")

        if self.check_vkd3d_force_host_cached.get_active():
            vkd3d_config.append("force_host_cached")

        if self.check_vkd3d_single_queue.get_active():
            vkd3d_config.append("single_queue")

        if vkd3d_config:
            env_vars.append(f"VKD3D_CONFIG={','.join(vkd3d_config)}")

        if self.check_vkd3d_debug_none.get_active():
            env_vars.append("VKD3D_DEBUG=none")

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

    def collect_profile(self):
        return {
            "profile_name": self.profile_name_input.get_text().strip(),

            "nvidia_prime": self.check_prime.get_active(),
            "glx_vendor": self.check_glx_vendor.get_active(),
            "nv_optimus": self.check_nv_optimus.get_active(),

            "mangohud": self.check_mangohud.get_active(),
            "mangohud_visible": self.check_mangohud_visible.get_active(),
            "vram": self.check_vram.get_active(),
            "ram": self.check_ram.get_active(),
            "cpu_temp": self.check_cpu_temp.get_active(),
            "gpu_temp": self.check_gpu_temp.get_active(),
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
            "vkd3d_debug_none": self.check_vkd3d_debug_none.get_active(),

            "vkd3d_no_upload_hvv": self.check_vkd3d_no_upload_hvv.get_active(),
            "vkd3d_upload_hvv": self.check_vkd3d_upload_hvv.get_active(),
            "vkd3d_force_static_cbv": self.check_vkd3d_force_static_cbv.get_active(),
            "vkd3d_force_host_cached": self.check_vkd3d_force_host_cached.get_active(),
            "vkd3d_single_queue": self.check_vkd3d_single_queue.get_active(),

            "gl_shader_cache": self.check_gl_shader_cache.get_active(),
            "gl_shader_cache_size_enabled": self.check_gl_shader_cache_size.get_active(),
            "gl_shader_cache_size": self.cache_size_input.get_text().strip(),
            "gl_skip_cleanup": self.check_gl_skip_cleanup.get_active(),
            "gl_threaded": self.check_gl_threaded.get_active(),
            "gl_vsync_off": self.check_gl_vsync_off.get_active(),
            "gl_max_frames": self.check_gl_max_frames.get_active(),
        }

    def apply_profile(self, data):
        self.profile_name_input.set_text(data.get("profile_name", ""))

        self.check_prime.set_active(data.get("nvidia_prime", False))
        self.check_glx_vendor.set_active(data.get("glx_vendor", False))
        self.check_nv_optimus.set_active(data.get("nv_optimus", False))

        self.check_mangohud.set_active(data.get("mangohud", False))
        self.check_mangohud_visible.set_active(data.get("mangohud_visible", True))
        self.check_vram.set_active(data.get("vram", False))
        self.check_ram.set_active(data.get("ram", False))
        self.check_cpu_temp.set_active(data.get("cpu_temp", False))
        self.check_gpu_temp.set_active(data.get("gpu_temp", False))
        self.check_frametime.set_active(data.get("frametime", False))
        self.check_frame_timing.set_active(data.get("frame_timing", False))
        self.check_fps_limit.set_active(data.get("fps_limit_enabled", False))
        self.fps_input.set_text(data.get("fps_limit", "60"))
        self.check_fps_method_early.set_active(data.get("fps_method_early", False))
        self.alpha_input.set_text(data.get("background_alpha", "0.5"))

        position = data.get("position", "top-right")
        for i, value in enumerate(["top-right", "top-left", "bottom-right", "bottom-left"]):
            if value == position:
                self.position_combo.set_active(i)
                break

        self.check_gamemode.set_active(data.get("gamemode", False))

        self.check_dxvk_async.set_active(data.get("dxvk_async", False))
        self.check_dxvk_state_cache.set_active(data.get("dxvk_state_cache", False))

        self.check_vkd3d_shader_cache.set_active(data.get("vkd3d_shader_cache", False))
        self.check_proton_ntsync.set_active(data.get("proton_ntsync", False))
        self.check_vkd3d_heap.set_active(data.get("vkd3d_heap", False))
        self.check_proton_no_32bit.set_active(data.get("proton_no_32bit", False))
        self.check_proton_seccomp.set_active(data.get("proton_seccomp", False))
        self.check_vkd3d_debug_none.set_active(data.get("vkd3d_debug_none", False))

        self.check_vkd3d_no_upload_hvv.set_active(data.get("vkd3d_no_upload_hvv", False))
        self.check_vkd3d_upload_hvv.set_active(data.get("vkd3d_upload_hvv", False))
        self.check_vkd3d_force_static_cbv.set_active(data.get("vkd3d_force_static_cbv", False))
        self.check_vkd3d_force_host_cached.set_active(data.get("vkd3d_force_host_cached", False))
        self.check_vkd3d_single_queue.set_active(data.get("vkd3d_single_queue", False))

        self.check_gl_shader_cache.set_active(data.get("gl_shader_cache", False))
        self.check_gl_shader_cache_size.set_active(data.get("gl_shader_cache_size_enabled", False))
        self.cache_size_input.set_text(data.get("gl_shader_cache_size", "1000000000"))
        self.check_gl_skip_cleanup.set_active(data.get("gl_skip_cleanup", False))
        self.check_gl_threaded.set_active(data.get("gl_threaded", False))
        self.check_gl_vsync_off.set_active(data.get("gl_vsync_off", False))
        self.check_gl_max_frames.set_active(data.get("gl_max_frames", False))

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