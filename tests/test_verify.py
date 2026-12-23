import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpm.diag import launch, report, rules, verify  # noqa: E402
from gpm.diag.session import Session  # noqa: E402


def tw(**kw):
    return {"tweaks": kw}


THERMAL_HOT = {"pkg_temp_p50": 89, "pl1_min": 45, "pl1_max": 45, "throttle_frac": 0, "samples": 100}


class Ajustes(unittest.TestCase):
    def test_thermald_amd_leftover(self):
        r = verify.check_thermald(tw(thermald={"supported": False, "mode": "custom"}), {}, [])
        self.assertEqual((r["name"], r["where"], r["status"]), ("thermald", "Ajustes", "sem_efeito"))
        self.assertIn("não controla CPU AMD", r["observed"])
        self.assertIsNone(verify.check_thermald(tw(thermald={"supported": False, "mode": "padrao"}), {}, []))

    def test_thermald_no_adaptive(self):
        ok = tw(thermald={"mode": "no-adaptive", "adaptive": False, "active": True})
        self.assertEqual(verify.check_thermald(ok, {}, [])["status"], "efetivo")
        bad = tw(thermald={"mode": "no-adaptive", "adaptive": True, "active": True})
        self.assertEqual(verify.check_thermald(bad, {}, [])["status"], "sem_efeito")
        off = tw(thermald={"mode": "no-adaptive", "adaptive": False, "active": False})
        self.assertEqual(verify.check_thermald(off, {}, [])["status"], "sem_efeito")
        self.assertIsNone(verify.check_thermald(tw(thermald={"mode": "padrao"}), {}, []))

    def test_thermald_parado_e_outro(self):
        self.assertEqual(verify.check_thermald(tw(thermald={"mode": "stopped", "active": False}), {}, [])["status"], "efetivo")
        self.assertEqual(verify.check_thermald(tw(thermald={"mode": "stopped", "active": True}), {}, [])["status"], "sem_efeito")
        r = verify.check_thermald(tw(thermald={"mode": "outro", "execstart": "/usr/sbin/thermald"}), {}, [])
        self.assertEqual((r["status"], r["observed"]), ("nao_verificavel", "/usr/sbin/thermald"))

    def test_thermald_meio_termo(self):
        snap = tw(thermald={"mode": "custom", "custom_temp_c": 85})
        r = verify.check_thermald(snap, {"thermal": THERMAL_HOT}, [])
        self.assertEqual(r["status"], "sem_efeito")
        self.assertIn("mediana 89 °C", r["observed"])
        varied = dict(THERMAL_HOT, pl1_min=30)
        self.assertEqual(verify.check_thermald(snap, {"thermal": varied}, [])["status"], "efetivo")
        r = verify.check_thermald(snap, {"thermal": varied}, [])
        self.assertEqual(r["observed"], "mediana 89 °C, PL1 entre 30 e 45 W")
        frio = dict(THERMAL_HOT, pkg_temp_p50=84)
        r = verify.check_thermald(snap, {"thermal": frio}, [])
        self.assertEqual((r["status"], r["observed"]), ("nao_verificavel", "a CPU não passou do alvo (mediana 84 °C)"))
        morno = dict(THERMAL_HOT, pkg_temp_p50=88)   # PL1 fixo e acima do alvo
        r = verify.check_thermald(snap, {"thermal": morno}, [])
        self.assertEqual((r["status"], r["observed"]), ("sem_efeito", "mediana 88 °C, PL1 fixo em 45 W"))
        self.assertEqual(verify.check_thermald(snap, {}, [])["status"], "nao_verificavel")
        aviso = [{"level": "warn", "data": {"kind": "pl1"}}]   # PL1 mudou, mas a temperatura passou: indeterminado
        self.assertEqual(verify.check_thermald(snap, {"thermal": THERMAL_HOT}, aviso)["status"], "nao_verificavel")

    def test_thermald_conf_antigo(self):
        snap = tw(thermald={"mode": "custom", "custom_temp_c": 85, "conf_outdated": True})
        for stats in ({"thermal": dict(THERMAL_HOT, pl1_min=30)}, {}):
            r = verify.check_thermald(snap, stats, [])
            self.assertEqual(r["status"], "sem_efeito")
            self.assertIn("aplicado pela versão antiga (Preference PERFORMANCE)", r["observed"])

    def test_recomendacao_conf_antigo(self):
        th = {"mode": "custom", "custom_temp_c": 85, "conf_outdated": True}
        self.assertTrue(rules.meio_termo_nao_agiu(th, None, []))
        recs = rules.build_recommendations([], {"tweaks": {"thermald": th}})
        r = next(x for x in recs if "meio-termo" in x["title"])
        self.assertEqual(r["why"], "O meio-termo foi aplicado por uma versão antiga do app, que não funcionava.")
        self.assertEqual(r["action"], "Na aba Ajustes, clique em Aplicar no meio-termo de novo.")

    def test_regra_comum(self):
        th = {"mode": "custom", "custom_temp_c": 85}
        self.assertTrue(rules.meio_termo_nao_agiu(th, THERMAL_HOT, []))
        self.assertFalse(rules.meio_termo_nao_agiu(dict(th, mode="no-adaptive"), THERMAL_HOT, []))
        self.assertFalse(rules.meio_termo_nao_agiu(th, None, []))

    def test_pl1_max(self):
        snap = tw(rapl={"raised": True, "max_w": 45})
        self.assertIsNone(verify.check_pl1_max(tw(rapl={"raised": False}), {}))
        self.assertEqual(verify.check_pl1_max(snap, {"thermal": {"pl1_min": 45}})["status"], "efetivo")
        r = verify.check_pl1_max(snap, {"thermal": {"pl1_min": 30}})
        self.assertEqual((r["status"], r["observed"]), ("parcial", "caiu para 30 W (firmware ou thermald)"))
        self.assertEqual(verify.check_pl1_max(snap, {})["status"], "nao_verificavel")

    def test_thp(self):
        start = {"tweaks": {"thp": {"persist": True}}, "thp": {"enabled": "madvise", "defrag": "defer"}}
        self.assertEqual(verify.check_thp(start, {"thp": {"enabled": "madvise", "defrag": "defer"}})["status"], "efetivo")
        r = verify.check_thp(start, {"thp": {"enabled": "madvise", "defrag": "always"}})
        self.assertEqual((r["status"], r["observed"]), ("parcial", "mudou durante a sessão"))
        inativo = {"tweaks": {"thp": {"persist": False, "enabled": "madvise", "defrag": "defer",
                                         "original": ["madvise", "defer"]}},
                   "thp": {"enabled": "madvise", "defrag": "defer"}}
        self.assertIsNone(verify.check_thp(inativo, {}))

    def test_gnome_software(self):
        gs = {"download_updates": False, "download_updates_original": True, "autostart_hidden": True, "running": False}
        start = tw(background={"gs": gs})
        end = tw(background={"gs": {"download_updates": False}})
        self.assertEqual(verify.check_gs_updates(start, end)["status"], "efetivo")
        back = tw(background={"gs": {"download_updates": True}})
        self.assertEqual(verify.check_gs_updates(start, back)["status"], "parcial")
        self.assertEqual(verify.check_gs_session(start)["status"], "efetivo")
        run = tw(background={"gs": dict(gs, running=True)})
        r = verify.check_gs_session(run)
        self.assertEqual(r["status"], "parcial")
        self.assertIn("aberto manualmente", r["observed"])
        antes = tw(background={"gs": dict(gs, running=True, started_at=100.0, autostart_mtime=200.0)})
        r = verify.check_gs_session(antes)
        self.assertEqual((r["status"], r["observed"]),
                         ("parcial", "aberto antes de ligar a opção (vale a partir do próximo login)"))
        depois = tw(background={"gs": dict(gs, running=True, started_at=300.0, autostart_mtime=200.0)})
        self.assertIn("aberto manualmente", verify.check_gs_session(depois)["observed"])
        self.assertIsNone(verify.check_gs_session(tw(background={"gs": {"autostart_hidden": False}})))

    def test_gs_aparece_na_sessao(self):
        gs = {"autostart_hidden": True, "running": False, "search_disabled": False}
        start = tw(background={"gs": gs})
        ev = [{"src": "proc", "level": "warn", "data": {"top": [["gnome-software", 40.0]]}}]
        self.assertEqual(verify.check_gs_session(start, [])["status"], "efetivo")
        r = verify.check_gs_session(start, ev)
        self.assertEqual(r["status"], "parcial")
        self.assertIn("apareceu durante a sessão", r["observed"])
        self.assertIn("Não abrir pela busca do sistema", r["observed"])
        on = tw(background={"gs": dict(gs, search_disabled=True)})
        self.assertNotIn("ative", verify.check_gs_session(on, ev)["observed"])
        gm = tw(background={"gm_quit_gs": True, "gs": {"search_disabled": False}})
        info = {"wrappers": [{"name": "gamemoderun", "status": "confirmado"}]}
        end_ok = tw(background={"gs": {"running": False}})
        self.assertEqual(verify.check_gm_quit_gs(gm, end_ok, info, None, [])["status"], "efetivo")
        r = verify.check_gm_quit_gs(gm, end_ok, info, None, ev)
        self.assertEqual(r["status"], "parcial")
        self.assertIn("ative 'Não abrir", r["observed"])

    def test_gamemode_fecha_gs(self):
        start = tw(background={"gm_quit_gs": True, "gs": {}})
        info = {"wrappers": [{"name": "gamemoderun", "status": "confirmado"}]}
        end_ok = tw(background={"gs": {"running": False}})
        end_bad = tw(background={"gs": {"running": True}})
        self.assertEqual(verify.check_gm_quit_gs(start, end_ok, info)["status"], "efetivo")
        self.assertEqual(verify.check_gm_quit_gs(start, end_bad, info)["status"], "sem_efeito")
        antigo = tw(background={"gm_quit_gs": True, "gs": {"started_at": 100.0}})
        r = verify.check_gm_quit_gs(antigo, end_bad, info, session_started=500.0)
        self.assertEqual(r["status"], "sem_efeito")
        self.assertIn("O script só roda quando o gamemode entra", r["observed"])
        r = verify.check_gm_quit_gs(antigo, end_bad, info, session_started=50.0)
        self.assertEqual(r["observed"], "ainda rodando no fim da sessão")
        self.assertIsNone(verify.check_gm_quit_gs(start, end_ok, {"wrappers": []}))
        self.assertIsNone(verify.check_gm_quit_gs(tw(background={"gm_quit_gs": False}), end_ok, info))

    def test_steam_silent(self):
        snap = tw(background={"steam_silent": {"desktop": True}})
        self.assertEqual(verify.check_steam_silent(snap, {"steam_silent": True})["status"], "efetivo")
        r = verify.check_steam_silent(snap, {"steam_silent": False})
        self.assertEqual(r["status"], "sem_efeito")
        self.assertIn("sem -silent", r["observed"])
        self.assertEqual(verify.check_steam_silent(snap, {"steam_silent": None})["status"], "nao_verificavel")
        self.assertIsNone(verify.check_steam_silent(tw(background={"steam_silent": {"desktop": False}}), {}))


