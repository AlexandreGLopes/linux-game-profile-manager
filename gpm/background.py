"""Programas em segundo plano que roubam CPU durante o jogo (gnome-software e Steam). Sem Gtk.

Tudo é configuração do usuário (sem root). Todas as funções aceitam `home`, `run` e `sys_root` para teste.
O estado do app entra e sai por `state_dict` (as funções mutam o dict e quem salva é a aba).
"""
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from .diag.launch import STEAM_ROOTS

GS_AUTOSTART_SYS = "etc/xdg/autostart/org.gnome.Software.desktop"
GS_AUTOSTART_USER = ".config/autostart/org.gnome.Software.desktop"
STEAM_DESKTOP_USER = ".local/share/applications/steam.desktop"
STEAM_DESKTOP_SYS = "usr/share/applications/steam.desktop"
STEAM_AUTOSTART_USER = ".config/autostart/steam.desktop"
GAMEMODE_INI = ".config/gamemode.ini"
MARK_KEY = "X-GPM-Managed"
MARK_LINE = f"{MARK_KEY}=true"
GM_BEGIN = "; >>> game-profile-manager"
GM_END = "; <<< game-profile-manager"
GM_START_CMD = "pkill -TERM -x gnome-software || true"
GM_BLOCK = f"{GM_BEGIN}\n[custom]\nstart={GM_START_CMD}\n{GM_END}\n"
MAIN_GROUP = "[Desktop Entry]"
GS_SCHEMA, GS_KEY = "org.gnome.software", "download-updates"
HTMLCACHE_DIRS = ("Default/Cache", "Default/Code Cache", "Default/GPUCache", "Default/DawnGraphiteCache",
                  "Default/DawnWebGPUCache", "GrShaderCache", "GraphiteDawnCache", "ShaderCache")
SEARCH_SCHEMA, SEARCH_KEY, GS_DESKTOP_ID = "org.gnome.desktop.search-providers", "disabled", "org.gnome.Software.desktop"
GS_MINIMAL = f"[Desktop Entry]\nType=Application\nName=GNOME Software\nHidden=true\n{MARK_LINE}\n"


def _home(home):
    return Path(home) if home is not None else Path.home()


def _sys(sys_root):
    return Path(sys_root)


def _run(run, cmd, timeout=5):
    """Executa o comando; devolve o CompletedProcess ou None se não pôde rodar."""
    try:
        return run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def _read(path):
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def _write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".gpm-tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


# ---------------------------------------------------------------- .desktop (só o grupo [Desktop Entry])
def _main_range(lines):
    """(início, fim) das linhas do grupo [Desktop Entry] (fim exclusivo), ou None."""
    start = None
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("["):
            if start is not None:
                return start, i
            if s == MAIN_GROUP:
                start = i + 1
    return (start, len(lines)) if start is not None else None


def _exec_line(text):
    """Índice (na lista de linhas com fim de linha) do Exec= do grupo principal, ou None."""
    lines = text.splitlines(keepends=True)
    rng = _main_range(lines)
    if rng is None:
        return None
    for i in range(*rng):
        if lines[i].startswith("Exec="):
            return i
    return None


def _split_eol(line):
    body = line.rstrip("\r\n")
    return body, line[len(body):]


def _first_token_end(value):
    if value[:1] in ("'", '"'):
        quote, i = value[0], 1
        while i < len(value):
            if value[i] == "\\":
                i += 2
                continue
            if value[i] == quote:
                return i + 1
            i += 1
        return len(value)
    m = re.search(r"\s", value)
    return m.start() if m else len(value)


def _tokens(value):
    try:
        return shlex.split(value)
    except ValueError:
        return value.split()


def has_silent(text):
    i = _exec_line(text)
    if i is None:
        return False
    body, _ = _split_eol(text.splitlines(keepends=True)[i])
    return "-silent" in _tokens(body[5:])[1:]


def add_silent(text):
    lines = text.splitlines(keepends=True)
    i = _exec_line(text)
    if i is None or has_silent(text):
        return text
    body, eol = _split_eol(lines[i])
    value = body[5:]
    cut = _first_token_end(value)
    lines[i] = "Exec=" + value[:cut] + " -silent" + value[cut:] + eol
    return "".join(lines)


def remove_silent(text):
    lines = text.splitlines(keepends=True)
    i = _exec_line(text)
    if i is None:
        return text
    body, eol = _split_eol(lines[i])
    new = re.sub(r"\s+-silent(?=\s|$)", "", body)
    lines[i] = new + eol
    return "".join(lines)


