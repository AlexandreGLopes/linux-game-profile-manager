# Game Profile Manager v2.0: relatório de implementação

Data: 2026-12-20. Plano de origem: [PLANO-v2.0.md](PLANO-v2.0.md). Fases 0 a 7 implementadas, uma por commit (`git log`).
Estado: 55 testes unitários passando (`python3 -m unittest discover -s tests`). Ainda **não** testado com jogo real nem
com ações que pedem senha (ver "Pendências de teste").

## 1. O que foi feito

| Fase | Entrega | Arquivos principais |
|---|---|---|
| 0 | Backup `app v1.8-backup.py`; fixtures: 4 perfis reais, comandos da v1.8, estado do Mutter (txt/json), sysfs AMD, memória do vulkaninfo | `tests/fixtures/` |
| 1 | Pacote `gpm/`; registro declarativo de opções; seções recolhíveis com contador; seletor de GPU alvo; migração de perfis (schema 2) preservando chaves desconhecidas | `gpm/options/`, `gpm/tabs/steam_tab.py`, `gpm/ui/widgets.py` |
| 2 | Opções AMD/Mesa/Proton/DXVK novas; logging do MangoHud + botão "Preparar para diagnóstico"; defaults por fabricante | `gpm/options/registry.py` |
| 3 | Aba Monitores: diagrama cairo, liga/desliga, Hz, Modo jogo; backends Mutter (D-Bus) e xrandr | `gpm/display/`, `gpm/tabs/monitors_tab.py` |
| 4 | Aba Máquina: painel AMD, helper root com allowlist, checklist de kernel; NVIDIA mantido | `gpm/gpu/amd.py`, `helpers/gpm-amd-helper`, `gpm/tabs/amd_panel.py`, `kernel_panel.py`, `gpm/sysinfo.py` |
| 5 | Aba Ferramentas (verificação + instalação via apt) e barra de aviso | `gpm/tools/deps.py`, `gpm/tabs/tools_tab.py` |
| 6 | Aba Diagnóstico: sessão, coletores a-i e j2, view em tempo real, export .zip | `gpm/diag/`, `gpm/tabs/diagnostics_tab.py` |
| 7 | Frametimes do MangoHud, detecção de stutter/pacing, correlação, regras, `summary.md` | `gpm/diag/frametimes.py`, `correlate.py`, `rules.py`, `report.py`, `collectors/frames.py` |

Critério de equivalência (fase 1): com GPU NVIDIA, o comando gerado para os 4 perfis reais é idêntico ao da v1.8
(`tests/test_command.py`). Com GPU AMD não sai `__GL*`, `__NV_`, `PROTON_NVIDIA` nem `VK_LAYER_NV`.

## 2. O que ficou de fora e por quê

Opções do plano 2.4 não incluídas porque não foram confirmadas na doc do Mesa nem nos scripts do Proton instalados
(GE-Proton10-34 e proton-cachyos-11.0). Não foram inventadas:

- `AMD_VULKAN_ICD` (não consta na doc do Mesa).
- Anti-Lag do Mesa (a camada `VkLayer_MESA_anti_lag` não está instalada; variável não consta na doc).
- `mesa_glthread` (não consta na doc de envvars do Mesa).
- `PROTON_ENABLE_NVAPI` (o GE usa `PROTON_FORCE_NVAPI`/`PROTON_DISABLE_NVAPI`; só `DXVK_ENABLE_NVAPI` foi incluída).
- Flags `transfer_queue` e `video_decode` do `RADV_PERFTEST` (não listadas na doc; incluí `sam`, `nosam`, `nggc`,
  `cswave32`, `gewave32`, `pswave32`, `rtwave64`).
- `RADV_DEBUG=zerovram` (não consta); incluí `nodcc`, `nohiz`, `nocache`, `nofastclears`, `syncshaders`, `info`.
- `game-performance` como wrapper (binário inexistente aqui); só `gamescope` entrou, desabilitado se o binário faltar.
- `PROTON_ENABLE_HDR` existe só no GE (não achei no proton-cachyos instalado).

Observações sobre opções que já existiam:

- `PROTON_USE_NTSYNC` não é lida pelos scripts do GE-Proton10-34: o ntsync é automático quando `/dev/ntsync` existe
  (`PROTON_NO_NTSYNC=1` desativa). Opção mantida por compatibilidade com perfis; tooltip corrigido.
- `DXVK_STATE_CACHE` não é lida pelos scripts instalados (removida no DXVK 2.x); `DXVK_ASYNC` só vale em forks.

Fora de escopo por definição do plano (seção 9): KDE/wlroots no backend de monitores, overclock/undervolt AMD,
`perf`/`bpftrace`/`trace-cmd`, edição automática de GRUB/parâmetros de kernel.

## 3. Decisões tomadas pelo implementador (o plano não cobria)

Podem ser revistas:

