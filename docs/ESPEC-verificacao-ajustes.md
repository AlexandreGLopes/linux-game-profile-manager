# ESPEC: verificação de tudo o que está ativo, com o efeito observado

## Contexto

Hoje o resumo da sessão:
- verifica as variáveis e os wrappers do comando da Steam (tabela "Configuração efetiva do jogo");
- **lista** os ajustes da aba Ajustes ("Ajustes ativos"), sem verificar o efeito;
- não diz nada dos ajustes da aba Máquina (NVIDIA, perfil de energia, ntsync, zram);
- não confirma o efeito real das opções do perfil. Exemplos: o MangoHud carregou no processo? O overlay da Steam saiu mesmo? O limitador segurou o FPS?

O usuário quer ver tudo o que está ativo, em todas as abas, com uma verificação. No fim, uma lista do que **não surtiu efeito**.

O caso real que motivou o pedido: o meio-termo do thermald ficou "ativo" e sem efeito por várias sessões, e só um log de debug mostrou isso.

Leia antes: [gpm/diag/report.py](../gpm/diag/report.py), [gpm/diag/launch.py](../gpm/diag/launch.py), [gpm/diag/rules.py](../gpm/diag/rules.py), [gpm/diag/collectors/snapshot.py](../gpm/diag/collectors/snapshot.py), [gpm/diag/session.py](../gpm/diag/session.py) e [gpm/tweaks.py](../gpm/tweaks.py).

Testes: `python3 -m unittest discover -s tests`. Todos os existentes devem continuar passando.

---

## 1. Modelo

Novo módulo `gpm/diag/verify.py`, puro e sem Gtk. Cada verificação devolve um dict ou None. None significa que o item não está ativo e fica fora da lista.

```
{"name": "Meio-termo do thermald (85 °C)",   # texto curto
 "where": "Ajustes",                          # Ajustes | Máquina | Steam (perfil) | Sistema
 "expected": "segurar a CPU perto de 85 °C",
 "observed": "mediana 89 °C, PL1 fixo em 45 W",
 "status": "efetivo" | "sem_efeito" | "parcial" | "nao_verificavel"}
```

Função principal: `build_checks(snap_start, snap_end, launch_info, probe, stats, events, state_dict) -> list[dict]`.
- `stats` vem das funções de `report.py` que já existem: `cpu_thermal_stats`, `cpu_freq_stats` e as estatísticas de frametime da gameplay. Mais `gpu_clock_stats` (item 3.10).
- `probe` vem do item 2.
- **Ordem:** os itens com `sem_efeito` primeiro, depois `parcial`, depois `nao_verificavel`, depois `efetivo`. Dentro de cada grupo, a ordem da lista do item 3.

Textos de situação (constante `STATUS_TEXT`):
- `efetivo`: `✓ efetivo`
- `parcial`: `◐ parcial`
- `sem_efeito`: `✗ sem efeito`
- `nao_verificavel`: `? não verificável`

## 2. Sonda do processo do jogo (`probe`)

Em [gpm/diag/launch.py](../gpm/diag/launch.py), nova função `probe_process(pid, proc="/proc")`. Ela roda no mesmo momento em que `capture` é chamada e devolve:
```
{"libs": {"mangohud": bool, "steam_overlay": bool},      # /proc/<pid>/maps
 "ntsync_fd": bool | None,                                 # /proc/<pid>/fd -> /dev/ntsync
 "steam_silent": bool | None}                              # /proc/<pid steam>/cmdline tem -silent
```

Detalhes:
- **maps:** procure, só no nome do arquivo, `libMangoHud` (`mangohud`) e `steamoverlayvulkanlayer` (`steam_overlay`). Leia em streaming: o arquivo pode ser grande.
  - O processo detectado é o `.exe` sob o Proton. As camadas Vulkan são carregadas nele, então os maps dele servem.
  - Se não der para ler, as duas chaves ficam None.
- **ntsync_fd:** True se algum `readlink` em `/proc/<pid>/fd/*` der `/dev/ntsync`.
  - Erro de permissão ou processo que acabou → None.
  - O processo é do próprio usuário, então a leitura deve funcionar.
