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


class Fps60Warning(unittest.TestCase):
    @staticmethod
    def _monitor(hz_max=144.0):
        from gpm.display.base import Mode, Monitor
        cur = Mode("cur", 1920, 1080, 60.0, current=True)
        return Monitor("eDP-1", enabled=True, primary=True, modes=[cur, Mode("max", 1920, 1080, hz_max)],
                       current_mode=cur)

    def _collector(self, tmp, profile=None):
        mon = self._monitor()
        ctx = {"mangohud_dir": str(Path(tmp) / "m"), "get_monitors": lambda: [mon],
               "get_profile": lambda: profile or {}}
        s = Session(context=ctx, base_dir=tmp, collectors=[])
        c = FrametimeCollector(s)
        c.setup()
        return s, c

    @staticmethod
    def _feed(det, segments, t=1000.0):
        for ft_ms, secs in segments:
            n = int(secs * 1000 / ft_ms)
            for i in range(n):
                t += ft_ms / 1000
                det.feed(t, ft_ms + (0.1 if i % 2 else 0.0))
        return t

    def _warns(self, s):
        return [e for e in s.events if e["data"].get("kind") == "fps60"]

    def test_window_frametimes(self):
        d = frametimes.StutterDetector()
        for i in range(10):
            d.feed(100.0 + i, 10.0 + i)
        self.assertEqual(len(d.all_times), len(d.all_frametimes))
        self.assertEqual(d.window_frametimes(107.0), [17.0, 18.0, 19.0])
        self.assertEqual(d.window_frametimes(500.0), [])

    def test_fall_from_240_to_55_no_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, c = self._collector(tmp)
            # transição passa por 60 fps de média, mas nunca fica estável
            for seg in ([(1000 / 240, 10)], [(1000 / 100, 1), (1000 / 70, 1)], [(1000 / 55, 10)]):
                self._feed(c.detector, seg, t=c.detector.all_times[-1] if c.detector.all_times else 1000.0)
                c._last_stat = 0
                c._maybe_stats(time.time())
            self.assertEqual(self._warns(s), [])

    def test_stable_60_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, c = self._collector(tmp)
            self._feed(c.detector, [(16.6, 15)])
            c._maybe_stats(time.time())
            self.assertEqual(len(self._warns(s)), 1)

    def test_profile_limiter_60_suppresses(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, c = self._collector(tmp, {"fps_limit_enabled": True, "fps_limit": "60"})
            self._feed(c.detector, [(16.6, 15)])
            c._maybe_stats(time.time())
            self.assertEqual(self._warns(s), [])


def _stutter_ev(t, peak, cause):
    return {"t": t, "level": "stutter", "src": "frames", "msg": f"{peak:.0f} ms", "data":
            {"peak_ms": peak, "causes": [{"cause": cause, "detail": ""}], "context": ""}}


class SplitPhases(unittest.TestCase):
    th = Thresholds()

    @staticmethod
    def _frames(segments, t0=1000.0):
        times, fts, t = [], [], t0
        for ft, n in segments:
            for _ in range(n):
                t += ft / 1000
                times.append(t)
                fts.append(ft)
        return times, fts

    def test_initial_loading_phase(self):
        # 20 s de menu a 4 ms (t=1000..1020), stutter de 1000 ms em t=1025, 60 s de gameplay a 17 ms
        times, fts = self._frames([(4.0, 5000), (1000.0, 1), (17.0, 3529)])
        t0 = 1000.0
        evs = [_stutter_ev(t0 + 25, 1000, "io/streaming"), _stutter_ev(t0 + 40, 60, "cpu"),
               _stutter_ev(t0 + 60, 60, "cpu")]
        r = frametimes.split_phases(times, fts, evs, self.th)
        self.assertAlmostEqual(r["initial_end"], t0 + 30)
        self.assertEqual(len(r["loading_events"]), 1)
        self.assertEqual(len(r["gameplay_events"]), 2)
        self.assertTrue(r["gameplay_ft"])
        self.assertTrue(all(ft == 17.0 for ft in r["gameplay_ft"]))
        self.assertGreater(r["excluded_s"], 20)

    def test_late_loading_excludes_only_its_window(self):
        times, fts = self._frames([(17.0, 40000)])  # ~680 s
        t0 = times[0]
        evs = [_stutter_ev(t0 + 500, 300, "io/streaming")]
        r = frametimes.split_phases(times, fts, evs, self.th)
        self.assertIsNone(r["initial_end"])
        self.assertAlmostEqual(r["excluded_s"], 10.0, delta=0.1)
        self.assertEqual(len(r["loading_events"]), 1)
        self.assertEqual(len(r["gameplay_ft"]), len(fts) - round(r["excluded_s"] / 0.017))

    def test_real_session_chain_and_late_window(self):
        # 163 s a 17 ms; carregamento em 28, 37, 38,3, 38,6 (cadeia [23, 43,6]) e em 135 (fora da cadeia)
        times, fts = self._frames([(17.0, 9588)])
        t0 = times[0]
        evs = [_stutter_ev(t0 + x, 300, "io/streaming") for x in (28, 37, 38.3, 38.6, 135)]
        r = frametimes.split_phases(times, fts, evs, self.th)
        self.assertAlmostEqual(r["initial_end"], t0 + 43.6)
        n_gp = len(r["gameplay_ft"])
        n_depois = sum(1 for t in times if 43.6 < t - t0 < 130 or t - t0 > 140)
        self.assertAlmostEqual(n_gp, n_depois, delta=3)
        self.assertAlmostEqual(r["excluded_s"], 43.6 + 10, delta=0.5)

    def test_initial_windows_20s_apart_are_chained(self):
        times, fts = self._frames([(17.0, 9000)])  # ~153 s
        t0 = times[0]
        evs = [_stutter_ev(t0 + 10, 300, "io/streaming"), _stutter_ev(t0 + 35, 300, "io/streaming")]
        r = frametimes.split_phases(times, fts, evs, self.th)  # janelas [5,15] e [30,40]: 15 s de intervalo
        self.assertAlmostEqual(r["initial_end"], t0 + 40)
        evs = [_stutter_ev(t0 + 10, 300, "io/streaming"), _stutter_ev(t0 + 40, 300, "io/streaming")]
        r = frametimes.split_phases(times, fts, evs, self.th)  # [5,15] e [35,45]: 20 s de intervalo
        self.assertAlmostEqual(r["initial_end"], t0 + 45)

    def test_initial_windows_40s_apart_are_not_chained(self):
        times, fts = self._frames([(17.0, 9000)])
        t0 = times[0]
        evs = [_stutter_ev(t0 + 10, 300, "io/streaming"), _stutter_ev(t0 + 60, 300, "io/streaming")]
        r = frametimes.split_phases(times, fts, evs, self.th)  # [5,15] e [55,65]: 40 s de intervalo
        self.assertAlmostEqual(r["initial_end"], t0 + 15)
        self.assertAlmostEqual(r["excluded_s"], 15 + 10, delta=0.5)  # a segunda janela é excluída sozinha


    def test_summary_has_gameplay_and_loading_sections(self):
        from gpm.diag import report
        times, fts = self._frames([(4.0, 5000), (1000.0, 1), (17.0, 3529)])
        t0 = 1000.0
        with tempfile.TemporaryDirectory() as tmp:
            s = Session(base_dir=tmp, collectors=[])
            s.started, s.ended = t0, t0 + 100
            s.detector = frametimes.StutterDetector()
            for t, ft in zip(times, fts):
                s.detector.feed(t, ft)
            s.emit("frames", "stutter", "1000 ms", _stutter_ev(0, 1000, "io/streaming")["data"], t=t0 + 25)
            s.emit("frames", "stutter", "60 ms", _stutter_ev(0, 60, "cpu")["data"], t=t0 + 40)
            text = report.build_summary(s)
        self.assertIn("## Gameplay", text)
        self.assertIn("## Carregamento", text)
        self.assertIn("1 travadas de carregamento", text)
        self.assertIn("- cpu: 1 de 1", text)
        self.assertNotIn("io/streaming", text.split("## Stutters por causa")[1])
        self.assertIn("stutter: 2", text)



if __name__ == "__main__":
    unittest.main()
