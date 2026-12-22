import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gpm import hardware  # noqa: E402
from gpm.gpu import nvidia  # noqa: E402

NV = ROOT / "tests" / "fixtures" / "nvidia"
EXTRA = NV / "notebook4050-extra"
# <máquina>-<prime>-<sessão>/<ocioso|jogo> (a pasta extra tem outro formato)
SETS = sorted(p for p in NV.glob("*/*") if (p / "fields_used.txt").exists())


def read(p):
    return Path(p).read_text()


def fields_of(d):
    return read(d / "fields_used.txt").splitlines()[0].removeprefix("campos: ").split(",")


class Fixtures(unittest.TestCase):
    def test_fixtures_present(self):
        self.assertEqual(len(SETS), 8)

    def test_select_fields_supersets_collected(self):
        # as fixtures da fase 0 foram coletadas sem os 2 campos acrescentados depois (coleta extra)
        new = ["enforced.power.limit", "clocks.default_applications.graphics"]
        for d in SETS:
            with self.subTest(d.parent.name + "/" + d.name):
                sel = nvidia.select_fields(read(d / "smi_help_query.txt"))
                self.assertEqual([f for f in sel if f not in new], fields_of(d))
                self.assertTrue(all(f in sel for f in new))

    def test_throttle_field_choice(self):
        help_text = read(SETS[0] / "smi_help_query.txt")
        self.assertIn("clocks_event_reasons.active", nvidia.select_fields(help_text))
        old = help_text.replace("clocks_event_reasons.active", "clocks_throttle_reasons.active")
        sel = nvidia.select_fields(old)
        self.assertIn("clocks_throttle_reasons.active", sel)
        self.assertNotIn("clocks_event_reasons.active", sel)
        none = help_text.replace("clocks_event_reasons.active", "x").replace("clocks_throttle_reasons.active", "y")
        self.assertEqual(nvidia.select_fields(none)[-1], "fan.speed")

    def test_missing_field_is_dropped(self):
        help_text = read(SETS[0] / "smi_help_query.txt").replace('"fan.speed"', '"x"')
        self.assertNotIn("fan.speed", nvidia.select_fields(help_text))

    def test_invalid_help_keeps_all(self):
        self.assertEqual(nvidia.select_fields("bash: nvidia-smi: command not found"),
                         nvidia.BASE_FIELDS + ["clocks_event_reasons.active"])

    def test_parse_query_all_fixtures(self):
        for d in SETS:
            fields = fields_of(d)
            for name in ("smi_query.csv", "smi_loop.csv"):
                lines = [ln for ln in read(d / name).splitlines() if ln[:1].isdigit()]  # o timeout do -lms deixa uma linha [coleta] no fim
                self.assertGreaterEqual(len(lines), 3)
                for ln in lines:
                    with self.subTest(f"{d.parent.name}/{d.name}/{name}"):
                        v = nvidia.parse_query(ln, fields)
                        self.assertEqual(len(v), len(fields))
                        self.assertEqual(v["name"], "NVIDIA GeForce RTX 4050 Laptop GPU")
                        self.assertEqual(v["driver_version"], "580.196.07")
                        self.assertRegex(v["pstate"], r"^P\d+$")
                        self.assertIsInstance(v["clocks.gr"], int)
                        self.assertIsInstance(v["power.draw"], float)
                        self.assertIsNone(v["power.limit"])      # [N/A] neste notebook
                        self.assertIsNone(v["fan.speed"])
                        self.assertEqual(v["power.default_limit"], 60.0)
                        self.assertEqual(v["power.max_limit"], 75.0)
                        self.assertIsInstance(v["clocks_event_reasons.active"], int)

    def test_idle_vs_game(self):
        idle = SETS[[f"{d.parent.name}/{d.name}" for d in SETS].index("notebook4050-ondemand-wayland/ocioso")]
        game = idle.parent / "jogo"
        vi = nvidia.parse_query(read(idle / "smi_query.csv").splitlines()[0], fields_of(idle))
        vg = nvidia.parse_query(read(game / "smi_query.csv").splitlines()[0], fields_of(game))
        self.assertEqual(vi["pstate"], "P8")
        self.assertEqual(vg["pstate"], "P0")
        self.assertEqual(vi["clocks_event_reasons.active"], 0x1)
        self.assertEqual(vg["clocks_event_reasons.active"], 0)

    def test_na_variants(self):
        v = nvidia.parse_query("[N/A], [Not Supported], N/A, , 5", ["power.draw", "fan.speed", "power.limit", "pstate", "index"])
        self.assertEqual(v, {"power.draw": None, "fan.speed": None, "power.limit": None, "pstate": None, "index": 5})

    def test_decode_reasons(self):
        self.assertEqual(nvidia.decode_reasons(0), [])
        self.assertEqual(nvidia.decode_reasons(None), [])
        self.assertEqual(nvidia.decode_reasons(0x1), ["GpuIdle"])
        self.assertEqual(nvidia.decode_reasons(0x24), ["SwPowerCap", "SwThermalSlowdown"])  # visto na fixture de jogo
        self.assertEqual(nvidia.decode_reasons(0x180), ["HwPowerBrakeSlowdown", "DisplayClockSetting"])
        self.assertEqual(nvidia.reason_texts(["SwPowerCap"]), ["limite de potência"])
        self.assertIn(0x24, {nvidia.parse_query(ln, fields_of(d))["clocks_event_reasons.active"]
                             for d in SETS for ln in read(d / "smi_loop.csv").splitlines() if ln.startswith("0,")})

    def test_driver_version(self):
        for d in SETS:
            self.assertEqual(nvidia.driver_version(d / "proc_driver_version.txt"), "580.196.07")
        self.assertEqual(nvidia.driver_version("/nao/existe"), "")

    def test_driver_version_open_module(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "version"
            p.write_text("NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  570.153.02  "
                         "Release Build  (dvs-builder@U22-I3-AE18-23-3)  Thu Mar 20 2025\n"
                         "GCC version:  gcc version 13.3.0 (Ubuntu 13.3.0)\n")
            self.assertEqual(nvidia.driver_version(p), "570.153.02")
            p.write_text("NVRM version: NVIDIA UNIX x86_64 Kernel Module  550.54\n")
            self.assertEqual(nvidia.driver_version(p), "550.54")
            p.write_text("GCC version: gcc version 13.3.0\n")
            self.assertEqual(nvidia.driver_version(p), "")

    def test_supported_clocks_csv(self):
        for d in ("ocioso", "jogo"):
            pairs = nvidia.parse_supported_clocks(read(EXTRA / d / "supported_clocks.csv"))
            self.assertEqual(len(pairs), 790)
            self.assertEqual(pairs[0], (8001, 3105))
            clocks = nvidia.graphics_clocks_at_max_memory(pairs)
            self.assertEqual((clocks[0], clocks[-1]), (3105, 210))
            self.assertEqual(clocks, sorted(set(clocks), reverse=True))
        # formato com cabeçalho e unidades também é aceito
        self.assertEqual(nvidia.parse_supported_clocks("memory [MHz], graphics [MHz]\n8001 MHz, 3105 MHz\n"), [(8001, 3105)])
        self.assertEqual(nvidia.graphics_clocks_at_max_memory([]), [])

    def test_extra_csv_values(self):
        fields = ["enforced.power.limit", "power.limit", "power.default_limit", "power.draw",
                  "clocks.default_applications.graphics", "clocks.max.gr", "clocks.gr"]
        for d, cur in (("ocioso", 210), ("jogo", 2460)):
            v = nvidia.parse_query(read(EXTRA / d / "smi_extra.csv").splitlines()[0], fields)
            self.assertEqual(v["enforced.power.limit"], 60.0)
            self.assertIsNone(v["power.limit"])
            self.assertIsNone(v["clocks.default_applications.graphics"])
            self.assertEqual((v["clocks.max.gr"], v["clocks.gr"]), (3105, cur))
            s = nvidia.stats_from_values(v)
            self.assertEqual(s["power_cap"], 60.0)         # vem do enforced
            self.assertIsNone(s["power_requested"])         # aviso de limite pedido só se preenchido
            self.assertIsNone(s["base_clock"])

    def test_power_cap_fallback(self):
        self.assertEqual(nvidia.stats_from_values({"power.limit": 55.0})["power_cap"], 55.0)
        self.assertEqual(nvidia.stats_from_values({"power.limit": 55.0, "enforced.power.limit": 50.0})["power_cap"], 50.0)
        self.assertIsNone(nvidia.stats_from_values({})["power_cap"])

    def test_game_lock_range(self):
        self.assertIsNone(nvidia.game_lock_range(3105))                       # notebook: sem base e sem escolha
        self.assertEqual(nvidia.game_lock_range(3105, chosen_min=2100), (2100, 3105))
        self.assertEqual(nvidia.game_lock_range(1900, base_clock=1500, chosen_min=300), (1500, 1900))  # base vence
        self.assertIsNone(nvidia.game_lock_range(3105, chosen_min=3105))      # mín >= máx
        self.assertIsNone(nvidia.game_lock_range(None, chosen_min=2100))

    def test_read_stats_with_fixture_runner(self):
        d = next(x for x in SETS if x.name == "jogo" and "ondemand-wayland" in str(x))
        line = read(d / "smi_query.csv").splitlines()[0]
        calls = []

        def runner(args):
            calls.append(args)
            return line + "\n"

        nvidia.query_fields.cache_clear()
        orig = nvidia.query_fields
        nvidia.query_fields = lambda: tuple(fields_of(d))
        try:
            with tempfile.TemporaryDirectory() as t:
                s = nvidia.read_stats(0, pci_bus="0000:01:00.0", runner=runner, pci_root=t)  # status ilegível -> consulta
        finally:
            nvidia.query_fields = orig
        self.assertEqual(calls[0][:2], ["-i", "0"])
        self.assertEqual(s["pstate"], "P0")
        self.assertEqual(s["busy"], 54)
        self.assertEqual(s["sclk"], 2460)
        self.assertEqual(s["vram_total"], 6141 * 1024 * 1024)
        self.assertEqual(s["temps"], {"gpu": 68.0})
        self.assertIsNone(s["power_cap"])   # fixture antiga não tem enforced.power.limit
        self.assertEqual(s["power_limits"], {"min": 5.0, "default": 60.0, "max": 75.0})
        self.assertEqual(s["reasons"], [])
        self.assertEqual(s["driver"], "580.196.07")


class KernelChecks(unittest.TestCase):
    nv = [{"vendor": "nvidia", "driver": "nvidia"}, {"vendor": "intel", "driver": "i915"}]

    def test_no_nvidia_gpu(self):
        self.assertEqual(nvidia.kernel_checks([{"vendor": "amd", "driver": "amdgpu"}], "", (None, "desconhecido")), [])

    def test_nouveau(self):
        rows = nvidia.kernel_checks([{"vendor": "nvidia", "driver": "nouveau"}], "", (None, "desconhecido"))
        self.assertEqual([r[0] for r in rows], ["warn"])
        self.assertIn("nouveau", rows[0][1])

    def test_driver_not_loaded(self):
        rows = nvidia.kernel_checks(self.nv, "", (None, "desconhecido"))
        self.assertEqual([r[0] for r in rows], ["warn"])

    def test_ok(self):
        rows = nvidia.kernel_checks(self.nv, "580.196.07", (True, "padrão do driver"))
        self.assertEqual([r[0] for r in rows], ["ok", "ok"])
        self.assertIn("580.196.07", rows[0][1])
        self.assertIn("modeset=1", rows[1][1])

    def test_modeset_off_explains_how(self):
        rows = nvidia.kernel_checks(self.nv, "570.153.02", (False, "cmdline"))
        self.assertEqual(rows[1][0], "warn")
        self.assertIn("/etc/modprobe.d/", rows[1][1])
        self.assertIn("update-initramfs -u", rows[1][1])
        self.assertIn("não edita", rows[1][1])

    def test_modeset_unknown_is_info_not_warning(self):
        rows = nvidia.kernel_checks(self.nv, "550.54", (None, "desconhecido"))
        self.assertEqual(rows[1][0], "info")


class Presentation(unittest.TestCase):
    def stats(self):
        d = SETS[[f"{x.parent.name}/{x.name}" for x in SETS].index("notebook4050-ondemand-wayland/jogo")]
        v = nvidia.parse_query(read(d / "smi_query.csv").splitlines()[0], fields_of(d))
        v["enforced.power.limit"] = 60.0
        return nvidia.stats_from_values(v)

    def test_format_stats(self):
        text = "\n".join(nvidia.format_stats(self.stats(), {"modeset": (True, "padrão do driver"), "session": "wayland",
                                                         "prime": "on-demand", "control": "auto"}))
        for needle in ("RTX 4050", "580.196.07", "pstate P0", "2460 MHz", "uso 54%", "4.1/6.0 GB", "68 °C",
                       "44 W / 60 W", "motivos de throttle: nenhum", "nvidia-drm.modeset: ligado (padrão do driver)",
                       "sessão: wayland", "prime-select: on-demand", "power/control: auto"):
            self.assertIn(needle, text)

    def test_format_stats_states(self):
        self.assertIn("em repouso", nvidia.format_stats({"suspended": True})[0])
        self.assertIn("Erro ao ler a GPU: x", nvidia.format_stats({"error": "x"})[0])
        self.assertIn("não verificado", nvidia.format_static({"modeset": (None, "desconhecido")}))
        self.assertEqual(nvidia.format_static({}), "")

    def test_requested_power_limit_never_uses_enforced(self):
        # pedido None e enforced < padrão (notebook com calor/bateria): restaura o padrão, não o enforced
        s = nvidia.stats_from_values({"power.limit": None, "enforced.power.limit": 35.0, "power.default_limit": 60.0,
                                      "power.min_limit": 5.0, "power.max_limit": 75.0})
        self.assertEqual(s["power_cap"], 35.0)
        self.assertEqual(nvidia.requested_power_limit(s), 60.0)
        s = nvidia.stats_from_values({"power.limit": 50.0, "enforced.power.limit": 35.0, "power.default_limit": 60.0})
        self.assertEqual(nvidia.requested_power_limit(s), 50.0)
        self.assertIsNone(nvidia.requested_power_limit(nvidia.stats_from_values({})))

    def test_runtime_control(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "0000:01:00.0" / "power"
            p.mkdir(parents=True)
            (p / "control").write_text("auto\n")
            self.assertEqual(nvidia.runtime_control("0000:01:00.0", t), "auto")
            self.assertIsNone(nvidia.runtime_control("0000:09:00.0", t))
        self.assertIsNone(nvidia.runtime_control(None))

    def test_read_supported_clocks(self):
        csv = read(EXTRA / "jogo" / "supported_clocks.csv")
        self.assertEqual(nvidia.read_supported_clocks(0, runner=lambda a: csv)[0], 3105)

        def boom(a):
            raise OSError("x")
        self.assertEqual(nvidia.read_supported_clocks(0, runner=boom), [])

    def test_read_stats_force_ignores_suspended(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "0000:01:00.0" / "power"
            p.mkdir(parents=True)
            (p / "runtime_status").write_text("suspended\n")
            runner = lambda a: "0, n, 1.0, 00000000:01:00.0\n"  # noqa: E731
            self.assertEqual(nvidia.read_stats(0, "0000:01:00.0", runner, pci_root=t), {"suspended": True})
            self.assertNotIn("suspended", nvidia.read_stats(0, "0000:01:00.0", runner, pci_root=t, check_suspended=False))


class RuntimePM(unittest.TestCase):
    def make(self, status):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        p = Path(t.name) / "0000:01:00.0" / "power"
        p.mkdir(parents=True)
        if status is not None:
            (p / "runtime_status").write_text(status + "\n")
        return t.name

    def test_suspended(self):
        self.assertTrue(nvidia.runtime_suspended("0000:01:00.0", self.make("suspended")))
        self.assertFalse(nvidia.runtime_suspended("0000:01:00.0", self.make("active")))
        self.assertIsNone(nvidia.runtime_suspended("0000:01:00.0", self.make(None)))
        self.assertIsNone(nvidia.runtime_suspended(None))

    def test_bus_normalization(self):
        self.assertTrue(nvidia.runtime_suspended("00000000:01:00.0", self.make("suspended")))

    def test_read_stats_does_not_query_when_suspended(self):
        def runner(args):
            raise AssertionError("nvidia-smi não pode ser chamado com a dGPU suspensa")

        s = nvidia.read_stats(0, pci_bus="0000:01:00.0", runner=runner, pci_root=self.make("suspended"))
        self.assertEqual(s, {"suspended": True})

    def test_runtime_fixtures_are_active(self):
        for d in SETS:
            self.assertIn("runtime_status: active", read(d / "runtime_pm.txt"))


class Modeset(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        (self.dir / "modprobe.d").mkdir()
        (self.dir / "usr").mkdir()
        self.kw = dict(param=str(self.dir / "modeset"), cmdline=str(self.dir / "cmdline"),
                       modprobe_dirs=(str(self.dir / "modprobe.d"), str(self.dir / "usr")), version="")

    def test_sysfs(self):
        (self.dir / "modeset").write_text("Y\n")
        self.assertEqual(nvidia.modeset(**self.kw), (True, "sysfs"))
        (self.dir / "modeset").write_text("N\n")
        self.assertEqual(nvidia.modeset(**self.kw), (False, "sysfs"))

    @unittest.skipIf(os.geteuid() == 0, "root lê qualquer arquivo")
    def test_unreadable_sysfs_falls_back(self):
        # caso real do notebook: o parâmetro existe mas dá Permission denied
        p = self.dir / "modeset"
        p.write_text("Y\n")
        p.chmod(0)
        self.assertEqual(nvidia.modeset(**self.kw), (None, "desconhecido"))
        (self.dir / "cmdline").write_text("quiet splash nvidia-drm.modeset=1\n")
        self.assertEqual(nvidia.modeset(**self.kw), (True, "cmdline"))
        p.chmod(stat.S_IRUSR | stat.S_IWUSR)

    def test_cmdline_beats_modprobe(self):
        (self.dir / "cmdline").write_text("ro nvidia_drm.modeset=0\n")
        (self.dir / "modprobe.d" / "n.conf").write_text("options nvidia-drm modeset=1\n")
        self.assertEqual(nvidia.modeset(**self.kw), (False, "cmdline"))

    def test_modprobe_conf(self):
        self.assertEqual(nvidia.modeset(**self.kw), (None, "desconhecido"))
        (self.dir / "modprobe.d" / "nvidia.conf").write_text("# options nvidia-drm modeset=1\noptions nvidia-drm modeset=0\n")
        self.assertEqual(nvidia.modeset(**self.kw), (False, "modprobe.d"))
        (self.dir / "usr" / "z.conf").write_text("options nvidia_drm modeset=1 fbdev=1  # comentário\n")
        self.assertEqual(nvidia.modeset(**self.kw), (True, "modprobe.d"))   # o último lido vence

    def conf(self, d, name, value):
        (self.dir / d).mkdir(exist_ok=True)
        (self.dir / d / name).write_text(f"options nvidia-drm modeset={value}\n")

    def prio_kw(self):
        # prioridade: /etc > /run > /usr/lib > /lib
        kw = dict(self.kw)
        kw["modprobe_dirs"] = tuple(str(self.dir / d) for d in ("etc", "run", "usrlib", "lib"))
        return kw

    def test_modprobe_alphabetical_across_dirs(self):
        self.conf("etc", "zz-user.conf", 0)
        self.conf("lib", "nvidia-kms.conf", 1)
        self.assertEqual(nvidia.modeset(**self.prio_kw()), (False, "modprobe.d"))

    def test_modprobe_same_name_higher_priority_wins(self):
        self.conf("etc", "nvidia.conf", 0)
        self.conf("lib", "nvidia.conf", 1)
        self.assertEqual(nvidia.modeset(**self.prio_kw()), (False, "modprobe.d"))

    def test_modprobe_only_lib(self):
        self.conf("lib", "nvidia.conf", 1)
        self.assertEqual(nvidia.modeset(**self.prio_kw()), (True, "modprobe.d"))

    def test_only_commented_line_is_ignored(self):
        (self.dir / "modprobe.d" / "a.conf").write_text("# options nvidia-drm modeset=1\n")
        self.assertEqual(nvidia.modeset(**self.kw), (None, "desconhecido"))

    def test_driver_default(self):
        self.kw["version"] = "580.196.07"
        self.assertEqual(nvidia.modeset(**self.kw), (True, "padrão do driver"))
        self.kw["version"] = "555.58"
        self.assertEqual(nvidia.modeset(**self.kw), (None, "desconhecido"))
        self.kw["version"] = "560.35.03"
        self.assertEqual(nvidia.modeset(**self.kw), (True, "padrão do driver"))


class Detection(unittest.TestCase):
    def make_drm(self, vendor, driver):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        pci = root / "pci" / "0000:01:00.0"
        pci.mkdir(parents=True)
        (pci / "vendor").write_text(vendor + "\n")
        drv = root / "drivers" / driver
        drv.mkdir(parents=True)
        os.symlink(drv, pci / "driver")
        drm = root / "drm"
        (drm / "card1").mkdir(parents=True)
        os.symlink(pci, drm / "card1" / "device")
        return str(drm)

    def test_driver_and_bus(self):
        drm = self.make_drm("0x10de", "nouveau")
        g = hardware.detect_gpus(drm)
        self.assertEqual(len(g), 1)
        self.assertEqual((g[0]["card"], g[0]["vendor"], g[0]["pci_id"]), ("card1", "nvidia", "0x10de"))
        self.assertEqual((g[0]["driver"], g[0]["pci_bus"]), ("nouveau", "0000:01:00.0"))
        self.assertTrue(nvidia.uses_nouveau(g))
        self.assertIsNone(nvidia.find_pci_bus(drm))

    def test_proprietary(self):
        drm = self.make_drm("0x10de", "nvidia")
        self.assertFalse(nvidia.uses_nouveau(hardware.detect_gpus(drm)))
        self.assertEqual(nvidia.find_pci_bus(drm), "0000:01:00.0")
        self.assertEqual(hardware.gpu_driver("card1", drm), "nvidia")
        self.assertEqual(hardware.gpu_driver("card9", drm), "")

    def test_fixture_drm_txt(self):
        # o drm.txt real do notebook: nvidia + i915
        lines = read(SETS[0] / "drm.txt").splitlines()
        self.assertTrue(any("driver=../../../../bus/pci/drivers/nvidia" in ln for ln in lines))
        self.assertTrue(any("drivers/i915" in ln for ln in lines))


if __name__ == "__main__":
    unittest.main()
