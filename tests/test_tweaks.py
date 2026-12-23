import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gpm import tweaks  # noqa: E402

ADAPTIVE = "{ path=/usr/sbin/thermald ; argv[]=/usr/sbin/thermald --systemd --dbus-enable --adaptive ; ignore_errors=no }"
PLAIN = "{ path=/usr/sbin/thermald ; argv[]=/usr/sbin/thermald --systemd --dbus-enable ; ignore_errors=no }"
CUSTOM = ("{ path=/usr/sbin/thermald ; argv[]=/usr/sbin/thermald --systemd --dbus-enable "
          "--config-file=/etc/gpm/thermal-conf.xml ; ignore_errors=no }")
XML = "<ThermalConfiguration><Platform><TripPoint><Temperature>82000</Temperature></TripPoint></Platform></ThermalConfiguration>"


def fake_run(active="active", enabled="enabled", execstart=ADAPTIVE):
    def run(cmd, **kw):
        if cmd[0] != "systemctl":
            return subprocess.CompletedProcess(cmd, 1, "", "")
        sub = cmd[1]
        out = {"is-active": active, "is-enabled": enabled, "show": execstart}[sub]
        return subprocess.CompletedProcess(cmd, 0, out + "\n", "")
    return run


class TweaksStatus(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.put("usr/lib/systemd/system/thermald.service", "[Service]\n")
        self.put("sys/kernel/mm/transparent_hugepage/enabled", "always [madvise] never\n")
        self.put("sys/kernel/mm/transparent_hugepage/defrag", "always defer defer+madvise [madvise] never\n")

    def put(self, rel, text=""):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def status(self, **kw):
        return tweaks.tweaks_status(run=fake_run(**kw), root=str(self.root), state_dict={})

    def test_amd_without_leftover(self):
        self.put("proc/cpuinfo", "processor\t: 0\nvendor_id\t: AuthenticAMD\n")
        st = self.status()
        self.assertEqual((st["thermald"]["supported"], st["thermald"]["leftover"]), (False, False))
        self.assertEqual(tweaks.active_summary(st), [])

    def test_amd_with_leftover(self):
        self.put("proc/cpuinfo", "vendor_id\t: AuthenticAMD\n")
        self.put("run/systemd/system/thermald.service.d/zz-gpm-tweak.conf")
        st = self.status(execstart=PLAIN)
        self.assertTrue(st["thermald"]["leftover"])
        self.assertEqual(tweaks.active_summary(st),
                         ["thermald: ajuste antigo do app sem efeito (CPU AMD; use Restaurar)"])

    def test_intel_supported(self):
        self.put("proc/cpuinfo", "vendor_id\t: GenuineIntel\n")
        st = self.status()
        self.assertEqual((st["thermald"]["supported"], st["thermald"]["leftover"]), (True, False))
        self.assertTrue(self.status()["thermald"]["supported"])  # sem cpuinfo: desconhecido, suportado

    def test_padrao(self):
        st = self.status()
        th = st["thermald"]
        self.assertEqual((th["installed"], th["active"], th["enabled"], th["adaptive"], th["mode"], th["persist"]),
                         (True, True, "enabled", True, "padrao", None))
        self.assertEqual(st["thp"], {"enabled": "madvise", "defrag": "madvise", "persist": False, "original": None})
        self.assertEqual(tweaks.active_summary(st), [])

    def test_no_adaptive_run(self):
        self.put("run/systemd/system/thermald.service.d/zz-gpm-tweak.conf")
        th = self.status(execstart=PLAIN)["thermald"]
        self.assertEqual((th["mode"], th["persist"], th["adaptive"]), ("no-adaptive", "run", False))
        self.assertEqual(tweaks.active_summary(self.status(execstart=PLAIN)), ["thermald sem --adaptive (até reiniciar)"])

    def test_custom_etc_reads_temperature(self):
        self.put("etc/systemd/system/thermald.service.d/zz-gpm-tweak.conf")
        self.put("etc/gpm/thermal-conf.xml", XML)
        th = self.status(execstart=CUSTOM)["thermald"]
        self.assertEqual((th["mode"], th["persist"], th["custom_temp_c"]), ("custom", "etc", 82))

    def test_custom_conf_outdated(self):
        self.assertFalse(tweaks.custom_conf_outdated(str(self.root)))
        self.put("run/gpm/thermal-conf.xml", XML)
        self.assertFalse(tweaks.custom_conf_outdated(str(self.root)))
        self.put("run/gpm/thermal-conf.xml", XML.replace("<Platform>", "<Platform><Preference>PERFORMANCE</Preference>"))
        self.assertTrue(tweaks.custom_conf_outdated(str(self.root)))

    def test_stopped_with_runtime_mask(self):
        link = self.root / "run/systemd/system/thermald.service"
        link.parent.mkdir(parents=True)
        link.symlink_to("/dev/null")
        th = self.status(active="inactive", enabled="masked-runtime", execstart="")["thermald"]
        self.assertEqual((th["mode"], th["persist"], th["active"]), ("stopped", "run", False))

    def test_stopped_with_etc_mask(self):
        link = self.root / "etc/systemd/system/thermald.service"
        link.parent.mkdir(parents=True)
        link.symlink_to("/dev/null")
        th = self.status(active="inactive", enabled="masked", execstart="")["thermald"]
        self.assertEqual((th["mode"], th["persist"]), ("stopped", "etc"))

    def test_outro_override_made_outside_the_app(self):
        self.put("etc/systemd/system/thermald.service.d/override.conf", "[Service]\nExecStart=\n")
        th = self.status(execstart=PLAIN)["thermald"]
        self.assertEqual((th["mode"], th["persist"]), ("outro", None))
        self.assertIn("fora do app", tweaks.active_summary(self.status(execstart=PLAIN))[0])

    def test_thp_persist_and_not_installed(self):
        self.put("etc/tmpfiles.d/gpm-thp.conf")
        self.assertTrue(self.status()["thp"]["persist"])
        (self.root / "usr/lib/systemd/system/thermald.service").unlink()
        th = self.status()["thermald"]
        self.assertEqual((th["installed"], th["mode"]), (False, "padrao"))

    def test_thp_summary(self):
        base = {"enabled": "always", "defrag": "madvise"}
        f = tweaks.active_summary
        self.assertEqual(f({"thp": {**base, "persist": False, "original": ["madvise", "madvise"]}}),
                         ["THP enabled=always defrag=madvise (até reiniciar)"])
        self.assertEqual(f({"thp": {**base, "persist": False, "original": ["always", "madvise"]}}), [])
        self.assertEqual(f({"thp": {**base, "persist": False, "original": None}}), [])
        self.assertEqual(f({"thp": {**base, "persist": True, "original": None}}),
                         ["THP enabled=always defrag=madvise (permanente)"])

    def test_systemctl_missing_is_harmless(self):
        def boom(*a, **k):
            raise FileNotFoundError("systemctl")
        th = tweaks.tweaks_status(run=boom, root=str(self.root))["thermald"]
        self.assertEqual((th["active"], th["enabled"], th["mode"]), (False, "", "padrao"))


class ThpOriginal(unittest.TestCase):
    def test_remember_does_not_overwrite(self):
        st = {"outra": 1}
        tweaks.remember_thp_original(st, {"enabled": "madvise", "defrag": "madvise", "persist": False, "original": None})
        tweaks.remember_thp_original(st, {"enabled": "always", "defrag": "defer", "persist": False})
        self.assertEqual(tweaks.thp_original(st), ("madvise", "madvise"))
        self.assertEqual(st["outra"], 1)
        tweaks.forget_thp_original(st)
        self.assertIsNone(tweaks.thp_original(st))
        tweaks.remember_thp_original(st, {"enabled": "always", "defrag": "defer", "persist": False})
        self.assertEqual(tweaks.thp_original(st), ("always", "defer"))

    def test_unreadable_thp_not_remembered(self):
        st = {}
        tweaks.remember_thp_original(st, {"enabled": "", "defrag": "", "persist": False})
        self.assertIsNone(tweaks.thp_original(st))


class RaplStatus(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.put("proc/sys/kernel/random/boot_id", "boot-A\n")
        self.set_domain("mmio", 20000000, 45000000)
        self.set_domain("msr", 55000000, 45000000)

    def put(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def set_domain(self, key, limit, mx):
        base = {"mmio": "sys/class/powercap/intel-rapl-mmio:0", "msr": "sys/class/powercap/intel-rapl:0"}[key]
        self.put(f"{base}/constraint_0_name", "long_term\n")
        self.put(f"{base}/constraint_0_power_limit_uw", f"{limit}\n")
        self.put(f"{base}/constraint_0_max_power_uw", f"{mx}\n")

    def status(self, st=None):
        return tweaks.rapl_status(str(self.root), st if st is not None else {})

    def test_below_max_and_at_max(self):
        r = self.status()
        self.assertEqual((r["available"], r["effective_w"], r["max_w"], r["below_max"], r["raised"]),
                         (True, 20.0, 45.0, True, False))
        self.assertEqual(r["domains"]["msr"], {"pl1_uw": 55000000, "max_uw": 45000000})
        self.set_domain("mmio", 45000000, 45000000)
        self.assertFalse(self.status()["below_max"])

    def test_unavailable(self):
        empty = tweaks.rapl_status(str(self.root / "nada"), {})
        self.assertEqual((empty["available"], empty["effective_w"], empty["max_w"], empty["below_max"]),
                         (False, None, None, False))

    def test_original_same_boot_and_other_boot(self):
        st = {}
        r = self.status()
        tweaks.remember_rapl_original(st, r, "boot-A")
        # só o domínio abaixo do máximo é guardado (o MSR a 55 W já está acima)
        self.assertEqual(st["tweaks"]["rapl_original"], {"boot_id": "boot-A", "mmio_uw": 20000000, "msr_uw": None})
        tweaks.remember_rapl_original(st, {"domains": {"mmio": {"pl1_uw": 30000000, "max_uw": 45000000}}}, "boot-A")
        self.assertEqual(tweaks.rapl_original(st, "boot-A"), (20000000, None))   # não sobrescreve no mesmo boot
        self.assertIsNone(tweaks.rapl_original(st, "boot-B"))
        tweaks.remember_rapl_original(st, {"domains": {"mmio": {"pl1_uw": 30000000, "max_uw": 45000000}}}, "boot-B")
        self.assertEqual(tweaks.rapl_original(st, "boot-B"), (30000000, None))   # outro boot substitui
        tweaks.forget_rapl_original(st)
        self.assertIsNone(tweaks.rapl_original(st, "boot-B"))
        self.assertEqual(tweaks.read_boot_id(str(self.root)), "boot-A")
        self.assertEqual(tweaks.read_boot_id(str(self.root / "nada")), "")

    def test_nvidia_previous_current(self):
        root = str(self.root)
        st = {"nvidia_previous": {"power_limit": 60.0, "boot_id": "boot-A"}}
        self.assertEqual(tweaks.nvidia_previous_current(st, root), st["nvidia_previous"])
        st["nvidia_previous"]["boot_id"] = "boot-B"
        self.assertIsNone(tweaks.nvidia_previous_current(st, root))
        self.assertIsNone(tweaks.nvidia_previous_current({"nvidia_previous": {"power_limit": 60.0}}, root))
        self.assertIsNone(tweaks.nvidia_previous_current({}, root))

    def test_raised_and_summary(self):
        st = {}
        tweaks.remember_rapl_original(st, self.status(), "boot-A")
        self.assertFalse(self.status(st)["raised"])
        self.set_domain("mmio", 45000000, 45000000)
        r = self.status(st)
        self.assertTrue(r["raised"])
        self.assertEqual(tweaks.active_summary({"rapl": r}), ["PL1 da CPU no máximo (45 W, até reiniciar)"])
        st["tweaks"]["rapl_original"]["boot_id"] = "outro"
        self.assertFalse(self.status(st)["raised"])

    def test_tweaks_status_has_rapl(self):
        st = tweaks.tweaks_status(run=fake_run(), root=str(self.root), state_dict={})
        self.assertTrue(st["rapl"]["available"])

    def test_restore_all_arguments(self):
        from unittest import mock
        with mock.patch("gpm.tweaks.helper.run_helper", return_value=(True, "")) as rh:
            tweaks.restore_all("madvise", "defer")
            tweaks.restore_all("madvise", "defer", rapl=(20000000, None))
            tweaks.rapl_pl1_restore(None, 30000000)
            tweaks.rapl_pl1_max()
        self.assertEqual([c.args[0] for c in rh.call_args_list],
                         [["tweaks-restore-all", "madvise", "defer"],
                          ["tweaks-restore-all", "madvise", "defer", "20000000", "-"],
                          ["rapl-pl1-restore", "-", "30000000"], ["rapl-pl1-max"]])


class ZramManaged(unittest.TestCase):
    def test_only_marked_file_counts(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(tweaks.zram_managed(d))
            conf = Path(d) / "etc/systemd/zram-generator.conf"
            conf.parent.mkdir(parents=True)
            conf.write_text("[zram0]\nzram-size = 1024\n")
            self.assertFalse(tweaks.zram_managed(d))
            conf.write_text("# gerado pelo game-profile-manager\n[zram0]\n")
            self.assertTrue(tweaks.zram_managed(d))


if __name__ == "__main__":
    unittest.main()
