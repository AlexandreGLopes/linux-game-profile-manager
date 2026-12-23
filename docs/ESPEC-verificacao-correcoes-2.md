# ESPEC: correções da verificação, sessão de 2026-12-23 11:26

## O que a sessão mostrou

1. **O meio-termo agora funciona**: mediana de 85 °C e PL1 entre 22 e 45 W.
   - Os avisos de PL1 em queda saem como se fossem problema, um grupo por valor: `"…baixou de 45 W para 38 W…"`, `"…para 34 W…"` e assim por diante. Com o meio-termo ativo, isso é o efeito esperado.
2. **O gnome-software reapareceu.** No journal (`journalctl --user`) aparece às 11:30:13: `Activating service name='org.gnome.Software' requested by … comm="/usr/bin/gnome-shell"`.
   - Quem abriu foi a **busca do gnome-shell** (o provedor de busca do gnome-software), quando o usuário abriu a visão geral. O processo é filho do `systemd --user`.
   - O autostart oculto não impede isso. Hoje `org.gnome.desktop.search-providers disabled` está vazio.
   - A verificação disse "fechado" porque só olha o início e o fim, mas o coletor de processos o viu durante a sessão.
3. **"ibus-daemon"** apareceu na recomendação de processos externos, com a ação "Feche ibus-daemon". É o método de entrada do sistema, que não deve ser fechado.
4. **NVIDIA: limite de potência ficou "não verificável" de novo.**
   - `nvidia-smi` mostra `power.limit [N/A]`, `default 60 W`, `enforced 60 W`: não há limite alterado em vigor.
   - O estado `nvidia_previous` é de um teste antigo. O limite da NVIDIA volta ao padrão a cada boot, então o item nem deveria aparecer como ativo.

Testes: `python3 -m unittest discover -s tests`. Todos os existentes devem continuar passando.

---

## 1. PL1 em queda quando o meio-termo está ativo

No `CpuPowerCollector` ([gpm/diag/collectors/system.py](../gpm/diag/collectors/system.py)):
- O texto do aviso passa a ter o detalhe **depois de dois-pontos**, para agrupar num item só:
  `"limite de potência da CPU (PL1) baixou durante a sessão: de {pico} W para {pl1} W (thermald/firmware)"`.
- O nível continua `warn`. Quando o snapshot de início tiver `tweaks.thermald.mode == "custom"`, use `"info"` e o texto:
  `"thermald (meio-termo) reduziu o PL1: de {pico} W para {pl1} W"`, com `kind` `pl1_custom`.
  - O collector tem acesso ao snapshot de início pela sessão. Se não tiver na hora do `setup`, leia em `tick`, com cache.
- Em [gpm/diag/rules.py](../gpm/diag/rules.py), a contagem de avisos `pl1` (regra "CPU presa" e `meio_termo_nao_agiu`) deve **ignorar** `pl1_custom` como aviso. A verificação do meio-termo já usa `pl1_min` e `pl1_max`.
- A seção "Avisos durante a gravação" mostra só `warn`. Confira se os `info` ficam de fora, e mantenha assim.

Testes: o texto agrupa (`warn_group_key` igual para 38 W e para 27 W); com o modo custom, sai `info` com `pl1_custom`.

## 2. gnome-software aberto pela busca do sistema

### 2a. Nova opção na seção Segundo plano ([gpm/background.py](../gpm/background.py) e aba)

Check **"Não abrir pela busca do sistema"**, no subgrupo gnome-software.

Tooltip: `"A busca da visão geral (tecla Super) abre o gnome-software em segundo plano para procurar aplicativos na loja. Isto tira a loja da busca; os aplicativos instalados continuam aparecendo."`

Funções:
- `gs_search_disabled(run)`: True se `org.gnome.Software.desktop` estiver na lista `gsettings get org.gnome.desktop.search-providers disabled`.
  - Faça o parse da lista no formato GVariant: `@as []` ou `['a.desktop', 'b.desktop']`.
  - Se a schema não existir, devolva None e esconda a opção.
- `gs_search_set(disable, run)`:
  - lê a lista;
  - ao desativar, acrescenta `org.gnome.Software.desktop` sem duplicar; ao reativar, remove;
  - grava com `gsettings set org.gnome.desktop.search-providers disabled "<lista>"`, formatada como `['a', 'b']`, ou `@as []` quando ficar vazia;
  - não mexe nos outros itens da lista.
- Estado: `state_dict["background"]["gs_search_added"] = True` quando o app acrescentou o item. O restore só remove o item se foi o app que acrescentou.
- `background_status` ganha `gs.search_disabled`. `active_summary` ganha `"gnome-software fora da busca"`, e `background_restore_all` desfaz isto.

### 2b. Verificação

O coletor de processos externos já vê o gnome-software durante a sessão. Use os avisos `proc` com `top` de `ExternalProcessCollector`.

Os checks `check_gs_session` e `check_gm_quit_gs` ([gpm/diag/verify.py](../gpm/diag/verify.py)) passam a considerar também esse sinal:
- se o gnome-software apareceu em algum aviso `proc` da sessão, o resultado é **parcial**, com o observado:
  `"apareceu durante a sessão (aberto pela busca do sistema ou pela loja)"`;
- se a opção 2a estiver desligada, acrescente: `"; ative 'Não abrir pela busca do sistema'"`.

Mesmo com o início e o fim fechados, o resultado não pode ser "efetivo" nesse caso.

Testes para os dois checks.

## 3. ibus-daemon como processo do sistema

Acrescente `ibus-daemon`, `ibus-x11`, `ibus-extension-gtk3` e `ibus-engine-simple` a `SYSTEM_PROCS` ([gpm/diag/rules.py](../gpm/diag/rules.py)). Teste.

## 4. Ajustes da NVIDIA presos ao boot

O limite de potência e o travamento de clock da NVIDIA voltam ao padrão a cada boot.

- Em [gpm/tabs/nvidia_panel.py](../gpm/tabs/nvidia_panel.py), `_remember` passa a gravar `nvidia_previous["boot_id"] = tweaks.read_boot_id()`.
- Uma função `nvidia_previous_current(state_dict)` em [gpm/tweaks.py](../gpm/tweaks.py) devolve o `nvidia_previous` só se o `boot_id` for o do boot atual. Senão, devolve None. Um registro sem `boot_id` (gravado antes desta mudança) também é tratado como de outro boot.
- Use essa função:
  - no `machine_state` do snapshot ([gpm/diag/collectors/snapshot.py](../gpm/diag/collectors/snapshot.py)), para que só vá para o snapshot o registro do boot atual;
  - no painel NVIDIA, onde ele decide se mostra "restaurar" ou outra informação baseada em `nvidia_previous`. Confira os usos com grep.
- Teste: `boot_id` igual → devolve o registro; diferente ou ausente → None.

---

## Depois de implementar

Rode os testes duas vezes e liste os arquivos alterados. Não faça commit.
