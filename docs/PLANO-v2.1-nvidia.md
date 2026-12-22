# Game Profile Manager v2.1: suporte NVIDIA no nível do AMD

> Destinatário: o Sonnet (implementador). Este documento é a especificação. Se surgir uma decisão de
> arquitetura que ele não cobre, **pare e devolva a dúvida** em vez de decidir. Uma fase por commit, como na v2.0.

## 0. Contexto

A v2.0 ([PLANO-v2.0.md](PLANO-v2.0.md), [RELATORIO-v2.0.md](RELATORIO-v2.0.md)) foi feita e testada numa máquina AMD.
O suporte NVIDIA ficou assim:

| Área | AMD (v2.0) | NVIDIA hoje |
|---|---|---|
| Steam (comando) | 6 opções próprias + defaults por fabricante | 12 opções próprias (v1.8). OK, fora a revisão da fase 6 |
| Máquina | `AmdPanel`: telemetria do sysfs, nível/perfil via helper root, "modo jogo", restaurar | Código da v1.8 dentro de `gpm/tabs/machine_tab.py` (≈450 linhas), só `nvidia-settings` |
| Diagnóstico | `GpuAmdCollector` (250 ms), snapshot com nível DPM, avisos de clock/VRAM/GTT/temperatura/potência | **Nenhum coletor de GPU**: as métricas de GPU ficam vazias |
| Ferramentas | radeontop, CoreCtrl, LACT, amdgpu_top | Nada NVIDIA |
| Kernel | ntsync etc. | Não verifica `nvidia-drm.modeset` |
| Testes | fixtures do sysfs AMD, helper | Só a equivalência do comando com a v1.8 |

Problemas concretos:

1. **`nvidia-settings -a` depende do X11 (extensão NV-CONTROL).** Em sessão Wayland (padrão do GNOME no Ubuntu
   24.04), PowerMizer, SyncToVBlank e AllowFlipping falham. O app hoje não diz isso.
2. **O Diagnóstico não vê a GPU NVIDIA**: um stutter causado por clock baixo, limite de potência, temperatura ou
   VRAM cheia aparece como causa "desconhecida".
3. Em notebook híbrido (Intel + NVIDIA em On-Demand), consultar a NVIDIA o tempo todo **acorda a dGPU** (sai do
   RTD3) e gasta bateria. Hoje não acontece porque nada consulta; o código novo precisa respeitar isso.

### Máquinas de teste disponíveis

| Máquina | GPU | Situação |
|---|---|---|
| Notebook do usuário | Intel + NVIDIA RTX 4050 Laptop (Ada) | Linux instalado (distro/sessão a levantar na fase 0). Alvo principal |
| Desktop do usuário | RTX 2060 (Turing) | Sem Linux. Só por pen drive live (ver seção 8). Opcional |

Nenhuma das duas está disponível para o implementador. **Toda saída de comando NVIDIA usada nos parsers vem de
fixtures coletadas pelo usuário na fase 0.** Não escreva parser a partir de saída imaginada; se faltar uma fixture,
pare e peça.

---

## 1. Fase 0: script de coleta e fixtures

Criar `scripts/collect-nvidia.sh` (bash, sem root, só leitura) que grava em `./nvidia-fixtures-<data>/`:

| Arquivo | Comando |
|---|---|
| `os.txt` | `cat /etc/os-release`, `uname -r`, `echo $XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP`, `gnome-shell --version` |
| `lspci.txt` | `lspci -nn \| grep -Ei 'vga\|3d\|display'` |
| `drm.txt` | para cada `/sys/class/drm/card[0-9]*`: nome, `device/vendor`, `device/device`, `readlink device/driver` |
| `proc_driver_version.txt` | `cat /proc/driver/nvidia/version` |
| `modeset.txt` | `cat /sys/module/nvidia_drm/parameters/modeset /sys/module/nvidia_drm/parameters/fbdev` |
| `runtime_pm.txt` | `cat /sys/bus/pci/devices/<bus NVIDIA>/power/runtime_status` e `power/control` |
| `smi_help_query.txt` | `nvidia-smi --help-query-gpu` |
| `smi_query.csv` | `nvidia-smi --query-gpu=<campos da seção 2.2> --format=csv,noheader,nounits` (repetir 3 vezes, 1 s de intervalo) |
| `smi_query_header.csv` | o mesmo com `--format=csv` (com cabeçalho e unidades) |
| `smi_loop.csv` | `timeout 3 nvidia-smi --query-gpu=<campos> --format=csv,noheader,nounits -lms 250` |
| `smi_q_power_clock.txt` | `nvidia-smi -q -d POWER,CLOCK,PERFORMANCE,TEMPERATURE` |
| `smi_supported_clocks.txt` | `nvidia-smi -q -d SUPPORTED_CLOCKS \| head -60` |
| `nvsettings_gpus.txt` | `nvidia-settings -q gpus` |
| `nvsettings_screens.txt` | `nvidia-settings -q screens` |
| `nvsettings_powermizer.txt` | `nvidia-settings -q '[gpu:0]/GpuPowerMizerMode'` |
| `prime.txt` | `prime-select query` |
| `vulkaninfo_summary.txt` | `vulkaninfo --summary` |

