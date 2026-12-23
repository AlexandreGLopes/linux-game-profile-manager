"""Monta a aba Máquina fora da tela (Gtk.OffscreenWindow, HOME temporário) e confere que abre sem exceção.

Pulado sem display. A GPU NVIDIA é simulada com as fixtures reais do notebook; nada chama o nvidia-smi.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

HAS_DISPLAY = Gtk.init_check()[0]

from gpm import hardware  # noqa: E402
from gpm.gpu import nvidia  # noqa: E402

FX = ROOT / "tests" / "fixtures" / "nvidia"
GPUS_NV = [{"card": "card1", "vendor": "nvidia", "pci_id": "0x10de", "driver": "nvidia", "pci_bus": "0000:01:00.0"},
           {"card": "card2", "vendor": "intel", "pci_id": "0x8086", "driver": "i915", "pci_bus": "0000:00:02.0"}]


def labels_of(widget):
    texts = []

    def walk(w):
        if isinstance(w, Gtk.Label):
            texts.append(w.get_text() or w.get_label())
        if isinstance(w, Gtk.Container):
            w.foreach(walk)
    walk(widget)
    return " | ".join(texts)


def tools_labels(app):
    texts = []

    def walk(w):
        if isinstance(w, Gtk.Label):
            texts.append(w.get_text() or w.get_label())
        if isinstance(w, Gtk.Container):
            w.foreach(walk)
    walk(app.tools.list_box)
    return " | ".join(texts)


def pump(seconds, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        if until and until():
            return True
        time.sleep(0.01)
    return until() if until else None


def fixture_stats():
    d = FX / "notebook4050-ondemand-wayland" / "jogo"
    fields = (d / "fields_used.txt").read_text().splitlines()[0].removeprefix("campos: ").split(",")
    line = next(ln for ln in (d / "smi_loop.csv").read_text().splitlines() if ln[:1].isdigit())
    v = nvidia.parse_query(line, fields)
    v["enforced.power.limit"] = 60.0
    return nvidia.stats_from_values(v)


def supported():
    pairs = nvidia.parse_supported_clocks((FX / "notebook4050-extra" / "jogo" / "supported_clocks.csv").read_text())
    return nvidia.graphics_clocks_at_max_memory(pairs)


def fake_settings_run(args, **kw):
    """Responde ao nvidia-settings/prime-select com a saída real coletada em X11."""
    d = FX / "notebook4050-nvidia-x11" / "jogo"
    key = " ".join(args)
    if args[0] == "prime-select":
        text = (d / "prime.txt").read_text()
    elif "-q gpus" in key:
        text = (d / "nvsettings_gpus.txt").read_text()
    elif "-q screens" in key:
        text = (d / "nvsettings_screens.txt").read_text()
    elif "GpuPowerMizerMode" in key and " -q " in f" {key} ":
        text = (d / "nvsettings_powermizer.txt").read_text()
    else:
        text = ""
    return subprocess.CompletedProcess(args, 0, text, "")


class Env:
    keep = []

    """HOME temporário + display; devolve o App com a janela desmontada para um OffscreenWindow."""

    def __init__(self, tc):
        self.tc = tc
        self.stack = contextlib.ExitStack()
        tc.addCleanup(self.stack.close)
        home = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.home = Path(home)
        self.stack.enter_context(mock.patch.dict(os.environ, {"HOME": home}))

    def build(self):
        from gpm.main import App
        for _app, old in Env.keep:
            old.hide()   # apps de testes anteriores ficam inertes (painéis fora da tela não consultam nada)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            app = App()
            box = app.get_child()
            box.remove(app.notebook)
            win = Gtk.OffscreenWindow()
            win.set_default_size(840, 760)
            win.add(app.notebook)
            win.show_all()
            app.notebook.set_current_page(1)   # aba Máquina
            Env.keep.append((app, win))   # não destruir: idles pendentes do app (monitores) rodariam em widgets mortos
        self.app, self.win, self.err = app, win, err
        return app


@unittest.skipUnless(HAS_DISPLAY, "sem display")
class MachineTab(unittest.TestCase):
    def pump_clean(self, env, seconds=1.5, until=None):
        with contextlib.redirect_stderr(env.err):
            r = pump(seconds, until)
        return r

    def assert_no_traceback(self, env):
        self.assertNotIn("Traceback", env.err.getvalue(), env.err.getvalue())

    def test_vendor_amd_real_machine(self):
        if not hardware.detect_gpus() or hardware.detect_gpus()[0]["vendor"] != "amd":
            self.skipTest("máquina sem GPU AMD")
        env = Env(self)
        app = env.build()
        app.update_machine_vendor("amd")
        self.pump_clean(env)
        self.assertTrue(app.amd_expander.get_visible())
        self.assertFalse(app.nvidia_expander.get_visible())
        # combos mostram o valor atual da placa
        s = app.amd_panel.stats
        self.assertEqual(app.amd_panel.level_combo.get_active_id(), s["level"])
        self.assertEqual(app.amd_panel.profile_combo.get_active_id(), s["profile"])
        tools = tools_labels(app)   # aba Ferramentas: só AMD e gerais
        self.assertIn("radeontop", tools)
        self.assertIn("nvtop", tools)
        self.assertNotIn("nvidia-settings", tools)
        self.assertNotIn("nvidia-prime", tools)
        self.assert_no_traceback(env)

    def test_amd_combos_follow_card_not_last_choice(self):
        if not hardware.detect_gpus() or hardware.detect_gpus()[0]["vendor"] != "amd":
            self.skipTest("máquina sem GPU AMD")
        env = Env(self)
        app = env.build()
        p = app.amd_panel
        fake = dict(p.stats, level="high", profile="3D_FULL_SCREEN")
        fake["profiles"] = p.stats["profiles"]
        with mock.patch("gpm.gpu.amd.read_stats", return_value=fake):
            p.refresh()
            self.assertEqual(p.level_combo.get_active_id(), "high")
            self.assertEqual(p.profile_combo.get_active_id(), "3D_FULL_SCREEN")
            # escolha ainda não aplicada sobrevive à leitura periódica sem mudança na placa
            p.level_combo.set_active_id("auto")
            p.refresh()
            self.assertEqual(p.level_combo.get_active_id(), "auto")
            # mudança externa na placa é refletida
            fake["level"] = "profile_peak"
            p.refresh()
            self.assertEqual(p.level_combo.get_active_id(), "profile_peak")
            # depois de uma ação, volta ao valor real da placa
            p.level_combo.set_active_id("auto")
            p._force_sync = True
            p.refresh()
            self.assertEqual(p.level_combo.get_active_id(), "profile_peak")

    def nvidia_env(self, session):
        env = Env(self)
        patches = [
            mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": session}),
            mock.patch.object(hardware, "detect_gpus", return_value=GPUS_NV),
            mock.patch.object(nvidia, "available", return_value=True),
            mock.patch.object(nvidia, "find_pci_bus", return_value="0000:01:00.0"),
            mock.patch.object(nvidia, "runtime_suspended", return_value=False),
            mock.patch.object(nvidia, "runtime_control", return_value="auto"),
            mock.patch.object(nvidia, "driver_version", return_value="580.196.07"),
            mock.patch.object(nvidia, "read_stats", side_effect=lambda *a, **k: fixture_stats()),
            mock.patch.object(nvidia, "read_supported_clocks", side_effect=lambda *a, **k: supported()),
            mock.patch("gpm.tabs.nvidia_panel.helper.helper_available", return_value=True),
        ]
        for p in patches:
            env.stack.enter_context(p)
        self.calls = []
        self.helper_calls = []

        def run(args, **kw):
            self.calls.append(list(args))
            return fake_settings_run(args, **kw)

        def helper(args):
            self.helper_calls.append(list(args))
            return True, ""
        env.stack.enter_context(mock.patch("gpm.tabs.nvidia_panel.subprocess.run", side_effect=run))
        env.stack.enter_context(mock.patch.object(nvidia, "run_helper", side_effect=helper))
        return env

    def test_nvidia_wayland(self):
        env = self.nvidia_env("wayland")
        app = env.build()
        app.update_machine_vendor("intel")
        panel = app.nvidia_panel
        self.pump_clean(env, until=lambda: panel.stats is not None and panel._supported)
        self.assertTrue(app.nvidia_expander.get_visible())
        self.assertFalse(app.amd_expander.get_visible())
        self.assertIn("RTX 4050", panel.live.get_text())
        self.assertIn("sessão: wayland", panel.live.get_text())
        # subseção nvidia-settings desabilitada, e nenhum botão dispara nvidia-settings
        self.assertTrue(panel.x11_buttons)
        for b in panel.x11_buttons:
            self.assertFalse(b.get_sensitive())
            self.assertIn("X11", b.get_tooltip_text())
            b.clicked()   # mesmo forçando o clique, a barreira impede
        self.assertEqual([c for c in self.calls if c[0] == "nvidia-settings"], [])
        # controles refletem a placa: limite de potência 60 W em 5-75 W
        self.assertEqual(panel.power_spin.get_value(), 60)
        self.assertEqual(panel.power_spin.get_range(), (5.0, 75.0))
        tools = tools_labels(app)   # híbrido: NVIDIA e gerais, sem AMD
        for needle in ("nvidia-settings", "nvidia-prime", "nvtop", "Driver proprietário NVIDIA"):
            self.assertIn(needle, tools)
        self.assertNotIn("radeontop", tools)
        self.assertNotIn("CoreCtrl", tools)
        kernel = labels_of(app.kernel_panel.rows_box)   # checklist de kernel com as linhas NVIDIA
        self.assertIn("Driver proprietário NVIDIA carregado (versão 580.196.07)", kernel)
        self.assertIn("nvidia-drm.modeset=1", kernel)
        self.assert_no_traceback(env)

    def test_nvidia_x11_and_helper_actions(self):
        env = self.nvidia_env("x11")
        app = env.build()
        app.update_machine_vendor("nvidia")
        panel = app.nvidia_panel
        self.pump_clean(env, until=lambda: panel.stats is not None and panel._supported)
        for b in panel.x11_buttons:
            self.assertTrue(b.get_sensitive())
        # PowerMizer como na v1.8 (saída real do nvidia-settings coletada em X11)
        panel.set_powermizer_performance(None)
        import gpm.state as st
        saved = st.load()
        self.assertEqual(saved["nvidia_powermizer_previous"], "0")
        self.assertEqual(saved["nvidia_gpu_target"], "gpu:0")
        self.assertTrue(any(c[:2] == ["nvidia-settings", "-a"] and c[2].endswith("GpuPowerMizerMode=1") for c in self.calls))
        panel.restore_powermizer(None)
        self.assertNotIn("nvidia_powermizer_previous", st.load())
        # modo jogo: sem clock mínimo escolhido fica desabilitado (o driver não informa o clock base)
        self.assertEqual(panel.min_combo.get_active_id(), None)
        self.assertFalse(panel.game_btn.get_sensitive())
        self.assertIn("não informa o clock base", panel.game_btn.get_tooltip_text())
        panel.min_combo.set_active_id("2100")
        self.assertTrue(panel.game_btn.get_sensitive())
        self.assertEqual(st.load()["nvidia_game_min_clock"], 2100)
        panel.game_btn.clicked()
        self.pump_clean(env, 1.0, until=lambda: self.helper_calls)
        self.assertEqual(self.helper_calls, [["nvidia-lock-clocks", "0", "2100", "3105"]])
        self.pump_clean(env, 0.5)
        self.assertEqual(st.load()["nvidia_previous"]["locked"], [2100, 3105])
        self.assertEqual(panel.min_combo.get_active_id(), "2100")   # mostra o que está travado na placa
        # restaurar
        panel.restore_btn.clicked()
        self.pump_clean(env, 1.0, until=lambda: len(self.helper_calls) == 2)
        self.assertEqual(self.helper_calls[1], ["nvidia-restore", "0"])   # sem limite salvo: só libera os clocks
        self.pump_clean(env, 0.5)
        self.assertNotIn("nvidia_previous", st.load())
        # limite de potência: guarda o anterior e restaura junto com os clocks
        panel.power_spin.set_value(50)
        panel.power_btn.clicked()
        self.pump_clean(env, 1.0, until=lambda: len(self.helper_calls) == 3)
        self.assertEqual(self.helper_calls[2], ["nvidia-power-limit", "0", "50"])
        self.pump_clean(env, 0.5)
        self.assertEqual(st.load()["nvidia_previous"]["power_limit"], 60.0)
        self.assertEqual(panel.power_spin.get_value(), 60)   # depois da ação volta ao valor real da placa
        panel.restore_btn.clicked()
        self.pump_clean(env, 1.5, until=lambda: len(self.helper_calls) == 4)
        self.assertEqual(self.helper_calls[3:], [["nvidia-restore", "0", "60"]])   # um único pedido de senha
        self.assert_no_traceback(env)

    def test_restore_uses_requested_limit_not_enforced(self):
        env = self.nvidia_env("x11")
        app = env.build()
        app.update_machine_vendor("nvidia")
        panel = app.nvidia_panel
        low = dict(fixture_stats(), power_cap=35.0, power_requested=None)   # enforced caiu por calor/bateria
        with mock.patch.object(nvidia, "read_stats", side_effect=lambda *a, **k: dict(low)):
            self.pump_clean(env, until=lambda: panel.stats is not None)
            self.assertEqual(panel.power_spin.get_value(), 35)               # a UI mostra o valor em vigor
            panel.power_spin.set_value(50)
            panel.power_btn.clicked()
            self.pump_clean(env, 1.0, until=lambda: self.helper_calls)
            self.pump_clean(env, 0.5)
            import gpm.state as st
            self.assertEqual(st.load()["nvidia_previous"]["power_limit"], 60.0)   # o padrão, não os 35 W
            panel.restore_btn.clicked()
            self.pump_clean(env, 1.0, until=lambda: len(self.helper_calls) == 2)
        self.assertEqual(self.helper_calls[1], ["nvidia-restore", "0", "60"])
        self.assert_no_traceback(env)

    def test_panel_does_not_query_when_hidden_or_suspended(self):
        env = self.nvidia_env("wayland")
        app = env.build()
        app.update_machine_vendor("nvidia")
        panel = app.nvidia_panel
        self.pump_clean(env, until=lambda: panel.stats is not None)
        reads = []
        with mock.patch.object(nvidia, "read_stats", side_effect=lambda *a, **k: reads.append(1) or fixture_stats()):
            with mock.patch.object(nvidia, "runtime_suspended", return_value=True):
                self.pump_clean(env, 2.5)
                self.assertEqual(reads, [])
                self.assertIn("dGPU em repouso", panel.live.get_text())
                self.assertTrue(panel.read_btn.get_visible())
                panel.read_btn.clicked()   # "Ler agora" é pedido explícito
                self.pump_clean(env, 1.0, until=lambda: reads)
                self.assertEqual(len(reads), 1)
            app.notebook.set_current_page(0)   # aba Máquina fora de vista
            self.pump_clean(env, 2.5)
            self.assertEqual(len(reads), 1)
        self.assert_no_traceback(env)

    def test_nouveau_message(self):
        env = Env(self)
        env.stack.enter_context(mock.patch.object(hardware, "detect_gpus", return_value=[
            {"card": "card1", "vendor": "nvidia", "pci_id": "0x10de", "driver": "nouveau", "pci_bus": "0000:01:00.0"}]))
        app = env.build()
        app.update_machine_vendor("nvidia")
        labels = []

        def walk(w):
            if isinstance(w, Gtk.Label):
                labels.append(w.get_text())
            if isinstance(w, Gtk.Container):
                w.foreach(walk)
        walk(app.nvidia_panel.widget)
        self.assertIn(nvidia.NOUVEAU_MSG, labels)
        self.assert_no_traceback(env)


def fake_status(mode="padrao", persist=None, temp=None, thp=("madvise", "madvise"), thp_persist=False):
    return {"thermald": {"installed": True, "active": mode != "stopped", "enabled": "enabled", "execstart": "",
                         "adaptive": mode == "padrao", "mode": mode, "persist": persist, "custom_temp_c": temp},
            "thp": {"enabled": thp[0], "defrag": thp[1], "persist": thp_persist}}


@unittest.skipUnless(HAS_DISPLAY, "sem display")
class TweaksTabGui(unittest.TestCase):
    """Aba Ajustes com tweaks_status e helper simulados: nada toca o sistema."""

    def build(self, status):
        env = Env(self)
        self.status = status
        self.helper_calls = []

        def helper(args):
            self.helper_calls.append(list(args))
            return True, ""
        env.stack.enter_context(mock.patch("gpm.tweaks.tweaks_status", side_effect=lambda *a, **k: self.status))
        env.stack.enter_context(mock.patch("gpm.tabs.tweaks_tab.helper.helper_available", return_value=True))
        env.stack.enter_context(mock.patch("gpm.gpu.helper.run_helper", side_effect=helper))
        app = env.build()
        self.env = env
        return app.tweaks

    def pump(self, seconds=1.0, until=None):
        with contextlib.redirect_stderr(self.env.err):
            return pump(seconds, until)

    def test_radios_follow_current_mode_and_restore_thp_needs_original(self):
        tab = self.build(fake_status("no-adaptive", "run"))
        self.assertTrue(tab.radios["no-adaptive"].get_active())
        self.assertIn("sem --adaptive", tab.thermald_state.get_text())
        self.assertIn("até reiniciar", tab.overall_label.get_text())
        self.assertFalse(tab.thermald_warn.get_visible())
        self.assertFalse(tab.thp_restore.get_sensitive())   # sem original salvo
        self.status = fake_status("custom", "etc", 80)
        tab.refresh()
        self.assertTrue(tab.radios["custom"].get_active())
        self.assertEqual(tab.temp_spin.get_value(), 80)
        self.status = fake_status("outro")
        tab.refresh()
        self.assertTrue(tab.thermald_warn.get_visible())
        self.assertNotIn("Traceback", self.env.err.getvalue())

    def test_amd_without_leftover_has_no_radios(self):
        status = fake_status()
        status["thermald"].update(supported=False, leftover=False)
        tab = self.build(status)
        self.assertFalse(hasattr(tab, "radios"))
        self.assertFalse(tab.thermald_restore_btn.get_visible())
        tab.refresh()
        self.assertNotIn("thermald", tab.overall_label.get_text().replace("Ajustes ativos", ""))
        self.assertNotIn("Traceback", self.env.err.getvalue())

    def test_amd_with_leftover_shows_restore_button(self):
        status = fake_status("no-adaptive", "run")
        status["thermald"].update(supported=False, leftover=True)
        tab = self.build(status)
        self.assertTrue(tab.thermald_restore_btn.get_visible())
        self.assertIn("sem --adaptive", tab.thermald_leftover_warn.get_text())
        tab.thermald_restore_btn.clicked()
        self.pump(2.0, until=lambda: self.helper_calls)
        self.assertEqual(self.helper_calls[0], ["thermald-restore"])
        status["thermald"].update(leftover=False, mode="padrao")
        tab.refresh()
        self.assertFalse(tab.thermald_restore_btn.get_visible())
        self.assertNotIn("Traceback", self.env.err.getvalue())

    def test_intro_texts_follow_machine(self):
        from gpm.tabs import tweaks_tab as t
        self.assertTrue(t.build_intro(True, True).startswith(
            "Ajustes do sistema (thermald, limite de potência PL1 da CPU e THP) que valem na hora, sem reiniciar. Por "
            "padrão duram até reiniciar; marque 'manter após reiniciar' para o sistema reaplicar no boot (o PL1 vale "
            "sempre só até reiniciar). A seção"))
        amd = t.build_intro(False, False)
        self.assertIn("(THP)", amd)
        self.assertNotIn("PL1", amd)
        self.assertIn("reaplicar no boot. A seção", amd)
        self.assertIn("(thermald e THP)", t.build_intro(True, False))
        self.assertEqual(t.build_persist_tip(False, False),
                         "Vale para o botão Aplicar do THP: o sistema reaplica o ajuste no boot. As opções do segundo "
                         "plano já são permanentes até você desmarcar.")

    def test_pl1_section_with_fake_rapl(self):
        status = fake_status()
        status["rapl"] = {"available": True, "domains": {"mmio": {"pl1_uw": 20000000, "max_uw": 45000000}},
                          "effective_w": 20.0, "max_w": 45.0, "below_max": True, "raised": False}
        tab = self.build(status)
        self.assertEqual(tab.pl1_state.get_text(), "PL1 atual: 20 W (máximo 45 W) · abaixo do máximo")
        self.assertTrue(tab.pl1_max_btn.get_sensitive())
        self.assertFalse(tab.pl1_restore.get_sensitive())   # sem original deste boot
        self.assertNotIn("Traceback", self.env.err.getvalue())

    def test_background_section_with_fake_status(self):
        status = fake_status()
        status["background"] = {
            "gs": {"installed": True, "running": True, "download_updates": False, "download_updates_original": True,
                   "autostart_hidden": False},
            "steam_silent": {"desktop": False, "autostart": None, "applied": True}, "gm_quit_gs": True}
        tab = self.build(status)
        self.assertTrue(tab.gs_group.get_visible())
        self.assertEqual(tab.gs_state.get_text(), "gnome-software: rodando")
        self.assertTrue(tab.gs_quit_btn.get_sensitive())
        self.assertTrue(tab.gs_dl_check.get_active())
        self.assertFalse(tab.gs_auto_check.get_active())
        self.assertTrue(tab.gm_check.get_active())
        self.assertTrue(tab.steam_warn.get_visible())   # atalho reescrito pela Steam
        self.assertIn("gnome-software sem baixar atualizações", tab.overall_label.get_text())
        status["background"]["gs"]["installed"] = False
        tab.refresh()
        self.assertFalse(tab.gs_group.get_visible())
        self.assertNotIn("Traceback", self.env.err.getvalue())

    def test_thp_apply_remembers_original_then_restore(self):
        import gpm.state as st
        tab = self.build(fake_status())
        tab.defrag_combo.set_active_id("defer")
        tab.persist_check.set_active(True)
        tab.thp_apply.clicked()
        self.status = fake_status(thp=("madvise", "defer"), thp_persist=True)   # o que o sistema passa a mostrar
        self.pump(until=lambda: self.helper_calls)
        self.assertEqual(self.helper_calls, [["thp-set", "madvise", "defer", "etc"]])
        self.assertEqual(st.load()["tweaks"]["thp_original"], {"enabled": "madvise", "defrag": "madvise"})
        self.pump(0.3)
        self.assertTrue(tab.thp_restore.get_sensitive())
        self.assertEqual(tab.defrag_combo.get_active_id(), "defer")
        self.assertIn("permanente", tab.overall_label.get_text())
        tab.thp_restore.clicked()
        self.pump(until=lambda: len(self.helper_calls) == 2)
        self.assertEqual(self.helper_calls[1], ["thp-restore", "madvise", "madvise"])
        self.pump(0.3)
        self.assertIsNone(__import__("gpm.tweaks", fromlist=["x"]).thp_original(st.load()))
        self.assertFalse(tab.thp_restore.get_sensitive())

    def test_apply_thermald_and_restore_all(self):
        tab = self.build(fake_status())
        tab.radios["custom"].set_active(True)
        tab.temp_spin.set_value(78)
        tab.thermald_apply.clicked()
        self.pump(until=lambda: self.helper_calls)
        self.assertEqual(self.helper_calls[0], ["thermald-mode", "custom", "run", "78"])
        self.pump(0.3)
        self.assertTrue(tab.radios["padrao"].get_active())   # volta a mostrar o modo atual, não a escolha
        tab.restore_all_btn.clicked()   # sem THP original: usa os atuais
        self.pump(until=lambda: len(self.helper_calls) == 2)
        self.assertEqual(self.helper_calls[1], ["tweaks-restore-all", "madvise", "madvise"])
        self.assertNotIn("Traceback", self.env.err.getvalue())


@unittest.skipUnless(HAS_DISPLAY, "sem display")
class DiagnosticsSummary(unittest.TestCase):
    """Botão 'Ver resumo' e diálogo da aba Diagnóstico, com sessão falsa e summary.md temporário."""

    def test_summary_button_and_dialog(self):
        import queue
        from types import SimpleNamespace
        from gpm.tabs.diagnostics_tab import DiagnosticsTab
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "summary.md").write_text("# Resumo de teste\n\n- Jogo: fake\n", encoding="utf-8")
            status = []
            tab = DiagnosticsTab(status.append, lambda: {})
            self.assertFalse(tab.btn_summary.get_sensitive())
            tab.session = SimpleNamespace(running=False, dir=Path(tmp), ui_queue=queue.Queue(), events=[],
                                          ended=None, started=time.time(), latest={}, frame_stats={})
            tab._update_buttons()
            self.assertFalse(tab.btn_summary.get_sensitive())  # ainda não passou por _stopped
            tab._stopped()
            self.assertTrue(tab.btn_summary.get_sensitive())
            dlg = tab._summary_dialog
            self.assertIsNotNone(dlg)
            buf = tab._summary_view.get_buffer()
            self.assertIn("Resumo de teste", buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False))
            tab.show_summary()
            self.assertIs(tab._summary_dialog, dlg)  # reaproveita o diálogo aberto
            dlg.destroy()
            self.assertIsNone(tab._summary_dialog)


if __name__ == "__main__":
    unittest.main()