def has_mark(text):
    lines = text.splitlines()
    rng = _main_range(text.splitlines(keepends=True))
    return rng is not None and any(lines[i].strip() == MARK_LINE for i in range(*rng))


def _set_key(text, key, value):
    """Define key=value no grupo principal (troca as linhas existentes da chave ou acrescenta no fim do grupo)."""
    lines = text.splitlines(keepends=True)
    rng = _main_range(lines)
    if rng is None:
        return text
    start, end = rng
    kept = [ln for j, ln in enumerate(lines)
            if not (start <= j < end and ln.split("=", 1)[0].strip() == key and "=" in ln)]
    removed = len(lines) - len(kept)
    end -= removed
    last = end
    while last > start and not kept[last - 1].strip():
        last -= 1
    prev = kept[last - 1] if last > start else None
    if prev is not None and not prev.endswith("\n"):
        kept[last - 1] = prev + "\n"
    elif prev is None and last > 0 and not kept[last - 1].endswith("\n"):
        kept[last - 1] += "\n"
    kept.insert(last, f"{key}={value}\n")
    return "".join(kept)


def _main_value(text, key):
    lines = text.splitlines()
    rng = _main_range(text.splitlines(keepends=True))
    if rng is None:
        return None
    for i in range(*rng):
        if lines[i].startswith(key + "="):
            return lines[i].split("=", 1)[1].strip()
    return None


# ---------------------------------------------------------------- A1. gnome-software
def gs_installed(run=subprocess.run, sys_root="/"):
    return bool(shutil.which("gnome-software")) or (_sys(sys_root) / GS_AUTOSTART_SYS).exists()


def gs_running(run=subprocess.run):
    res = _run(run, ["pgrep", "-x", "gnome-software"])
    return bool(res and res.returncode == 0)


def gs_quit(run=subprocess.run, sleep=time.sleep):
    """Encerra o gnome-software com SIGTERM (o --quit não encerra a instância gapplication-service)."""
    if not gs_running(run):
        return True, "gnome-software não estava rodando."
    res = _run(run, ["pkill", "-TERM", "-x", "gnome-software"], timeout=5)
    if res is None:
        return False, "não consegui fechar o gnome-software."
    for _ in range(6):   # até 3 s, checando a cada 0,5 s
        sleep(0.5)
        if not gs_running(run):
            return True, "gnome-software fechado."
    return False, "gnome-software não fechou"


def gs_started_at(run=subprocess.run, proc="/proc"):
    """Início (epoch) do processo do gnome-software, ou None. starttime de /proc/<pid>/stat + btime de /proc/stat."""
    res = _run(run, ["pgrep", "-o", "-x", "gnome-software"])
    pid = ((res.stdout or "").split() or [""])[0] if res and res.returncode == 0 else ""
    if not pid.isdigit():
        return None
    return proc_started_at(pid, proc)


def proc_started_at(pid, proc="/proc", clk_tck=None):
    stat, top = _read(f"{proc}/{pid}/stat"), _read(f"{proc}/stat")
    if not stat or not top:
        return None
    try:
        # depois do ')' do nome, o campo 22 (starttime) é o de índice 19
        start_ticks = int(stat.rsplit(")", 1)[1].split()[19])
        btime = next(int(ln.split()[1]) for ln in top.splitlines() if ln.startswith("btime "))
        tck = clk_tck or os.sysconf("SC_CLK_TCK")
    except (IndexError, ValueError, StopIteration, OSError):
        return None
    return btime + start_ticks / tck


def gs_autostart_mtime(home=None):
    try:
        return (_home(home) / GS_AUTOSTART_USER).stat().st_mtime
    except OSError:
        return None


def gs_download_updates(run=subprocess.run):
    """True/False, ou None se a schema ou a chave não existe."""
    res = _run(run, ["gsettings", "get", GS_SCHEMA, GS_KEY])
    if res is None or res.returncode != 0:
        return None
    out = (res.stdout or "").strip()
    return {"true": True, "false": False}.get(out)


def gs_set_download_updates(value, run=subprocess.run):
    res = _run(run, ["gsettings", "set", GS_SCHEMA, GS_KEY, "true" if value else "false"])
    if res is None or res.returncode != 0:
        return False, ((res.stderr or "").strip() if res else "") or "gsettings falhou."
    return True, f"download-updates = {'true' if value else 'false'}."


