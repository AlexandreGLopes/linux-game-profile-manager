"""Aba Máquina (código da v1.8 movido sem mudança de comportamento; será reestruturado na fase 4).

Mixin: usa self.status_label e demais atributos da janela principal.
"""
import json
import re
import shlex
import subprocess
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk

from .amd_panel import AmdPanel
from .kernel_panel import KernelPanel


class MachineTabMixin:
    def build_machine_tab(self):
        machine_scroll = Gtk.ScrolledWindow()
        machine_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        machine_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        machine_box.set_border_width(12)
        machine_scroll.add(machine_box)

        performance_frame = self.build_performance_tab_section()
        machine_box.pack_start(performance_frame, False, False, 0)

        out_title = Gtk.Label(xalign=0)
        out_title.set_markup("<b>Saída dos comandos / status</b>")
        machine_box.pack_start(out_title, False, False, 0)
        self.machine_output = Gtk.TextView()
        self.machine_output.set_editable(False)
        self.machine_output.set_cursor_visible(False)
        self.machine_output.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.machine_output.set_size_request(-1, 180)
        out_scroll = Gtk.ScrolledWindow()
        out_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        out_scroll.add(self.machine_output)
        machine_box.pack_start(out_scroll, True, True, 0)

        self.update_performance_command_preview()
        return machine_scroll

    def build_performance_tab_section(self):
        performance_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        system_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        system_box.set_border_width(8)
        nvidia_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        nvidia_box.set_border_width(8)
        performance_box = system_box  # padrão: itens de sistema; os NVIDIA vão explicitamente para nvidia_box

        info = Gtk.Label()
        info.set_xalign(0)
        info.set_line_wrap(True)
        info.set_text(
            "Use estes botões antes de abrir o jogo e depois restaure ao padrão/anterior. "
            "O PowerMizer usa nvidia-settings e o perfil do sistema usa powerprofilesctl."
        )
        nvidia_box.pack_start(info, False, False, 0)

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

        nvidia_box.pack_start(self.nvidia_gpu_label, False, False, 0)
        grid.attach(Gtk.Label(label="Fallback energia:"), 0, 0, 1, 1)
        grid.attach(self.default_power_profile_combo, 1, 0, 1, 1)

        system_box.pack_start(grid, False, False, 0)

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

        nvidia_box.pack_start(self.nvidia_performance_command_label, False, False, 0)
        nvidia_box.pack_start(self.nvidia_restore_command_label, False, False, 0)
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
        nvidia_box.pack_start(nvidia_buttons_box, False, False, 0)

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
        nvidia_box.pack_start(display_title, False, False, 8)

        display_info = Gtk.Label()
        display_info.set_xalign(0)
        display_info.set_line_wrap(True)
        display_info.set_text(
            "Estes botões só funcionam quando a sessão está em PRIME NVIDIA completo "
            "e existe um alvo screen da NVIDIA. Em On-Demand, a Intel controla a tela, então o app bloqueia estes comandos."
        )
        nvidia_box.pack_start(display_info, False, False, 0)

        self.nvidia_screen_label = Gtk.Label(label="NVIDIA screen: ainda não verificado")
        self.nvidia_screen_label.set_xalign(0)
        self.nvidia_screen_label.set_selectable(True)
        self.nvidia_screen_label.set_line_wrap(True)
        nvidia_box.pack_start(self.nvidia_screen_label, False, False, 0)

        self.nvidia_vblank_command_label = Gtk.Label(label='nvidia-settings -a "[screen NVIDIA]/SyncToVBlank=0"')
        self.nvidia_vblank_command_label.set_xalign(0)
        self.nvidia_vblank_command_label.set_selectable(True)
        self.nvidia_flipping_command_label = Gtk.Label(label='nvidia-settings -a "[screen NVIDIA]/AllowFlipping=1"')
        self.nvidia_flipping_command_label.set_xalign(0)
        self.nvidia_flipping_command_label.set_selectable(True)
        nvidia_box.pack_start(self.nvidia_vblank_command_label, False, False, 0)
        nvidia_box.pack_start(self.nvidia_flipping_command_label, False, False, 0)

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
        nvidia_box.pack_start(nvidia_display_buttons_box, False, False, 0)

        self.nvidia_expander = self._expander("NVIDIA", nvidia_box)
        self.system_expander = self._expander("Sistema (energia)", system_box, expanded=True)
        self.amd_panel = AmdPanel(self.status_label.set_text, self.set_machine_output)
        self.amd_expander = self._expander("AMD", self.amd_panel.widget, expanded=True)
        self.kernel_panel = KernelPanel(
            self.status_label.set_text, self.set_machine_output,
            lambda: self.monitors.monitors if hasattr(self, "monitors") else [])
        self.kernel_expander = self._expander("Kernel / sistema para jogos", self.kernel_panel.widget, expanded=True)
        for e in (self.amd_expander, self.nvidia_expander, self.system_expander, self.kernel_expander):
            performance_frame.pack_start(e, False, False, 0)
        return performance_frame

    def _expander(self, title, child, expanded=False):
        exp = Gtk.Expander()
        lbl = Gtk.Label()
        lbl.set_markup(f'<span weight="bold" size="large">{title}</span>')
        exp.set_label_widget(lbl)
        exp.add(child)
        exp.set_expanded(expanded)
        return exp

    def update_machine_vendor(self, vendor):
        """Mostra o painel do fabricante ativo (AMD ou NVIDIA/híbrido)."""
        from ..hardware import active_vendors
        act = active_vendors(vendor)
        for exp, key in ((self.amd_expander, "amd"), (self.nvidia_expander, "nvidia")):
            exp.set_visible(key in act)
            exp.set_no_show_all(key not in act)
            if key in act:
                exp.show_all()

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

    def set_machine_output(self, text):
        if not hasattr(self, "machine_output"):
            return

        buffer = self.machine_output.get_buffer()
        buffer.set_text(text)
