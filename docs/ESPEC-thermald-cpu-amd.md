# ESPEC: thermald fora de cena em CPU AMD

## Contexto

O desktop (Ryzen 5 5500X3D + RX 9060 XT, Zorin 18) roda o app com as mudanças feitas no notebook Intel. Nesta máquina:
- o pacote `thermald` está instalado e a unidade está `enabled`;
- `systemctl is-active thermald` dá `inactive`. O processo sobe e sai com código 0, porque o thermald só funciona em CPU Intel (`ExecMainStatus=0`, `ConditionResult=yes`);
- `ExecStart` continua com `--adaptive`, então `thermald_status()` devolve `mode: "padrao"` e `active: False`.

O resultado:
- a aba Ajustes mostra a seção "thermald (controle térmico da CPU)" com os quatro modos e o botão Aplicar;
- "Meio-termo" gera um `thermal-conf.xml` com `x86_pkg_temp`, `rapl_controller` e `intel_pstate`, que não existem num Ryzen. "Sem --adaptive" e "Parado" também não mudam nada. Nenhum dos modos tem efeito, e o app não diz isso;
- a intro da aba fala em "thermald, limite de potência PL1 da CPU e THP". Nesta máquina só o THP existe, porque a seção do PL1 já some sozinha (o `intel-rapl:0` do Ryzen não tem os arquivos `constraint_*`).

O que já funciona e **não muda**:
- `rapl_status()` devolve `available: False` no Ryzen, e a seção do PL1 não aparece;
- o `CpuPowerCollector` não acha RAPL com limite, coretemp nem `thermal_throttle` e não sobe (`RuntimeError`).

Objetivo: em CPU AMD, o app não oferece o thermald, explica o motivo em uma linha e continua sabendo desfazer qualquer resto de ajuste do thermald que o app tenha gravado antes.

Leia antes: [ESPEC-aba-ajustes-thermald-thp-overlay.md](ESPEC-aba-ajustes-thermald-thp-overlay.md) e [ESPEC-verificacao-ajustes.md](ESPEC-verificacao-ajustes.md). Siga os padrões de [gpm/tweaks.py](../gpm/tweaks.py), [gpm/tabs/tweaks_tab.py](../gpm/tabs/tweaks_tab.py), [helpers/gpm-helper](../helpers/gpm-helper), [gpm/diag/rules.py](../gpm/diag/rules.py) e [gpm/diag/verify.py](../gpm/diag/verify.py).

Regras gerais:
- Textos e comentários em pt-BR, no estilo do código existente.
- Testes com `unittest`: `python3 -m unittest discover -s tests` deve passar inteiro (hoje são 414).
- Não fazer commit.
- Se o código exigir uma decisão de arquitetura que esta especificação não cobre, pare e devolva a dúvida.

---

## 1. Fabricante da CPU

### 1.1 `cpu_vendor(cpuinfo="/proc/cpuinfo")` em [gpm/hardware.py](../gpm/hardware.py)

- Lê o arquivo e pega o valor da primeira linha `vendor_id`.
- `GenuineIntel` → `"intel"`, `AuthenticAMD` → `"amd"`. Qualquer outro valor, arquivo ausente ou sem a linha → `""`.
- Sem cache: a leitura é barata, e os testes passam outro caminho.

### 1.2 Regra de suporte

O thermald é **suportado** quando `cpu_vendor()` é `"intel"` ou `""`. Fabricante desconhecido mantém o comportamento de hoje. Só `"amd"` desliga.

Coloque isso numa função, `thermald_supported(vendor)` ou equivalente, para não repetir a condição em vários lugares.

Testes (`tests/test_tweaks.py` ou um teste novo de `hardware`): cpuinfo de Intel, de AMD, sem `vendor_id` e arquivo inexistente.

---

## 2. Estado ([gpm/tweaks.py](../gpm/tweaks.py))

