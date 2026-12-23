"""Orquestra coletores, fila de eventos, gravação em disco e exportação. Sem Gtk."""
import csv
import json
import os
import queue
import threading
import time
import zipfile
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

from .. import paths
from .collectors.frames import FrametimeCollector, ProtonLogCollector
from ..gpu import nvidia
from .collectors.gpu_amd import GpuAmdCollector
from .collectors.gpu_nvidia import GpuNvidiaCollector
from .collectors.journal import JournalCollector
from .collectors.processes import (ExternalProcessCollector, GameDetector, GameProcessCollector)
from .collectors.snapshot import monitors_info, snapshot_warnings, take_snapshot
from .collectors.system import CpuCollector, CpuPowerCollector, DiskCollector, MemoryCollector, PsiCollector
from . import launch
from .config import Thresholds

RING = 4800  # ~20 min a 250 ms
PROTON_LOG_MAX = 20 * 1024 * 1024


class Session:
    def __init__(self, context=None, thresholds=None, base_dir=None, collectors=None):
        self.context = context or {}
        self.thresholds = thresholds or Thresholds()
        self.base_dir = Path(base_dir) if base_dir else paths.sessions_dir()
        self.stop_event = threading.Event()
        self.events = []                 # todos os eventos (não-amostras), em memória
        self.rings = {}                  # src -> deque[(mono, dict)]
        self.latest = {}                 # src -> dict (última amostra)
        self.rows = []                   # linhas de samples.csv (1/s)
        self.ui_queue = queue.Queue()
        self._lock = threading.Lock()
        self._pending = []               # eventos ainda não escritos em disco
        self.game_pid = None
        self.game_name = None
        self.game_tree = set()
        self.game_override = None
        self.game_seen = Counter()  # nome do jogo -> segundos detectado
        self.started = None
        self.started_mono = None
        self.ended = None
        self.dir = None
        self.running = False
        self.snapshot_start = {}
        self.snapshot_end = {}
        self.launch_info = None              # configuração efetiva do jogo (diag.launch.capture)
        self.launch_probe = None             # efeitos observados no processo (diag.launch.probe_process)
        self.launch_probe_count = 0          # sondas bem-sucedidas (detecção, periódicas e a final)
        self.verify_checks = []              # verificação dos ajustes (diag.verify), calculada no resumo
        self.extra_collectors = collectors   # None = padrão
        self._threads = []
        self.detector = None                 # StutterDetector (coletor de frametimes)
        self.frame_stats = {}
        self.listeners = []                  # callbacks(event) chamados na thread do emissor (use fila na UI)

    # ------------------------------------------------------------ eventos
    def emit(self, src, level, msg, data=None, t=None, mono=None):
        ev = {"t": t if t is not None else time.time(), "mono": mono if mono is not None else time.monotonic(), "src": src,
              "level": level, "msg": msg, "data": data or {}}
        with self._lock:
            self.events.append(ev)
            self._pending.append(ev)
        self.ui_queue.put(ev)
        for cb in list(self.listeners):
            try:
                cb(ev)
            except Exception:
                pass
        return ev

    def sample(self, src, values):
        now = time.monotonic()
        with self._lock:
            self.rings.setdefault(src, deque(maxlen=RING)).append((now, dict(values)))
            self.latest.setdefault(src, {}).update(values)

    def clear_latest(self, src):
        with self._lock:
            self.latest.pop(src, None)

    def main_game_name(self):
        """Nome detectado por mais tempo (o último pode ser um processo auxiliar no fechamento do jogo)."""
        return self.game_seen.most_common(1)[0][0] if self.game_seen else self.game_name

    def mark(self, text=""):
        return self.emit("user", "mark", text or "marcador")

    # ------------------------------------------------------------ ciclo de vida
    def gpu_collectors(self):
        """Um coletor de GPU pelo fabricante ativo (context['vendor']); sem vendor, mantém o comportamento antigo."""
        vendor = self.context.get("vendor")
        if vendor is None or vendor == "amd":
            return [GpuAmdCollector]
        if vendor in ("nvidia", "intel") and nvidia.available():
            return [GpuNvidiaCollector]
        self.emit("session", "warn", f"sem coletor de GPU para {vendor}")
        return []

    def default_collectors(self):
        return self.gpu_collectors() + [CpuCollector, CpuPowerCollector, PsiCollector, MemoryCollector, DiskCollector, GameDetector,
                                        GameProcessCollector, ExternalProcessCollector, JournalCollector,
                                        FrametimeCollector, ProtonLogCollector]

    def start(self):
        self.started = time.time()
        self.started_mono = time.monotonic()
        stamp = datetime.fromtimestamp(self.started).strftime("%Y-%m-%d_%H-%M-%S")
        self.dir = self.base_dir / stamp
        self.dir.mkdir(parents=True, exist_ok=True)
        self.running = True
        self.emit("session", "info", f"gravação iniciada ({self.dir})")
        classes = self.extra_collectors if self.extra_collectors is not None else self.default_collectors()
        for cls in classes:
            c = cls(self)
            self._threads.append(c)
            c.start()
        for target in (self._writer, self._snapshot_start_job):
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self._threads.append(t)

    def _snapshot_start_job(self):
        try:
            self.snapshot_start = take_snapshot(self.context)
            (self.dir / "snapshot_start.json").write_text(json.dumps(self.snapshot_start, indent=2, ensure_ascii=False, default=str))
            for w in snapshot_warnings(self.snapshot_start):
                self.emit("snapshot", "warn", w)
            self.emit("snapshot", "info", "snapshot inicial gravado")
        except Exception as exc:
            self.emit("snapshot", "warn", f"snapshot inicial falhou: {exc}")

    def stop(self):
        if not self.running:
            return
        self.running = False
        self.stop_event.set()
        self.ended = time.time()
        self._probe_again()
        for t in self._threads:
            t.join(timeout=1.5)
        self._finish_launch()
        try:
            self.snapshot_end = take_snapshot(self.context, rebar=False)
            if self.launch_info:
                self.snapshot_end["launch"] = self.launch_info
            if self.snapshot_start and "rebar" in self.snapshot_start:
                self.snapshot_end["rebar"] = self.snapshot_start["rebar"]  # não muda com o PC ligado
            (self.dir / "snapshot_end.json").write_text(json.dumps(self.snapshot_end, indent=2, ensure_ascii=False, default=str))
        except Exception as exc:
            self.emit("snapshot", "warn", f"snapshot final falhou: {exc}")
        self.emit("session", "info", "gravação encerrada")
        self.flush()
        self.write_summary()

    def _probe_again(self):
        """Segunda sonda perto do fim, se o jogo ainda estiver vivo (o MangoHud às vezes carrega depois do
        primeiro instante). Combina com a primeira por OR."""
        pid = self.game_pid
        if not pid or not os.path.isdir(f"/proc/{pid}"):
            return
        self.run_probe(pid)

    def run_probe(self, pid, reset=False):
        """Sonda o processo e combina com as anteriores por OR. reset=True descarta as anteriores (jogo novo)."""
        try:
            result = launch.probe_process(pid)
        except Exception:
            return
        if reset:
            self.launch_probe, self.launch_probe_count = None, 0
        self.launch_probe = launch.merge_probes(self.launch_probe, result)
        self.launch_probe_count += 1

    def _finish_launch(self):
        """Relê o comando da Steam (pode ter mudado durante a gravação) e grava launch.json."""
        info = self.launch_info
        if not info:
            return
        try:
            if info.get("appid"):
                now = launch.find_launch_options(info["appid"])
                end = launch.redact_home(now["options"]) if now else None
                if end is not None and end != info.get("options"):
                    info["options_end"] = end
            if self.launch_probe is not None:
                info["probe"] = self.launch_probe
            (self.dir / "launch.json").write_text(json.dumps(info, indent=2, ensure_ascii=False, default=str))
        except Exception as exc:
            self.emit("session", "warn", f"launch.json falhou: {exc}")

    # ------------------------------------------------------------ disco
    def _writer(self):
        last_csv = 0
        while not self.stop_event.wait(1.0):
            self._take_row()
            self.flush()
            if time.monotonic() - last_csv > 30:
                self.write_csv()
                last_csv = time.monotonic()

    def _take_row(self):
        with self._lock:
            row = {"t": round(time.time(), 3)}
            for src, vals in self.latest.items():
                for k, v in vals.items():
                    row[f"{src}.{k}"] = v
            self.rows.append(row)

    def flush(self):
        if not self.dir:
            return
        with self._lock:
            pending, self._pending = self._pending, []
        if pending:
            with open(self.dir / "events.jsonl", "a", encoding="utf-8") as fh:
                for ev in pending:
                    fh.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        self.write_csv()

    def write_csv(self):
        if not self.dir:
            return
        with self._lock:
            rows = list(self.rows)
        if not rows:
            return
        cols = ["t"] + sorted({k for r in rows for k in r if k != "t"})
        with open(self.dir / "samples.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    def write_summary(self):
        from . import report
        text = report.build_summary(self)
        (self.dir / "summary.md").write_text(text, encoding="utf-8")
        (self.dir / "verify.json").write_text(json.dumps(self.verify_checks, indent=2, ensure_ascii=False, default=str),
                                              encoding="utf-8")
        return text

    # ------------------------------------------------------------ exportação
    def mangohud_csvs(self):
        folder = Path(self.context.get("mangohud_dir") or paths.mangologs_dir())
        if not folder.is_dir() or not self.started:
            return []
        end = self.ended or time.time()
        out = []
        for p in sorted(folder.glob("*.csv")):
            try:
                m = p.stat().st_mtime
            except OSError:
                continue
            if m >= self.started - 5 and m <= end + 3600:
                out.append(p)
        return out

    def proton_log(self):
        logs = sorted(Path.home().glob("steam-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        if logs and logs[0].stat().st_mtime >= (self.started or 0) - 5:
            return logs[0]
        return None

    def export(self, zip_path):
        """Funciona com a gravação rodando: faz flush e empacota o estado atual."""
        self.flush()
        text = self.write_summary()
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(self.dir.iterdir()):
                if p.is_file() and p.name != "summary.md":
                    z.write(p, f"{self.dir.name}/{p.name}")
            z.writestr(f"{self.dir.name}/summary.md", text)
            for p in self.mangohud_csvs():
                z.write(p, f"{self.dir.name}/mangohud/{p.name}")
            log = self.proton_log()
            if log:
                size = log.stat().st_size
                with open(log, "rb") as fh:
                    if size > PROTON_LOG_MAX:
                        fh.seek(size - PROTON_LOG_MAX)
                    z.writestr(f"{self.dir.name}/proton/{log.name}", fh.read())
        return zip_path

    # ------------------------------------------------------------ display (j2)
    def on_monitors(self, monitors):
        """Chamado pela UI (thread GTK) a cada MonitorsChanged. Registra início e mudanças de Hz/resolução."""
        info = monitors_info(monitors)
        key = json.dumps(info, sort_keys=True)
        if key == getattr(self, "_last_display", None):
            return
        first = getattr(self, "_last_display", None) is None
        self._last_display = key
        desc = " · ".join(f"{m['connector']} {m['mode']} @ {m['hz']:.0f} Hz" if m["enabled"] and m["hz"]
                          else f"{m['connector']} desligado" for m in info)
        self.emit("display", "info", ("tela: " if first else "mudança de tela: ") + desc, {"monitors": info})
        for m in info:
            if m["enabled"] and m["hz"] and m["max_hz"] and m["max_hz"] - m["hz"] > 1 and m["primary"]:
                self.emit("display", "warn",
                          f"{m['connector']} em {m['hz']:.0f} Hz com suporte a {m['max_hz']:.0f} Hz")