Regras do script:

- Cada comando ausente ou com erro grava a mensagem de erro no arquivo e segue (não aborta).
- **Privacidade (o repositório é público):** trocar o hostname por `HOST` em todos os arquivos
  (`sed "s/$(hostname)/HOST/g"`), não consultar `uuid`, `serial` nem `-q` completo do `nvidia-smi`, e apagar
  linhas com `Serial Number`, `GPU UUID`, `Board Part Number` se aparecerem.
- No fim, imprime onde gravou e pede para o usuário revisar antes de enviar.

Coleta pedida ao usuário (o implementador **para aqui** e espera):

1. Notebook, na sessão atual, com o jogo **fechado** (GPU ociosa) e outra vez **com um jogo aberto**.
2. Se o notebook tiver as duas sessões no login (engrenagem do GDM), repetir na outra (X11/Wayland).
3. Se possível, em `prime-select on-demand` e `prime-select nvidia`.
4. Desktop RTX 2060 pelo pen drive (opcional, seção 8).

As fixtures revisadas vão para `tests/fixtures/nvidia/<máquina>-<sessão>/`.

### 1.1 Resultado da fase 0 (notebook) e coleta extra

Coletado em 2026-12-22 (commit `9b3c589`): Zorin OS 18.2, kernel 7.0.0-56, GNOME 46, driver 580.196.07, RTX 4050
Laptop (`card1`, `0000:01:00.0`) + Intel (`card2`), PRIME on-demand e nvidia, Wayland e X11, ocioso e em jogo.

| Achado | Consequência no plano |
|---|---|
| Campo de throttle `clocks_event_reasons.active`, formato `0x0000000000000024` | Confirma a seção 2.2 |
| `modeset`/`fbdev` do sysfs: `Permission denied` sem root | `modeset()` por inferência (seção 2.2) |
| `runtime_status` sempre `active`, também ocioso em on-demand | Teste do `runtime_suspended` com fixture sintética |
| `power.limit` e `fan.speed` `[N/A]`; mín./padrão/máx. preenchidos (5/60/75 W) | `enforced.power.limit` (seção 2.2) |
| `SUPPORTED_CLOCKS` cortado pelo `head -60` | Coleta extra em CSV; mínimo do `GAME_LOCK` na seção 2.3 |
| `nvidia-settings` funciona em X11; em Wayland responde `No targets match`. PowerMizer = 0, aceita 0, 1 e 2 | Confirma a seção 5 |
| `power/control`: `on` em PRIME nvidia, `auto` em on-demand | Mostrar no estado do painel; não muda lógica |

Coleta extra (commit `6839cdb`, `tests/fixtures/nvidia/notebook4050-extra/{ocioso,jogo}/`):

| Campo | Ocioso | Jogo | Consequência |
|---|---|---|---|
| `enforced.power.limit` | 60 W | 60 W | Confirma a seção 2.2 |
| `power.limit` | `[N/A]` | `[N/A]` | Aviso de limite só quando preenchido |
| `clocks.default_applications.graphics` | `[N/A]` | `[N/A]` | Mínimo do `GAME_LOCK` escolhido pelo usuário (seção 2.3) |
| `supported_clocks.csv` | 790 pares; gráfico de 210 a 3105 MHz em todos os clocks de memória ≥ 810 MHz | igual | Fonte do combo da seção 2.3 |

O `scripts/collect-nvidia.sh` passa a incluir `enforced.power.limit` e `clocks.default_applications.graphics` na
lista de campos.

