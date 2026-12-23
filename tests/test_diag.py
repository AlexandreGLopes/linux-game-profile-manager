import os
import json
import sys
import tempfile
import time
import unittest
import zipfile
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpm.diag.collectors import journal, processes, snapshot, system  # noqa: E402
from gpm.diag.collectors import frames  # noqa: E402
from gpm.diag import frametimes, report, rules  # noqa: E402
from gpm.diag.config import Thresholds  # noqa: E402
from gpm.diag.collectors.base import Collector  # noqa: E402
from gpm.diag.session import Session  # noqa: E402


class Parsers(unittest.TestCase):
    def test_proc_stat_and_percent(self):
        a = system.parse_proc_stat("cpu  100 0 100 800 0 0 0 0\ncpu0 50 0 50 400 0 0 0 0\nintr 1\n")
        b = system.parse_proc_stat("cpu  200 0 200 1000 0 0 0 0\ncpu0 150 0 150 400 0 0 0 0\n")
        self.assertAlmostEqual(system.cpu_percent(a["cpu0"], b["cpu0"]), 100.0)
        self.assertAlmostEqual(system.cpu_percent(a["cpu"], b["cpu"]), 50.0)

    def test_psi(self):
        p = system.parse_psi("some avg10=1.50 avg60=0.20 avg300=0.00 total=123\nfull avg10=0.10 avg60=0.00 avg300=0.00 total=5\n")
        self.assertEqual(p["some"]["avg10"], 1.5)
        self.assertEqual(p["full"]["avg10"], 0.1)

    def test_vmstat_meminfo_disk(self):
        vm = system.parse_vmstat("pgmajfault 10\nallocstall_normal 2\nallocstall_movable 3\npswpin 1\n")
        c = system.vm_counters(vm)
        self.assertEqual((c["pgmajfault"], c["allocstall"], c["pswpin"]), (10, 5, 1))
        self.assertEqual(system.parse_meminfo("MemAvailable:   2048 kB\nSwapFree: 0 kB\n")["MemAvailable"], 2048)
        ds = system.parse_diskstats("259 0 nvme0n1 1 0 2000 0 1 0 500 0 0 0 0\n259 1 nvme0n1p1 1 0 9 0 1 0 9 0 0 0 0\n  8 0 sda 1 0 4 0 1 0 8 0 0 0 0\n")
        self.assertEqual(set(ds), {"nvme0n1", "sda"})
        self.assertEqual(ds["nvme0n1"], (2000, 500))

    def test_proc_stat_comm_with_parens(self):
        st = processes.parse_stat("123 (my (weird) app) S 1 2 3 4 5 6 7 8 9 10 11 12 0 0 20 0 7 0 100 1 2\n")
        self.assertEqual((st["comm"], st["ppid"], st["threads"], st["utime"], st["stime"]), ("my (weird) app", 1, 7, 11, 12))

    def test_journal_classify(self):
        self.assertIn("amdgpu", journal.classify({"MESSAGE": "amdgpu: ring gfx timeout"}, True))
        self.assertIsNone(journal.classify({"MESSAGE": "usb 1-1: new device"}, True))
        self.assertIn("gnome-shell", journal.classify({"MESSAGE": "meh", "SYSLOG_IDENTIFIER": "gnome-shell"}, False))
        self.assertIsNone(journal.classify({"MESSAGE": "amdgpu x", "SYSLOG_IDENTIFIER": "kernel"}, False))
        self.assertIsNone(journal.classify({"MESSAGE": "Timeout waiting for PADO packets", "SYSLOG_IDENTIFIER": "pppd"}, False))
        self.assertIsNone(journal.classify({"MESSAGE": "Timeout x", "_COMM": "pppd"}, False))
        self.assertIn("é", journal.classify({"MESSAGE": list("amdgpu é".encode())}, True))

    def test_snapshot_warnings(self):
        snap = {"monitors": [
            {"connector": "DP-2", "enabled": True, "primary": True, "hz": 60, "max_hz": 144},
            {"connector": "HDMI-1", "enabled": True, "primary": False, "hz": 59.8, "max_hz": 59.8}],
            "vrr": False, "ntsync": False, "amd": {"level": "auto"}, "powerprofile": "balanced", "rebar": False}
        text = " | ".join(snapshot.snapshot_warnings(snap))
        for needle in ("DP-2 em 60 Hz", "VRR desligado", "ntsync", "'auto'", "balanced", "Resizable BAR"):
            self.assertIn(needle, text)
        self.assertNotIn("segundo monitor", text)  # 59.8 vs 60: diferença < 1 Hz


class Boom(Collector):
    src = "boom"

    def tick(self):
        raise ValueError("falhou")


class Ok(Collector):
    src = "ok"
    interval = 0.05

    def tick(self):
        self.sample({"v": 1})


class SessionTest(unittest.TestCase):
    def test_lifecycle_isolation_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Session(base_dir=tmp, collectors=[Boom, Ok])
            s.start()
            time.sleep(1.4)
            s.mark("entrei na cidade")
            z = Path(tmp) / "out.zip"
            s.export(z)  # com a gravação ainda rodando
            self.assertTrue(s.running)
            s.stop()
            events = [json.loads(l) for l in (s.dir / "events.jsonl").read_text().splitlines()]
            self.assertTrue(any(e["src"] == "boom" and e["level"] == "warn" for e in events))
            self.assertTrue(any(e["level"] == "mark" and e["msg"] == "entrei na cidade" for e in events))
            self.assertTrue((s.dir / "samples.csv").read_text().startswith("t,"))
            self.assertIn("ok.v", (s.dir / "samples.csv").read_text().splitlines()[0])
            self.assertTrue((s.dir / "summary.md").exists())
            names = zipfile.ZipFile(z).namelist()
            for n in ("events.jsonl", "summary.md"):
                self.assertTrue(any(x.endswith(n) for x in names), n)


def fake_proc(root, pid, comm, cmdline, ticks, env=True):
    d = Path(root) / str(pid)
    d.mkdir()
    (d / "stat").write_text(f"{pid} ({comm}) S 1 0 0 0 0 0 0 0 0 0 {ticks} 0 0 0 20 0 3 0 0 0 0")
    (d / "cmdline").write_bytes(cmdline.replace(" ", "\0").encode())
    (d / "environ").write_bytes(b"STEAM_COMPAT_APP_ID=123\0" if env else b"HOME=/x\0")


