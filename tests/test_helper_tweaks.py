import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_amd import load_helper  # noqa: E402

UBUNTU = "[Service]\nType=dbus\nExecStart=/usr/sbin/thermald --systemd --dbus-enable --adaptive\nRestart=on-failure\n"
BASE = ["/usr/sbin/thermald", "--systemd", "--dbus-enable", "--adaptive"]


class FakeSystemctl:
    """Registra as chamadas ao systemctl; `fail` = conjunto de subcomandos que devolvem erro."""

    def __init__(self, fail=(), enabled="enabled"):
        self.calls, self.fail, self.enabled = [], set(fail), enabled

    def __call__(self, cmd, **kw):
        self.calls.append(cmd[1:])
        sub = cmd[1]
        if sub in self.fail:
            return subprocess.CompletedProcess(cmd, 1, "", f"{sub} falhou")
        out = self.enabled + "\n" if sub == "is-enabled" else ""
        return subprocess.CompletedProcess(cmd, 0, out, "")


class Pure(unittest.TestCase):
    def setUp(self):
        self.h = load_helper()

    def test_original_execstart(self):
        self.assertEqual(self.h.original_execstart(UBUNTU), BASE)
        self.assertEqual(self.h.original_execstart("[Service]\nExecStart=/usr/sbin/thermald --systemd\n"),
                         ["/usr/sbin/thermald", "--systemd"])
        # a última linha não vazia vale (ExecStart= vazio só reseta)
        self.assertEqual(self.h.original_execstart("ExecStart=/a/thermald --x\nExecStart=\n"), ["/a/thermald", "--x"])
        self.assertIsNone(self.h.original_execstart("[Service]\nExecStart=/usr/bin/outra-coisa --adaptive\n"))
        self.assertIsNone(self.h.original_execstart("[Service]\nExecStart=/usr/sbin/thermald 'aberta\n"))
        self.assertIsNone(self.h.original_execstart("[Service]\n"))

    def test_execstart_for(self):
        self.assertEqual(self.h.execstart_for("no-adaptive", BASE),
                         ["/usr/sbin/thermald", "--systemd", "--dbus-enable"])
        old = BASE + ["--config-file=/velho.xml"]
        self.assertEqual(self.h.execstart_for("custom", old, "/run/gpm/thermal-conf.xml"),
                         ["/usr/sbin/thermald", "--systemd", "--dbus-enable", "--config-file=/run/gpm/thermal-conf.xml"])
        self.assertEqual(self.h.execstart_for("no-adaptive", ["/x/thermald", "--config-file", "/a.xml", "--b"]),
                         ["/x/thermald", "--b"])
        with self.assertRaises(ValueError):
            self.h.execstart_for("custom", BASE)

    def test_dropin_text(self):
        text = self.h.dropin_text(["/usr/sbin/thermald", "--config-file=/run/gpm/a b.xml"])
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("#"))
        self.assertIn("Game Profile Manager", lines[0])
        i = lines.index("[Service]")
        self.assertEqual(lines[i + 1], "ExecStart=")
        self.assertEqual(lines[i + 2], "ExecStart=/usr/sbin/thermald '--config-file=/run/gpm/a b.xml'")

    def test_thermal_conf_xml(self):
        root = ET.fromstring(self.h.thermal_conf_xml(85))
        self.assertEqual(root.find(".//Temperature").text, "85000")
        self.assertIn("<Temperature>85000</Temperature>", self.h.thermal_conf_xml(85))
        self.assertEqual(ET.fromstring(self.h.thermal_conf_xml(60)).find(".//Temperature").text, "60000")

    def test_thermal_conf_xml_quiet_and_devices(self):
        xml = self.h.thermal_conf_xml(85, True)
        self.assertIn("<Preference>QUIET</Preference>", xml)
        self.assertNotIn("PERFORMANCE", xml)
        root = ET.fromstring(xml)
        self.assertEqual([n.text for n in root.findall(".//CoolingDevice/type")],
                         ["rapl_controller_mmio", "rapl_controller", "intel_pstate"])
        self.assertEqual([n.text for n in root.findall(".//CoolingDevice/index")], ["1", "2", "3"])
        self.assertEqual(root.find(".//TripPoint/Hyst").text, "3000")
        self.assertEqual({n.text for n in root.findall(".//SamplingPeriod")}, {"3"})
        sem = ET.fromstring(self.h.thermal_conf_xml(85, False))
        self.assertEqual([n.text for n in sem.findall(".//CoolingDevice/type")], ["rapl_controller", "intel_pstate"])
        self.assertNotIn("mmio", self.h.thermal_conf_xml(85))

    def test_tmpfiles_text(self):
        text = self.h.tmpfiles_text("-", "defer")
        lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
        self.assertEqual(lines, ["w /sys/kernel/mm/transparent_hugepage/defrag - - - - defer"])
        self.assertIn("Game Profile Manager", text.splitlines()[0])
        both = [ln for ln in self.h.tmpfiles_text("madvise", "never").splitlines() if ln.startswith("w ")]
        self.assertEqual(len(both), 2)