class Maquina(unittest.TestCase):
    def test_zram(self):
        self.assertEqual(verify.check_zram({"tweaks": {"zram": {"managed": True}}, "swap": {"zram": True}})["status"], "efetivo")
        self.assertEqual(verify.check_zram({"tweaks": {"zram": {"managed": True}}, "swap": {"zram": False}})["status"], "sem_efeito")
        self.assertIsNone(verify.check_zram({"tweaks": {"zram": {"managed": False}}, "swap": {}}))

    def test_perfil_de_energia(self):
        st = {"system_power_profile_previous": "balanced"}
        self.assertEqual(verify.check_power_profile({"powerprofile": "performance"}, st)["status"], "efetivo")
        self.assertEqual(verify.check_power_profile({"powerprofile": "balanced"}, st)["status"], "sem_efeito")
        self.assertIsNone(verify.check_power_profile({"powerprofile": "balanced"}, {}))

    def test_nvidia_clocks(self):
        st = {"nvidia_previous": {"locked": [1200, 1800]}}
        for p50, status in ((1500, "efetivo"), (1190, "efetivo"), (900, "parcial"), (2000, "sem_efeito")):
            r = verify.check_nvidia_lock(st, {"gpu_clock": {"sclk_p50": p50}})
            self.assertEqual(r["status"], status, p50)
        self.assertIn("abaixo do mínimo travado", verify.check_nvidia_lock(st, {"gpu_clock": {"sclk_p50": 900}})["observed"])
        self.assertEqual(verify.check_nvidia_lock(st, {})["status"], "nao_verificavel")
        self.assertIsNone(verify.check_nvidia_lock({"nvidia_previous": {"power_limit": 80}}, {}))

    def test_nvidia_potencia(self):
        st = {"nvidia_previous": {"power_limit": 80.0}}
        snap = {"nvidia": {"power_requested": 100.0, "power_limits": {"default": 80.0}}}
        r = verify.check_nvidia_power(snap, st)
        self.assertEqual((r["status"], r["observed"]), ("efetivo", "pedido 100 W (padrão 80 W)"))
        snap["nvidia"]["power_requested"] = 80.0
        self.assertEqual(verify.check_nvidia_power(snap, st)["status"], "sem_efeito")
        self.assertIn("igual ao padrão", verify.check_nvidia_power(snap, st)["observed"])
        self.assertIsNone(verify.check_nvidia_power(snap, {}))
        self.assertEqual(verify.check_nvidia_power({}, st)["status"], "nao_verificavel")

    def test_nvidia_potencia_amostras(self):
        st = {"nvidia_previous": {"power_limit": 80.0}}
        snap = {"nvidia": {"suspended": True}}   # dGPU suspensa no início: sem power_requested nem default
        r = verify.check_nvidia_power(snap, st, {"gpu_power_requested": 100.0})
        self.assertEqual((r["status"], r["observed"]), ("efetivo", "pedido 100 W (padrão 80 W)"))
        self.assertEqual(verify.check_nvidia_power(snap, st, {"gpu_power_requested": 80.0})["status"], "sem_efeito")
        end = {"nvidia": {"power_limits": {"default": 90.0}}}
        r = verify.check_nvidia_power(snap, st, {"gpu_power_requested": 80.0}, end)
        self.assertEqual((r["status"], r["observed"]), ("efetivo", "pedido 80 W (padrão 90 W)"))
        self.assertEqual(verify.check_nvidia_power(snap, st, {})["status"], "nao_verificavel")

    def test_ntsync(self):
        self.assertEqual(verify.check_ntsync({"ntsync": True}, {"ntsync_fd": True})["status"], "efetivo")
        r = verify.check_ntsync({"ntsync": True}, {"ntsync_fd": False})
        self.assertEqual(r["status"], "sem_efeito")
        self.assertIn("não abriu /dev/ntsync", r["observed"])
        self.assertEqual(verify.check_ntsync({"ntsync": True}, {"ntsync_fd": None})["status"], "nao_verificavel")
        self.assertIsNone(verify.check_ntsync({"ntsync": False}, {"ntsync_fd": True}))

    def test_amd(self):
        r = verify.check_amd({"amd": {"level": "high", "profile": "3D_FULL_SCREEN"}})
        self.assertEqual((r["status"], r["observed"]), ("nao_verificavel", "nível high, perfil 3D_FULL_SCREEN"))
        self.assertIsNone(verify.check_amd({"amd": {"level": "auto", "profile": "x"}}))
        self.assertIsNone(verify.check_amd({}))


