import json
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpm.diag.collectors import journal, processes, snapshot, system  # noqa: E402
from gpm.diag.collectors import frames  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