### 2.1 `thermald_status(run, root)`

Duas chaves novas, presentes sempre, inclusive com o thermald não instalado:
- `"supported"`: a regra do item 1.2, com `cpu_vendor(_p(root, "/proc/cpuinfo"))`;
- `"leftover"`: True se existe algum arquivo do app ligado ao thermald, em `run` ou em `etc`: o drop-in (`DROPIN`), o `thermal-conf.xml` (`THERMAL_CONF`) ou o link de máscara para `/dev/null` (`MASK_LINKS`). Reaproveite os testes de existência que a função já faz.

A detecção de `mode` e `persist` não muda. Com `supported` False, o modo continua sendo lido do mesmo jeito: é ele que mostra o resto de ajuste antigo.

### 2.2 `active_summary(status)`

- Com `supported` True: como hoje.
- Com `supported` False:
  - se `leftover` for True, um único item: `"thermald: ajuste antigo do app sem efeito (CPU AMD; use Restaurar)"`;
  - sem `leftover`, nenhum item de thermald, nem o de `"outro"`.

### 2.3 Testes (`tests/test_tweaks.py`)

Use o tmpdir atual e acrescente `proc/cpuinfo` com o `vendor_id` de cada caso:
- AMD sem arquivos do app → `supported` False, `leftover` False, `active_summary` sem item de thermald;
- AMD com drop-in de `run` → `leftover` True e o item `"ajuste antigo do app sem efeito"`;
- Intel → `supported` True, e os testes atuais continuam iguais. Onde os testes existentes não criam `proc/cpuinfo`, o fabricante é `""`, então `supported` dá True e nada muda.

---

## 3. Aba Ajustes ([gpm/tabs/tweaks_tab.py](../gpm/tabs/tweaks_tab.py))

### 3.1 Seção do thermald com `supported` False

O título da seção continua "thermald (controle térmico da CPU)". A seção fica **recolhida** (`expanded=False`).

O conteúdo troca os rádios por:
- `info_label` com a constante `THERMALD_AMD_TEXT`:
  > "O thermald só controla CPUs Intel. Nesta CPU AMD ele sai logo depois de iniciar, e nenhum modo teria efeito. A proteção térmica da CPU é feita pelo próprio processador e pelo firmware."
- Se `leftover` for True:
  - um aviso no mesmo estilo de `OUTRO_WARN` (cor `#b36b00`), constante `THERMALD_LEFTOVER_WARN`: `"Há um ajuste antigo do thermald feito pelo app (modo: {MODE_LABELS do modo})."`;
  - um botão **"Restaurar thermald"** que chama `tweaks.thermald_restore` pelo `_run` existente, com a mensagem de sucesso `"Ajuste antigo do thermald removido."`.

Não crie `self.radios`, `self.temp_spin` nem `self.thermald_apply` nesse caso. Use um atributo, por exemplo `self.thermald_supported`, e proteja todos os pontos que hoje usam esses widgets:
- `refresh()`;
- `_update_buttons()`, onde o botão "Restaurar thermald" entra na lista de botões que dependem do helper;
- `on_thermald_apply`.

O botão precisa aparecer e sumir no `refresh()`, porque o `leftover` muda depois de restaurar. Crie o botão e o aviso sempre que `supported` for False, com `set_no_show_all(True)`, e controle a visibilidade no `refresh()`, como já se faz com `thermald_warn`.

`supported` não muda com o app aberto: decida a estrutura uma vez, no `__init__`, como já se faz com `pl1_available`.

### 3.2 Intro e tooltip

`INTRO` e o tooltip de "Manter após reiniciar" passam a listar só o que existe na máquina. Gere os dois textos com uma função a partir de `thermald_supported` (com o thermald instalado) e de `pl1_available`.

