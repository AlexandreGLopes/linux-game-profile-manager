# Especificação: aba Ajustes (thermald e THP) e opção de desligar o overlay da Steam

Origem: testes no notebook Acer Nitro ANV15-51 (i7-13620H + RTX 4050) com o Lords of the Fallen 2.

| Ajuste | FPS de gameplay | CPU |
|---|---|---|
| `thermald --adaptive` (padrão) | 50,8 | presa em 2,1 GHz a 76 °C |
| `thermald` parado | 69,6 | 3,2 GHz a 92 °C, PROCHOT o tempo todo |
| sem `--adaptive` + limite de 60 fps | 58,9 estável | 92 °C |

O usuário quer alternar esses ajustes com um clique, de forma temporária e com reversão completa. Também quer o meio-termo: o `thermald` segurando a CPU numa temperatura escolhida.

Decisões já tomadas com o usuário:
- **Duração:** o padrão é "até reiniciar". Um checkbox "manter após reiniciar" grava de forma permanente. "Restaurar tudo" desfaz as duas formas com um clique.
- **`thermald`:** quatro modos na primeira versão: padrão, sem `--adaptive`, parado e meio-termo.
- **Nada exige reinicialização.** O `thermald` e o THP mudam na hora. O "manter após reiniciar" só faz o sistema reaplicar o ajuste no boot.

Regras gerais:
- Textos e comentários em pt-BR, no estilo do código existente.
- Testes com `unittest`: `python3 -m unittest discover -s tests` deve passar inteiro.
- Não fazer commit.
- Se o código exigir uma decisão de arquitetura que esta especificação não cobre, pare e devolva a dúvida.
- **Segurança do helper root:** toda escrita privilegiada passa pelo `helpers/gpm-helper`, via `pkexec`, com allowlist rígida. O helper nunca recebe conteúdo de arquivo, caminho, nem trecho de linha de comando do cliente: só tokens de uma lista fixa e inteiros validados. Ele gera os arquivos sozinho e não usa shell.

---

## Parte A: desligar o overlay da Steam pelo comando do jogo

A camada Vulkan do overlay da Steam (`~/.local/share/vulkan/implicit_layer.d/steamoverlay_x86_64.json`) declara `disable_environment: {"DISABLE_VK_LAYER_VALVE_steam_overlay_1": "1"}`. Jogos via Proton (DXVK/VKD3D) usam Vulkan, então essa variável desliga o overlay só daquele jogo.

1. **Opção nova** em `gpm/options/registry.py`, seção `system` ("Sistema / wrappers"), no estilo de `flag(...)`:
   - chave `steam_overlay_off`;
   - rótulo `Desativar overlay da Steam (DISABLE_VK_LAYER_VALVE_steam_overlay_1=1)`;
   - token `DISABLE_VK_LAYER_VALVE_steam_overlay_1=1`;
   - `default=False`;
   - tooltip: `"Desliga a camada Vulkan do overlay da Steam só neste jogo (jogos via Proton/DXVK/VKD3D e Vulkan nativo). O overlay é uma das fontes de uso de CPU do steamwebhelper durante o jogo. Perde-se o Shift+Tab da Steam; as conquistas continuam."`
2. Em `gpm/diag/launch.py`, acrescente o prefixo `"DISABLE_VK_"` a `ENV_PREFIXES`, para a configuração efetiva comparar essa variável.
3. **Testes:**
   - em `tests/test_command.py`, siga o padrão existente: com a opção marcada, o comando gerado contém o token; desmarcada, não contém;
   - em `tests/test_launch.py`: `relevant_env` mantém `DISABLE_VK_LAYER_VALVE_steam_overlay_1`.

---

## Parte B: aba nova "Ajustes"

### B1. Comandos novos no helper root (`helpers/gpm-helper`)

Atualize o docstring de uso. Comandos:

```
gpm-helper thermald-mode <no-adaptive|stopped|custom> <run|etc> [<temp_c>]
gpm-helper thermald-restore
gpm-helper thp-set <enabled|-> <defrag|-> <run|etc>
gpm-helper thp-restore <enabled> <defrag>
gpm-helper tweaks-restore-all <enabled> <defrag>
```