class Base(unittest.TestCase):
    def setUp(self):
        self.h = load_helper()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.unit = self.d / "thermald.service"
        self.unit.write_text(UBUNTU)
        self.dropin = {"run": str(self.d / "run/systemd/thermald.service.d/zz-gpm-tweak.conf"),
                       "etc": str(self.d / "etc/systemd/thermald.service.d/zz-gpm-tweak.conf")}
        self.conf = {"run": str(self.d / "run/gpm/thermal-conf.xml"), "etc": str(self.d / "etc/gpm/thermal-conf.xml")}
        self.thp = self.d / "thp"
        self.thp.mkdir()
        (self.thp / "enabled").write_text("always [madvise] never\n")
        (self.thp / "defrag").write_text("always defer defer+madvise [madvise] never\n")
        self.tmpfiles = str(self.d / "etc/tmpfiles.d/gpm-thp.conf")
        self.sc = FakeSystemctl()
        self.cpu_intel = self.d / "cpuinfo_intel"
        self.cpu_intel.write_text("processor\t: 0\nvendor_id\t: GenuineIntel\n")
        self.cpu_amd = self.d / "cpuinfo_amd"
        self.cpu_amd.write_text("processor\t: 0\nvendor_id\t: AuthenticAMD\n")

    def th(self, units=True, **over):
        kw = dict(systemctl="/fake/systemctl", dropin=self.dropin, thermal_conf=self.conf, run=self.sc)
        if units:   # só o thermald-mode lê a unidade original (e confere o fabricante da CPU)
            kw["units"] = ("/nao/existe", str(self.unit))
            kw["cpuinfo"] = str(self.cpu_intel)
        kw.update(over)
        return kw

    def call(self, fn, *a, **kw):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = fn(*a, **kw)
        return rc, err.getvalue()


CLEAN = [["unmask", "--runtime", "thermald"], ["unmask", "thermald"]]


