import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gpm.options.command import build_command, new_profile_defaults  # noqa: E402
from gpm.options.profiles import load_file, migrate_v1_to_v2, split_extra  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
V18 = json.loads((FIX / "v18_commands.json").read_text())


class Equivalence(unittest.TestCase):
    def test_profiles_match_v18_under_nvidia(self):
        for path in sorted((FIX / "profiles").glob("*.json")):
            with self.subTest(profile=path.stem):
                data = load_file(path)
                self.assertEqual(build_command(data, "nvidia").command, V18[path.stem])

    def test_new_profile_defaults_match_v18_under_nvidia(self):
        self.assertEqual(build_command(new_profile_defaults("nvidia"), "nvidia").command, V18["__defaults__"])

    def test_amd_has_no_nvidia_vars(self):
        for path in sorted((FIX / "profiles").glob("*.json")):
            with self.subTest(profile=path.stem):
                cmd = build_command(load_file(path), "amd").command
                for bad in ("__GL", "__NV_", "PROTON_NVIDIA", "VK_LAYER_NV"):
                    self.assertNotIn(bad, cmd)

    def test_amd_defaults_clean_and_gpu_list_0(self):
        cmd = build_command(new_profile_defaults("amd"), "amd")
        for bad in ("__GL", "__NV_", "PROTON_NVIDIA"):
            self.assertNotIn(bad, cmd.command)
        self.assertIn("gpu_list=0", cmd.command)
        self.assertEqual(cmd.ignored, [])

    def test_ignored_reported(self):
        data = load_file(FIX / "profiles" / "elden-ring-v1.json")
        res = build_command(data, "amd")
        self.assertGreaterEqual(len(res.ignored), 7)
        self.assertIn("GPU ativa: AMD", res.ignored_message("amd"))


class Migration(unittest.TestCase):
    def test_immediate_and_monitors(self):
        out = migrate_v1_to_v2({"mesa_vk_immediate": True, "primary_monitor": "DP-0", "x_future": 1})
        self.assertEqual(out["mesa_vk_present_mode"], "immediate")
        self.assertNotIn("mesa_vk_immediate", out)
        self.assertNotIn("primary_monitor", out)
        self.assertEqual(out["schema_version"], 2)
        self.assertEqual(out["x_future"], 1)

    def test_pure(self):
        src = {"mesa_vk_immediate": True}
        migrate_v1_to_v2(src)
        self.assertEqual(src, {"mesa_vk_immediate": True})

    def test_unknown_preserved(self):
        known, extra = split_extra({"gamemode": True, "futuro": [1]})
        self.assertEqual(extra, {"futuro": [1]})

    def test_idempotent(self):
        once = migrate_v1_to_v2({"mesa_vk_immediate": True})
        self.assertEqual(migrate_v1_to_v2(once), once)


if __name__ == "__main__":
    unittest.main()