**Validação:**
- `<run|etc>`: só `run` ou `etc`.
- `<temp_c>`: inteiro de 60 a 95. Obrigatório com `custom` e proibido nos outros modos.
- `enabled` ∈ {`always`, `madvise`, `never`}; `defrag` ∈ {`always`, `defer`, `defer+madvise`, `madvise`, `never`}. Em `thp-set`, `-` significa "não mudar", mas pelo menos um dos dois tem de ser diferente de `-`.
- Qualquer outra coisa: código 2, como os comandos atuais.

**Caminhos fixos:**

```python
SYSTEMCTL = "/usr/bin/systemctl"   # confira /bin/systemctl como alternativa e use o que existir
DROPIN = {"run": "/run/systemd/system/thermald.service.d/zz-gpm-tweak.conf",
          "etc": "/etc/systemd/system/thermald.service.d/zz-gpm-tweak.conf"}
THERMAL_CONF = {"run": "/run/gpm/thermal-conf.xml", "etc": "/etc/gpm/thermal-conf.xml"}
THERMALD_UNITS = ("/usr/lib/systemd/system/thermald.service", "/lib/systemd/system/thermald.service")
THP = "/sys/kernel/mm/transparent_hugepage"
TMPFILES = "/etc/tmpfiles.d/gpm-thp.conf"
```

Torne todos substituíveis nos testes (parâmetros com padrão, como `cmd_set(args, root=...)`).

**Funções puras, testáveis sem root:**

- `original_execstart(unit_text) -> list[str] | None`:
  - pega a última linha `ExecStart=` não vazia do texto do arquivo de unidade original (o primeiro de `THERMALD_UNITS` que existir) e separa com `shlex.split`;
  - devolve `None` se o executável não terminar em `/thermald`.
  - Não use `systemctl show`, que já refletiria o override.
- `execstart_for(mode, base_tokens, conf_path=None) -> list[str]`:
  - remove `--adaptive` dos tokens;
  - com `custom`, acrescenta `--config-file=<conf_path>`;
  - remove qualquer `--config-file` que já existisse.
- `dropin_text(tokens) -> str`: `"[Service]\nExecStart=\nExecStart=" + " ".join(shlex.quote(t) for t in tokens) + "\n"`, com um comentário no topo dizendo que o arquivo foi criado pelo Game Profile Manager e que "Restaurar" na aba Ajustes o remove.
- `thermal_conf_xml(temp_c) -> str`: o XML abaixo, com `<Temperature>` = `temp_c * 1000`.

  ```xml
  <?xml version="1.0"?>
  <!-- Criado pelo Game Profile Manager (aba Ajustes). -->
  <ThermalConfiguration>
    <Platform>
      <Name>Game Profile Manager</Name>
      <ProductName>*</ProductName>
      <Preference>PERFORMANCE</Preference>
      <ThermalZones>
        <ThermalZone>
          <Type>cpu</Type>
          <TripPoints>
            <TripPoint>
              <SensorType>x86_pkg_temp</SensorType>
              <Temperature>85000</Temperature>
              <type>passive</type>
              <ControlType>SEQUENTIAL</ControlType>
              <CoolingDevice>
                <index>1</index>
                <type>rapl_controller</type>
                <influence>100</influence>
                <SamplingPeriod>5</SamplingPeriod>
              </CoolingDevice>
              <CoolingDevice>
                <index>2</index>
                <type>intel_pstate</type>
                <influence>50</influence>
                <SamplingPeriod>5</SamplingPeriod>
              </CoolingDevice>
            </TripPoint>
          </TripPoints>
        </ThermalZone>
      </ThermalZones>
    </Platform>
  </ThermalConfiguration>
  ```

- `tmpfiles_text(enabled, defrag) -> str`:
  - uma linha `w /sys/kernel/mm/transparent_hugepage/enabled - - - - <valor>` e outra igual para `defrag`, só para os valores diferentes de `-`;
  - comentário no topo dizendo que o arquivo foi criado pelo Game Profile Manager.

