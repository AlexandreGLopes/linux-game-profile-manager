import json
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpm.diag.collectors import journal, processes, snapshot, system  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