class ThermaldMode(Base):
    def test_no_adaptive_order_and_files(self):
        rc, _ = self.call(self.h.cmd_thermald_mode, ["no-adaptive", "run"], **self.th())
        self.assertEqual(rc, 0)
        self.assertEqual(self.sc.calls, CLEAN + [["daemon-reload"], ["restart", "thermald"]])
        text = Path(self.dropin["run"]).read_text()
        self.assertIn("ExecStart=\nExecStart=/usr/sbin/thermald --systemd --dbus-enable\n", text)
        self.assertFalse(os.path.exists(self.dropin["etc"]))
        self.assertEqual(os.stat(self.dropin["run"]).st_mode & 0o777, 0o644)

    def test_amd_refuses_exit_3_and_touches_nothing(self):
        rc, err = self.call(self.h.cmd_thermald_mode, ["no-adaptive", "run"], **self.th(cpuinfo=str(self.cpu_amd)))
        self.assertEqual(rc, 3)
        self.assertIn("thermald não controla CPU AMD", err)
        self.assertEqual(self.sc.calls, [])
        self.assertFalse(os.path.exists(self.dropin["run"]))
        self.assertFalse(os.path.exists(self.conf["run"]))

    def test_missing_cpuinfo_is_not_amd(self):
        rc, _ = self.call(self.h.cmd_thermald_mode, ["no-adaptive", "run"], **self.th(cpuinfo="/nao/existe"))
        self.assertEqual(rc, 0)

    def test_restore_not_blocked_on_amd(self):
        Path(self.dropin["run"]).parent.mkdir(parents=True)
        Path(self.dropin["run"]).write_text("[Service]\n")
        rc, _ = self.call(self.h.cmd_thermald_restore, [], **self.th(units=False))
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.dropin["run"]))

    def test_custom_writes_xml_and_etc_dropin(self):
        rc, _ = self.call(self.h.cmd_thermald_mode, ["custom", "etc", "85"], **self.th())
        self.assertEqual(rc, 0)
        self.assertIn("<Temperature>85000</Temperature>", Path(self.conf["etc"]).read_text())
        self.assertIn(f"--config-file={self.conf['etc']}", Path(self.dropin["etc"]).read_text())
        self.assertEqual(os.stat(self.conf["etc"]).st_mode & 0o777, 0o644)
        self.assertEqual(os.stat(os.path.dirname(self.conf["etc"])).st_mode & 0o777, 0o755)
        self.assertEqual(self.sc.calls[-2:], [["daemon-reload"], ["restart", "thermald"]])

    def test_previous_state_is_cleaned(self):
        self.call(self.h.cmd_thermald_mode, ["custom", "etc", "70"], **self.th())
        self.call(self.h.cmd_thermald_mode, ["no-adaptive", "run"], **self.th())
        self.assertFalse(os.path.exists(self.dropin["etc"]))
        self.assertFalse(os.path.exists(self.conf["etc"]))
        self.assertTrue(os.path.exists(self.dropin["run"]))

    def test_stopped_run_and_etc(self):
        rc, _ = self.call(self.h.cmd_thermald_mode, ["stopped", "run"], **self.th())
        self.assertEqual((rc, self.sc.calls), (0, CLEAN + [["mask", "--runtime", "thermald"], ["stop", "thermald"]]))
        self.sc.calls.clear()
        rc, _ = self.call(self.h.cmd_thermald_mode, ["stopped", "etc"], **self.th())
        self.assertEqual((rc, self.sc.calls), (0, CLEAN + [["mask", "thermald"], ["stop", "thermald"]]))
        self.assertFalse(os.path.exists(self.dropin["run"]))

    def test_unexpected_unit_exit_4(self):
        self.unit.write_text("[Service]\nExecStart=/usr/bin/outra\n")
        rc, err = self.call(self.h.cmd_thermald_mode, ["no-adaptive", "run"], **self.th())
        self.assertEqual(rc, 4)
        self.assertIn("unidade do thermald não encontrada ou ExecStart inesperado", err)
        self.assertFalse(os.path.exists(self.dropin["run"]))
        rc, _ = self.call(self.h.cmd_thermald_mode, ["custom", "run", "80"], **self.th(units=("/nao/existe",)))
        self.assertEqual(rc, 4)

    def test_systemctl_failure_exit_4_with_stderr(self):
        self.sc.fail = {"restart"}
        rc, err = self.call(self.h.cmd_thermald_mode, ["no-adaptive", "run"], **self.th())
        self.assertEqual(rc, 4)
        self.assertIn("restart falhou", err)
        self.sc.fail = {"stop"}
        rc, err = self.call(self.h.cmd_thermald_mode, ["stopped", "run"], **self.th())
        self.assertEqual(rc, 4)
        self.assertIn("stop falhou", err)

    def test_cleanup_errors_are_ignored(self):
        self.sc.fail = {"unmask"}
        rc, _ = self.call(self.h.cmd_thermald_mode, ["no-adaptive", "run"], **self.th())
        self.assertEqual(rc, 0)

    def test_systemctl_oserror_exit_4(self):
        def boom(*a, **k):
            raise OSError("sem systemctl")
        rc, _ = self.call(self.h.cmd_thermald_mode, ["stopped", "run"], **self.th(run=boom))
        self.assertEqual(rc, 4)

    def test_validation_exit_2_and_nothing_runs(self):
        bad = [[], ["custom", "run"], ["custom", "run", "59"], ["custom", "run", "96"], ["custom", "run", "8x"],
               ["custom", "run", "85", "1"], ["no-adaptive", "run", "85"], ["stopped", "run", "70"],
               ["no-adaptive", "boot"], ["no-adaptive", "RUN"], ["padrao", "run"], ["no-adaptive"],
               ["custom", "run", "-70"], ["custom", "run", "85; id"]]
        for args in bad:
            with self.subTest(args=args):
                rc, _ = self.call(self.h.cmd_thermald_mode, args, **self.th())
                self.assertEqual(rc, 2)
        self.assertEqual(self.sc.calls, [])
        self.assertFalse(os.path.exists(self.dropin["run"]))

    def test_temperature_bounds_accepted(self):
        for t in ("60", "95"):
            self.assertEqual(self.call(self.h.cmd_thermald_mode, ["custom", "run", t], **self.th())[0], 0)


