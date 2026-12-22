# Game Profile Manager

App desktop (GTK 3) para Linux que monta as **launch options da Steam** de cada jogo a partir de perfis salvos, ajusta
energia e desempenho da GPU, controla os monitores e grava diagnósticos de stutter durante o jogo.

Feito em Zorin OS 18 / Ubuntu 24.04, GNOME em Wayland, com Proton GE/CachyOS. A v2.0 foi testada em GPU AMD (RDNA4); a
v2.1 leva o suporte NVIDIA ao mesmo nível (painel, Diagnóstico, ferramentas e kernel), com fixtures reais de um notebook
Intel + NVIDIA RTX 4050.

## Abas

| Aba | O que faz |
|---|---|
| **Steam** | Opções de launch (MangoHud, GameMode, Proton, DXVK, VKD3D, Mesa/RADV, NVIDIA, gamescope) agrupadas em seções. Gera o comando para colar nas propriedades do jogo na Steam e salva/carrega perfis. As opções mudam conforme a GPU alvo (Auto, AMD, NVIDIA, Intel híbrido). |
| **Steam → gamescope** | Seção própria para rodar o jogo dentro do gamescope: resolução de saída e do jogo, modo de janela, upscale (FSR/NIS), nitidez, limite de FPS, VRR, HDR, mouse/teclado e opções avançadas, além de uma caixa de argumentos livres. Cada opção tem tooltip com o que faz e os valores aceitos. |
| **Máquina** | Perfil de energia do sistema (`powerprofilesctl`), painel AMD (nível e perfil de energia da GPU, "AMD modo jogo"), painel NVIDIA, carregamento do `ntsync` e checklist de kernel (inclui driver NVIDIA e `nvidia-drm.modeset`). |
| **Máquina → NVIDIA** | Estado ao vivo da GPU (`nvidia-smi`: clocks, uso, VRAM, temperatura, potência, motivos de throttle, pstate), "NVIDIA modo jogo" (trava o clock gráfico), limite de potência e "Restaurar NVIDIA", todos via helper root. Em notebook híbrido só consulta a GPU com a aba visível e a dGPU acordada, para não gastar bateria. A subseção "X11 / nvidia-settings" (PowerMizer, VSync, Allow Flipping) só funciona em sessão X11. |
| **Monitores** | Diagrama dos monitores: ligar/desligar saídas, trocar a taxa de atualização e "Modo jogo". Usa o Mutter via D-Bus no GNOME (Wayland e X11) e `xrandr` em X11 fora do GNOME. |
| **Diagnóstico** | Grava uma sessão enquanto o jogo roda (GPU AMD ou NVIDIA, CPU, processos, IO, journal do kernel, frametimes do MangoHud), detecta stutters, correlaciona com eventos próximos e exporta um `.zip` com `summary.md` e dicas. |
| **Ferramentas** | Verifica dependências obrigatórias, recomendadas e opcionais do fabricante de GPU ativo, e instala as que têm pacote apt. |

## Requisitos

- Python 3 com PyGObject (GTK 3) e `python3-gi-cairo`
- `pkexec` (polkit), para as ações que pedem senha
- Recomendados: `mangohud`, `gamemode`, `power-profiles-daemon`, `vulkan-tools`, `mesa-utils`

A aba **Ferramentas** mostra o que falta e instala pelo apt. Não há dependências Python fora da stdlib e do PyGObject.

### NVIDIA

- **Driver proprietário** (`sudo ubuntu-drivers install` e reiniciar). Com o `nouveau` o app só gera o comando e avisa que
  o painel e o Diagnóstico da GPU precisam do driver proprietário. O `nvidia-smi` vem com o driver.
- `nvidia-drm.modeset=1` é necessário para Wayland e para o gamescope. O driver 580 já liga por padrão; o checklist de
  kernel mostra o estado e, se estiver desligado, explica como ativar (o app não edita nada).
- Opcionais: `nvidia-settings` (só X11), `nvidia-prime` (`prime-select`, só notebook híbrido) e `nvtop`.
- O `nvidia-settings` usa a extensão NV-CONTROL do X11: em sessão Wayland PowerMizer, VSync e Allow Flipping ficam
  desabilitados. O painel e o Diagnóstico usam só o `nvidia-smi` e funcionam nas duas sessões.

## Instalação

```bash
./install.sh
```

O script (usa `sudo`):

1. instala `python3`, `python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-3.0` e `pkexec` via apt;
2. copia `app.py` e o pacote `gpm/` para `~/.local/share/game-profile-manager/`;
3. instala o helper root em `/usr/local/libexec/gpm-helper` (e remove o antigo `gpm-amd-helper`);
4. cria o lançador `~/.local/bin/game-profile-manager` e o atalho no menu ("Game Profile Manager").

Para rodar sem instalar:

```bash
python3 app.py
```

## Onde ficam os dados

| Caminho | Conteúdo |
|---|---|
| `~/.config/game-profile-manager/profiles/*.json` | Perfis de jogo |
| `~/.config/game-profile-manager/machine_state.json` | Estado da aba Máquina |
| `~/.local/share/game-profile-manager/sessions/` | Sessões gravadas pelo Diagnóstico |
| `~/.local/share/game-profile-manager/mangologs/` | Logs de frametime do MangoHud |

