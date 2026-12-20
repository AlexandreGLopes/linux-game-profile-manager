# Game Profile Manager v2.0: plano de implementação

> Destinatário: o Sonnet (implementador). Este documento é a especificação. Se surgir uma decisão de
> arquitetura que ele não cobre, **pare e devolva a dúvida** em vez de decidir.

## 0. Contexto

- Projeto: `~/Documents/linux-game-profile-manager/`. Arquivo atual: `app.py` (= `app v1.8.py`, 2391 linhas,
  GTK 3 via PyGObject, uma única classe `App`). O `install.sh` copia só o `app.py` para
  `~/.local/share/game-profile-manager/`.
- Perfis salvos em `~/.config/game-profile-manager/profiles/*.json` (há 4 perfis reais do usuário,
  que **precisam continuar carregando**). O estado da máquina fica em `~/.config/game-profile-manager/machine_state.json`.
- O usuário versiona copiando o arquivo (`app vX.Y.py`). Antes de começar, copie o `app.py` para `app v1.8-backup.py`
  se ainda não existir. Sugira ao usuário um `git init`, mas não o faça sem pedir.

### Máquina atual (medido em 2026-12-20)

| Item | Valor |
|---|---|
| Distro | Zorin OS 18.2 (base Ubuntu 24.04), GNOME Shell 46, **sessão Wayland** |
| Kernel | 7.0.0-44-generic |
| GPU | AMD RX 9060 XT (PCI `0x1002:0x7590`, gfx1200 / RDNA4), `card1`, 16 GB VRAM |
| Driver | Mesa 25.2.8 (radeonsi + RADV) |
| CPU | Ryzen 5 5500X3D, governor `performance` |
| Monitores | `DP-2` AOC 2460G4 (principal, x=1366) **atualmente em 1920x1080@60, mas suporta 144 Hz**; `HDMI-1` LG 19" (1366x768, x=0, y=129, à esquerda) |
| Layout Mutter | `layout-mode = 2` (physical), sem `experimental-features` (VRR desligado) |
| Proton instalado | `GE-Proton10-34`, `proton-cachyos-11.0` |
| ntsync | o módulo existe (`ntsync.ko.zst`), mas **não está carregado** (`/dev/ntsync` não existe) |
| Swap | nenhum swap ativo, `swappiness=100` |
| Ferramentas presentes | xrandr, mangohud 0.8.3, gamemode 1.8.1, powerprofilesctl, vulkaninfo, glxinfo, perf, bpftrace, trace-cmd, sysstat, nvtop, lm-sensors, pciutils, pkexec, gdbus |
| Ausentes | radeontop, corectrl, lact, amdgpu_top, gamescope (sem pacote apt no 24.04) |
| Grupos do usuário | inclui `adm`, então `journalctl -k -f` funciona sem root |

**Por que o "desligar monitor" falha hoje:** o código chama `xrandr`, que no Wayland só fala com o
XWayland e não controla as saídas reais. Além disso, os nomes fixos `DP-0`/`HDMI-0` eram da NVIDIA; na
AMD os conectores são `DP-2`/`HDMI-1`.

---

## 1. Arquitetura alvo

Transformar o arquivo único em um pacote. Sem dependências novas de Python: só stdlib + PyGObject
(Gtk 3, Gio, GLib, cairo via `Gdk`/`cairo` do python3-gi-cairo, que vem com o python3-gi do Ubuntu;
confira com `python3 -c "import cairo"` e, se faltar, adicione `python3-gi-cairo` ao install.sh e ao verificador de ferramentas).

```
linux-game-profile-manager/
  app.py                      # ponto de entrada fino: from gpm.main import main; main()
  gpm/
    __init__.py
    main.py                   # Gtk.Window, Notebook com as abas, status bar
    paths.py                  # config_dir, profiles_dir, sessions_dir, state file
    state.py                  # load/save machine_state.json
    hardware.py               # detecção de GPU (vendor, card path, nome), sessão (wayland/x11, desktop)
    ui/
      widgets.py              # Section (Expander), helpers de botão/label, OptionWidget
    options/
      registry.py             # definição DECLARATIVA de todas as opções de launch (seção 2)
      command.py              # gera a string de launch options a partir do registro + valores
      profiles.py             # salvar/carregar/migrar perfis
    tabs/
      steam_tab.py            # aba "Steam" gerada a partir do registro
      machine_tab.py          # energia/performance (AMD e NVIDIA separados)
      monitors_tab.py         # diagrama de monitores
      diagnostics_tab.py      # log em tempo real de stutter
      tools_tab.py            # verificação e instalação de dependências
    display/
      base.py                 # dataclasses Monitor/Mode + interface DisplayBackend
      mutter.py               # GNOME (Wayland e X11) via D-Bus
      xrandr.py               # X11 não-GNOME (reaproveita o código atual)
      detect.py               # escolhe o backend
    gpu/
      amd.py                  # sysfs amdgpu: leitura + escrita via helper pkexec
      nvidia.py               # código NVIDIA atual movido para cá (sem mudar comportamento)
    diag/
      session.py              # orquestra coletores, fila de eventos, gravação em disco
      collectors/*.py         # um arquivo por coletor (seção 5)
      frametimes.py           # parser do CSV do MangoHud + detecção de stutter
      correlate.py            # liga cada stutter aos eventos próximos
      rules.py                # heurísticas -> dicas em português
      report.py               # summary.md + export .zip
    tools/
      deps.py                 # catálogo de ferramentas + verificação + instalação
  helpers/
    gpm-amd-helper            # script root mínimo (seção 3.3)
  tests/
    fixtures/                 # saídas reais capturadas desta máquina
    test_*.py                 # unittest (stdlib), sem GTK
  install.sh
```

