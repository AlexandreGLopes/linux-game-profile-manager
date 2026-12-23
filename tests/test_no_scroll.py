import unittest

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

from gpm.ui.widgets import install_no_scroll_inputs


class NoScrollTest(unittest.TestCase):
    def test_spin_and_scale_ignore_wheel(self):
        install_no_scroll_inputs()
        install_no_scroll_inputs()
        win = Gtk.Window()
        box = Gtk.Box()
        spin = Gtk.SpinButton.new_with_range(0, 100, 1)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        box.add(spin)
        box.add(scale)
        win.add(box)
        win.show_all()
        for w in (spin, scale):
            self.assertTrue(getattr(w, "_gpm_no_scroll", False))
            ev = Gdk.Event.new(Gdk.EventType.SCROLL)
            ev.window = w.get_window()
            ev.direction = Gdk.ScrollDirection.UP
            w.event(ev)
        self.assertEqual(spin.get_value(), 0)
        self.assertEqual(scale.get_value(), 0)
        win.destroy()


if __name__ == "__main__":
    unittest.main()
