import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpm.diag import launch  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "steam"
# comando real do LOTF2 (valores de teste; nenhum dado de conta)
LOTF2 = ("MANGOHUD=1 MANGOHUD_CONFIG=no_display=0,fps_limit=60,autostart_log=1 VKD3D_DEBUG=none "
         "__GL_SHADER_DISK_CACHE=1 gamemoderun %command%")


class VdfTest(unittest.TestCase):
    def test_nesting_escapes_and_comments(self):
        d = launch.parse_vdf('"A" { "B" { "k" "va\\"lor\\\\x" } // nada\n "c" "1" "c" "2" }')
        self.assertEqual(d["A"]["B"]["k"], 'va"lor\\x')
        self.assertEqual(d["A"]["c"], "2")  # chave repetida: vale a última

    def test_lowercase_key_file(self):
        d = launch.parse_vdf((FIXTURES / "userdata/1002/config/localconfig.vdf").read_text())
        self.assertEqual(d["UserLocalConfigStore"]["software"]["valve"]["steam"]["apps"]["555"]["LaunchOptions"],
                         'say "oi" \\ %command%')

    def test_truncated_text_does_not_raise(self):
        d = launch.parse_vdf('"A" { "B" { "k" "v" } "c" "aberta')
        self.assertEqual(d["A"]["B"]["k"], "v")
        self.assertNotIn("c", d["A"])
        launch.parse_vdf('"A" { "B" {')
        launch.parse_vdf('}}}} "x"')
        launch.parse_vdf("")


class FindLaunchOptionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "Steam"
        shutil.copytree(FIXTURES, self.root)

    def f(self, acct):
        return self.root / "userdata" / acct / "config" / "localconfig.vdf"

    def test_only_one_account_has_appid(self):
        r = launch.find_launch_options("555", roots=[self.root])
        self.assertEqual(r["options"], 'say "oi" \\ %command%')
        self.assertEqual(set(r), {"options", "mtime"})

    def test_newest_mtime_wins(self):
        os.utime(self.f("1001"), (1_000_000, 1_000_000))
        os.utime(self.f("1002"), (2_000_000, 2_000_000))
        self.assertEqual(launch.find_launch_options("1501750", roots=[self.root])["options"], "FAKE_B=2 mangohud %command%")
        os.utime(self.f("1001"), (3_000_000, 3_000_000))
        r = launch.find_launch_options("1501750", roots=[self.root])
        self.assertEqual(r["options"], "FAKE_A=1 gamemoderun %command%")
        self.assertEqual(r["mtime"], 3_000_000)

    def test_game_without_launch_options(self):
        self.assertEqual(launch.find_launch_options("777", roots=[self.root])["options"], "")

    def test_unknown_appid_and_missing_roots(self):
        self.assertIsNone(launch.find_launch_options("42", roots=[self.root]))
        self.assertIsNone(launch.find_launch_options("1501750", roots=[self.root / "nao-existe"]))

    def test_roots_to_same_directory_count_once(self):
        link = Path(self.tmp.name) / "link"
        link.symlink_to(self.root)
        self.assertEqual(launch.find_launch_options("777", roots=[self.root, link])["options"], "")


class ParseLaunchOptionsTest(unittest.TestCase):
    def test_lotf2_command(self):
        p = launch.parse_launch_options(LOTF2)
        self.assertTrue(p["has_command"])
        self.assertEqual(p["env"]["MANGOHUD"], "1")
        self.assertEqual(p["env"]["MANGOHUD_CONFIG"], "no_display=0,fps_limit=60,autostart_log=1")
        self.assertEqual(set(p["env"]), {"MANGOHUD", "MANGOHUD_CONFIG", "VKD3D_DEBUG", "__GL_SHADER_DISK_CACHE"})
        self.assertEqual(p["wrappers"], ["gamemoderun"])

    def test_without_command_token(self):
        p = launch.parse_launch_options("-windowed FOO=1")
        self.assertEqual((p["has_command"], p["env"], p["wrappers"], p["raw"]), (False, {}, [], "-windowed FOO=1"))

    def test_gamescope_wrapper(self):
        p = launch.parse_launch_options("gamescope -W 1920 -H 1080 -- %command% -dx12")
        self.assertEqual(p["wrappers"], ["gamescope"])
        self.assertEqual(p["game_args"], ["-dx12"])

    def test_unbalanced_quotes(self):
        p = launch.parse_launch_options('FOO="abc gamemoderun %command%')
        self.assertTrue(p["parse_error"])
        self.assertTrue(p["has_command"])
        self.assertEqual(p["wrappers"], ["gamemoderun"])


