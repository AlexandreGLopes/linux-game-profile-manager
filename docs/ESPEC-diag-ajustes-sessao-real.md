# Especificação: ajustes do Diagnóstico após a sessão real (LOTF2, 2026-12-22)

Origem: diagnóstico `diagnostico-2026-12-22_14-36-23.zip` (Lords of the Fallen 2, notebook Acer Nitro, i7-13620H + RTX 4050).
Os quatro itens abaixo vieram de problemas vistos nessa sessão. Ordem sugerida de implementação: 3, 2, 1, 4.

Regras gerais:
- Textos e comentários em pt-BR, no estilo do código existente.
- Testes com `unittest` (não há pytest): `python3 -m unittest discover -s tests` deve passar inteiro.
- Não fazer commit.

---

## Item 1: falso aviso "FPS medido colado em ~60"

**Problema.** `FrametimeCollector._maybe_stats` (`gpm/diag/collectors/frames.py`) usa `detector.live_stats()`, a média dos últimos 3600 frames. Com o FPS caindo de 238 (menu) para 55 (gameplay), essa média passa por 60 e o aviso dispara, mas o jogo nunca ficou preso em 60.

**Mudança.**
1. `StutterDetector` (`gpm/diag/frametimes.py`): guardar o instante de cada frame numa lista paralela `self.all_times: List[float]`, preenchida em `feed(t, ft)` junto de `all_frametimes`. A lista não pode ter tamanho diferente de `all_frametimes`.
2. Novo método `StutterDetector.window_frametimes(since_t)`: devolve os frametimes com `t >= since_t`. Use `bisect` em `all_times`, que é crescente.
3. Em `_maybe_stats`, a checagem do aviso passa a usar só os frames dos últimos `th.fps60_window_s` segundos (novo limiar, padrão `10.0`). O aviso dispara só se tudo isto valer:
   - a janela tem pelo menos `th.fps60_min_frames` frames (novo limiar, padrão `300`);
   - a média da janela, `1000 / média dos frametimes`, está entre 58 e 61,5 fps;
   - os frames estão agrupados, como acontece com um limitador: o percentil 10 do frametime é pelo menos 15,4 ms e o percentil 90 é no máximo 18,2 ms (55–65 fps). Use `frametimes.percentile` sobre a lista ordenada;
   - o perfil não tem limitador de 60 ligado de propósito. `self.session.context.get("get_profile", lambda: {})()` com `fps_limit_enabled` verdadeiro e `fps_limit` numérico entre 58 e 61 suprime o aviso;
   - as condições de monitor atuais continuam valendo (primário com modo máximo de 100 Hz ou mais).
4. A amostra `p50/p99/avg_fps` e o `session.frame_stats` continuam usando `live_stats()`; só o aviso muda.
5. Os dois limiares novos vão em `Thresholds` (`gpm/diag/config.py`), na seção de stutter.

**Testes** (em `tests/test_frametimes.py` ou `tests/test_diag.py`, conforme o padrão existente):
- `window_frametimes` devolve só os frames a partir do instante dado.
- Queda de 240 para 55 fps, com 10 s em cada patamar e 2 s de transição: sem aviso.
- 15 s estáveis em 60 fps (frametime de 16,6 a 16,8 ms): aviso, com um monitor primário falso de 144 Hz. Veja como os testes atuais montam monitores ou contexto; se não houver, um objeto simples com `enabled`, `primary`, `connector`, `current_mode.refresh` e o modo máximo que `layout.max_refresh_mode` espera.
- Mesmo cenário com o perfil `fps_limit_enabled=True` e `fps_limit="60"`: sem aviso.

---

## Item 2: recomendação "Feche steamwebhelper, steam"

**Problema.** `build_recommendations` (`gpm/diag/rules.py`) manda fechar a `steam`, o que não dá para fazer com o jogo aberto. Para o `steamwebhelper`, "feche" também não é acionável.

**Mudança.**
1. Em `rules.py`, criar `STEAM_PROCS = {"steam"}`, processos necessários para o jogo rodar. Eles não entram no contador `ext`, como já acontece com `SYSTEM_PROCS`.
2. O texto de `action` passa a ser montado por processo:
   - `steamwebhelper`: "Feche as janelas da Steam (biblioteca, loja, amigos) enquanto joga; se não usar o overlay da Steam, desative-o nas propriedades do jogo. O steamwebhelper é a interface web da Steam e consome CPU enquanto ela está aberta."
   - `fossilize_replay` (o nome curto que aparece é `fossilize_repla`; trate os dois por `startswith("fossilize")`): "Espere o processamento de shaders da Steam terminar antes de jogar (ou desative 'Permitir processamento de shaders Vulkan em segundo plano' nas configurações da Steam → Downloads)."
   - qualquer outro nome: "Feche {nome} antes de jogar."
   - A ação final junta as frases com espaço, na ordem do `most_common(3)`.
3. O título continua "Processos externos consumindo CPU (a, b, c)", só com os nomes que sobraram no contador.

**Testes** (classe `RecommendationTest` em `tests/test_diag.py`):
- Com `steam` 98% e `steamwebhelper` 40%: o título não tem `steam` sozinho (cuidado: `steamwebhelper` contém "steam"; compare a lista de nomes, não substring), e a ação fala das janelas da Steam.
- Com só `steam` no top: nenhuma recomendação de processos externos.
- Com `fossilize_repla`: a ação fala do processamento de shaders.

---

## Item 3: frequência da CPU medida pela média de todos os núcleos