def info(env=None, wrappers=None, rows_status="aplicada"):
    rows = [{"name": k, "cmd": v, "proc": v, "status": rows_status} for k, v in (env or {}).items()]
    return {"rows": rows, "wrappers": wrappers or []}


class Perfil(unittest.TestCase):
    def test_variaveis(self):
        self.assertIsNone(verify.check_launch_vars({"rows": [], "wrappers": []}))
        ok = verify.check_launch_vars(info({"A": "1"}, [{"name": "gamemoderun", "status": "confirmado"}]))
        self.assertEqual((ok["status"], ok["name"]), ("efetivo", "Variáveis do comando: 2 aplicadas, 0 com problema"))
        bad = info({"A": "1"})
        bad["rows"].append({"name": "B", "cmd": "2", "proc": None, "status": "nao_chegou"})
        r = verify.check_launch_vars(bad)
        self.assertEqual((r["status"], r["observed"]), ("sem_efeito", "B"))

    def test_mangohud(self):
        i = info({"MANGOHUD": "1"})
        for val, status in ((True, "efetivo"), (False, "sem_efeito"), (None, "nao_verificavel")):
            self.assertEqual(verify.check_mangohud(i, {"libs": {"mangohud": val}})["status"], status)
        w = info(wrappers=[{"name": "mangohud", "status": "confirmado"}])
        self.assertEqual(verify.check_mangohud(w, {"libs": {"mangohud": True}})["status"], "efetivo")
        self.assertIsNone(verify.check_mangohud(info({"A": "1"}), {"libs": {"mangohud": False}}))

    def test_overlay(self):
        i = info({"DISABLE_VK_LAYER_VALVE_steam_overlay_1": "1"})
        for val, status in ((False, "efetivo"), (True, "sem_efeito"), (None, "nao_verificavel")):
            self.assertEqual(verify.check_steam_overlay(i, {"libs": {"steam_overlay": val}})["status"], status)
        self.assertIsNone(verify.check_steam_overlay(info({"A": "1"}), {}))

    def test_limitador(self):
        i = info({"MANGOHUD_CONFIG": "fps_limit=60,no_display"})
        self.assertIsNone(verify.check_fps_limit(info({"A": "1"}), {}))
        cases = ((59, 16.7, "efetivo"), (50, 20, "parcial"), (70, 14, "sem_efeito"), (60, 20, "parcial"))
        for avg, p50, status in cases:
            r = verify.check_fps_limit(i, {"frame": {"avg_fps": avg, "p50": p50}})
            self.assertEqual(r["status"], status, (avg, p50))
        self.assertIn("não chegou ao limite", verify.check_fps_limit(i, {"frame": {"avg_fps": 50, "p50": 20}})["observed"])
        self.assertEqual(verify.check_fps_limit(i, {})["status"], "nao_verificavel")


