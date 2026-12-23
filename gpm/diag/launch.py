"""Configuração efetiva do jogo: comando salvo na Steam x ambiente real do processo. Puro, sem GTK.

Privacidade: o ambiente completo do processo nunca sai da memória. O único caminho é relevant_env().
"""
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

STEAM_ROOTS = ("~/.steam/steam", "~/.local/share/Steam", "~/.var/app/com.valvesoftware.Steam/.local/share/Steam")
KNOWN_WRAPPERS = {"gamemoderun", "mangohud", "gamescope", "prime-run", "pvkrun", "obs-gamecapture"}
ENV_PREFIXES = ("PROTON_", "DXVK_", "VKD3D_", "MANGOHUD", "__GL_", "__GLX_", "__NV_", "NV_",
                "MESA_", "RADV_", "AMD_", "VK_", "DISABLE_VK_", "ENABLE_", "WINE", "SDL_", "GAMESCOPE")
ENV_EXACT = {"vblank_mode", "mesa_glthread", "DRI_PRIME", "LD_PRELOAD", "STEAM_COMPAT_APP_ID"}
SENSITIVE = re.compile(r"TOKEN|SECRET|PASS|AUTH|KEY", re.I)
ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
MAX_VALUE = 1000  # MANGOHUD_CONFIG costuma passar de 300 caracteres


# ------------------------------------------------------------ VDF
def parse_vdf(text):
    """Parser do KeyValues da Steam. Nunca lança: texto malformado devolve o que deu para ler."""
    root = {}
    stack = [root]
    key = None
    i, n = 0, len(text or "")
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif c == '"':
            i += 1
            buf = []
            closed = False
            while i < n:
                ch = text[i]
                if ch == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    buf.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
                    i += 2
                elif ch == '"':
                    closed = True
                    i += 1
                    break
                else:
                    buf.append(ch)
                    i += 1
            if not closed:
                break  # string truncada: descarta
            s = "".join(buf)
            if key is None:
                key = s
            else:
                stack[-1][key] = s
                key = None
        elif c == "{":
            if key is not None:
                d = {}
                stack[-1][key] = d
                stack.append(d)
                key = None
            i += 1
        elif c == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
            i += 1
        else:
            i += 1  # lixo fora de aspas
    return root


def _get_ci(d, name):
    """Busca de chave sem diferenciar maiúsculas (a Steam grava Software ou software)."""
    if not isinstance(d, dict):
        return None
    if name in d:
        return d[name]
    low = name.lower()
    for k, v in d.items():
        if k.lower() == low:
            return v
    return None


