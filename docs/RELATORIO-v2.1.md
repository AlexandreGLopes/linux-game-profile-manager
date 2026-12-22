# Game Profile Manager v2.1: relatório de implementação

Data: 2026-12-22. Plano de origem: [PLANO-v2.1-nvidia.md](PLANO-v2.1-nvidia.md). Fases 0 a 6 implementadas, uma por
commit (mais os commits de revisão; ver `git log`).
Estado: 166 testes unitários passando (`python3 -m unittest discover -s tests`), incluindo a montagem da aba Máquina
fora da tela. A parte NVIDIA foi testada só com as fixtures reais do notebook e com GPU simulada: **ainda não** rodou
com `nvidia-smi` ao vivo, com `pkexec` nos comandos NVIDIA nem com jogo (ver "Pendências de teste").

## 1. O que foi feito

| Fase | Entrega | Arquivos principais |
|---|---|---|
| 0 | Script de coleta de fixtures (só leitura, sem root, com limpeza de hostname/serial/UUID); fixtures reais do notebook (RTX 4050, on-demand e nvidia, Wayland e X11, ocioso e jogo) e coleta extra | `scripts/collect-nvidia.sh`, `tests/fixtures/nvidia/` |
| 1 | `gpm/gpu/nvidia.py` (leitura via `nvidia-smi`, throttle, modeset, runtime PM, clocks suportados, escrita via helper); detecção de driver e barramento; `run_helper` compartilhado | `gpm/gpu/nvidia.py`, `gpm/gpu/helper.py`, `gpm/hardware.py` |
| 2 | Coletor de GPU NVIDIA (um processo `nvidia-smi -lms`), escolha do coletor por fabricante, correlação (GPU quente/limitada, também para AMD), snapshot e avisos | `gpm/diag/collectors/gpu_nvidia.py`, `session.py`, `correlate.py`, `snapshot.py` |
| 3 | Helper root renomeado para `gpm-helper`, com `nvidia-lock-clocks`, `nvidia-reset-clocks` e `nvidia-power-limit`; `install.sh` remove o nome antigo | `helpers/gpm-helper`, `install.sh`, `gpm/tools/deps.py` |
| 4 | `NvidiaPanel` na aba Máquina (estado ao vivo, modo jogo, restaurar, limite de potência, subseção X11/nvidia-settings); todo o código NVIDIA saiu de `machine_tab.py` (779 para 288 linhas); combos do AMD e do NVIDIA passam a mostrar o valor atual da placa | `gpm/tabs/nvidia_panel.py`, `gpm/tabs/machine_tab.py`, `gpm/tabs/amd_panel.py`, `tests/test_gui_machine.py` |
| 5 | Ferramentas por fabricante (`Tool.vendors`, `relevant`, `catalog_for`); 5 ferramentas novas (driver, `nvidia-smi`, `nvidia-settings`, `nvidia-prime`, `nvtop`); linhas NVIDIA no checklist de kernel (driver, versão, `nvidia-drm.modeset` com o passo a passo) | `gpm/tools/deps.py`, `gpm/tabs/tools_tab.py`, `gpm/tabs/kernel_panel.py`, `gpm/gpu/nvidia.py` |
| 6 | Opções NVIDIA da aba Steam confirmadas nos scripts do Proton instalados e no README do dxvk-nvapi: `PROTON_DLSS_INDICATOR`, `PROTON_DLSS_UPGRADE`, `DXVK_NVAPI_DRS_SETTINGS` (todas desligadas por padrão, só NVIDIA); tooltip do gamescope cita o `nvidia-drm.modeset=1` | `gpm/options/registry.py`, `tests/test_command.py` |

Revisões feitas entre as fases (commits próprios): `driver_version()` com módulo open, precedência do modprobe.d no
`modeset()`, kind `powercap`/`temp` também no coletor AMD, shebang `-I` no helper, limite de potência pedido e
`nvidia-restore`.

## 2. O que ficou de fora e por quê

- **Aviso de sessão Wayland com driver NVIDIA < 555 (sem explicit sync):** não incluído. O plano exigia confirmar a
  versão mínima do driver e a do Mutter na documentação antes de escrever o texto, e a versão do Mutter não foi
  confirmada. Nesta máquina (GNOME 46, driver 580) o aviso nem dispararia. Decisão do revisor: fica fora da v2.1.