- Intro, Intel com PL1 (texto de hoje, sem mudança):
  > "Ajustes do sistema (thermald, limite de potência PL1 da CPU e THP) que valem na hora, sem reiniciar. Por padrão duram até reiniciar; marque 'manter após reiniciar' para o sistema reaplicar no boot (o PL1 vale sempre só até reiniciar). …"
- Intro, AMD (só THP):
  > "Ajustes do sistema (THP) que valem na hora, sem reiniciar. Por padrão duram até reiniciar; marque 'manter após reiniciar' para o sistema reaplicar no boot. A seção 'Segundo plano' mexe só no seu usuário (sem senha) e já é permanente até você desmarcar. 'Restaurar tudo' desfaz tudo o que esta aba mudou."
- Tooltip, AMD: `"Vale para o botão Aplicar do THP: o sistema reaplica o ajuste no boot. As opções do segundo plano já são permanentes até você desmarcar."`

Combinações intermediárias, como Intel sem PL1 exposto, usam o mesmo padrão: cada item ausente sai do parêntese, e a menção ao PL1 sai junto com ele.

### 3.3 "Restaurar tudo"

Não muda. O helper continua removendo os arquivos do thermald em qualquer CPU (item 4.2).

### 3.4 Testes

[tests/test_gui_machine.py](../tests/test_gui_machine.py) é o único que monta abas GTK. Se ele já instancia a aba Ajustes, ou se é simples fazer isso no mesmo padrão, acrescente:
- AMD sem `leftover`: a aba monta, não existe `radios`, e `refresh()` não quebra;
- AMD com `leftover`: o botão "Restaurar thermald" fica visível.

Se montar a aba nesse teste exigir uma infraestrutura que não existe, não crie: teste só a função dos textos do item 3.2 e informe isso no retorno.

---

## 4. Helper root ([helpers/gpm-helper](../helpers/gpm-helper))

O helper roda com `-I` e não importa `gpm`, então a leitura do fabricante é duplicada nele, de propósito e mínima.

### 4.1 `thermald-mode` recusa CPU AMD

- Constante `CPUINFO = "/proc/cpuinfo"` e função `_cpu_is_amd(cpuinfo)`: True só com `vendor_id` igual a `AuthenticAMD`.
- `cmd_thermald_mode` ganha o parâmetro `cpuinfo=CPUINFO`, para teste. Depois de validar os argumentos e **antes** de gravar qualquer arquivo ou chamar o systemctl: se a CPU for AMD, `fail(3, "thermald não controla CPU AMD")`. O código 3 segue o padrão "recurso ausente" do `rapl-pl1-max`.

### 4.2 Restaurações não mudam

`thermald-restore` e `tweaks-restore-all` continuam funcionando em qualquer CPU. É assim que o resto de ajuste antigo sai. O `restart thermald` que o restore já faz quando a unidade está `enabled` é inofensivo no AMD: o thermald sobe e sai com 0.

### 4.3 Testes (`tests/test_helper_tweaks.py`)

- `thermald-mode no-adaptive run` com cpuinfo AMD → 3, nenhum arquivo criado no tmpdir e nenhuma chamada ao systemctl falso;
- o mesmo com cpuinfo Intel → comportamento atual. Os testes existentes passam um cpuinfo Intel, ou a função trata arquivo ausente como "não AMD", e os testes atuais continuam iguais;
- `thermald-restore` com cpuinfo AMD e drop-in presente → 0 e drop-in removido. O restore não recebe `cpuinfo`: o teste só confirma que nada o bloqueia.

---

## 5. Diagnóstico

### 5.1 Snapshot ([gpm/diag/collectors/snapshot.py](../gpm/diag/collectors/snapshot.py), `cpu_power_snapshot`)

- Novo parâmetro `cpuinfo="/proc/cpuinfo"`.
- Se `cpu_vendor(cpuinfo)` for `"amd"`, `thermald` fica None, sem chamar o systemctl. Com isso, `rules.py` nunca deduz "thermald parado" de um thermald que só não roda nesta CPU: hoje, sem `tweaks` no snapshot e com `active` False, o modo vira `"stopped"`.
- Acrescente `"cpu_vendor"` ao dict devolvido (`"intel"`, `"amd"` ou `""`). Os itens 5.2 e 5.3 usam esse campo.

