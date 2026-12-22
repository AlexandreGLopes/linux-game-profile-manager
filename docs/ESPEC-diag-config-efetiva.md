# Especificação: configuração efetiva do jogo e resumo na aba Diagnóstico

Este documento tem duas partes.

- **A:** o Diagnóstico deixa de depender do perfil aberto na aba Steam. Ele passa a ler o comando que está salvo na Steam para o jogo e o ambiente real do processo do jogo, e a comparar os dois.
- **B:** o resumo da sessão aparece no próprio app quando a gravação termina.

Regras gerais:
- Textos e comentários em pt-BR, no estilo do código existente.
- Testes com `unittest`: `python3 -m unittest discover -s tests` deve passar inteiro.
- Não fazer commit.
- Se o código existente exigir uma decisão de arquitetura que esta especificação não cobre, pare e devolva a dúvida.

---

## A. Configuração efetiva do jogo

### A1. Módulo novo `gpm/diag/launch.py` (funções puras, sem GTK)

**`parse_vdf(text) -> dict`**
- Parser do formato KeyValues da Steam: strings entre aspas, `{` e `}` para blocos aninhados, escapes `\"` e `\\` dentro das strings, e comentários `//` até o fim da linha.
- Chave repetida: vale a última.
- Texto malformado não pode lançar exceção. Devolve o que deu para ler.

**`find_launch_options(appid, roots=None) -> dict | None`**
- Raízes padrão da Steam, em ordem: `~/.steam/steam`, `~/.local/share/Steam` e `~/.var/app/com.valvesoftware.Steam/.local/share/Steam`. Ignore as que não existem. Raízes que levam ao mesmo diretório real (`resolve()`) contam uma vez só.
- Para cada `userdata/*/config/localconfig.vdf`:
  - faça o parse;
  - procure o caminho `UserLocalConfigStore → Software → Valve → Steam → apps → <appid> → LaunchOptions`;
  - a busca das chaves não diferencia maiúsculas de minúsculas, porque a Steam grava `Software` ou `software` conforme a versão.
- Entre as contas que têm o AppID, use a do arquivo com `mtime` mais recente.
- Retorno:
  - `{"options": str, "mtime": float}`, com `options = ""` se o jogo existe no arquivo mas não tem `LaunchOptions`;
  - `None` se nenhuma conta tem o AppID.
- **Privacidade:** não devolva nem grave o número da conta nem o caminho completo do arquivo.

**`parse_launch_options(text) -> dict`**
- Separe com `shlex.split`. Se der `ValueError` (aspas desbalanceadas), use `text.split()` e marque `"parse_error": True`.
- Sem o token `%command%`:
  - devolva `{"has_command": False, "env": {}, "wrappers": [], "raw": text}`;
  - a Steam, nesse caso, passa o texto inteiro como argumento do jogo, e as variáveis não valem.
- Com `%command%`:
  - os tokens antes dele que casam com `^[A-Za-z_][A-Za-z0-9_]*=` vão para `env`, no formato nome → valor;
  - os demais tokens anteriores são candidatos a wrapper;
  - `wrappers` é a lista, em ordem, dos candidatos cujo nome-base está em `KNOWN_WRAPPERS = {"gamemoderun", "mangohud", "gamescope", "prime-run", "pvkrun", "obs-gamecapture"}`;
  - tokens depois de `%command%` vão para `game_args`.

**`read_process_env(pid, proc="/proc") -> dict`**
- Lê `/proc/<pid>/environ`, separado por `\0`.
- Devolve `{}` se der `OSError`.

**`relevant_env(env) -> dict`**: filtro de privacidade. É o **único** caminho para o ambiente sair da memória.
- Mantém as variáveis cujo nome começa com um destes prefixos:
  - `PROTON_`, `DXVK_`, `VKD3D_`, `MANGOHUD`, `__GL_`, `__GLX_`, `__NV_`, `NV_`;
  - `MESA_`, `RADV_`, `AMD_`, `VK_`, `ENABLE_`, `WINE`, `SDL_`, `GAMESCOPE`.
