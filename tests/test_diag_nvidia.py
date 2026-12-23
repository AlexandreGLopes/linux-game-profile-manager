import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gpm.diag import correlate  # noqa: E402
from gpm.diag.collectors import snapshot  # noqa: E402
from gpm.diag.collectors.base import Collector, StopCollector  # noqa: E402
from gpm.diag.collectors.gpu_amd import GpuAmdCollector  # noqa: E402
from gpm.diag.collectors.gpu_nvidia import GpuNvidiaCollector  # noqa: E402
from gpm.diag.config import Thresholds  # noqa: E402
from gpm.diag.session import Session  # noqa: E402
from gpm.gpu import nvidia  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "nvidia" / "notebook4050-ondemand-wayland" / "jogo"
FIELDS = (FIX / "fields_used.txt").read_text().splitlines()[0].removeprefix("campos: ").split(",")
LOOP = [ln for ln in (FIX / "smi_loop.csv").read_text().splitlines() if ln[:1].isdigit()]
BASE = dict(zip(FIELDS, [p.strip() for p in LOOP[0].split(",")]))


def line(**kw):
    """Linha CSV da fixture com campos trocados (ex.: busy=..., usando o nome do campo com _ no lugar de .)."""
    vals = dict(BASE)
    for k, v in kw.items():
        vals[k.replace("__", ".")] = str(v)
    return ", ".join(vals[f] for f in FIELDS) + "\n"


class FakeProc:
    def __init__(self, lines):
        self.lines = list(lines)
        self.killed = False
        self.stdout = self

    def readline(self):
        return self.lines.pop(0) if self.lines else ""

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        pass


def make(lines, **th):
    session = Session(collectors=[], thresholds=Thresholds(**th))
    c = GpuNvidiaCollector(session)
    c.fields = FIELDS
    c.pci_bus = None
    c.proc = FakeProc(lines)
    c.max_sclk = 0
    c._pstate_since = None
    c._idle_logged = False
    return session, c


def warns(session):
    return [e for e in session.events if e["level"] == "warn"]