class ThermaldRestore(Base):
    def test_restore_removes_everything_and_restarts_when_enabled(self):
        self.call(self.h.cmd_thermald_mode, ["custom", "etc", "80"], **self.th())
        self.call(self.h.cmd_thermald_mode, ["custom", "run", "80"], **self.th())
        self.sc.calls.clear()
        rc, _ = self.call(self.h.cmd_thermald_restore, [], **self.th(units=False))
        self.assertEqual(rc, 0)
        for key in ("run", "etc"):
            self.assertFalse(os.path.exists(self.dropin[key]))
            self.assertFalse(os.path.exists(self.conf[key]))
            self.assertFalse(os.path.exists(os.path.dirname(self.conf[key])))
        self.assertEqual(self.sc.calls, CLEAN + [["daemon-reload"], ["is-enabled", "thermald"], ["restart", "thermald"]])

    def test_restore_does_not_restart_when_not_enabled(self):
        self.sc.enabled = "disabled"
        rc, _ = self.call(self.h.cmd_thermald_restore, [], **self.th(units=False))
        self.assertEqual(rc, 0)   # mesmo sem nada para remover
        self.assertNotIn(["restart", "thermald"], self.sc.calls)

    def test_restore_keeps_nonempty_gpm_dir(self):
        os.makedirs(os.path.dirname(self.conf["etc"]))
        Path(os.path.dirname(self.conf["etc"]), "outro.xml").write_text("x")
        self.call(self.h.cmd_thermald_restore, [], **self.th(units=False))
        self.assertTrue(os.path.isdir(os.path.dirname(self.conf["etc"])))

    def test_restore_rejects_arguments(self):
        self.assertEqual(self.call(self.h.cmd_thermald_restore, ["x"], **self.th(units=False))[0], 2)


class Thp(Base):
    def kw(self):
        return dict(thp=str(self.thp), tmpfiles=self.tmpfiles)

    def test_set_writes_and_persists_only_with_etc(self):
        rc, _ = self.call(self.h.cmd_thp_set, ["-", "defer", "etc"], **self.kw())
        self.assertEqual(rc, 0)
        self.assertEqual((self.thp / "defrag").read_text(), "defer")
        self.assertEqual((self.thp / "enabled").read_text(), "always [madvise] never\n")   # '-' não mexe
        self.assertIn("defrag - - - - defer", Path(self.tmpfiles).read_text())
        rc, _ = self.call(self.h.cmd_thp_set, ["never", "-", "run"], **self.kw())
        self.assertEqual(rc, 0)
        self.assertEqual((self.thp / "enabled").read_text(), "never")
        self.assertFalse(os.path.exists(self.tmpfiles))

    def test_set_validation_exit_2(self):
        bad = [["-", "-", "run"], ["sempre", "defer", "run"], ["madvise", "defer+x", "run"], ["madvise", "defer", "boot"],
               ["madvise", "defer"], ["madvise", "defer", "run", "x"], ["../enabled", "-", "run"], ["defer", "-", "run"]]
        for args in bad:
            with self.subTest(args=args):
                self.assertEqual(self.call(self.h.cmd_thp_set, args, **self.kw())[0], 2)
        self.assertEqual((self.thp / "defrag").read_text().split()[0], "always")
        self.assertFalse(os.path.exists(self.tmpfiles))

    def test_restore_writes_values_and_removes_tmpfiles(self):
        self.call(self.h.cmd_thp_set, ["never", "defer+madvise", "etc"], **self.kw())
        rc, _ = self.call(self.h.cmd_thp_restore, ["madvise", "madvise"], **self.kw())
        self.assertEqual(rc, 0)
        self.assertEqual(((self.thp / "enabled").read_text(), (self.thp / "defrag").read_text()), ("madvise", "madvise"))
        self.assertFalse(os.path.exists(self.tmpfiles))
        for args in (["-", "madvise"], ["madvise"], ["x", "madvise"]):
            self.assertEqual(self.call(self.h.cmd_thp_restore, args, **self.kw())[0], 2)

    def test_write_failure_exit_4(self):
        rc, err = self.call(self.h.cmd_thp_set, ["never", "-", "run"], thp=str(self.d / "nao-existe"), tmpfiles=self.tmpfiles)
        self.assertEqual(rc, 4)
        self.assertIn("enabled", err)


