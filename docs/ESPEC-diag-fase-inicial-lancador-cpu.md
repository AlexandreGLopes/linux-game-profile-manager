# Especificação: fase inicial, lançador do jogo e limite de potência da CPU

Origem: sessão `2026-12-22_16-32-03` (Lords of the Fallen 2, notebook Acer Nitro ANV15-51, i7-13620H + RTX 4050, X11, PRIME On-Demand).

O que a sessão mostrou:
- O resumo não teve a seção "Gameplay".
- O resumo recomendou fechar o `LOTF2.exe`, que é o lançador do próprio jogo.
- Na gameplay, o núcleo mais rápido da CPU ficou em cerca de 2,1 GHz. Nos menus chegou a 4,5 GHz, a temperatura da CPU ficou em 76 °C e a GPU teve folga. Suspeita: o `thermald --adaptive` (tabelas Intel DTT da BIOS) ou o firmware baixando o limite de potência da CPU. O diagnóstico ainda não grava o que é preciso para confirmar isso.

Regras gerais:
- Textos e comentários em pt-BR, no estilo do código existente.
- Testes com `unittest`: `python3 -m unittest discover -s tests` deve passar inteiro.
- Não fazer commit.
- Se o código exigir uma decisão de arquitetura que esta especificação não cobre, pare e devolva a dúvida.

---

## Item 1: a fase inicial engoliu a sessão inteira

**Problema.** Em `split_phases` (`gpm/diag/frametimes.py`), a fase inicial vai do primeiro frame até o fim da **última** janela de carregamento que começa nos primeiros `loading_initial_s` (180 s). Nesta sessão de 163 s houve uma travada de carregamento aos 152 s, provavelmente ao sair do jogo. A fase inicial foi até 157 s, a gameplay ficou com menos de 300 frames e a seção sumiu.

**Mudança.** A fase inicial passa a ser só o primeiro bloco contínuo de carregamento:
1. Depois de unir as janelas sobrepostas (código atual), pegue a primeira janela que começa até `times[0] + loading_initial_s`. Se não houver nenhuma, não há fase inicial.
2. Encadeie as janelas seguintes, em ordem: uma janela entra na fase inicial se começa até `th.loading_chain_gap_s` segundos depois do fim da janela anterior da cadeia. Novo limiar, padrão `30.0`, em `Thresholds` junto dos outros `loading_*`.
3. `initial_end` = fim da última janela da cadeia. A cadeia sempre começa na primeira janela; não existe janela não encadeada antes dela.
4. Janelas fora da cadeia continuam excluídas individualmente, como hoje, mesmo que comecem nos primeiros 180 s.
5. `loading_initial_s` continua valendo só para decidir se a primeira janela é "inicial".

**Testes** (em `tests/test_frametimes.py`, junto dos testes atuais de `split_phases`):
- Cenário real, com tempos relativos ao primeiro frame em t=0, 163 s de frames a 17 ms e stutters de carregamento (io/streaming) em 28, 37, 38,3, 38,6 e 135 s, todos com 300 ms ou mais. Janelas: [23, 43,6] encadeada e [130, 140] fora da cadeia. Esperado:
  - `initial_end` = 43,6;
  - frames entre 43,6 e 130 e depois de 140 estão em `gameplay_ft`;
  - `excluded_s` ≈ 43,6 + 10.
- Duas janelas iniciais separadas por 20 s: encadeiam.
- Separadas por 40 s: a segunda fica fora da cadeia.
- Os testes atuais de `split_phases` continuam passando. Se algum testar exatamente o comportamento antigo de "última janela dos 180 s", ajuste-o e explique no relatório.

---

## Item 2: o lançador do jogo contado como processo externo

**Problema.** `ExternalProcessCollector` (`gpm/diag/collectors/processes.py`) exclui só os pids de `session.game_tree`, que o `GameDetector` atualiza a cada 5 s. Nesta sessão, o `LOTF2.exe` (lançador que abre o `LOTF2-Win64-Shipping.exe`) usou 45% de CPU 1 s antes da primeira detecção. Ele entrou no aviso "processos fora do jogo", e a recomendação final mandou fechar o jogo.

