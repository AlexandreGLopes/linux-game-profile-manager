# ESPEC: correções da verificação, primeira sessão real (2026-12-23 11:12)

## O que a sessão mostrou

1. **"Meio-termo do thermald: ✓ efetivo" estava errado.**
   - O observado era `mediana 88 °C, PL1 fixo em 45 W`.
   - `/run/gpm/thermal-conf.xml` ainda tinha `<Preference>PERFORMANCE</Preference>`: o meio-termo não foi reaplicado depois do `install.sh`, então o thermald continuava sem agir.
   - A regra deu "efetivo" porque 88 ≤ 85 + 3.
2. **gnome-software continuou rodando** (pid 2756, aberto às 08:12 pelo `gnome-session`). Testei na máquina:
   - `gnome-software --quit` retorna 0 mas **não encerra** a instância `--gapplication-service`;
   - a ação D-Bus `org.gtk.Actions.Activate quit` também é ignorada;
   - `pkill -TERM -x gnome-software` encerra, e ele não voltou sozinho em 14 s.

   Logo, tanto o botão "Fechar agora" quanto o script do gamemode nunca funcionaram.
3. **O gamemode ficou ativo desde 10:46** (journal: `Entering Game Mode` às 10:46:05 e só `Leaving` às 11:14:40). O script `start=` só roda quando o gamemode **entra**, então no jogo das 11:12 ele não rodou na abertura. Isso é do gamemode e não tem correção, mas o texto da verificação deve explicar.
4. **"gnome-software fora da sessão: ◐ parcial"**: o processo foi aberto no login das 08:12, antes de a opção ser ligada. O resultado está certo, mas o texto deve dizer que a opção vale a partir do próximo login.
5. **"NVIDIA: limite de potência: ? não verificável"**: no snapshot de início a dGPU estava suspensa (PRIME On-Demand, antes do jogo), então não houve leitura do limite pedido.
6. **Plural:** `1 parciais`.

Testes: `python3 -m unittest discover -s tests`. Todos os existentes devem continuar passando.

---

## 1. Fechar o gnome-software com SIGTERM ([gpm/background.py](../gpm/background.py))

- `gs_quit(run)`: troque `gnome-software --quit` por `pkill -TERM -x gnome-software`. Mantenha a checagem com `pgrep`, o timeout de 5 s e o retorno `(ok, msg)`.
  - Depois do `pkill`, espere até 3 s, checando com `pgrep` a cada 0,5 s (use um `sleep` injetável para teste).
  - Se ainda estiver rodando: `(False, "gnome-software não fechou")`.
- `GM_START_CMD = "pkill -TERM -x gnome-software || true"`.
- **Atualização do bloco existente:** o bloco que o usuário já tem no `~/.config/gamemode.ini` usa o comando antigo.
  - Crie `gm_block_outdated(home)`: o bloco está presente e a linha `start=` dele é diferente de `GM_START_CMD`.
  - Crie `gm_upgrade(home, state_dict)`: troca só o conteúdo entre os marcadores pelo bloco atual, preservando o resto do arquivo.
  - A aba Ajustes chama `gm_upgrade` no `refresh()` quando `gm_block_outdated`, sem perguntar: o bloco é do app. A saída de comandos registra `"Bloco do gamemode atualizado (pkill)."`.
- Tooltip do "Fechar agora": `"Encerra o gnome-software (loja de aplicativos). Ele volta no próximo login, ou quando você abrir a loja."`
- Testes: `gs_quit` com `pgrep` e `pkill` falsos (fecha; não fecha); `gm_block_outdated` e `gm_upgrade` preservando o conteúdo de fora do bloco.

## 2. Meio-termo na verificação e na recomendação

Em `tweaks.thermald_status`, acrescente `"conf_outdated": custom_conf_outdated(root)` quando o modo for `custom`; nos outros modos, False. Assim o valor vai para o snapshot.

