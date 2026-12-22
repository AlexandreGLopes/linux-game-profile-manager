"""Coletor de frametimes (CSV do MangoHud, tail incremental) e do log do Proton."""
import re
import time
from pathlib import Path

from ... import paths
from .. import correlate, frametimes, launch
from .base import Collector


def newest_csv(folder, since):
    folder = Path(folder)
    if not folder.is_dir():
        return None
    best, best_m = None, 0
    for p in folder.glob("*.csv"):
        if p.name.endswith("summary.csv"):
            continue
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if m >= since and m >= best_m:
            best, best_m = p, m
    return best


class FrametimeCollector(Collector):
    src = "frames"
    interval = 0.25

    def setup(self):
        th = self.th
        self.detector = frametimes.StutterDetector(th.stutter_factor, th.stutter_extra_ms, th.stutter_window,
                                                   th.stutter_ignore_s, th.stutter_merge_ms, th.pacing_ratio)
        self.session.detector = self.detector
        self.folder = self.session.context.get("mangohud_dir") or paths.mangologs_dir()
        try:  # o MangoHud não cria output_folder sozinho e falha em silêncio
            Path(self.folder).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self._game_since = None
        self.path = None
        self.offset = 0
        self.carry = ""
        self.head_lines = []
        self.header = None
        self.scale = None
        self.pending = []
        self._pacing_seen = 0
        self._last_stat = 0
        self._stutter_times = []
        self._warned_60 = False

    # ---- arquivo
    def _switch(self, path):
        self.path, self.offset, self.carry = path, 0, ""
        self.head_lines, self.header, self.scale = [], None, None
        self.info(f"lendo frametimes de {path.name}")

    def _read_new(self):
        p = newest_csv(self.folder, (self.session.started or 0) - 2)
        if p is None:
            return []
        if p != self.path:
            self._switch(p)
        try:
            size = p.stat().st_size
            if size < self.offset:
                self._switch(p)
            with open(p, "r", errors="replace") as fh:
                fh.seek(self.offset)
                chunk = fh.read()
                self.offset = fh.tell()
        except OSError:
            return []
        text = self.carry + chunk
        lines = text.split("\n")
        self.carry = lines.pop()  # última linha possivelmente incompleta
        if self.header is None:
            self.head_lines.extend(lines)
            hdr, idx = frametimes.find_header(self.head_lines)
            if hdr is None:
                return []
            self.header = hdr
            lines = self.head_lines[idx + 1:]
            self.head_lines = []
        return frametimes.parse_rows(self.header, lines)

    # ---- loop
    def tick(self):
        rows = self._read_new()
        self._check_nolog()
        now = time.time()
        if rows:
            raws = [r[0] for r in rows if r[0] is not None]
            if raws and self.scale is None and len(raws) == len(rows):
                self.scale = frametimes.detect_time_scale(raws, [r[1] for r in rows])
            if raws and self.scale:
                last = max(raws) * self.scale
                epochs = [now - (last - (r[0] * self.scale if r[0] is not None else last)) for r in rows]
            else:  # sem coluna de tempo: reconstrói pelos próprios frametimes
                epochs, acc = [], 0.0
                for _t, ft in reversed(rows):
                    epochs.append(now - acc)
                    acc += ft / 1000
                epochs.reverse()
            for (_t, ft), ep in zip(rows, epochs):
                self.pending.extend(self.detector.feed(ep, ft))
        self.pending.extend(self.detector.flush(now=now))
        self._emit_ready(now)
        self._emit_pacing()
        self._maybe_stats(now)

    def _check_nolog(self):
        """Avisa uma vez se o jogo já roda há um tempo e o MangoHud não gravou nenhum CSV."""
        if not self.session.game_pid:
            self._game_since = None
            return
        mono = time.monotonic()
        if self._game_since is None:
            self._game_since = mono
        if self.path is None and mono - self._game_since > self.th.nolog_warn_s:
            self.warn("nolog", f"MangoHud não gravou frametimes em {self.folder}: confira se o comando colado na Steam "
                               "tem output_folder com essa pasta e autostart_log (ou aperte Shift_L+F2 no jogo para iniciar o log)",
                      {"kind": "nolog", "folder": str(self.folder)}, cooldown=1e9)

    def _emit_ready(self, now, force=False):
        keep = []
        for s in self.pending:
            if force or now >= s.t + correlate.AFTER + 0.05:
                self._emit_stutter(s, now)
            else:
                keep.append(s)
        self.pending = keep

    def _emit_stutter(self, s, now):
        mono = time.monotonic() - (now - s.t)
        with self.session._lock:
            rings = {k: list(v) for k, v in self.session.rings.items()}
            events = list(self.session.events)
        causes, context = correlate.correlate(mono, rings, events, self.th)
        top = "/".join(c["cause"] for c in causes[:2])
        msg = f"{s.peak_ms:.1f} ms (mediana {s.median_ms:.1f} ms, {s.ratio:.1f}x)" + (f" [{top}]" if top else "")
        self._stutter_times.append(s.t)
        self.session.emit("frames", "stutter", msg,
                          {"peak_ms": s.peak_ms, "median_ms": s.median_ms, "ratio": s.ratio,
                           "duration_ms": s.duration_ms, "frames": s.frames, "causes": causes, "context": context},
                          t=s.t, mono=mono)

    def _emit_pacing(self):
        evs = self.detector.pacing_events
        while self._pacing_seen < len(evs):
            e = evs[self._pacing_seen]
            self._pacing_seen += 1
            self.warn("pacing", f"pacing irregular: desvio/mediana {e['ratio']:.2f} (mediana {e['median_ms']:.1f} ms) sem picos",
                      {"kind": "pacing", **e}, cooldown=5)

    def _maybe_stats(self, now):
        if now - self._last_stat < 1.0 or not self.detector.all_frametimes:
            return
        self._last_stat = now
        st = self.detector.live_stats()
        recent = [t for t in self._stutter_times if t >= now - 60]
        st["stutters_min"] = len(recent)
        self.session.frame_stats = st
        self.sample({"p50": round(st["p50"], 2), "p99": round(st["p99"], 2), "avg_fps": round(st["avg_fps"], 1)})
        if not self._warned_60:
            self._check_fps60(now)

    def _check_fps60(self, now):
        """Avisa se o FPS ficou agrupado em ~60 (limitador/VSync) nos últimos segundos, com monitor de >= 100 Hz."""
        th, det = self.th, self.detector
        if not det.all_times:
            return
        win = det.window_frametimes(det.all_times[-1] - th.fps60_window_s)
        if len(win) < th.fps60_min_frames:
            return
        avg = 1000.0 / (sum(win) / len(win))
        if not 58 <= avg <= 61.5:
            return
        s = sorted(win)
        if frametimes.percentile(s, 10) < 15.4 or frametimes.percentile(s, 90) > 18.2:
            return
        info = getattr(self.session, "launch_info", None)
        if info is not None:  # configuração efetiva do jogo; o perfil aberto pode não ser o dele
            lim = launch.mangohud_fps_limit(info.get("env"))
            if lim is not None and 58 <= lim <= 61:
                return  # limitador de 60 ligado de propósito
        else:
            prof = self.session.context.get("get_profile", lambda: {})() or {}
            try:
                lim = float(prof.get("fps_limit"))
            except (TypeError, ValueError):
                lim = None
            if prof.get("fps_limit_enabled") and lim is not None and 58 <= lim <= 61:
                return  # limitador de 60 ligado de propósito
        for m in self.session.context.get("get_monitors", lambda: [])() or []:
            if m.enabled and m.primary and m.current_mode:
                from ...display import layout as L
                best = L.max_refresh_mode(m)
                if best and best.refresh >= 100:
                    self._warned_60 = True
                    self.session.emit("display", "warn",
                                      f"FPS medido colado em ~60 com monitor {m.connector} de {best.refresh:.0f} Hz "
                                      f"(Hz atual {m.current_mode.refresh:.0f})", {"kind": "fps60"})

    def teardown(self):
        self.pending.extend(self.detector.flush(force=True))
        self._emit_ready(time.time(), force=True)