### 5.2 Regra "CPU presa" ([gpm/diag/rules.py](../gpm/diag/rules.py))

A regra depende só de `cpu_freq`, que vem do `CpuCollector` comum, então ela pode disparar no AMD. Hoje os textos falam em "limite de potência do notebook (thermald/firmware)".

Com `cp.get("cpu_vendor") == "amd"`:
- **why**: `"O FPS fica limitado pela CPU, que ficou bem abaixo do clock máximo com a GPU folgada. Em CPUs AMD isso costuma vir da temperatura (Tctl alto), do perfil de energia (governor ou EPP fora de performance) ou de limites da BIOS (PPT/Eco Mode)."` Os acréscimos de avisos `pl1` e `throttle` não se aplicam, porque no AMD esses avisos não existem.
- **action**: `"Confira na aba Máquina o governor e o EPP da CPU (o esperado para jogar é performance), veja a temperatura da CPU nesta sessão e, se a BIOS tiver Eco Mode ou limite de PPT ligado, teste sem ele. Também ajuda limitar o FPS nos menus."`
- O título não muda.

Para os outros fabricantes, o texto de hoje fica como está.

### 5.3 Verificação ([gpm/diag/verify.py](../gpm/diag/verify.py), `check_thermald`)

Se o snapshot de início tiver `tweaks.thermald.supported` False e o `mode` não for `padrao` (ou seja, há resto de ajuste antigo):
- devolva um item `"thermald"`, onde `"Ajustes"`;
- esperado: `"sem ajuste do thermald (CPU AMD)"`;
- observado: `"ajuste antigo do app presente, sem efeito: o thermald não controla CPU AMD"`;
- status `"sem_efeito"`. Assim ele entra na lista "o que não surtiu efeito", com a ação "Restaurar thermald" na aba Ajustes, se a verificação tiver campo para ação.

Com `supported` False e `mode` igual a `padrao`, devolva None, como hoje.

### 5.4 Testes (`tests/test_diag.py` e `tests/test_verify.py`)

- `cpu_power_snapshot` com cpuinfo AMD → `thermald` None e `cpu_vendor` `"amd"`, sem chamar o systemctl (mock de `_run`);
- "CPU presa" com `cpu_vendor` `"amd"` → why menciona `Tctl` e não menciona `thermald` nem `notebook`; action menciona `EPP`;
- "CPU presa" sem `cpu_vendor` (snapshots antigos) → texto atual;
- `check_thermald` com `supported` False e `mode` `"custom"` → `sem_efeito`; com `mode` `"padrao"` → None.

---

## Fora do escopo

- Controles de CPU AMD (EPP, governor, Tctl no diagnóstico como substituto do PROCHOT) e de GPU AMD (limite de potência, undervolt). Ficam para uma especificação própria, depois das sessões de diagnóstico no desktop.
- Desinstalar ou mascarar o thermald no AMD. O app não mexe nele: o pacote vem da distribuição e não atrapalha.

## Critério de aceite

No desktop AMD, com `python3 app.py`:
1. Aba Ajustes: a seção do thermald aparece recolhida, só com o texto explicativo e sem rádios. A intro fala só em THP.
2. "Ajustes ativos" não cita o thermald.
3. Com um drop-in antigo criado à mão em `/run/systemd/system/thermald.service.d/zz-gpm-tweak.conf`, aparecem o aviso e o botão "Restaurar thermald". O botão remove o arquivo, e o aviso some no refresh.
4. `pkexec gpm-helper thermald-mode no-adaptive run` sai com 3 e a mensagem `thermald não controla CPU AMD`.
5. Todos os testes passam.
