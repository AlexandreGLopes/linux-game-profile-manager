#!/usr/bin/env python3
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

class App(Gtk.Window):
    def __init__(self):
        super().__init__(title="Game Profile Manager")
        self.set_default_size(500, 400)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(box)

        self.check_dxvk = Gtk.CheckButton(label="DXVK_ASYNC")
        self.check_dxvk.set_tooltip_text(
            "Compila shaders de forma assíncrona no DXVK. Pode reduzir stutter em jogos DirectX 9/10/11 via Proton."
        )

        self.check_cache = Gtk.CheckButton(label="DXVK_STATE_CACHE")
        self.check_cache.set_tooltip_text(
            "Ativa o cache de estado do DXVK. Ajuda a reduzir recompilações e stutter após a primeira execução."
        )

        self.check_gamemode = Gtk.CheckButton(label="GameMode")
        self.check_gamemode.set_tooltip_text(
            "Usa o Feral GameMode para colocar CPU/sistema em modo de maior desempenho durante o jogo."
        )

        self.check_mango = Gtk.CheckButton(label="MangoHud FPS Limit")
        self.check_mango.set_tooltip_text(
            "Usa MangoHud sem overlay visível para limitar o FPS do jogo."
        )

        fps_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.fps_label = Gtk.Label(label="Limite FPS:")
        self.fps_input = Gtk.Entry()
        self.fps_input.set_text("60")
        self.fps_input.set_width_chars(6)

        fps_box.pack_start(self.fps_label, False, False, 0)
        fps_box.pack_start(self.fps_input, False, False, 0)

        self.check_prime = Gtk.CheckButton(label="NVIDIA Offload")
        self.check_prime.set_tooltip_text(
            "Força o jogo a rodar na GPU NVIDIA em notebooks híbridos, sem precisar reiniciar para ativar PRIME."
        )

        box.pack_start(self.check_dxvk, False, False, 0)
        box.pack_start(self.check_cache, False, False, 0)
        box.pack_start(self.check_gamemode, False, False, 0)
        box.pack_start(self.check_mango, False, False, 0)
        box.pack_start(fps_box, False, False, 0)
        box.pack_start(self.check_prime, False, False, 0)

        btn = Gtk.Button(label="Gerar comando Steam")
        btn.connect("clicked", self.generate)
        box.pack_start(btn, False, False, 0)

        self.output = Gtk.Entry()
        box.pack_start(self.output, False, False, 0)

    def generate(self, widget):
        cmd = ""

        if self.check_prime.get_active():
            cmd += "__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia "

        if self.check_dxvk.get_active():
            cmd += "DXVK_ASYNC=1 "

        if self.check_cache.get_active():
            cmd += "DXVK_STATE_CACHE=1 "

        if self.check_mango.get_active():
            fps_limit = self.fps_input.get_text().strip()

            if fps_limit:
                cmd += f"MANGOHUD_CONFIG=no_display,fps_limit={fps_limit} mangohud --dlsym "
            else:
                cmd += "MANGOHUD_CONFIG=no_display mangohud --dlsym "

        if self.check_gamemode.get_active():
            cmd += "gamemoderun "

        cmd += "%command%"

        self.output.set_text(cmd)


if __name__ == "__main__":
    win = App()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