Ajustes no script (junto com a fase 1): adicionar os dois campos; trocar o `head -60` por
`nvidia-smi --query-supported-clocks=mem,gr --format=csv` (completo, em CSV); e pôr `nvidia-fixtures*` no
`.gitignore`, para coletas ainda não revisadas não entrarem num commit por engano.

---

## 2. Fase 1: `gpm/gpu/nvidia.py` (sem Gtk) e detecção

### 2.1 Detecção (em `gpm/hardware.py`)

- `gpu_driver(card, drm_root)` → nome do driver do kernel (`basename(readlink(device/driver))`): `nvidia`,
  `nouveau`, `amdgpu`, `i915`, `xe`.
- `detect_gpus()` passa a incluir `driver` e `pci_bus` (`basename(realpath(device))`, ex. `0000:01:00.0`) em cada item.
  Não mudar as chaves existentes (`card`, `vendor`, `pci_id`).
- Se a GPU NVIDIA usa `nouveau`, o app trata como "NVIDIA sem driver proprietário": opções de comando continuam,
  painel e coletor mostram "Driver proprietário NVIDIA não carregado (nouveau). Instale com `sudo ubuntu-drivers install`."

### 2.2 Leitura

```python
SMI = "nvidia-smi"
FIELDS = ["index", "name", "driver_version", "pci.bus_id", "pstate", "utilization.gpu", "utilization.memory",
          "clocks.gr", "clocks.mem", "clocks.max.gr", "clocks.max.mem", "memory.used", "memory.total",
          "temperature.gpu", "power.draw", "power.limit", "enforced.power.limit", "power.default_limit",
          "power.min_limit", "power.max_limit", "clocks.default_applications.graphics", "fan.speed",
          "<campo de motivos de throttle>"]
```

- **Potência (revisado após a fase 0):** no notebook, `power.limit` (limite pedido) vem `[N/A]` no CSV, embora o
  `-q` mostre 60 W. O limite em vigor é `enforced.power.limit` (o "Current Power Limit" do `-q`). Regras:
  `power_cap = enforced.power.limit`, ou `power.limit` se o primeiro vier `None`. **Não ler o `nvidia-smi -q`**
  (texto livre, frágil). `power.min_limit`, `power.default_limit` e `power.max_limit` vêm preenchidos no notebook
  (5/60/75 W) e alimentam o campo de limite da UI.

- **Motivos de throttle:** drivers novos chamam o campo `clocks_event_reasons.active`; antigos,
  `clocks_throttle_reasons.active`. Escolher pelo `--help-query-gpu` (fixture `smi_help_query.txt`), uma vez por
  execução, com cache. Mesma regra para qualquer campo que a fixture mostrar ausente: remover da consulta em vez de falhar.
- `available()` → `shutil.which("nvidia-smi")` e o driver `nvidia` carregado (`/proc/driver/nvidia/version` existe).
- `parse_query(line, fields)` → dict com int/float/None. `[N/A]`, `[Not Supported]`, `N/A` e vazio viram `None`
  (comum em notebook para `power.draw`, `fan.speed`, limites de potência).
- `decode_reasons(mask)` → lista de nomes legíveis. Bits (doc do NVML, `nvmlClocksEventReasons`):

  | Bit | Nome | Texto |
  |---|---|---|
  | 0x1 | GpuIdle | ociosa |
  | 0x2 | ApplicationsClocksSetting | clock de aplicação |
  | 0x4 | SwPowerCap | limite de potência |
  | 0x8 | HwSlowdown | slowdown de hardware |
  | 0x10 | SyncBoost | sync boost |
  | 0x20 | SwThermalSlowdown | térmico (software) |
  | 0x40 | HwThermalSlowdown | térmico (hardware) |
  | 0x80 | HwPowerBrakeSlowdown | freio de potência |
  | 0x100 | DisplayClockSetting | clock do display |

  Confirmar o formato do valor (hex `0x0000000000000004`) na fixture.
- `read_stats(index=0)` → mesma forma de dict usada pelo `AmdPanel` quando fizer sentido
  (`busy`, `sclk`, `mclk`, `vram_used`, `vram_total` em bytes, `temps`, `power`, `power_cap`, `fan`), mais
  `pstate`, `reasons`, `power_limits` (min/default/max), `driver`, `name`. Bloqueante: chamar em thread.