- Mantém também os nomes exatos `vblank_mode`, `mesa_glthread`, `DRI_PRIME`, `LD_PRELOAD`, `STEAM_COMPAT_APP_ID`.
- Descarta qualquer nome que case com `TOKEN|SECRET|PASS|AUTH|KEY` (sem diferenciar maiúsculas), mesmo que bata com um prefixo.
- `LD_PRELOAD`: guarda só os nomes-base das bibliotecas, separados por `:`.
- Em todos os valores, troca `str(Path.home())` por `~` e corta em 300 caracteres.

**`compare(cmd_env, proc_env) -> list[dict]`**
- `proc_env` já vem filtrado por `relevant_env`.
- Gera uma linha por variável do comando, `{"name", "cmd", "proc", "status"}`, com `status` assim:
  - `"aplicada"`: valor igual no processo;
  - `"aplicada"` com `"note": "o Proton/runtime acrescentou valores"`: o valor do processo contém o do comando como substring, mas não é igual (comum em `WINEDLLOVERRIDES` e `LD_PRELOAD`);
  - `"nao_chegou"`: a variável não existe no processo;
  - `"diferente"`: a variável existe com outro valor.
- Variável do comando que o filtro descartaria (nome fora dos prefixos) também é comparada. Para isso, aplique a troca de `~` e o corte de 300 caracteres no valor do comando, e não o filtro de prefixos. A comparação tem de usar o ambiente sem filtro de prefixos para essas variáveis. Então, receba um terceiro parâmetro opcional `full_env`, usado só para consultar esses nomes, e nunca grave o `full_env`.

**`external_vars(cmd_env, proc_env) -> dict`**
- Variáveis de `proc_env` que não estão no comando.
- Exclui as que começam com `WINE`, porque o Proton define várias, e `STEAM_COMPAT_APP_ID`.

**`check_wrappers(wrappers, proc_env, pid, proc="/proc", gamemode_status=None) -> list[dict]`**
- Gera uma linha por wrapper: `{"name", "status", "evidence"}`, com `status` em `"confirmado"`, `"sem_evidencia"` ou `"nao_verificavel"`.
- Evidências:
  - `gamemoderun`: `libgamemodeauto` no `LD_PRELOAD`, ou o texto `gamemode_status` (saída de `gamemoded -s`, passado por quem chama) contendo `is active`;
  - `mangohud`: `MANGOHUD=1` no ambiente, ou `libMangoHud` no `LD_PRELOAD`;
  - `gamescope`: um processo com `comm == "gamescope"` (ou que começa com `gamescope`) entre os ancestrais do `pid`. Suba pelo `ppid` com `processes.parse_stat` até o pid 1, no máximo 64 níveis;
  - `prime-run` e `pvkrun`: `__NV_PRIME_RENDER_OFFLOAD=1` ou `DRI_PRIME` no ambiente;
  - outros: `nao_verificavel`.

**`capture(pid, proc="/proc") -> dict`**: junta tudo. Retorno:

```python
{"appid": str|None, "found": bool, "options": str|None, "options_mtime": float|None,
 "has_command": bool|None, "parse_error": bool, "rows": [...], "wrappers": [...],
 "external": {...}, "env": {...}}   # env = relevant_env(ambiente do processo)
```

- O AppID vem de `STEAM_COMPAT_APP_ID` no ambiente do processo. Sem AppID, `found=False` e só `env` preenchido.
- `gamemode_status` vem de `gamemoded -s`, com timeout de 3 s, só se `shutil.which("gamemoded")` existir e só se `gamemoderun` estiver entre os wrappers.

### A2. Captura quando o jogo é detectado

Em `GameDetector.tick` (`gpm/diag/collectors/processes.py`), quando o `pid` muda para um valor novo e verdadeiro:
1. Chame `launch.capture(pid)` dentro de `try/except Exception`. Falha não derruba o coletor.
2. Guarde em `self.session.launch_info`, um atributo novo de `Session` iniciado em `None`.
3. Emita eventos só na **primeira** captura de cada AppID na sessão (guarde os AppIDs já vistos):
   - `info`: `"configuração efetiva: {n_ok} aplicadas, {n_falta} não chegaram, {n_dif} diferentes"`, mais os wrappers confirmados;
   - um `warn` para cada `nao_chegou` ou `diferente`: `"{nome} está no comando da Steam mas {não chegou ao jogo | chegou com outro valor}"`;
   - `warn` se `has_command` for `False`: `"o comando da Steam não tem %command%: as variáveis não valem"`.

