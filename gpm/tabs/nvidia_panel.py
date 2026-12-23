"""Painel NVIDIA da aba Máquina: estado ao vivo (nvidia-smi), ações via helper root e, em X11, nvidia-settings.

Regras: só consulta a GPU com o painel visível e a dGPU não suspensa (consultar acordaria a placa);
nvidia-settings só roda em sessão X11 (usa a extensão NV-CONTROL, que não existe em Wayland).
"""
import re
import shlex
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from .. import hardware, state, tweaks
from ..gpu import helper, nvidia
from ..ui.widgets import hbox, info_label, vbox

X11_ONLY_MSG = "Só funciona em sessão X11 (nvidia-settings usa a extensão NV-CONTROL)."
GAME_MIN_TOOLTIP = ("Escolha um valor perto do clock que a GPU atinge em jogo (veja a linha da GPU no Diagnóstico). "
                    "O driver não informa o clock base desta placa.")


class NvidiaPanel:
    def __init__(self, set_status, set_output, get_output=lambda: ""):
        self.set_status = set_status
        self.set_output = set_output
        self.get_output = get_output
        self.widget = vbox(8)
        self.widget.set_border_width(8)
        self.session_type = hardware.session_info()["session_type"]
        self.x11 = self.session_type != "wayland"
        self.gpus = hardware.detect_gpus()
        self.pci_bus = nvidia.find_pci_bus()
        self.stats = None
        self._reading = False
        self._busy = False
        self._clocks_loaded = False
        self._supported = []
        self._last_cap = object()    # último power_cap visto (para detectar mudança externa)
        self._synced = False
        self._timer = None

        if nvidia.uses_nouveau(self.gpus):
            self.widget.pack_start(info_label(nvidia.NOUVEAU_MSG), False, False, 0)
            return
        if not nvidia.available():
            has = any(g["vendor"] == "nvidia" for g in self.gpus)
            self.widget.pack_start(info_label(
                "Driver proprietário NVIDIA ou nvidia-smi não encontrado. Instale com `sudo ubuntu-drivers install`."
                if has else "Nenhuma GPU NVIDIA detectada."), False, False, 0)
            return
        self._build_state()
        self._build_actions()
        self._build_x11()
        self.update_state_label()
        self._timer = GLib.timeout_add(1000, self._tick)

    # ------------------------------------------------------------ estado
    def _build_state(self):
        self.live = Gtk.Label(xalign=0)
        self.live.set_selectable(True)
        self.live.set_line_wrap(True)
        self.widget.pack_start(self.live, False, False, 0)
        self.read_btn = Gtk.Button(label="Ler agora")
        self.read_btn.set_tooltip_text("Consulta a GPU uma vez (acorda a dGPU se ela estiver em repouso).")
        self.read_btn.connect("clicked", lambda *_: self.read_async(force=True))
        row = hbox(8)
        row.pack_start(self.read_btn, False, False, 0)
        self.widget.pack_start(row, False, False, 0)
        # dados que não mudam durante a execução
        self.static = {"modeset": nvidia.modeset(), "session": self.session_type or "?", "prime": self._prime_mode()}

    @staticmethod
    def _prime_mode():
        try:
            res = subprocess.run(["prime-select", "query"], capture_output=True, text=True, timeout=5)
            return res.stdout.strip() if res.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None

    def suspended(self):
        return bool(nvidia.runtime_suspended(self.pci_bus))

    def update_state_label(self):
        static = dict(self.static, control=nvidia.runtime_control(self.pci_bus))
        susp = self.suspended()
        if susp:
            lines = nvidia.format_stats({"suspended": True}, static)
        elif self.stats:
            lines = nvidia.format_stats(self.stats, static)
        else:
            lines = ["Estado da GPU: aguardando a primeira leitura (feita quando este painel fica visível)."]
            lines.append(nvidia.format_static(static))
        self.live.set_text("\n".join(lines))
        self.read_btn.set_no_show_all(not susp)
        self.read_btn.set_visible(susp)

    def _tick(self):
        if not self.widget.get_mapped():   # painel (aba/seção) fora da tela: não consulta
            return True
        if self.suspended():
            self.update_state_label()
            return True
        self.read_async()
        return True

    def read_async(self, force=False):
        if self._reading or (self.suspended() and not force):
            return
        self._reading = True

        def work():
            st = nvidia.read_stats(0, pci_bus=self.pci_bus, check_suspended=not force)
            GLib.idle_add(self._on_stats, st)
        threading.Thread(target=work, daemon=True).start()

    def _on_stats(self, st):
        self._reading = False
        if "error" in st or st.get("suspended"):
            self.stats = None
            self.live.set_text("\n".join(nvidia.format_stats(st, self.static)))
            return False
        self.stats = st
        self.update_state_label()
        self._sync_controls(force=not self._synced)
        self._load_clocks_once()
        return False

    # ------------------------------------------------------------ ações (helper root)
    def _build_actions(self):
        grid = Gtk.Grid(column_spacing=10, row_spacing=6)
        self.min_combo = Gtk.ComboBoxText()
        self.min_combo.connect("changed", self._on_min_changed)
        self.min_label = Gtk.Label(label="Clock mínimo no modo jogo (MHz):", xalign=0)
        grid.attach(self.min_label, 0, 0, 1, 1)
        grid.attach(self.min_combo, 1, 0, 1, 1)
        self.power_spin = Gtk.SpinButton.new_with_range(10, 1000, 1)
        self.power_spin.set_sensitive(False)
        grid.attach(Gtk.Label(label="Limite de potência (W):", xalign=0), 0, 1, 1, 1)
        grid.attach(self.power_spin, 1, 1, 1, 1)
        self.widget.pack_start(grid, False, False, 0)

        row = hbox(8)
        self.game_btn = Gtk.Button(label="NVIDIA modo jogo")
        self.game_btn.connect("clicked", self.on_game_mode)
        self.restore_btn = Gtk.Button(label="Restaurar NVIDIA")
        self.restore_btn.set_tooltip_text("nvidia-smi -rgc e, se o app mudou o limite de potência, volta ao valor anterior.")
        self.restore_btn.connect("clicked", self.on_restore)
        self.power_btn = Gtk.Button(label="Aplicar limite")
        self.power_btn.connect("clicked", self.on_power_limit)
        for b in (self.game_btn, self.restore_btn, self.power_btn):
            row.pack_start(b, False, False, 0)
        self.widget.pack_start(row, False, False, 0)
        self._update_actions()

    def _chosen_min(self):
        v = self.min_combo.get_active_id()
        return int(v) if v else None

    def _lock_range(self):
        s = self.stats or {}
        return nvidia.game_lock_range(s.get("sclk_max"), s.get("base_clock"), self._chosen_min())

    def _update_actions(self):
        ok_helper = helper.helper_available()
        base = bool((self.stats or {}).get("base_clock"))
        self.min_combo.set_visible(not base)
        self.min_label.set_visible(not base)
        self.min_combo.set_no_show_all(base)
        self.min_label.set_no_show_all(base)
        rng = self._lock_range()
        sens = not self._busy and ok_helper
        self.game_btn.set_sensitive(sens and rng is not None)
        self.restore_btn.set_sensitive(sens)
        self.power_btn.set_sensitive(sens and self.power_spin.get_sensitive())
        if not ok_helper:
            for b in (self.game_btn, self.restore_btn, self.power_btn):
                b.set_tooltip_text("Rode o install.sh (helper root não instalado).")
        elif rng is None:
            self.game_btn.set_tooltip_text(GAME_MIN_TOOLTIP if self.stats else "Aguardando a primeira leitura da GPU.")
        else:
            self.game_btn.set_tooltip_text(f"nvidia-smi -lgc {rng[0]},{rng[1]}: a GPU não cai abaixo de {rng[0]} MHz.")
        lim = (self.stats or {}).get("power_limits") or {}
        if lim.get("min") is not None and lim.get("max") is not None:
            self.power_btn.set_tooltip_text(f"Intervalo da placa: {lim['min']:.0f}–{lim['max']:.0f} W. "
                                            "Em notebook o driver costuma recusar (not supported).")

    def _sync_controls(self, force=False):
        """Mostra na UI o valor atual da placa (e não o último escolhido).

        Roda na primeira leitura, depois de cada ação e quando o valor muda por fora; a cada leitura
        periódica sem mudança não mexe, para não desfazer uma escolha ainda não aplicada.
        """
        s = self.stats or {}
        lim = s.get("power_limits") or {}
        cap = s.get("power_cap")
        if lim.get("min") is not None and lim.get("max") is not None:
            self.power_spin.set_range(lim["min"], lim["max"])
            self.power_spin.set_sensitive(True)
        if cap is not None and (force or cap != self._last_cap):
            self.power_spin.set_value(cap)
        self._last_cap = cap
        self._synced = True
        self._update_actions()

    def _load_clocks_once(self):
        """Preenche o combo de clock mínimo (uma consulta, só com a GPU ativa e sem clock base conhecido)."""
        if self._clocks_loaded or (self.stats or {}).get("base_clock"):
            return
        self._clocks_loaded = True

        def work():
            clocks = nvidia.read_supported_clocks(0)
            GLib.idle_add(self._fill_clocks, clocks)
        threading.Thread(target=work, daemon=True).start()

    def _fill_clocks(self, clocks):
        self._supported = clocks
        self.min_combo.remove_all()
        for c in clocks:
            self.min_combo.append(str(c), str(c))
        self._select_current_min()
        self._update_actions()
        return False

    def _select_current_min(self):
        """Valor atual: o mínimo que o app travou na placa; sem trava, a escolha salva."""
        st = state.load()
        locked = (tweaks.nvidia_previous_current(st) or {}).get("locked")
        want = locked[0] if locked else st.get("nvidia_game_min_clock")
        if want is not None and str(want) in [str(c) for c in self._supported]:
            self.min_combo.set_active_id(str(want))
        else:
            self.min_combo.set_active(-1)

    def _on_min_changed(self, *_):
        chosen = self._chosen_min()
        st = state.load()
        if chosen is not None and not (tweaks.nvidia_previous_current(st) or {}).get("locked") \
                and st.get("nvidia_game_min_clock") != chosen:
            st["nvidia_game_min_clock"] = chosen
            state.save(st)
        self._update_actions()

    def _set_busy(self, busy):
        self._busy = busy
        self._update_actions()

    def _run_steps(self, steps, ok_msg, after=None):
        """steps = [(nome_para_log, função_do_helper)], executados em ordem numa thread; para no primeiro erro."""
        self._set_busy(True)

        def work():
            log, ok = [], True
            for label, fn in steps:
                ok, msg = fn()
                log.append(f"$ gpm-helper {label}" + ("" if ok else f"\nErro: {msg}"))
                if not ok:
                    break
            GLib.idle_add(self._done, ok, log, ok_msg, after)
        threading.Thread(target=work, daemon=True).start()

    def _done(self, ok, log, ok_msg, after):
        self._set_busy(False)
        if ok:
            if after:
                after()
            self.set_status(ok_msg)
            self.set_output("\n".join(log) + f"\n{ok_msg}")
        else:
            self.set_status("NVIDIA: " + log[-1].split("Erro: ", 1)[-1])
            self.set_output("\n".join(log))
        self._synced = False          # depois de cada ação a UI volta a mostrar o valor da placa
        self._select_current_min()
        self.read_async(force=False)
        return False

    @staticmethod
    def _remember(**kw):
        """Grava em nvidia_previous o valor ORIGINAL (não sobrescreve em cliques repetidos)."""
        st = state.load()
        prev = tweaks.nvidia_previous_current(st) or {}
        prev["boot_id"] = tweaks.read_boot_id()
        for k, v in kw.items():
            if k == "locked" or k not in prev:
                prev[k] = v
        st["nvidia_previous"] = prev
        state.save(st)

    def on_game_mode(self, *_):
        rng = self._lock_range()
        if rng is None:
            return
        self._run_steps([(f"nvidia-lock-clocks 0 {rng[0]} {rng[1]}", lambda: nvidia.lock_clocks(rng[0], rng[1]))],
                        f"NVIDIA modo jogo: clock gráfico travado em {rng[0]}–{rng[1]} MHz",
                        after=lambda: self._remember(locked=list(rng)))

    def on_power_limit(self, *_):
        watts = int(self.power_spin.get_value())
        # guarda o limite PEDIDO (ou o padrão da placa), nunca o em vigor, que cai sozinho com calor/bateria
        prev = nvidia.requested_power_limit(self.stats or {})
        self._run_steps([(f"nvidia-power-limit 0 {watts}", lambda: nvidia.set_power_limit(watts))],
                        f"Limite de potência NVIDIA definido: {watts} W",
                        after=(lambda: self._remember(power_limit=float(prev))) if prev is not None else None)

    def on_restore(self, *_):
        prev = tweaks.nvidia_previous_current(state.load()) or {}
        watts = int(round(prev["power_limit"])) if prev.get("power_limit") is not None else None

        def clear():
            st = state.load()
            st.pop("nvidia_previous", None)
            state.save(st)
        label = "nvidia-restore 0" + (f" {watts}" if watts is not None else "")
        self._run_steps([(label, lambda: nvidia.restore(0, watts))],
                        "NVIDIA restaurada (clocks liberados" + (f", limite {watts} W)" if watts is not None else ")"),
                        after=clear)

    # ------------------------------------------------------------ X11 / nvidia-settings (v1.8)
    def _build_x11(self):
        box = vbox(8)
        box.set_border_width(8)
        if not self.x11:
            box.pack_start(info_label(X11_ONLY_MSG), False, False, 0)
        box.pack_start(info_label(
            "Use estes botões antes de abrir o jogo e depois restaure ao padrão/anterior. "
            "O PowerMizer usa nvidia-settings."), False, False, 0)
        self.gpu_label = Gtk.Label(label="GPU NVIDIA: detectar automaticamente", xalign=0)
        self.gpu_label.set_selectable(True)
        self.gpu_label.set_line_wrap(True)
        box.pack_start(self.gpu_label, False, False, 0)
        self.perf_cmd = Gtk.Label(label='nvidia-settings -a "[GPU NVIDIA detectada]/GpuPowerMizerMode=1"', xalign=0)
        self.restore_cmd = Gtk.Label(label='nvidia-settings -a "[GPU NVIDIA detectada]/GpuPowerMizerMode=<valor anterior>"', xalign=0)
        for lb in (self.perf_cmd, self.restore_cmd):
            lb.set_selectable(True)
            box.pack_start(lb, False, False, 0)

        self.x11_buttons = []

        def button(label, icon, tip, cb, row):
            b = Gtk.Button(label=label)
            b.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            b.set_always_show_image(True)
            b.set_tooltip_text(tip)
            b.connect("clicked", cb)
            row.pack_start(b, False, False, 0)
            self.x11_buttons.append(b)

        row = hbox(8)
        button("NVIDIA máxima performance", "go-up-symbolic", "Salva o modo atual e aplica GpuPowerMizerMode=1.",
               self.set_powermizer_performance, row)
        button("Restaurar PowerMizer", "edit-undo-symbolic",
               "Restaura o modo PowerMizer salvo antes da alteração. Se não existir, usa Adaptive/0.",
               self.restore_powermizer, row)
        box.pack_start(row, False, False, 0)

        title = Gtk.Label(xalign=0)
        title.set_markup("<b>NVIDIA Display / VSync / PRIME</b>")
        box.pack_start(title, False, False, 8)
        box.pack_start(info_label(
            "Estes botões só funcionam quando a sessão está em PRIME NVIDIA completo "
            "e existe um alvo screen da NVIDIA. Em On-Demand, a Intel controla a tela, então o app bloqueia estes comandos."),
            False, False, 0)
        self.screen_label = Gtk.Label(label="NVIDIA screen: ainda não verificado", xalign=0)
        self.screen_label.set_selectable(True)
        self.screen_label.set_line_wrap(True)
        box.pack_start(self.screen_label, False, False, 0)
        row = hbox(8)
        button("Verificar PRIME/screen", "view-refresh-symbolic",
               "Verifica se prime-select está em nvidia e se o nvidia-settings possui um alvo screen disponível.",
               self.check_prime_screen, row)
        button("Desativar VBlank NVIDIA", "media-playback-pause-symbolic",
               "Salva o valor atual de SyncToVBlank e aplica SyncToVBlank=0. Só funciona em PRIME NVIDIA completo com screen NVIDIA.",
               self.set_vblank_off, row)
        button("Restaurar VBlank NVIDIA", "edit-undo-symbolic", "Restaura o valor anterior salvo de SyncToVBlank.",
               self.restore_vblank, row)
        box.pack_start(row, False, False, 0)
        row = hbox(8)
        button("Ativar Allow Flipping", "go-up-symbolic",
               "Salva o valor atual de AllowFlipping e aplica AllowFlipping=1. "
               "Page flipping normalmente é melhor para latência/performance, mas depende da sessão.",
               self.set_allow_flipping_on, row)
        button("Restaurar Allow Flipping", "edit-undo-symbolic", "Restaura o valor anterior salvo de AllowFlipping.",
               self.restore_allow_flipping, row)
        box.pack_start(row, False, False, 0)

        if not self.x11:
            for b in self.x11_buttons:
                b.set_sensitive(False)
                b.set_tooltip_text(X11_ONLY_MSG)
        exp = Gtk.Expander()
        lbl = Gtk.Label()
        lbl.set_markup("<b>X11 / nvidia-settings</b>")
        exp.set_label_widget(lbl)
        exp.add(box)
        exp.set_expanded(False)
        self.widget.pack_start(exp, False, False, 0)

    def _require_x11(self):
        """Barreira única: nenhum nvidia-settings roda em Wayland."""
        if not self.x11:
            self.set_status(X11_ONLY_MSG)
            self.set_output(X11_ONLY_MSG)
            return False
        return True

    def run_command(self, args, success_message, error_label="Erro ao executar comando."):
        try:
            completed = subprocess.run(args, check=False, text=True, capture_output=True)
            output = ["$ " + " ".join(shlex.quote(p) for p in args)]
            if completed.stdout.strip():
                output.append(completed.stdout.strip())
            if completed.stderr.strip():
                output.append(completed.stderr.strip())
            if completed.returncode == 0:
                output.append(success_message)
                self.set_status(success_message)
            else:
                output.append(f"Erro ao executar comando. Código: {completed.returncode}")
                self.set_status(error_label)
            self.set_output("\n\n".join(output))
            return completed.returncode == 0, completed.stdout.strip(), completed.stderr.strip()
        except FileNotFoundError:
            message = f"Comando {args[0] if args else 'comando'} não encontrado. Verifique se ele está instalado."
        except Exception as exc:
            message = f"Erro inesperado: {exc}"
        self.set_output(message)
        self.set_status(message)
        return False, "", message

    def detect_gpu_target(self):
        try:
            completed = subprocess.run(["nvidia-settings", "-q", "gpus"], check=False, text=True, capture_output=True)
        except FileNotFoundError:
            return None, "Comando nvidia-settings não encontrado."
        except Exception as exc:
            return None, f"Erro ao executar nvidia-settings -q gpus: {exc}"
        text = "\n".join([completed.stdout or "", completed.stderr or ""])
        if completed.returncode != 0:
            return None, text.strip() or "nvidia-settings retornou erro ao detectar GPUs."
        # Exemplo: [0] HOST:1[gpu:0] (NVIDIA GeForce RTX 4050 Laptop GPU)
        for line in text.splitlines():
            match = re.search(r"\[\d+\]\s+(.+?\[gpu:\d+\])\s+\((.*?)\)", line)
            if not match:
                continue
            display_target, gpu_name = match.group(1).strip(), match.group(2).strip()
            gpu_target_match = re.search(r"(gpu:\d+)", display_target)
            gpu_target = gpu_target_match.group(1) if gpu_target_match else display_target
            if any(t in gpu_name.upper() for t in ["NVIDIA", "GEFORCE", "RTX", "GTX"]):
                self.gpu_label.set_text(f"GPU NVIDIA detectada: {display_target} ({gpu_name})")
                return gpu_target, gpu_name
        match = re.search(r"\[\d+\]\s+(.+?\[gpu:\d+\])\s+\((.*?)\)", text)
        if match:
            display_target, gpu_name = match.group(1).strip(), match.group(2).strip()
            gpu_target_match = re.search(r"(gpu:\d+)", display_target)
            self.gpu_label.set_text(f"GPU detectada: {display_target} ({gpu_name})")
            return (gpu_target_match.group(1) if gpu_target_match else display_target), gpu_name
        return None, text.strip() or "Nenhuma GPU encontrada pelo nvidia-settings."

    def query_powermizer_mode(self, gpu_target):
        try:
            completed = subprocess.run(["nvidia-settings", "-q", f"[{gpu_target}]/GpuPowerMizerMode"],
                                       check=False, text=True, capture_output=True)
        except Exception:
            return None
        text = "\n".join([completed.stdout or "", completed.stderr or ""])
        match = re.search(r"GPUPowerMizerMode.*?:\s*(\d+)\.", text, re.IGNORECASE) or re.search(r"Attribute.*?:\s*(\d+)\.", text)
        return match.group(1) if match else None

    def set_powermizer_performance(self, widget):
        if not self._require_x11():
            return
        gpu_target, gpu_name_or_error = self.detect_gpu_target()
        if not gpu_target:
            self.set_output(f"Não consegui detectar a GPU NVIDIA.\n\n{gpu_name_or_error}")
            self.set_status("Não consegui detectar a GPU NVIDIA.")
            return
        previous = self.query_powermizer_mode(gpu_target)
        st = state.load()
        # Salva o anterior apenas se o valor atual ainda não é 1 (cliques repetidos não sobrescrevem o original).
        if previous is not None and previous != "1":
            st["nvidia_powermizer_previous"] = previous
            st["nvidia_gpu_target"] = gpu_target
            st["nvidia_gpu_name"] = gpu_name_or_error
            state.save(st)
        elif "nvidia_powermizer_previous" not in st and previous is not None:
            st["nvidia_powermizer_previous"] = previous
            st["nvidia_gpu_target"] = gpu_target
            st["nvidia_gpu_name"] = gpu_name_or_error
            state.save(st)
        ok, _o, _e = self.run_command(["nvidia-settings", "-a", f"[{gpu_target}]/GpuPowerMizerMode=1"],
                                      "NVIDIA PowerMizer aplicado em Prefer Maximum Performance.",
                                      "Erro ao aplicar PowerMizer da NVIDIA.")
        if ok:
            saved_previous = st.get("nvidia_powermizer_previous", previous)
            extra = [f"GPU usada: {gpu_target}", f"GPU nome: {gpu_name_or_error}"]
            extra.append(f"Valor anterior salvo: GpuPowerMizerMode={saved_previous}" if saved_previous is not None
                         else "Não consegui ler o valor anterior do PowerMizer.")
            self.set_output(self.get_output() + "\n\n" + "\n".join(extra))

    def restore_powermizer(self, widget):
        if not self._require_x11():
            return
        st = state.load()
        previous = st.get("nvidia_powermizer_previous")
        gpu_target = st.get("nvidia_gpu_target")
        if not gpu_target:
            gpu_target, err = self.detect_gpu_target()
            if not gpu_target:
                self.set_output(f"Não consegui detectar a GPU NVIDIA para restaurar.\n\n{err}")
                self.set_status("Não consegui detectar a GPU NVIDIA.")
                return
        if previous is None:
            previous = "0"
        ok, _o, _e = self.run_command(["nvidia-settings", "-a", f"[{gpu_target}]/GpuPowerMizerMode={previous}"],
                                      f"NVIDIA PowerMizer restaurado para GpuPowerMizerMode={previous}.",
                                      "Erro ao restaurar PowerMizer da NVIDIA.")
        if ok:
            for k in ("nvidia_powermizer_previous", "nvidia_gpu_target", "nvidia_gpu_name"):
                st.pop(k, None)
            state.save(st)

    def query_prime_select_mode(self):
        try:
            completed = subprocess.run(["prime-select", "query"], check=False, text=True, capture_output=True)
        except FileNotFoundError:
            return None, "prime-select não encontrado."
        except Exception as exc:
            return None, f"Erro ao executar prime-select query: {exc}"
        text = "\n".join([completed.stdout or "", completed.stderr or ""]).strip()
        if completed.returncode != 0:
            return None, text or "prime-select retornou erro."
        return (completed.stdout or "").strip(), text

    def detect_screen_target(self):
        try:
            completed = subprocess.run(["nvidia-settings", "-q", "screens"], check=False, text=True, capture_output=True)
        except FileNotFoundError:
            return None, "Comando nvidia-settings não encontrado."
        except Exception as exc:
            return None, f"Erro ao executar nvidia-settings -q screens: {exc}"
        text = "\n".join([completed.stdout or "", completed.stderr or ""]).strip()
        match = re.search(r"([^\s]+\[screen:\d+\])", text)
        if match:
            return match.group(1).strip(), text
        return None, text or "Nenhum alvo screen NVIDIA foi encontrado."

    def ensure_prime_screen_available(self):
        prime_mode, prime_text = self.query_prime_select_mode()
        if prime_mode is not None and prime_mode.strip().lower() != "nvidia":
            self.screen_label.set_text("NVIDIA screen indisponível: prime-select não está em nvidia")
            self.set_output("Estes botões só devem ser usados em PRIME NVIDIA completo.\n\n"
                            f"Modo atual do prime-select: {prime_mode}\n\n"
                            "Use sudo prime-select nvidia e reinicie a sessão/notebook para habilitar estes comandos.")
            self.set_status("Indisponível: sessão não está em PRIME NVIDIA.")
            return None
        screen_target, screen_text = self.detect_screen_target()
        if not screen_target:
            self.screen_label.set_text("NVIDIA screen: não encontrado")
            self.set_output("Não encontrei um alvo screen da NVIDIA no nvidia-settings.\n\n"
                            f"prime-select: {prime_mode or prime_text}\n\n"
                            f"Saída de nvidia-settings -q screens:\n{screen_text}\n\n"
                            "Isso é esperado em modo On-Demand, porque a Intel/Mesa controla a tela.")
            self.set_status("NVIDIA screen não encontrado.")
            return None
        self.screen_label.set_text(f"NVIDIA screen detectada: {screen_target}")
        return screen_target

    def check_prime_screen(self, widget):
        if not self._require_x11():
            return
        prime_mode, prime_text = self.query_prime_select_mode()
        screen_target, screen_text = self.detect_screen_target()
        output = ["Verificação PRIME/NVIDIA screen", f"prime-select: {prime_mode or prime_text}",
                  f"screen NVIDIA: {screen_target or 'não encontrado'}"]
        if screen_text:
            output.append("\nSaída de nvidia-settings -q screens:\n" + screen_text)
        if prime_mode and prime_mode.strip().lower() == "nvidia" and screen_target:
            self.set_status("PRIME NVIDIA com screen disponível.")
            self.screen_label.set_text(f"NVIDIA screen detectada: {screen_target}")
        else:
            self.set_status("NVIDIA Display/VSync indisponível nesta sessão.")
            self.screen_label.set_text("NVIDIA screen indisponível nesta sessão")
        self.set_output("\n".join(output))

    def query_screen_attribute(self, screen_target, attribute_name):
        try:
            completed = subprocess.run(["nvidia-settings", "-q", f"[{screen_target}]/{attribute_name}"],
                                       check=False, text=True, capture_output=True)
        except Exception:
            return None
        text = "\n".join([completed.stdout or "", completed.stderr or ""])
        match = re.search(rf"{re.escape(attribute_name)}.*?:\s*(\d+)\.", text, re.IGNORECASE) or re.search(r"Attribute.*?:\s*(\d+)\.", text)
        return match.group(1) if match else None

    def set_screen_attribute_with_restore(self, attribute_name, value, state_key, success_message, error_message):
        if not self._require_x11():
            return
        screen_target = self.ensure_prime_screen_available()
        if not screen_target:
            return
        previous = self.query_screen_attribute(screen_target, attribute_name)
        st = state.load()
        if previous is not None and (previous != str(value) or state_key not in st):
            st[state_key] = previous
            st[f"{state_key}_screen_target"] = screen_target
            state.save(st)
        ok, _o, _e = self.run_command(["nvidia-settings", "-a", f"[{screen_target}]/{attribute_name}={value}"],
                                      success_message, error_message)
        if ok:
            saved_previous = st.get(state_key, previous)
            extra = [f"Screen usado: {screen_target}",
                     f"Valor anterior salvo: {attribute_name}={saved_previous}" if saved_previous is not None
                     else f"Não consegui ler o valor anterior de {attribute_name}."]
            self.set_output(self.get_output() + "\n\n" + "\n".join(extra))

    def restore_screen_attribute(self, attribute_name, state_key, fallback_value, success_prefix, error_message):
        if not self._require_x11():
            return
        st = state.load()
        previous = st.get(state_key, str(fallback_value))
        screen_target = st.get(f"{state_key}_screen_target")
        if not screen_target:
            screen_target = self.ensure_prime_screen_available()
            if not screen_target:
                return
        ok, _o, _e = self.run_command(["nvidia-settings", "-a", f"[{screen_target}]/{attribute_name}={previous}"],
                                      f"{success_prefix} restaurado para {attribute_name}={previous}.", error_message)
        if ok:
            st.pop(state_key, None)
            st.pop(f"{state_key}_screen_target", None)
            state.save(st)

    def set_vblank_off(self, widget):
        self.set_screen_attribute_with_restore("SyncToVBlank", 0, "nvidia_sync_to_vblank_previous",
                                               "VBlank NVIDIA desativado com SyncToVBlank=0.", "Erro ao desativar VBlank NVIDIA.")

    def restore_vblank(self, widget):
        self.restore_screen_attribute("SyncToVBlank", "nvidia_sync_to_vblank_previous", 1, "VBlank NVIDIA",
                                      "Erro ao restaurar VBlank NVIDIA.")

    def set_allow_flipping_on(self, widget):
        self.set_screen_attribute_with_restore("AllowFlipping", 1, "nvidia_allow_flipping_previous",
                                               "Allow Flipping ativado com AllowFlipping=1.", "Erro ao ativar Allow Flipping.")

    def restore_allow_flipping(self, widget):
        self.restore_screen_attribute("AllowFlipping", "nvidia_allow_flipping_previous", 1, "Allow Flipping",
                                      "Erro ao restaurar Allow Flipping.")