- `driver_version()` lê `/proc/driver/nvidia/version` (sem subprocess).
- `modeset()` → `(valor, origem)`, com `valor` em `True/False/None`. **Revisado após a fase 0:** o arquivo
  `/sys/module/nvidia_drm/parameters/modeset` não é legível sem root no driver 580. Não usar o helper root para isso
  (pediria senha só para ler). Ordem de decisão, parando na primeira que responder:
  1. o arquivo do sysfs, se for legível (`Y`/`N`) → origem `"sysfs"`;
  2. `nvidia-drm.modeset=` ou `nvidia_drm.modeset=` em `/proc/cmdline` (a linha de comando do kernel vence o
     modprobe.d) → origem `"cmdline"`;
  3. `options nvidia-drm modeset=` / `options nvidia_drm modeset=` nos `*.conf` de `/etc/modprobe.d/`,
     `/run/modprobe.d/`, `/usr/lib/modprobe.d/` e `/lib/modprobe.d/` (o último lido vence; ignorar linhas com `#`)
     → origem `"modprobe.d"`;
  4. driver ≥ 560 → `True`, origem `"padrão do driver"` (a partir do 560 o padrão do `modeset` passou a ser 1);
  5. senão `None`, origem `"desconhecido"`.
  O aviso de "modeset desligado" só aparece com `False`; com `None`, a UI mostra "não verificado" sem aviso.
  Testes com arquivos falsos para cada caminho (passar as raízes como parâmetro, como o `drm_root`).
- `runtime_suspended(pci_bus)` → `True` se `power/runtime_status` for `suspended`. **Não chamar `nvidia-smi` quando
  for `True`** (acordaria a dGPU); nesse caso devolver `{"suspended": True}`. Ler o `runtime_status` não acorda a
  placa. **Revisado após a fase 0:** em nenhuma coleta a dGPU estava suspensa (inclusive em on-demand ociosa, P8,
  ~1,5 W), então o teste usa uma fixture sintética (`runtime_status: suspended`). A proteção continua: não custa
  nada e vale para máquinas em que o RTD3 funciona.

### 2.3 Escrita (via helper, fase 3)

- `lock_clocks(min_mhz, max_mhz)`, `reset_clocks()`, `set_power_limit(watts)`, todos via `run_helper` (mesma
  função do `amd.py`; mover `run_helper`/`helper_available`/`HELPER` para `gpm/gpu/helper.py` e importar dos dois).
- `GAME_LOCK` = travar o clock gráfico entre o clock base e o máximo (`clocks.max.gr`), o equivalente ao nível
  `high` da AMD: a GPU nunca cai abaixo do clock base durante o jogo, mas continua livre para subir.
  **Revisado após a coleta extra:** o mínimo é `clocks.default_applications.graphics` (clock base, vem no mesmo
  CSV) **quando vier preenchido** (esperado em placas de desktop). No notebook ele vem `[N/A]`, e a lista de clocks
  suportados vai até 210 MHz mesmo com a memória no máximo, então não há um clock base que dê para deduzir. Nesse
  caso, **não inventar um mínimo** (nada de porcentagem do máximo):
  - a UI mostra um combo "Clock mínimo no modo jogo" preenchido com os clocks gráficos suportados no maior clock
    de memória (`nvidia-smi --query-supported-clocks=mem,gr --format=csv,noheader,nounits`, parser
    `parse_supported_clocks()` em `nvidia.py`, testado com `notebook4050-extra/*/supported_clocks.csv`);
  - o combo começa vazio e "NVIDIA modo jogo" fica desabilitado até o usuário escolher, com o tooltip: "Escolha um
    valor perto do clock que a GPU atinge em jogo (veja a linha da GPU no Diagnóstico). O driver não informa o
    clock base desta placa.";
  - a escolha fica salva em `machine_state.json` (`nvidia_game_min_clock`).
  Se o mínimo for maior ou igual ao máximo, a ação fica desabilitada.

### 2.4 Testes (`tests/test_nvidia.py`)

Parser contra todas as fixtures da fase 0: valores numéricos, `[N/A]` → `None`, motivos decodificados, escolha do
campo de throttle, `nouveau` detectado, `runtime_suspended`.

---

## 3. Fase 2: Diagnóstico

### 3.1 Coletor `gpm/diag/collectors/gpu_nvidia.py`

