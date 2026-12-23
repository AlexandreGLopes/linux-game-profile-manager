"""Coletores de sistema (CPU, PSI, memória, disco): só leem arquivos pequenos do /proc e /sys."""
import glob
import re
import time
from pathlib import Path

from ...sysinfo import read
from .base import Collector

SECTOR = 512
_DISK_RE = re.compile(r"^(nvme\d+n\d+|sd[a-z]+|vd[a-z]+|mmcblk\d+|xvd[a-z]+)$")


# ---------------------------------------------------------------- parsers puros
def parse_proc_stat(text):
    """-> {'cpu': (busy, total), 'cpu0': (busy, total), ...} em jiffies."""
    out = {}
    for line in text.splitlines():
        if not line.startswith("cpu"):
            continue
        parts = line.split()
        vals = [int(x) for x in parts[1:9]]
        idle = vals[3] + vals[4]
        total = sum(vals)
        out[parts[0]] = (total - idle, total)
    return out


def cpu_percent(prev, cur):
    """prev/cur: (busy, total) -> % (0-100)."""
    dt = cur[1] - prev[1]
    return 0.0 if dt <= 0 else 100.0 * (cur[0] - prev[0]) / dt


def parse_psi(text):
    """'some avg10=0.00 avg60=...\nfull avg10=...' -> {'some': {'avg10': x,...}, 'full': {...}}."""
    out = {}
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        out[parts[0]] = {k: float(v) for k, v in (p.split("=") for p in parts[1:] if "=" in p)}
    return out


def parse_meminfo(text):
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"^(\w+(?:\(\w+\))?):\s+(\d+)", text, re.M)}


def parse_vmstat(text):
    out = {}
    for line in text.splitlines():
        k, _, v = line.partition(" ")
        if v.strip().isdigit():
            out[k] = int(v)
    return out


VM_KEYS = ("pgmajfault", "pswpin", "pswpout", "compact_stall", "thp_fault_alloc")


def vm_counters(vm):
    d = {k: vm.get(k, 0) for k in VM_KEYS}
    d["allocstall"] = sum(v for k, v in vm.items() if k.startswith("allocstall"))
    return d


def parse_diskstats(text):
    """-> {dispositivo: (setores_lidos, setores_escritos)} só de discos inteiros."""
    out = {}
    for line in text.splitlines():
        f = line.split()
        if len(f) >= 10 and _DISK_RE.match(f[2]):
            out[f[2]] = (int(f[5]), int(f[9]))
    return out


# ---------------------------------------------------------------- limite de potência / temperatura Intel (só leitura)
def read_rapl(domain, root="/sys"):
    """Limites do RAPL (sem root) de /sys/class/powercap/<domain> -> {'pl1_w', 'pl2_w'} em W ou None.

    domain: 'intel-rapl:0' (via MSR) ou 'intel-rapl-mmio:0' (via MMIO). PL1 é o constraint 'long_term' e PL2 o
    'short_term'; os índices variam, então a busca é pelo nome. O consumo real (energy_uj) é só de root: não é lido.
    """
    base = f"{root}/class/powercap/{domain}"
    out = {}
    for n in range(4):
        name = read(f"{base}/constraint_{n}_name")
        key = {"long_term": "pl1_w", "short_term": "pl2_w"}.get(name)
        v = read(f"{base}/constraint_{n}_power_limit_uw")
        if key and v.isdigit():
            out[key] = round(int(v) / 1e6, 1)
        if name == "long_term":   # máximo que o processador aceita (o short_term costuma vir 0)
            mx = read(f"{base}/constraint_{n}_max_power_uw")
            if mx.isdigit() and int(mx) > 0:
                out["pl1_max_w"] = round(int(mx) / 1e6, 1)
    return out or None


def find_coretemp(root="/sys"):
    """Caminho do temp*_input 'Package' do hwmon coretemp (CPU Intel), ou None."""
    for h in sorted(glob.glob(f"{root}/class/hwmon/hwmon*")):
        if read(f"{h}/name") != "coretemp":
            continue
        for lab in sorted(glob.glob(f"{h}/temp*_label")):
            if read(lab).startswith("Package"):
                return lab.replace("_label", "_input")
        return f"{h}/temp1_input"
    return None


def read_milli_c(path):
    v = read(path) if path else ""
    return int(v) / 1000 if v.isdigit() else None


def throttle_paths(root="/sys"):
    """-> (arquivo package_throttle_count do cpu0 ou None, [core_throttle_count de todos os cpus])."""
    cpu = f"{root}/devices/system/cpu"
    pkg = f"{cpu}/cpu0/thermal_throttle/package_throttle_count"
    cores = sorted(glob.glob(f"{cpu}/cpu[0-9]*/thermal_throttle/core_throttle_count"))
    return (pkg if Path(pkg).exists() else None), cores


def sum_counts(paths):
    return sum(int(v) for v in (read(p) for p in paths) if v.isdigit())


