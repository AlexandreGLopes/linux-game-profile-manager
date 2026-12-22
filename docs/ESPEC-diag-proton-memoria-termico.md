# Especificação: auxiliares do Proton, recomendação de memória e CPU no limite térmico

Origem: sessão `2026-12-22_16-50-23` (Lords of the Fallen 2, notebook Acer Nitro, i7-13620H, `thermald` parado).

O que a sessão mostrou:
- O `GameDetector` detectou primeiro o `d3ddriverquery64.exe`, um auxiliar do Proton que roda com o AppID do próprio Proton (4628710 = Proton 11, 2805730 = Proton 9). A captura da configuração efetiva desse processo emitiu o aviso falso "o comando da Steam não tem %command%": o Proton não tem opções de inicialização, e o texto vazio caiu no caso "sem %command%".
- A recomendação "Pressão de memória" disse "pouca RAM livre" com cerca de 19 GB disponíveis. Os major faults eram o jogo lendo os próprios arquivos (páginas mapeadas de arquivo), e os stalls de compactação vieram da fragmentação, não de falta de RAM.
- A CPU passou a sessão inteira a 91–92 °C, com cerca de 90 eventos/s de limitação térmica (PROCHOT). Nenhuma recomendação falou disso.

Regras gerais:
- Textos e comentários em pt-BR, no estilo do código existente.
- Testes com `unittest`: `python3 -m unittest discover -s tests` deve passar inteiro.
- Não fazer commit.
- O app só lê o estado do sistema: nada de escrever em sysfs, parar serviços ou usar sudo/helper.
- Se o código exigir uma decisão de arquitetura que esta especificação não cobre, pare e devolva a dúvida.

---

## Item 1: auxiliares do Proton e ferramentas de compatibilidade não são o jogo

### 1a. Nomes

Em `gpm/diag/collectors/processes.py`, acrescente a `WINE_NOISE`: `"d3ddriverquery64.exe"`, `"d3ddriverquery.exe"`, `"wineconsole.exe"`, `"cmd.exe"`, `"powershell.exe"`, `"msiexec.exe"` e `"vc_redist.x64.exe"`.

### 1b. AppID de ferramenta de compatibilidade

**Em `gpm/diag/launch.py`:**
- Nova função `compat_tool_name(appid, roots=None) -> str | None`. Ela devolve o nome do app se o AppID for uma ferramenta, e não um jogo.
  - Procure `appmanifest_<appid>.acf` em `steamapps/` de cada biblioteca da Steam.
  - As bibliotecas estão em `<raiz>/steamapps/libraryfolders.vdf`, com as chaves `"path"` de cada entrada. Use `parse_vdf` e as mesmas raízes de `STEAM_ROOTS`.
  - Leia `AppState → name` com `_get_ci`.
  - É ferramenta se o nome casar com `^(Proton|Steam Linux Runtime|Steamworks Common Redistributables)` (sem diferenciar maiúsculas).
  - Sem manifesto ou sem nome: `None`.
- Cache em memória por AppID, num dict no módulo, para não reler os arquivos a cada 5 s.

**Em `find_game_pids`:** depois dos filtros atuais, descarte o pid se o `STEAM_COMPAT_APP_ID` dele for de ferramenta (`compat_tool_name(...) is not None`).
- Para isso, leia o valor da variável, e não só a presença. Crie `proc_env_value(pid, key, proc)` ao lado de `proc_env_has`.
- O pid continua em `tree`, para continuar fora da lista de processos externos.
- `find_game_pids` recebe o novo parâmetro opcional `is_tool=None`, uma função `appid -> bool`, para os testes. O padrão usa `launch.compat_tool_name`.

### 1c. Comando vazio não é "sem %command%"

**Em `launch.capture`:** se `found["options"].strip() == ""`:
- `has_command = None`, `rows = []`, `wrappers = []`;
- `external = external_vars({}, env)`;
- `info["no_options"] = True`.

**No `GameDetector._capture`:**
- o aviso de `%command%` continua só para `has_command is False`;
- com `no_options`, emita só `info`: `"o jogo não tem opções de inicialização na Steam"`.

**No resumo (`launch_section`):** com `no_options`, mostre `- O jogo não tem opções de inicialização na Steam.` no lugar da tabela, e depois a lista das outras variáveis, como hoje.

### 1d. Testes

- `compat_tool_name`, com fixtures em `tests/fixtures/steam/`:
  - um `libraryfolders.vdf` com duas bibliotecas;
  - manifestos falsos para 1501750 (jogo), 4628710 (`Proton 11.0`) e 1628350 (`Steam Linux Runtime 3.0 (sniper)`);
  - jogo → `None`; Proton e runtime → o nome; AppID sem manifesto → `None`.
- `find_game_pids` com um `/proc` falso: `d3ddriverquery64.exe` com AppID de ferramenta e CPU alta, mais o jogo com CPU menor. O jogo é escolhido, e os dois ficam em `tree`.
- `capture` com `options == ""`: `no_options` verdadeiro, `has_command` `None`, e nenhum aviso de `%command%` no `GameDetector`.
- `launch_section` com `no_options`.

---

## Item 2: "Pressão de memória" só com pouca RAM de verdade

**Problema.** Em `rules.build_recommendations`, a regra de memória dispara sempre que algum stutter tem causa "memória". A causa vem de major faults, swap, stalls de compactação ou PSI (`gpm/diag/correlate.py`). Sem swap ativo, a regra ainda diz "pouca RAM livre", sem verificar a RAM livre.

**Mudança.**

