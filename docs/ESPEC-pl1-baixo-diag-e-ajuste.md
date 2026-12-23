# ESPEC: PL1 baixo (aviso no diagnóstico e "PL1 no máximo" na aba Ajustes)

## Contexto

Sessão real de 2026-12-23 08:21 (LOTF2, notebook i7-13620H):
- a CPU ficou presa em ~2,2 GHz a 72 °C, sem throttling térmico, com a GPU a 63%;
- o thermald estava sem `--adaptive`, então não era ele.

A causa: depois do boot, o firmware/EC deixou o PL1 em 20 W (MMIO) e 55 W (MSR). Na véspera era 45/200 W.
- `constraint_0_max_power_uw` é 45000000 nos dois domínios. O hardware aceita 45 W.
- Vale o menor PL1 entre os dois domínios, e quem limita é o MMIO a 20 W.
- Não há platform profile exposto (`acer_wmi` deste modelo não tem), e o thermald não registrou nada.

Duas entregas:
- **A**: o diagnóstico mostra o PL1 efetivo e o máximo, e diz claramente quando o PL1 baixo é a causa.
- **B**: a aba Ajustes ganha "PL1 no máximo" (até reiniciar), com restauração. Também entra em "Restaurar tudo".

Leia antes: [ESPEC-aba-ajustes-thermald-thp-overlay.md](ESPEC-aba-ajustes-thermald-thp-overlay.md), que tem os padrões da aba, do helper e do estado do THP original. Siga os mesmos padrões.

Testes: `python3 -m unittest discover -s tests`. Todos os existentes devem continuar passando.

---

## A. Diagnóstico

### A1. `read_rapl` lê o máximo ([gpm/diag/collectors/system.py](../gpm/diag/collectors/system.py))

- Para o constraint `long_term`, leia também `constraint_{n}_max_power_uw`. Se for um inteiro maior que 0, inclua `"pl1_max_w"` (W, uma casa decimal) no dict.
- Sem o arquivo, ou com valor 0, não inclua a chave. As fixtures atuais não têm o arquivo, e os testes de igualdade existentes continuam valendo.
- O `short_term` não ganha máximo. No hardware real o valor é 0.

### A2. `CpuPowerCollector.tick`

- Hoje ele faz `values.update(mmio)`. Restrinja a `pl1_w` e `pl2_w`, para o `pl1_max_w` não virar coluna no CSV.
- O resto não muda.

### A3. Função `pl1_limit(cp)` ([gpm/diag/rules.py](../gpm/diag/rules.py))

`cp` é `snapshot["cpu_power"]`. A função devolve `{"effective_w", "max_w", "low"}`, ou None se faltar dado:
- `effective_w`: o menor `pl1_w` entre `rapl_mmio` e `rapl_msr` que existam;
- `max_w`: o menor `pl1_max_w` disponível entre os dois domínios; sem nenhum, a função devolve None;
- `low`: `effective_w < 0.8 * max_w`.

Exemplos:
- MMIO 20/max 45 e MSR 55/max 45 → `effective_w` 20, `max_w` 45, `low` True;
- MMIO 45/max 45 e MSR 200/max 45 → `effective_w` 45, `low` False.

### A4. Regra "CPU presa" (mesma função de recomendações)

Quando `pl1_limit(cp)` tiver `low` True:
- **why** começa com: `"O FPS fica limitado pela CPU. O limite de potência da CPU (PL1) estava em {eff:.0f} W, abaixo do máximo de {max:.0f} W que o processador aceita: é ele que segura o clock."`
  - Os acréscimos de avisos `pl1` e `throttle` continuam depois disso, como hoje.
- **action** vira: `"Na aba Ajustes, use 'PL1 no máximo' (vale até reiniciar) e compare numa nova sessão. Se o PL1 voltar a cair sozinho, verifique o modo de desempenho do notebook (tecla ou aplicativo do fabricante) e desligue o notebook por completo, com o carregador ligado, antes de ligar de novo."`
  - Esta ação tem prioridade sobre a sugestão de parar o thermald adaptive.
  - Se o thermald estiver ativo com `--adaptive`, acrescente: `" O thermald --adaptive também pode baixar o PL1: prefira o modo sem --adaptive."`

Quando `low` for False ou `pl1_limit` devolver None, o comportamento atual não muda.

### A5. Recomendação própria quando "CPU presa" não disparou

Se `low` for True e a regra "CPU presa" não gerou recomendação nesta sessão:
- **título**: `"Limite de potência da CPU abaixo do máximo (PL1 {eff:.0f} W de {max:.0f} W)"`;
- **why**: `"Com o PL1 baixo a CPU não sustenta clock alto em carga, e jogos limitados pela CPU perdem FPS."`;
- **action**: a mesma da A4, inclusive o acréscimo do thermald adaptive.

Nunca gere as duas recomendações na mesma sessão.

### A6. Linha no resumo ([gpm/diag/report.py](../gpm/diag/report.py), `build_summary`)

- Se `pl1_limit(snapshot_start["cpu_power"])` não for None, insira a linha logo depois de "Jogo detectado" e de "Ajustes ativos", se esta existir:
  `- Limite de potência da CPU (PL1): {eff:.0f} W (máximo {max:.0f} W)`