# ---------------------------------------------------------------- coletores
class CpuCollector(Collector):
    src = "cpu"

    def setup(self):
        self.interval = self.th.cpu_interval
        self.prev = parse_proc_stat(read("/proc/stat"))
        self.freq_hist = []
        self.tctl_path = None
        for h in glob.glob("/sys/class/hwmon/hwmon*"):
            if read(f"{h}/name") == "k10temp":
                self.tctl_path = f"{h}/temp1_input"
        self.max_khz = int(read("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq", "0") or 0)

    def tick(self):
        cur = parse_proc_stat(read("/proc/stat"))
        cores = {k: cpu_percent(self.prev[k], cur[k]) for k in cur if k != "cpu" and k in self.prev}
        total = cpu_percent(self.prev["cpu"], cur["cpu"]) if "cpu" in cur and "cpu" in self.prev else 0
        self.prev = cur
        freqs = {}  # nome do núcleo -> MHz
        for name in cores:
            v = read(f"/sys/devices/system/cpu/{name}/cpufreq/scaling_cur_freq")
            if v.isdigit():
                freqs[name] = int(v) / 1000
        mean_mhz = sum(freqs.values()) / len(freqs) if freqs else 0
        temp = None
        if self.tctl_path:
            v = read(self.tctl_path)
            temp = int(v) / 1000 if v.isdigit() else None
        busiest = max(cores, key=cores.get) if cores else None
        values = {"total_pct": round(total, 1), "max_core_pct": round(cores[busiest], 1) if busiest else 0,
                  "max_core": busiest or "", "mean_mhz": round(mean_mhz)}
        busy_mhz = freqs.get(busiest, 0) if busiest else 0
        if freqs:
            values["max_mhz"] = round(max(freqs.values()))
            values["busy_mhz"] = round(busy_mhz)
        if temp is not None:
            values["tctl_c"] = temp
        self.sample(values)

        if busiest and cores[busiest] >= self.th.cpu_core_pct:
            self.warn("core100", f"{busiest} a {cores[busiest]:.0f}% (thread principal possivelmente travada)",
                      {"core": busiest})
        if temp is not None and temp > self.th.cpu_temp_c:
            self.warn("tctl", f"CPU Tctl {temp:.0f}°C (> {self.th.cpu_temp_c:.0f}°C)")
        # frequência do núcleo mais ocupado (a média de todos varia com a carga, não com o clock)
        if busiest and busy_mhz and cores[busiest] >= 90:
            self.freq_hist = (self.freq_hist + [busy_mhz])[-20:]
            pico = max(self.freq_hist)
            if busy_mhz < 0.75 * pico:
                self.warn("freqdrop", f"queda de frequência no núcleo mais ocupado ({busiest}): "
                                      f"{busy_mhz:.0f} MHz (pico recente {pico:.0f})", cooldown=30)


class PsiCollector(Collector):
    src = "psi"

    def setup(self):
        self.interval = self.th.psi_interval
        if not Path("/proc/pressure/cpu").exists():
            raise RuntimeError("/proc/pressure indisponível neste kernel")

    def tick(self):
        values = {}
        limits = {"memory": self.th.psi_memory, "io": self.th.psi_io, "cpu": self.th.psi_cpu}
        for res, limit in limits.items():
            psi = parse_psi(read(f"/proc/pressure/{res}"))
            some = psi.get("some", {}).get("avg10", 0.0)
            values[f"{res}_some_avg10"] = some
            if "full" in psi:
                values[f"{res}_full_avg10"] = psi["full"].get("avg10", 0.0)
            if some > limit:
                self.warn(res, f"pressão de {res}: some avg10={some:.1f}% (> {limit:g}%)", {"avg10": some}, cooldown=15)
        self.sample(values)