def find_launch_options(appid, roots=None):
    """-> {"options": str, "mtime": float} da conta com localconfig.vdf mais novo que tem o AppID, ou None.
    Não devolve número de conta nem caminho."""
    appid = str(appid)
    seen, best = set(), None
    for root in (roots if roots is not None else STEAM_ROOTS):
        r = Path(root).expanduser()
        if not r.is_dir():
            continue
        try:
            real = r.resolve()
        except OSError:
            continue
        if real in seen:
            continue
        seen.add(real)
        for f in sorted(real.glob("userdata/*/config/localconfig.vdf")):
            try:
                mtime = f.stat().st_mtime
                data = parse_vdf(f.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            node = _get_ci(data, "UserLocalConfigStore")
            for k in ("Software", "Valve", "Steam", "apps", appid):
                node = _get_ci(node, k)
            if not isinstance(node, dict):
                continue
            opts = _get_ci(node, "LaunchOptions")
            if best is None or mtime > best["mtime"]:
                best = {"options": opts if isinstance(opts, str) else "", "mtime": mtime}
    return best


_TOOL_RE = re.compile(r"^(Proton|Steam Linux Runtime|Steamworks Common Redistributables)", re.I)
_tool_cache = {}  # appid -> nome da ferramenta ou None (evita reler os arquivos a cada 5 s)


def _library_dirs(roots):
    """Pastas steamapps de cada biblioteca da Steam (raízes + caminhos do libraryfolders.vdf)."""
    dirs, seen = [], set()

    def add(path):
        try:
            real = Path(path).expanduser().resolve()
        except OSError:
            return
        if real not in seen and (real / "steamapps").is_dir():
            seen.add(real)
            dirs.append(real / "steamapps")

    for root in roots:
        add(root)
        r = Path(root).expanduser()
        try:
            data = parse_vdf((r / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        folders = _get_ci(data, "libraryfolders")
        if isinstance(folders, dict):
            for entry in folders.values():
                path = _get_ci(entry, "path")
                if isinstance(path, str) and path:
                    add(path)
    return dirs


def compat_tool_name(appid, roots=None):
    """Nome do app se o AppID for de uma ferramenta de compatibilidade (Proton, runtime), senão None."""
    appid = str(appid or "")
    if not appid.isdigit():
        return None
    if roots is None and appid in _tool_cache:
        return _tool_cache[appid]
    name = None
    for steamapps in _library_dirs(roots if roots is not None else STEAM_ROOTS):
        try:
            data = parse_vdf((steamapps / f"appmanifest_{appid}.acf").read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        n = _get_ci(_get_ci(data, "AppState"), "name")
        if isinstance(n, str) and n:
            name = n
            break
    result = name if name and _TOOL_RE.match(name) else None
    if roots is None:
        _tool_cache[appid] = result
    return result


def parse_launch_options(text):
    """Separa variáveis, wrappers e argumentos de 'VAR=1 wrapper %command% args'."""
    text = text or ""
    parse_error = False
    try:
        tokens = shlex.split(text)
    except ValueError:
        tokens = text.split()
        parse_error = True
    if "%command%" not in tokens:
        out = {"has_command": False, "env": {}, "wrappers": [], "raw": text}
        if parse_error:
            out["parse_error"] = True
        return out
    idx = tokens.index("%command%")
    env, wrappers = {}, []
    for t in tokens[:idx]:
        if ENV_ASSIGN.match(t):
            k, _, v = t.partition("=")
            env[k] = v
        elif os.path.basename(t) in KNOWN_WRAPPERS:
            wrappers.append(os.path.basename(t))
    out = {"has_command": True, "env": env, "wrappers": wrappers, "game_args": tokens[idx + 1:], "raw": text}
    if parse_error:
        out["parse_error"] = True
    return out


# ------------------------------------------------------------ ambiente do processo
def read_process_env(pid, proc="/proc"):
    """Ambiente COMPLETO do processo. Nunca grave nem emita isto: passe por relevant_env()."""
    try:
        data = Path(f"{proc}/{pid}/environ").read_bytes()
    except OSError:
        return {}
    env = {}
    for item in data.split(b"\0"):
        k, sep, v = item.decode(errors="replace").partition("=")
        if sep and k:
            env[k] = v
    return env


def redact_home(text):
    """Troca o caminho do home por ~ (o comando e o ambiente vão para o zip compartilhável)."""
    home = str(Path.home())
    return text.replace(home, "~") if text and home else text


def _clean(value):
    return redact_home(value)[:MAX_VALUE]


def _preload_names(value):
    return ":".join(os.path.basename(p) for p in re.split(r"[:\s]+", value) if p)


def _wanted(name):
    return (name in ENV_EXACT or name.startswith(ENV_PREFIXES)) and not SENSITIVE.search(name)


def relevant_env(env):
    """Filtro de privacidade: único caminho para o ambiente sair da memória."""
    out = {}
    for k, v in env.items():
        if not _wanted(k):
            continue
        if k == "LD_PRELOAD":
            v = _preload_names(v)
        out[k] = _clean(v)
    return out


def mangohud_fps_limit(env):
    """fps_limit do MANGOHUD_CONFIG (primeiro número antes de um '+'), ou None."""
    for part in ((env or {}).get("MANGOHUD_CONFIG") or "").split(","):
        part = part.strip()
        if part.lower().startswith("fps_limit="):
            try:
                return float(part.split("=", 1)[1].split("+")[0])
            except ValueError:
                return None
    return None


def compare(cmd_env, proc_env, full_env=None):
    """Uma linha por variável do comando. proc_env já vem filtrado; full_env só é consultado para
    nomes que o filtro descartaria e nunca é guardado."""
    rows = []
    for name, raw in cmd_env.items():
        cmd = _preload_names(raw) if name == "LD_PRELOAD" else raw
        cmd = _clean(cmd)
        if name in proc_env:
            proc = proc_env[name]
        elif not _wanted(name) and full_env and name in full_env:
            proc = _clean(_preload_names(full_env[name]) if name == "LD_PRELOAD" else full_env[name])
        else:
            proc = None
        row = {"name": name, "cmd": cmd, "proc": proc}
        if proc is None:
            row["status"] = "nao_chegou"
        elif proc == cmd:
            row["status"] = "aplicada"
        elif cmd and cmd in proc:
            row["status"] = "aplicada"
            row["note"] = "o Proton/runtime acrescentou valores"
        else:
            row["status"] = "diferente"
        if proc is not None and SENSITIVE.search(name):
            row["proc"] = "(oculto)"  # nome sensível: compara, mas não guarda o valor do processo
        rows.append(row)
    return rows


def external_vars(cmd_env, proc_env):
    """Variáveis relevantes do processo que não vieram do comando (sem WINE* e STEAM_COMPAT_APP_ID)."""
    return {k: v for k, v in proc_env.items()
            if k not in cmd_env and not k.startswith("WINE") and k != "STEAM_COMPAT_APP_ID"}


def _has_ancestor(pid, prefix, proc="/proc"):
    from ..sysinfo import read
    from .collectors.processes import parse_stat
    cur = pid
    for _ in range(64):
        st = parse_stat(read(f"{proc}/{cur}/stat"))
        if not st:
            return False
        cur = st["ppid"]
        if cur <= 1:
            return False
        anc = parse_stat(read(f"{proc}/{cur}/stat"))
        if anc and anc["comm"].startswith(prefix):
            return True
    return False


def check_wrappers(wrappers, proc_env, pid, proc="/proc", gamemode_status=None):
    """Procura evidência de cada wrapper no processo. status: confirmado | sem_evidencia | nao_verificavel."""
    preload = proc_env.get("LD_PRELOAD", "")
    rows = []
    for w in wrappers:
        evidence = ""
        if w == "gamemoderun":
            if "libgamemodeauto" in preload:
                evidence = "libgamemodeauto no LD_PRELOAD"
            elif gamemode_status and "is active" in gamemode_status:
                evidence = "gamemoded -s: is active"
        elif w == "mangohud":
            if proc_env.get("MANGOHUD") == "1":
                evidence = "MANGOHUD=1 no ambiente"
            elif "libMangoHud" in preload:
                evidence = "libMangoHud no LD_PRELOAD"
        elif w == "gamescope":
            if _has_ancestor(pid, "gamescope", proc):
                evidence = "processo gamescope entre os ancestrais"
        elif w in ("prime-run", "pvkrun"):
            if proc_env.get("__NV_PRIME_RENDER_OFFLOAD") == "1":
                evidence = "__NV_PRIME_RENDER_OFFLOAD=1 no ambiente"
            elif "DRI_PRIME" in proc_env:
                evidence = "DRI_PRIME no ambiente"
        else:
            rows.append({"name": w, "status": "nao_verificavel", "evidence": ""})
            continue
        rows.append({"name": w, "status": "confirmado" if evidence else "sem_evidencia", "evidence": evidence})
    return rows


def _gamemode_status():
    if not shutil.which("gamemoded"):
        return None
    try:
        r = subprocess.run(["gamemoded", "-s"], capture_output=True, text=True, timeout=3)
        return (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return None


def capture(pid, proc="/proc"):
    """Junta tudo: comando da Steam, ambiente relevante do processo, comparação e wrappers."""
    full = read_process_env(pid, proc)
    env = relevant_env(full)
    appid = full.get("STEAM_COMPAT_APP_ID") or None
    info = {"appid": appid, "found": False, "options": None, "options_mtime": None, "has_command": None,
            "parse_error": False, "rows": [], "wrappers": [], "external": {}, "env": env}
    if not appid:
        return info
    found = find_launch_options(appid)
    if not found:
        return info
    if found["options"].strip() == "":
        info.update(found=True, options="", options_mtime=found["mtime"], has_command=None, no_options=True,
                    rows=[], wrappers=[], external=external_vars({}, env))
        return info
    parsed = parse_launch_options(found["options"])
    info.update(found=True, options=redact_home(found["options"]), options_mtime=found["mtime"],
                has_command=parsed["has_command"], parse_error=bool(parsed.get("parse_error")))
    if parsed["has_command"]:
        status = _gamemode_status() if "gamemoderun" in parsed["wrappers"] else None
        info["rows"] = compare(parsed["env"], env, full)
        info["wrappers"] = check_wrappers(parsed["wrappers"], env, pid, proc, status)
        info["external"] = external_vars(parsed["env"], env)
    else:
        info["external"] = external_vars({}, env)
    return info


# ------------------------------------------------------------ sonda do processo
def _probe_libs(pid, proc):
    """Procura as camadas Vulkan nos maps (em streaming; só o nome do arquivo). None nas duas se não der para ler."""
    found = {"mangohud": False, "steam_overlay": False}
    try:
        with open(f"{proc}/{pid}/maps", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.split(None, 5)
                if len(parts) < 6:
                    continue
                name = os.path.basename(parts[5].strip())
                if "libMangoHud" in name:
                    found["mangohud"] = True
                if "steamoverlayvulkanlayer" in name:
                    found["steam_overlay"] = True
                if all(found.values()):
                    break
    except OSError:
        return {"mangohud": None, "steam_overlay": None}
    return found


def _probe_ntsync(pid, proc):
    fd_dir = f"{proc}/{pid}/fd"
    try:
        names = os.listdir(fd_dir)
    except OSError:
        return None
    for n in names:
        try:
            if os.readlink(f"{fd_dir}/{n}") == "/dev/ntsync":
                return True
        except OSError:
            continue   # fd que fechou no meio da leitura
    return False


def _probe_steam_silent(proc):
    """True se o primeiro processo steam tem -silent no cmdline; None se não há processo Steam."""
    try:
        pids = sorted((d for d in os.listdir(proc) if d.isdigit()), key=int)
    except OSError:
        return None
    for d in pids:
        try:
            comm = Path(f"{proc}/{d}/comm").read_text(encoding="utf-8", errors="replace").strip()
            if comm != "steam":
                continue
            args = Path(f"{proc}/{d}/cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if any(os.path.basename(a) == "steam" for a in args):
            return "-silent" in args
    return None


def probe_process(pid, proc="/proc"):
    """Efeitos observáveis no processo do jogo: camadas Vulkan carregadas, /dev/ntsync aberto e Steam com -silent."""
    return {"libs": _probe_libs(pid, proc), "ntsync_fd": _probe_ntsync(pid, proc),
            "steam_silent": _probe_steam_silent(proc)}


def merge_probes(a, b):
    """Combina duas sondas com OR: True vence False, que vence None."""
    if not a:
        return b
    if not b:
        return a

    def orv(x, y):
        if x is True or y is True:
            return True
        return False if (x is False or y is False) else None
    return {"libs": {k: orv((a.get("libs") or {}).get(k), (b.get("libs") or {}).get(k))
                     for k in ("mangohud", "steam_overlay")},
            "ntsync_fd": orv(a.get("ntsync_fd"), b.get("ntsync_fd")),
            "steam_silent": orv(a.get("steam_silent"), b.get("steam_silent"))}