Regras gerais:
- **Nada bloqueante na thread do GTK.** Subprocessos longos e coletores rodam em `threading.Thread`;
  a comunicação volta à UI por `GLib.idle_add` ou por uma `queue.Queue` drenada com `GLib.timeout_add`.
- A lógica pura (gerar comando, migrar perfil, normalizar layout de monitores, parsear CSV, detectar stutter,
  regras) não importa Gtk e tem teste em `tests/`.
- Textos da UI em português, como hoje.
- O `install.sh` passa a copiar `app.py` + `gpm/` + `helpers/`, e instala o helper root (seção 3.3).

---

## 2. Aba Steam: opções separadas por fabricante e em seções recolhíveis

### 2.1 Registro declarativo de opções

Hoje cada opção existe em quatro lugares (widget, `generate`, `collect_profile`, `apply_profile`).
Substituir por um registro único em `options/registry.py`:

```python
@dataclass
class Option:
    key: str            # chave no JSON do perfil; MANTER as chaves atuais (ex.: "gl_max_frames")
    label: str
    tooltip: str
    section: str        # id da seção (ver 2.2)
    vendors: set[str]   # {"amd","nvidia","intel","any"}
    kind: str           # "flag" | "choice" | "text" | "int"
    emit: Callable[[value], list[str]]  # env vars / tokens gerados; [] = nada
    default: Any        # default para perfil novo
    defaults_by_vendor: dict[str, Any] = {}  # sobrescreve default por fabricante
    choices: list[tuple[id, label]] | None = None
    group: str | None = None   # opções mutuamente exclusivas (ex.: present mode)
    risk: str = "safe"         # "safe" | "experimental" | "debug" -> badge na UI
    requires: str | None = None  # "proton-ge", "mesa>=25.1" etc. -> aviso no tooltip
```

A UI, o `collect`, o `apply` e o `generate` iteram sobre o registro. Os casos especiais atuais
(`MANGOHUD_CONFIG` montado de várias flags, `VKD3D_CONFIG` concatenado, wrappers `gamemoderun`) viram
**opções-filhas** com `emit_to="MANGOHUD_CONFIG"` / `"VKD3D_CONFIG"` / `"wrapper"`, e o `command.py`
agrega. A ordem final do comando continua: `ENV... wrappers... %command%`.

Critério: para cada um dos 4 perfis existentes, o comando gerado pela v2 com vendor `nvidia` deve ser
**idêntico** ao da v1.8 (teste automático: gerar com a v1.8 importando a classe antiga não é viável;
então capture antes, com a v1.8, o comando de cada perfil em `tests/fixtures/v18_commands.json`
e compare).

### 2.2 Fabricante ativo

- No topo da aba Steam: `Gtk.ComboBoxText` "GPU alvo": **Auto (detectado: AMD Radeon RX 9060 XT)** / AMD / NVIDIA / Intel híbrido.
- Detecção em `hardware.py`: varrer `/sys/class/drm/card*/device/vendor` (`0x1002` AMD, `0x10de` NVIDIA, `0x8086` Intel);
  nome amigável via `glxinfo -B` ou `vulkaninfo --summary` (com timeout de 3 s, em thread).
- O fabricante é **da máquina**, não do perfil: fica salvo em `machine_state.json` (`"gpu_vendor"`).
- Seções de outro fabricante ficam **ocultas** (com um toggle "Mostrar opções de outros fabricantes", que as mostra desabilitadas).
  O `generate` **só emite** opções do fabricante ativo + `any`. Os valores ocultos continuam salvos no perfil.
- Se o perfil carregado tiver opções marcadas que não serão emitidas, mostrar na status bar:
  "Perfil tem 7 opções NVIDIA ignoradas (GPU ativa: AMD)".

### 2.3 Seções (Gtk.Expander)

Cada seção é um `Gtk.Expander` com título em negrito e um contador "(3 ativas)" atualizado ao vivo.
Estado aberto/fechado de cada seção salvo em `machine_state.json` (`"expanded_sections"`).
Botões no topo: **Expandir tudo / Recolher tudo**. Subseções também são Expanders (indentados).

Ordem:
1. **Perfil**: igual a hoje (sempre aberta, fora de Expander).
2. **GPU AMD (RADV / radeonsi)**: nova, ver 2.4.
3. **GPU NVIDIA**: subseções "PRIME / híbrido" (prime, glx vendor, `VK_LAYER_NV_optimus`) e
   "Driver / cache / VSync" (todos os `__GL_*`), mais `PROTON_NVIDIA_LIBS_NO_32BIT`, `PROTON_ENABLE_NVAPI`, `DXVK_ENABLE_NVAPI`.
4. **Intel híbrido**: o que hoje é "Intel / Mesa / VBlank", com o texto explicativo atual.
5. **Mesa / Vulkan (AMD e Intel)**: opções Mesa comuns, ver 2.4.
6. **MangoHud**: subseções Overlay, Sensores, Métricas de FPS, Limitador, **Logging (novo, ver 2.5)**.
   `gpu_list` com default `0` na AMD (GPU única) e `1` na NVIDIA híbrida.