class GameDetectionTest(unittest.TestCase):
    """Reproduz a sessão real do Lords of the Fallen 2 (Unreal renomeia a thread principal para GameThread)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.tmp.name
        fake_proc(r, 100, "srt-bwrap", "/usr/bin/srt-bwrap --args proton waitforexitandrun Z:/g/LOTF2.exe", 50)
        fake_proc(r, 200, "GameThread", "Z:/games/LOTF2/LOTF2.exe -dx12", 90000)
        fake_proc(r, 300, "xalia.exe", "C:/windows/xalia.exe", 10)
        fake_proc(r, 400, "services.exe", "C:/windows/system32/services.exe", 20)
        fake_proc(r, 500, "bash", "bash", 99999, env=False)

    def tearDown(self):
        self.tmp.cleanup()

    def test_picks_game_and_names_it_by_exe(self):
        pid, tree = processes.find_game_pids(self.tmp.name)
        self.assertEqual(pid, 200)
        self.assertEqual(tree, {100, 200, 300, 400})
        self.assertEqual(processes.game_display_name(200, self.tmp.name), "LOTF2.exe")

    def test_proton_helper_with_tool_appid_is_not_the_game(self):
        r = self.tmp.name
        fake_proc(r, 600, "d3ddriverquery64.exe", "C:/windows/system32/d3ddriverquery64.exe", 500000)
        (Path(r) / "600" / "environ").write_bytes(b"STEAM_COMPAT_APP_ID=4628710\0")
        pid, tree = processes.find_game_pids(self.tmp.name, is_tool=lambda a: a == "4628710")
        self.assertEqual(pid, 200)
        self.assertIn(600, tree)
        self.assertIn(200, tree)
        # o nome também está em WINE_NOISE: ruído mesmo com AppID de jogo
        pid, _t = processes.find_game_pids(self.tmp.name, is_tool=lambda a: False)
        self.assertEqual(pid, 200)

    def test_tool_appid_filter_alone(self):
        r = self.tmp.name
        fake_proc(r, 700, "Helper", "Z:/x/helper.exe", 500000)
        (Path(r) / "700" / "environ").write_bytes(b"STEAM_COMPAT_APP_ID=4628710\0")
        self.assertEqual(processes.find_game_pids(r, is_tool=lambda a: False)[0], 700)
        pid, tree = processes.find_game_pids(r, is_tool=lambda a: a == "4628710")
        self.assertEqual(pid, 200)
        self.assertIn(700, tree)

    def test_launcher_and_helpers_are_never_the_game(self):
        import shutil
        shutil.rmtree(Path(self.tmp.name) / "200")
        pid, _tree = processes.find_game_pids(self.tmp.name)
        self.assertIsNone(pid)  # sobra só srt-bwrap, xalia.exe e services.exe

    def test_summary_uses_longest_detected_name(self):
        s = Session(collectors=[])
        s.game_seen.update({"LOTF2.exe": 360, "xalia.exe": 5})
        s.game_name = "xalia.exe"
        self.assertEqual(s.main_game_name(), "LOTF2.exe")

    def test_game_values_cleared_when_game_goes_away(self):
        s = Session(collectors=[])
        c = processes.GameProcessCollector(s)
        c.setup()
        s.sample("game", {"cpu_pct": 1443.0})
        c.prev = (0, 0, 12245)
        s.game_pid = None
        c.tick()
        self.assertNotIn("game", s.latest)


class NoLogWarningTest(unittest.TestCase):
    def _collector(self, tmp, **th):
        s = Session(context={"mangohud_dir": str(Path(tmp) / "a" / "mangologs")}, thresholds=Thresholds(**th),
                    base_dir=tmp, collectors=[])
        c = frames.FrametimeCollector(s)
        c.setup()
        return s, c

    def _nolog(self, s):
        return [e for e in s.events if "MangoHud não gravou" in str(e)]

    def test_setup_creates_missing_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._collector(tmp)
            self.assertTrue((Path(tmp) / "a" / "mangologs").is_dir())

    def test_warns_once_when_game_runs_without_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, c = self._collector(tmp, nolog_warn_s=0.0)
            s.game_pid = 123
            for _ in range(4):
                c.tick()
                time.sleep(0.01)
            self.assertEqual(len(self._nolog(s)), 1)

    def test_no_warning_before_threshold_or_without_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, c = self._collector(tmp, nolog_warn_s=0.0)
            for _ in range(3):
                c.tick()
                time.sleep(0.01)
            self.assertEqual(self._nolog(s), [])
            s2, c2 = self._collector(tmp)  # limiar padrão de 30 s
            s2.game_pid = 123
            c2.tick()
            c2.tick()
            self.assertEqual(self._nolog(s2), [])


class RecommendationTest(unittest.TestCase):
    def test_external_ignores_session_processes(self):
        from gpm.diag import rules
        ev = [{"src": "proc", "level": "warn", "msg": "processos fora do jogo usando CPU: x", "mono": 1,
               "data": {"top": [["steamwebhelper", 35.0], ["Xorg", 12.0]]}},
              {"src": "proc", "level": "warn", "msg": "processos fora do jogo usando CPU: x", "mono": 2,
               "data": {"top": [["steamwebhelper", 31.0], ["gnome-shell", 4.5]]}}]
        recs = [r for r in rules.build_recommendations(ev) if "externos" in r["title"]]
        self.assertEqual(len(recs), 1)
        self.assertIn("steamwebhelper", recs[0]["title"])
        self.assertNotIn("Xorg", recs[0]["title"])
        self.assertNotIn("gnome-shell", recs[0]["title"])


    def _ext(self, *tops):
        return [{"src": "proc", "level": "warn", "msg": "processos fora do jogo usando CPU: x", "mono": i,
                 "data": {"top": [list(t) for t in top]}} for i, top in enumerate(tops)]

    def test_steam_not_recommended_to_close(self):
        from gpm.diag import rules
        ev = self._ext([("steam", 98.0), ("steamwebhelper", 40.0)])
        recs = [r for r in rules.build_recommendations(ev) if "externos" in r["title"]]
        self.assertEqual(len(recs), 1)
        nomes = recs[0]["title"].split("(")[1].rstrip(")").split(", ")
        self.assertEqual(nomes, ["steamwebhelper"])
        self.assertIn("aba Ajustes → Segundo plano", recs[0]["action"])
        self.assertIn("Steam durante a gameplay", recs[0]["action"])

    def test_only_steam_gives_no_external_recommendation(self):
        from gpm.diag import rules
        ev = self._ext([("steam", 98.0)])
        self.assertEqual([r for r in rules.build_recommendations(ev) if "externos" in r["title"]], [])

    def test_fossilize_action_mentions_shader_processing(self):
        from gpm.diag import rules
        ev = self._ext([("fossilize_repla", 60.0)])
        recs = [r for r in rules.build_recommendations(ev) if "externos" in r["title"]]
        self.assertEqual(len(recs), 1)
        self.assertIn("processamento de shaders", recs[0]["action"])


class LaunchRulesAndSummaryTest(unittest.TestCase):
    def test_ntsync_rule_uses_launch_when_present(self):
        from gpm.diag import rules
        snap = {"ntsync": False}
        prof = {"proton_ntsync": True}
        sem = {"env": {"DXVK_HUD": "fps"}}  # PROTON_USE_NTSYNC ausente no processo
        self.assertEqual([r for r in rules.build_recommendations([], snap, prof, sem) if "NTSYNC" in r["title"]], [])
        com = {"env": {"PROTON_USE_NTSYNC": "1"}}
        self.assertEqual(len([r for r in rules.build_recommendations([], snap, {}, com) if "NTSYNC" in r["title"]]), 1)
        # sem launch, o perfil continua valendo
        self.assertEqual(len([r for r in rules.build_recommendations([], snap, prof) if "NTSYNC" in r["title"]]), 1)

    def _info(self, **kw):
        info = {"appid": "1501750", "found": True, "options": "FAKE=1 gamemoderun %command%", "options_mtime": 1.0,
                "has_command": True, "parse_error": False,
                "rows": [{"name": "A", "cmd": "1", "proc": "1", "status": "aplicada"},
                         {"name": "B", "cmd": "x", "proc": None, "status": "nao_chegou"},
                         {"name": "C|D", "cmd": "1", "proc": "2", "status": "diferente"},
                         {"name": "WINEDLLOVERRIDES", "cmd": "a", "proc": "b;a", "status": "aplicada",
                          "note": "o Proton/runtime acrescentou valores"}],
                "wrappers": [{"name": "gamemoderun", "status": "confirmado", "evidence": "libgamemodeauto no LD_PRELOAD"},
                             {"name": "obs-gamecapture", "status": "nao_verificavel", "evidence": ""}],
                "external": {"DXVK_HUD": "fps"}, "env": {}}
        info.update(kw)
        return info

    def test_summary_table(self):
        s = Session(collectors=[])
        s.launch_info = self._info(options_end="OUTRO=2 %command%")
        from gpm.diag import report
        text = report.build_summary(s)
        for needle in ("## Configuração efetiva do jogo", "- AppID: 1501750", "✓ aplicada", "✗ não chegou", "≠ diferente",
                       "(o Proton/runtime acrescentou valores)", "C\\|D", "✓ confirmado", "– não verificável",
                       "DXVK_HUD=fps", "mudou durante a gravação", "pode demorar a gravar"):
            self.assertIn(needle, text)

    def test_summary_active_tweaks_line(self):
        from gpm.diag import report
        s = Session(collectors=[])
        self.assertNotIn("Ajustes ativos", report.build_summary(s))
        s.snapshot_start = {"tweaks": {"thermald": {"mode": "padrao", "persist": None},
                                       "thp": {"enabled": "madvise", "defrag": "madvise", "persist": False}}}
        self.assertNotIn("Ajustes ativos", report.build_summary(s))
        s.snapshot_start = {"tweaks": {"thermald": {"mode": "no-adaptive", "persist": "run"},
                                       "thp": {"enabled": "madvise", "defrag": "defer", "persist": True}}}
        lines = report.build_summary(s).splitlines()
        i = next(k for k, ln in enumerate(lines) if ln.startswith("- Jogo detectado"))
        self.assertEqual(lines[i + 1], "- Ajustes ativos: thermald sem --adaptive (até reiniciar); "
                                       "THP enabled=madvise defrag=defer (permanente)")
        s.snapshot_start = {"tweaks": None}
        self.assertNotIn("Ajustes ativos", report.build_summary(s))

    def test_summary_without_command_token_and_not_found(self):
        from gpm.diag import report
        s = Session(collectors=[])
        s.launch_info = self._info(has_command=False, rows=[], wrappers=[], options="-windowed")
        text = report.build_summary(s)
        self.assertIn("O comando não tem %command%", text)
        self.assertNotIn("| Item |", text)
        s.launch_info = self._info(found=False, rows=[], wrappers=[], options=None, env={"DXVK_HUD": "fps"})
        text = report.build_summary(s)
        self.assertIn("Comando da Steam não encontrado para o AppID 1501750", text)
        self.assertIn("Variáveis relevantes no processo: DXVK_HUD=fps", text)

    def test_summary_no_options(self):
        from gpm.diag import report
        s = Session(collectors=[])
        s.launch_info = self._info(has_command=None, no_options=True, rows=[], wrappers=[], options="",
                                   external={"DXVK_HUD": "fps"})
        text = report.build_summary(s)
        self.assertIn("- O jogo não tem opções de inicialização na Steam.", text)
        self.assertNotIn("O comando não tem %command%", text)
        self.assertNotIn("| Item |", text)
        self.assertIn("DXVK_HUD=fps", text)

    def test_detector_no_options_emits_only_info(self):
        from unittest import mock
        s = Session(collectors=[])
        info = self._info(has_command=None, no_options=True, rows=[], wrappers=[], options="", external={})
        det = processes.GameDetector(s)
        with mock.patch.object(processes.launch, "capture", return_value=info), \
                mock.patch.object(processes, "find_game_pids", return_value=(5, {5})), \
                mock.patch.object(processes, "game_display_name", return_value="g.exe"):
            det.tick()
        msgs = [e["msg"] for e in s.events]
        self.assertIn("o jogo não tem opções de inicialização na Steam", msgs)
        self.assertFalse(any("%command%" in m for m in msgs))
        self.assertFalse(any(e["level"] == "warn" for e in s.events))

    def test_stop_writes_launch_json_without_full_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Session(base_dir=tmp, collectors=[])
            s.start()
            s.launch_info = self._info()  # sem AppID de verdade no localconfig: não há options_end
            s.launch_info["appid"] = None
            s.stop()
            data = json.loads((s.dir / "launch.json").read_text())
            self.assertEqual(data["appid"], None)
            self.assertIn("launch", s.snapshot_end)

    def test_detector_captures_and_emits_once_per_appid(self):
        from unittest import mock
        s = Session(collectors=[])
        info = self._info()
        det = processes.GameDetector(s)
        with mock.patch.object(processes.launch, "capture", return_value=info), \
                mock.patch.object(processes, "find_game_pids", return_value=(5, {5})), \
                mock.patch.object(processes, "game_display_name", return_value="LOTF2.exe"):
            det.tick()
            s.game_pid = None
            det.tick()  # novo pid do mesmo AppID: não repete os eventos
        self.assertIs(s.launch_info, info)
        msgs = [e["msg"] for e in s.events]
        self.assertEqual(sum("configuração efetiva" in m for m in msgs), 1)
        self.assertIn("configuração efetiva: 2 aplicadas, 1 não chegaram, 1 diferentes · wrappers confirmados: gamemoderun", msgs)
        self.assertEqual(sum("está no comando da Steam" in m for m in msgs), 2)

    def test_detector_survives_capture_failure(self):
        from unittest import mock
        s = Session(collectors=[])
        det = processes.GameDetector(s)
        with mock.patch.object(processes.launch, "capture", side_effect=RuntimeError("x")), \
                mock.patch.object(processes, "find_game_pids", return_value=(5, {5})), \
                mock.patch.object(processes, "game_display_name", return_value="g.exe"):
            det.tick()
        self.assertIsNone(s.launch_info)
        self.assertEqual(s.game_pid, 5)


class CpuFreqTest(unittest.TestCase):
    def _run(self, steps):
        """steps: lista de {core: (jiffies_busy_delta, mhz)}; cada passo é um tick. Retorna (session, eventos freqdrop)."""
        from unittest import mock
        state = {"busy": {}, "total": 0, "freq": {}}
        s = Session(collectors=[])
        cores = sorted(steps[0])

        def fake_read(path, default=""):
            if path == "/proc/stat":
                lines = []
                tot_b = 0
                for c in cores:
                    b = state["busy"].get(c, 0)
                    tot_b += b
                    lines.append(f"{c} {b} 0 0 {state['total'] - b} 0 0 0 0")
                lines.insert(0, f"cpu {tot_b} 0 0 {state['total'] * len(cores) - tot_b} 0 0 0 0")
                return "\n".join(lines)
            for c in cores:
                if path == f"/sys/devices/system/cpu/{c}/cpufreq/scaling_cur_freq":
                    return str(int(state["freq"][c] * 1000))
            return default

        with mock.patch.object(system, "read", fake_read), mock.patch.object(system.glob, "glob", lambda _p: []):
            state["total"] = 0
            c = system.CpuCollector(s)
            c.setup()
            for step in steps:
                state["total"] += 100
                for core, (busy, mhz) in step.items():
                    state["busy"][core] = state["busy"].get(core, 0) + busy
                    state["freq"][core] = mhz
                c.tick()
        drops = [e for e in s.events if "queda de frequência" in e["msg"]]
        return s, drops

    def test_max_and_busy_mhz(self):
        s, _ = self._run([{"cpu0": (0, 800), "cpu1": (50, 5000), "cpu2": (100, 3000)}])
        v = s.latest["cpu"]
        self.assertEqual(v["max_mhz"], 5000)
        self.assertEqual(v["busy_mhz"], 3000)
        self.assertEqual(v["max_core"], "cpu2")
        self.assertIn("mean_mhz", v)

    def test_stable_busy_core_with_idle_slow_cores_no_warning(self):
        steps = [{"cpu0": (100, 4000), "cpu1": (0, 800), "cpu2": (0, 800)}] * 30
        _, drops = self._run(steps)
        self.assertEqual(drops, [])

    def test_busy_core_dropping_warns_once(self):
        steps = [{"cpu0": (100, 4000), "cpu1": (0, 800)}] * 10 + [{"cpu0": (100, 2000), "cpu1": (0, 800)}] * 10
        _, drops = self._run(steps)
        self.assertEqual(len(drops), 1)
        self.assertIn("cpu0", drops[0]["msg"])


class LauncherExcludedTest(unittest.TestCase):
    """O lançador do jogo (LOTF2.exe) tem o AppID no ambiente e não conta como processo externo."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        fake_proc(self.root, 10, "LOTF2.exe", "Z:/g/LOTF2.exe", 0)
        fake_proc(self.root, 11, "steamwebhelper", "steamwebhelper", 0, env=False)
        self.s = Session(collectors=[])
        self.c = processes.ExternalProcessCollector(self.s)
        self.c.setup()
        self.c.proc_root = self.root

    def tearDown(self):
        self.tmp.cleanup()

    def _tick(self, ticks):
        import time as _t
        for pid in (10, 11, 12, 13):
            if (Path(self.root) / str(pid)).exists():
                text = (Path(self.root) / str(pid) / "stat").read_text()
                comm = text[text.index("(") + 1:text.rindex(")")]
                (Path(self.root) / str(pid) / "stat").write_text(
                    f"{pid} ({comm}) S 1 0 0 0 0 0 0 0 0 0 {ticks} 0 0 0 20 0 3 0 0 0 0")
        self.c.prev_t = _t.monotonic() - 1.0
        self.c.tick()

    def test_launcher_not_in_external_warning_but_webhelper_is(self):
        self._tick(0)
        self._tick(90)
        warns = [e for e in self.s.events if "fora do jogo" in e["msg"]]
        self.assertEqual(len(warns), 1)
        nomes = [n for n, _p in warns[0]["data"]["top"]]
        self.assertEqual(nomes, ["steamwebhelper"])
        self.assertEqual(self.c._steam_game, {10: True, 11: False})

    def test_steam_columns_sum_webhelpers_and_zero_when_idle(self):
        fake_proc(self.root, 12, "steamwebhelper", "steamwebhelper", 0, env=False)
        fake_proc(self.root, 13, "steam", "steam", 0, env=False)
        self._tick(0)
        self._tick(50)
        v = self.s.latest["proc"]
        self.assertEqual(v["steamweb_pct"], 100.0)   # 2 x 50 ticks (CLK_TCK=100) em 1 s
        self.assertEqual(v["steam_pct"], 50.0)
        self._tick(50)   # ninguém usou CPU
        v = self.s.latest["proc"]
        self.assertEqual((v["steamweb_pct"], v["steam_pct"]), (0, 0))

    def test_cache_drops_vanished_pid(self):
        import shutil
        self._tick(0)
        self._tick(90)
        self.assertIn(10, self.c._steam_game)
        shutil.rmtree(Path(self.root) / "10")
        self._tick(180)
        self.assertNotIn(10, self.c._steam_game)

    def test_recommendation_ignores_game_names(self):
        from gpm.diag import rules
        ev = [{"src": "proc", "level": "warn", "msg": "processos fora do jogo usando CPU: x", "mono": 1,
               "data": {"top": [["LOTF2-Win64-Shipping.exe", 60.0]]}}]
        recs = lambda **kw: [r for r in rules.build_recommendations(ev, **kw) if "externos" in r["title"]]  # noqa: E731
        self.assertEqual(len(recs()), 1)
        self.assertEqual(recs(game_names={"lotf2-win64-shipping.exe"}), [])
        self.assertEqual(recs(game_names={"LOTF2-Win64-Shipping.exe"}), [])


