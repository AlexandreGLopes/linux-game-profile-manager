"""Coletores de processos: externos (g), processo do jogo (h) e detecção do jogo."""
import os
import time
from pathlib import Path

from ...sysinfo import read
from .. import launch
from .base import Collector

CLK_TCK = os.sysconf("SC_CLK_TCK")
WINE_NOISE = {"services.exe", "winedevice.exe", "explorer.exe", "plugplay.exe", "svchost.exe", "rpcss.exe",
              "conhost.exe", "start.exe", "tabtip.exe", "wineserver", "reaper", "steam.exe", "winedbg.exe",
              "crashhandler.exe", "steamwebhelper.exe", "pressure-vessel", "xalia.exe", "iexplore.exe",
              "rundll32.exe", "wineboot.exe", "unitycrashhandler64.exe", "d3ddriverquery64.exe",
              "d3ddriverquery.exe", "wineconsole.exe", "cmd.exe", "powershell.exe", "msiexec.exe",
              "vc_redist.x64.exe"}
# lançadores do runtime da Steam: têm o .exe na linha de comando, mas não são o jogo
LAUNCHERS = {"srt-bwrap", "bwrap", "pressure-vessel-wrap", "pv-adverb", "proton", "python3", "steam-launch-wr",
             "reaper", "sh", "bash", "gamemoderun", "mangohud", "gamescope"}
# processos auxiliares que o próprio Diagnóstico lança
OWN_HELPERS = {"nvidia-smi"}
SELF_PID = os.getpid()


def parse_stat(text):
    """/proc/<pid>/stat -> dict(comm, state, ppid, utime, stime, threads, majflt) ou None."""
    try:
        l, r = text.index("("), text.rindex(")")
    except ValueError:
        return None
    comm = text[l + 1:r]
    f = text[r + 2:].split()
    try:
        return {"comm": comm, "state": f[0], "ppid": int(f[1]), "majflt": int(f[9]),
                "utime": int(f[11]), "stime": int(f[12]), "threads": int(f[17])}
    except (IndexError, ValueError):
        return None


def fast_ticks(text):
    """(comm, utime+stime) de /proc/<pid>/stat sem montar dict. None se inválido."""
    head, sep, tail = text.rpartition(")")
    if not sep:
        return None
    f = tail.split(None, 13)
    try:
        return head[head.index("(") + 1:], int(f[11]) + int(f[12])
    except (IndexError, ValueError):
        return None


def list_pids(proc="/proc"):
    return [int(p) for p in os.listdir(proc) if p.isdigit()]


def proc_env_has(pid, key, proc="/proc"):
    try:
        data = Path(f"{proc}/{pid}/environ").read_bytes()
    except OSError:
        return False
    return key.encode() + b"=" in data


def proc_env_value(pid, key, proc="/proc"):
    """Valor de uma variável do ambiente do processo, ou None se ausente/ilegível."""
    try:
        data = Path(f"{proc}/{pid}/environ").read_bytes()
    except OSError:
        return None
    prefix = key.encode() + b"="
    for item in data.split(b"\0"):
        if item.startswith(prefix):
            return item[len(prefix):].decode(errors="replace")
    return None