7. **Proton / Wine**: `PROTON_USE_NTSYNC`, `PROTON_VKD3D_HEAP`, `PROTON_USE_SECCOMP`, e as novas da 2.4.
8. **DXVK (DX9-11)**: as atuais + as novas.
9. **VKD3D-Proton (DX12)**: subseções "Básico", "Present mode / FPS", "VKD3D_CONFIG", "Avançado / debug"
   (as entradas de texto avançadas ficam aqui, recolhidas por padrão). `force_static_cbv` passa a ser `vendors={"nvidia"}`.
10. **Sistema / wrappers**: `gamemoderun` e as novas da 2.4.

### 2.4 Opções novas

**Antes de implementar cada linha marcada com "verificar", confirme o nome e o efeito na documentação
oficial atual** (Mesa: docs.mesa3d.org/envvars.html; Proton: README do ValveSoftware/Proton e do
GloriousEggroll/proton-ge-custom; DXVK: README e dxvk.conf; MangoHud: `/usr/share/doc/mangohud/MangoHud.conf.example`).
Se não existir ou tiver mudado, **não** invente: deixe de fora e liste no relatório final.

| Seção | Opção | Tipo | Risco | Observação |
|---|---|---|---|---|
| Mesa/Vulkan | `MESA_VK_WSI_PRESENT_MODE` | choice: não forçar / immediate / mailbox / fifo / relaxed | safe | substitui a flag atual "immediate" (migrar: `mesa_vk_immediate=true` vira `immediate`) |
| Mesa/Vulkan | `vblank_mode=0` | flag | safe | move da seção Intel para cá (OpenGL radeonsi também respeita) |
| Mesa/Vulkan | `mesa_glthread=true` | flag | safe | equivalente AMD do `__GL_THREADED_OPTIMIZATIONS` (só OpenGL) |
| Mesa/Vulkan | `MESA_SHADER_CACHE_MAX_SIZE` | text (default sugerido `10G`) | safe | cache de shader cheio = recompilação = stutter |
| Mesa/Vulkan | `MESA_SHADER_CACHE_DIR` | text | safe | |
| AMD | `RADV_PERFTEST` | multi-flag (checkboxes concatenadas por vírgula) | experimental | verificar a lista válida no Mesa 25.2 (ex.: `sam`, `transfer_queue`, `video_decode`); não incluir flags que já são padrão |
| AMD | `RADV_DEBUG` | multi-flag | debug | só para diagnóstico (ex.: `nodcc`, `nohiz`, `nocache`); badge "debug" |
| AMD | `RADV_FORCE_VRS` | choice: não / 2x2 / 2x1 / 1x2 | experimental | ganha FPS e piora a qualidade da imagem; verificar |
| AMD | `AMD_VULKAN_ICD=RADV` | flag | safe | só faz diferença se o AMDVLK estiver instalado; mostrar aviso se não estiver |
| AMD | Anti-Lag (camada Vulkan do Mesa) | flag | experimental | verificar o nome da variável na versão do Mesa instalada |
| AMD | `PROTON_FSR4_UPGRADE=1` | flag | experimental | requires `proton-ge`/cachyos; RDNA4 suporta FSR4; verificar |
| Proton | `PROTON_ENABLE_WAYLAND=1` | flag | experimental | driver Wayland nativo do Wine (Proton 10+/GE); pode melhorar o frame pacing no Wayland; verificar |
| Proton | `PROTON_ENABLE_HDR=1` | flag | experimental | exige Wayland nativo; verificar |
| Proton | `PROTON_LOG=1` | flag | debug | usado pela aba Diagnóstico (gera `~/steam-<appid>.log`) |
| Proton | `PROTON_USE_NTSYNC=1` | (já existe) | safe | tooltip: "só funciona com /dev/ntsync". A aba Diagnóstico e a aba Ferramentas avisam se o módulo não está carregado |
| DXVK | `DXVK_FRAME_RATE` | int | safe | limitador interno do DXVK |
| DXVK | `DXVK_HUD` | text (ex.: `compiler`) | debug | `compiler` mostra na tela quando está compilando shader, ótimo para provar stutter de shader |
| DXVK | `DXVK_ASYNC` / `DXVK_STATE_CACHE` | (já existem) | | atualizar tooltips: DXVK 2.x usa GPL e ignora `DXVK_ASYNC` fora de forks (GE mantém); `DXVK_STATE_CACHE` foi removido no DXVK 2.x. Verificar |
| VKD3D | `VKD3D_CONFIG` | (já existe) | | verificar se há flags novas relevantes para RDNA4 |
| Sistema | `game-performance` / `gamescope` | wrapper | experimental | o gamescope não tem pacote no 24.04: listar na aba Ferramentas como "opcional, instalação manual" e só habilitar a opção se o binário existir |

Defaults por fabricante (`set_defaults` vira `defaults_by_vendor`):
- **AMD**: MangoHud como hoje (com `gpu_list=0`), gamemode, `PROTON_USE_NTSYNC`, `MESA_SHADER_CACHE_MAX_SIZE=10G`, `VKD3D_DEBUG=none`. **Nenhum** `__GL_*`.
- **NVIDIA**: exatamente os defaults atuais.

### 2.5 MangoHud logging (base da aba Diagnóstico)

Subseção "Logging (para diagnóstico de stutter)" com:
- `output_folder=` (default `~/.local/share/game-profile-manager/mangologs`; criar a pasta),
- `log_interval=0` (todo frame), `autostart_log=` (segundos; default `1`), `log_duration=` (vazio = até parar),
- `toggle_logging=` (default `Shift_L+F2`), `log_versioning`.
- Botão **"Preparar para diagnóstico"**: liga o MangoHud + essas opções com os valores padrão, regenera o comando e mostra o aviso
  "Cole o novo comando na Steam antes de abrir o jogo".