- **Opções da fase 6 descartadas ou não incluídas** (fontes aceitas: `proton`, `protonfixes/` e `user_settings.sample.py`
  do GE-Proton10-34 e do proton-cachyos-11.0, mais o README do dxvk-nvapi):
  - `PROTON_ENABLE_NGX_UPDATER`: descartada. Não aparece em nenhum arquivo dos dois Protons (`proton`, `protonfixes/`,
    `user_settings.sample.py`).
  - `__GL_SHADER_DISK_CACHE_PATH`: descartada. Não está nos scripts do Proton nem no README do dxvk-nvapi, e a
    documentação do driver NVIDIA não está instalada nesta máquina (AMD) para conferir. O app já tem
    `__GL_SHADER_DISK_CACHE=1` e `__GL_SHADER_DISK_CACHE_SIZE`.
  - Variáveis dedicadas `DXVK_NVAPI_DRS_<nome>` (por exemplo `DXVK_NVAPI_DRS_NGX_DLSS_SR_OVERRIDE`): não incluídas
    uma a uma. O campo livre `DXVK_NVAPI_DRS_SETTINGS` cobre os mesmos ajustes, mas só existe no nvapi do
    proton-cachyos; o do GE-Proton10-34 só tem as dedicadas (ver abaixo).
  - `DXVK_NVAPI_LOG_LEVEL`: confirmada (README e `user_settings.sample.py:19`), mas fora do que o plano pedia; fica
    como ideia para depois.
  - `PROTON_HIDE_NVIDIA_GPU`, `PROTON_FORCE_NVAPI`, `PROTON_DISABLE_NVAPI`, `PROTON_NVIDIA_LIBS` e afins existem nos
    scripts, mas mudam o que o jogo enxerga da placa e não estavam na lista do plano.
- **Aviso de Wayland com driver < 555:** ver acima (só entra se a versão do Mutter for confirmada).
- **Fora de escopo por definição do plano (seção 10):** NVML via `ctypes`, overclock/undervolt NVIDIA, curva de fan,
  GreenWithEnvy, instalar ou trocar o driver pelo app, editar GRUB/modprobe pelo app (só orientar) e Intel como GPU de
  jogo.
- **Ainda não coberto:** GPU NVIDIA de desktop (RTX 2060, Turing) e o live do pen drive: nenhuma fixture coletada.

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

- **Fase 5, sessão desconhecida e vendor:** o fabricante ativo da aba Steam (`self.steam.vendor`) decide quais
  ferramentas aparecem; "Intel híbrido" inclui as NVIDIA e exclui as AMD.
- **Fase 6, opções novas:** `PROTON_DLSS_UPGRADE` baixa DLLs na primeira execução (função `download_upscaler` em
  `protonfixes/upscalers.py`), então o tooltip avisa que precisa de internet. As três opções valem para GE-Proton e
  proton-cachyos; o Proton da Valve não foi verificado e o tooltip diz isso.

## 3b. Fontes das opções da fase 6

| Opção | Fonte (arquivo:linha) |
|---|---|
| `PROTON_DLSS_INDICATOR=1` | GE-Proton10-34: `proton:1912` (lê a variável) e `proton:2207-2210` (define `DXVK_NVAPI_SET_NGX_DEBUG_OPTIONS=DLSSIndicator=1024,DLSSGIndicator=2,`). proton-cachyos-11.0: `proton:1888` e `proton:2237-2240` |
| `PROTON_DLSS_UPGRADE=1` | GE-Proton10-34: `proton:1911` e `protonfixes/upscalers.py:438-455` (`1` usa a versão padrão; outro valor vira a versão pedida; chama `download_upscaler`, linha 397). proton-cachyos-11.0: `proton:2398` e `protonfixes/upscalers.py:659` |
| `DXVK_NVAPI_DRS_SETTINGS=...` | README do dxvk-nvapi (jp7677/dxvk-nvapi, seção de variáveis de ambiente: formato `config=valor,config=valor`, exemplo `NGX_DLSS_FG_OVERRIDE=on`). O `nvapi64.dll` do proton-cachyos-11.0 contém a string `DXVK_NVAPI_DRS_SETTINGS`; o do GE-Proton10-34 contém só o prefixo `DXVK_NVAPI_DRS_` e nomes `NGX_DLSS_*`, ou seja, as variáveis dedicadas |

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

## 6. Pendências de teste (precisam de você)

Nada da parte NVIDIA rodou ainda com `nvidia-smi` ao vivo, `pkexec` nos comandos NVIDIA ou jogo. Roteiro no notebook
(RTX 4050, a seção 8 do plano), por sessão disponível (Wayland e X11) e por modo PRIME (`on-demand` e `nvidia`):

