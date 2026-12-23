# ESPEC: corrigir o modo meio-termo do thermald e ajustar avisos e recomendações

## Contexto

Na sessão de 2026-12-23 10:45, com o meio-termo a 85 °C, a CPU ficou em 89 °C de mediana (pico de 97 °C). Durante toda a sessão:
- o PL1 não mudou;
- o clock ficou em 4,5 GHz de mediana.

O usuário rodou o thermald com `--loglevel=debug` (arquivo `~/thermald-debug.log`). O log mostra:

1. O arquivo foi lido e a zona `cpu` foi montada com o sensor `x86_pkg_temp` e um trip passivo a 85000, com `rapl_controller` e `intel_pstate`.
2. O trip é atingido várias vezes (`polling trip reached, on`), mas **nenhum cooling device é acionado**. A causa é a linha `<Preference>PERFORMANCE</Preference>` do XML gerado. Segundo o `man thermal-conf.xml`: *"Quiet mode will only use passive cooling device. PERFORMANCE will only select active devices."* Os exemplos do manual que limitam a CPU usam `QUIET`.
3. Existem dois controladores RAPL:
   - `rapl_controller` (MSR), que parte de 55 W, com passo de −2,75 W;
   - `rapl_controller_mmio`, que parte de 45 W, com passo de −2,25 W.

   Vale o menor PL1, e o MMIO (45 W) é o que limita. Mexer só no MSR exige vários passos antes de ter algum efeito.
4. O sensor `x86_pkg_temp` oscila muito: uma leitura de 93 °C pode vir seguida de uma de 74 °C. O trip está com `hyst:0`, e o thermald reseta os cooling devices (`thd_trip_cdev_state_reset`) a cada leitura abaixo de 85 °C.

Também há pendências de sessões anteriores:
- a recomendação térmica não leva o contexto em conta;
- o texto dos avisos sai cortado no resumo;
- o aviso de GPU "limitada por temperatura a 55 °C" engana;
- mensagens do `pppd` (um perfil PPPoE do NetworkManager tentando conectar) aparecem como aviso do kernel.

Testes: `python3 -m unittest discover -s tests`. Todos os existentes devem continuar passando.

---

## 1. XML do meio-termo ([helpers/gpm-helper](../helpers/gpm-helper), `thermal_conf_xml`)

1. `<Preference>QUIET</Preference>` no lugar de `PERFORMANCE`.
2. Cooling devices em ordem (`SEQUENTIAL`), com `index` 1, 2, 3:
   - `rapl_controller_mmio`: só se `/sys/class/powercap/intel-rapl-mmio:0` existir. A função recebe um parâmetro `mmio_present` (bool), e quem chama passa `os.path.isdir(...)` com o caminho de uma constante, para teste;
   - `rapl_controller`;
   - `intel_pstate`.

   Mantenha `influence` 100 nos dois RAPL e 50 no `intel_pstate`. `SamplingPeriod` vai de 5 para 3 em todos.
3. Histerese: acrescente `<Hyst>3000</Hyst>` no `TripPoint`, logo depois de `<Temperature>`.
   - **Não há confirmação no manual** de que a tag se chama `Hyst`. Deixe um comentário no código dizendo que a confirmação é o próximo log de debug mostrar `hyst:3000` na linha `index 0: type:passive temp:… hyst:…`.
   - Se o thermald não reconhecer a tag, o efeito é nulo (o padrão já é 0), então não há risco.
4. O resto do arquivo não muda: zona `cpu`, `SensorType` `x86_pkg_temp`, `passive`, o comentário de topo.

Testes em `tests/test_helper_tweaks.py`:
- o XML tem `QUIET` e não tem `PERFORMANCE`;
- com `mmio_present` True, a ordem é `rapl_controller_mmio`, `rapl_controller`, `intel_pstate`;
- com False, não há `rapl_controller_mmio`;
- `Hyst` vale 3000;
- o XML continua parseável por `xml.etree`.

**Aplicação no notebook:** um meio-termo que já está ativo usa o XML antigo. A aba Ajustes deve avisar isso:
- se o modo atual é `custom` e o arquivo em `/run/gpm/` ou `/etc/gpm/` contém `PERFORMANCE`, mostre embaixo do estado do thermald: `"O meio-termo foi aplicado com uma versão antiga que não funcionava. Clique em Aplicar de novo."`;
- a leitura fica em `gpm/tweaks.py`, numa função como `custom_conf_outdated(root)`, sem root, com teste.

## 2. Detectar o meio-termo que não age ([gpm/diag/rules.py](../gpm/diag/rules.py))

Quando o snapshot de início tiver `tweaks.thermald.mode == "custom"` com `custom_temp_c` = T:
- se, nas amostras de gameplay, a mediana de `pkg_temp_c` for maior que T + 3;
- e não houver nenhum aviso `pl1` na sessão;
- e o PL1 MMIO não tiver variado (máximo igual ao mínimo nas amostras);