- Com `low`, acrescente ` — abaixo do máximo`.
- Importe `pl1_limit` de `rules`, ou coloque a função num módulo que os dois já importam. Não duplique a lógica.

### A7. Testes (em `tests/test_diag.py`)

- `read_rapl` com `constraint_0_max_power_uw` = 45000000 inclui `pl1_max_w: 45.0`; com 0, não inclui.
- O collector não grava `pl1_max_w` em `latest["cpupower"]`.
- `pl1_limit`: o caso 20/55 com máximo 45 (low), o caso 45/200 (não low), sem máximo (None) e só MMIO.
- "CPU presa" com PL1 low: why menciona `20 W` e `45 W`, e action menciona `PL1 no máximo`.
- Recomendação própria quando a CPU não está presa e o PL1 está low. Garantia de nunca haver as duas juntas.
- Linha do resumo com e sem `— abaixo do máximo`.

---

## B. Aba Ajustes: "PL1 no máximo"

O ajuste vale **só até reiniciar**. O firmware reescreve o PL1 no boot e não há persistência. A opção "Manter após reiniciar" não se aplica a ele; diga isso no tooltip.

### B1. Helper root ([helpers/gpm-helper](../helpers/gpm-helper))

Domínios fixos, num dict no topo: `RAPL_DOMAINS = {"mmio": "/sys/class/powercap/intel-rapl-mmio:0", "msr": "/sys/class/powercap/intel-rapl:0"}`. As funções recebem esse dict como parâmetro (para teste com tmpdir), como nos comandos existentes.

Utilitário interno `_pl1_paths(base)`:
- procura n em 0..3 com `constraint_{n}_name` == `long_term`;
- devolve `(limit_path, max_uw)`, ou None se o domínio não existe.
- `max_uw` é o inteiro de `constraint_{n}_max_power_uw`. Valor 0 ou arquivo ausente vira None.

Comandos novos:

1. `gpm-helper rapl-pl1-max`
   - Sem argumentos; com argumento → código 2.
   - Para cada domínio existente com `max_uw`: se o valor atual for **menor** que `max_uw`, escreve `max_uw`. Nunca baixa um valor.
   - Sem nenhum domínio Intel → código 3 com `"sem RAPL Intel"`.
   - Falha de escrita → código 4 com a mensagem do OSError. Exemplo: o firmware travou o limite (lock).
   - Nada para mudar → código 0.
2. `gpm-helper rapl-pl1-restore <mmio_uw|-> <msr_uw|->`
   - Exatamente 2 argumentos. `-` significa não mexer no domínio.
   - Cada valor é inteiro (só dígitos) no intervalo de 5000000 até `max_uw` do domínio. Sem `max_uw`, o teto é 250000000.
   - Fora disso → código 2.
   - Escreve o valor no `limit_path` do domínio.
   - Domínio ausente com valor diferente de `-` → código 3.
3. `tweaks-restore-all` passa a aceitar, opcionalmente, os dois argumentos do restore do PL1: `tweaks-restore-all <enabled> <defrag> [<mmio_uw|-> <msr_uw|->]`.
   - Com 2 argumentos, comporta-se como hoje.
   - Com 4, também restaura o PL1. Continua mesmo se thermald ou THP falharem, e agrega as mensagens como já faz.
   - Com 3 ou com mais de 4 → código 2.

Atualize a docstring de uso no topo e o `main`.

Testes novos em `tests/test_helper_tweaks.py`, no estilo dos existentes, com tmpdir imitando `/sys/class/powercap`:
- `rapl-pl1-max` sobe de 20 para 45 W e não mexe no MSR a 55 W quando o máximo é 45 W;
- sem RAPL → 3;
- argumentos extras → 2;
- restore com valor válido, com valor acima do máximo (2), com valor não numérico (2) e com `-`;
- restore-all com 2 e com 4 argumentos, e com 3 argumentos (2).

### B2. [gpm/tweaks.py](../gpm/tweaks.py)

Constantes:
- `RAPL_DOMAINS`, os mesmos caminhos relativos ao root, com as mesmas chaves `mmio` e `msr`;
- `BOOT_ID = "/proc/sys/kernel/random/boot_id"`.

`rapl_status(root="/", state_dict=None)` devolve:
```
{"available": bool,
 "domains": {"mmio": {"pl1_uw": int, "max_uw": int|None}, "msr": {...}},   # só os que existem
 "effective_w": float|None,    # menor pl1 entre os domínios
 "max_w": float|None,          # menor max_uw entre os domínios que têm, em W
 "below_max": bool,            # effective_w < 0.95 * max_w
 "raised": bool}               # há original salvo DESTE boot e algum domínio está acima do original
```
- Leitura sem root, como `read_rapl`. Use `_p(root, ...)`.
- Sem domínio Intel → `available` False e o resto vazio ou None.