class RestoreAll(Base):
    def kw(self, **over):
        kw = self.th(units=False, thp=str(self.thp), tmpfiles=self.tmpfiles)
        kw.update(over)
        return kw

    def test_both_parts(self):
        self.call(self.h.cmd_thermald_mode, ["no-adaptive", "etc"], **self.th())
        self.call(self.h.cmd_thp_set, ["never", "defer", "etc"], thp=str(self.thp), tmpfiles=self.tmpfiles)
        rc, _ = self.call(self.h.cmd_tweaks_restore_all, ["madvise", "madvise"], **self.kw())
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.dropin["etc"]))
        self.assertFalse(os.path.exists(self.tmpfiles))
        self.assertEqual((self.thp / "enabled").read_text(), "madvise")

    def test_thp_continues_when_thermald_fails(self):
        self.sc.fail = {"daemon-reload"}
        rc, err = self.call(self.h.cmd_tweaks_restore_all, ["madvise", "never"], **self.kw())
        self.assertEqual(rc, 4)
        self.assertIn("daemon-reload falhou", err)
        self.assertEqual((self.thp / "defrag").read_text(), "never")

    def test_thermald_continues_when_thp_fails(self):
        Path(self.dropin["run"]).parent.mkdir(parents=True)
        Path(self.dropin["run"]).write_text("x")
        rc, err = self.call(self.h.cmd_tweaks_restore_all, ["madvise", "never"], **self.kw(thp=str(self.d / "nao-existe")))
        self.assertEqual(rc, 4)
        self.assertIn("THP", err)
        self.assertFalse(os.path.exists(self.dropin["run"]))

    def test_validation(self):
        for args in ([], ["madvise"], ["-", "never"], ["x", "never"]):
            self.assertEqual(self.call(self.h.cmd_tweaks_restore_all, args, **self.kw())[0], 2)
        self.assertEqual(self.sc.calls, [])