**Problema.** `CpuCollector.tick` (`gpm/diag/collectors/system.py`) grava só `mean_mhz`, a média de todos os núcleos, incluindo os ociosos e os de eficiência. O aviso "queda de frequência" usa essa média, que varia com a carga e não com o clock: 14 avisos falsos em 4 minutos. Também não dá para saber se o núcleo que limita o jogo está lento.

**Mudança.**
1. Ler a frequência por núcleo num dict `{nome: mhz}`, e não só numa lista.
2. Gravar duas colunas novas na amostra:
   - `max_mhz`: a maior frequência entre os núcleos;
   - `busy_mhz`: a frequência do núcleo mais ocupado (`busiest`).

   Manter `mean_mhz`, que outros lugares podem ler.
3. Trocar a regra do aviso `freqdrop`:
   - histórico dos últimos 20 valores de `busy_mhz`, coletados só quando `cores[busiest] >= 90`;
   - avisa quando o núcleo mais ocupado está a 90% ou mais e o `busy_mhz` dele está abaixo de 75% do pico desse histórico;
   - texto: `f"queda de frequência no núcleo mais ocupado ({busiest}): {busy_mhz:.0f} MHz (pico recente {pico:.0f})"`;
   - `cooldown=30`.
4. Remover `freq_hist` baseado em `mean_mhz`, se não for usado em outro lugar (confira com grep).

**Testes** (em `tests/test_diag.py`; veja como os testes atuais de `system` simulam `/proc/stat` e sysfs; se não simulam, use `unittest.mock.patch` em `system.read`):
- `max_mhz` e `busy_mhz` corretos com 3 núcleos de cargas e frequências diferentes.
- Núcleo ocupado a 100% e 4000 MHz estável, enquanto a média cai porque os outros núcleos estão ociosos e lentos: sem aviso.
- Núcleo ocupado a 100% caindo de 4000 para 2000 MHz: um aviso.

---

## Item 4: separar o carregamento da gameplay no resumo

**Problema.** No `summary.md` (`gpm/diag/report.py`), o 1% low, o ranking de causas e os "20 piores stutters" incluem as telas de carregamento. Na sessão real, todos os stutters de 0,5 a 3,2 s foram no carregamento inicial, e o FPS médio de 80,5 veio inflado pelos menus a 238 fps. Na gameplay o FPS médio foi 55.

**Definições** (função pura nova em `gpm/diag/frametimes.py` ou num módulo pequeno novo, `gpm/diag/phases.py`):
- **Stutter de carregamento:** evento de nível `stutter` com `data.peak_ms >= th.loading_peak_ms` (novo limiar, padrão `250.0`) e com a primeira causa (`data.causes[0].cause`) igual a `"io/streaming"`.
- **Janela de carregamento:** `[t - th.loading_pad_s, t + th.loading_pad_s]` em volta de cada stutter de carregamento (novo limiar, padrão `5.0`), usando o `t` em epoch do evento. Janelas que se sobrepõem são unidas.
- **Fase inicial:** se uma janela de carregamento começa nos primeiros `th.loading_initial_s` segundos (novo limiar, padrão `180.0`) depois do primeiro frame, tudo do primeiro frame até o fim da última dessas janelas é a fase inicial (menus e carregamento).
- **Frames de gameplay:** frames fora da fase inicial e fora de qualquer janela de carregamento. Use `detector.all_times` e `all_frametimes` do item 1.

Assinatura sugerida:

```python
def split_phases(times, frametimes, stutter_events, th):
    """-> {'gameplay_ft': [...], 'excluded_s': float, 'initial_end': epoch|None, 'loading_events': [...], 'gameplay_events': [...]}"""
```

**Mudança no `build_summary`:**
1. Se houver frametimes, manter a seção "Estatísticas de frametime" da sessão inteira e acrescentar depois a seção "Gameplay (sem menus/carregamento inicial e telas de carregamento)", com as mesmas linhas de `compute_stats` sobre `gameplay_ft` e mais uma linha: `- Excluídos: {excluded_s:.0f} s de menus/carregamento`. Se `gameplay_ft` tiver menos de 300 frames, não mostrar a seção.
2. "Stutters por causa" e "Os 20 piores stutters" passam a usar só `gameplay_events`.
3. Seção nova, só se houver eventos de carregamento: "## Carregamento", com `- {n} travadas de carregamento (pior: {max_ms:.0f} ms), fora do ranking acima`.
4. O contador "stutter: N" do cabeçalho continua contando todos.
5. Os limiares novos vão em `Thresholds`.

**Fora do escopo:** a aba de diagnóstico ao vivo (`_update_summary` em `diagnostics_tab.py`) continua como está.

**Testes:**
- `split_phases` com frames sintéticos: 20 s de menu a 4 ms, um stutter de carregamento de 1000 ms com causa io/streaming em t=25, e 60 s de gameplay a 17 ms com 2 stutters de 60 ms com causa cpu. Esperado: a fase inicial termina em t=30, `gameplay_ft` só tem os frames de 17 ms e os 2 picos, `loading_events` tem 1 evento e `gameplay_events` tem 2.
- Um stutter io/streaming de 300 ms em t=500 (fora dos 180 s iniciais) exclui só a janela dele, de 495 a 505 s.
- `build_summary` com uma sessão falsa contém as seções "Gameplay" e "Carregamento", e o ranking não conta o stutter de carregamento. Use o padrão de `Session(collectors=[])` dos testes atuais; o detector fica em `session.detector`.