0. **Instalar de novo e conferir:** na pasta do repositório, `git pull` e `./install.sh` (instala o `gpm-helper` e remove
   o `gpm-amd-helper`). Confira `ls -l /usr/local/libexec/` (só `gpm-helper`). Numa sessão **X11**, rode
   `nvidia-settings --version` e `nvidia-settings -q gpus`: o pacote do apt é o 510 e o driver é o 580, então vale ver
   que o `-q` ainda responde (as fixtures de X11 indicam que sim). Anote a versão.
1. **dGPU ociosa:** abra o app e deixe a aba Máquina visível. Confira `cat /sys/bus/pci/devices/0000:01:00.0/power/runtime_status`
   antes e depois. Se ela estiver `suspended`, o painel tem que mostrar "dGPU em repouso" e **não** acordá-la; "Ler agora"
   acorda. (Na fase 0 a placa nunca apareceu suspensa, então pode ser que este caso não ocorra neste notebook; nesse
   caso o teste vale só como "o app não quebra".)
2. **Painel NVIDIA:** a linha de estado bate com `nvidia-smi`? "Ler agora" funciona? Escolha um clock mínimo perto do que a
   GPU atinge em jogo e use **NVIDIA modo jogo** (pede senha, uma vez); confira com `nvidia-smi -q -d CLOCK` que o clock
   ficou travado. **Restaurar NVIDIA** (uma só senha) libera os clocks. Teste "Aplicar limite": em notebook o driver
   costuma responder `not supported`; a mensagem deve aparecer como veio. Se o limite for aceito, **Restaurar** devolve o
   valor pedido anterior (ou o padrão, 60 W).
3. **X11:** na subseção "X11 / nvidia-settings": PowerMizer, VBlank e Allow Flipping como na v1.8 (em on-demand o VBlank
   e o Allow Flipping dizem que não há screen NVIDIA; isso é esperado). **Wayland:** a subseção está desabilitada com o
   texto "Só funciona em sessão X11".
4. **Diagnóstico com jogo real (~5 min):** a linha da GPU aparece na aba (clock, uso, VRAM, pstate, temperatura), os
   avisos (`clock`, `powercap`, `temp`, `pstate`) fazem sentido, e o `summary.md` exportado traz `snap["nvidia"]` no
   snapshot. Confira também se o stutter ganhou causa "GPU limitada" quando houver `powercap` ou `temp`.
5. **Ferramentas e kernel:** só aparecem itens NVIDIA e gerais (nenhum AMD); a barra de aviso é coerente; o checklist de
   kernel mostra o driver, a versão e `nvidia-drm.modeset` (no driver 580 o padrão é ligado; confira com
   `cat /proc/cmdline` e `grep -r modeset /etc/modprobe.d/`).
6. **Opções da aba Steam:** num jogo com DLSS, marque `PROTON_DLSS_INDICATOR` e confirme o indicador na tela; teste
   `PROTON_DLSS_UPGRADE` e `DXVK_NVAPI_DRS_SETTINGS` (por exemplo `NGX_DLSS_FG_OVERRIDE=on`) um de cada vez, com GE-Proton
   ou proton-cachyos.

Desktop RTX 2060 (opcional, pen drive): o live padrão do Ubuntu usa `nouveau`, onde o app deve mostrar o aviso do
driver proprietário (isso já é um teste). Para o driver proprietário, use uma ISO que traga o driver NVIDIA no live ou
instale no próprio pen drive (≥ 32 GB, USB 3). Rode `scripts/collect-nvidia.sh` e traga as fixtures (desktop sem PRIME,
Turing); o desktop precisa ser GNOME/Mutter para a aba Monitores funcionar.

## 7. Como rodar e testar

```bash
python3 -m unittest discover -s tests          # 166 testes (a montagem da janela é pulada sem display)
python3 app.py                                  # rodar sem instalar
scripts/collect-nvidia.sh [pasta]               # coletar fixtures NVIDIA (só leitura, sem root)
```

## 8. Ideias para depois

- Ler o clock travado por `-lgc` (hoje o app só sabe o que ele mesmo travou).
- `DXVK_NVAPI_LOG_LEVEL` e as variáveis dedicadas `DXVK_NVAPI_DRS_*` como opções.
- Aviso de Wayland com driver < 555, quando a versão do Mutter for confirmada.
- Intel como GPU de jogo (hoje fora de escopo: "Intel híbrido" continua significando Intel + NVIDIA).