class UmaLeitura(unittest.TestCase):
    def test_negativo_com_uma_leitura(self):
        m = info({"MANGOHUD": "1"})
        r = verify.check_mangohud(m, {"libs": {"mangohud": False}}, 1)
        self.assertEqual((r["status"], r["observed"]), ("nao_verificavel", "só houve uma leitura, no início do jogo"))
        self.assertEqual(verify.check_mangohud(m, {"libs": {"mangohud": False}}, 3)["status"], "sem_efeito")
        self.assertEqual(verify.check_mangohud(m, {"libs": {"mangohud": True}}, 1)["status"], "efetivo")
        o = info({"DISABLE_VK_LAYER_VALVE_steam_overlay_1": "1"})
        r = verify.check_steam_overlay(o, {"libs": {"steam_overlay": False}}, 1)
        self.assertEqual((r["status"], r["observed"]), ("nao_verificavel", "só houve uma leitura, no início do jogo"))
        self.assertEqual(verify.check_steam_overlay(o, {"libs": {"steam_overlay": False}}, 2)["status"], "efetivo")
        self.assertEqual(verify.check_steam_overlay(o, {"libs": {"steam_overlay": True}}, 1)["status"], "sem_efeito")

    def test_sonda_periodica(self):
        import time
        from unittest import mock
        from gpm.diag.collectors import processes
        s = Session(collectors=[])
        s.game_pid = 5
        det = processes.GameDetector(s)
        det._captured_pid = 5
        fake = {"libs": {"mangohud": False, "steam_overlay": False}, "ntsync_fd": None, "steam_silent": None}
        with mock.patch.object(launch, "probe_process", return_value=fake):
            s.run_probe(5, reset=True)
            det._last_probe = time.monotonic()
            det._probe_periodic()
            self.assertEqual(s.launch_probe_count, 1)   # ainda não passaram 15 s
            det._last_probe = time.monotonic() - 16
            det._probe_periodic()
            self.assertEqual(s.launch_probe_count, 2)
            s.run_probe(5)
            self.assertEqual(s.launch_probe_count, 3)