gere a recomendação:
- **título**: `"O meio-termo do thermald não agiu (alvo {T} °C, mediana {t50:.0f} °C)"`;
- **why**: `"A CPU passou do alvo e o thermald não reduziu o limite de potência nem a frequência."`;
- **action**: `"Na aba Ajustes, aplique o meio-termo de novo. Se continuar, rode o thermald com log detalhado (sudo systemctl stop thermald; sudo /usr/sbin/thermald --no-daemon --loglevel=debug --config-file=/run/gpm/thermal-conf.xml) durante o jogo e verifique se algum cooling device é acionado."`.

Detalhes:
- `cpu_thermal_stats` já existe em `report.py`. Acrescente nela o mínimo e o máximo de `pl1_w` nas mesmas amostras (`pl1_min`, `pl1_max`), em vez de criar outra função;
- quando esta recomendação sair, a recomendação "CPU no limite térmico" (item 3) não deve sugerir o meio-termo, porque ele já está em uso.

Testes: dispara no caso descrito; não dispara com aviso `pl1`; não dispara com a mediana abaixo de T + 3; não dispara em outro modo.

## 3. Recomendação "CPU no limite térmico" com contexto

Hoje o texto é fixo. Monte a **action** a partir do contexto:

- **Limitador de FPS:** ele está ativo quando o `launch` (configuração efetiva) tem `fps_limit=N` em `MANGOHUD_CONFIG`, com N > 0, ou quando o perfil tem o limitador ligado. Use o que for mais simples e confiável dos dados que `build_recommendations` já recebe.
  - Com limitador: `"O FPS já está limitado a {N}. Para aquecer menos, teste um limite menor (por exemplo, {N - 10})."`
  - Sem limitador: o texto atual de limitar o FPS.
- **thermald** (`snapshot.tweaks.thermald.mode`, ou `cpu_power.thermald` quando não houver tweaks):
  - parado: `"O thermald estava parado: use o modo sem --adaptive ou o meio-termo na aba Ajustes em vez de pará-lo."`
  - sem --adaptive: `"Para segurar a temperatura sem perder muito desempenho, teste o meio-termo na aba Ajustes (por exemplo, 85 °C)."`
  - meio-termo, quando a recomendação do item 2 **não** saiu: `"O meio-termo estava em {T} °C; para menos calor, baixe o alvo."`
  - meio-termo, quando a recomendação do item 2 saiu: nada sobre o thermald.
  - padrão ou adaptive: nada sobre o thermald.
- **Refrigeração:** sempre, no fim: `"Melhore a refrigeração (notebook elevado ou base com ventoinha)."`

No **why**, a frase `"O thermald estava parado nesta sessão."` só entra quando o modo for realmente parado, ou quando `cpu_power.thermald.active` for False e não houver tweaks.

Testes: os quatro modos, com e sem limitador.

## 4. Avisos agrupados sem corte no meio ([gpm/diag/report.py](../gpm/diag/report.py), "Avisos durante a gravação")

Hoje a chave de agrupamento é `msg.split(":")[0][:60]`, que corta textos como `"GPU limitada por potência [limite de potência, térmico (soft"`.

Nova chave, numa função pura `warn_group_key(msg)` com teste:
- corte no primeiro `":"` ou `" ["`, o que vier antes;
- tire espaços nas pontas;
- se passar de 80 caracteres, corte no último espaço antes de 80 e acrescente `"…"`.

O detalhe entre colchetes deixa de aparecer no agrupamento. Isso é o desejado: ele varia e já aparece nos eventos.

## 5. Aviso de GPU "limitada por temperatura" ([gpm/diag/collectors/gpu_nvidia.py](../gpm/diag/collectors/gpu_nvidia.py))

No ramo `elif working and set(reasons) & nvidia.THERMAL_REASONS`:
- **temperatura conhecida e abaixo de 75 °C**: `"GPU limitada pelo térmico do notebook (GPU a {temp:.0f}°C: o limite vem da refrigeração compartilhada com a CPU)"`, com `kind` `"temp_shared"`;
- **caso contrário**: o texto atual.

Se alguma regra em `rules.py` conta `kind == "temp"`, decida se `temp_shared` deve contar junto. Ele **não** deve disparar recomendação de GPU quente.

Teste no estilo de `tests/test_diag_nvidia.py`: com 55 °C e motivo térmico, sai o texto novo; com 85 °C, sai o atual.

## 6. Ruído do pppd ([gpm/diag/collectors/journal.py](../gpm/diag/collectors/journal.py), `classify`)

- Crie `NOISE_IDENTS = {"pppd"}`. No stream que não é do kernel, entradas cujo `SYSLOG_IDENTIFIER` (ou `_COMM`) esteja nesse conjunto devolvem None.
- Teste: uma entrada `pppd` com `"Timeout waiting for PADO packets"` é ignorada; `gnome-shell` continua passando.

---

## Fora do escopo

- Mudar os outros modos do thermald.
- Ler a configuração do NetworkManager.

## Depois de implementar

Rode os testes e liste os arquivos alterados. Não faça commit. Para testar no notebook:
1. rode `./install.sh`, que reinstala o helper;
2. na aba Ajustes, aplique o meio-termo de novo;
3. jogue com uma sessão de diagnóstico.
