# Game Profile Manager v2.1: relatório de implementação

Plano de origem: [PLANO-v2.1-nvidia.md](PLANO-v2.1-nvidia.md). **Em andamento**: este arquivo é atualizado a cada
fase e fechado ao fim da fase 6. Fases concluídas até aqui: 0 a 3 (uma por commit, ver `git log`).

## 1. O que foi feito

| Fase | Entrega | Arquivos principais |
|---|---|---|
| 0 | Script de coleta de fixtures (só leitura, sem root, com limpeza de hostname/serial/UUID); fixtures reais do notebook (RTX 4050, on-demand e nvidia, Wayland e X11, ocioso e jogo) e coleta extra | `scripts/collect-nvidia.sh`, `tests/fixtures/nvidia/` |
| 1 | `gpm/gpu/nvidia.py` (leitura via `nvidia-smi`, throttle, modeset, runtime PM, clocks suportados, escrita via helper); detecção de driver e barramento; `run_helper` compartilhado | `gpm/gpu/nvidia.py`, `gpm/gpu/helper.py`, `gpm/hardware.py` |
| 2 | Coletor de GPU NVIDIA (um processo `nvidia-smi -lms`), escolha do coletor por fabricante, correlação (GPU quente/limitada, também para AMD), snapshot e avisos | `gpm/diag/collectors/gpu_nvidia.py`, `session.py`, `correlate.py`, `snapshot.py` |
| 3 | Helper root renomeado para `gpm-helper`, com `nvidia-lock-clocks`, `nvidia-reset-clocks` e `nvidia-power-limit`; `install.sh` remove o nome antigo | `helpers/gpm-helper`, `install.sh`, `gpm/tools/deps.py` |

## 2. O que ficou de fora e por quê

- **Aviso de sessão Wayland com driver NVIDIA < 555 (sem explicit sync):** não incluído. O plano exigia confirmar a
  versão mínima do driver e a do Mutter na documentação antes de escrever o texto, e a versão do Mutter não foi
  confirmada. Nesta máquina (GNOME 46, driver 580) o aviso nem dispararia. Decisão do revisor: fica fora da v2.1.

(As demais exclusões das fases 4 a 6 entram aqui quando forem feitas.)