class Conjunto(unittest.TestCase):
    def _snap(self):
        return {"ntsync": True, "powerprofile": "performance",
                "machine_state": {"system_power_profile_previous": "balanced"},
                "tweaks": {"thermald": {"mode": "custom", "custom_temp_c": 85}, "zram": {"managed": True}},
                "swap": {"zram": True}}

    def test_ordenacao(self):
        stats = {"thermal": THERMAL_HOT}
        checks = verify.build_checks(self._snap(), {}, None, {"ntsync_fd": None}, stats, [], None)
        status = [c["status"] for c in checks]
        self.assertEqual(status, sorted(status, key=verify.ORDER.index))
        self.assertEqual([c["name"] for c in checks],
                         ["Meio-termo do thermald (85 °C)", "ntsync", "zram", "Perfil de energia"])
        self.assertEqual(status, ["sem_efeito", "nao_verificavel", "efetivo", "efetivo"])

    def test_vazio(self):
        self.assertEqual(verify.build_checks({}, {}, None, None, {}, [], None), [])

    def test_contagem(self):
        self.assertIsNone(verify.count_line([]))
        cs = [{"status": "efetivo"}, {"status": "sem_efeito"}, {"status": "nao_verificavel"}]
        self.assertEqual(verify.count_line(cs), "- Verificação: 3 itens · 1 efetivo · 1 sem efeito · 1 não verificável")
        cs = [{"status": s} for s in ("efetivo", "efetivo", "parcial", "parcial", "nao_verificavel", "nao_verificavel")]
        self.assertEqual(verify.count_line(cs), "- Verificação: 6 itens · 2 efetivos · 2 parciais · 2 não verificáveis")
        self.assertEqual(verify.count_line([{"status": "parcial"}]), "- Verificação: 1 itens · 1 parcial")


