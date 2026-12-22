"""Execução do helper root via pkexec (compartilhado por amd.py e nvidia.py). Sem Gtk."""
import os
import subprocess

HELPER = "/usr/local/libexec/gpm-amd-helper"


def helper_available() -> bool:
    return os.access(HELPER, os.X_OK)


def run_helper(args, timeout=120):
    """Executa o helper via pkexec. Retorna (ok, mensagem). Bloqueante: chamar em thread."""
    if not helper_available():
        return False, "Helper não instalado. Rode o install.sh."
    try:
        res = subprocess.run(["pkexec", HELPER, *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, "pkexec não encontrado (instale o pacote 'pkexec')."
    except subprocess.TimeoutExpired:
        return False, "Tempo esgotado esperando o pkexec."
    if res.returncode == 0:
        return True, ""
    if res.returncode in (126, 127):
        return False, "Autenticação cancelada ou negada."
    return False, (res.stderr.strip() or f"Helper retornou código {res.returncode}.")