Original no estado do app, no mesmo padrão do THP:
- `remember_rapl_original(state_dict, status, boot_id)`:
  - guarda `state_dict["tweaks"]["rapl_original"] = {"boot_id": ..., "mmio_uw": ..., "msr_uw": ...}`;
  - guarda o valor atual só dos domínios que o helper vai mudar (atual < max); os demais ficam None;
  - não sobrescreve se já existe original **do mesmo boot**;
  - original de outro boot é substituído.
- `rapl_original(state_dict, boot_id)` → `(mmio_uw|None, msr_uw|None)` se o original for do boot atual e tiver pelo menos um valor; senão None.
- `forget_rapl_original(state_dict)`.
- `read_boot_id(root="/")` → string sem espaços, ou `""`.

`tweaks_status(run, root, state_dict=None)` ganha a chave `"rapl"`, com `rapl_status(root, state_dict)`.
- Quando `state_dict` é None, usa `state.load()`. Cuidado com import circular: verifique se `gpm/state.py` importa algo de `tweaks`.
- O snapshot do diagnóstico já chama `tweaks_status`. Confira que continua funcionando e que o JSON do snapshot ganha `tweaks.rapl`.

`active_summary` acrescenta `"PL1 da CPU no máximo ({effective_w:.0f} W, até reiniciar)"` quando `rapl.raised` for True.

Wrappers do helper (bloqueantes, usar em thread):
- `rapl_pl1_max()`;
- `rapl_pl1_restore(mmio_uw, msr_uw)`, com None virando `"-"`;
- `restore_all(enabled, defrag, rapl=None)`, que acrescenta os dois argumentos quando `rapl` não for None.

Testes em `tests/test_tweaks.py`:
- `rapl_status` com tmpdir: 20/45 → `below_max`; 45/45 → não;
- original salvo e reconhecido no mesmo boot; ignorado com outro boot_id;
- `raised` True depois de subir o valor no tmpdir;
- `active_summary` com `raised`;
- `restore_all` monta os argumentos certos, com `helper.run_helper` mockado.

### B3. Aba ([gpm/tabs/tweaks_tab.py](../gpm/tabs/tweaks_tab.py))

Nova seção (expander) **"Limite de potência da CPU (PL1)"**, entre thermald e THP. Só é criada se `rapl_status()["available"]`.

Conteúdo:
- Label de estado (selecionável): `PL1 atual: 20 W (máximo 45 W) · abaixo do máximo`.
  - Com `raised`: `· no máximo até reiniciar`.
  - Com tudo no padrão e no máximo: só os valores.
- Botão **"PL1 no máximo"**, com tooltip `"Sobe o limite de potência sustentada da CPU até o máximo que o processador aceita. Vale até reiniciar."`.
  - Antes de chamar o helper: `remember_rapl_original(st, rapl_status, read_boot_id())` e `state.save(st)`.
  - Mensagem de sucesso: `"PL1 no máximo ({max} W) até reiniciar."`.
  - Insensível quando `below_max` é False.
- Botão **"Restaurar PL1"**:
  - chama `rapl_pl1_restore` com o original do boot atual;
  - depois do sucesso, chama `forget_rapl_original`;
  - fica insensível sem original do boot atual, com tooltip `"Sem valor original salvo neste boot: nada para restaurar."`.
- Texto informativo (`info_label`), constante `PL1_TEXT`:
  > "O PL1 é a potência que a CPU pode sustentar por tempo longo. Alguns notebooks voltam do boot com o PL1 abaixo do máximo (modo econômico do firmware), e a CPU fica presa em clock baixo mesmo fria. Subir até o máximo aumenta calor e ruído da ventoinha; a proteção por temperatura do processador continua ativa. O firmware ou o thermald --adaptive podem baixar o PL1 de novo durante o jogo: o diagnóstico avisa quando isso acontece. Não persiste: o firmware redefine o valor a cada boot."

Integração:
- `refresh()` atualiza a seção.
- `_update_buttons()` inclui os dois botões. Sem helper, aplique o mesmo tooltip `NO_HELPER_TIP`.
- `on_restore_all`:
  - se houver original do PL1 do boot atual, passa `rapl=orig` para `restore_all` e chama `forget_rapl_original` depois do sucesso, junto com o THP;
  - sem original, chama como hoje.
- O tooltip de "Manter após reiniciar" passa a dizer: `"Vale para os botões Aplicar do thermald e do THP: o sistema reaplica o ajuste no boot. O PL1 vale sempre até reiniciar."`.
- O texto INTRO da aba, se listar o que a aba controla, deve citar o PL1.

Não há teste de GUI novo obrigatório. Se `tests/test_gui_machine.py` tiver um padrão fácil de seguir para a aba Ajustes, um teste de construção da aba com RAPL fake é bem-vindo, mas é opcional.

---

## Fora do escopo

- Persistir o PL1 no boot (unit do systemd). Fica para depois, se o problema se repetir.
- Mexer no PL2, ou forçar o MSR para baixo quando está acima do máximo.
- AMD: o RAPL da AMD não é exposto assim; o usuário trata AMD no desktop.

## Depois de implementar

Rode os testes e liste os arquivos alterados. Não faça commit. Lembre que o app roda da cópia instalada: para testar no hardware é preciso rodar `./install.sh`, que também reinstala o helper.
