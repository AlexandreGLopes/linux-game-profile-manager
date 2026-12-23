"""Coletor GPU NVIDIA: um único processo contínuo `nvidia-smi -lms` (não chama o nvidia-smi a cada tick)."""
import subprocess
import threading
import time

from ...gpu import nvidia
from .base import Collector, StopCollector


class GpuNvidiaCollector(Collector):
    src = "gpu"
    interval = 0   # tick() bloqueia na leitura da próxima amostra do nvidia-smi

    def setup(self):
        if not nvidia.available():
            raise RuntimeError("nvidia-smi ou driver proprietário NVIDIA indisponível")
        self.index = int(self.session.context.get("nvidia_index", 0))
        self.fields = list(nvidia.query_fields())
        self.pci_bus = nvidia.find_pci_bus()
        self.proc = None
        self.max_sclk = 0
        self._pstate_since = None
        self._idle_logged = False

    # ---- processo
    def _cmd(self):
        ms = max(50, int(self.th.gpu_interval * 1000))
        return [nvidia.SMI, f"--query-gpu={','.join(self.fields)}", "--format=csv,noheader,nounits",
                "-lms", str(ms), "-i", str(self.index)]

    def _spawn(self):
        return subprocess.Popen(self._cmd(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def _now(self):
        return time.monotonic()

    def _kill_on_stop(self, proc):
        """O readline() bloqueia; ao parar a sessão, matar o processo é o que destrava a thread."""
        self.session.stop_event.wait()
        try:
            proc.kill()
        except Exception:
            pass

    def teardown(self):
        proc = getattr(self, "proc", None)
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=1)
            except Exception:
                pass

    # ---- amostra
    def tick(self):
        if self.proc is None:
            # dGPU em repouso (RTD3): consultar acordaria a placa; espera ela ficar ativa (ex.: o jogo abrir).
            if nvidia.runtime_suspended(self.pci_bus):
                if not self._idle_logged:
                    self._idle_logged = True
                    self.info("dGPU em repouso (economia de energia); aguardando ela ficar ativa")
                self.session.stop_event.wait(1.0)
                return
            self.proc = self._spawn()
            threading.Thread(target=self._kill_on_stop, args=(self.proc,), daemon=True).start()
        line = self.proc.stdout.readline()
        if not line:
            if self.session.stop_event.is_set():
                return
            raise StopCollector("o processo nvidia-smi encerrou")
        line = line.strip()
        if len(line.split(",")) != len(self.fields):
            return  # linha que não casa com os campos (mensagem de erro, linha de coleta etc.)
        self._process(nvidia.parse_query(line, self.fields))

    def _process(self, v):
        s = nvidia.stats_from_values(v)
        busy, sclk, pstate = s["busy"], s["sclk"], s["pstate"]
        reasons = s["reasons"]
        temp = s["temps"].get("gpu")
        vals = {"sclk": sclk, "mclk": s["mclk"], "busy": busy,
                "vram_used_mb": v.get("memory.used") or 0, "vram_total_mb": v.get("memory.total") or 0,
                "pstate": pstate, "reasons": reasons}
        if s["power"] is not None:
            vals["power_w"] = round(s["power"], 1)
        if temp is not None:
            vals["gpu_temp_c"] = temp
        if s.get("power_requested") is not None:
            vals["power_requested_w"] = round(s["power_requested"], 1)
        self.sample(vals)

        active = [r for r in reasons if r != "GpuIdle"]
        why = f" [{', '.join(nvidia.reason_texts(active))}]" if active else ""
        if sclk:
            self.max_sclk = max(self.max_sclk, sclk)
        if busy is not None and busy >= 90 and sclk and self.max_sclk and sclk < 0.6 * self.max_sclk:
            self.warn("clock", f"clock caindo com GPU ocupada: {sclk} MHz (pico {self.max_sclk}) a {busy}%{why}")
        # Em notebooks o driver marca SwPowerCap/SwThermalSlowdown mesmo em repouso (P3/P8, poucos watts):
        # só são limitação de verdade com a GPU trabalhando.
        working = busy is not None and busy >= 50
        if working and set(reasons) & nvidia.POWER_REASONS:
            self.warn("powercap", f"GPU limitada por potência{why}", {"kind": "powercap"}, cooldown=30)
        hot = temp is not None and temp > self.th.nvidia_temp_c
        if hot:
            self.warn("temp", f"GPU quente: {temp:.0f}°C{why}", {"kind": "temp"})
        elif working and set(reasons) & nvidia.THERMAL_REASONS and temp is not None and temp < 75:
            self.warn("temp", f"GPU limitada pelo térmico do notebook (GPU a {temp:.0f}°C: o limite vem da "
                              f"refrigeração compartilhada com a CPU)", {"kind": "temp_shared"})
        elif working and set(reasons) & nvidia.THERMAL_REASONS:
            at = f" a {temp:.0f}°C" if temp is not None else ""
            self.warn("temp", f"GPU limitada por temperatura{at}{why}", {"kind": "temp"})
        used, total = vals["vram_used_mb"], vals["vram_total_mb"]
        if total and used and 100 * used / total > self.th.vram_pct:
            self.warn("vram", f"VRAM > {self.th.vram_pct:.0f}%: {used}/{total} MB")
        # pstate: GPU ocupada mas fora de P0 por mais de 2 s = clocks não subiram
        now = self._now()
        if busy is not None and busy >= 50 and pstate and pstate != "P0":
            if self._pstate_since is None:
                self._pstate_since = now
            elif now - self._pstate_since > 2.0:
                self.warn("pstate", f"GPU a {busy}% mas em {pstate} há {now - self._pstate_since:.0f} s (clocks não subiram){why}")
        else:
            self._pstate_since = None