Confira os nomes exatos no `MangoHud.conf.example` local (linhas ~397-419 na 0.8.3).

---

## 3. Aba Máquina: energia/performance separada por fabricante

### 3.1 Estrutura
Expanders: **AMD** (visível com vendor AMD), **NVIDIA** (o código atual movido para `gpu/nvidia.py`, sem mudança de comportamento),
**Sistema** (powerprofilesctl, igual a hoje), e o novo **Kernel / sistema para jogos** (3.4).
A seção de monitores sai desta aba e vira a aba própria (seção 4).

### 3.2 AMD (sysfs `/sys/class/drm/cardN/device/`, com N detectado e não fixo)
Exibir em tempo real (refresh de 1 s só enquanto a aba estiver visível): nível DPM, perfil de energia ativo, clock SCLK/MCLK atual
(linha com `*` de `pp_dpm_sclk`/`pp_dpm_mclk`), `gpu_busy_percent`, VRAM usada/total (`mem_info_vram_used/total`),
GTT usada, temperaturas (`hwmon*/temp{1,2,3}_input` com os labels edge/junction/mem), `power1_average`, fan.

Ações (cada uma salva o valor anterior em `machine_state.json` e tem botão "Restaurar", seguindo o padrão NVIDIA atual):
- **Nível de performance**: `power_dpm_force_performance_level`, com combo `auto` / `high` / `profile_peak` / `manual`.
- **Perfil de energia da GPU**: `pp_power_profile_mode`. Ler a tabela (formato acima: índice + nome, `*` marca o ativo)
  e oferecer combo por nome (`3D_FULL_SCREEN`, `WINDOW_3D`, `VR`, `COMPUTE`...). Escrever o **índice**.
  Observação: em alguns kernels o perfil só "pega" com o nível em `manual`; tratar e informar.
- Botão combinado **"AMD modo jogo"**: `high` + `3D_FULL_SCREEN` com **um único** prompt de senha.

### 3.3 Escrita como root: `helpers/gpm-amd-helper`
- Script Python ou sh instalado pelo `install.sh` em `/usr/local/libexec/gpm-amd-helper` (dono root, 0755).
- Uso: `pkexec /usr/local/libexec/gpm-amd-helper set <card> <attr> <value> [<attr> <value>...]` e `modprobe-ntsync`.
- **Allowlist rígida:** `card` casa `^card[0-9]+$`, `attr` ∈ {`power_dpm_force_performance_level`, `pp_power_profile_mode`},
  valores validados por attr (níveis conhecidos; índice inteiro 0-15). Qualquer outra coisa sai com código 2.
- Uma política polkit **não** é necessária (pkexec pede senha de admin). Não usar `sudo` nem `sh -c` com interpolação.
- Se o helper não estiver instalado, desabilitar os botões com o tooltip "Rode o install.sh".

### 3.4 Kernel / sistema para jogos (só leitura + ações pontuais)
Checklist com ícone ok/aviso e botão de ação quando houver:
- `/dev/ntsync` existe? Se não: botão "Carregar ntsync" (helper `modprobe ntsync`) + checkbox "carregar no boot"
  (helper grava `/etc/modules-load.d/ntsync.conf` com o conteúdo `ntsync`).
- Monitor principal na maior taxa suportada? (vem do backend de display; **hoje o DP-2 está em 60 Hz e suporta 144**).
- VRR (GNOME 46: `gsettings get org.gnome.mutter experimental-features` contém `variable-refresh-rate`?): mostrar o estado e explicar;
  botão para adicionar a flag (sem root, `gsettings set`), avisando que exige logout.
- Governor da CPU, EPP, perfil do powerprofilesctl, THP (`/sys/kernel/mm/transparent_hugepage/enabled` e `defrag`), swappiness, swap/zram presente.
- Resizable BAR: inferir pelo `vulkaninfo` (heap DEVICE_LOCAL+HOST_VISIBLE ≈ tamanho da VRAM => ReBAR ligado).

---

## 4. Aba Monitores: diagrama + liga/desliga (Wayland e X11)

### 4.1 Backends (`display/`)

```python
@dataclass
class Mode: id: str; width: int; height: int; refresh: float; preferred: bool; current: bool; scales: list[float]
@dataclass
class Monitor:
    connector: str; vendor: str; product: str; serial: str; display_name: str
    enabled: bool; primary: bool; x: int; y: int; scale: float; transform: int
    modes: list[Mode]; current_mode: Mode | None
class DisplayBackend(Protocol):
    name: str
    def list_monitors(self) -> list[Monitor]: ...
    def apply(self, layout: list[Monitor], persistent: bool) -> None: ...   # levanta DisplayError com mensagem legível
    def subscribe_changes(self, callback) -> None: ...
```

**`MutterBackend`** (GNOME Wayland **e** GNOME X11; é o que vale nesta máquina):
- `Gio.DBusProxy` em `org.gnome.Mutter.DisplayConfig`, objeto `/org/gnome/Mutter/DisplayConfig`.
- `GetCurrentState()` → `(u serial, a((ssss)a(siiddada{sv})a{sv}) monitors, a(iiduba(ssss)a{sv}) logical_monitors, a{sv} properties)`.
  Os modos têm props `is-current`/`is-preferred`; os logical monitors têm `(x, y, scale, transform, primary, [monitor specs])`.
  Um monitor conectado que não aparece em nenhum logical monitor está **desligado**.