class RelevantEnvTest(unittest.TestCase):
    def test_privacy_filter(self):
        home = str(Path.home())
        env = {"HOME": home, "USER": "fulano", "SteamUser": "fulano", "STEAM_API_TOKEN": "x", "DXVK_AUTH_KEY": "y",
               "PROTON_USE_NTSYNC": "1", "DISABLE_VK_LAYER_VALVE_steam_overlay_1": "1", "WINEPREFIX": f"{home}/pfx", "vblank_mode": "0", "SDL_X": "a" * 1500,
               "LD_PRELOAD": "/usr/lib/libgamemodeauto.so.0:/opt/x/libMangoHud.so", "PATH": "/usr/bin"}
        out = launch.relevant_env(env)
        for k in ("HOME", "USER", "SteamUser", "STEAM_API_TOKEN", "DXVK_AUTH_KEY", "PATH"):
            self.assertNotIn(k, out)
        self.assertEqual(out["LD_PRELOAD"], "libgamemodeauto.so.0:libMangoHud.so")
        self.assertEqual(out["WINEPREFIX"], "~/pfx")
        self.assertEqual(len(out["SDL_X"]), launch.MAX_VALUE)
        self.assertEqual(out["vblank_mode"], "0")
        self.assertEqual(out["DISABLE_VK_LAYER_VALVE_steam_overlay_1"], "1")
        self.assertNotIn(home, str(out))

    def test_read_process_env_missing_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(launch.read_process_env(1, tmp), {})


class CompareTest(unittest.TestCase):
    def test_four_statuses(self):
        cmd = {"A_OK": "1", "WINEDLLOVERRIDES": "dxgi=n", "SUMIU": "x", "OUTRO": "1", "MINHA_VAR": "z"}
        proc = {"A_OK": "1", "WINEDLLOVERRIDES": "winhttp=n;dxgi=n", "OUTRO": "2"}
        rows = {r["name"]: r for r in launch.compare(cmd, proc, full_env={"MINHA_VAR": "z", "SEGREDO": "nao"})}
        self.assertEqual(rows["A_OK"]["status"], "aplicada")
        self.assertNotIn("note", rows["A_OK"])
        self.assertEqual(rows["WINEDLLOVERRIDES"]["status"], "aplicada")
        self.assertEqual(rows["WINEDLLOVERRIDES"]["note"], "o Proton/runtime acrescentou valores")
        self.assertEqual(rows["SUMIU"]["status"], "nao_chegou")
        self.assertEqual(rows["OUTRO"]["status"], "diferente")
        self.assertEqual(rows["MINHA_VAR"]["status"], "aplicada")  # fora dos prefixos: vem do full_env

    def test_external_vars(self):
        ext = launch.external_vars({"A": "1"}, {"A": "1", "DXVK_HUD": "fps", "WINEPREFIX": "x", "STEAM_COMPAT_APP_ID": "1"})
        self.assertEqual(ext, {"DXVK_HUD": "fps"})


