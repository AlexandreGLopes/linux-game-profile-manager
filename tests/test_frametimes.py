import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpm.diag import correlate, frametimes, rules  # noqa: E402
from gpm.diag.collectors.frames import FrametimeCollector  # noqa: E402
from gpm.diag.config import Thresholds  # noqa: E402
from gpm.diag.session import Session  # noqa: E402

HEADER = ("os,cpu,gpu,ram,kernel,driver,cpuscheduler\n"
          "linux,Ryzen,RX 9060 XT,32768,7.0,Mesa 25.2,performance\n"
          "fps,frametime,cpu_load,gpu_load,cpu_temp,gpu_temp,gpu_core_clock,gpu_mem_clock,gpu_vram_used,"
          "gpu_power,ram_used,swap_used,process_rss,elapsed\n")


class Parser(unittest.TestCase):
    def test_header_found_by_name(self):
        lines = HEADER.splitlines()
        hdr, idx = frametimes.find_header(lines)
        self.assertEqual(idx, 2)
        self.assertEqual(hdr.columns[hdr.frametime_idx], "frametime")
        self.assertEqual(hdr.columns[hdr.time_idx], "elapsed")

    def test_rows_and_scale(self):
        hdr, _ = frametimes.find_header(HEADER.splitlines())
        row = "144,6.9,10,50,50,50,2800,1000,1000,100,8,0,500,123456789\n"
        rows = frametimes.parse_rows(hdr, [row, "lixo", ""])
        self.assertEqual(rows, [(123456789.0, 6.9)])
        ns = [i * 6_900_000 for i in range(1, 50)]
        self.assertEqual(frametimes.detect_time_scale(ns, [6.9] * 49), 1e-9)
        self.assertEqual(frametimes.detect_time_scale([i * 0.0069 for i in range(1, 50)], [6.9] * 49), 1.0)
        self.assertEqual(frametimes.detect_time_scale([i * 6.9 for i in range(1, 50)], [6.9] * 49), 1e-3)

    def test_stats(self):
        st = frametimes.compute_stats([10.0] * 98 + [50.0, 50.0])
        self.assertEqual(st["p50"], 10.0)
        self.assertAlmostEqual(st["low1_fps"], 20.0)


class Detector(unittest.TestCase):
    def feed(self, det, fts, start=100.0):
        t, out = start, []
        for ft in fts:
            t += ft / 1000
            out += det.feed(t, ft)
        return out

    def test_spike_detected_and_merged(self):
        d = frametimes.StutterDetector(ignore_s=1.0)
        fts = [7.0] * 300 + [48.0, 30.0] + [7.0] * 50 + [60.0] + [7.0] * 50
        self.feed(d, fts)
        d.flush(force=True)
        self.assertEqual(len(d.completed), 2)          # 48+30 agrupados; 60 separado
        first = d.completed[0]
        self.assertEqual(first.frames, 2)
        self.assertEqual(first.peak_ms, 48.0)
        self.assertAlmostEqual(first.ratio, 48.0 / 7.0, places=1)

    def test_ignore_first_seconds(self):
        d = frametimes.StutterDetector(ignore_s=5.0)
        self.feed(d, [7.0] * 50 + [50.0] + [7.0] * 50)   # ~0.4 s
        d.flush(force=True)
        self.assertEqual(d.completed, [])

    def test_no_false_positive_on_normal_jitter(self):
        d = frametimes.StutterDetector(ignore_s=1.0)
        self.feed(d, ([7.0, 7.5, 6.8, 8.0] * 200))
        d.flush(force=True)
        self.assertEqual(d.completed, [])

    def test_pacing_without_spikes(self):
        d = frametimes.StutterDetector(ignore_s=1.0)
        self.feed(d, [6.0, 11.0] * 600)   # alterna 6/11 ms: mediana alta, desvio alto, sem picos > 2x
        self.assertTrue(d.pacing_events)


