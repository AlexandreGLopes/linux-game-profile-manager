# ESPEC: zram na aba Máquina, saída de comandos sempre visível e seções em cartão

## Contexto

Três pedidos do usuário, todos olhando as abas Máquina e Ajustes:

1. **Swap/zram.** A linha `swappiness=100 · nenhum swap/zram ativo…` aparece com ⚠️ em Máquina → "Kernel / sistema para jogos" ([gpm/tabs/kernel_panel.py](../gpm/tabs/kernel_panel.py)), mas não há como resolver pelo app.
   - O notebook tem 32 GB de RAM, nenhum swap e cerca de 24 GB disponíveis.
   - O pacote `systemd-zram-generator` (1.1.2) está disponível no apt e não está instalado.
2. **Saída de comandos.** Nas abas Máquina e Ajustes, a caixa "Saída dos comandos / status" fica dentro da área que rola, e só aparece rolando até o fim. Ela deve ficar sempre visível embaixo, como na aba Ferramentas ([gpm/tabs/tools_tab.py](../gpm/tabs/tools_tab.py)).
3. **Separação das seções.** As seções recolhíveis (NVIDIA, Sistema (energia), Kernel…, thermald, PL1, THP, Segundo plano) se misturam visualmente. Elas devem virar "cartões".

Testes: `python3 -m unittest discover -s tests`. Todos os existentes devem continuar passando.

---

## 1. zram

### 1a. Catálogo ([gpm/tools/deps.py](../gpm/tools/deps.py))

Novo `Tool`:
- id `zram`, rótulo `"zram (systemd-zram-generator)"`;
- why: `"Swap comprimido na RAM: reserva para picos de memória sem usar o disco."`;
- check: o arquivo `/usr/lib/systemd/system-generators/zram-generator` existe;
- apt: `["systemd-zram-generator"]`;
- needed_by: `["aba Máquina (zram)"]`;
- nível: `OPTIONAL`.

Assim ele também aparece na aba Ferramentas.

### 1b. Helper root ([helpers/gpm-helper](../helpers/gpm-helper))

Constantes: `ZRAM_CONF = "/etc/systemd/zram-generator.conf"` e `ZRAM_GENERATOR = "/usr/lib/systemd/system-generators/zram-generator"`.

O conteúdo gerado é fixo; o cliente não passa nada:
```
# gerado pelo game-profile-manager
[zram0]
zram-size = min(ram / 2, 8192)
compression-algorithm = zstd
swap-priority = 100
```

Comandos novos, sem argumentos (com argumento → código 2):
- `zram-enable`:
  - sem `ZRAM_GENERATOR` → código 3, `"pacote systemd-zram-generator não instalado"`;
  - se `ZRAM_CONF` existe e **não** começa com a linha `# gerado pelo game-profile-manager` → código 4, `"já existe /etc/systemd/zram-generator.conf criado fora do app"`; não sobrescreva;
  - senão, escreve o arquivo (0644), roda `systemctl daemon-reload` e `systemctl start systemd-zram-setup@zram0.service`;
  - erro do systemctl → código 4, com a mensagem dele.
- `zram-disable`:
  - roda `systemctl stop systemd-zram-setup@zram0.service`; falha aqui não é fatal, porque pode já estar parado;
  - apaga `ZRAM_CONF` **só se** tiver a marca;
  - roda `systemctl daemon-reload`.

Reuse `_systemctl_path`, `_systemctl`, `_write_file` e `_remove`, que já existem no helper. As funções recebem os caminhos e o `run` como parâmetros, para teste.

A persistência é natural: o generator recria o zram0 a cada boot enquanto o arquivo existir.

Atualize a docstring de uso e o `main`.

Testes em `tests/test_helper_tweaks.py`, no estilo dos existentes:
- sem o generator → 3;
- arquivo de fora do app → 4, sem sobrescrever;
- cria o arquivo e chama `daemon-reload` e `start`;
- disable apaga só o arquivo marcado;
- argumento extra → 2.

### 1c. Wrappers ([gpm/tweaks.py](../gpm/tweaks.py))

`zram_enable()` e `zram_disable()` via `helper.run_helper`. Mais `zram_managed(root="/")`: True se `ZRAM_CONF` existe com a marca. Leitura sem root.

### 1d. Linha no painel Kernel ([gpm/tabs/kernel_panel.py](../gpm/tabs/kernel_panel.py))

A severidade passa a depender da RAM total (`MemTotal` de `/proc/meminfo`; reuse o parse existente em `gpm/diag/collectors/system.py` ou em `sysinfo`, se houver):
- **sem swap e RAM < 16 GB**: ⚠️, com o texto de hoje;
- **sem swap e RAM ≥ 16 GB**: ℹ️, com o texto `swappiness={sw} · sem swap/zram: com {GB} GB de RAM não é urgente, mas o zram serve de reserva para picos de memória`.

Tooltip da linha, quando não há swap:
> "zram cria um swap comprimido dentro da própria RAM (zstd, cerca de 3:1), sem usar o disco. Manualmente: sudo apt install systemd-zram-generator; crie /etc/systemd/zram-generator.conf com [zram0] zram-size = min(ram / 2, 8192) e compression-algorithm = zstd; depois sudo systemctl daemon-reload e sudo systemctl start systemd-zram-setup@zram0.service."