def remember_gs_original(state_dict, value):
    bg = state_dict.setdefault("background", {})
    if "gs_download_updates_original" not in bg and isinstance(value, bool):
        bg["gs_download_updates_original"] = value
    return state_dict


def gs_original(state_dict):
    val = (state_dict.get("background") or {}).get("gs_download_updates_original")
    return val if isinstance(val, bool) else None


def forget_gs_original(state_dict):
    (state_dict.get("background") or {}).pop("gs_download_updates_original", None)
    return state_dict


def _search_list(run):
    """Lista de provedores de busca desativados (formato GVariant '@as []' ou \"['a', 'b']\"), ou None sem schema."""
    res = _run(run, ["gsettings", "get", SEARCH_SCHEMA, SEARCH_KEY])
    if res is None or res.returncode != 0:
        return None
    return re.findall(r"'((?:[^'\\]|\\.)*)'", res.stdout or "")


def _search_format(items):
    return "@as []" if not items else "[" + ", ".join("'" + i.replace("\\", "\\\\").replace("'", "\\'") + "'" for i in items) + "]"


def gs_search_disabled(run=subprocess.run):
    """True se o gnome-software está fora da busca do sistema; None se a schema não existe."""
    items = _search_list(run)
    return None if items is None else GS_DESKTOP_ID in items


def gs_search_set(disable, run=subprocess.run):
    """Acrescenta (disable=True) ou remove o gnome-software da lista de provedores desativados, sem mexer nos outros."""
    items = _search_list(run)
    if items is None:
        return False, "schema de busca do sistema indisponível."
    if disable:
        if GS_DESKTOP_ID not in items:
            items.append(GS_DESKTOP_ID)
    else:
        items = [i for i in items if i != GS_DESKTOP_ID]
    res = _run(run, ["gsettings", "set", SEARCH_SCHEMA, SEARCH_KEY, _search_format(items)])
    if res is None or res.returncode != 0:
        return False, ((res.stderr or "").strip() if res else "") or "gsettings falhou."
    return True, "gnome-software fora da busca do sistema." if disable else "gnome-software volta à busca do sistema."


def gs_autostart_hidden(home=None):
    text = _read(_home(home) / GS_AUTOSTART_USER)
    return bool(text and has_mark(text) and _main_value(text, "Hidden") == "true")


def gs_autostart_disable_apply(home=None, sys_root="/"):
    user = _home(home) / GS_AUTOSTART_USER
    if user.exists():
        text = _read(user)
        if text is None or not has_mark(text):
            return False, "já existe um autostart do gnome-software criado fora do app"
    sys_text = _read(_sys(sys_root) / GS_AUTOSTART_SYS)
    text = _set_key(sys_text, "Hidden", "true") if sys_text and _main_range(sys_text.splitlines(keepends=True)) \
        else GS_MINIMAL
    text = _set_key(text, MARK_KEY, "true")
    try:
        _write_atomic(user, text)
    except OSError as exc:
        return False, f"não consegui criar o autostart: {exc}"
    return True, "gnome-software não inicia mais com a sessão."


def gs_autostart_disable_restore(home=None):
    user = _home(home) / GS_AUTOSTART_USER
    if not user.exists():
        return True, "autostart do gnome-software já estava no padrão."
    text = _read(user)
    if text is None or not has_mark(text):
        return True, "autostart do gnome-software não é do app: mantido."
    try:
        user.unlink()
    except OSError as exc:
        return False, f"não consegui apagar o autostart: {exc}"
    return True, "gnome-software volta a iniciar com a sessão."


# ---------------------------------------------------------------- A2. Steam -silent
def steam_silent_apply(home=None, sys_root="/"):
    h = _home(home)
    user, sysf, auto = h / STEAM_DESKTOP_USER, _sys(sys_root) / STEAM_DESKTOP_SYS, h / STEAM_AUTOSTART_USER
    try:
        if user.exists():
            text = _read(user)
            if text is None:
                return False, "não consegui ler o atalho da Steam"
            _write_atomic(user, add_silent(text))
        elif sysf.exists():
            text = _read(sysf)
            if text is None:
                return False, "não consegui ler o atalho da Steam"
            _write_atomic(user, _set_key(add_silent(text), MARK_KEY, "true"))
        else:
            return False, "atalho da Steam não encontrado"
        if auto.exists():
            text = _read(auto)
            if text is not None:
                _write_atomic(auto, add_silent(text))
    except OSError as exc:
        return False, f"não consegui alterar o atalho da Steam: {exc}"
    return True, "Steam abrirá na bandeja (-silent)."


