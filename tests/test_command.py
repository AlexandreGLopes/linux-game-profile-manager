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


class NvidiaV21(unittest.TestCase):
    KEYS = ("proton_dlss_indicator", "proton_dlss_upgrade", "nvapi_drs_enabled")

    def test_new_options_off_by_default_and_nvidia_only(self):
        from gpm.options.registry import OPTIONS
        by_key = {o.key: o for o in OPTIONS}
        for k in self.KEYS:
            o = by_key[k]
            self.assertFalse(o.default if o.kind == "flag" else o.default[0], k)
            self.assertEqual(o.vendors, frozenset({"nvidia"}), k)
            self.assertIn("Fonte", o.tooltip, k)
        for vendor in ("nvidia", "amd"):
            cmd = build_command(new_profile_defaults(vendor), vendor).command
            for bad in ("DLSS", "DXVK_NVAPI_DRS"):
                self.assertNotIn(bad, cmd)

    def test_new_options_emit_when_enabled(self):
        data = new_profile_defaults("nvidia")
        data.update(proton_dlss_indicator=True, proton_dlss_upgrade=True,
                    nvapi_drs_enabled=True, nvapi_drs_settings="NGX_DLSS_FG_OVERRIDE=on,NGX_DLSS_SR_OVERRIDE=on")
        cmd = build_command(data, "nvidia").command
        for token in ("PROTON_DLSS_INDICATOR=1", "PROTON_DLSS_UPGRADE=1",
                      "DXVK_NVAPI_DRS_SETTINGS=NGX_DLSS_FG_OVERRIDE=on,NGX_DLSS_SR_OVERRIDE=on"):
            self.assertIn(token, cmd)
        self.assertTrue(cmd.endswith("%command%"))

    def test_drs_needs_text_and_is_quoted(self):
        data = new_profile_defaults("nvidia")
        data.update(nvapi_drs_enabled=True, nvapi_drs_settings="  ")
        self.assertNotIn("DXVK_NVAPI_DRS", build_command(data, "nvidia").command)
        data["nvapi_drs_settings"] = "A=on; rm -rf /"
        self.assertIn("DXVK_NVAPI_DRS_SETTINGS='A=on; rm -rf /'", build_command(data, "nvidia").command)

    def test_ignored_under_amd(self):
        data = new_profile_defaults("nvidia")
        data.update(proton_dlss_indicator=True, nvapi_drs_enabled=True, nvapi_drs_settings="X=1")
        res = build_command(data, "amd")
        self.assertNotIn("PROTON_DLSS_INDICATOR", res.command)
        self.assertNotIn("DXVK_NVAPI_DRS", res.command)
        self.assertGreaterEqual(len(res.ignored), 1)


class SteamOverlayOff(unittest.TestCase):
    TOKEN = "DISABLE_VK_LAYER_VALVE_steam_overlay_1=1"

    def test_token_only_when_checked(self):
        for vendor in ("nvidia", "amd"):
            data = new_profile_defaults(vendor)
            self.assertFalse(data["steam_overlay_off"])
            self.assertNotIn(self.TOKEN, build_command(data, vendor).command)
            data["steam_overlay_off"] = True
            cmd = build_command(data, vendor).command
            self.assertIn(self.TOKEN, cmd)
            self.assertTrue(cmd.endswith("%command%"))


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


class Gamescope(unittest.TestCase):
    def base(self, **extra):
        data = new_profile_defaults("amd")
        data.update({"mangohud": False, "gamemode": True})
        data.update(extra)
        return data

    def tail(self, data):
        cmd = build_command(data, "amd").command
        return cmd[cmd.index("gamemoderun"):]

    def test_plain_gamescope_unchanged(self):
        self.assertEqual(self.tail(self.base(gamescope=True)), "gamemoderun gamescope -- %command%")

    def test_args_inside_wrapper(self):
        data = self.base(gamescope=True, gs_output_res="1920x1080", gs_game_res="1280x720", gs_filter="fsr",
                         gs_window="-f", gs_refresh=True, gs_refresh_value="60", gs_adaptive_sync=True,
                         gs_extra_args="--xwayland-count 2")
        self.assertEqual(
            self.tail(data),
            "gamemoderun gamescope -W 1920 -H 1080 -w 1280 -h 720 -f -F fsr -r 60 --adaptive-sync "
            "--xwayland-count 2 -- %command%")

    def test_unchecked_value_or_wrapper_emits_nothing(self):
        data = self.base(gamescope=True, gs_refresh=False, gs_refresh_value="60")
        self.assertEqual(self.tail(data), "gamemoderun gamescope -- %command%")
        data = self.base(gamescope=False, gs_filter="fsr", gs_hdr_env=True, gs_extra_args="-f")
        cmd = build_command(data, "amd").command
        self.assertNotIn("gamescope", cmd)
        self.assertNotIn("ENABLE_GAMESCOPE_WSI", cmd)

    def test_hdr_env_goes_before_wrappers(self):
        cmd = build_command(self.base(gamescope=True, gs_hdr=True, gs_hdr_env=True), "amd").command
        self.assertLess(cmd.index("DXVK_HDR=1"), cmd.index("gamemoderun"))
        self.assertIn("gamescope --hdr-enabled --", cmd)

    def test_path_is_quoted(self):
        data = self.base(gamescope=True, gs_reshade=True, gs_reshade_value="meu efeito.fx")
        self.assertIn("--reshade-effect 'meu efeito.fx' --", build_command(data, "amd").command)


if __name__ == "__main__":
    unittest.main()
