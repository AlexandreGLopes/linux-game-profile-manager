import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gpm import background as bg  # noqa: E402
from gpm import tweaks  # noqa: E402

STEAM = ("#!/usr/bin/env xdg-open\n[Desktop Entry]\nName=Steam\nName[pt_BR]=Steam\nExec=/usr/games/steam %U\n"
         "Icon=steam\n\n[Desktop Action Store]\nName=Store\nExec=/usr/games/steam steam://store\n")
GS_SYS = "[Desktop Entry]\nType=Application\nName=Software\nExec=gnome-software --gapplication-service\n" \
         "Hidden=false\n\n[Desktop Action X]\nName=x\n"


def make_run(outputs=None, calls=None):
    """outputs: {tupla do comando: (rc, stdout)}; comando desconhecido devolve rc 1."""
    def run(cmd, **kw):
        if calls is not None:
            calls.append(list(cmd))
        rc, out = (outputs or {}).get(tuple(cmd), (1, ""))
        return subprocess.CompletedProcess(cmd, rc, out, "")
    return run


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name) / "home"
        self.sys = Path(t.name) / "sys"
        self.home.mkdir()
        self.sys.mkdir()

    def put(self, base, rel, text):
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p


class Silent(Base):
    def test_add_remove_main_group_only(self):
        out = bg.add_silent(STEAM)
        self.assertIn("Exec=/usr/games/steam -silent %U\n", out)
        self.assertIn("Exec=/usr/games/steam steam://store\n", out)
        self.assertTrue(out.startswith("#!/usr/bin/env xdg-open\n"))
        self.assertEqual(bg.add_silent(out), out)   # não duplica
        self.assertEqual(bg.remove_silent(out), STEAM)

    def test_quoted_exec(self):
        text = '[Desktop Entry]\nExec="/opt/my steam/steam" %U\n'
        out = bg.add_silent(text)
        self.assertEqual(out, '[Desktop Entry]\nExec="/opt/my steam/steam" -silent %U\n')
        self.assertEqual(bg.remove_silent(out), text)

    def test_apply_with_user_shortcut(self):
        p = self.put(self.home, bg.STEAM_DESKTOP_USER, STEAM)
        self.assertTrue(bg.steam_silent_apply(self.home, self.sys)[0])
        self.assertIn("-silent", p.read_text())
        self.assertEqual(bg.steam_silent_status(self.home), {"desktop": True, "autostart": None})
        self.assertTrue(bg.steam_silent_restore(self.home)[0])
        self.assertEqual(p.read_text(), STEAM)

    def test_apply_copies_system_and_restore_deletes(self):
        self.put(self.sys, bg.STEAM_DESKTOP_SYS, STEAM)
        auto = self.put(self.home, bg.STEAM_AUTOSTART_USER, STEAM)
        self.assertTrue(bg.steam_silent_apply(self.home, self.sys)[0])
        user = self.home / bg.STEAM_DESKTOP_USER
        self.assertTrue(bg.has_mark(user.read_text()))
        self.assertEqual(bg.steam_silent_status(self.home), {"desktop": True, "autostart": True})
        bg.steam_silent_restore(self.home)
        self.assertFalse(user.exists())
        self.assertEqual(auto.read_text(), STEAM)
        self.assertEqual(bg.steam_silent_status(self.home), {"desktop": False, "autostart": False})

    def test_apply_without_shortcut(self):
        self.assertEqual(bg.steam_silent_apply(self.home, self.sys), (False, "atalho da Steam não encontrado"))


class GsAutostart(Base):
    def test_create_with_mark_and_disable(self):
        self.put(self.sys, bg.GS_AUTOSTART_SYS, GS_SYS)
        self.assertTrue(bg.gs_autostart_disable_apply(self.home, self.sys)[0])
        text = (self.home / bg.GS_AUTOSTART_USER).read_text()
        self.assertTrue(bg.gs_autostart_hidden(self.home))
        self.assertEqual(text.count("Hidden="), 1)
        self.assertIn("Exec=gnome-software", text)
        self.assertTrue(bg.gs_autostart_disable_restore(self.home)[0])
        self.assertFalse((self.home / bg.GS_AUTOSTART_USER).exists())

    def test_minimal_when_no_system_file(self):
        self.assertTrue(bg.gs_autostart_disable_apply(self.home, self.sys)[0])
        self.assertTrue(bg.gs_autostart_hidden(self.home))

    def test_refuses_unmarked_and_restore_keeps_it(self):
        p = self.put(self.home, bg.GS_AUTOSTART_USER, "[Desktop Entry]\nHidden=true\n")
        ok, msg = bg.gs_autostart_disable_apply(self.home, self.sys)
        self.assertFalse(ok)
        self.assertEqual(msg, "já existe um autostart do gnome-software criado fora do app")
        bg.gs_autostart_disable_restore(self.home)
        self.assertTrue(p.exists())
        self.assertFalse(bg.gs_autostart_hidden(self.home))