class Rapl(Base):
    def setUp(self):
        super().setUp()
        self.dom = {}
        for key, (limit, mx) in {"mmio": (20000000, 45000000), "msr": (55000000, 45000000)}.items():
            d = self.d / "powercap" / key
            d.mkdir(parents=True)
            (d / "constraint_0_name").write_text("long_term\n")
            (d / "constraint_0_power_limit_uw").write_text(f"{limit}\n")
            (d / "constraint_0_max_power_uw").write_text(f"{mx}\n")
            (d / "constraint_1_name").write_text("short_term\n")
            (d / "constraint_1_power_limit_uw").write_text("64000000\n")
            (d / "constraint_1_max_power_uw").write_text("0\n")
            self.dom[key] = str(d)

    def limit(self, key):
        return int((Path(self.dom[key]) / "constraint_0_power_limit_uw").read_text())

    def test_max_raises_only_below(self):
        rc, _ = self.call(self.h.cmd_rapl_pl1_max, [], domains=self.dom)
        self.assertEqual(rc, 0)
        self.assertEqual(self.limit("mmio"), 45000000)
        self.assertEqual(self.limit("msr"), 55000000)   # acima do máximo: não mexe
        self.assertEqual(int((Path(self.dom["mmio"]) / "constraint_1_power_limit_uw").read_text()), 64000000)

    def test_max_without_rapl_and_extra_args(self):
        rc, err = self.call(self.h.cmd_rapl_pl1_max, [], domains={"mmio": str(self.d / "nada")})
        self.assertEqual(rc, 3)
        self.assertIn("sem RAPL Intel", err)
        self.assertEqual(self.call(self.h.cmd_rapl_pl1_max, ["x"], domains=self.dom)[0], 2)

    def test_max_write_failure(self):
        os.chmod(Path(self.dom["mmio"], "constraint_0_power_limit_uw"), 0o444)   # como um limite travado pelo firmware
        if os.access(Path(self.dom["mmio"], "constraint_0_power_limit_uw"), os.W_OK):
            self.skipTest("rodando como root: o chmod não impede a escrita")
        self.assertEqual(self.call(self.h.cmd_rapl_pl1_max, [], domains=self.dom)[0], 4)

    def test_restore(self):
        rc, _ = self.call(self.h.cmd_rapl_pl1_restore, ["20000000", "-"], domains=self.dom)
        self.assertEqual(rc, 0)
        self.assertEqual(self.limit("mmio"), 20000000)
        self.assertEqual(self.limit("msr"), 55000000)
        self.assertEqual(self.call(self.h.cmd_rapl_pl1_restore, ["-", "30000000"], domains=self.dom)[0], 0)
        self.assertEqual(self.limit("msr"), 30000000)
        self.assertEqual(self.call(self.h.cmd_rapl_pl1_restore, ["-", "-"], domains=self.dom)[0], 0)

    def test_restore_validation(self):
        for args in (["46000000", "-"], ["abc", "-"], ["1000", "-"], ["-1", "-"], ["-"], ["-", "-", "-"]):
            self.assertEqual(self.call(self.h.cmd_rapl_pl1_restore, args, domains=self.dom)[0], 2, args)
        self.assertEqual(self.limit("mmio"), 20000000)
        self.assertEqual(self.call(self.h.cmd_rapl_pl1_restore, ["20000000", "-"],
                                   domains={"msr": self.dom["msr"]})[0], 3)

    def test_restore_all_with_pl1(self):
        kw = dict(self.th(units=False, thp=str(self.thp), tmpfiles=self.tmpfiles), domains=self.dom)
        self.assertEqual(self.call(self.h.cmd_tweaks_restore_all, ["madvise", "madvise"], **kw)[0], 0)
        self.assertEqual(self.limit("mmio"), 20000000)   # 2 argumentos: PL1 intocado
        self.assertEqual(self.call(self.h.cmd_tweaks_restore_all,
                                   ["madvise", "madvise", "30000000", "40000000"], **kw)[0], 0)
        self.assertEqual((self.limit("mmio"), self.limit("msr")), (30000000, 40000000))
        rc, _ = self.call(self.h.cmd_tweaks_restore_all, ["madvise", "madvise", "30000000"], **kw)
        self.assertEqual(rc, 2)
        rc, _ = self.call(self.h.cmd_tweaks_restore_all, ["madvise", "madvise", "-", "-", "-"], **kw)
        self.assertEqual(rc, 2)

    def test_restore_all_pl1_continues_after_thp_failure(self):
        kw = dict(self.th(units=False, thp=str(self.d / "nao-existe"), tmpfiles=self.tmpfiles), domains=self.dom)
        rc, err = self.call(self.h.cmd_tweaks_restore_all, ["madvise", "madvise", "30000000", "-"], **kw)
        self.assertEqual(rc, 4)
        self.assertEqual(self.limit("mmio"), 30000000)