1. **"Intel híbrido"** ativa também as opções NVIDIA (emite `intel` + `nvidia` + comuns), porque o texto do plano
   descreve notebook com Intel e NVIDIA. O modo Auto detecta Intel+NVIDIA como "Intel híbrido".
2. **Opções Mesa** (`vblank_mode`, `MESA_VK_WSI_PRESENT_MODE`) ficaram na seção "Mesa / Vulkan" (todos os fabricantes),
   para manter a equivalência com os perfis NVIDIA da v1.8. A seção "Intel híbrido" ficou só com o texto explicativo.
3. **`MESA_VK_WSI_PRESENT_MODE`** foi convertida de flag para choice já na fase 1 (necessário à migração de perfis).
4. **Defaults AMD**: `VKD3D_SHADER_CACHE` e `PROTON_VKD3D_HEAP` ficam desligados (o plano lista só MangoHud, gamemode,
   ntsync, `MESA_SHADER_CACHE_MAX_SIZE=10G`, `VKD3D_DEBUG=none`).
5. **Intervalo do coletor de processos** subiu de 1 s para 2 s para reduzir CPU (ver 5).
6. **Perfil de energia da GPU com nível `high`**: se o kernel recusar o perfil fora de `manual`, a UI avisa em vez de
   forçar `manual` sozinha.

## 4. Pendências de teste (precisam de você)

- **Monitores (aplicação real):** só validei com o `verify` do Mutter (aceitou desligar o HDMI-1, 144 Hz e Modo jogo).
  Confirmar manualmente: desligar/religar o HDMI-1 (volta à esquerda, y=129), 144 Hz refletido nas Configurações do
  GNOME, e o rótulo "Agora: … Hz" atualizando sozinho. A aplicação é temporária por padrão.
- **Helper root:** rodar `./install.sh` (usa `sudo`) e testar na aba Máquina → AMD: aplicar nível, perfil, "AMD modo
  jogo" (uma senha) e "Restaurar AMD"; "Carregar ntsync" e "carregar no boot". Os testes automáticos cobrem apenas a
  validação do helper contra um sysfs falso.
- **Ferramentas:** instalar o radeontop pelo botão (pede senha).
- **Diagnóstico com jogo real:** gravar ~5 min, exportar e abrir o zip. Verificar a detecção do processo do jogo.
- **CSV do MangoHud:** o leitor foi escrito sem um log real (não havia nenhum). Segue o formato documentado do 0.7/0.8
  (linhas de metadados, depois colunas com `frametime` e `elapsed`), localiza colunas por nome e detecta a unidade do
  tempo comparando o intervalo com a soma dos frametimes. **Validar com um log real**; se o formato divergir, o ajuste
  fica em `gpm/diag/frametimes.py`.
- **Stutter provocado:** o teste automático simula CSV + IO alto. Falta repetir com `stress-ng --io` ou `cat` de um
  arquivo grande durante um jogo.

## 5. Medições e achados desta máquina

- Uso de CPU do app gravando: **~2,5% de um núcleo** (meta do plano: <2%). Maiores consumidores: leitura do sysfs da
  GPU a 250 ms e varredura de `/proc`. Para baixar, aumente os intervalos em `gpm/diag/config.py`.
- **Resizable BAR desligado** (heap host-visible de 256 MiB contra 15,75 GiB de VRAM): ativar na BIOS.
- DP-2 em 60 Hz com suporte a 144 Hz; VRR desligado; `/dev/ntsync` ausente; sem swap/zram; `swappiness=100`.
- O Mutter desta máquina não expõe `supports-changing-layout-mode`; o backend só repassa `layout-mode` quando exposto.

## 5. Como rodar e testar

```bash
cd ~/Documents/linux-game-profile-manager
python3 -m unittest discover -s tests   # 55 testes, sem GTK de verdade
python3 app.py                          # direto da pasta
./install.sh                            # instala app + helper (sudo)
```

Para testar sem tocar nos perfis reais: `HOME=/tmp/gpm-home python3 app.py` (copie antes os perfis de
`tests/fixtures/profiles/` para `/tmp/gpm-home/.config/game-profile-manager/profiles/`). A aba Monitores age nos
monitores reais mesmo assim.

Roteiro de uso do Diagnóstico: Steam → MangoHud → Logging → "Preparar para diagnóstico" → colar o comando na Steam →
abrir o jogo → aba Diagnóstico → Iniciar gravação → jogar → Exportar.

## 6. Ideias para depois

- Validar e ajustar o parser com logs reais do MangoHud 0.8.
- Decidir se `PROTON_USE_NTSYNC`/`DXVK_STATE_CACHE` devem sair da UI (hoje são inertes no Proton instalado).
- Fase futura de rastreamento com `perf`/`bpftrace` (plano seção 9), que exige root e desenho próprio.
- Backends de monitor para KDE (`kscreen-doctor`) e wlroots (`wlr-randr`): a interface já está pronta.