A cada novo pid, a captura substitui `launch_info`. O resumo usa a última.

Com `game_override` (pid escolhido à mão), capture também, uma vez por pid.

### A3. Gravação

Em `Session.stop()` (`gpm/diag/session.py`), se `launch_info` existir:
1. Leia de novo `find_launch_options(appid)`. Se o texto de `options` mudou em relação à captura, guarde `launch_info["options_end"] = novo_texto`.
2. Grave `launch.json` na pasta da sessão, com o mesmo `json.dumps(..., indent=2, ensure_ascii=False, default=str)` dos snapshots, e coloque `launch_info` também em `snapshot_end["launch"]`. Confira se o export do zip já inclui todos os arquivos da pasta; se não incluir, inclua `launch.json`.

No snapshot, a chave `profile` continua existindo e ganha a chave irmã `"profile_note": "perfil aberto na aba Steam ao iniciar a gravação; pode não ser o do jogo"`.

### A4. As regras passam a usar a configuração efetiva

- `rules.build_recommendations(events, snapshot=None, profile=None, launch=None)`, chamada em `report.py` com `session.launch_info`.
  - Regra do ntsync: quando `launch` tem `env`, a condição é `launch["env"].get("PROTON_USE_NTSYNC") == "1"`. O perfil só é consultado quando `launch` é `None`.
- Aviso de 60 fps (`FrametimeCollector._check_fps60`, em `frames.py`): para saber se o limitador de 60 está ligado, use primeiro `session.launch_info["env"]["MANGOHUD_CONFIG"]`.
  - Faça o parse por vírgula, procure `fps_limit=`, e use o primeiro número antes de um eventual `+`.
  - Se não houver `launch_info`, use o perfil, como hoje.
  - Função pura auxiliar: `launch.mangohud_fps_limit(env) -> float | None`.

### A5. Seção nova no `summary.md`

Em `build_summary`, logo depois do bloco de cabeçalho ("Eventos: …"), se `session.launch_info` existir:

```
## Configuração efetiva do jogo

- AppID: 1501750 · comando lido da Steam (localconfig.vdf)
- Comando: `<options>`

| Item | No comando | No processo do jogo | Situação |
|---|---|---|---|
| PROTON_USE_NTSYNC | 1 | 1 | ✓ aplicada |
| MANGOHUD_CONFIG | … | … | ≠ diferente |
| gamemoderun | wrapper | libgamemodeauto no LD_PRELOAD | ✓ confirmado |

- Outras variáveis relevantes no processo (não vieram do comando): NOME=valor, …
```

Regras da seção:
- Valores longos na tabela são cortados em 60 caracteres com `…`. O `|` dentro de valores é escapado como `\|`.
- Símbolos de situação:
  - `✓ aplicada`, ou `✓ aplicada (o Proton/runtime acrescentou valores)`;
  - `✗ não chegou`;
  - `≠ diferente`;
  - wrappers: `✓ confirmado`, `? sem evidência` ou `– não verificável`.
- Se `has_command` for `False`: no lugar da tabela, `⚠ O comando não tem %command%: a Steam passa tudo como argumento do jogo e as variáveis não valem.`
- Se `found` for `False`: `- Comando da Steam não encontrado para o AppID {appid} (jogo sem opções de inicialização, ou a Steam ainda não gravou o localconfig.vdf).` Depois, a lista "Variáveis relevantes no processo".
- Se `options_end` existir: `- ⚠ O comando salvo na Steam mudou durante a gravação. A comparação usa a versão lida quando o jogo abriu; a nova é: \`…\``.
- Se houver qualquer `nao_chegou` ou `diferente`, acrescente: `- A Steam pode demorar a gravar o comando no localconfig.vdf; se você acabou de colar o comando, a divergência pode ser só isso.`

### A6. Testes

