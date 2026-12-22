import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_amd import load_helper  # noqa: E402


class Recorder:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.calls = []
        self.res = subprocess.CompletedProcess([], returncode, stdout, stderr)

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        return self.res


class NvidiaHelper(unittest.TestCase):
    def setUp(self):
        self.h = load_helper()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        d = Path(t.name)
        self.proc = d / "version"
        self.proc.write_text("NVRM version\n")
        self.smi = d / "nvidia-smi"
        self.smi.write_text("#!/bin/sh\n")
        self.smi.chmod(0o755)
        self.kw = dict(smi_paths=("/nao/existe/nvidia-smi", str(self.smi)), proc=str(self.proc))

    def run_cmd(self, cmd, args, run=None, **over):
        rec = run or Recorder()
        rc = self.h.cmd_nvidia(cmd, args, run=rec, **{**self.kw, **over})
        return rc, rec

    def test_commands_build_exact_nvidia_smi_args(self):
        rc, rec = self.run_cmd("nvidia-lock-clocks", ["0", "2100", "3105"])
        self.assertEqual((rc, rec.calls), (0, [[str(self.smi), "-i", "0", "-lgc", "2100,3105"]]))
        rc, rec = self.run_cmd("nvidia-reset-clocks", ["1"])
        self.assertEqual((rc, rec.calls), (0, [[str(self.smi), "-i", "1", "-rgc"]]))
        rc, rec = self.run_cmd("nvidia-power-limit", ["0", "55"])
        self.assertEqual((rc, rec.calls), (0, [[str(self.smi), "-i", "0", "-pl", "55"]]))

    def test_invalid_arguments_exit_2_and_never_run(self):
        bad = [
            ("nvidia-lock-clocks", ["0", "99", "3105"]),        # mín < 100
            ("nvidia-lock-clocks", ["0", "2100", "4001"]),      # máx > 4000
            ("nvidia-lock-clocks", ["0", "3000", "2000"]),      # mín > máx
            ("nvidia-lock-clocks", ["16", "2100", "3105"]),     # idx > 15
            ("nvidia-lock-clocks", ["-1", "2100", "3105"]),
            ("nvidia-lock-clocks", ["0", "2100"]),
            ("nvidia-lock-clocks", ["0", "21e2", "3105"]),
            ("nvidia-lock-clocks", ["0", "2100", "3105; rm -rf /"]),
            ("nvidia-lock-clocks", ["0", " 2100", "3105"]),
            ("nvidia-lock-clocks", ["0", "2100.5", "3105"]),
            ("nvidia-reset-clocks", []),
            ("nvidia-reset-clocks", ["0", "1"]),
            ("nvidia-reset-clocks", ["x"]),
            ("nvidia-power-limit", ["0", "9"]),
            ("nvidia-power-limit", ["0", "1001"]),
            ("nvidia-power-limit", ["0", "55.5"]),
            ("nvidia-power-limit", ["0"]),
            ("nvidia-power-limit", ["99", "55"]),
            ("nvidia-bogus", ["0"]),
        ]
        for cmd, args in bad:
            with self.subTest(cmd=cmd, args=args):
                rc, rec = self.run_cmd(cmd, args)
                self.assertEqual(rc, 2)
                self.assertEqual(rec.calls, [])

    def test_boundaries_accepted(self):
        for cmd, args in (("nvidia-lock-clocks", ["15", "100", "4000"]), ("nvidia-lock-clocks", ["0", "500", "500"]),
                          ("nvidia-power-limit", ["0", "10"]), ("nvidia-power-limit", ["0", "1000"])):
            with self.subTest(cmd=cmd, args=args):
                self.assertEqual(self.run_cmd(cmd, args)[0], 0)

    def test_no_driver_exit_3(self):
        rc, rec = self.run_cmd("nvidia-reset-clocks", ["0"], proc="/nao/existe/version")
        self.assertEqual((rc, rec.calls), (3, []))

    def test_no_nvidia_smi_exit_4(self):
        rc, rec = self.run_cmd("nvidia-reset-clocks", ["0"], smi_paths=("/nao/existe/a", "/nao/existe/b"))
        self.assertEqual((rc, rec.calls), (4, []))

    def test_validation_comes_before_driver_check(self):
        self.assertEqual(self.run_cmd("nvidia-power-limit", ["0", "5"], proc="/nao/existe")[0], 2)

    def test_smi_failure_exit_4_and_message_passthrough(self):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, _ = self.run_cmd("nvidia-power-limit", ["0", "55"], run=Recorder(
                1, stdout="Changing power management limit is not supported in current scope for GPU: 00000000:01:00.0\n"))
        self.assertEqual(rc, 4)
        self.assertIn("not supported in current scope", err.getvalue())

    def test_smi_oserror_exit_4(self):
        def boom(*a, **k):
            raise OSError("sem permissão")
        self.assertEqual(self.run_cmd("nvidia-reset-clocks", ["0"], run=boom)[0], 4)

    def test_main_dispatch(self):
        self.assertEqual(self.h.main(["x", "nvidia-lock-clocks", "0", "9", "3105"]), 2)
        self.assertEqual(self.h.main(["x", "nvidia-reset-clocks"]), 2)
        self.assertEqual(self.h.main(["x", "nvidia-power-limit", "0", "55", "extra"]), 2)

    def test_old_commands_unchanged(self):
        self.assertEqual(self.h.main(["x", "rm", "-rf"]), 2)
        self.assertEqual(self.h.main(["x", "set"]), 2)
        self.assertEqual(self.h.main(["x", "ntsync-boot"]), 2)

    def test_python_side_matches_helper_names(self):
        from gpm.gpu import helper, nvidia
        calls = []
        orig = nvidia.run_helper
        nvidia.run_helper = lambda a: calls.append(a) or (True, "")
        try:
            nvidia.lock_clocks(2100, 3105)
            nvidia.reset_clocks()
            nvidia.set_power_limit(55)
        finally:
            nvidia.run_helper = orig
        self.assertEqual(calls, [["nvidia-lock-clocks", "0", "2100", "3105"], ["nvidia-reset-clocks", "0"],
                                 ["nvidia-power-limit", "0", "55"]])
        self.assertTrue(helper.HELPER.endswith("/gpm-helper"))
        for a in calls:  # todo comando que o app envia é aceito pela validação do helper
            self.assertIsInstance(self.h.validate_nvidia(a[0], a[1:]), list)


if __name__ == "__main__":
    unittest.main()