- **steam_silent:** procure o processo cujo `comm` é `steam` e cujo `cmdline`, separado por NUL, inclui o executável `steam`. Use o primeiro encontrado. True se algum argumento for `-silent`; None se não houver processo Steam.
  - Exemplo real: `.../steamrt64/steam -nominidumps -nobreakpad -silent`.

A sessão guarda o resultado em `session.launch_probe`. Ele também vai para o `launch.json`, numa chave `probe`.

Rode a sonda **uma segunda vez** perto do fim da sessão, se o jogo ainda estiver vivo, e combine com OR. Motivo: o MangoHud às vezes carrega depois do primeiro instante. Se for complicado achar o momento certo, use só o momento da captura e deixe um comentário no código.

## 3. Verificações (uma função `check_*` por item, cada uma com teste)

### Aba Ajustes
1. **thermald** (`snap_start.tweaks.thermald`, quando o modo não é `padrao`):
   - **sem --adaptive:** efetivo se o `ExecStart` não tem `--adaptive` **e** o thermald está ativo.
   - **parado:** efetivo se `active` é False.
   - **meio-termo:**
     - sem efeito nas mesmas condições da recomendação "meio-termo não agiu", que já está em `rules.py`. Extraia a condição para uma função comum; não duplique;
     - efetivo se o PL1 variou (`pl1_min < pl1_max`) ou se a mediana da temperatura ficou em T + 3 ou menos;
     - observado: `mediana X °C, PL1 min–max W`.
   - **alterado fora do app:** não verificável, com o observado igual ao `ExecStart`.
2. **PL1 no máximo** (`tweaks.rapl.raised`):
   - efetivo se o `pl1_min` da gameplay for maior ou igual a 0,95 × `max_w`;
   - parcial se caiu durante a sessão. Observado: `caiu para X W (firmware ou thermald)`.
3. **THP** (aparece na lista de ajustes ativos):
   - efetivo se `enabled` e `defrag` de `snap_end.thp` forem iguais aos de `snap_start.thp`;
   - senão, parcial: `mudou durante a sessão`.
4. **gnome-software sem baixar atualizações:** efetivo se `download_updates` for False no início e no fim.
5. **gnome-software fora da sessão:**
   - efetivo se `gs.running` for False no snapshot de início;
   - senão, parcial: `rodando (aberto manualmente ou por outro programa)`.
6. **gamemode fecha o gnome-software:**
   - só vale se o gamemode estava ativo no jogo (wrapper `gamemoderun` confirmado);
   - efetivo se `gs.running` for False no snapshot de fim;
   - sem efeito se ainda estava rodando.
7. **Steam abre na bandeja:**
   - efetivo se `probe.steam_silent` for True;
   - sem efeito se for False. Observado: `Steam aberta sem -silent (por outro atalho, ou o atalho foi reescrito)`;
   - não verificável se for None.

### Aba Máquina
8. **zram** (`tweaks.zram_managed()` no início, ou `snap.swap.zram`):
   - efetivo se `snap_start.swap.zram`;
   - sem efeito se o app gerencia o zram, mas não há zram ativo.

   Para isso, inclua `zram_managed` no `tweaks_status()`, como `"zram": {"managed": bool}`, para ir junto no snapshot.
9. **Perfil de energia** (o estado do app tem `system_power_profile_previous`, ou seja, o app aplicou `performance`): efetivo se `snap_start.powerprofile == "performance"`. Ponha o valor do estado no snapshot (`snap["machine_state"]`), lendo-o em `take_snapshot` pelo `state.load()`.
10. **NVIDIA: clocks travados** (`state.nvidia_previous.locked` com [min, max]):
    - efetivo se, nas amostras de gameplay com a GPU a 50% ou mais, a mediana do `sclk` estiver dentro de [min − 30, max + 30];
    - parcial se estiver abaixo, com o observado `abaixo do mínimo travado (limite de potência ou térmico)`.

    Crie `gpu_clock_stats(rings)` em `report.py`, no estilo das outras.