class MemoryCollector(Collector):
    src = "mem"

    def setup(self):
        self.interval = self.th.mem_interval
        self.prev = vm_counters(parse_vmstat(read("/proc/vmstat")))
        self.prev_t = time.monotonic()

    def tick(self):
        now = time.monotonic()
        cur = vm_counters(parse_vmstat(read("/proc/vmstat")))
        dt = max(now - self.prev_t, 1e-3)
        rate = {k: (cur[k] - self.prev[k]) / dt for k in cur}
        self.prev, self.prev_t = cur, now
        mi = parse_meminfo(read("/proc/meminfo"))
        values = {"avail_mb": mi.get("MemAvailable", 0) // 1024, "swap_free_mb": mi.get("SwapFree", 0) // 1024}
        values.update({f"{k}_s": round(v, 1) for k, v in rate.items()})
        self.sample(values)
        if rate["pgmajfault"] > self.th.majfault_s:
            self.warn("majfault", f"pico de major faults: {rate['pgmajfault']:.0f}/s", {"rate": rate["pgmajfault"]})
        swap = rate["pswpin"] + rate["pswpout"]
        if swap > self.th.swap_pages_s:
            self.warn("swap", f"atividade de swap: {swap:.0f} páginas/s", {"rate": swap})
        if rate["compact_stall"] > 0 or rate["allocstall"] > 0:
            self.warn("compact", "compaction/allocation stall de memória detectado",
                      {"compact_stall_s": rate["compact_stall"], "allocstall_s": rate["allocstall"]})


class DiskCollector(Collector):
    src = "disk"

    def setup(self):
        self.interval = self.th.disk_interval
        self.prev = parse_diskstats(read("/proc/diskstats"))
        self.prev_t = time.monotonic()

    def tick(self):
        now = time.monotonic()
        cur = parse_diskstats(read("/proc/diskstats"))
        dt = max(now - self.prev_t, 1e-3)
        rd = sum(cur[d][0] - self.prev.get(d, cur[d])[0] for d in cur) * SECTOR / dt / 1e6
        wr = sum(cur[d][1] - self.prev.get(d, cur[d])[1] for d in cur) * SECTOR / dt / 1e6
        self.prev, self.prev_t = cur, now
        self.sample({"read_mb_s": round(rd, 1), "write_mb_s": round(wr, 1)})
        if rd > self.th.disk_read_mb_s:
            self.warn("diskread", f"leitura de disco alta: {rd:.0f} MB/s", {"mb_s": rd})


class CpuPowerCollector(Collector):
    """Limite de potência (RAPL), temperatura do pacote e limitação térmica da CPU Intel. Só leitura, sem root."""
    src = "cpupower"
    interval = 1.0

    def setup(self):
        self.root = getattr(self, "root", "/sys")
        self.mmio = read_rapl("intel-rapl-mmio:0", self.root)
        self.msr = read_rapl("intel-rapl:0", self.root)
        self.temp_path = find_coretemp(self.root)
        self.pkg_path, self.core_paths = throttle_paths(self.root)
        if not (self.mmio or self.msr or self.temp_path or self.pkg_path or self.core_paths):
            raise RuntimeError("sem RAPL/coretemp Intel")
        self.pl1_peak = 0.0
        self._custom = None   # modo do thermald no snapshot de início (None até o snapshot existir)
        self.thr_streak = 0
        self.prev_t = time.monotonic()
        self.prev_pkg = sum_counts([self.pkg_path]) if self.pkg_path else 0
        self.prev_core = sum_counts(self.core_paths)

    def _thermald_custom(self):
        """True se o snapshot de início diz que o meio-termo do thermald estava ativo (lido com cache)."""
        if self._custom is None:
            snap = getattr(self.session, "snapshot_start", None) or {}
            if not snap:
                return False
            self._custom = ((snap.get("tweaks") or {}).get("thermald") or {}).get("mode") == "custom"
        return self._custom

    def tick(self):
        now = time.monotonic()
        dt = max(now - self.prev_t, 1e-3)
        self.prev_t = now
        values = {}
        mmio = read_rapl("intel-rapl-mmio:0", self.root)
        pl1 = mmio.get("pl1_w") if mmio else None
        if mmio:
            values.update({k: v for k, v in mmio.items() if k in ("pl1_w", "pl2_w")})
        msr = read_rapl("intel-rapl:0", self.root)
        if msr and "pl1_w" in msr:
            values["pl1_msr_w"] = msr["pl1_w"]
        temp = read_milli_c(self.temp_path)
        if temp is not None:
            values["pkg_temp_c"] = temp
        pkg_s = None
        if self.pkg_path:
            cur = sum_counts([self.pkg_path])
            pkg_s = max(cur - self.prev_pkg, 0) / dt
            self.prev_pkg = cur
            values["pkg_throttle_s"] = round(pkg_s, 1)
        if self.core_paths:
            cur = sum_counts(self.core_paths)
            values["core_throttle_s"] = round(max(cur - self.prev_core, 0) / dt, 1)
            self.prev_core = cur
        self.sample(values)

        if pl1 is not None:
            self.pl1_peak = max(self.pl1_peak, pl1)
            if self.pl1_peak and pl1 < 0.9 * self.pl1_peak:
                pico = self.pl1_peak
                if self._thermald_custom():
                    self.warn("pl1_custom", f"thermald (meio-termo) reduziu o PL1: de {pico:.0f} W para {pl1:.0f} W",
                              {"kind": "pl1_custom", "pl1_w": pl1, "peak_w": pico}, cooldown=30, level="info")
                else:
                    self.warn("pl1", f"limite de potência da CPU (PL1) baixou durante a sessão: de {pico:.0f} W para "
                                     f"{pl1:.0f} W (thermald/firmware)", {"kind": "pl1", "pl1_w": pl1, "peak_w": pico},
                              cooldown=30)
        self.thr_streak = self.thr_streak + 1 if pkg_s else 0
        if self.thr_streak >= 3:
            graus = f"{temp:.0f}°C" if temp is not None else "temperatura desconhecida"
            self.warn("throttle", f"CPU em limitação térmica (PROCHOT): {pkg_s:.0f} eventos/s, pacote a {graus}",
                      {"kind": "throttle", "events_s": pkg_s}, cooldown=30)