`check_thermald` ([gpm/diag/verify.py](../gpm/diag/verify.py)), modo meio-termo, avaliado nesta ordem:
1. `conf_outdated` → **sem efeito**, com o observado `"aplicado pela versão antiga (Preference PERFORMANCE): clique em Aplicar de novo na aba Ajustes"`.
2. PL1 variou (`pl1_min < pl1_max`) → **efetivo**: `"mediana X °C, PL1 entre A e B W"`.
3. PL1 fixo e mediana ≤ T → **não verificável**: `"a CPU não passou do alvo (mediana X °C)"`.
4. PL1 fixo e mediana > T → **sem efeito**: `"mediana X °C, PL1 fixo em N W"`.

Na recomendação "O meio-termo do thermald não agiu" ([gpm/diag/rules.py](../gpm/diag/rules.py)), se `conf_outdated`, ela sai **sempre**, com:
- **why**: `"O meio-termo foi aplicado por uma versão antiga do app, que não funcionava."`;
- **action**: `"Na aba Ajustes, clique em Aplicar no meio-termo de novo."`.

A função comum (`meio_termo_nao_agiu`) deve refletir isso, porque a recomendação e o check usam a mesma lógica.

Testes para os quatro casos e para a recomendação com `conf_outdated`.

## 3. gnome-software fora da sessão: aberto antes da opção

- No snapshot, guarde o início do processo do gnome-software: `gs.started_at`, em epoch, calculado do `starttime` de `/proc/<pid>/stat` com o `btime` de `/proc/stat` e o `CLK_TCK`. Coloque um helper em `background.py`.
- Guarde também o `mtime` do arquivo de autostart do app: `gs.autostart_mtime`.
- `check_gs_autostart`: se está rodando e `started_at` < `autostart_mtime`, o resultado é **parcial**, com o observado `"aberto antes de ligar a opção (vale a partir do próximo login)"`. Senão, mantém o texto atual.
- Testes com valores montados.

## 4. gamemode fecha o gnome-software: explicar quando não rodou

- No check, se o gnome-software ainda estava rodando no fim **e** `started_at` é anterior ao início da sessão, mantenha **sem efeito**, mas com o observado:
  `"ainda rodando no fim. O script só roda quando o gamemode entra; se ele já estava ativo antes do jogo, não roda de novo. Use 'Fechar agora' antes de jogar."`
- Não leia o journal do gamemode: fica fora do escopo.

## 5. NVIDIA: limite de potência pedido durante o jogo

- O coletor NVIDIA ([gpm/diag/collectors/gpu_nvidia.py](../gpm/diag/collectors/gpu_nvidia.py)) já chama `read_stats`. Inclua `power_requested_w` nos valores amostrados quando houver, com uma casa decimal.
- `check_nvidia_power_limit`:
  - use o valor mais frequente de `power_requested_w` nas amostras com GPU ocupada a 50% ou mais;
  - se não houver amostras, use `snap_start.nvidia.power_requested`;
  - o padrão vem de `power_limits.default` (de qualquer snapshot que tenha), ou do estado `nvidia_previous.power_limit` como referência do valor anterior.
  - **Efetivo** se o pedido for diferente do padrão.
  - Se o pedido for **igual** ao padrão: **sem efeito**, com o observado `"limite pedido X W igual ao padrão (o ajuste foi desfeito ou não aplicou)"`.
- Os stats que o check recebe devem trazer essas amostras. Crie a função em `report.py`, no estilo de `gpu_clock_stats`.
- Testes.

## 6. Plural na linha de contagem

`count_line`: `1 efetivo` ou `N efetivos`; `1 sem efeito` (invariável); `1 parcial` ou `N parciais`; `1 não verificável` ou `N não verificáveis`. Inclua o grupo `não verificável`, que hoje não aparece na contagem.

---

## Depois de implementar

Rode os testes duas vezes e liste os arquivos alterados. Não faça commit.
