import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpm import hardware  # noqa: E402


class CpuVendor(unittest.TestCase):
    def vendor(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cpuinfo"
            if text is not None:
                path.write_text(text)
            return hardware.cpu_vendor(str(path))

    def test_intel_amd_unknown(self):
        self.assertEqual(self.vendor("processor\t: 0\nvendor_id\t: GenuineIntel\n"), "intel")
        self.assertEqual(self.vendor("processor\t: 0\nvendor_id\t: AuthenticAMD\nvendor_id\t: GenuineIntel\n"), "amd")
        self.assertEqual(self.vendor("vendor_id\t: HygonGenuine\n"), "")
        self.assertEqual(self.vendor("processor\t: 0\n"), "")
        self.assertEqual(self.vendor(None), "")

    def test_supported(self):
        self.assertTrue(hardware.thermald_supported("intel"))
        self.assertTrue(hardware.thermald_supported(""))
        self.assertFalse(hardware.thermald_supported("amd"))


if __name__ == "__main__":
    unittest.main()