- `ApplyMonitorsConfig(u serial, u method, a(iiduba(ssa{sv})) logical_monitors, a{sv} properties)`, com method `0`=verify,
  `1`=temporary, `2`=persistent. **Sempre chamar `verify` antes**; aplicar com `1` por padrão (volta ao normal no próximo login,
  o que é mais seguro) e um checkbox "Salvar permanentemente" usa `2`. Repassar `layout-mode` em properties quando
  `supports-changing-layout-mode` existir.
- Desligar = reenviar a configuração **sem** aquele monitor. Ligar = incluí-lo com o modo e a posição **salvos antes de desligar**
  (`machine_state.json["monitor_layouts"][connector+serial] = {x, y, scale, transform, mode_id, primary}`); se não houver nada salvo,
  usar o modo preferido, encostado à esquerda do principal.
- **Normalizar o layout** antes de aplicar: o Mutter rejeita monitores sobrepostos ou não adjacentes. Ao remover o HDMI-1 (x=0),
  o DP-2 precisa ir para x=0. Implementar `normalize_layout()` puro: desloca para min x/y = 0 e, ao religar, encaixa o monitor na borda salva.
- Se desligar o primário, promover outro a primário. **Nunca permitir desligar o último monitor ativo** (botão desabilitado).
- Assinar o sinal `MonitorsChanged` para redesenhar.

**`XrandrBackend`**: o código atual (`--output X --off` / `--auto --left-of`), generalizado para a interface.
Parsear `xrandr --query` inclusive os modos e o `*` do modo atual.

**`detect.py`**: se o nome `org.gnome.Mutter.DisplayConfig` existe no barramento de sessão, usar Mutter; senão, se
`XDG_SESSION_TYPE=x11`, xrandr; senão (KDE/wlroots Wayland) mostrar "Compositor não suportado ainda: <nome>" com a dica
`kscreen-doctor` / `wlr-randr`. **Não implementar** KDE/wlroots agora: deixar a interface pronta.

### 4.2 UI

