"""Parser do CSV do MangoHud e detecção de stutter / frame pacing. Puro (sem Gtk).

ATENÇÃO: escrito sem um CSV real nesta máquina (nenhum log do MangoHud existia). Segue o formato do
MangoHud 0.7/0.8: linhas de metadados (os,cpu,gpu,...) + linha de colunas com `frametime` (ms) e `elapsed`
(ns desde o início). As colunas são localizadas por nome; a unidade de `elapsed` é detectada pela magnitude.
Valide com um log real (ver tests/test_frametimes.py) assim que houver um.
"""
import bisect
import statistics
from collections import deque
from dataclasses import dataclass, field
from typing import List, Optional

TIME_COLUMNS = ("elapsed", "timestamp", "time")


@dataclass
class CsvHeader:
    columns: List[str]
    frametime_idx: int
    time_idx: Optional[int]


def find_header(lines):
    """Procura a linha de colunas (contém 'frametime'). Retorna (CsvHeader, índice_da_linha) ou (None, -1)."""
    for i, line in enumerate(lines):
        cols = [c.strip().lower() for c in line.strip().split(",")]
        if "frametime" in cols and len(cols) > 2:
            t_idx = next((cols.index(c) for c in TIME_COLUMNS if c in cols), None)
            return CsvHeader(cols, cols.index("frametime"), t_idx), i
    return None, -1


def time_scale(max_value: float) -> float:
    """Fator para converter `elapsed` em segundos pela magnitude (ns, µs, ms ou s)."""
    if max_value > 1e11:    # > ~100 s em ns
        return 1e-9
    if max_value > 1e8:
        return 1e-6
    if max_value > 1e5:
        return 1e-3
    return 1.0


def detect_time_scale(raw_times, frametimes_ms):
    """Escolhe a unidade de `elapsed` (ns/µs/ms/s) comparando o intervalo coberto com a soma dos frametimes."""
    if len(raw_times) < 3:
        return time_scale(max(raw_times) if raw_times else 0)
    span = max(raw_times) - min(raw_times)
    total_s = sum(frametimes_ms[1:]) / 1000.0
    if span <= 0 or total_s <= 0:
        return time_scale(max(raw_times))
    return min((1e-9, 1e-6, 1e-3, 1.0), key=lambda sc: abs(span * sc / total_s - 1.0))


def parse_rows(header: CsvHeader, lines):
    """-> [(elapsed_raw|None, frametime_ms)] ignorando linhas inválidas."""
    out = []
    for line in lines:
        parts = line.strip().split(",")
        if len(parts) <= header.frametime_idx:
            continue
        try:
            ft = float(parts[header.frametime_idx])
        except ValueError:
            continue
        t = None
        if header.time_idx is not None and len(parts) > header.time_idx:
            try:
                t = float(parts[header.time_idx])
            except ValueError:
                t = None
        out.append((t, ft))
    return out


def percentile(sorted_vals, p):
    if not sorted_vals:
        return 0.0
    k = min(len(sorted_vals) - 1, max(0, int(round(p / 100 * (len(sorted_vals) - 1)))))
    return sorted_vals[k]


def compute_stats(frametimes_ms):
    """p50, p99, p99.9 (ms) e 1% / 0.1% low (fps)."""
    s = sorted(frametimes_ms)
    if not s:
        return {}
    p99, p999 = percentile(s, 99), percentile(s, 99.9)
    return {"frames": len(s), "p50": percentile(s, 50), "p99": p99, "p999": p999,
            "low1_fps": 1000.0 / p99 if p99 else 0.0, "low01_fps": 1000.0 / p999 if p999 else 0.0,
            "avg_fps": 1000.0 / (sum(s) / len(s))}


@dataclass
class Stutter:
    t: float            # epoch do frame de pico
    peak_ms: float
    median_ms: float
    duration_ms: float
    frames: int = 1

    @property
    def ratio(self):
        return self.peak_ms / self.median_ms if self.median_ms else 0.0