Botão na linha (`button=` do `_row`):
- **pacote não instalado** (`deps` check do id `zram` falso): botão **"Instalar zram"**.
  - Reuse o caminho de instalação existente, `deps.apt_command` mais `deps.run_streaming`, numa thread, transmitindo a saída para `set_output`.
  - Não crie código de apt novo no helper.
  - Ao terminar com sucesso, chame `zram_enable()` e depois `refresh()`.
- **instalado e sem swap**: botão **"Ativar zram"**, que chama `zram_enable()` numa thread e depois `refresh()`.
- **swap ativo e `zram_managed()`**: a linha de hoje (`swap ativo (zram)`) ganha o botão **"Desativar zram"**, que chama `zram_disable()`.
- **helper indisponível** (`helper.helper_available()` falso): botão insensível, com tooltip `"Rode o install.sh (helper root não instalado)."`.

Swappiness 100 com zram é adequado (o kernel prefere comprimir a descartar cache). **Não** mexa em swappiness.

---

## 2. Saída de comandos sempre visível

### 2a. Aba Máquina ([gpm/tabs/machine_tab.py](../gpm/tabs/machine_tab.py), `build_machine_tab`)

Hoje o widget da aba é um único `ScrolledWindow` com tudo dentro. Mude para:
- `outer = vbox(6)`, com borda 12, como widget da aba;
- `machine_scroll` (com os expanders) dentro de `outer`, com `pack_start(machine_scroll, True, True, 0)`;
- **fora** do scroll: o título "Saída dos comandos / status" e o `ScrolledWindow` da saída, com `set_min_content_height(140)` e `pack_start(..., False, False, 0)`;
- remova o `set_size_request(-1, 180)` do TextView; a altura vem do `min_content_height`;
- devolva `outer`. Confira quem usa o retorno e ajuste se for preciso.

### 2b. Aba Ajustes ([gpm/tabs/tweaks_tab.py](../gpm/tabs/tweaks_tab.py))

Mesmo padrão:
- `self.widget` vira `vbox`;
- o conteúdo atual (intro, botões, Ajustes ativos e expanders) vai para um `ScrolledWindow` que expande;
- a saída fica fora, embaixo, com `min_content_height` 140, sem expandir;
- remova o `set_size_request(-1, 120)` do TextView.

O handler `self.widget.connect("map", …)` continua funcionando no `vbox`. Confirme.

Ajuste os testes de GUI que dependam do tipo de `self.widget`, se houver.

## 3. Seções em cartão

### 3a. Helper comum ([gpm/ui/widgets.py](../gpm/ui/widgets.py))

`section(title, child, expanded=False) -> (card, expander)`:
- `card`: `Gtk.Box` vertical com a classe CSS `gpm-card`;
- dentro do card fica um `Gtk.Expander` cujo label é `<span weight="bold" size="large">{title}</span>`;
- o conteúdo do expander é um `vbox(8)` com um `Gtk.Separator` horizontal no topo (classe `gpm-card-sep`) e depois o `child`. Assim a linha divisória só aparece com a seção aberta;
- o `card` é que se empacota na aba. Visibilidade (`set_visible` e `no_show_all`) deve ser aplicada ao `card`, não ao expander.

`install_css()`: instala uma vez um `Gtk.CssProvider` na tela, com `Gtk.StyleContext.add_provider_for_screen(..., STYLE_PROVIDER_PRIORITY_APPLICATION)`. Use cores do tema para funcionar em claro e escuro:
```css
.gpm-card {
  border: 1px solid alpha(@theme_fg_color, 0.12);
  border-radius: 8px;
  background-color: alpha(@theme_fg_color, 0.035);
  padding: 8px 12px;
}
.gpm-card-sep { margin: 4px 0 2px 0; opacity: 0.6; }
```
Chame `install_css()` no início da construção da janela, em [gpm/main.py](../gpm/main.py) antes de criar as abas. Também chame nos testes de GUI que constroem abas, se for preciso; ela tem que ser idempotente.

### 3b. Uso

- **Aba Máquina:** troque `self._expander(...)` por `section(...)` em NVIDIA, Sistema (energia), AMD e Kernel.
  - `self.nvidia_expander`, `self.amd_expander` etc. passam a guardar o **card**, porque `update_machine_vendor` mexe na visibilidade deles. Confira todos os usos com grep.
  - Espaçamento de 10 entre os cards.
- **Aba Ajustes:** mesma troca em thermald, PL1, THP e Segundo plano.
  - Os padrões de aberto ou fechado continuam como estão hoje.
  - Remova o `_expander` estático duplicado das duas abas.
- O quadro "Ajustes ativos", que já é um `Gtk.Frame`, ganha a mesma classe `gpm-card`, para ficar coerente.

Não há teste visual. Os testes de GUI existentes devem continuar passando. Se algum procurar `Gtk.Expander` como filho direto, ajuste-o para procurar dentro do card.

---

## Fora do escopo

- Mudar swappiness.
- Arquivo de swap em disco.
- Mudar o layout das outras abas (Steam, Monitores, Diagnóstico, Ferramentas).

## Depois de implementar

Rode os testes e liste os arquivos alterados. Não faça commit. Para testar no app real é preciso rodar `./install.sh`, que reinstala o helper com os comandos de zram.