```
┌───────────────────────── Monitores (backend: GNOME/Mutter · Wayland) ─────────────────────────┐
│                                                                                               │
│   ┌──────────────┐┌───────────────────────────┐                                               │
│   │   HDMI-1     ││          DP-2  ★          │       ★ = principal                           │
│   │   LG 19"     ││       AOC 2460G4          │       retângulo cinza tracejado = desligado   │
│   │ 1366x768@60  ││     1920x1080 @ 60 Hz ⚠   │       ⚠ = abaixo da taxa máxima (144 Hz)      │
│   └──────────────┘│                           │                                               │
│                   └───────────────────────────┘                                               │
│   [ ● Ligado  ]       [ ● Ligado ]  [Hz: 144 ▾]                                              │
│                                                                                               │
│  [Atualizar]  [Modo jogo: só o principal]  [Restaurar todos]   ☐ Salvar permanentemente       │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

- `Gtk.DrawingArea` + cairo. Escala proporcional às coordenadas lógicas, centralizada, com margem.
  Monitor ligado: retângulo preenchido, conector em negrito, nome, `WxH @ Hz`, ★ se primário.
  Desligado: desenhado na posição salva, cinza e tracejado.
- Abaixo do diagrama, um controle por monitor, **alinhado horizontalmente ao centro do retângulo** correspondente
  (calcular as posições no mesmo `allocate`; um `Gtk.Fixed` ou `Gtk.Overlay` sobre a área de baixo resolve):
  `Gtk.Switch` liga/desliga + combo de taxa de atualização (modos com a mesma resolução do atual, ordenados desc).
  Trocar a taxa também usa `ApplyMonitorsConfig`.
- **Hz atual sempre visível:** abaixo de cada monitor, um label "Agora: 60 Hz · máx. 144 Hz", lido do modo `is-current` e
  atualizado pelo sinal `MonitorsChanged` (assim reflete também mudanças feitas pelas Configurações do GNOME ou pelo jogo).
  Se o atual for menor que o máximo da mesma resolução: o label fica laranja, com o ícone ⚠ e o botão "Usar 144 Hz".
  Mostrar também o estado do VRR quando o Mutter expuser isso (propriedades do monitor/modo; no GNOME 46 depende da flag experimental, ver 3.4).
- O combo de Hz lista os valores arredondados para exibição ("143.9 Hz", "144 Hz"), mas aplica o `mode_id` exato.
- Clique em um retângulo = seleciona; botão "Definir como principal".
- **Modo jogo**: desliga todos menos o principal (guardando os layouts) e coloca o principal na maior taxa disponível; **Restaurar todos** desfaz.
- Depois de qualquer apply, reler o estado e mostrar o resultado real na status bar (não presumir sucesso).
- Os campos antigos `primary_monitor`/`secondary_monitor`/`monitor_position` dos perfis ficam ignorados (sem erro).

Critérios de aceite (testar manualmente nesta máquina, sessão Wayland):
1. O diagrama mostra o HDMI-1 à esquerda e o DP-2 à direita, como nas Configurações do GNOME.
2. Desligar o HDMI-1 → a tela some e o DP-2 continua funcionando; religar → volta à esquerda, com o mesmo y=129.
3. Mudar o DP-2 para 144 Hz funciona, e as Configurações do GNOME mostram 144. Mudar pelas Configurações do GNOME
   atualiza o label "Agora: … Hz" do app sem precisar clicar em Atualizar.
4. Não é possível desligar o único monitor ativo.
5. Testes unitários de `normalize_layout` e do parser de `GetCurrentState` (fixture: salvar a saída real em `tests/fixtures/mutter_state.txt` e
   também a versão parseada via `Gio` em JSON).

---

## 5. Aba Diagnóstico: log de stutter em tempo real

Objetivo: o usuário clica **Iniciar gravação**, abre o jogo, joga, e o app registra tudo o que acontece na máquina.
Cada stutter detectado é **correlacionado** com o que estava acontecendo naquele instante. Dá para exportar a qualquer
momento, com a gravação ainda rodando.

### 5.1 UI

```
[● Iniciar gravação] [■ Parar] [⇩ Exportar...] [Marcar momento (F9)]    Sessão: 00:12:41  Stutters: 23
Tela: DP-2 144 Hz ✓   HDMI-1 desligado        (vem do coletor j2; laranja com ⚠ se abaixo do máximo)
Processo do jogo: [auto: eldenring.exe (pid 41233) ▾]   Filtro: [Tudo ▾]  ☐ Só avisos
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ 21:04:10.512 STUTTER  48.3 ms (mediana 6.9 ms, 7.0x)                                 │
│              ↳ no mesmo instante: IO leitura 212 MB/s, major faults +3.1k,           │
│                fossilize_replay 95% CPU                                              │
│ 21:04:11.000 GPU      sclk 2810 MHz  busy 97%  VRAM 14.1/16 GB  GTT 1.2 GB (+300 MB) │
│ 21:04:12.300 KERNEL   amdgpu: ... (texto do journal)                                 │
└──────────────────────────────────────────────────────────────────────────────────────┘
Resumo ao vivo: p50 6.9 ms · p99 15.2 ms · 1% low 64 fps · 0.1% low 31 fps · Top causa: IO/shader (14 de 23)
```

- `Gtk.TextView` com tags de cor por tipo (STUTTER vermelho, WARN laranja, INFO cinza). Mostra no máximo 5.000 linhas
  (descarta as mais antigas da **view**; o arquivo em disco guarda tudo). Autoscroll que pausa quando o usuário rola para cima.
- "Marcar momento": botão + atalho dentro do app que grava um evento `MARK` com texto opcional ("entrei na cidade").
  Atalho global no Wayland não é viável sem portal: documentar que, dentro do jogo, o usuário usa o `toggle_logging` do MangoHud.

### 5.2 Sessão e formato
- Pasta por sessão: `~/.local/share/game-profile-manager/sessions/AAAA-MM-DD_HH-MM-SS/`.
- `events.jsonl`: uma linha por evento: `{"t": <epoch float>, "mono": <monotonic>, "src": "gpu", "level": "info|warn|stutter|mark", "msg": "...", "data": {...}}`.
  Flush a cada segundo. Os samples periódicos também vão para `samples.csv` (largo, 1 linha/seg) para abrir em planilha.
- `snapshot_start.json` / `snapshot_end.json`: estado do sistema (5.3-a).
- Exportar: `Gtk.FileChooserDialog` (salvar `.zip`), que faz flush e empacota (via `zipfile`) a pasta da sessão + os CSVs do MangoHud
  do período + `summary.md` gerado na hora + o trecho de `~/steam-*.log` se o `PROTON_LOG` estiver ativo (limitado aos últimos 20 MB).
  Funciona durante a gravação.

### 5.3 Coletores (cada um é uma thread com `stop_event`; intervalo configurável; falha de um coletor vira evento `warn` e não derruba a sessão)

| # | Coletor | Fonte | Intervalo | O que sinaliza (eventos `warn`) |
|---|---|---|---|---|
| a | **Snapshot** | kernel, Mesa (`glxinfo -B`), GPU, monitores + Hz + VRR, governor/EPP, powerprofilesctl, gamemode (`gamemoded -s`), THP, swappiness, swap, `/dev/ntsync`, DPM/perfil AMD, ReBAR, tamanho de `~/.cache/mesa_shader_cache*` e `steamapps/shadercache`, cmdline do kernel | início e fim | monitor abaixo da taxa máxima; VRR off; ntsync ausente; DPM `auto`; powerprofile ≠ performance; segundo monitor com Hz diferente do principal |
| b | **GPU AMD** | sysfs (3.2) | 250 ms | clock caindo com busy alto; VRAM > 90%; **GTT crescendo > 256 MB** (estouro de VRAM); junction > 100 °C; power no cap |
| c | **CPU** | `/proc/stat` por núcleo, `scaling_cur_freq`, `k10temp` (hwmon `Tctl`) | 250 ms | núcleo a 100% (thread principal travada); Tctl > 90 °C; queda de frequência |
| d | **Pressão (PSI)** | `/proc/pressure/{cpu,memory,io}` | 500 ms | `memory some avg10 > 5`, `io some avg10 > 10`, `cpu some avg10 > 20` |
| e | **Memória** | `/proc/meminfo`, deltas de `/proc/vmstat` (`pgmajfault`, `pswpin`, `pswpout`, `compact_stall`, `allocstall*`, `thp_fault_alloc`) | 500 ms | picos de major faults, swap, compaction stall |
| f | **Disco** | deltas de `/proc/diskstats` | 500 ms | MB/s de leitura acima do limite configurado |
| g | **Processos** | `/proc/*/stat` | 1 s | top-5 de CPU **fora do jogo** quando algum passar de 30% (ex.: tracker-miner, navegador, atualizador); `fossilize_replay` rodando (a Steam compilando shaders em segundo plano); `steam` com CPU alta |
| h | **Processo do jogo** | `/proc/<pid>/{stat,status,io}` | 250 ms | threads, RSS, major faults, `nonvoluntary_ctxt_switches`, bytes lidos |
| i | **Kernel/journal** | `journalctl -k -f -o json` + `journalctl -f -p warning -o json` (subprocess em thread, linha a linha) | streaming | qualquer `amdgpu`, `ring`, `timeout`, `reset`, `page fault`, `AER`, `split lock`, `oom`, `gnome-shell` com warning |
| j | **Frametimes** | o CSV mais novo em `output_folder` do MangoHud (tail incremental; tratar a troca de arquivo) | streaming | ver 5.4 |
| j2 | **Display** | backend de display (seção 4) + sinal `MonitorsChanged` | evento | registra o Hz/resolução de cada monitor ativo no início e **qualquer mudança durante a sessão** (jogos às vezes trocam o modo ao entrar em tela cheia); aviso se o principal estiver abaixo do máximo ou se o FPS medido ficar colado em 60 com um monitor de 144 |
| k | **Proton log** (opcional) | `~/steam-*.log` mais novo, tail | streaming | linhas com `shader`, `pipeline`, `compil`, `err:` (conta por segundo; não joga tudo na view) |

Detecção do processo do jogo (h): procurar processos com `STEAM_COMPAT_APP_ID` no `/proc/<pid>/environ` ou filho de
`reaper`/`SteamLaunch`, preferindo um `.exe` com maior uso de CPU; reavaliar a cada 5 s até achar; combo para escolher manualmente.

### 5.4 Detecção de stutter (`diag/frametimes.py`, puro e testado)
- Parsear o CSV do MangoHud 0.8.3 (o cabeçalho tem linhas de metadados antes da tabela; detectar a linha de colunas e
  localizar `frametime` pelo nome, nunca por índice). Converter a coluna de tempo para epoch para alinhar com os outros coletores
  (verificar no arquivo real qual coluna é o timestamp e em que unidade; se for relativo, usar o mtime/nome do arquivo como base).
- Stutter = `frametime > max(2.0 × mediana_móvel(120 frames), mediana + 8 ms)`, ignorando os primeiros 5 s.
  Agrupar stutters a menos de 100 ms entre si em um evento (registrar pico e duração).
- Estatísticas ao vivo: p50, p99, p99.9, 1% low, 0.1% low (fps), contagem de stutters/minuto. Expor esses limiares nas configurações da aba.
- **Frame pacing** (além de picos): desvio-padrão do frametime em janela de 1 s; sinalizar "pacing irregular" quando
  `stdev/mediana > 0.25` mesmo sem pico (sintoma clássico de VSync/present mode/limitador ruim).

### 5.5 Correlação (`diag/correlate.py`)
Para cada stutter, buscar eventos e samples na janela `[t-750 ms, t+250 ms]` e anexar **candidatos de causa** com pontuação:
`shader` (fossilize ativo, linhas de shader no Proton log, IO no cache de shader), `io/streaming` (MB/s, PSI io),
`memória` (major faults, swap, compaction, GTT subindo), `cpu` (núcleo em 100%, processo externo, PSI cpu, queda de clock),
`gpu` (busy 100%, clock caindo, temperatura), `kernel` (evento do journal), `desconhecida`.
A linha do STUTTER na view mostra os 1-3 candidatos principais.

### 5.6 Regras e resumo (`diag/rules.py`, `report.py`)
`summary.md` (gerado ao parar e ao exportar) com: duração, estatísticas, os stutters agrupados por causa (ranking), os 20 piores com
o contexto, os avisos do snapshot, e **recomendações em português**, cada uma com o porquê e o que fazer no app. Exemplos de regras:
- Monitor em 60 Hz com suporte a 144 → "Aba Monitores → 144 Hz".
- Maioria das causas = shader → "Ative o Shader Pre-Caching da Steam e deixe terminar; aumente `MESA_SHADER_CACHE_MAX_SIZE`; no DX11 teste o DXVK do GE com `DXVK_ASYNC`".
- GTT cresce durante os stutters → "VRAM estourando: reduza texturas".
- Major faults/swap → "sem swap e com pouca RAM livre…".
- Processo externo → "feche X".
- `split lock` no journal → explicar o parâmetro `split_lock_detect=off` (não aplicar automaticamente).
- Pacing irregular sem picos → testar present mode `mailbox`/`fifo` + limitador do MangoHud a Hz-1, ou VRR.
- ntsync ausente com `PROTON_USE_NTSYNC=1` no perfil → aba Máquina.
- Segundo monitor ligado com taxa diferente → testar o Modo jogo.

### 5.7 Desempenho do próprio app
A gravação não pode causar stutter: coletores leem só arquivos pequenos, sem subprocesso por amostra (exceto os streams do journal);
a view é atualizada no máximo a cada 200 ms em lote; CPU total do app < 2% de um núcleo (medir e informar no relatório final).

---

## 6. Aba Ferramentas: verificação e instalação de dependências

Catálogo em `tools/deps.py`:

```python
@dataclass
class Tool:
    id: str; label: str; why: str           # por que o app usa, em português
    check: Callable[[], bool]               # shutil.which / import / arquivo existe / módulo carregado
    apt: list[str] | None                   # pacotes apt (None = instalação manual)
    manual_url: str | None
    needed_by: list[str]                    # features que dependem dela
    level: str                              # "obrigatória" | "recomendada" | "opcional"
```

| Ferramenta | Check | Pacote apt | Nível | Usada em |
|---|---|---|---|---|
| PyGObject + GTK3 | import | `python3-gi gir1.2-gtk-3.0` | obrigatória | app |
| cairo para Python | `import cairo` | `python3-gi-cairo` | obrigatória | diagrama de monitores |
| MangoHud | `mangohud` | `mangohud` | recomendada | overlay + frametimes do diagnóstico |
| GameMode | `gamemoderun` | `gamemode` | recomendada | wrapper |
| pkexec | `pkexec` | `pkexec` | obrigatória p/ AMD | helper root |
| helper AMD | arquivo `/usr/local/libexec/gpm-amd-helper` | (install.sh) | recomendada | aba Máquina |
| power-profiles-daemon | `powerprofilesctl` | `power-profiles-daemon` | recomendada | energia |
| vulkan-tools | `vulkaninfo` | `vulkan-tools` | recomendada | snapshot, ReBAR |
| mesa-utils | `glxinfo` | `mesa-utils` | recomendada | snapshot |
| lm-sensors | `sensors` | `lm-sensors` | opcional | temps extras |
| sysstat | `pidstat` | `sysstat` | opcional | análise manual |
| radeontop | `radeontop` | `radeontop` | opcional | monitor AMD em terminal |
| CoreCtrl | `corectrl` | `corectrl` | opcional | GUI de clocks/fan AMD |
| LACT | `lact` | — (manual: .deb/flatpak do GitHub) | opcional | OC/undervolt AMD |
| amdgpu_top | `amdgpu_top` | — (manual: .deb do GitHub) | opcional | métricas AMD detalhadas |
| gamescope | `gamescope` | — (sem pacote no 24.04; manual) | opcional | wrapper |
| xrandr | `xrandr` | `x11-xserver-utils` | opcional | só X11 não-GNOME |
| módulo ntsync | `/dev/ntsync` | — (ação "Carregar ntsync" da aba Máquina) | recomendada | Proton |

UI: lista com ícone (ok / faltando), nome, nível, "para que serve" e botão por linha; no rodapé,
**"Instalar todas as que faltam (apt)"** e "Instalar recomendadas". A instalação roda
`pkexec apt-get install -y <pacotes>` em thread, com a saída transmitida para um TextView, e ao final reverifica tudo.
Itens manuais mostram o botão "Abrir página" (`Gio.AppInfo.launch_default_for_uri`). **Nunca** baixar e instalar `.deb` automaticamente.
Na inicialização do app, se faltar alguma obrigatória/recomendada, mostrar uma barra de aviso discreta (`Gtk.InfoBar`) com "Ver ferramentas".
Lista de pacotes apt validada contra o `apt-cache policy` (pacote sem candidato = tratar como manual).

O `install.sh` também passa a instalar `python3-gi-cairo` e o helper; o resto fica para a aba Ferramentas.

---

## 7. Perfis: compatibilidade

- Adicionar `"schema_version": 2` ao salvar. Ao carregar sem versão, aplicar `migrate_v1_to_v2()` (pura, testada):
  `mesa_vk_immediate=true` → `mesa_vk_present_mode="immediate"`; remover os campos de monitor; manter todo o resto.
- Chaves desconhecidas são preservadas no JSON ao salvar de novo (não perder dados de versões futuras/antigas).
- Teste: carregar cada um dos 4 perfis reais (copiar para `tests/fixtures/profiles/`), migrar e gerar o comando com vendor `nvidia`
  → igual a `v18_commands.json`; com vendor `amd` → nenhuma variável `__GL_`/`__NV_`/`PROTON_NVIDIA`.

---

## 8. Fases (entregar e validar uma por vez; ao fim de cada fase, rodar os testes e abrir o app)

| Fase | Entrega | Pronto quando |
|---|---|---|
| 0 | Captura de fixtures (comandos v1.8 dos 4 perfis, `GetCurrentState`, um CSV real do MangoHud se existir, sysfs AMD) + backup | arquivos em `tests/fixtures/` |
| 1 | Pacote `gpm/`, registro declarativo, Expanders, seletor de fabricante, migração de perfis. **Sem opções novas ainda** | teste de equivalência com a v1.8 passa; UI abre e todas as seções recolhem |
| 2 | Opções AMD/Mesa/Proton novas (2.4) + MangoHud logging (2.5) + defaults por vendor | cada opção nova verificada na doc (listar as fontes no relatório) |
| 3 | Aba Monitores com Mutter + xrandr | critérios 4.2 |
| 4 | Aba Máquina AMD + helper + checklist 3.4 | DPM/perfil aplicam e restauram; ntsync carrega |
| 5 | Aba Ferramentas + install.sh atualizado | verificação correta nesta máquina; instalar o radeontop pelo botão funciona |
| 6 | Diagnóstico: sessão, coletores a-i, view, export | gravar 5 min com um jogo aberto; o zip abre e tem tudo |
| 7 | Diagnóstico: frametimes, correlação, regras, summary | com um stutter provocado (ex.: rodar `stress-ng --io` ou `cat` de um arquivo grande durante o jogo), o evento aparece correlacionado a IO |

Ao final: atualizar o `install.sh`, copiar o resultado para `app v2.0.py`? **Não**: agora é um pacote; pergunte ao usuário como ele
quer versionar. Escreva um relatório curto do que foi feito, o que ficou de fora (opções não confirmadas na doc) e como testar.

## 9. Fora de escopo (não fazer)
- KDE/wlroots no backend de monitores (só deixar a interface).
- Overclock/undervolt/curva de fan da AMD (indicar LACT/CoreCtrl).
- Rastreamento com `perf`/`bpftrace`/`trace-cmd` (fase futura; exige root e um desenho próprio).
- Aplicar parâmetros de kernel ou editar GRUB automaticamente.