- `src = "gpu"` (o mesmo do AMD, para o `correlate.py` e a aba continuarem funcionando).
- Um **processo contínuo** `nvidia-smi --query-gpu=<campos> --format=csv,noheader,nounits -lms <gpu_interval*1000> -i <index>`
  aberto no `setup()`; `tick()` lê uma linha (bloqueia até a próxima amostra; `interval = 0`); `teardown()` mata o
  processo. Não chamar `nvidia-smi` a cada tick (custo de CPU).
- Amostra com as **mesmas chaves do AMD**: `busy`, `sclk`, `mclk`, `vram_used_mb`, `vram_total_mb`, `power_w`,
  mais `gpu_temp_c`, `pstate`, `reasons` (lista). Sem `gtt_mb` (não existe na NVIDIA).
- Avisos (mesma API `self.warn`):
  - `clock`: GPU ≥ 90% e `sclk` < 60% do pico visto (igual ao AMD), incluindo os motivos ativos no texto.
  - `powercap`: motivo `SwPowerCap` ou `HwPowerBrakeSlowdown` ativo (cooldown 30 s).
  - `temp`: motivo térmico ativo **ou** `gpu_temp_c` > `th.nvidia_temp_c` (novo, padrão 87).
  - `vram`: igual ao AMD.
  - `pstate`: GPU ≥ 50% ocupada e `pstate` diferente de `P0` por mais de 2 s (clocks não subiram).
- Se o processo morrer, emitir aviso uma vez e encerrar o coletor (comportamento da base).

### 3.2 Escolha do coletor

- `DiagSession.default_collectors()` escolhe **um** coletor de GPU pelo fabricante ativo, recebido no `context`
  (`context["vendor"]`, que a `main.py` passa a fornecer a partir de `self.steam.vendor`):
  `amd` → `GpuAmdCollector`; `nvidia` ou `intel` (híbrido) → `GpuNvidiaCollector` se `nvidia.available()`;
  senão nenhum, com aviso `"sem coletor de GPU para <fabricante>"`.
- Sem `vendor` no contexto (testes), manter o comportamento atual.

### 3.3 Demais pontos

- `correlate.py`: a regra "GPU quente" passa a olhar `junction_c` **ou** `gpu_temp_c`; nova causa auxiliar
  "GPU limitada (potência/térmico)" quando houver aviso `powercap`/`temp` do coletor na janela do stutter
  (usar a categoria `gpu` existente).
- `diagnostics_tab.py`, linha periódica da GPU: mostrar só os campos presentes (`GTT` só se existir; `pstate` e
  temperatura se existirem).
- `snapshot.py`: se houver NVIDIA com driver proprietário, gravar `snap["nvidia"]` com driver, nome, pstate,
  limites de potência, `modeset`, `prime-select` e se a dGPU estava suspensa. Avisos novos em `snapshot_warnings`:
  - `nvidia-drm.modeset` desligado (necessário para Wayland e gamescope);
  - sessão Wayland com driver < 555 (sem explicit sync; flicker/stutter). **Confirmar** a versão mínima e a do
    Mutter na doc da NVIDIA/GNOME antes de escrever o texto; se não confirmar, não inclua o aviso;
  - limite de potência pedido abaixo do padrão (`power.limit < power.default_limit`), **só quando `power.limit`
    não for `None`**. Não comparar `enforced.power.limit` com o padrão: ele cai sozinho na bateria ou com calor, e
    isso não é configuração errada do usuário;
  - GPU NVIDIA usando `nouveau`.
- `config.py`: `nvidia_temp_c: float = 87.0`.
- Testes: coletor com um "processo" falso que devolve as linhas de `smi_loop.csv`; avisos disparando com linhas
  editadas da fixture (motivo de potência, temperatura alta, P8 com GPU ocupada).

---

## 4. Fase 3: helper root

- Renomear `helpers/gpm-amd-helper` → `helpers/gpm-helper` (instalado em `/usr/local/libexec/gpm-helper`).
  `install.sh` instala o novo e apaga `/usr/local/libexec/gpm-amd-helper` se existir. Atualizar `HELPER` e
  `deps.HELPER_PATH` (e o rótulo "Helper AMD do app" → "Helper root do app").