**Comportamento:**

`thermald-mode <modo> <persist> [temp]`:
1. Primeiro limpe o estado anterior do app: remova os dois drop-ins e os dois XMLs, `systemctl unmask --runtime thermald` e `systemctl unmask thermald`. Ignore os erros desta limpeza, já que pode não haver nada para limpar.
2. Modo `no-adaptive` ou `custom`:
   - leia `original_execstart`; se der `None`, código 4 com a mensagem `"unidade do thermald não encontrada ou ExecStart inesperado"`;
   - com `custom`, crie o diretório do XML (modo 0755) e grave o XML (modo 0644);
   - grave o drop-in de `<persist>` (modo 0644, criando o diretório);
   - rode `systemctl daemon-reload` e depois `systemctl restart thermald`.
3. Modo `stopped`:
   - `run`: `systemctl mask --runtime thermald`, depois `systemctl stop thermald`. A máscara em `/run` some ao reiniciar.
   - `etc`: `systemctl mask thermald`, depois `systemctl stop thermald`.
   - A máscara impede que algo reative o `thermald` por D-Bus no meio do jogo.
4. Falha em qualquer `systemctl` do passo 2 ou 3: código 4, repassando o stderr.

`thermald-restore`:
1. Remova os dois drop-ins e os dois XMLs, e os diretórios `/run/gpm` e `/etc/gpm` se ficarem vazios.
2. `systemctl unmask --runtime thermald`, `systemctl unmask thermald` e `systemctl daemon-reload`.
3. Se `systemctl is-enabled thermald` responder `enabled`, rode `systemctl restart thermald`.
4. Código 0 mesmo que não houvesse nada para remover.

`thp-set <enabled> <defrag> <persist>`:
1. Para cada valor diferente de `-`, escreva em `THP/<arquivo>`. A escrita vale na hora.
2. Com `etc`, grave também `TMPFILES` com `tmpfiles_text`, que reaplica os valores no boot. Com `run`, remova `TMPFILES` se existir, para não sobrar persistência antiga.

`thp-restore <enabled> <defrag>`:
- escreve os dois valores em `THP/` e remove `TMPFILES`;
- os valores são os originais, que o app guardou antes da primeira mudança.

`tweaks-restore-all <enabled> <defrag>`: `thermald-restore` e depois `thp-restore`, numa execução só, com um pedido de senha. Se uma parte falhar, continue a outra e devolva código 4 com as mensagens das duas.

### B2. Leitura do estado, sem root (`gpm/tweaks.py`, módulo novo e puro, sem GTK)

`tweaks_status(run=subprocess.run, root="/") -> dict`. Monte os caminhos com `root`, para os testes.

```python
{"thermald": {"installed": bool,            # alguma THERMALD_UNITS existe
              "active": bool,               # systemctl is-active == "active"
              "enabled": str,               # saída de systemctl is-enabled (enabled, masked, masked-runtime...)
              "execstart": str,             # systemctl show thermald -p ExecStart --value (texto cru)
              "adaptive": bool,             # "--adaptive" no execstart
              "mode": "padrao"|"no-adaptive"|"custom"|"stopped"|"outro",
              "persist": "run"|"etc"|None,  # onde está a mudança do app
              "custom_temp_c": int|None},   # lido do XML do app, se houver
 "thp": {"enabled": str, "defrag": str, "persist": bool}}   # persist = TMPFILES existe
```

Regras de `mode`:
- `stopped` se `enabled` começar com `masked`;
- `custom` se houver um drop-in do app e o `execstart` tiver `--config-file`;
- `no-adaptive` se houver um drop-in do app sem `--config-file`;
- `padrao` se não houver drop-in do app nem máscara;
- `outro` se o `execstart` não tiver `--adaptive`, mas não houver drop-in do app (alguém mudou por fora; a UI avisa).