**Mudança.**
1. Em `ExternalProcessCollector`, mantenha um cache `self._steam_game = {pid: bool}`, que diz se o processo tem `STEAM_COMPAT_APP_ID` no ambiente. Use `proc_env_has(pid, "STEAM_COMPAT_APP_ID")`, que já existe.
2. Consulte o ambiente só de pids que **não** estão em `game_tree` e que usaram mais de 1% de CPU no intervalo, para não ler o environ de centenas de processos a cada 2 s.
3. O cache é por pid: remova as entradas de pids que sumiram (`cur` em cada tick).
4. Processos com o AppID no ambiente nunca entram em `usage`. Isso vale também para os avisos `fossilize` e `steam` do mesmo coletor; nenhum deles tem o AppID, então o comportamento continua igual para eles.
5. Em `rules.build_recommendations`, como defesa extra: ignore no contador `ext` os nomes que terminam em `.exe` (sem diferenciar maiúsculas) quando estiverem em `session.game_seen` (nomes que o `GameDetector` registrou) ou quando forem o `game_name`. Para isso, a função recebe um novo parâmetro opcional `game_names=None` (conjunto de nomes), e `report.py` passa `set(session.game_seen) | {session.game_name}`, sem `None`.
   - Atenção: o `game_seen` guarda o nome do `.exe` da linha de comando (`LOTF2-Win64-Shipping.exe`), e o `comm` do lançador é `LOTF2.exe`. A defesa do passo 5 sozinha **não** pega esse caso; o passo 1 é a correção real. Mantenha o passo 5 porque ele pega o caso em que o próprio processo do jogo aparece antes da detecção.

**Testes** (em `tests/test_diag.py`, com o `fake_proc` existente, adaptando o `/proc` falso se o coletor não aceitar a raiz como parâmetro; se precisar mudar assinatura, prefira um atributo `self.proc_root = "/proc"` que o teste sobrescreve):
- Um processo `LOTF2.exe` com `STEAM_COMPAT_APP_ID` e CPU alta, fora de `game_tree`, não aparece no aviso "processos fora do jogo".
- Um processo `steamwebhelper` sem o AppID continua aparecendo.
- O cache perde a entrada quando o pid some.
- `build_recommendations` com `game_names={"LOTF2-Win64-Shipping.exe"}` e um aviso com esse nome no top: o nome não entra na recomendação.

---

## Item 3: gravar o limite de potência, a temperatura e a limitação térmica da CPU Intel

**Problema.** Não dá para saber, pelos dados gravados, por que a CPU ficou em 2,1 GHz. Ainda faltam:
- **O limite de potência da CPU** (RAPL). Ele é legível sem root:
  - `/sys/class/powercap/intel-rapl:0/constraint_*_power_limit_uw` (limite via MSR, hoje com PL1 de 200 W);
  - `/sys/class/powercap/intel-rapl-mmio:0/constraint_*_power_limit_uw` (limite via MMIO, hoje com PL1 de 45 W; o `thermald` e o firmware usam esse).
  - O consumo real (`energy_uj`) é só para root: **não** tente ler.
- **A temperatura da CPU Intel.** O coletor só lê `k10temp`, que é da AMD. Na Intel, o hwmon `coretemp` tem `temp1_input` ("Package id 0").
- **Os contadores de limitação térmica:** `/sys/devices/system/cpu/cpu*/thermal_throttle/package_throttle_count` e `core_throttle_count`. São legíveis por todos e cumulativos desde o boot.
- **O estado do `thermald`.**

### 3a. Coletor novo `CpuPowerCollector` (`gpm/diag/collectors/system.py`, `src = "cpupower"`, intervalo de 1,0 s)

Na `setup`, descubra o que existe e guarde os caminhos. Se nenhuma das fontes existir (por exemplo, CPU AMD sem RAPL Intel), lance `RuntimeError("sem RAPL/coretemp Intel")`. O `Collector` já trata isso como coletor desativado.

A cada tick, amostre:
- `pl1_w` e `pl2_w` do RAPL MMIO (`intel-rapl-mmio:0`), se existir. Use o constraint cujo `constraint_N_name` é `long_term` para PL1 e `short_term` para PL2. Em watts, com 1 casa decimal.
- `pl1_msr_w` do RAPL MSR (`intel-rapl:0`, também `long_term`), se existir.
- `pkg_temp_c`: o `temp1_input` do hwmon `coretemp`, em °C. Procure o hwmon com `name == "coretemp"` e o `temp*_label` que começa com `Package`; se não achar o label, use `temp1_input`.
- `pkg_throttle_s`: o aumento por segundo de `package_throttle_count`, somado entre os pacotes. Leia só do `cpu0`, que representa o pacote 0. Se o arquivo não existir, omita a coluna.
- `core_throttle_s`: o aumento por segundo da soma de `core_throttle_count` de todos os `cpu*`. Liste os caminhos uma vez na `setup`.

Avisos:
- `self.warn("pl1", ...)` quando `pl1_w` cair mais de 10% em relação ao maior valor visto na sessão. Texto: `f"limite de potência da CPU (PL1) baixou de {pico:.0f} W para {pl1:.0f} W durante a sessão (thermald/firmware)"`. Use `cooldown=30` e `data={"kind": "pl1", "pl1_w": pl1, "peak_w": pico}`.
- `self.warn("throttle", ...)` quando `pkg_throttle_s` for maior que 0 por 3 ticks seguidos. Texto: `f"CPU em limitação térmica (PROCHOT): {pkg_throttle_s:.0f} eventos/s, pacote a {pkg_temp_c:.0f}°C"`. Use `cooldown=30`.