- Comandos novos (allowlist rígida, sem shell, `nvidia-smi` por caminho absoluto resolvido no próprio helper entre
  `/usr/bin/nvidia-smi` e `/usr/sbin/nvidia-smi`; se não existir, código 4):

  ```
  gpm-helper nvidia-lock-clocks <idx> <min_mhz> <max_mhz>   # nvidia-smi -i idx -lgc min,max
  gpm-helper nvidia-reset-clocks <idx>                      # nvidia-smi -i idx -rgc
  gpm-helper nvidia-power-limit <idx> <watts>               # nvidia-smi -i idx -pl watts
  ```

  Validação: `idx` 0–15; MHz inteiros 100–4000 com `min ≤ max`; watts inteiro 10–1000 (o `nvidia-smi` rejeita fora
  do intervalo real da placa; repassar a mensagem dele). Exigir que `/proc/driver/nvidia/version` exista (senão 3).
- Os comandos AMD e ntsync continuam idênticos. Testes do helper ganham os casos novos (inválidos → 2).
- Observação para a UI: `-lgc` existe da Volta em diante (RTX 2060 e 4050 suportam); em notebook o `-pl` costuma
  responder "not supported". A UI mostra a mensagem do `nvidia-smi` como veio.

---

## 5. Fase 4: aba Máquina, `NvidiaPanel`

Criar `gpm/tabs/nvidia_panel.py` no molde do `AmdPanel` e **remover de `machine_tab.py`** todo o código NVIDIA
(detecção por `nvidia-settings`, PowerMizer, VBlank, AllowFlipping, PRIME). O que continuar útil vai para o painel.

Layout:

1. **Estado** (rótulo selecionável): nome, driver, pstate, clock gráfico/memória, uso, VRAM, temperatura,
   potência/limite, motivos de throttle, `modeset`, sessão (Wayland/X11), `prime-select`.
   - Atualização automática a cada 1 s **só** se a dGPU não estiver suspensa e a aba Máquina estiver visível.
     Em híbrido com a dGPU suspensa: "dGPU em repouso (economia de energia)" e um botão "Ler agora".
2. **Ações (helper root)**: "NVIDIA modo jogo" (trava o clock, seção 2.3), "Restaurar NVIDIA" (`-rgc` e limite de
   potência anterior), campo + botão de limite de potência com o intervalo min–max no tooltip.
   Guardar os valores anteriores em `machine_state.json` como o AMD faz (`nvidia_previous`).
3. **X11 / nvidia-settings** (subseção recolhível): PowerMizer, SyncToVBlank, AllowFlipping, verificação de PRIME,
   com o comportamento da v1.8. **Em Wayland ficam desabilitados** com o texto "Só funciona em sessão X11
   (nvidia-settings usa a extensão NV-CONTROL)."
- Chaves antigas do `machine_state.json` (`nvidia_powermizer_previous`, `nvidia_gpu_target`,
  `nvidia_sync_to_vblank_previous`, `nvidia_allow_flipping_previous`) continuam lidas e gravadas com os mesmos nomes.
- `update_machine_vendor` passa a mostrar o `NvidiaPanel` para `nvidia` e `intel`.

---

## 6. Fase 5: Ferramentas e Kernel

### 6.1 `gpm/tools/deps.py`

- `Tool` ganha `vendors: frozenset = {"any"}`. A aba e a barra de aviso consideram só as ferramentas do fabricante
  ativo (as AMD deixam de aparecer como faltando numa máquina NVIDIA e vice-versa). Marcar como AMD: radeontop,
  CoreCtrl, LACT, amdgpu_top.
- Novas (NVIDIA):

  | id | Verificação | Instalação | Nível |
  |---|---|---|---|
  | `nvidia_driver` | `/proc/driver/nvidia/version` | sem apt fixo; nota: `sudo ubuntu-drivers install` e reiniciar | obrigatória |
  | `nvidia_smi` | `which nvidia-smi` | vem com o driver (nota) | recomendada |
  | `nvidia_settings` | `which nvidia-settings` | apt `nvidia-settings` | opcional (só X11) |
  | `nvidia_prime` | `which prime-select` | apt `nvidia-prime` | opcional (só híbrido) |
  | `nvtop` | `which nvtop` | apt `nvtop` | opcional (todas) |

  Confirmar com `apt-cache policy` no Ubuntu 24.04 os nomes `nvidia-settings`, `nvidia-prime` e `nvtop`.

### 6.2 `kernel_panel.py`

Para NVIDIA, linhas novas no checklist: `nvidia-drm.modeset=1` (ok/aviso, com o texto de como ativar:
`options nvidia-drm modeset=1` em `/etc/modprobe.d/` + `sudo update-initramfs -u`, **sem** o app editar nada),
driver proprietário carregado, versão do driver. Não mexer nas linhas existentes.