`persist`:
- `etc` se o drop-in ou a máscara estiver em `/etc`;
- `run` se estiver em `/run`;
- para a máscara, veja os links `/etc/systemd/system/thermald.service` e `/run/systemd/system/thermald.service` apontando para `/dev/null`.

Use `sysinfo.thp_info()` para os valores do THP.

Mais funções:
- `remember_thp_original(state_dict, thp)`: guarda em `state["tweaks"]["thp_original"]` os valores atuais **só se ainda não houver**, como o `_remember` do painel NVIDIA. Use `gpm/state.py`.
- `thp_original(state_dict) -> (enabled, defrag) | None`.

### B3. A aba (`gpm/tabs/tweaks_tab.py`), registrada em `main.py` como "Ajustes", entre "Máquina" e "Monitores"

Siga o estilo das abas existentes (`kernel_panel.py`, `nvidia_panel.py`): `vbox`/`hbox`/`info_label`, Expanders por seção, status e saída via `set_status`/`set_output`, se a aba Máquina tiver esse padrão (confira em `main.py`). As ações do helper rodam numa thread e voltam por `GLib.idle_add`, como `_run_steps` do `NvidiaPanel`. Se o helper não estiver instalado, botões desativados com o tooltip "Rode o install.sh (helper root não instalado)."

**Topo da aba:**
- texto explicativo: `"Ajustes do sistema que valem na hora, sem reiniciar. Por padrão duram até reiniciar; marque 'manter após reiniciar' para o sistema reaplicar no boot. 'Restaurar tudo' desfaz tudo o que esta aba mudou."`;
- checkbox `Manter após reiniciar`, que vale para os botões de aplicar das duas seções;
- botão `Restaurar tudo`, que chama `tweaks-restore-all` com os originais do THP. Sem original salvo, use os valores atuais e diga isso no status;
- linha de estado geral: `"Nenhum ajuste ativo"`, ou a lista dos ativos com "(até reiniciar)" ou "(permanente)".

**Seção "thermald (controle térmico da CPU)":**
- se não estiver instalado: `info_label("thermald não instalado.")`, e mais nada;
- linha de estado: modo atual em texto, ativo/parado, persistência. Se o modo for `outro`, aviso laranja: `"O thermald foi alterado fora do app (sem --adaptive). 'Restaurar' remove só o que o app criou."`;
- quatro botões de rádio:
  - `Padrão do sistema` (o `ExecStart` original, normalmente com `--adaptive`);
  - `Sem --adaptive (ignora as tabelas térmicas da BIOS)`;
  - `Meio-termo: segurar a CPU a partir de [SpinButton 60–95, padrão 85] °C`;
  - `Parado (sem controle do thermald; a CPU se protege sozinha perto de 100 °C)`;
- botão `Aplicar`, que chama o comando do modo escolhido. "Padrão do sistema" chama `thermald-restore`;
- tooltip de cada modo com o efeito observado no notebook de teste (tabela do topo). No meio-termo, acrescente: `"O app gera um thermal-conf.xml próprio: o thermald começa a reduzir a potência da CPU quando o pacote passa da temperatura escolhida."`;
- ao abrir a aba e depois de cada ação, os rádios mostram o modo **atual** (vindo de `tweaks_status`), não a última escolha.

**Seção "THP (páginas grandes de memória)":**
- estado atual: `enabled=… · defrag=…` e se está persistido;
- dois `Gtk.ComboBoxText`, um para `enabled` e outro para `defrag`, com os valores válidos, iniciados com o valor atual;
- botão `Aplicar`, que antes de chamar `thp-set` chama `remember_thp_original` com os valores atuais;
- botão `Restaurar THP`, que chama `thp-restore` com os originais. Desativado se não houver original salvo;
- texto: `"defer: o kernel compacta memória em segundo plano em vez de travar quem pediu memória (menos stalls em jogos). Vale na hora."`

Depois de cada ação, releia o estado e atualize a aba inteira. Também releia ao mostrar a aba (sinal `map`) e quando outra parte do app avisar, se já existir mecanismo de listeners; senão, só esses dois momentos.

### B4. Diagnóstico

