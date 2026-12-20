import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gpm import sysinfo  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def load_helper():
    loader = importlib.machinery.SourceFileLoader("gpm_amd_helper", str(ROOT / "helpers" / "gpm-amd-helper"))
    spec = importlib.util.spec_from_loader("gpm_amd_helper", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class Parsers(unittest.TestCase):
    def test_profiles(self):
        profs = sysinfo.parse_power_profiles((FIX / "sysfs_amd/pp_power_profile_mode").read_text())
        names = {n: (i, a) for i, n, a in profs}
        self.assertEqual(names["3D_FULL_SCREEN"], (1, False))
        self.assertEqual(names["BOOTUP_DEFAULT"], (0, True))
        self.assertIn("COMPUTE", names)

    def test_dpm_clock(self):
        self.assertEqual(sysinfo.parse_dpm_clock("0: 500Mhz\n1: 2810Mhz *\n2: 3000Mhz\n"), 2810)
        self.assertIsNone(sysinfo.parse_dpm_clock("0: 500Mhz\n"))

    def test_bracketed(self):
        self.assertEqual(sysinfo.bracketed("always [madvise] never"), "madvise")

    def test_rebar_off_on_this_machine(self):
        # fixture real: heap host-visible de 256 MiB => ReBAR desligado
        self.assertIs(sysinfo.parse_rebar((FIX / "vulkaninfo_memory.txt").read_text()), False)

    def test_rebar_on(self):
        txt = """memoryHeaps: count = 1
	memoryHeaps[0]:
		size   = 17179869184 (0x400000000) (16.00 GiB)
		flags: count = 1
			MEMORY_HEAP_DEVICE_LOCAL_BIT
memoryTypes: count = 1
	memoryTypes[0]:
		heapIndex     = 0
		propertyFlags = 0x0007: count = 3
			MEMORY_PROPERTY_DEVICE_LOCAL_BIT
			MEMORY_PROPERTY_HOST_VISIBLE_BIT
			MEMORY_PROPERTY_HOST_COHERENT_BIT
"""
        self.assertIs(sysinfo.parse_rebar(txt), True)

    def test_gsettings_list(self):
        self.assertEqual(sysinfo.parse_gsettings_list("['a', 'variable-refresh-rate']"), ["a", "variable-refresh-rate"])
        self.assertEqual(sysinfo.parse_gsettings_list("@as []"), [])


class Helper(unittest.TestCase):
    def setUp(self):
        self.h = load_helper()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        dev = self.root / "card1" / "device"
        dev.mkdir(parents=True)
        (dev / "vendor").write_text("0x1002\n")
        (dev / "power_dpm_force_performance_level").write_text("auto\n")
        (dev / "pp_power_profile_mode").write_text("0\n")
        self.dev = dev

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_write(self):
        rc = self.h.cmd_set(["card1", "power_dpm_force_performance_level", "high",
                             "pp_power_profile_mode", "1"], root=str(self.root))
        self.assertEqual(rc, 0)
        self.assertEqual((self.dev / "power_dpm_force_performance_level").read_text().strip(), "high")
        self.assertEqual((self.dev / "pp_power_profile_mode").read_text().strip(), "1")

    def test_rejections(self):
        bad = [
            ["card1", "power_dpm_force_performance_level", "turbo"],
            ["card1", "pp_power_profile_mode", "16"],
            ["card1", "pp_power_profile_mode", "-1"],
            ["card1", "pp_power_profile_mode", "1; rm"],
            ["card1", "vendor", "x"],
            ["../card1", "power_dpm_force_performance_level", "auto"],
            ["card1/../x", "power_dpm_force_performance_level", "auto"],
            ["cardX", "power_dpm_force_performance_level", "auto"],
            ["card1", "power_dpm_force_performance_level"],
            [],
        ]
        for args in bad:
            with self.subTest(args=args):
                self.assertEqual(self.h.cmd_set(args, root=str(self.root)), 2)
        self.assertEqual((self.dev / "power_dpm_force_performance_level").read_text().strip(), "auto")

    def test_non_amd_rejected(self):
        (self.dev / "vendor").write_text("0x10de\n")
        self.assertEqual(self.h.cmd_set(["card1", "power_dpm_force_performance_level", "auto"], root=str(self.root)), 3)

    def test_ntsync_boot(self):
        conf = self.root / "ntsync.conf"
        self.assertEqual(self.h.cmd_ntsync_boot("on", path=str(conf)), 0)
        self.assertEqual(conf.read_text(), "ntsync\n")
        self.assertEqual(self.h.cmd_ntsync_boot("off", path=str(conf)), 0)
        self.assertFalse(conf.exists())
        self.assertEqual(self.h.cmd_ntsync_boot("maybe", path=str(conf)), 2)

    def test_main_rejects_unknown(self):
        self.assertEqual(self.h.main(["x", "rm", "-rf"]), 2)
        self.assertEqual(self.h.main(["x"]), 2)


if __name__ == "__main__":
    unittest.main()