def steam_silent_restore(home=None):
    h = _home(home)
    user, auto = h / STEAM_DESKTOP_USER, h / STEAM_AUTOSTART_USER
    try:
        if user.exists():
            text = _read(user)
            if text is not None and has_mark(text):
                user.unlink()
            elif text is not None:
                _write_atomic(user, remove_silent(text))
        if auto.exists():
            text = _read(auto)
            if text is not None:
                _write_atomic(auto, remove_silent(text))
    except OSError as exc:
        return False, f"não consegui restaurar o atalho da Steam: {exc}"
    return True, "Steam volta a abrir a janela normal."


def steam_silent_status(home=None):
    h = _home(home)
    text = _read(h / STEAM_DESKTOP_USER)
    auto = _read(h / STEAM_AUTOSTART_USER)
    return {"desktop": bool(text and has_silent(text)), "autostart": None if auto is None else has_silent(auto)}


# ---------------------------------------------------------------- A3. gamemode fecha o gnome-software
def gm_block_present(home=None):
    text = _read(_home(home) / GAMEMODE_INI)
    return bool(text and GM_BEGIN in text and GM_END in text)


def _gm_range(lines):
    b = next((i for i, ln in enumerate(lines) if ln.strip() == GM_BEGIN), None)
    e = next((i for i, ln in enumerate(lines) if b is not None and i > b and ln.strip() == GM_END), None)
    return (b, e) if b is not None and e is not None else None


def gm_block_outdated(home=None):
    """True se o bloco do app está no gamemode.ini e o start= dele não é o comando atual."""
    text = _read(_home(home) / GAMEMODE_INI)
    rng = _gm_range(text.splitlines(keepends=True)) if text else None
    if rng is None:
        return False
    lines = text.splitlines()[rng[0] + 1:rng[1]]
    starts = [ln.split("=", 1)[1].strip() for ln in lines if ln.strip().startswith("start=")]
    return starts != [GM_START_CMD]


def gm_upgrade(home, state_dict):
    """Troca só o conteúdo entre os marcadores pelo bloco atual, preservando o resto do arquivo."""
    path = _home(home) / GAMEMODE_INI
    text = _read(path)
    rng = _gm_range(text.splitlines(keepends=True)) if text else None
    if rng is None:
        return False, "bloco do gamemode não está presente."
    lines = text.splitlines(keepends=True)
    b, e = rng
    tail = lines[e].endswith("\n") if e < len(lines) else True
    new = lines[:b] + GM_BLOCK.splitlines(keepends=True) + lines[e + 1:]
    out = "".join(new)
    if not tail and out.endswith("\n"):
        out = out[:-1]
    try:
        _write_atomic(path, out)
    except OSError as exc:
        return False, f"não consegui atualizar o gamemode.ini: {exc}"
    return True, "bloco do gamemode atualizado."


def gm_apply(home, state_dict):
    """Acrescenta o bloco marcado. Muta state_dict (gm_created_file); quem salva é a aba."""
    path = _home(home) / GAMEMODE_INI
    try:
        if not path.exists():
            _write_atomic(path, GM_BLOCK)
            state_dict.setdefault("background", {})["gm_created_file"] = True
            return True, "gamemode fechará o gnome-software ao abrir um jogo."
        text = _read(path)
        if text is None:
            return False, "não consegui ler o gamemode.ini"
        if GM_BEGIN in text and GM_END in text:
            return True, "bloco do gamemode já estava presente."
        if text and not text.endswith("\n"):
            text += "\n"
        _write_atomic(path, text + ("\n" if text.strip() else "") + GM_BLOCK)
    except OSError as exc:
        return False, f"não consegui alterar o gamemode.ini: {exc}"
    return True, "gamemode fechará o gnome-software ao abrir um jogo."


def gm_restore(home, state_dict):
    path = _home(home) / GAMEMODE_INI
    bg = state_dict.setdefault("background", {})
    created = bg.pop("gm_created_file", False)
    text = _read(path)
    if text is None:
        return True, "gamemode.ini já estava no padrão."
    lines = text.splitlines(keepends=True)
    b = next((i for i, ln in enumerate(lines) if ln.strip() == GM_BEGIN), None)
    e = next((i for i, ln in enumerate(lines) if b is not None and i > b and ln.strip() == GM_END), None)
    if b is None or e is None:
        return True, "bloco do gamemode não estava presente."
    if b > 0 and not lines[b - 1].strip():
        b -= 1
    new = "".join(lines[:b] + lines[e + 1:])
    try:
        if created and not new.strip():
            path.unlink()
        else:
            _write_atomic(path, new)
    except OSError as exc:
        return False, f"não consegui restaurar o gamemode.ini: {exc}"
    return True, "bloco do gamemode removido."