class Correlation(unittest.TestCase):
    def test_io_and_shader(self):
        th = Thresholds()
        now = 1000.0
        rings = {"disk": [(now - 0.3, {"read_mb_s": 212.0})],
                 "proc": [(now - 0.2, {"fossilize_pct": 95.0, "top_pct": 95.0, "top_name": "fossilize_replay"})],
                 "mem": [(now - 0.2, {"pgmajfault_s": 3100.0})]}
        causes, ctx = correlate.correlate(now, rings, [], th)
        names = [c["cause"] for c in causes]
        self.assertIn("io/streaming", names)
        self.assertIn("shader", names)
        self.assertIn("IO leitura 212 MB/s", ctx)
        self.assertIn("fossilize_replay 95% CPU", ctx)

    def test_unknown(self):
        causes, ctx = correlate.correlate(1000.0, {"disk": [(999.9, {"read_mb_s": 1.0})]}, [], Thresholds())
        self.assertEqual(causes[0]["cause"], "desconhecida")

    def test_window_excludes_old_samples(self):
        rings = {"disk": [(990.0, {"read_mb_s": 500.0})]}
        causes, _ = correlate.correlate(1000.0, rings, [], Thresholds())
        self.assertEqual(causes[0]["cause"], "desconhecida")

    def test_kernel_event(self):
        ev = [{"src": "kernel", "mono": 999.8, "msg": "amdgpu: ring gfx timeout"}]
        causes, _ = correlate.correlate(1000.0, {}, ev, Thresholds())
        self.assertEqual(causes[0]["cause"], "kernel")


class Rules(unittest.TestCase):
    def test_recommendations(self):
        stut = [{"level": "stutter", "src": "frames", "msg": "x", "t": 1,
                 "data": {"causes": [{"cause": "shader", "detail": "fossilize_replay 90% CPU"}], "peak_ms": 40}}] * 4
        snap = {"monitors": [{"connector": "DP-2", "enabled": True, "primary": True, "hz": 60, "max_hz": 144}],
                "ntsync": False, "rebar": False}
        recs = rules.build_recommendations(stut, snap, {"proton_ntsync": True})
        titles = " | ".join(r["title"] for r in recs)
        for needle in ("abaixo da taxa", "shaders", "ntsync", "Resizable BAR"):
            self.assertIn(needle, titles)
        self.assertTrue(all(r["why"] and r["action"] for r in recs))


class EndToEnd(unittest.TestCase):
    def test_provoked_io_stutter_is_correlated(self):
        """Simula um MangoHud gravando CSV em tempo real + leitura de disco alta no instante do stutter."""
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "mangologs"
            logs.mkdir()
            th = Thresholds(stutter_ignore_s=1.0)
            s = Session(base_dir=Path(tmp) / "sessions", thresholds=th, collectors=[FrametimeCollector],
                        context={"mangohud_dir": str(logs)})
            s.start()
            csv_path = logs / "jogo_2026-12-20_10-00-00.csv"
            csv_path.write_text(HEADER)
            elapsed = 0
            spike_done = False
            t_start = time.time()
            with open(csv_path, "a") as fh:
                while time.time() - t_start < 4.0:
                    rows = []
                    for _ in range(36):  # 0.25 s a 144 fps
                        ft = 6.9
                        if not spike_done and time.time() - t_start > 2.5:
                            ft, spike_done = 48.3, True
                            s.sample("disk", {"read_mb_s": 212.0})
                            s.sample("proc", {"fossilize_pct": 95.0, "top_pct": 95.0, "top_name": "fossilize_replay"})
                        elapsed += int(ft * 1e6)
                        rows.append(f"144,{ft},10,50,50,50,2800,1000,1000,100,8,0,500,{elapsed}\n")
                    fh.write("".join(rows))
                    fh.flush()
                    time.sleep(0.25)
            time.sleep(1.0)
            s.stop()
            stutters = [e for e in s.events if e["level"] == "stutter"]
            self.assertEqual(len(stutters), 1, [e["msg"] for e in s.events])
            data = stutters[0]["data"]
            self.assertAlmostEqual(data["peak_ms"], 48.3)
            self.assertIn("io/streaming", [c["cause"] for c in data["causes"]])
            self.assertIn("IO leitura 212 MB/s", data["context"])
            summary = (s.dir / "summary.md").read_text()
            self.assertIn("48.3 ms", summary)
            self.assertIn("Stutters por causa", summary)


if __name__ == "__main__":
    unittest.main()
