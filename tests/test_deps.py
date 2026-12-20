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


if __name__ == "__main__":
    unittest.main()