class GpuNvidiaCollectorTest(unittest.TestCase):
    def test_samples_from_fixture(self):
        s, c = make([ln + "\n" for ln in LOOP] + ["[coleta] comando terminou com código 124: timeout 3 nvidia-smi ...\n"])
        for _ in LOOP:
            c.tick()
        c.tick()  # a linha [coleta] não casa com o número de campos: ignorada
        g = s.latest["gpu"]
        self.assertEqual(g["sclk"], 2460)
        self.assertEqual(g["vram_total_mb"], 6141)
        last = nvidia.parse_query(LOOP[-1], FIELDS)
        self.assertEqual(g["pstate"], last["pstate"])
        self.assertIn("gpu_temp_c", g)
        self.assertNotIn("gtt_mb", g)
        self.assertEqual(g["reasons"], nvidia.decode_reasons(last["clocks_event_reasons.active"]))
        # a fixture tem uma amostra com 0x24 (potência + térmico)
        self.assertTrue(any(r["reasons"] == ["SwPowerCap", "SwThermalSlowdown"] for _t, r in s.rings["gpu"]))
        self.assertEqual(len(s.rings["gpu"]), len(LOOP))

    def test_eof_stops_collector(self):
        _s, c = make([])
        with self.assertRaises(StopCollector):
            c.tick()

    def test_powercap_warning(self):
        s, c = make([line(clocks_event_reasons__active="0x0000000000000004", utilization__gpu=95)])
        c.tick()
        w = warns(s)
        self.assertEqual(len(w), 1)
        self.assertIn("potência", w[0]["msg"])
        self.assertEqual(w[0]["data"]["kind"], "powercap")

    def test_brake_is_powercap(self):
        s, c = make([line(clocks_event_reasons__active="0x0000000000000080", utilization__gpu=95)])
        c.tick()
        self.assertEqual(warns(s)[0]["data"]["kind"], "powercap")

    def test_thermal_reason_with_cool_gpu_is_shared(self):
        s, c = make([line(clocks_event_reasons__active="0x0000000000000040", temperature__gpu=55, utilization__gpu=95)])
        c.tick()
        w = warns(s)[0]
        self.assertEqual(w["data"]["kind"], "temp_shared")
        self.assertIn("GPU limitada pelo térmico do notebook (GPU a 55°C", w["msg"])
        s, c = make([line(clocks_event_reasons__active="0x0000000000000040", temperature__gpu=85, utilization__gpu=95)])
        c.tick()
        self.assertIn("limitada por temperatura a 85°C", warns(s)[0]["msg"])

    def test_temp_by_reason_and_by_value(self):
        s, c = make([line(clocks_event_reasons__active="0x0000000000000040", temperature__gpu=80, utilization__gpu=95)])
        c.tick()
        self.assertEqual(warns(s)[0]["data"]["kind"], "temp")
        self.assertIn("limitada por temperatura a 80°C", warns(s)[0]["msg"])  # 80°C não é "quente"
        s, c = make([line(temperature__gpu=88)])
        c.tick()
        self.assertIn("88", warns(s)[0]["msg"])
        s, c = make([line(temperature__gpu=87)])  # 87 não passa de 87
        c.tick()
        self.assertEqual(warns(s), [])

    def test_reasons_at_idle_do_not_warn(self):
        # notebook em P3/P8: o driver marca SwPowerCap + SwThermalSlowdown (0x24) com a GPU parada
        s, c = make([line(clocks_event_reasons__active="0x0000000000000024", temperature__gpu=56, utilization__gpu=2)])
        c.tick()
        self.assertEqual(warns(s), [])

    def test_vram_warning(self):
        s, c = make([line(memory__used=5900)])
        c.tick()
        self.assertTrue(any("VRAM" in e["msg"] for e in warns(s)))
        s, c = make([line(memory__used=1000)])
        c.tick()
        self.assertEqual(warns(s), [])

    def test_clock_warning_includes_reasons(self):
        s, c = make([line(clocks__gr=2460, utilization__gpu=99),
                     line(clocks__gr=900, utilization__gpu=95, clocks_event_reasons__active="0x0000000000000004")])
        c.tick()
        c.tick()
        msgs = [e["msg"] for e in warns(s) if "clock caindo" in e["msg"]]
        self.assertEqual(len(msgs), 1)
        self.assertIn("900 MHz", msgs[0])
        self.assertIn("limite de potência", msgs[0])

    def test_pstate_warning_after_2s(self):
        t = [100.0]
        s, c = make([line(pstate="P8", utilization__gpu=80)] * 3)
        c._now = lambda: t[0]
        for t[0] in (100.0, 101.0):
            c.tick()
        self.assertEqual([e for e in warns(s) if "P8" in e["msg"]], [])
        t[0] = 102.5
        c.tick()
        self.assertEqual(len([e for e in warns(s) if "P8" in e["msg"]]), 1)

    def test_pstate_resets_when_idle_or_p0(self):
        t = [0.0]
        s, c = make([line(pstate="P8", utilization__gpu=80), line(pstate="P8", utilization__gpu=10),
                     line(pstate="P8", utilization__gpu=80)])
        c._now = lambda: t[0]
        for t[0] in (0.0, 1.0, 3.5):
            c.tick()
        self.assertEqual(warns(s), [])  # contagem recomeçou na terceira amostra

    def test_waits_while_suspended(self):
        s, c = make([])
        c.proc = None
        c.session.stop_event.set()  # faz o wait(1.0) voltar na hora
        spawned = []
        c._spawn = lambda: spawned.append(1)
        with mock.patch.object(nvidia, "runtime_suspended", return_value=True):
            c.tick()
        self.assertEqual(spawned, [])
        self.assertTrue(c._idle_logged)

    def test_spawn_when_active(self):
        s, c = make([])
        c.proc = None
        c._spawn = lambda: FakeProc([line()])
        self.addCleanup(s.stop_event.set)   # solta a thread que mata o processo ao parar
        with mock.patch.object(nvidia, "runtime_suspended", return_value=False):
            c.tick()
        self.assertEqual(s.latest["gpu"]["pstate"], BASE["pstate"])

    def test_command_line(self):
        _s, c = make([])
        c.index = 0
        cmd = c._cmd()
        self.assertEqual(cmd[0], "nvidia-smi")
        self.assertIn("-lms", cmd)
        self.assertEqual(cmd[cmd.index("-lms") + 1], "250")
        self.assertEqual(cmd[-2:], ["-i", "0"])
        self.assertTrue(cmd[1].startswith("--query-gpu=index,"))

    def test_setup_fails_without_nvidia(self):
        s = Session(collectors=[])
        c = GpuNvidiaCollector(s)
        with mock.patch.object(nvidia, "available", return_value=False):
            with self.assertRaises(RuntimeError):
                c.setup()

    def test_teardown_kills(self):
        _s, c = make([])
        p = c.proc
        c.teardown()
        self.assertTrue(p.killed)