def game_display_name(pid, proc="/proc"):
    """Nome do .exe da linha de comando (ex.: LOTF2.exe); o comm costuma ser o nome da thread (GameThread)."""
    try:
        cmd = Path(f"{proc}/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        cmd = ""
    exe = [t for t in cmd.replace("\\", "/").split() if t.lower().endswith(".exe")]
    if exe:
        return exe[0].rsplit("/", 1)[-1]
    st = parse_stat(read(f"{proc}/{pid}/stat")) or {}
    return st.get("comm", "?")


def find_game_pids(proc="/proc", is_tool=None):
    """-> (pid_preferido_ou_None, {pids da árvore do jogo}). Procura STEAM_COMPAT_APP_ID no environ.
    is_tool: função appid -> bool (padrão: launch.compat_tool_name); AppID de Proton/runtime não é o jogo."""
    if is_tool is None:
        def is_tool(appid):
            return launch.compat_tool_name(appid) is not None
    tree, best, best_score = set(), None, -1
    for pid in list_pids(proc):
        if pid == SELF_PID or not proc_env_has(pid, "STEAM_COMPAT_APP_ID", proc):
            continue
        tree.add(pid)
        st = parse_stat(read(f"{proc}/{pid}/stat"))
        if not st:
            continue
        try:
            cmd = Path(f"{proc}/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            cmd = ""
        exe = [t for t in cmd.replace("\\", "/").split() if t.lower().endswith(".exe")]
        name = st["comm"].lower()
        if name in WINE_NOISE or name in LAUNCHERS or not (exe or name.endswith(".exe")):
            continue
        if exe and exe[0].rsplit("/", 1)[-1].lower() in WINE_NOISE:
            continue
        if is_tool(proc_env_value(pid, "STEAM_COMPAT_APP_ID", proc)):
            continue  # auxiliar do Proton com o AppID do próprio Proton: fica na árvore, mas não é o jogo
        score = st["utime"] + st["stime"]
        if score >= best_score:
            best, best_score = pid, score
    return best, tree


PROBE_EVERY_S = 15.0


class GameDetector(Collector):
    """Reavalia a cada 5 s e publica session.game_pid / session.game_tree / session.game_name."""
    src = "game"
    interval = 5.0

    def __init__(self, session):
        super().__init__(session)
        self._seen_appids = set()   # AppIDs cujos eventos de configuração efetiva já foram emitidos
        self._captured_pid = None
        self._last_probe = 0.0

    def _capture(self, pid):
        """Lê comando da Steam + ambiente do processo. Falha não derruba o coletor."""
        self._captured_pid = pid
        self.session.run_probe(pid, reset=True)
        self._last_probe = time.monotonic()
        try:
            info = launch.capture(pid)
        except Exception:
            return
        self.session.launch_info = info
        appid = info.get("appid")
        if appid in self._seen_appids:
            return
        self._seen_appids.add(appid)
        if not appid:
            return
        if not info["found"]:
            self.info(f"comando da Steam não encontrado para o AppID {appid}", {"appid": appid})
            return
        rows = info["rows"]
        n_ok = sum(1 for r in rows if r["status"] == "aplicada")
        bad = [r for r in rows if r["status"] != "aplicada"]
        n_falta = sum(1 for r in bad if r["status"] == "nao_chegou")
        n_dif = len(bad) - n_falta
        wr = [w["name"] for w in info["wrappers"] if w["status"] == "confirmado"]
        msg = f"configuração efetiva: {n_ok} aplicadas, {n_falta} não chegaram, {n_dif} diferentes"
        if wr:
            msg += " · wrappers confirmados: " + ", ".join(wr)
        self.info(msg, {"appid": appid, "aplicadas": n_ok, "nao_chegaram": n_falta, "diferentes": n_dif})
        for r in bad:
            what = "não chegou ao jogo" if r["status"] == "nao_chegou" else "chegou com outro valor"
            self.session.emit(self.src, "warn", f"{r['name']} está no comando da Steam mas {what}",
                              {"kind": "launch", "name": r["name"], "status": r["status"]})
        if info.get("no_options"):
            self.info("o jogo não tem opções de inicialização na Steam", {"appid": appid})
        elif info["has_command"] is False:
            self.session.emit(self.src, "warn", "o comando da Steam não tem %command%: as variáveis não valem",
                              {"kind": "launch"})

    def _probe_periodic(self):
        """Repete a sonda a cada 15 s com o jogo vivo (as camadas Vulkan podem carregar depois do primeiro instante)."""
        pid = self.session.game_pid
        if pid and pid == self._captured_pid and time.monotonic() - self._last_probe >= PROBE_EVERY_S:
            self._last_probe = time.monotonic()
            self.session.run_probe(pid)

    def tick(self):
        self._probe_periodic()
        if self.session.game_override is not None:
            pid = self.session.game_override
            self.session.game_pid = pid
            if pid != self._captured_pid:
                self._capture(pid)
            return
        pid, tree = find_game_pids()
        self.session.game_tree = tree
        if pid != self.session.game_pid:
            self.session.game_pid = pid
            if pid:
                self.session.game_name = game_display_name(pid)
                self.info(f"jogo detectado: {self.session.game_name} (pid {pid})", {"pid": pid})
                self._capture(pid)
            else:
                self.session.game_name = None
        if pid and self.session.game_name:
            # tempo de detecção por nome: o resumo mostra o principal, não o último
            self.session.game_seen[self.session.game_name] += self.interval


class GameProcessCollector(Collector):
    src = "game"

    def setup(self):
        self.interval = self.th.game_interval
        self.prev = None

    def _lost(self):
        self.prev = None
        self.session.clear_latest(self.src)  # sem jogo: não repetir valores velhos no CSV

    def tick(self):
        pid = self.session.game_pid
        if not pid:
            if self.prev is not None:
                self._lost()
            return
        now = time.monotonic()
        st = parse_stat(read(f"/proc/{pid}/stat"))
        if not st:
            self._lost()
            return
        status = read(f"/proc/{pid}/status")
        kv = {}
        for line in status.splitlines():
            k, _, v = line.partition(":")
            kv[k] = v.strip()
        io = {}
        for line in read(f"/proc/{pid}/io").splitlines():
            k, _, v = line.partition(":")
            if v.strip().isdigit():
                io[k] = int(v)
        ticks = st["utime"] + st["stime"]
        values = {"threads": st["threads"], "majflt": st["majflt"], "io_read_bytes": io.get("read_bytes", 0),
                  "rss_mb": int(kv.get("VmRSS", "0 kB").split()[0]) // 1024,
                  "nonvol_ctxt": int(kv.get("nonvoluntary_ctxt_switches", "0") or 0)}
        if self.prev and self.prev[2] == pid:
            dt = max(now - self.prev[0], 1e-3)
            values["cpu_pct"] = round(100 * (ticks - self.prev[1]) / CLK_TCK / dt, 1)
        self.prev = (now, ticks, pid)
        self.sample(values)


class ExternalProcessCollector(Collector):
    src = "proc"

    def setup(self):
        self.interval = self.th.proc_interval
        self.prev = {}
        self.prev_t = time.monotonic()
        self.proc_root = "/proc"
        self._steam_game = {}   # pid -> tem STEAM_COMPAT_APP_ID no ambiente (lançador do jogo que a detecção ainda não pegou)

    def _is_steam_game(self, pid):
        if pid not in self._steam_game:
            self._steam_game[pid] = proc_env_has(pid, "STEAM_COMPAT_APP_ID", self.proc_root)
        return self._steam_game[pid]

    def tick(self):
        now = time.monotonic()
        dt = max(now - self.prev_t, 1e-3)
        cur, usage = {}, []
        game = self.session.game_tree or set()
        for pid in list_pids(self.proc_root):
            try:
                with open(f"{self.proc_root}/{pid}/stat") as fh:
                    parsed = fast_ticks(fh.read())
            except OSError:
                continue
            if not parsed:
                continue
            comm, ticks = parsed
            if comm in OWN_HELPERS:
                continue
            cur[pid] = ticks
            prev = self.prev.get(pid)
            if prev is not None and ticks != prev and pid != SELF_PID and pid not in game:
                pct = 100 * (ticks - prev) / CLK_TCK / dt
                # o ambiente só é lido de quem usou CPU de verdade (evita ler o environ de centenas de processos)
                if pct > 1 and self._is_steam_game(pid):
                    continue
                usage.append((pct, pid, comm))
        self._steam_game = {p: v for p, v in self._steam_game.items() if p in cur}
        self.prev, self.prev_t = cur, now
        usage.sort(reverse=True)
        self.sample({"top_name": usage[0][2] if usage else "", "top_pct": round(usage[0][0], 1) if usage else 0,
                     "fossilize_pct": round(sum(p for p, _i, c in usage if c.startswith("fossilize")), 1),
                     "steamweb_pct": round(sum(p for p, _i, c in usage if c == "steamwebhelper"), 1),
                     "steam_pct": round(sum(p for p, _i, c in usage if c == "steam"), 1)})
        thr = self.th.external_cpu_pct
        if usage and usage[0][0] > thr:
            top = ", ".join(f"{c} {p:.0f}%" for p, _i, c in usage[:5] if p > 5)
            self.warn("external", f"processos fora do jogo usando CPU: {top}",
                      {"top": [(c, round(p, 1)) for p, _i, c in usage[:5]]})
        fos = [(p, c) for p, _i, c in usage if c.startswith("fossilize") and p > 1]
        if fos:
            self.warn("fossilize", f"Steam compilando shaders em segundo plano (fossilize_replay {sum(p for p, _ in fos):.0f}% CPU)",
                      {"pct": sum(p for p, _ in fos)}, cooldown=15)
        for p, _i, c in usage:
            if c in ("steam", "steamwebhelper") and p > 20:
                self.warn("steam", f"processo {c} com CPU alta ({p:.0f}%)", cooldown=15)