class ProtonLogCollector(Collector):
    """k: tail do ~/steam-*.log mais novo; conta linhas por segundo (não joga tudo na view)."""
    src = "protonlog"
    interval = 1.0
    PAT_SHADER = re.compile(r"shader|pipeline|compil", re.I)
    PAT_ERR = re.compile(r"err:", re.I)

    def setup(self):
        self.path, self.offset = None, 0

    def tick(self):
        logs = []
        for p in Path.home().glob("steam-*.log"):
            try:
                if p.stat().st_mtime >= (self.session.started or 0) - 2:
                    logs.append(p)
            except OSError:
                pass
        if not logs:
            return
        p = max(logs, key=lambda x: x.stat().st_mtime)
        if p != self.path:
            self.path, self.offset = p, p.stat().st_size if p.stat().st_mtime < (self.session.started or 0) else 0
            self.info(f"acompanhando {p.name}")
        size = p.stat().st_size
        if size < self.offset:
            self.offset = 0
        n_sh = n_err = 0
        last_err = ""
        with open(p, "rb") as fh:
            fh.seek(self.offset)
            data = fh.read(2 * 1024 * 1024)
            self.offset += len(data)
        for line in data.decode(errors="replace").splitlines():
            if self.PAT_ERR.search(line):
                n_err += 1
                last_err = line
            if self.PAT_SHADER.search(line):
                n_sh += 1
        self.sample({"shader_lines": n_sh, "err_lines": n_err})
        if n_err:
            self.warn("err", f"log do Proton: {n_err} linhas 'err:' (última: {last_err[:120]})", cooldown=10)