class StopInBase(unittest.TestCase):
    def test_stop_collector_ends_thread_with_one_warning(self):
        class Dies(Collector):
            src = "dies"
            interval = 0

            def tick(self):
                raise StopCollector("acabou")

        s = Session(collectors=[])
        c = Dies(s)
        c.start()
        c.join(timeout=2)
        self.assertFalse(c.is_alive())
        w = [e for e in s.events if e["src"] == "dies"]
        self.assertEqual(len(w), 1)
        self.assertIn("encerrado: acabou", w[0]["msg"])


class Choice(unittest.TestCase):
    def test_no_vendor_keeps_amd(self):
        self.assertEqual(Session(collectors=[]).gpu_collectors(), [GpuAmdCollector])

    def test_amd(self):
        self.assertEqual(Session(context={"vendor": "amd"}).gpu_collectors(), [GpuAmdCollector])

    def test_nvidia_and_hybrid(self):
        with mock.patch.object(nvidia, "available", return_value=True):
            for v in ("nvidia", "intel"):
                self.assertEqual(Session(context={"vendor": v}).gpu_collectors(), [GpuNvidiaCollector])

    def test_nvidia_unavailable_warns(self):
        s = Session(context={"vendor": "nvidia"})
        with mock.patch.object(nvidia, "available", return_value=False):
            self.assertEqual(s.gpu_collectors(), [])
        self.assertTrue(any("sem coletor de GPU para nvidia" in e["msg"] for e in s.events))

    def test_default_collectors_has_single_gpu_collector(self):
        with mock.patch.object(nvidia, "available", return_value=True):
            cols = Session(context={"vendor": "nvidia"}).default_collectors()
        self.assertIn(GpuNvidiaCollector, cols)
        self.assertNotIn(GpuAmdCollector, cols)


class Correlate(unittest.TestCase):
    th = Thresholds()

    def ring(self, **vals):
        return {"gpu": [(10.0, vals)]}

    def test_hot_nvidia(self):
        causes, ctx = correlate.correlate(10.0, self.ring(gpu_temp_c=90, busy=50), [], self.th)
        self.assertEqual(causes[0]["cause"], "gpu")
        self.assertIn("GPU quente", ctx)
        causes, _ = correlate.correlate(10.0, self.ring(gpu_temp_c=80, busy=50), [], self.th)
        self.assertEqual(causes[0]["cause"], "desconhecida")

    def test_limited_by_warning(self):
        ev = [{"src": "gpu", "level": "warn", "mono": 10.1, "msg": "x", "data": {"kind": "powercap"}}]
        causes, ctx = correlate.correlate(10.0, self.ring(busy=50), ev, self.th)
        self.assertEqual(causes[0]["cause"], "gpu")
        self.assertIn("GPU limitada (potência/térmico)", ctx)
        # fora da janela ou sem kind: nada
        ev2 = [{"src": "gpu", "level": "warn", "mono": 20.0, "msg": "x", "data": {"kind": "powercap"}},
               {"src": "gpu", "level": "warn", "mono": 10.0, "msg": "x", "data": {}}]
        causes, _ = correlate.correlate(10.0, self.ring(busy=50), ev2, self.th)
        self.assertEqual(causes[0]["cause"], "desconhecida")


