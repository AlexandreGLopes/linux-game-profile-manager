"""Base dos coletores: thread com stop_event, intervalo e isolamento de falhas."""
import threading
import time


class StopCollector(Exception):
    """Levantada em tick() para encerrar o coletor (avisa uma vez e sai do loop)."""


class Collector(threading.Thread):
    src = "collector"
    interval = 1.0

    def __init__(self, session):
        super().__init__(daemon=True, name=f"diag-{self.src}")
        self.session = session
        self.th = session.thresholds
        self._last_warn = {}
        self._reported = set()

    # ---- API para as subclasses
    def setup(self):
        pass

    def tick(self):
        raise NotImplementedError

    def teardown(self):
        pass

    def info(self, msg, data=None):
        self.session.emit(self.src, "info", msg, data)

    def warn(self, key, msg, data=None, cooldown=10.0, level="warn"):
        now = time.monotonic()
        if now - self._last_warn.get(key, -1e9) >= cooldown:
            self._last_warn[key] = now
            self.session.emit(self.src, level, msg, data)

    def sample(self, values):
        self.session.sample(self.src, values)

    # ---- loop
    def run(self):
        stop = self.session.stop_event
        try:
            self.setup()
        except Exception as exc:  # falha de um coletor não derruba a sessão
            self.session.emit(self.src, "warn", f"coletor '{self.src}' desativado: {exc}")
            return
        while not stop.is_set():
            t0 = time.monotonic()
            try:
                self.tick()
            except StopCollector as exc:
                self.session.emit(self.src, "warn", f"coletor '{self.src}' encerrado: {exc}")
                break
            except Exception as exc:
                text = f"{type(exc).__name__}: {exc}"
                if text not in self._reported:
                    self._reported.add(text)
                    self.session.emit(self.src, "warn", f"coletor '{self.src}' com erro: {text}")
            stop.wait(max(0.01, self.interval - (time.monotonic() - t0)))
        try:
            self.teardown()
        except Exception:
            pass