def fake_sysfs(root, mmio=None, msr=None, temp=None, pkg_throttle=None, core_throttle=None):
    """Monta um /sys falso. mmio/msr: lista de (nome, µW) na ordem dos constraints."""
    root = Path(root)
    for dom, cons in (("intel-rapl-mmio:0", mmio), ("intel-rapl:0", msr)):
        for n, (name, uw) in enumerate(cons or []):
            d = root / "class/powercap" / dom
            d.mkdir(parents=True, exist_ok=True)
            (d / f"constraint_{n}_name").write_text(name + "\n")
            (d / f"constraint_{n}_power_limit_uw").write_text(f"{uw}\n")
    if temp is not None:
        h = root / "class/hwmon/hwmon3"
        h.mkdir(parents=True, exist_ok=True)
        (h / "name").write_text("coretemp\n")
        (h / "temp1_label").write_text("Core 0\n")
        (h / "temp1_input").write_text("30000\n")
        (h / "temp2_label").write_text("Package id 0\n")
        (h / "temp2_input").write_text(f"{temp}\n")
    for i, (pkg, core) in enumerate(zip(pkg_throttle or [], core_throttle or [])):
        d = root / f"devices/system/cpu/cpu{i}/thermal_throttle"
        d.mkdir(parents=True, exist_ok=True)
        if i == 0 and pkg is not None:
            (d / "package_throttle_count").write_text(f"{pkg}\n")
        (d / "core_throttle_count").write_text(f"{core}\n")