Registre o coletor na lista padrão de `Session` (`session.py`, onde está `CpuCollector`).

### 3b. Snapshot

Em `take_snapshot` (`gpm/diag/collectors/snapshot.py`), acrescente `snap["cpu_power"]`:

```python
{"thermald": {"active": bool, "adaptive": bool} | None,
 "rapl_mmio": {"pl1_w": float, "pl2_w": float} | None,
 "rapl_msr": {"pl1_w": float, "pl2_w": float} | None,
 "max_mhz": int | None}
```

- `thermald.active` vem de `systemctl is-active thermald`, com timeout de 3 s, e `"active"` significa `True`. Se o `systemctl` não existir, `thermald` fica `None`.
- `adaptive` = `"--adaptive"` aparece em `systemctl show thermald -p ExecStart --value`.
- `max_mhz` = `cpuinfo_max_freq` do `cpu0` em MHz.
- Use as funções puras de leitura do RAPL do item 3a. Não duplique código.

### 3c. Recomendação

Em `rules.build_recommendations`, uma regra nova: **CPU presa em frequência baixa com a GPU folgada.**

A regra precisa de amostras, e hoje `build_recommendations` recebe só eventos. Use os eventos que já existem:
- conte os avisos `pl1` (`kind == "pl1"`);
- conte os avisos `throttle`;
- leia `snapshot["cpu_power"]`.

Mais um parâmetro opcional novo, `cpu_freq=None`: um dict com `{"gameplay_max_mhz_p50": float, "max_mhz": int, "gpu_busy_p50": float}`, calculado em `report.py` a partir de `session.rings`:
- `gameplay_max_mhz_p50` = mediana de `cpu.max_mhz` nas amostras com `game.cpu_pct >= 100`;
- `gpu_busy_p50` = mediana de `gpu.busy` nas mesmas amostras de tempo. Use o `ring` de cada fonte e alinhe pelo tempo monotônico, aceitando amostras a até 0,5 s. Se não der para alinhar com segurança, use a mediana de `gpu.busy` das amostras com `busy >= 10`, e diga no relatório qual opção usou;
- `max_mhz` = `snapshot["cpu_power"]["max_mhz"]`.

Se não houver dados suficientes (menos de 30 amostras), passe `None`.

A regra dispara se `gameplay_max_mhz_p50 < 0.6 * max_mhz` e `gpu_busy_p50 < 85`. Recomendação:
- título: `f"CPU presa em ~{gameplay_max_mhz_p50/1000:.1f} GHz durante o jogo (máximo da CPU: {max_mhz/1000:.1f} GHz), com a GPU folgada"`;
- why: `"O FPS fica limitado pela CPU. A CPU não está no limite de temperatura nem de frequência do Linux; quem baixa o clock costuma ser o limite de potência do notebook (thermald/firmware)."`. Se houve avisos `pl1`, acrescente `f" O PL1 baixou durante a sessão ({n_pl1} avisos)."`; se houve avisos `throttle`, `f" Houve limitação térmica (PROCHOT) {n_thr} vezes."`;
- action, se `thermald` estiver ativo com `adaptive`: `"Teste uma sessão com o thermald parado (sudo systemctl stop thermald; depois sudo systemctl start thermald) e compare. Se mudar, o thermald --adaptive está aplicando as tabelas térmicas da BIOS. Também ajuda limitar o FPS nos menus para não acumular calor."`;
- action nos outros casos: `"Verifique o modo de desempenho do notebook (tecla/aplicativo do fabricante, carregador ligado) e limite o FPS nos menus para não acumular calor."`.

### 3d. Testes

- Leitura do RAPL com um sysfs falso numa pasta temporária: os nomes `long_term` e `short_term` em ordens diferentes, e a conversão µW → W. Torne a raiz configurável (`root="/sys"`) nas funções puras.
- `CpuPowerCollector`:
  - o aviso `pl1` dispara quando o valor cai de 45 para 25 W e não dispara de 45 para 42 W;
  - o aviso `throttle` só depois de 3 ticks seguidos com aumento;
  - a `setup` lança `RuntimeError` sem nenhuma fonte.
- `take_snapshot` com o `systemctl` simulado (`mock.patch`): `thermald` ativo e adaptive.
- A regra 3c dispara com p50 de 2100 MHz, máximo de 4900 MHz e GPU a 64%. Não dispara com GPU a 95% nem com p50 de 4000 MHz. O texto da ação muda conforme o `thermald`.

---

## Fora do escopo

- Ler o consumo real da CPU (`energy_uj`): exige root, e não vale passar pelo helper por isso agora.
- Alterar o `thermald`, os limites RAPL ou o `acer_wmi` a partir do app. O app só lê.
- CPUs AMD: o `CpuPowerCollector` simplesmente não liga. A temperatura `k10temp` já é lida pelo `CpuCollector`.