Em `tests/test_launch.py` (novo), com fixtures em `tests/fixtures/steam/`:
- `parse_vdf`: aninhamento, escapes `\"`, chave `software` minúscula e texto truncado sem exceção.
- `find_launch_options`:
  - duas contas, só uma com o AppID, devolve essa;
  - duas contas com o AppID, devolve a de `mtime` mais novo (use `os.utime`);
  - jogo sem `LaunchOptions` devolve `options == ""`;
  - AppID inexistente devolve `None`.
- `parse_launch_options`:
  - o comando real do LOTF2: `MANGOHUD=1 MANGOHUD_CONFIG=no_display=0,…,autostart_log=1 VKD3D_DEBUG=none __GL_SHADER_DISK_CACHE=1 gamemoderun %command%`;
  - sem `%command%`;
  - `gamescope -W 1920 -H 1080 -- %command%`, com wrapper `gamescope`;
  - aspas desbalanceadas.
- `relevant_env`:
  - descarta `HOME`, `USER`, `SteamUser`, `STEAM_API_TOKEN` e `DXVK_AUTH_KEY` (este casa com um prefixo, mas cai no filtro de nomes sensíveis);
  - reduz o `LD_PRELOAD` aos nomes-base;
  - troca o home por `~`.
- `compare`: os quatro status, incluindo `WINEDLLOVERRIDES` acrescentado pelo Proton.
- `check_wrappers`: gamemode pelo `LD_PRELOAD`; gamescope como ancestral num `/proc` falso (reaproveite o padrão `fake_proc` de `tests/test_diag.py`); e `obs-gamecapture` como não verificável.
- `mangohud_fps_limit`: `fps_limit=60`, `fps_limit=60+30`, ausente.

Em `tests/test_diag.py`:
- Regra do ntsync com `launch` presente (`PROTON_USE_NTSYNC` ausente no processo) e perfil marcando ntsync: não recomenda nada com base no perfil. Com `launch` tendo `PROTON_USE_NTSYNC=1` e `/dev/ntsync` ausente no snapshot: recomenda.
- `build_summary` com um `launch_info` falso contém a tabela com `✓`, `✗` e `≠`, e o texto de `%command%` ausente quando for o caso.

---

## B. Resumo na aba Diagnóstico

Em `gpm/tabs/diagnostics_tab.py`:
1. Botão novo na barra, depois de "⇩ Exportar...": `"📄 Ver resumo"`.
   - Ativo só quando há sessão encerrada e `session.dir / "summary.md"` existe. Ajuste `_update_buttons`.
2. Ao clicar, abre um `Gtk.Dialog` não modal, redimensionável, com 820 × 640 por padrão e título `"Resumo da sessão"`.
   - Conteúdo: um `Gtk.ScrolledWindow` com um `Gtk.TextView` somente leitura, com fonte monoespaçada e quebra de linha por palavra, mostrando o texto de `summary.md`.
   - Botões: `"Abrir pasta da sessão"` e `"Fechar"`.
   - "Abrir pasta da sessão" usa `Gio.AppInfo.launch_default_for_uri(self.session.dir.as_uri(), None)`, dentro de `try/except GLib.Error`; em caso de erro, mostra a mensagem com `set_status`.
   - Se o diálogo já estiver aberto, atualize o texto e use `present()`, em vez de abrir outro.
3. Em `_stopped`, depois de gravar, abra o diálogo automaticamente uma vez.
4. Sem renderizar markdown: texto puro.

Teste: se `tests/test_gui_machine.py` tiver um padrão para testar abas GTK, com pulo quando não há display, siga-o para cobrir o seguinte, com uma sessão falsa e uma pasta temporária com `summary.md`:
- o botão começa desativado;
- o botão fica ativo depois de `_stopped`;
- o diálogo mostra o texto.

Se não houver esse padrão, não crie infraestrutura nova de teste de GUI. Diga isso no relatório final.

---

## Fora do escopo

- Mudar a interface de eventos ao vivo.
- Mostrar o perfil na aba Diagnóstico.
- Alterar o comando da Steam (o app só lê o `localconfig.vdf`, nunca escreve).
