"""Coletor do journal (kernel + warnings), em streaming via journalctl."""
import json
import re
import shutil
import subprocess

from .base import Collector

KEYWORDS = re.compile(r"amdgpu|\bring\b|timeout|\breset\b|page fault|\bAER\b|split lock|\boom\b|out of memory",
                      re.I)


# processos que só geram ruído no journal (ex.: perfil PPPoE do NetworkManager tentando conectar)
NOISE_IDENTS = {"pppd"}


def message_of(entry):
    msg = entry.get("MESSAGE", "")
    if isinstance(msg, list):
        try:
            msg = bytes(msg).decode(errors="replace")
        except (TypeError, ValueError):
            msg = str(msg)
    return str(msg)


def classify(entry, kernel_stream):
    """Retorna a mensagem a registrar ou None. Pura (testável)."""
    msg = message_of(entry)
    ident = entry.get("SYSLOG_IDENTIFIER", "") or entry.get("_COMM", "")
    if kernel_stream:
        return msg if KEYWORDS.search(msg) else None
    if ident == "kernel":
        return None  # já coberto pelo stream -k
    if ident in NOISE_IDENTS:
        return None
    if ident == "gnome-shell" or KEYWORDS.search(msg):
        return f"{ident}: {msg}"
    return None


class JournalCollector(Collector):
    """Dois processos journalctl, cada um lido por uma thread auxiliar."""
    src = "kernel"

    def run(self):
        import threading
        if not shutil.which("journalctl"):
            self.session.emit(self.src, "warn", "journalctl não encontrado: coletor de kernel desativado")
            return
        streams = [(["journalctl", "-k", "-f", "-n", "0", "-o", "json"], True),
                   (["journalctl", "-f", "-n", "0", "-p", "warning", "-o", "json"], False)]
        procs, threads = [], []
        for cmd, kernel in streams:
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
            except OSError as exc:
                self.session.emit(self.src, "warn", f"journalctl falhou: {exc}")
                continue
            procs.append(p)
            t = threading.Thread(target=self._read, args=(p, kernel), daemon=True)
            t.start()
            threads.append(t)
        self.session.stop_event.wait()
        for p in procs:
            p.terminate()

    def _read(self, proc, kernel):
        for line in proc.stdout:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            msg = classify(entry, kernel)
            if msg:
                self.session.emit(self.src, "warn", msg[:400], {"priority": entry.get("PRIORITY")})
            if self.session.stop_event.is_set():
                break
