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
        return tweaks.tweaks_status(run=fake_run(**kw), root=str(self.root))

    def test_padrao(self):
        st = self.status()
        th = st["thermald"]
        self.assertEqual((th["installed"], th["active"], th["enabled"], th["adaptive"], th["mode"], th["persist"]),
                         (True, True, "enabled", True, "padrao", None))
        self.assertEqual(st["thp"], {"enabled": "madvise", "defrag": "madvise", "persist": False})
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

    def test_systemctl_missing_is_harmless(self):
        def boom(*a, **k):
            raise FileNotFoundError("systemctl")
        th = tweaks.tweaks_status(run=boom, root=str(self.root))["thermald"]
        self.assertEqual((th["active"], th["enabled"], th["mode"]), (False, "", "padrao"))


class ThpOriginal(unittest.TestCase):
    def test_remember_does_not_overwrite(self):
        st = {"outra": 1}
        tweaks.remember_thp_original(st, {"enabled": "madvise", "defrag": "madvise", "persist": False})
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


if __name__ == "__main__":
    unittest.main()
