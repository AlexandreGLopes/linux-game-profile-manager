import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpm.tools import deps  # noqa: E402


class Catalog(unittest.TestCase):
    def test_unique_ids_and_levels(self):
        ids = [t.id for t in deps.CATALOG]
        self.assertEqual(len(ids), len(set(ids)))
        for t in deps.CATALOG:
            self.assertIn(t.level, (deps.REQUIRED, deps.RECOMMENDED, deps.OPTIONAL))
            self.assertTrue(t.apt or t.manual_url or t.note, t.id)

    def test_apt_command(self):
        cmd = deps.apt_command([deps.CATALOG_BY_ID["radeontop"], deps.CATALOG_BY_ID["pygobject"]])
        self.assertEqual(cmd[:4], ["pkexec", "apt-get", "install", "-y"])
        self.assertEqual(cmd[4:], ["radeontop", "python3-gi", "gir1.2-gtk-3.0"])
        self.assertEqual(deps.apt_command([deps.CATALOG_BY_ID["lact"]]), [])

    def test_installable_without_candidate_is_manual(self):
        tools = [deps.CATALOG_BY_ID["radeontop"], deps.CATALOG_BY_ID["corectrl"]]
        ok, manual = deps.installable(tools, candidate_fn=lambda p: p != "corectrl")
        self.assertEqual([t.id for t in ok], ["radeontop"])
        self.assertEqual([t.id for t in manual], ["corectrl"])

    def test_missing_uses_check(self):
        fake = deps.Tool("x", "x", "x", lambda: False, ["x"], None, [], deps.RECOMMENDED)
        ok = deps.Tool("y", "y", "y", lambda: True, ["y"], None, [], deps.RECOMMENDED)
        self.assertEqual(deps.missing(catalog=[fake, ok]), [fake])
        self.assertEqual(deps.missing({deps.OPTIONAL}, catalog=[fake, ok]), [])


class Vendors(unittest.TestCase):
    def tool(self, tid):
        return deps.CATALOG_BY_ID[tid]

    def test_amd_tools_only_for_amd(self):
        for tid in ("radeontop", "corectrl", "lact", "amdgpu_top"):
            t = self.tool(tid)
            self.assertTrue(deps.relevant(t, "amd"), tid)
            for v in ("nvidia", "intel"):
                self.assertFalse(deps.relevant(t, v), (tid, v))

    def test_nvidia_tools(self):
        for tid in ("nvidia_driver", "nvidia_smi", "nvidia_settings"):
            t = self.tool(tid)
            self.assertTrue(deps.relevant(t, "nvidia"), tid)
            self.assertTrue(deps.relevant(t, "intel"), tid)   # híbrido Intel + NVIDIA
            self.assertFalse(deps.relevant(t, "amd"), tid)

    def test_prime_only_for_hybrid(self):
        t = self.tool("nvidia_prime")
        self.assertTrue(deps.relevant(t, "intel"))
        self.assertFalse(deps.relevant(t, "nvidia"))
        self.assertFalse(deps.relevant(t, "amd"))

    def test_general_tools_for_everyone(self):
        for tid in ("nvtop", "mangohud", "pkexec", "amd_helper"):
            for v in ("amd", "nvidia", "intel", None):
                self.assertTrue(deps.relevant(self.tool(tid), v), (tid, v))

    def test_no_vendor_means_no_filter(self):
        self.assertEqual(deps.catalog_for(None), deps.CATALOG)

    def test_missing_filters_by_vendor(self):
        ids = lambda v: {t.id for t in deps.missing(vendor=v, catalog=[  # noqa: E731
            deps.Tool(t.id, t.label, t.why, lambda: False, t.apt, t.manual_url, t.needed_by, t.level, t.note, t.vendors)
            for t in deps.CATALOG])}
        self.assertIn("radeontop", ids("amd"))
        self.assertNotIn("nvidia_settings", ids("amd"))
        self.assertIn("nvidia_settings", ids("nvidia"))
        self.assertNotIn("radeontop", ids("nvidia"))
        self.assertNotIn("nvidia_prime", ids("nvidia"))
        self.assertIn("nvidia_prime", ids("intel"))
        self.assertIn("nvtop", ids("amd") & ids("nvidia") & ids("intel"))

    def test_nvidia_catalog_entries(self):
        self.assertEqual(self.tool("nvidia_driver").level, deps.REQUIRED)
        self.assertIsNone(self.tool("nvidia_driver").apt)
        self.assertIn("ubuntu-drivers install", self.tool("nvidia_driver").note)
        self.assertEqual(self.tool("nvidia_smi").level, deps.RECOMMENDED)
        self.assertEqual(self.tool("nvidia_settings").apt, ["nvidia-settings"])
        self.assertEqual(self.tool("nvidia_prime").apt, ["nvidia-prime"])
        self.assertEqual(self.tool("nvtop").apt, ["nvtop"])
        for tid in ("nvidia_settings", "nvidia_prime", "nvtop"):
            self.assertEqual(self.tool(tid).level, deps.OPTIONAL)


if __name__ == "__main__":
    unittest.main()
