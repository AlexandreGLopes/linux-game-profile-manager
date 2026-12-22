# Game Profile Manager v2.1: relatório de implementação

Plano de origem: [PLANO-v2.1-nvidia.md](PLANO-v2.1-nvidia.md). **Em andamento**: este arquivo é atualizado a cada
fase e fechado ao fim da fase 6. Fases concluídas até aqui: 0 a 5 (uma por commit, ver `git log`).

## 1. O que foi feito

| Fase | Entrega | Arquivos principais |
|---|---|---|
| 0 | Script de coleta de fixtures (só leitura, sem root, com limpeza de hostname/serial/UUID); fixtures reais do notebook (RTX 4050, on-demand e nvidia, Wayland e X11, ocioso e jogo) e coleta extra | `scripts/collect-nvidia.sh`, `tests/fixtures/nvidia/` |
| 1 | `gpm/gpu/nvidia.py` (leitura via `nvidia-smi`, throttle, modeset, runtime PM, clocks suportados, escrita via helper); detecção de driver e barramento; `run_helper` compartilhado | `gpm/gpu/nvidia.py`, `gpm/gpu/helper.py`, `gpm/hardware.py` |
| 2 | Coletor de GPU NVIDIA (um processo `nvidia-smi -lms`), escolha do coletor por fabricante, correlação (GPU quente/limitada, também para AMD), snapshot e avisos | `gpm/diag/collectors/gpu_nvidia.py`, `session.py`, `correlate.py`, `snapshot.py` |
| 3 | Helper root renomeado para `gpm-helper`, com `nvidia-lock-clocks`, `nvidia-reset-clocks` e `nvidia-power-limit`; `install.sh` remove o nome antigo | `helpers/gpm-helper`, `install.sh`, `gpm/tools/deps.py` |
| 4 | `NvidiaPanel` na aba Máquina (estado ao vivo, modo jogo, restaurar, limite de potência, subseção X11/nvidia-settings); todo o código NVIDIA saiu de `machine_tab.py` (779 para 288 linhas); combos do AMD e do NVIDIA passam a mostrar o valor atual da placa | `gpm/tabs/nvidia_panel.py`, `gpm/tabs/machine_tab.py`, `gpm/tabs/amd_panel.py`, `tests/test_gui_machine.py` |
| 5 | Ferramentas por fabricante (`Tool.vendors`, `relevant`, `catalog_for`); 5 ferramentas novas (driver, `nvidia-smi`, `nvidia-settings`, `nvidia-prime`, `nvtop`); linhas NVIDIA no checklist de kernel (driver, versão, `nvidia-drm.modeset` com o passo a passo) | `gpm/tools/deps.py`, `gpm/tabs/tools_tab.py`, `gpm/tabs/kernel_panel.py`, `gpm/gpu/nvidia.py` |

## 2. O que ficou de fora e por quê

- **Aviso de sessão Wayland com driver NVIDIA < 555 (sem explicit sync):** não incluído. O plano exigia confirmar a
  versão mínima do driver e a do Mutter na documentação antes de escrever o texto, e a versão do Mutter não foi
  confirmada. Nesta máquina (GNOME 46, driver 580) o aviso nem dispararia. Decisão do revisor: fica fora da v2.1.

(As demais exclusões das fases 4 a 6 entram aqui quando forem feitas.)

## 3. Decisões tomadas pelo implementador (o plano não cobria)

- **Fase 4, clock mínimo do modo jogo:** a placa não informa o travamento em vigor (`-lgc` não aparece em nenhum campo
  das fixtures). O combo "Clock mínimo" mostra o mínimo que o app travou (`nvidia_previous.locked`); sem trava, mostra
  a escolha salva (`nvidia_game_min_clock`). É o valor que o app conhece, não uma leitura da placa.
- **Fase 4, sincronização dos combos:** nas leituras periódicas os combos só são sincronizados na primeira leitura,
  depois de cada ação e quando o valor da placa muda por fora. Sincronizar a cada segundo desfaria a escolha que o
  usuário ainda não aplicou.
- **Fase 4, restaurar (revisado):** `Restaurar NVIDIA` usa um único comando do helper, `nvidia-restore <idx> [<watts>]`
  (`-rgc` e, se houver watts, `-pl`; se o `-rgc` falhar não tenta o `-pl`), então há um só pedido de senha. O limite
  anterior guardado (`nvidia_previous.power_limit`) é o PEDIDO (`power.limit`) ou, se vier `N/A`, o padrão da placa; nunca
  o `enforced.power.limit`, que cai sozinho com calor ou bateria. Só é gravado depois que a mudança dá certo.
- **Fase 4, `nvidia-settings`:** uma barreira única (`_require_x11`) vale para todos os métodos; sessão desconhecida
  conta como X11, só `wayland` bloqueia. Em Wayland a subseção fica desabilitada com o texto do plano.

## 4. Testes reais

- **Desktop AMD (feito pelo usuário):** com o `gpm-helper` instalado pelo `install.sh`, "AMD modo jogo" e "Restaurar AMD"
  funcionaram com `pkexec`, conferido no sysfs.
- **Fase 4 (automático):** a aba Máquina foi montada fora da tela (`Gtk.OffscreenWindow`, HOME temporário) com vendor
  `amd` (máquina real), `nvidia`/`intel` em Wayland e em X11 (GPU simulada com as fixtures reais) e com `nouveau`, sem
  exceção. Em Wayland nenhum `nvidia-settings` é executado, nem forçando o clique.

## 5. Pacotes confirmados (fase 5)

`apt-cache policy` no Zorin OS 18.2 (base Ubuntu 24.04 noble, repositório `br.archive.ubuntu.com`), em 2026-12-22:

| Ferramenta | Pacote | Candidato | Componente |
|---|---|---|---|
| nvidia-settings | `nvidia-settings` | 510.47.03-0ubuntu4.24.04.1 | noble-updates/main |
| nvidia-prime | `nvidia-prime` | 0.8.17.2 | noble/main |
| nvtop | `nvtop` | 3.0.2-1 | noble/multiverse |

O `nvidia-settings` do repositório (510) é bem mais antigo que o driver (580 no notebook); funciona para PowerMizer e
VSync, mas é o pacote que o plano manda usar. `nvidia-smi` e o driver não têm entrada de apt no catálogo: vêm do
`ubuntu-drivers install` (o pacote `nvidia-utils-580` tem candidato 580.196.07 em noble-updates/restricted).