---

## 7. Fase 6: revisão das opções NVIDIA da aba Steam

Mesma regra da v2.0: **só entra o que estiver confirmado** na documentação oficial ou nos scripts do Proton
instalado (`proton` / `user_settings.sample.py` do GE e do CachyOS). Candidatas a verificar:

- `PROTON_ENABLE_NGX_UPDATER=1` (atualização do DLSS pelo Proton);
- variáveis de DLSS do dxvk-nvapi (`DXVK_NVAPI_DRS_*`, indicador e preset);
- `PROTON_DLSS_UPGRADE` / `PROTON_DLSS_INDICATOR` (GE/CachyOS, se existirem nos scripts);
- `__GL_SHADER_DISK_CACHE_PATH`.

Regras: opções novas começam **desligadas** (o teste de equivalência com a v1.8 tem que continuar passando);
`vendors=NV`; tooltip com o que faz e a fonte. Registrar no relatório o que foi descartado e por quê.

Seção gamescope: acrescentar ao tooltip de "Usar gamescope" que na NVIDIA ele exige `nvidia-drm.modeset=1`.

---

## 8. Plano de teste nas máquinas reais

### Notebook (principal)

Roteiro por sessão disponível (Wayland e, se houver, X11) e por modo PRIME:

1. Abrir o app com a dGPU ociosa e conferir que o painel não roda `nvidia-smi` quando `runtime_status` é
   `suspended`. Neste notebook a dGPU não chegou a suspender na fase 0; se continuar `active`, o teste vale só como
   "o app não quebra", e a proteção fica coberta pelo teste unitário.
2. "Ler agora", "NVIDIA modo jogo", "Restaurar NVIDIA" (pede senha). Conferir com `nvidia-smi -q -d CLOCK`.
3. Em X11: PowerMizer/VBlank/AllowFlipping como na v1.8. Em Wayland: desabilitados com o aviso.
4. Diagnóstico com jogo real, ~5 min: linha da GPU na aba, avisos, `summary.md` exportado.
5. Ferramentas: só itens NVIDIA/gerais aparecem; barra de aviso coerente.

### Desktop RTX 2060 por pen drive (opcional)

O live padrão do Ubuntu usa `nouveau`, onde quase nada deste plano funciona (o app deve mostrar o aviso da seção 2.1,
o que já é um teste). Para testar o driver proprietário sem instalar no disco, as opções são, da mais simples para a
mais trabalhosa (verificar disponibilidade na época do teste):

1. ISO de uma distro baseada em Ubuntu que já traga o driver NVIDIA no live (ex.: a ISO "NVIDIA" do Pop!_OS).
   Conferir se o desktop é GNOME/Mutter: se não for, a aba Monitores não vai funcionar e isso não é bug.
2. Instalar Ubuntu/Zorin **no próprio pen drive** como destino da instalação (pen drive ≥ 32 GB, USB 3), instalar o
   driver e rodar o app ali.

No live: `git clone` do repositório, `./install.sh` (o `sudo` do live não pede senha) e `python3 app.py`.
Rodar também o `scripts/collect-nvidia.sh` e trazer as fixtures (desktop sem PRIME, Turing).

---

## 9. Critérios de pronto

- Todos os testes existentes passam sem mudança de expectativa (AMD e equivalência v1.8 intactos).
- Parsers testados contra fixtures **reais** do notebook (e do desktop, se coletadas).
- Nenhuma consulta à dGPU com ela suspensa (teste unitário do `runtime_suspended` + verificação manual).
- Nada de `nvidia-settings` executado em sessão Wayland.
- `README.md` atualizado (tabela de abas e requisitos NVIDIA) e `docs/RELATORIO-v2.1.md` no formato do da v2.0:
  o que foi feito, decisões tomadas, o que ficou de fora e pendências de teste.

## 10. Fora de escopo

- NVML via `ctypes` (o `nvidia-smi` cobre o necessário; reavaliar se o custo de CPU do coletor passar de 1%).
- Overclock/undervolt NVIDIA (offsets de clock), curva de fan, GreenWithEnvy.
- Instalar ou trocar o driver NVIDIA pelo app.
- Editar GRUB/modprobe pelo app (só orientar).
- Intel como GPU de jogo (o "Intel híbrido" continua significando Intel + NVIDIA).