class Resumo(unittest.TestCase):
    def _session(self, thermal_hot=True):
        s = Session(collectors=[])
        s.snapshot_start = {"tweaks": {"thermald": {"mode": "no-adaptive", "adaptive": thermal_hot, "active": True,
                                                    "persist": "run"}},
                            "ntsync": True}
        s.launch_probe = {"ntsync_fd": True, "libs": {}, "steam_silent": None}
        return s

    def test_com_item_sem_efeito(self):
        s = self._session(True)
        text = report.build_summary(s)
        lines = text.splitlines()
        i = next(k for k, ln in enumerate(lines) if ln.startswith("- Ajustes ativos"))
        self.assertEqual(lines[i + 1], "- Verificação: 2 itens · 1 efetivo · 1 sem efeito")
        self.assertIn("## Verificação dos ajustes", text)
        self.assertIn("| Ajuste | Onde | Esperado | Observado | Situação |", text)
        self.assertIn("| thermald sem --adaptive | Ajustes |", text)
        self.assertIn("✗ sem efeito", text)
        self.assertIn("## Ajustes que não surtiram efeito\n\n- ✗ thermald sem --adaptive: thermald ainda com --adaptive", text)
        self.assertTrue(text.index("## Verificação dos ajustes") < text.index("## Ajustes que não surtiram efeito"))
        self.assertEqual(len(s.verify_checks), 2)

    def test_sem_falhas_nao_tem_secao_final(self):
        text = report.build_summary(self._session(False))
        self.assertIn("## Verificação dos ajustes", text)
        self.assertIn("- Verificação: 2 itens · 2 efetivos", text)
        self.assertNotIn("Ajustes que não surtiram efeito", text)

    def test_sem_itens(self):
        text = report.build_summary(Session(collectors=[]))
        self.assertNotIn("Verificação", text)

    def test_verify_json_e_zip(self):
        import json
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            s = self._session(True)
            s.dir = Path(tmp) / "sessao"
            s.dir.mkdir()
            s.write_summary()
            data = json.loads((s.dir / "verify.json").read_text())
            self.assertEqual(data[0]["status"], "sem_efeito")
            zp = Path(tmp) / "x.zip"
            s.export(zp)
            with zipfile.ZipFile(zp) as z:
                self.assertTrue(any(n.endswith("/verify.json") for n in z.namelist()))


class GpuPowerRequested(unittest.TestCase):
    def test_stats(self):
        rings = {"gpu": [(i, {"power_requested_w": 100.0, "busy": 90}) for i in range(5)]
                 + [(9, {"power_requested_w": 80.0, "busy": 90})]
                 + [(i, {"power_requested_w": 55.0, "busy": 10}) for i in range(20)]}
        self.assertEqual(report.gpu_power_requested_stats(rings), 100.0)
        self.assertIsNone(report.gpu_power_requested_stats({"gpu": [(0, {"busy": 90})]}))
        self.assertIsNone(report.gpu_power_requested_stats({}))