class CheckWrappersTest(unittest.TestCase):
    def _stat(self, root, pid, comm, ppid):
        d = Path(root) / str(pid)
        d.mkdir()
        (d / "stat").write_text(f"{pid} ({comm}) S {ppid} 0 0 0 0 0 0 0 0 0 1 0 0 0 20 0 3 0 0 0 0")

    def test_gamemode_and_mangohud_by_preload(self):
        env = {"LD_PRELOAD": "libgamemodeauto.so.0:libMangoHud.so", "MANGOHUD": "1"}
        rows = launch.check_wrappers(["gamemoderun", "mangohud"], env, 1, proc="/nao-existe")
        self.assertEqual([r["status"] for r in rows], ["confirmado", "confirmado"])
        rows = launch.check_wrappers(["gamemoderun"], {}, 1, proc="/nao-existe", gamemode_status="gamemode is active")
        self.assertEqual(rows[0]["status"], "confirmado")
        self.assertEqual(launch.check_wrappers(["gamemoderun"], {}, 1, proc="/nao-existe")[0]["status"], "sem_evidencia")

    def test_gamescope_ancestor_in_fake_proc(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._stat(tmp, 10, "gamescope-wl", 1)
            self._stat(tmp, 20, "reaper", 10)
            self._stat(tmp, 30, "GameThread", 20)
            self.assertEqual(launch.check_wrappers(["gamescope"], {}, 30, tmp)[0]["status"], "confirmado")
            self._stat(tmp, 40, "GameThread", 50)
            self._stat(tmp, 50, "bash", 1)
            self.assertEqual(launch.check_wrappers(["gamescope"], {}, 40, tmp)[0]["status"], "sem_evidencia")

    def test_prime_and_unknown(self):
        self.assertEqual(launch.check_wrappers(["prime-run"], {"__NV_PRIME_RENDER_OFFLOAD": "1"}, 1, "/x")[0]["status"], "confirmado")
        self.assertEqual(launch.check_wrappers(["obs-gamecapture"], {}, 1, "/x")[0]["status"], "nao_verificavel")


class FpsLimitTest(unittest.TestCase):
    def test_values(self):
        f = launch.mangohud_fps_limit
        self.assertEqual(f({"MANGOHUD_CONFIG": "no_display=0,fps_limit=60,autostart_log=1"}), 60.0)
        self.assertEqual(f({"MANGOHUD_CONFIG": "fps_limit=60+30"}), 60.0)
        self.assertIsNone(f({"MANGOHUD_CONFIG": "no_display=0"}))
        self.assertIsNone(f({}))


class CompatToolNameTest(unittest.TestCase):
    def setUp(self):
        launch._tool_cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "Steam"
        shutil.copytree(FIXTURES, self.root)
        vdf = self.root / "steamapps" / "libraryfolders.vdf"
        vdf.write_text(vdf.read_text().replace("@ROOT@", str(self.root)))

    def test_tools_and_games(self):
        r = [self.root]
        self.assertIsNone(launch.compat_tool_name("1501750", r))      # jogo
        self.assertEqual(launch.compat_tool_name("4628710", r), "Proton 11.0")
        self.assertEqual(launch.compat_tool_name(1628350, r), "Steam Linux Runtime 3.0 (sniper)")  # 2a biblioteca
        self.assertIsNone(launch.compat_tool_name("999999", r))       # sem manifesto


class CaptureTest(unittest.TestCase):
    def test_capture_without_appid_keeps_only_filtered_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "7"
            d.mkdir()
            (d / "environ").write_bytes(b"HOME=/h\0USER=u\0DXVK_HUD=fps\0")
            info = launch.capture(7, tmp)
            self.assertFalse(info["found"])
            self.assertEqual(info["env"], {"DXVK_HUD": "fps"})

    def _capture_with_options(self, options):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "7"
            d.mkdir()
            (d / "environ").write_bytes(b"STEAM_COMPAT_APP_ID=555\0DXVK_HUD=fps\0")
            with mock.patch.object(launch, "find_launch_options", return_value={"options": options, "mtime": 1.0}):
                return launch.capture(7, tmp)

    def test_capture_empty_options_is_not_missing_command(self):
        info = self._capture_with_options("")
        self.assertTrue(info["found"])
        self.assertTrue(info["no_options"])
        self.assertIsNone(info["has_command"])
        self.assertEqual(info["rows"], [])
        self.assertEqual(info["external"], {"DXVK_HUD": "fps"})
        info = self._capture_with_options("-windowed")
        self.assertFalse(info.get("no_options"))
        self.assertIs(info["has_command"], False)


if __name__ == "__main__":
    unittest.main()