# ---------------------------------------------------------------- A3b. cache do navegador da Steam
def steam_root(home=None):
    """Primeiro root da Steam que existe e tem config/, ou None."""
    h = str(_home(home))
    for root in STEAM_ROOTS:
        p = Path(root.replace("~", h, 1)) if root.startswith("~") else Path(root)
        if (p / "config").is_dir():
            return p
    return None


def steam_running(run=subprocess.run):
    for name in ("steam", "steamwebhelper"):
        res = _run(run, ["pgrep", "-x", name])
        if res and res.returncode == 0:
            return True
    return False


def _dir_size(path):
    total = 0
    for dirpath, _dirs, files in os.walk(path, followlinks=False):
        for f in files:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return total


def htmlcache_size(home=None):
    """Bytes ocupados pelas pastas de cache apagáveis (HTMLCACHE_DIRS), ou 0."""
    root = steam_root(home)
    if root is None:
        return 0
    total = 0
    for rel in HTMLCACHE_DIRS:
        d = root / "config" / "htmlcache" / rel
        if d.is_symlink() or not d.is_dir():
            continue
        total += _dir_size(d)
    return total


def htmlcache_clear(home=None, run=subprocess.run):
    """Apaga só as pastas de cache de HTMLCACHE_DIRS (nunca cookies, Local Storage etc.). Devolve (ok, msg)."""
    if steam_running(run):
        return False, "Feche a Steam antes (menu da bandeja → Sair)."
    root = steam_root(home)
    if root is None:
        return False, "pasta da Steam não encontrada"
    base = root / "config" / "htmlcache"
    real_base = os.path.realpath(base)
    freed, errors = 0, []
    for rel in HTMLCACHE_DIRS:
        d = base / rel
        if d.is_symlink():
            try:
                os.unlink(d)
            except OSError as exc:
                errors.append(f"{rel}: {exc}")
            continue
        if not d.is_dir():
            continue
        real = os.path.realpath(d)
        if real != real_base and not real.startswith(real_base + os.sep):
            continue
        size = _dir_size(d)
        try:
            shutil.rmtree(d)
            freed += size
        except OSError as exc:
            errors.append(f"{rel}: {exc}")
    if errors:
        return False, "não consegui apagar: " + "; ".join(errors)
    return True, f"Cache do navegador da Steam limpo ({freed // (1024 * 1024)} MB liberados)."


# ---------------------------------------------------------------- A4. estado
def background_status(home=None, run=subprocess.run, sys_root="/"):
    return {"gs": {"installed": gs_installed(run, sys_root), "running": gs_running(run),
                   "download_updates": gs_download_updates(run), "autostart_hidden": gs_autostart_hidden(home),
                   "started_at": gs_started_at(run), "autostart_mtime": gs_autostart_mtime(home),
                   "search_disabled": gs_search_disabled(run)},
            "steam_silent": steam_silent_status(home),
            "gm_quit_gs": gm_block_present(home)}


# ---------------------------------------------------------------- A5. reverter tudo
def background_restore_all(home, run, state_dict):
    """Desfaz tudo do segundo plano que estiver ativo; continua mesmo se um item falhar. Devolve (ok, mensagens)."""
    msgs, ok = [], True

    def step(result):
        nonlocal ok
        ok = ok and result[0]
        msgs.append(result[1])
    orig = gs_original(state_dict)
    gs_failed = False
    if orig is not None and gs_download_updates(run) is not None:
        res = gs_set_download_updates(orig, run)
        gs_failed = not res[0]
        step(res)
    if (state_dict.get("background") or {}).get("gs_search_added") and gs_search_disabled(run):
        step(gs_search_set(False, run))   # só remove o item se foi o app que acrescentou
    step(gs_autostart_disable_restore(home))
    step(steam_silent_restore(home))
    step(gm_restore(home, state_dict))
    state_dict.pop("background", None)
    if gs_failed:   # mantém o original para uma nova tentativa
        remember_gs_original(state_dict, orig)
    return ok, msgs