class Gamemode(Base):
    def test_created_then_deleted(self):
        st = {}
        self.assertTrue(bg.gm_apply(self.home, st)[0])
        self.assertTrue(st["background"]["gm_created_file"])
        self.assertTrue(bg.gm_block_present(self.home))
        self.assertTrue(bg.gm_restore(self.home, st)[0])
        self.assertFalse((self.home / bg.GAMEMODE_INI).exists())
        self.assertNotIn("gm_created_file", st["background"])

    def test_existing_content_preserved_no_duplicate(self):
        orig = "[general]\nrenice=10\n"
        p = self.put(self.home, bg.GAMEMODE_INI, orig)
        st = {}
        bg.gm_apply(self.home, st)
        once = p.read_text()
        bg.gm_apply(self.home, st)
        self.assertEqual(p.read_text(), once)
        self.assertNotIn("gm_created_file", st.get("background", {}))
        self.assertTrue(once.startswith(orig))
        self.assertEqual(once.count(bg.GM_BEGIN), 1)
        bg.gm_restore(self.home, st)
        self.assertEqual(p.read_text(), orig)

    def test_outdated_and_upgrade(self):
        old = (f"[general]\nrenice=10\n\n{bg.GM_BEGIN}\n[custom]\n"
               f"start=pgrep -x gnome-software >/dev/null && gnome-software --quit\n{bg.GM_END}\n[gpu]\napply_gpu=0\n")
        p = self.put(self.home, bg.GAMEMODE_INI, old)
        self.assertTrue(bg.gm_block_outdated(self.home))
        ok, _ = bg.gm_upgrade(self.home, {})
        self.assertTrue(ok)
        self.assertFalse(bg.gm_block_outdated(self.home))
        self.assertEqual(p.read_text(), old.replace(
            "start=pgrep -x gnome-software >/dev/null && gnome-software --quit", f"start={bg.GM_START_CMD}"))

    def test_not_outdated_without_block(self):
        self.assertFalse(bg.gm_block_outdated(self.home))
        self.put(self.home, bg.GAMEMODE_INI, "[general]\nrenice=10\n")
        self.assertFalse(bg.gm_block_outdated(self.home))
        bg.gm_apply(self.home, {})
        self.assertFalse(bg.gm_block_outdated(self.home))