11. **NVIDIA: limite de potência** (`state.nvidia_previous.power_limit` existe, ou seja, o app mudou o limite):
    - efetivo se `snap_start.nvidia.power_requested` for diferente do padrão (`power_limits.default`);
    - observado: `pedido X W (padrão Y W)`.
12. **ntsync** (`snap.ntsync` True):
    - efetivo se `probe.ntsync_fd` for True;
    - sem efeito se for False. Observado: `o jogo não abriu /dev/ntsync (versão do Proton sem ntsync ou desligado)`;
    - não verificável se for None.
13. **AMD** (`snap.amd` com nível diferente de `auto`): não verificável, com o observado `nível X, perfil Y`. Isso fica para o desktop, como combinado com o usuário: só listar.

### Perfil (aba Steam)
14. **Variáveis e wrappers:** um item por linha da tabela "Configuração efetiva", resumidos num item só: `Variáveis do comando: N aplicadas, M com problema`.
    - efetivo se M = 0; sem efeito se M > 0. O observado traz os nomes dos itens com problema.
    - A tabela detalhada continua onde está.
15. **MangoHud** (`MANGOHUD=1` no comando, ou wrapper `mangohud`):
    - efetivo se `probe.libs.mangohud` for True;
    - sem efeito se for False;
    - não verificável se for None.
16. **Overlay da Steam desligado** (`DISABLE_VK_LAYER_VALVE_steam_overlay_1=1` no comando):
    - efetivo se `probe.libs.steam_overlay` for False;
    - sem efeito se for True;
    - não verificável se for None.
17. **Limitador de FPS** (`fps_limit=N` no `MANGOHUD_CONFIG`; reuse `mangohud_fps_limit`):
    - efetivo se o FPS médio da gameplay estiver entre 0,9 × N e 1,03 × N, e o p50 do frametime em até 5% de 1000/N;
    - parcial se o FPS médio ficou abaixo de 0,9 × N. Observado: `média X fps: o jogo não chegou ao limite (CPU ou GPU)`;
    - sem efeito se ficou acima de 1,03 × N.
18. **gamemode:** já está na tabela de wrappers. Não repita, porque o item 14 já resume.

## 4. Saída no resumo

1. **Cabeçalho**, logo depois da linha "Ajustes ativos" e da linha do PL1:
   `- Verificação: {n_total} itens · {n_ef} efetivos · {n_sem} sem efeito · {n_par} parciais` (omita os grupos com zero).
2. **Seção `## Verificação dos ajustes`**, depois de "Configuração efetiva do jogo":

   | Ajuste | Onde | Esperado | Observado | Situação |
   |---|---|---|---|---|

   Use `_cell` para limitar o tamanho das células.
3. **No final do resumo**, depois de "Avisos durante a gravação", **só se houver** itens `sem_efeito` ou `parcial`:
   ```
   ## Ajustes que não surtiram efeito

   - ✗ Meio-termo do thermald (85 °C): mediana 89 °C, PL1 fixo em 45 W
   - ◐ PL1 no máximo: caiu para 30 W (firmware ou thermald)
   ```
4. Grave também `verify.json` na pasta da sessão, com a lista de checks, e inclua-o no zip de exportação. Use o mesmo mecanismo do `launch.json`.
5. O diálogo "Ver resumo" e o resumo da aba Diagnóstico não precisam de mudança: eles mostram o `summary.md`.

## 5. Testes (`tests/test_verify.py`)

- Uma função `check_*` por item, com dicts de snapshot e stats montados à mão, cobrindo cada status possível.
- `probe_process` com um `/proc` falso em tmpdir:
  - `maps` com e sem as bibliotecas;
  - `fd` com um link para `/dev/ntsync`;
  - processo `steam` com `cmdline` com e sem `-silent`.
- Ordenação de `build_checks`.
- `build_summary`: a linha de cabeçalho; a seção com a tabela; a seção final, que só aparece com itens sem efeito.

---

## Fora do escopo

- Verificar opções de dentro do jogo.
- Verificações AMD além de listar.
- Mudar a tabela "Configuração efetiva do jogo".

## Depois de implementar

Rode os testes duas vezes e liste os arquivos alterados. Não faça commit. Para testar no app real é preciso rodar `./install.sh`.