class Zram(Base):
    def setUp(self):
        super().setUp()
        self.gen = self.d / "zram-generator"
        self.gen.write_text("")
        self.zconf = self.d / "etc/systemd/zram-generator.conf"

    def en(self, **over):
        kw = dict(conf=str(self.zconf), generator=str(self.gen), systemctl="/fake/systemctl", run=self.sc)
        kw.update(over)
        return kw

    def test_enable_without_generator_exit_3(self):
        rc, err = self.call(self.h.cmd_zram_enable, [], **self.en(generator=str(self.d / "nao-existe")))
        self.assertEqual(rc, 3)
        self.assertIn("não instalado", err)
        self.assertEqual(self.sc.calls, [])

    def test_enable_refuses_foreign_file(self):
        self.zconf.parent.mkdir(parents=True)
        self.zconf.write_text("[zram0]\nzram-size = 1024\n")
        rc, err = self.call(self.h.cmd_zram_enable, [], **self.en())
        self.assertEqual(rc, 4)
        self.assertIn("criado fora do app", err)
        self.assertEqual(self.zconf.read_text(), "[zram0]\nzram-size = 1024\n")
        self.assertEqual(self.sc.calls, [])

    def test_enable_writes_and_starts(self):
        rc, _ = self.call(self.h.cmd_zram_enable, [], **self.en())
        self.assertEqual(rc, 0)
        text = self.zconf.read_text()
        self.assertTrue(text.startswith("# gerado pelo game-profile-manager\n"))
        self.assertIn("zram-size = min(ram / 2, 8192)", text)
        self.assertIn("compression-algorithm = zstd", text)
        self.assertEqual(self.sc.calls, [["daemon-reload"], ["start", "systemd-zram-setup@zram0.service"]])
        self.assertEqual(self.zconf.stat().st_mode & 0o777, 0o644)
        # reativar sobrescreve o arquivo do app
        self.assertEqual(self.call(self.h.cmd_zram_enable, [], **self.en())[0], 0)

    def test_enable_systemctl_failure_exit_4(self):
        self.sc.fail = {"start"}
        rc, err = self.call(self.h.cmd_zram_enable, [], **self.en())
        self.assertEqual(rc, 4)
        self.assertIn("start falhou", err)

    def test_disable_removes_only_marked_file(self):
        self.call(self.h.cmd_zram_enable, [], **self.en())
        self.sc.calls.clear()
        self.sc.fail = {"stop"}   # falha do stop não é fatal
        rc, _ = self.call(self.h.cmd_zram_disable, [], conf=str(self.zconf), systemctl="/fake/systemctl", run=self.sc)
        self.assertEqual(rc, 0)
        self.assertFalse(self.zconf.exists())
        self.assertEqual(self.sc.calls, [["stop", "systemd-zram-setup@zram0.service"], ["daemon-reload"]])
        self.zconf.write_text("[zram0]\n")
        rc, _ = self.call(self.h.cmd_zram_disable, [], conf=str(self.zconf), systemctl="/fake/systemctl", run=self.sc)
        self.assertEqual(rc, 0)
        self.assertEqual(self.zconf.read_text(), "[zram0]\n")

    def test_extra_arguments_exit_2(self):
        self.assertEqual(self.call(self.h.cmd_zram_enable, ["x"], **self.en())[0], 2)
        self.assertEqual(self.call(self.h.cmd_zram_disable, ["x"], conf=str(self.zconf), systemctl="/fake/systemctl",
                                   run=self.sc)[0], 2)
        self.assertEqual(self.sc.calls, [])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.h.main(["x", "zram-enable", "y"]), 2)
            self.assertEqual(self.h.main(["x", "zram-disable", "y"]), 2)


class Dispatch(unittest.TestCase):
    def test_main_rejects_bad_new_commands(self):
        h = load_helper()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for argv in (["thermald-mode"], ["thermald-mode", "custom", "run"], ["thermald-restore", "x"],
                         ["thp-set", "-", "-", "run"], ["thp-restore", "madvise"], ["tweaks-restore-all"]):
                with self.subTest(argv=argv):
                    self.assertEqual(h.main(["x", *argv]), 2)

    def test_python_side_matches_helper_validation(self):
        from gpm import tweaks
        h = load_helper()
        calls = []
        from gpm.gpu import helper
        orig = helper.run_helper
        helper.run_helper = lambda a: calls.append(a) or (True, "")
        try:
            tweaks.thermald_mode("custom", "etc", 85)
            tweaks.thermald_mode("stopped", "run")
            tweaks.thermald_restore()
            tweaks.thp_set("never", None, "run")
            tweaks.thp_restore("madvise", "madvise")
            tweaks.restore_all("madvise", "defer")
            tweaks.zram_enable()
            tweaks.zram_disable()
        finally:
            helper.run_helper = orig
        self.assertEqual(calls, [["thermald-mode", "custom", "etc", "85"], ["thermald-mode", "stopped", "run"],
                                 ["thermald-restore"], ["thp-set", "never", "-", "run"],
                                 ["thp-restore", "madvise", "madvise"], ["tweaks-restore-all", "madvise", "defer"],
                                 ["zram-enable"], ["zram-disable"]])
        self.assertEqual(h.validate_thermald_mode(calls[0][1:]), ("custom", "etc", 85))
        self.assertEqual(h.validate_thermald_mode(calls[1][1:]), ("stopped", "run", None))
        self.assertEqual(h.validate_thp_set(calls[3][1:]), ("never", "-", "run"))
        self.assertEqual(h.validate_thp_values(calls[4][1:]), ("madvise", "madvise"))


if __name__ == "__main__":
    unittest.main()