class GpuClock(unittest.TestCase):
    def test_stats(self):
        rings = {"game": [(i * 0.25, {"cpu_pct": 150}) for i in range(40)],
                 "gpu": [(i * 0.25, {"sclk": 1500, "busy": 90}) for i in range(40)]}
        self.assertEqual(report.gpu_clock_stats(rings)["sclk_p50"], 1500)
        rings["gpu"] = [(i * 0.25, {"sclk": 300, "busy": 10}) for i in range(40)]
        self.assertIsNone(report.gpu_clock_stats(rings))
        self.assertIsNone(report.gpu_clock_stats({}))


class Sonda(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.proc = Path(self._tmp.name)

    def _proc(self, pid, comm=None, cmdline=None, maps=None, fds=None):
        d = self.proc / str(pid)
        d.mkdir(exist_ok=True)
        if comm is not None:
            (d / "comm").write_text(comm + "\n")
        if cmdline is not None:
            (d / "cmdline").write_bytes("\0".join(cmdline).encode() + b"\0")
        if maps is not None:
            (d / "maps").write_text(maps)
        if fds is not None:
            (d / "fd").mkdir()
            for n, target in fds.items():
                os.symlink(target, d / "fd" / str(n))

    MAPS_LIBS = ("7f00-7f01 r-xp 00000000 08:01 1 /usr/lib/x86_64-linux-gnu/libMangoHud.so\n"
                 "7f02-7f03 r-xp 00000000 08:01 2 /home/u/.steam/ubuntu12_64/steamoverlayvulkanlayer.so\n"
                 "7f04-7f05 rw-p 00000000 00:00 0\n")
    MAPS_NONE = "7f00-7f01 r-xp 00000000 08:01 1 /usr/lib/libc.so.6\n7f04-7f05 rw-p 00000000 00:00 0 [heap]\n"

    def test_maps(self):
        self._proc(10, maps=self.MAPS_LIBS)
        self._proc(11, maps=self.MAPS_NONE)
        self.assertEqual(launch.probe_process(10, str(self.proc))["libs"], {"mangohud": True, "steam_overlay": True})
        self.assertEqual(launch.probe_process(11, str(self.proc))["libs"], {"mangohud": False, "steam_overlay": False})
        self.assertEqual(launch.probe_process(99, str(self.proc))["libs"], {"mangohud": None, "steam_overlay": None})

    def test_diretorio_nao_conta_como_biblioteca(self):
        self._proc(12, maps="7f00-7f01 r-xp 0 08:01 1 /opt/libMangoHud-dir/other.so\n")
        self.assertEqual(launch.probe_process(12, str(self.proc))["libs"]["mangohud"], False)

    def test_ntsync(self):
        self._proc(20, fds={0: "/dev/null", 3: "/dev/ntsync"})
        self._proc(21, fds={0: "/dev/null"})
        self.assertIs(launch.probe_process(20, str(self.proc))["ntsync_fd"], True)
        self.assertIs(launch.probe_process(21, str(self.proc))["ntsync_fd"], False)
        self.assertIsNone(launch.probe_process(98, str(self.proc))["ntsync_fd"])

    def test_steam_silent(self):
        self.assertIsNone(launch.probe_process(1, str(self.proc))["steam_silent"])
        self._proc(30, comm="bash", cmdline=["bash", "-silent"])
        self.assertIsNone(launch.probe_process(1, str(self.proc))["steam_silent"])
        self._proc(31, comm="steam", cmdline=["/home/u/.steam/steamrt64/steam", "-nominidumps", "-silent"])
        self.assertIs(launch.probe_process(1, str(self.proc))["steam_silent"], True)

    def test_steam_sem_silent(self):
        self._proc(40, comm="steam", cmdline=["/home/u/.steam/steamrt64/steam", "-nominidumps"])
        self.assertIs(launch.probe_process(1, str(self.proc))["steam_silent"], False)

    def test_merge(self):
        a = {"libs": {"mangohud": False, "steam_overlay": None}, "ntsync_fd": None, "steam_silent": False}
        b = {"libs": {"mangohud": True, "steam_overlay": None}, "ntsync_fd": False, "steam_silent": None}
        m = launch.merge_probes(a, b)
        self.assertEqual(m, {"libs": {"mangohud": True, "steam_overlay": None}, "ntsync_fd": False,
                             "steam_silent": False})
        self.assertEqual(launch.merge_probes(None, b), b)


if __name__ == "__main__":
    unittest.main()