class AmdKinds(unittest.TestCase):
    def amd_events(self, **vals):
        """Roda um tick do GpuAmdCollector com leituras falsas e devolve os eventos emitidos."""
        session = Session(collectors=[])
        c = GpuAmdCollector(session)
        c.th, c.max_sclk, c.gtt_hist = session.thresholds, 0, []
        base = {"level": "high", "sclk": 2000, "mclk": 1000, "busy": 50, "vram_used": 0, "vram_total": 0, "gtt_used": 0,
                "profile": "", "temps": {}, "power": None, "power_cap": None}
        base.update(vals)
        c.reader = mock.Mock(read=lambda: base)
        c.tick()
        return session.events

    def test_powercap_and_temp_carry_kind(self):
        ev = self.amd_events(power=100, power_cap=100)
        self.assertEqual([e["data"].get("kind") for e in ev if e["level"] == "warn"], ["powercap"])
        ev = self.amd_events(temps={"junction": 105})
        self.assertEqual([e["data"].get("kind") for e in ev if e["level"] == "warn"], ["temp"])

    def test_amd_powercap_limits_gpu_in_stutter_window(self):
        ev = self.amd_events(power=100, power_cap=100)
        t = ev[0]["mono"]
        causes, ctx = correlate.correlate(t, {"gpu": [(t, {"busy": 50})]}, ev, Thresholds())
        self.assertEqual(causes[0]["cause"], "gpu")
        self.assertIn("GPU limitada (potência/térmico)", ctx)


class SnapshotNvidia(unittest.TestCase):
    def test_warnings(self):
        snap = {"monitors": [], "vrr": True, "ntsync": True,
                "nvidia": {"modeset": False, "power_requested": 45.0, "power_limits": {"default": 60.0}}}
        text = " | ".join(snapshot.snapshot_warnings(snap))
        self.assertIn("nvidia-drm.modeset desligado", text)
        self.assertIn("45 W, abaixo do padrão (60 W)", text)

    def test_no_warnings_when_unknown(self):
        snap = {"monitors": [], "vrr": True, "ntsync": True,
                "nvidia": {"modeset": None, "power_requested": None, "power_limits": {"default": 60.0}}}
        self.assertEqual(snapshot.snapshot_warnings(snap), [])
        snap["nvidia"]["modeset"] = True
        snap["nvidia"]["power_requested"] = 60.0  # igual ao padrão: sem aviso
        self.assertEqual(snapshot.snapshot_warnings(snap), [])

    def test_nouveau(self):
        snap = {"monitors": [], "vrr": True, "ntsync": True, "gpus": [{"vendor": "nvidia", "driver": "nouveau"}]}
        self.assertIn("nouveau", " | ".join(snapshot.snapshot_warnings(snap)))

    def test_nvidia_snapshot_skips_smi_when_suspended(self):
        gpus = [{"vendor": "nvidia", "driver": "nvidia", "pci_bus": "0000:01:00.0"}]
        with mock.patch.object(nvidia, "driver_version", return_value="580.196.07"), \
             mock.patch.object(nvidia, "runtime_suspended", return_value=True), \
             mock.patch.object(nvidia, "read_stats", side_effect=AssertionError("não consultar")), \
             mock.patch.object(snapshot.shutil, "which", return_value=None):
            out = snapshot.nvidia_snapshot(gpus)
        self.assertTrue(out["suspended"])
        self.assertEqual(out["driver"], "580.196.07")

    def test_nvidia_snapshot_none_without_proprietary(self):
        gpus = [{"vendor": "nvidia", "driver": "nouveau", "pci_bus": "0000:01:00.0"}]
        self.assertIsNone(snapshot.nvidia_snapshot(gpus))


if __name__ == "__main__":
    unittest.main()