Perfis antigos (v1.x) são migrados ao carregar, e chaves desconhecidas são preservadas.

## Diagnóstico de stutter: roteiro

1. Aba **Steam** → seção MangoHud → Logging → **Preparar para diagnóstico**.
2. Cole o comando gerado nas launch options do jogo na Steam e abra o jogo.
3. Aba **Diagnóstico** → **Iniciar gravação**, jogue alguns minutos e pare.
4. **Exportar** gera o `.zip` com os dados brutos, os stutters detectados e o `summary.md`.

Os intervalos de coleta ficam em [gpm/diag/config.py](gpm/diag/config.py).

## Helper root

[helpers/gpm-helper](helpers/gpm-helper) roda via `pkexec` e aceita só estes comandos, com allowlist rígida e sem shell:

```
gpm-helper set <cardN> <attr> <valor> [<attr> <valor> ...]   # AMD: power_dpm_force_performance_level, pp_power_profile_mode
gpm-helper modprobe-ntsync
gpm-helper ntsync-boot on|off                                 # /etc/modules-load.d/ntsync.conf
gpm-helper nvidia-lock-clocks <idx> <min_mhz> <max_mhz>       # nvidia-smi -i idx -lgc min,max (100-4000 MHz)
gpm-helper nvidia-reset-clocks <idx>                          # nvidia-smi -i idx -rgc
gpm-helper nvidia-power-limit <idx> <watts>                   # nvidia-smi -i idx -pl watts (10-1000 W)
gpm-helper nvidia-restore <idx> [<watts>]                     # -rgc e, se houver watts, -pl (um só pedido de senha)
```

O `set` recusa cards que não sejam AMD (vendor `0x1002`). Os comandos `nvidia-*` exigem o driver proprietário carregado e
usam o `nvidia-smi` por caminho absoluto (`/usr/bin` ou `/usr/sbin`); índice de GPU de 0 a 15. Códigos de saída: 0 ok,
2 argumento inválido, 3 card inválido ou driver NVIDIA não carregado, 4 falha ao escrever/executar (a mensagem do
`nvidia-smi` é repassada).

## Estrutura

```
app.py              ponto de entrada
gpm/
  main.py           janela principal e abas
  options/          registro declarativo das opções, geração do comando, perfis
  tabs/             uma aba (ou painel) por arquivo
  display/          backends de monitor (Mutter, xrandr) e detecção
  gpu/amd.py        leitura do sysfs amdgpu e escrita via helper
  gpu/nvidia.py     nvidia-smi, throttle, modeset, runtime PM e escrita via helper
  gpu/helper.py     execução do helper root via pkexec (compartilhado)
  diag/             sessão, coletores, frametimes, correlação, regras, relatório
  tools/deps.py     catálogo de ferramentas e instalação via apt
helpers/            helper root
scripts/            collect-nvidia.sh (coleta de fixtures NVIDIA, só leitura)
tests/              testes unitários e fixtures (perfis, sysfs AMD, saídas reais do nvidia-smi, estado do Mutter)
docs/               planos e relatórios da v2.0 e da v2.1
```

## Testes

```bash
python3 -m unittest discover -s tests
```

Os testes usam fixtures em vez do hardware real (a GPU NVIDIA é simulada com saídas reais do `nvidia-smi` coletadas num
notebook). Um deles garante que, com GPU NVIDIA, o comando gerado para os perfis de exemplo é igual ao da v1.8. Os testes da
aba Máquina montam a janela fora da tela (`Gtk.OffscreenWindow`) e são pulados sem display.

Para coletar fixtures de outra máquina NVIDIA: `scripts/collect-nvidia.sh [pasta]` (só leitura, sem root; remove hostname,
serial e UUID, mas revise os arquivos antes de enviar).

Para testar o app sem mexer nos seus perfis, use outro `HOME` (a aba Monitores continua agindo nos monitores reais):

```bash
mkdir -p /tmp/gpm-home/.config/game-profile-manager/profiles
cp tests/fixtures/profiles/*.json /tmp/gpm-home/.config/game-profile-manager/profiles/
HOME=/tmp/gpm-home python3 app.py
```

## Documentação

- [docs/PLANO-v2.0.md](docs/PLANO-v2.0.md): especificação da v2.0
- [docs/RELATORIO-v2.0.md](docs/RELATORIO-v2.0.md): o que foi implementado, decisões, opções deixadas de fora e
  pendências de teste
- [docs/PLANO-v2.1-nvidia.md](docs/PLANO-v2.1-nvidia.md): especificação do suporte NVIDIA da v2.1
- [docs/RELATORIO-v2.1.md](docs/RELATORIO-v2.1.md): o que foi implementado na v2.1, fontes das opções NVIDIA, decisões,
  o que ficou de fora e o roteiro de teste no notebook

## Licença

Distribuído sob a [GNU General Public License v3.0](LICENSE). Você pode usar, estudar, modificar e redistribuir o
código; versões modificadas que forem distribuídas também precisam ser GPL-3.0 e ter o código-fonte disponível.