Em `take_snapshot`, acrescente `snap["tweaks"] = tweaks.tweaks_status()`, dentro de `try/except`, que grava `None` em caso de erro. Assim, o resumo de uma sessão registra qual modo do `thermald` e do THP estava em uso.

No `launch_section` não muda nada. Na seção de cabeçalho do `summary.md`, depois de "Jogo detectado", acrescente uma linha `- Ajustes ativos: …`, só se houver algum modo diferente de `padrao` ou THP persistido. Ela lista, por exemplo, `thermald sem --adaptive (até reiniciar); THP defrag=defer`. Use `snapshot_start`.

### B5. Testes

- **`tests/test_helper_tweaks.py`** (novo; siga `tests/test_helper_nvidia.py` para importar o helper):
  - `original_execstart` com unidades do Ubuntu (`/usr/sbin/thermald --systemd --dbus-enable --adaptive`), sem `--adaptive`, e com `ExecStart` estranho (devolve `None`);
  - `execstart_for` para `no-adaptive` e `custom`, incluindo a remoção de um `--config-file` anterior;
  - `dropin_text` tem a linha `ExecStart=` vazia antes da nova;
  - `thermal_conf_xml(85)` tem `<Temperature>85000</Temperature>` e é XML válido (`xml.etree.ElementTree.fromstring`);
  - `tmpfiles_text` só com `defrag`;
  - validação: `custom` sem temperatura, temperatura 59 e 96, `persist` inválido, valores THP fora da lista, `thp-set - - run`: todos dão código 2;
  - comportamento de `thermald-mode` e `thermald-restore` com caminhos temporários e um `run` falso que registra as chamadas ao `systemctl`. Confira a ordem: limpeza, gravação, daemon-reload e restart; no modo `stopped`, mask e stop;
  - `thp-set ... etc` grava `TMPFILES`, e `... run` remove;
  - `tweaks-restore-all` continua a parte do THP quando a do `thermald` falha.
- **`tests/test_tweaks.py`** (novo): `tweaks_status` com uma árvore falsa e um `run` falso, um caso para cada modo (`padrao`, `no-adaptive` em `run`, `custom` em `etc` com a temperatura lida do XML, `stopped` com a máscara em `run`, e `outro`), mais `remember_thp_original`, que não sobrescreve.
- **GUI:** se o padrão de `tests/test_gui_machine.py` permitir, um teste da aba com `tweaks_status` simulado: os rádios refletem o modo atual, e `Restaurar THP` fica desativado sem original salvo.

### B6. Instalação

O `install.sh` já copia o helper para `/usr/local/libexec/gpm-helper`. Confira se a política do polkit (se houver um arquivo `.policy` no projeto) cobre os comandos novos sem mudança; o `pkexec` autoriza o executável, não o comando. Se não houver nada a mudar, diga isso no relatório.

---

## Fora do escopo

- Parâmetros de kernel no boot (`transparent_hugepage=` no GRUB), que exigiriam reiniciar.
- Modos do `thermald` em CPUs AMD: o `thermald` é da Intel, então a seção só aparece se ele estiver instalado.
- Mudar configurações da Steam (`localconfig.vdf`): o overlay é desligado pela variável no comando do jogo.

## Teste manual (para o usuário, depois da implementação)

1. Aba Ajustes → `thermald` → "Sem --adaptive" → Aplicar. O `systemctl status thermald` deve mostrar o processo sem `--adaptive`. Restaurar tudo: volta com `--adaptive`.
2. Meio-termo a 85 °C, numa sessão de diagnóstico com o jogo: a temperatura do pacote deve ficar perto de 85 °C, com a frequência entre os 2,1 GHz do adaptive e os 3,2–3,5 GHz de quando ele estava parado. Se o `thermald` recusar o XML, o `systemctl status thermald` e o `journalctl -u thermald` mostram o motivo. Mande para revisão.
3. THP defrag=defer sem "manter": volta ao valor anterior depois de reiniciar. Com "manter": continua depois de reiniciar. Restaurar THP: volta ao original nos dois casos.