1. Novo parâmetro opcional `mem_stats=None` em `build_recommendations`, calculado em `report.py` a partir de `session.rings["mem"]`. É um dict com:
   - `min_avail_mb`: o mínimo de `avail_mb`;
   - `total_mb`: o `MemTotal` de `/proc/meminfo` em MB, lido em `report.py` com `sysinfo.read`, ou `None`;
   - `swap_activity`: `True` se alguma amostra tiver `pswpin_s` ou `pswpout_s` acima de 0.

   Confira os nomes reais das colunas em `MemoryCollector`. Com menos de 10 amostras, passe `None`.

2. "RAM folgada" = `min_avail_mb >= max(2048, 0.10 * total_mb)`. Sem `total_mb`, use só `>= 2048`.

3. A regra atual de "Pressão de memória" passa a disparar só se **não** for RAM folgada, ou se `mem_stats` for `None` (comportamento antigo). A frase "pouca RAM livre faz o kernel descartar páginas do jogo" só aparece nesse caso.

4. Com RAM folgada, os stutters de causa "memória" entram em duas recomendações novas, conforme o detalhe da causa:
   - **Algum detalhe é "compaction/allocation stall":**
     - título: `"Stalls de compactação de memória (com RAM sobrando)"`;
     - why: `f"{n} stutters coincidiram com o kernel compactando memória para montar páginas grandes (THP). Havia {min_avail_mb/1024:.0f} GB livres: é fragmentação, não falta de RAM."`;
     - action: se `snapshot["thp"]["defrag"]` não for `"never"` nem `"defer"`, `f"O THP está com defrag={defrag}. Teste defrag=defer (o kernel compacta em segundo plano em vez de travar quem pediu memória): echo defer | sudo tee /sys/kernel/mm/transparent_hugepage/defrag. Vale até o próximo boot."`; senão, `"O defrag do THP já está em {defrag}; acompanhe se os stalls continuam."`;
     - `n` = número de stutters com esse detalhe.
   - **Algum detalhe é "major faults":**
     - título: `"Leituras dos arquivos do jogo durante o jogo (major faults)"`;
     - why: `f"{n} stutters coincidiram com o jogo lendo dados do disco por páginas mapeadas (major faults). Havia RAM sobrando, então não é falta de memória: é o jogo carregando o mundo (streaming)."`;
     - action: `"Não há o que ajustar na RAM. O que ajuda é CPU com folga para descomprimir esses dados (veja as recomendações de CPU) e o jogo instalado num SSD NVMe."`
   - Detalhes que começam com "GTT" continuam na regra de VRAM, que já existe. Detalhes "swap" e "pressão de memória (PSI)" com RAM folgada não geram recomendação: são raros e ambíguos.

5. Leia `correlate.py` para pegar os textos exatos de `detail` e casar por `startswith`. Não copie números do texto.

**Testes:**
- `mem_stats` com 19 GB livres + stutters com "major faults": não há "Pressão de memória", há a recomendação de leituras de arquivo.
- O mesmo com "compaction/allocation stall" e `thp.defrag = "defer+madvise"`: há a recomendação de compactação com o comando `defer`. Com `defrag = "defer"`: a ação diz que já está em `defer`.
- `mem_stats` com 500 MB livres: "Pressão de memória" como hoje.
- `mem_stats=None`: comportamento antigo.

---

## Item 3: CPU no limite térmico durante a sessão

**Em `rules.build_recommendations`, regra nova.** Ela usa os avisos `throttle` do `CpuPowerCollector` e as amostras de temperatura.

1. Novo parâmetro opcional `cpu_thermal=None`, calculado em `report.py` a partir de `session.rings["cpupower"]`:
   - `pkg_temp_p50`: mediana de `pkg_temp_c`;
   - `throttle_frac`: fração das amostras com `pkg_throttle_s > 0`;
   - `samples`: número de amostras.

   Com menos de 30 amostras, `None`.

2. Dispara se `throttle_frac >= 0.5` e `pkg_temp_p50 >= 88`.
   - Título: `f"CPU no limite térmico durante a sessão (mediana {pkg_temp_p50:.0f}°C, limitação térmica em {throttle_frac*100:.0f}% do tempo)"`.
   - Why: `"A CPU passou boa parte do tempo se limitando pela temperatura (PROCHOT). O hardware se protege sozinho e isso não danifica a CPU no curto prazo, mas o clock oscila e o notebook trabalha no limite."`. Se `snapshot["cpu_power"]["thermald"]["active"]` for `False`, acrescente `" O thermald estava parado nesta sessão."`.
   - Action: `"Limite o FPS (aba Steam → MangoHud → Limitador), principalmente nos menus, onde o jogo roda muito acima do necessário. Melhore a refrigeração (notebook elevado ou base com ventoinha). Se o thermald foi parado para ganhar desempenho, considere usá-lo sem o modo --adaptive em vez de pará-lo."`
3. Se a regra da CPU presa em frequência baixa (a que já existe) também disparar, as duas aparecem. Não há conflito: uma cobre `thermald` agressivo, a outra cobre calor.

**Testes:**
- p50 de 92 °C com 90% do tempo em throttle: dispara. Com `thermald` parado no snapshot, o texto menciona.
- p50 de 80 °C: não dispara.
- p50 de 92 °C com 20% do tempo em throttle: não dispara.
- `cpu_thermal=None`: não dispara.

---

## Fora do escopo

- Mudar o `thermald`, o THP ou qualquer configuração do sistema a partir do app. As recomendações só sugerem comandos.
- Bloquear o Proton de rodar auxiliares.
