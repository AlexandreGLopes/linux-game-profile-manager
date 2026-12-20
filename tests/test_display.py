import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gpm.display import layout as L  # noqa: E402
from gpm.display.base import DisplayError  # noqa: E402
from gpm.display.mutter import build_apply_payload, parse_state  # noqa: E402
from gpm.display.xrandr import parse_xrandr  # noqa: E402

RAW = json.loads((ROOT / "tests/fixtures/mutter_state.json").read_text())


def state():
    return parse_state(RAW)


class Parse(unittest.TestCase):
    def test_parse_real_state(self):
        st = state()
        self.assertEqual(st.layout_mode, 2)
        dp, hdmi = st.monitors
        self.assertEqual((dp.connector, dp.x, dp.y, dp.primary), ("DP-2", 1366, 0, True))
        self.assertEqual((hdmi.connector, hdmi.x, hdmi.y), ("HDMI-1", 0, 129))
        self.assertEqual(dp.current_mode.refresh, 60.0)
        self.assertAlmostEqual(L.max_refresh_mode(dp).refresh, 144.0, places=1)
        self.assertTrue(L.is_below_max(dp))
        self.assertTrue(L.is_valid_layout(st.monitors))


class Layout(unittest.TestCase):
    def test_disable_hdmi_normalizes_dp(self):
        st = state()
        out = L.disable(st.monitors, st.monitors[1].key)
        dp = out[0]
        self.assertEqual((dp.x, dp.y), (0, 0))
        self.assertFalse(out[1].enabled)

    def test_cannot_disable_last(self):
        st = state()
        out = L.disable(st.monitors, st.monitors[1].key)
        with self.assertRaises(DisplayError):
            L.disable(out, out[0].key)

    def test_disable_primary_promotes_other(self):
        st = state()
        out = L.disable(st.monitors, st.monitors[0].key)
        self.assertTrue(out[1].primary)

    def test_reenable_restores_position(self):
        st = state()
        hdmi = st.monitors[1]
        saved = L.snapshot(hdmi)
        off = L.disable(st.monitors, hdmi.key)
        back = L.enable(off, hdmi.key, saved)
        self.assertEqual((back[1].x, back[1].y), (0, 129))
        self.assertEqual((back[0].x, back[0].y), (1366, 0))
        self.assertTrue(L.is_valid_layout(back))

    def test_enable_without_saved_goes_left_of_primary(self):
        st = state()
        off = L.disable(st.monitors, st.monitors[1].key)
        back = L.enable(off, st.monitors[1].key, None)
        self.assertEqual(back[1].x + 1366, back[0].x)
        self.assertTrue(L.is_valid_layout(back))

    def test_set_mode_144(self):
        st = state()
        best = L.max_refresh_mode(st.monitors[0])
        out = L.set_mode(st.monitors, st.monitors[0].key, best.id)
        self.assertEqual(out[0].current_mode.id, best.id)
        self.assertFalse(L.is_below_max(out[0]))

    def test_game_mode(self):
        st = state()
        out, saved = L.game_mode(st.monitors)
        self.assertEqual([m.enabled for m in out], [True, False])
        self.assertAlmostEqual(out[0].current_mode.refresh, 144.0, places=1)
        self.assertEqual(len(saved), 2)

    def test_invalid_layouts_detected(self):
        st = state()
        m = [x.copy() for x in st.monitors]
        m[1].x = 1000  # sobrepõe
        self.assertFalse(L.is_valid_layout(m))
        m[1].x = 5000  # separado
        self.assertFalse(L.is_valid_layout(m))

    def test_payload(self):
        st = state()
        off = L.disable(st.monitors, st.monitors[1].key)
        lms = build_apply_payload(off, 2)
        self.assertEqual(len(lms), 1)
        x, y, scale, transform, primary, specs = lms[0]
        self.assertEqual((x, y, primary), (0, 0, True))
        self.assertEqual(specs[0][0], "DP-2")


XRANDR = """Screen 0: minimum 320 x 200, current 3286 x 1080, maximum 16384 x 16384
DP-2 connected primary 1920x1080+1366+0 (normal left inverted right x axis y axis) 527mm x 296mm
   1920x1080    144.00 +  60.00*   59.94
   1280x720      60.00
HDMI-1 connected 1366x768+0+129 (normal left inverted right x axis y axis) 410mm x 230mm
   1366x768      59.79*+
DP-1 disconnected (normal left inverted right x axis y axis)
"""


class Xrandr(unittest.TestCase):
    def test_parse(self):
        mons = parse_xrandr(XRANDR)
        self.assertEqual([m.connector for m in mons], ["DP-2", "HDMI-1"])
        self.assertTrue(mons[0].primary)
        self.assertEqual(mons[0].current_mode.refresh, 60.0)
        self.assertEqual(L.max_refresh_mode(mons[0]).refresh, 144.0)
        self.assertEqual((mons[1].x, mons[1].y), (0, 129))


if __name__ == "__main__":
    unittest.main()
