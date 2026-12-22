"""Aba Máquina: painéis AMD, NVIDIA, sistema (energia) e kernel.

Mixin: usa self.status_label e demais atributos da janela principal. Os painéis de GPU ficam em
amd_panel.py e nvidia_panel.py; aqui sobra o perfil de energia do sistema e o estado em disco.
"""
import json
import shlex
import subprocess
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from .amd_panel import AmdPanel
from .kernel_panel import KernelPanel
from .nvidia_panel import NvidiaPanel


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

        info = Gtk.Label()
        info.set_xalign(0)
        info.set_line_wrap(True)
        info.set_text(
            "Use estes botões antes de abrir o jogo e depois restaure ao padrão/anterior. "
            "O perfil do sistema usa powerprofilesctl."
        )
        system_box.pack_start(info, False, False, 0)

        grid = Gtk.Grid()
        grid.set_column_spacing(10)
        grid.set_row_spacing(8)

        self.default_power_profile_combo = Gtk.ComboBoxText()
        for profile in ["balanced", "power-saver", "performance"]:
            self.default_power_profile_combo.append_text(profile)
        self.default_power_profile_combo.set_active(0)
        self.default_power_profile_combo.set_tooltip_text(
            "Fallback usado ao restaurar o perfil do sistema se o perfil anterior não tiver sido salvo."
        )
        grid.attach(Gtk.Label(label="Fallback energia:"), 0, 0, 1, 1)
        grid.attach(self.default_power_profile_combo, 1, 0, 1, 1)
        system_box.pack_start(grid, False, False, 0)

        self.system_performance_command_label = Gtk.Label()
        self.system_performance_command_label.set_xalign(0)
        self.system_performance_command_label.set_selectable(True)

        self.system_restore_command_label = Gtk.Label()
        self.system_restore_command_label.set_xalign(0)
        self.system_restore_command_label.set_selectable(True)

        system_box.pack_start(self.system_performance_command_label, False, False, 0)
        system_box.pack_start(self.system_restore_command_label, False, False, 0)
        self.default_power_profile_combo.connect("changed", self.update_performance_command_preview)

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
        system_box.pack_start(system_buttons_box, False, False, 0)

        self.nvidia_panel = NvidiaPanel(self.status_label.set_text, self.set_machine_output, self.get_machine_output_text)
        self.nvidia_expander = self._expander("NVIDIA", self.nvidia_panel.widget, expanded=True)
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

        self.system_performance_command_label.set_text("powerprofilesctl set performance")
        self.system_restore_command_label.set_text(f"powerprofilesctl set <perfil anterior ou {fallback_profile}>")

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
