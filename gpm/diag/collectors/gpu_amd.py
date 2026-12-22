"""Coletor GPU AMD (sysfs, 250 ms)."""
from ...gpu import amd
from .base import Collector

MB = 1024 * 1024


class GpuAmdCollector(Collector):
    src = "gpu"

    def setup(self):
        self.interval = self.th.gpu_interval
        self.card = amd.find_card()
        if not self.card:
            raise RuntimeError("nenhuma GPU AMD detectada")
        self.reader = amd.FastReader(self.card)
        self.max_sclk = 0
        self.gtt_hist = []

    def tick(self):
        s = self.reader.read()
        busy = int(s["busy"]) if str(s["busy"]).isdigit() else None
        vals = {"sclk": s["sclk"], "mclk": s["mclk"], "busy": busy,
                "vram_used_mb": (s["vram_used"] or 0) // MB, "vram_total_mb": (s["vram_total"] or 0) // MB,
                "gtt_mb": (s["gtt_used"] or 0) // MB, "level": s["level"], "profile": s["profile"]}
        if "junction" in s["temps"]:
            vals["junction_c"] = s["temps"]["junction"]
        if s["power"] is not None:
            vals["power_w"] = round(s["power"], 1)
        self.sample(vals)

        if s["sclk"]:
            self.max_sclk = max(self.max_sclk, s["sclk"])
        if busy is not None and busy >= 90 and s["sclk"] and self.max_sclk and s["sclk"] < 0.6 * self.max_sclk:
            self.warn("clock", f"clock caindo com GPU ocupada: {s['sclk']} MHz (pico {self.max_sclk}) a {busy}%")
        if s["vram_total"] and s["vram_used"] and 100 * s["vram_used"] / s["vram_total"] > self.th.vram_pct:
            self.warn("vram", f"VRAM > {self.th.vram_pct:.0f}%: {vals['vram_used_mb']}/{vals['vram_total_mb']} MB")
        self.gtt_hist = (self.gtt_hist + [vals["gtt_mb"]])[-16:]  # ~4 s
        if vals["gtt_mb"] - min(self.gtt_hist) > self.th.gtt_growth_mb:
            self.warn("gtt", f"GTT crescendo +{vals['gtt_mb'] - min(self.gtt_hist)} MB (VRAM estourando para a RAM)",
                      {"gtt_mb": vals["gtt_mb"]}, cooldown=15)
        if vals.get("junction_c") and vals["junction_c"] > self.th.junction_c:
            self.warn("temp", f"junction {vals['junction_c']:.0f}°C (> {self.th.junction_c:.0f}°C)", {"kind": "temp"})
        if s["power"] and s["power_cap"] and s["power"] >= 0.98 * s["power_cap"]:
            self.warn("powercap", f"GPU no limite de potência ({s['power']:.0f}/{s['power_cap']:.0f} W)",
                      {"kind": "powercap"}, cooldown=30)