class GnomeSoftware(Base):
    def test_quit_not_running_runs_nothing(self):
        calls = []
        ok, _ = bg.gs_quit(make_run({}, calls))
        self.assertTrue(ok)
        self.assertEqual(calls, [["pgrep", "-x", "gnome-software"]])

    def test_quit_running_closes(self):
        calls, state = [], {"alive": True}

        def run(cmd, **kw):
            calls.append(list(cmd))
            if cmd[0] == "pkill":
                state["alive"] = False
            return subprocess.CompletedProcess(cmd, 0 if state["alive"] or cmd[0] == "pkill" else 1, "123\n", "")
        ok, msg = bg.gs_quit(run, sleep=lambda s: None)
        self.assertTrue(ok)
        self.assertIn(["pkill", "-TERM", "-x", "gnome-software"], calls)
        self.assertNotIn(["gnome-software", "--quit"], calls)

    def test_quit_running_does_not_close(self):
        calls = []
        ok, msg = bg.gs_quit(make_run({("pgrep", "-x", "gnome-software"): (0, "123\n"),
                                       ("pkill", "-TERM", "-x", "gnome-software"): (0, "")}, calls),
                             sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertEqual(msg, "gnome-software não fechou")

    def test_started_at(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "42").mkdir()
            (Path(t) / "42" / "stat").write_text("42 (gnome-software) S " + " ".join(["0"] * 18) + " 5000 0 0\n")
            (Path(t) / "stat").write_text("cpu 1 2 3\nbtime 1000\n")
            self.assertEqual(bg.proc_started_at("42", t, clk_tck=100), 1050.0)
            self.assertIsNone(bg.proc_started_at("43", t, clk_tck=100))
            run = make_run({("pgrep", "-o", "-x", "gnome-software"): (0, "42\n")})
            with mock.patch("os.sysconf", return_value=100):
                self.assertEqual(bg.gs_started_at(run, t), 1050.0)
            self.assertIsNone(bg.gs_started_at(make_run(), t))

    def test_download_updates_parse(self):
        key = ("gsettings", "get", "org.gnome.software", "download-updates")
        self.assertIs(bg.gs_download_updates(make_run({key: (0, "true\n")})), True)
        self.assertIs(bg.gs_download_updates(make_run({key: (0, "false\n")})), False)
        self.assertIsNone(bg.gs_download_updates(make_run({key: (1, "")})))

    def test_original_remembered_once(self):
        st = {}
        bg.remember_gs_original(st, True)
        bg.remember_gs_original(st, False)
        self.assertIs(bg.gs_original(st), True)
        bg.forget_gs_original(st)
        self.assertIsNone(bg.gs_original(st))


class GsSearch(Base):
    GET = ("gsettings", "get", "org.gnome.desktop.search-providers", "disabled")

    def test_parse(self):
        self.assertIs(bg.gs_search_disabled(make_run({self.GET: (0, "@as []\n")})), False)
        self.assertIs(bg.gs_search_disabled(make_run({self.GET: (0, "['a.desktop', 'org.gnome.Software.desktop']\n")})), True)
        self.assertIsNone(bg.gs_search_disabled(make_run()))   # sem schema

    def _run(self, current, calls):
        def run(cmd, **kw):
            calls.append(list(cmd))
            if tuple(cmd) == self.GET:
                return subprocess.CompletedProcess(cmd, 0, current + "\n", "")
            return subprocess.CompletedProcess(cmd, 0 if cmd[1] == "set" else 1, "", "")
        return run

    def test_set_preserves_others(self):
        calls = []
        self.assertTrue(bg.gs_search_set(True, self._run("['a.desktop']", calls))[0])
        self.assertEqual(calls[-1][3:], ["disabled", "['a.desktop', 'org.gnome.Software.desktop']"])
        both = self._run("['org.gnome.Software.desktop', 'a.desktop']", calls)
        bg.gs_search_set(True, both)   # sem duplicar
        self.assertEqual(calls[-1][-1], "['org.gnome.Software.desktop', 'a.desktop']")
        bg.gs_search_set(False, both)
        self.assertEqual(calls[-1][-1], "['a.desktop']")
        bg.gs_search_set(False, self._run("['org.gnome.Software.desktop']", calls))
        self.assertEqual(calls[-1][-1], "@as []")
        bg.gs_search_set(True, self._run("@as []", calls))
        self.assertEqual(calls[-1][-1], "['org.gnome.Software.desktop']")
        self.assertFalse(bg.gs_search_set(True, make_run())[0])

    def test_restore_only_if_added_by_app(self):
        calls = []
        run = self._run("['org.gnome.Software.desktop']", calls)
        bg.background_restore_all(self.home, run, {})
        self.assertFalse(any(c[1] == "set" for c in calls))
        st = {"background": {"gs_search_added": True}}
        bg.background_restore_all(self.home, run, st)
        self.assertTrue(any(c[1] == "set" and c[-1] == "@as []" for c in calls))

    def test_summary(self):
        status = {"background": {"gs": {"search_disabled": True}}}
        self.assertIn("gnome-software fora da busca", tweaks.active_summary(status))


class RestoreAll(Base):
    def test_continues_after_failure(self):
        self.put(self.home, bg.STEAM_DESKTOP_USER, bg.add_silent(STEAM))
        st = {}
        bg.gm_apply(self.home, st)
        self.put(self.home, bg.GS_AUTOSTART_USER, "[Desktop Entry]\nHidden=true\nX-GPM-Managed=true\n")
        st["background"]["gs_download_updates_original"] = True
        run = make_run({("gsettings", "get", "org.gnome.software", "download-updates"): (0, "false\n")})
        ok, msgs = bg.background_restore_all(self.home, run, st)   # o gsettings set falha (rc 1)
        self.assertFalse(ok)
        self.assertEqual(len(msgs), 4)
        self.assertFalse(bg.gm_block_present(self.home))
        self.assertFalse((self.home / bg.GS_AUTOSTART_USER).exists())
        self.assertFalse(bg.steam_silent_status(self.home)["desktop"])
        self.assertEqual(st["background"], {"gs_download_updates_original": True})   # mantido para nova tentativa


class Summary(unittest.TestCase):
    def test_active_summary(self):
        status = {"background": {"gs": {"download_updates": False, "download_updates_original": True,
                                        "autostart_hidden": True},
                                 "steam_silent": {"desktop": True, "autostart": None}, "gm_quit_gs": True}}
        self.assertEqual(tweaks.active_summary(status),
                         ["gnome-software sem baixar atualizações", "gnome-software fora da sessão",
                          "Steam abre na bandeja", "gamemode fecha o gnome-software"])
        status["background"]["gs"]["download_updates_original"] = None
        self.assertNotIn("gnome-software sem baixar atualizações", tweaks.active_summary(status))

    def test_status_shape(self):
        with tempfile.TemporaryDirectory() as t, mock.patch("shutil.which", return_value=None):
            st = bg.background_status(t, make_run(), t)
        self.assertEqual(st["gs"], {"installed": False, "running": False, "download_updates": None,
                                    "autostart_hidden": False, "started_at": None, "autostart_mtime": None,
                                    "search_disabled": None})
        self.assertFalse(st["gm_quit_gs"])


class HtmlCache(Base):
    def setUp(self):
        super().setUp()
        self.cache = self.home / ".steam/steam/config/htmlcache"
        self.put(self.cache, "Default/Cache/a.bin", "x" * 1000)
        self.put(self.cache, "Default/Code Cache/js/b.bin", "y" * 500)
        self.put(self.cache, "ShaderCache/c.bin", "z" * 100)
        self.put(self.cache, "Default/Cookies", "cookie")
        self.put(self.cache, "Default/Local Storage/leveldb/d", "ls")
        self.put(self.cache, "Local State", "state")

    def test_size_sums_only_listed_dirs(self):
        self.assertEqual(bg.htmlcache_size(self.home), 1600)
        self.assertEqual(bg.htmlcache_size(self.home / "inexistente"), 0)

    def test_clear_removes_only_listed_dirs(self):
        ok, msg = bg.htmlcache_clear(self.home, make_run())
        self.assertTrue(ok, msg)
        self.assertIn("Cache do navegador da Steam limpo", msg)
        for rel in ("Default/Cache", "Default/Code Cache", "ShaderCache"):
            self.assertFalse((self.cache / rel).exists())
        for rel in ("Default/Cookies", "Default/Local Storage/leveldb/d", "Local State"):
            self.assertTrue((self.cache / rel).exists())
        self.assertEqual(bg.htmlcache_size(self.home), 0)

    def test_refuses_when_steam_running(self):
        run = make_run({("pgrep", "-x", "steamwebhelper"): (0, "123\n")})
        ok, msg = bg.htmlcache_clear(self.home, run)
        self.assertFalse(ok)
        self.assertIn("Feche a Steam", msg)
        self.assertTrue((self.cache / "Default/Cache/a.bin").exists())
        self.assertTrue(bg.steam_running(make_run({("pgrep", "-x", "steam"): (0, "1\n")})))
        self.assertFalse(bg.steam_running(make_run()))

    def test_symlink_to_outside_is_not_followed(self):
        outside = Path(self.home.parent) / "fora"
        self.put(outside, "importante.txt", "dados")
        import shutil
        shutil.rmtree(self.cache / "Default/Cache")
        (self.cache / "Default/Cache").symlink_to(outside)
        ok, msg = bg.htmlcache_clear(self.home, make_run())
        self.assertTrue(ok, msg)
        self.assertTrue((outside / "importante.txt").exists())
        self.assertFalse((self.cache / "Default/Cache").exists())

    def test_no_steam_root(self):
        ok, msg = bg.htmlcache_clear(self.home / "nada", make_run())
        self.assertFalse(ok)
        self.assertIn("não encontrada", msg)


if __name__ == "__main__":
    unittest.main()