class StutterDetector:
    """Alimentado frame a frame com (t_epoch, frametime_ms). Agrupa stutters a < merge_ms entre si."""

    def __init__(self, factor=2.0, extra_ms=8.0, window=120, ignore_s=5.0, merge_ms=100.0, pacing_ratio=0.25):
        self.factor, self.extra, self.window = factor, extra_ms, window
        self.ignore_s, self.merge_ms, self.pacing_ratio = ignore_s, merge_ms, pacing_ratio
        self._ring = deque()
        self._sorted: List[float] = []
        self._t0 = None
        self._open: Optional[Stutter] = None
        self._open_end = 0.0
        self.completed: List[Stutter] = []
        self.pacing_events: List[dict] = []
        self._sec_vals: List[float] = []
        self._sec_start = None
        self._sec_spike = False
        self.all_frametimes: List[float] = []
        self.all_times: List[float] = []   # instante (epoch) de cada frame, paralelo a all_frametimes

    def _median(self):
        n = len(self._sorted)
        return self._sorted[n // 2] if n else 0.0

    def _push(self, ft):
        self._ring.append(ft)
        bisect.insort(self._sorted, ft)
        if len(self._ring) > self.window:
            old = self._ring.popleft()
            self._sorted.pop(bisect.bisect_left(self._sorted, old))

    def feed(self, t, ft):
        """Retorna lista de Stutters concluídos por este frame (normalmente vazia)."""
        self.all_frametimes.append(ft)
        self.all_times.append(t)
        if self._t0 is None:
            self._t0 = t
        done = []
        med = self._median() if len(self._ring) >= 10 else 0.0
        is_stutter = False
        if med and t - self._t0 >= self.ignore_s:
            is_stutter = ft > max(self.factor * med, med + self.extra)

        # fecha o evento aberto se este frame já está fora da janela de agrupamento
        if self._open and (t - self._open_end) * 1000 > self.merge_ms:
            done.append(self._open)
            self._open = None
        if is_stutter:
            if self._open is None:
                self._open = Stutter(t=t, peak_ms=ft, median_ms=med, duration_ms=ft)
            else:
                self._open.frames += 1
                self._open.duration_ms += ft
                if ft > self._open.peak_ms:
                    self._open.peak_ms, self._open.t = ft, t
            self._open_end = t
            self._sec_spike = True
        else:
            self._push(ft)  # picos não entram na mediana de referência
        self._pacing(t, ft)
        self.completed.extend(done)
        return done

    def flush(self, now=None, force=False):
        """Fecha um evento aberto que já passou da janela de agrupamento (ou à força, ao final)."""
        if self._open and (force or (now is not None and (now - self._open_end) * 1000 > self.merge_ms)):
            s, self._open = self._open, None
            self.completed.append(s)
            return [s]
        return []

    def _pacing(self, t, ft):
        if self._sec_start is None:
            self._sec_start = t
        self._sec_vals.append(ft)
        if t - self._sec_start >= 1.0:
            vals, spike = self._sec_vals, self._sec_spike
            self._sec_vals, self._sec_start, self._sec_spike = [], t, False
            if len(vals) >= 10 and not spike and t - (self._t0 or t) >= self.ignore_s:
                med = statistics.median(vals)
                sd = statistics.pstdev(vals)
                if med and sd / med > self.pacing_ratio:
                    self.pacing_events.append({"t": t, "ratio": sd / med, "median_ms": med})

    def live_stats(self, last_n=3600):
        return compute_stats(self.all_frametimes[-last_n:])

    def window_frametimes(self, since_t):
        """Frametimes dos frames com t >= since_t (all_times é crescente)."""
        return self.all_frametimes[bisect.bisect_left(self.all_times, since_t):]


def split_phases(times, frametimes_ms, stutter_events, th):
    """Separa menus/carregamento da gameplay.

    -> {'gameplay_ft': [...], 'excluded_s': float, 'initial_end': epoch|None,
        'loading_events': [...], 'gameplay_events': [...]}
    Stutter de carregamento: peak_ms >= th.loading_peak_ms e primeira causa 'io/streaming'.
    """
    def is_loading(e):
        d = e.get("data") or {}
        causes = d.get("causes") or []
        return d.get("peak_ms", 0) >= th.loading_peak_ms and bool(causes) and causes[0].get("cause") == "io/streaming"

    loading = [e for e in stutter_events if is_loading(e)]
    gameplay_events = [e for e in stutter_events if not is_loading(e)]
    wins = []
    for e in sorted(loading, key=lambda e: e["t"]):
        a, b = e["t"] - th.loading_pad_s, e["t"] + th.loading_pad_s
        if wins and a <= wins[-1][1]:
            wins[-1][1] = max(wins[-1][1], b)
        else:
            wins.append([a, b])
    initial_end = None
    if times and wins and wins[0][0] <= times[0] + th.loading_initial_s:
        # fase inicial = só o primeiro bloco contínuo de carregamento: encadeia as janelas seguintes que
        # começam a até loading_chain_gap_s do fim da anterior; as demais seguem excluídas individualmente
        n = 1
        initial_end = wins[0][1]
        while n < len(wins) and wins[n][0] - initial_end <= th.loading_chain_gap_s:
            initial_end = wins[n][1]
            n += 1
        wins = wins[n:]
    starts = [w[0] for w in wins]  # janelas já ordenadas e sem sobreposição
    gameplay, excluded = [], 0.0
    for t, ft in zip(times, frametimes_ms):
        if initial_end is not None and t <= initial_end:
            excluded += ft / 1000.0
            continue
        i = bisect.bisect_right(starts, t) - 1
        if i >= 0 and t <= wins[i][1]:
            excluded += ft / 1000.0
            continue
        gameplay.append(ft)
    return {"gameplay_ft": gameplay, "excluded_s": excluded, "initial_end": initial_end,
            "loading_events": loading, "gameplay_events": gameplay_events}