class RaplReadTest(unittest.TestCase):
    def test_names_in_any_order_and_microwatts(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_sysfs(tmp, mmio=[("short_term", 64000000), ("long_term", 45000000)],
                       msr=[("long_term", 200000000), ("short_term", 200000000)])
            self.assertEqual(system.read_rapl("intel-rapl-mmio:0", tmp), {"pl1_w": 45.0, "pl2_w": 64.0})
            self.assertEqual(system.read_rapl("intel-rapl:0", tmp), {"pl1_w": 200.0, "pl2_w": 200.0})
            self.assertIsNone(system.read_rapl("intel-rapl:1", tmp))

    def test_coretemp_prefers_package_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_sysfs(tmp, temp=76000)
            self.assertEqual(system.read_milli_c(system.find_coretemp(tmp)), 76.0)


class CpuPowerCollectorTest(unittest.TestCase):
    def _make(self, tmp, **kw):
        fake_sysfs(tmp, **kw)
        c = system.CpuPowerCollector(Session(collectors=[]))
        c.root = tmp
        c.setup()
        return c

    @staticmethod
    def _set_pl1(tmp, watts):
        (Path(tmp) / "class/powercap/intel-rapl-mmio:0/constraint_0_power_limit_uw").write_text(f"{int(watts * 1e6)}\n")

    def _kinds(self, c):
        return [e["data"].get("kind") for e in c.session.events if e["level"] == "warn"]

    def test_pl1_warns_on_big_drop_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._make(tmp, mmio=[("long_term", 45000000), ("short_term", 64000000)])
            c.tick()
            self._set_pl1(tmp, 42)
            c.tick()
            self.assertEqual(self._kinds(c), [])
            self._set_pl1(tmp, 25)
            c.tick()
            self.assertEqual(self._kinds(c), ["pl1"])
            self.assertIn("de 45 W para 25 W", c.session.events[-1]["msg"])
            self.assertEqual(c.session.latest["cpupower"]["pl1_w"], 25.0)

    def test_pl1_text_groups_by_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._make(tmp, mmio=[("long_term", 45000000), ("short_term", 64000000)])
            c.tick()
            self._set_pl1(tmp, 38)
            c.tick()
            a = c.session.events[-1]["msg"]
            self._set_pl1(tmp, 27)
            c._last_warn.clear()
            c.tick()
            b = c.session.events[-1]["msg"]
            self.assertNotEqual(a, b)
            self.assertEqual(report.warn_group_key(a), report.warn_group_key(b))

    def test_pl1_custom_mode_is_info(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._make(tmp, mmio=[("long_term", 45000000), ("short_term", 64000000)])
            c.session.snapshot_start = {"tweaks": {"thermald": {"mode": "custom"}}}
            c.tick()
            self._set_pl1(tmp, 30)
            c.tick()
            ev = c.session.events[-1]
            self.assertEqual((ev["level"], ev["data"]["kind"]), ("info", "pl1_custom"))
            self.assertIn("meio-termo", ev["msg"])
            self.assertEqual(self._kinds(c), [])

    def test_throttle_warns_only_after_three_ticks(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._make(tmp, temp=90000, pkg_throttle=[0], core_throttle=[0])
            pkg = Path(tmp) / "devices/system/cpu/cpu0/thermal_throttle/package_throttle_count"
            for n in (5, 10):
                pkg.write_text(f"{n}\n")
                c.tick()
            self.assertEqual(self._kinds(c), [])
            pkg.write_text("15\n")
            c.tick()
            self.assertEqual(self._kinds(c), ["throttle"])
            self.assertIn("pacote a 90°C", c.session.events[-1]["msg"])

    def test_throttle_streak_resets_without_increase(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._make(tmp, pkg_throttle=[0], core_throttle=[0])
            pkg = Path(tmp) / "devices/system/cpu/cpu0/thermal_throttle/package_throttle_count"
            for n in (1, 2, 2, 3, 4):
                pkg.write_text(f"{n}\n")
                c.tick()
            self.assertEqual(self._kinds(c), [])

    def test_setup_without_sources_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = system.CpuPowerCollector(Session(collectors=[]))
            c.root = tmp
            with self.assertRaises(RuntimeError):
                c.setup()


class CpuPowerSnapshotTest(unittest.TestCase):
    def test_thermald_active_and_adaptive(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            fake_sysfs(tmp, mmio=[("long_term", 45000000), ("short_term", 64000000)])
            cpu0 = Path(tmp) / "devices/system/cpu/cpu0/cpufreq"
            cpu0.mkdir(parents=True)
            (cpu0 / "cpuinfo_max_freq").write_text("4900000\n")

            def fake_run(cmd, timeout=5):
                return "active\n" if "is-active" in cmd else "{ path=/usr/sbin/thermald ; argv[]=/usr/sbin/thermald --systemd --dbus-enable --adaptive ; }\n"

            with mock.patch.object(snapshot.shutil, "which", return_value="/bin/systemctl"), \
                    mock.patch.object(snapshot, "_run", fake_run):
                cp = snapshot.cpu_power_snapshot(tmp, cpuinfo=self._cpuinfo(tmp, "GenuineIntel"))
        self.assertEqual(cp["thermald"], {"active": True, "adaptive": True})
        self.assertEqual(cp["cpu_vendor"], "intel")
        self.assertEqual(cp["rapl_mmio"], {"pl1_w": 45.0, "pl2_w": 64.0})
        self.assertIsNone(cp["rapl_msr"])
        self.assertEqual(cp["max_mhz"], 4900)

    @staticmethod
    def _cpuinfo(tmp, vendor):
        path = os.path.join(tmp, "cpuinfo")
        with open(path, "w") as fh:
            fh.write(f"processor\t: 0\nvendor_id\t: {vendor}\n")
        return path

    def test_amd_has_no_thermald_and_no_systemctl_call(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(snapshot.shutil, "which", return_value="/bin/systemctl"), \
                mock.patch.object(snapshot, "_run", side_effect=AssertionError("systemctl chamado")):
            cp = snapshot.cpu_power_snapshot(tmp, cpuinfo=self._cpuinfo(tmp, "AuthenticAMD"))
        self.assertIsNone(cp["thermald"])
        self.assertEqual(cp["cpu_vendor"], "amd")

    def test_no_systemctl(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(snapshot.shutil, "which", return_value=None):
            cp = snapshot.cpu_power_snapshot(tmp)
        self.assertIsNone(cp["thermald"])
        self.assertIsNone(cp["max_mhz"])


class CpuStuckRuleTest(unittest.TestCase):
    @staticmethod
    def _rec(p50=2100, busy=64, thermald=None, events=()):
        from gpm.diag import rules
        snap = {"cpu_power": {"thermald": thermald, "max_mhz": 4900}}
        cf = {"gameplay_max_mhz_p50": p50, "max_mhz": 4900, "gpu_busy_p50": busy}
        return [r for r in rules.build_recommendations(list(events), snap, cpu_freq=cf) if "CPU presa" in r["title"]]

    def test_fires_and_action_depends_on_thermald(self):
        r = self._rec(thermald={"active": True, "adaptive": True})
        self.assertEqual(len(r), 1)
        self.assertIn("~2.1 GHz", r[0]["title"])
        self.assertIn("4.9 GHz", r[0]["title"])
        self.assertIn("thermald parado", r[0]["action"])
        r = self._rec(thermald={"active": False, "adaptive": False})
        self.assertIn("modo de desempenho", r[0]["action"])
        self.assertIn("modo de desempenho", self._rec()[0]["action"])

    def test_does_not_fire(self):
        self.assertEqual(self._rec(busy=95), [])
        self.assertEqual(self._rec(p50=4000), [])

    def test_why_counts_pl1_and_throttle_warns(self):
        ev = [{"src": "cpupower", "level": "warn", "msg": "x", "mono": 1, "data": {"kind": "pl1"}},
              {"src": "cpupower", "level": "warn", "msg": "y", "mono": 2, "data": {"kind": "throttle"}}]
        why = self._rec(events=ev)[0]["why"]
        self.assertIn("PL1 baixou durante a sessão (1 avisos)", why)
        self.assertIn("PROCHOT) 1 vezes", why)

    def test_cpu_freq_stats_alignment(self):
        from gpm.diag import report
        rings = {"game": [(i * 0.25, {"cpu_pct": 150}) for i in range(40)],
                 "cpu": [(i * 1.0, {"max_mhz": 2100}) for i in range(12)],
                 "gpu": [(i * 0.25, {"busy": 60}) for i in range(40)]}
        st = report.cpu_freq_stats(rings, 4900)
        self.assertEqual(st, {"gameplay_max_mhz_p50": 2100, "max_mhz": 4900, "gpu_busy_p50": 60})
        self.assertIsNone(report.cpu_freq_stats({"game": rings["game"][:10], "cpu": rings["cpu"]}, 4900))


class SteamCpuTest(unittest.TestCase):
    @staticmethod
    def _rings(n_proc=20, web=lambda i: float(i)):
        return {"game": [(i * 1.0, {"cpu_pct": 150}) for i in range(n_proc)],
                "proc": [(i * 1.0, {"steamweb_pct": web(i), "steam_pct": 2.0}) for i in range(n_proc)]}

    def test_stats_values(self):
        from gpm.diag import report
        st = report.steam_cpu_stats(self._rings())
        self.assertEqual(st["n"], 20)
        self.assertAlmostEqual(st["web_avg"], 9.5)
        self.assertEqual(st["web_p95"], 18)
        self.assertEqual(st["web_max"], 19)
        self.assertEqual(st["steam_avg"], 2.0)

    def test_only_near_gameplay(self):
        from gpm.diag import report
        r = self._rings()
        r["proc"] += [(100.0 + i, {"steamweb_pct": 99.0, "steam_pct": 99.0}) for i in range(20)]  # fora da gameplay
        st = report.steam_cpu_stats(r)
        self.assertEqual(st["n"], 20)
        self.assertEqual(st["web_max"], 19)
        r["game"] = [(t, {"cpu_pct": 50}) for t, _v in r["game"]]   # sem gameplay
        self.assertIsNone(report.steam_cpu_stats(r))

    def test_none_with_few_samples(self):
        from gpm.diag import report
        self.assertIsNone(report.steam_cpu_stats(self._rings(n_proc=9)))

    def test_summary_line(self):
        from gpm.diag import report
        s = Session(collectors=[])
        for src, rows in self._rings(web=lambda i: 10.0).items():
            for t, v in rows:
                s.rings.setdefault(src, deque()).append((t, v))
        s.detector = frametimes.StutterDetector()
        for i in range(100):
            s.detector.feed(1000.0 + i * 0.0167, 16.7)
        text = report.build_summary(s)
        self.assertIn("- Steam durante a gameplay: steamwebhelper média 10%, p95 10%, pico 10% · steam média 2% "
                      "(100% = 1 núcleo, 20 amostras)", text)
        s.rings.pop("proc")
        self.assertNotIn("Steam durante a gameplay", report.build_summary(s))


class Pl1LimitTest(unittest.TestCase):
    @staticmethod
    def _cp(mmio=None, msr=None, thermald=None):
        d = lambda pl1, mx: {"pl1_w": pl1, "pl2_w": 64.0, **({"pl1_max_w": mx} if mx else {})}  # noqa: E731
        return {"rapl_mmio": d(*mmio) if mmio else None, "rapl_msr": d(*msr) if msr else None,
                "thermald": thermald, "max_mhz": 4900}

    def test_read_rapl_max(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_sysfs(tmp, mmio=[("long_term", 20000000), ("short_term", 64000000)])
            base = Path(tmp) / "class/powercap/intel-rapl-mmio:0"
            self.assertEqual(system.read_rapl("intel-rapl-mmio:0", tmp), {"pl1_w": 20.0, "pl2_w": 64.0})
            (base / "constraint_0_max_power_uw").write_text("45000000\n")
            (base / "constraint_1_max_power_uw").write_text("64000000\n")   # o short_term não ganha máximo
            self.assertEqual(system.read_rapl("intel-rapl-mmio:0", tmp),
                             {"pl1_w": 20.0, "pl2_w": 64.0, "pl1_max_w": 45.0})
            (base / "constraint_0_max_power_uw").write_text("0\n")
            self.assertNotIn("pl1_max_w", system.read_rapl("intel-rapl-mmio:0", tmp))

    def test_collector_does_not_record_max(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_sysfs(tmp, mmio=[("long_term", 20000000), ("short_term", 64000000)])
            (Path(tmp) / "class/powercap/intel-rapl-mmio:0/constraint_0_max_power_uw").write_text("45000000\n")
            c = system.CpuPowerCollector(Session(collectors=[]))
            c.root = tmp
            c.setup()
            c.tick()
            self.assertEqual(c.session.latest["cpupower"]["pl1_w"], 20.0)
            self.assertNotIn("pl1_max_w", c.session.latest["cpupower"])

    def test_pl1_limit(self):
        from gpm.diag import rules
        self.assertEqual(rules.pl1_limit(self._cp((20.0, 45.0), (55.0, 45.0))),
                         {"effective_w": 20.0, "max_w": 45.0, "low": True})
        r = rules.pl1_limit(self._cp((45.0, 45.0), (200.0, 45.0)))
        self.assertEqual((r["effective_w"], r["low"]), (45.0, False))
        self.assertIsNone(rules.pl1_limit(self._cp((20.0, None), (55.0, None))))
        self.assertIsNone(rules.pl1_limit(None))
        r = rules.pl1_limit(self._cp(mmio=(20.0, 45.0)))
        self.assertEqual((r["effective_w"], r["max_w"], r["low"]), (20.0, 45.0, True))

    def _recs(self, cp, stuck=True):
        from gpm.diag import rules
        cf = {"gameplay_max_mhz_p50": 2100 if stuck else 4500, "max_mhz": 4900, "gpu_busy_p50": 64}
        return rules.build_recommendations([], {"cpu_power": cp}, cpu_freq=cf)

    def test_stuck_rule_amd(self):
        recs = self._recs({"cpu_vendor": "amd", "thermald": None})
        self.assertEqual(len(recs), 1)
        self.assertIn("Tctl", recs[0]["why"])
        self.assertNotIn("thermald", recs[0]["why"])
        self.assertNotIn("notebook", recs[0]["why"])
        self.assertIn("EPP", recs[0]["action"])

    def test_stuck_rule_without_vendor_keeps_text(self):
        recs = self._recs({"thermald": None})
        self.assertIn("notebook", recs[0]["why"])
        self.assertNotIn("Tctl", recs[0]["why"])

    def test_stuck_rule_with_low_pl1(self):
        recs = self._recs(self._cp((20.0, 45.0), (55.0, 45.0), {"active": True, "adaptive": True}))
        self.assertEqual(len(recs), 1)
        self.assertIn("CPU presa", recs[0]["title"])
        self.assertTrue(recs[0]["why"].startswith("O FPS fica limitado pela CPU. O limite de potência da CPU (PL1)"))
        self.assertIn("20 W", recs[0]["why"])
        self.assertIn("45 W", recs[0]["why"])
        self.assertIn("PL1 no máximo", recs[0]["action"])
        self.assertIn("--adaptive também pode baixar o PL1", recs[0]["action"])
        recs = self._recs(self._cp((20.0, 45.0), (55.0, 45.0), {"active": True, "adaptive": False}))
        self.assertNotIn("--adaptive", recs[0]["action"])

    def test_own_recommendation_when_not_stuck(self):
        recs = self._recs(self._cp((20.0, 45.0), (55.0, 45.0)), stuck=False)
        self.assertEqual([r["title"] for r in recs], ["Limite de potência da CPU abaixo do máximo (PL1 20 W de 45 W)"])
        self.assertIn("PL1 no máximo", recs[0]["action"])
        self.assertIn("perdem FPS", recs[0]["why"])
        self.assertEqual(self._recs(self._cp((45.0, 45.0), (200.0, 45.0)), stuck=False), [])

    def test_never_both(self):
        for stuck in (True, False):
            recs = self._recs(self._cp((20.0, 45.0), (55.0, 45.0)), stuck=stuck)
            self.assertEqual(sum(1 for r in recs if "PL1" in r["title"] or "CPU presa" in r["title"]), 1)

    def test_summary_line(self):
        from gpm.diag import report
        s = Session(collectors=[])
        self.assertNotIn("PL1", report.build_summary(s))
        s.snapshot_start = {"cpu_power": self._cp((20.0, 45.0), (55.0, 45.0))}
        lines = report.build_summary(s).splitlines()
        i = next(k for k, ln in enumerate(lines) if ln.startswith("- Jogo detectado"))
        self.assertEqual(lines[i + 1], "- Limite de potência da CPU (PL1): 20 W (máximo 45 W) — abaixo do máximo")
        s.snapshot_start = {"cpu_power": self._cp((45.0, 45.0), (200.0, 45.0)),
                            "tweaks": {"thermald": {"mode": "stopped", "persist": "run"}, "thp": {}}}
        lines = report.build_summary(s).splitlines()
        self.assertTrue(lines[i + 1].startswith("- Ajustes ativos"))
        self.assertEqual(lines[i + 2], "- Limite de potência da CPU (PL1): 45 W (máximo 45 W)")


def _stutter(detail, cause="memória"):
    return {"src": "frames", "level": "stutter", "msg": "x", "mono": 1,
            "data": {"causes": [{"cause": cause, "score": 0.6, "detail": detail}]}}


class MemoryRuleTest(unittest.TestCase):
    @staticmethod
    def _titles(events, snap=None, mem=None):
        from gpm.diag import rules
        return {r["title"]: r for r in rules.build_recommendations(events, snap or {}, mem_stats=mem)}

    FOLGADA = {"min_avail_mb": 19 * 1024, "total_mb": 32 * 1024, "swap_activity": False}

    def test_major_faults_with_free_ram(self):
        t = self._titles([_stutter("major faults +3.2k/s")] * 3, mem=self.FOLGADA)
        self.assertNotIn("Pressão de memória", t)
        self.assertIn("Leituras dos arquivos do jogo durante o jogo (major faults)", t)

    def test_compaction_depends_on_defrag(self):
        ev = [_stutter("major faults 900/s; compaction/allocation stall")] * 2
        t = self._titles(ev, {"thp": {"defrag": "defer+madvise"}}, self.FOLGADA)
        r = t["Stalls de compactação de memória (com RAM sobrando)"]
        self.assertIn("echo defer | sudo tee", r["action"])
        self.assertIn("2 stutters", r["why"])
        self.assertIn("19 GB", r["why"])
        self.assertIn("Leituras dos arquivos do jogo durante o jogo (major faults)", t)
        t = self._titles(ev, {"thp": {"defrag": "defer"}}, self.FOLGADA)
        self.assertIn("já está em defer", t["Stalls de compactação de memória (com RAM sobrando)"]["action"])

    def test_low_ram_and_no_stats_keep_old_behaviour(self):
        ev = [_stutter("major faults +3.2k/s")] * 3
        self.assertIn("Pressão de memória", self._titles(ev, mem={"min_avail_mb": 500, "total_mb": 32768,
                                                                    "swap_activity": False}))
        t = self._titles(ev, mem=None)
        self.assertIn("Pressão de memória", t)
        self.assertNotIn("Leituras dos arquivos do jogo durante o jogo (major faults)", t)

    def test_stats_builders(self):
        from gpm.diag import report
        rings = {"mem": [(i, {"avail_mb": 5000 - i, "pswpin_s": 0}) for i in range(12)]}
        st = report.mem_stats_from(rings)
        self.assertEqual(st["min_avail_mb"], 4989)
        self.assertFalse(st["swap_activity"])
        self.assertIsNone(report.mem_stats_from({"mem": rings["mem"][:5]}))


class CpuThermalRuleTest(unittest.TestCase):
    @staticmethod
    def _rec(p50=92, frac=0.9, thermald=None):
        from gpm.diag import rules
        snap = {"cpu_power": {"thermald": thermald}}
        cth = {"pkg_temp_p50": p50, "throttle_frac": frac, "samples": 100}
        return [r for r in rules.build_recommendations([], snap, cpu_thermal=cth) if "limite térmico" in r["title"]]

    def test_fires(self):
        r = self._rec(thermald={"active": False})
        self.assertEqual(len(r), 1)
        self.assertIn("mediana 92°C", r[0]["title"])
        self.assertIn("90% do tempo", r[0]["title"])
        self.assertIn("thermald estava parado", r[0]["why"])
        self.assertNotIn("thermald", self._rec(thermald={"active": True})[0]["why"])

    def test_does_not_fire(self):
        self.assertEqual(self._rec(p50=80), [])
        self.assertEqual(self._rec(frac=0.2), [])
        from gpm.diag import rules
        self.assertEqual([r for r in rules.build_recommendations([], {}) if "limite térmico" in r["title"]], [])

    def test_stats_builder(self):
        from gpm.diag import report
        rings = {"cpupower": [(i, {"pkg_temp_c": 92, "pkg_throttle_s": 90 if i % 10 else 0}) for i in range(40)]}
        st = report.cpu_thermal_stats(rings)
        self.assertEqual(st["pkg_temp_p50"], 92)
        self.assertAlmostEqual(st["throttle_frac"], 0.9)
        self.assertIsNone(report.cpu_thermal_stats({"cpupower": rings["cpupower"][:10]}))


if __name__ == "__main__":
    unittest.main()


def _warn(kind=None, msg="aviso"):
    return {"level": "warn", "src": "cpu", "msg": msg, "data": {"kind": kind} if kind else {}}


class MeioTermo(unittest.TestCase):
    SNAP = {"tweaks": {"thermald": {"mode": "custom", "custom_temp_c": 85}}}

    def thermal(self, **kw):
        base = {"pkg_temp_p50": 89, "throttle_frac": 0.0, "samples": 100, "pl1_min": 45.0, "pl1_max": 45.0}
        base.update(kw)
        return base

    def recs(self, thermal, events=(), snap=None, **kw):
        return rules.build_recommendations(list(events), snap or self.SNAP, cpu_thermal=thermal, **kw)

    def titles(self, recs):
        return [r["title"] for r in recs]

    def test_fires(self):
        recs = self.recs(self.thermal())
        self.assertEqual(self.titles(recs), ["O meio-termo do thermald não agiu (alvo 85 °C, mediana 89 °C)"])

    def test_not_with_pl1_warning(self):
        self.assertEqual(self.recs(self.thermal(), [_warn("pl1")]), [])

    def test_not_below_target_plus_3(self):
        self.assertEqual(self.recs(self.thermal(pkg_temp_p50=88)), [])

    def test_not_when_pl1_varied(self):
        self.assertEqual(self.recs(self.thermal(pl1_min=35.0)), [])

    def test_not_other_mode(self):
        snap = {"tweaks": {"thermald": {"mode": "no-adaptive", "custom_temp_c": None}}}
        self.assertEqual(self.recs(self.thermal(), snap=snap), [])

    def limit(self, thermal_kw=None, snap=None, **kw):
        t = self.thermal(throttle_frac=0.8, pkg_temp_p50=92, **(thermal_kw or {}))
        recs = self.recs(t, snap=snap, **kw)
        return next(r for r in recs if r["title"].startswith("CPU no limite térmico"))

    def snap(self, mode, temp=None):
        return {"tweaks": {"thermald": {"mode": mode, "custom_temp_c": temp}}}

    def test_thermal_modes(self):
        a = self.limit(snap=self.snap("stopped"))
        self.assertIn("O thermald estava parado: use", a["action"])
        self.assertIn("O thermald estava parado nesta sessão.", a["why"])
        a = self.limit(snap=self.snap("no-adaptive"))
        self.assertIn("teste o meio-termo na aba Ajustes (por exemplo, 85 °C)", a["action"])
        self.assertNotIn("parado nesta sessão", a["why"])
        a = self.limit(thermal_kw={"pl1_min": 30.0}, snap=self.snap("custom", 85))
        self.assertIn("O meio-termo estava em 85 °C; para menos calor, baixe o alvo.", a["action"])
        a = self.limit(snap=self.snap("padrao"))
        self.assertNotIn("thermald", a["action"])
        a = self.limit(snap=self.snap("adaptive"))
        self.assertNotIn("thermald", a["action"])
        self.assertTrue(a["action"].endswith("Melhore a refrigeração (notebook elevado ou base com ventoinha)."))

    def test_custom_failed_does_not_suggest_meio_termo(self):
        a = self.limit(snap=self.snap("custom", 85))  # a recomendação do meio-termo também sai
        self.assertNotIn("meio-termo", a["action"])

    def test_fps_limiter(self):
        a = self.limit(snap=self.snap("padrao"), launch={"env": {"MANGOHUD_CONFIG": "fps_limit=60,cpu_temp"}})
        self.assertIn("O FPS já está limitado a 60. Para aquecer menos, teste um limite menor (por exemplo, 50).",
                      a["action"])
        a = self.limit(snap=self.snap("padrao"), launch={"env": {}})
        self.assertIn("Limite o FPS (aba Steam", a["action"])
        a = self.limit(snap=self.snap("padrao"), profile={"fps_limit_enabled": True, "fps_limit": 90})
        self.assertIn("limitado a 90", a["action"])

    def test_no_tweaks_uses_cpu_power(self):
        snap = {"cpu_power": {"thermald": {"active": False}}}
        a = self.limit(snap=snap)
        self.assertIn("parado nesta sessão", a["why"])
        self.assertIn("O thermald estava parado", a["action"])


class SystemProcsIbus(unittest.TestCase):
    def test_ibus_is_system(self):
        from gpm.diag import rules
        for n in ("ibus-daemon", "ibus-x11", "ibus-extension-gtk3", "ibus-engine-simple"):
            self.assertIn(n, rules.SYSTEM_PROCS)


class WarnKey(unittest.TestCase):
    def test_key(self):
        k = report.warn_group_key
        self.assertEqual(k("GPU limitada por potência [limite de potência, térmico (soft]"), "GPU limitada por potência")
        self.assertEqual(k("gnome-shell: algo ruim"), "gnome-shell")
        self.assertEqual(k("sem separador "), "sem separador")
        longo = "palavra " * 20
        out = k(longo)
        self.assertTrue(out.endswith("…"))
        self.assertLessEqual(len(out), 81)
        self.assertFalse(out[:-1].endswith(" "))
