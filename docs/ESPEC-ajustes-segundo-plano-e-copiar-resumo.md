# ESPEC: seção "Segundo plano" na aba Ajustes e "Copiar tudo" no resumo

## Contexto

Na sessão de 2026-12-23 09:10 (LOTF2, 60 fps estáveis), o diagnóstico apontou dois processos externos consumindo CPU:
- **gnome-software**: roda em segundo plano (`gnome-software --gapplication-service`) desde o login e baixa atualizações sozinho;
- **steamwebhelper**: a interface da Steam, com picos de 22 a 28%.

O usuário quer controlar isso pelo app, com reversão em um clique, como o resto da aba Ajustes. Também quer um botão para copiar o resumo inteiro no diálogo "Ver resumo".

Tudo aqui é **configuração do usuário**: não usa o helper root nem pkexec.

Leia antes: [ESPEC-aba-ajustes-thermald-thp-overlay.md](ESPEC-aba-ajustes-thermald-thp-overlay.md) e [ESPEC-pl1-baixo-diag-e-ajuste.md](ESPEC-pl1-baixo-diag-e-ajuste.md), e siga os padrões de [gpm/tweaks.py](../gpm/tweaks.py) e [gpm/tabs/tweaks_tab.py](../gpm/tabs/tweaks_tab.py).

Testes: `python3 -m unittest discover -s tests`. Todos os existentes devem continuar passando.

---

## A. Módulo novo `gpm/background.py` (sem Gtk)

Funções puras e testáveis. Todas aceitam:
- `home` (padrão `Path.home()`), para os caminhos do usuário;
- `run` (padrão `subprocess.run`), para comandos externos;
- quando precisarem do sistema, `sys_root` (padrão `/`), para arquivos como `/usr/share/applications/steam.desktop`.

Nenhuma função chama `state.load()` sozinha: o estado entra e sai por parâmetro (`state_dict`), e quem salva é a aba.

Constantes, com caminhos relativos a `home` ou `sys_root`:
- `GS_AUTOSTART_SYS = "etc/xdg/autostart/org.gnome.Software.desktop"`
- `GS_AUTOSTART_USER = ".config/autostart/org.gnome.Software.desktop"`
- `STEAM_DESKTOP_USER = ".local/share/applications/steam.desktop"`
- `STEAM_DESKTOP_SYS = "usr/share/applications/steam.desktop"`
- `STEAM_AUTOSTART_USER = ".config/autostart/steam.desktop"`
- `GAMEMODE_INI = ".config/gamemode.ini"`
- `MARK_KEY = "X-GPM-Managed"`, a linha `X-GPM-Managed=true` que marca os arquivos `.desktop` criados pelo app;
- `GM_BEGIN = "; >>> game-profile-manager"` e `GM_END = "; <<< game-profile-manager"`;
- `GM_START_CMD = "pgrep -x gnome-software >/dev/null && gnome-software --quit"`.

### A1. gnome-software

Detecção:
- `gs_installed(run, sys_root)`: o executável está no PATH (`shutil.which("gnome-software")`), ou o autostart do sistema existe.
- `gs_running(run)`: `pgrep -x gnome-software` retorna 0.

Fechar agora:
- `gs_quit(run)`: se `gs_running`, executa `gnome-software --quit`, com timeout de 5 s.
- Se o processo não está rodando, não executa nada. `--quit` sem instância rodando abre uma só para fechar.
- Devolve `(ok, msg)`.

Não baixar atualizações sozinho (gsettings, schema `org.gnome.software`, chave `download-updates`):
- `gs_download_updates(run)` devolve True, False ou None. None significa que a schema ou a chave não existe; nesse caso a opção some da aba.
  - Use `gsettings get org.gnome.software download-updates` via `run`. Não use Gio aqui, para o módulo continuar sem Gtk e testável.
- `gs_set_download_updates(value, run)` → `(ok, msg)`.
- Original no estado: `state_dict["background"]["gs_download_updates_original"]`, guardado só se ainda não existe. Mesmo padrão de `remember_thp_original`.

Não iniciar com a sessão:
- Ativar: cria `GS_AUTOSTART_USER` com o conteúdo do autostart do sistema e acrescenta, dentro do grupo `[Desktop Entry]`, as linhas `Hidden=true` e `X-GPM-Managed=true`.
  - Se o autostart do sistema não existir, crie um mínimo: `[Desktop Entry]`, `Type=Application`, `Name=GNOME Software`, `Hidden=true`, `X-GPM-Managed=true`.
- Se `GS_AUTOSTART_USER` já existe **sem** a marca, não mexa: devolva `(False, "já existe um autostart do gnome-software criado fora do app")`.
- Desativar: apaga o arquivo **só se tiver a marca**.
- Estado (sem estado no app, lido do disco): `gs_autostart_hidden(home)` é True se o arquivo existe, tem a marca e tem `Hidden=true`.

### A2. Steam na bandeja (`-silent`)

Edição de `.desktop` só no grupo `[Desktop Entry]`; os grupos `[Desktop Action ...]` não mudam.
- `_exec_line(text)` acha a linha `Exec=` do grupo principal.
- `add_silent(text)`:
  - insere ` -silent` logo depois do primeiro token do Exec. Exemplo: `Exec=/usr/games/steam %U` → `Exec=/usr/games/steam -silent %U`;
  - não duplica se o Exec já tem `-silent`;
  - o primeiro token pode estar entre aspas; trate com `shlex.split` só para detectar, e preserve o texto original ao inserir.
- `remove_silent(text)` remove o token `-silent` do Exec principal, e só dele.
- O resto do arquivo é preservado byte a byte: os comentários, as traduções e a linha `#!/usr/bin/env xdg-open` do topo.

Aplicar `steam_silent_apply(home, sys_root)`:
1. Se `STEAM_DESKTOP_USER` existe, aplica `add_silent` nele.
2. Se não existe e `STEAM_DESKTOP_SYS` existe, copia o do sistema para o local do usuário, aplica `add_silent` e acrescenta `X-GPM-Managed=true` no `[Desktop Entry]`. Esse arquivo foi criado pelo app.
3. Se nenhum dos dois existe → `(False, "atalho da Steam não encontrado")`.
4. Se `STEAM_AUTOSTART_USER` existe, aplica `add_silent` nele também. Não crie esse arquivo: é a opção "Run Steam when my computer starts" da própria Steam.
5. Escreva em arquivo temporário no mesmo diretório e use `os.replace`, para um erro no meio não deixar o atalho quebrado.

Restaurar `steam_silent_restore(home)`:
- se o atalho do usuário tem a marca, apague-o;
- senão, aplique `remove_silent`;
- no autostart, aplique `remove_silent`.

Estado: `steam_silent_status(home)` → `{"desktop": bool, "autostart": bool|None}`.
- `desktop` é True quando o Exec principal do atalho do usuário tem `-silent`.
- `autostart` é None quando o arquivo de autostart não existe.

A Steam pode reescrever o atalho numa atualização e apagar o `-silent`. Por isso a aba mostra o estado lido do disco, nunca um estado guardado.

### A3. gamemode fecha o gnome-software ao iniciar o jogo

Contexto:
- O gamemode lê `/usr/share/gamemode/gamemode.ini`, `/etc/gamemode.ini` e `~/.config/gamemode.ini`.
- A seção `[custom]` com `start=` executa comandos via shell quando um jogo com `gamemoderun` começa.
- O parser (inih) aceita a mesma seção repetida. Por isso o app gerencia só um **bloco marcado** no fim do arquivo do usuário.

Bloco gerado:
```
; >>> game-profile-manager
[custom]
start=pgrep -x gnome-software >/dev/null && gnome-software --quit
; <<< game-profile-manager
```

Funções:
- `gm_block_present(home)`: o bloco está no arquivo.
- `gm_apply(home)`:
  - se o arquivo não existe, cria só com o bloco e guarda `state_dict["background"]["gm_created_file"] = True`;
  - se existe, acrescenta o bloco no fim, com uma linha em branco antes, a menos que já esteja lá;
  - recebe e devolve `state_dict`; ou devolve `(ok, msg)` e a aba marca o estado. Escolha um dos dois e use em todas as funções.
- `gm_restore(home, state_dict)`:
  - remove do marcador inicial ao final, inclusive;
  - se o app criou o arquivo e ele ficou só com espaços, apaga o arquivo;
  - remove a chave do estado.
- O bloco gerado é uma constante. O usuário não passa texto.

Aviso na aba (texto fixo): só vale para jogos abertos com `gamemoderun` no comando, como os perfis do app fazem quando o gamemode está ligado. O gamemode recarrega a configuração sozinho, sem reiniciar nada.

### A4. Estado e resumo

`background_status(home, run, sys_root)` devolve:
```
{"gs": {"installed": bool, "running": bool, "download_updates": bool|None, "autostart_hidden": bool},
 "steam_silent": {"desktop": bool, "autostart": bool|None},
 "gm_quit_gs": bool}
```
- Inclua esse dict em `tweaks.tweaks_status()` como chave `"background"`. O snapshot do diagnóstico já herda.

`tweaks.active_summary` acrescenta, quando ativos:
- `gnome-software sem baixar atualizações`, quando `download_updates` é False e existe original salvo True. Use o estado do app via `state.load()` no `tweaks_status` para saber o original, como no PL1.
- `gnome-software fora da sessão`;
- `Steam abre na bandeja`;
- `gamemode fecha o gnome-software`.

### A5. Reverter tudo do segundo plano

`background_restore_all(home, run, state_dict)` desfaz o que estiver ativo:
- download-updates volta ao original salvo;
- o autostart marcado do gnome-software é apagado;
- o `-silent` é removido do atalho da Steam;
- o bloco do gamemode é removido.

Ela continua mesmo se um item falhar e devolve `(ok, mensagens)`. Limpa as chaves de `state_dict["background"]`.

### A6. Testes (`tests/test_background.py`)

Com tmpdir como `home` e `sys_root`, e `run` falso que registra os comandos e devolve saídas programadas:
- `add_silent` e `remove_silent`:
  - o Exec do grupo principal muda e os Exec de `[Desktop Action ...]` não;
  - não duplica `-silent`;
  - o resto do arquivo é preservado, inclusive a primeira linha `#!`;
  - Exec com aspas.
- `steam_silent_apply` com atalho do usuário existente, com cópia do sistema (com marca, e o restore apaga), e sem nenhum atalho (erro). Autostart presente e ausente.
- Autostart do gnome-software: cria com a marca; recusa quando já existe arquivo sem a marca; desativar apaga só o marcado.
- gamemode:
  - arquivo inexistente → criado e depois apagado no restore;
  - arquivo existente com conteúdo → bloco acrescentado e removido, e o conteúdo original é preservado;
  - não duplica o bloco.
- `gs_quit` não executa `--quit` quando `pgrep` diz que não está rodando.
- `gs_download_updates` interpreta `true`, `false` e erro de schema (None).
- `background_restore_all` continua depois de uma falha.
- `active_summary` com os itens novos.

---

## B. Aba Ajustes: seção "Segundo plano"

Novo expander **"Segundo plano (antes de jogar)"**, depois do THP e antes da saída dos comandos. Texto de abertura (`info_label`):
> "Programas que rodam junto com o jogo e roubam CPU. Estas opções valem só para o seu usuário e não pedem senha."

### B1. Subgrupo gnome-software

Só aparece se `gs.installed`.
- Label de estado: `gnome-software: rodando` ou `não está rodando`.
- Botão **"Fechar agora"**, insensível quando não está rodando. Tooltip: `"Fecha o gnome-software (loja de aplicativos). Ele volta no próximo login ou quando você abrir a loja."`.
- Check **"Não baixar atualizações sozinho"**, ligado quando `download_updates` é False. Oculto quando é None.
  - Ao ligar: salva o original e roda o gsettings.
  - Ao desligar: volta ao original salvo (True se não houver) e esquece o original.
  - Tooltip: `"A loja continua avisando que há atualizações; só baixa quando você mandar."`.
- Check **"Não iniciar com a sessão"**. Tooltip: `"O gnome-software só abre quando você abrir a loja. Vale a partir do próximo login; use 'Fechar agora' para esta sessão."`.
- Check **"Fechar o gnome-software ao abrir um jogo (gamemode)"**. Tooltip com o aviso da A3.

### B2. Subgrupo Steam

- Check **"Abrir a Steam na bandeja (-silent)"**, com o estado lido do disco a cada `refresh()`. Tooltip: `"A Steam inicia só com o ícone na bandeja, sem abrir a biblioteca: o steamwebhelper fica mais quieto. Vale na próxima vez que a Steam abrir."`.
  - Se o atalho existe mas está sem `-silent` e o estado do app diz que foi aplicado (`state_dict["background"]["steam_silent"]`), mostre: `"A Steam reescreveu o atalho (atualização) e removeu o -silent. Marque de novo para reaplicar."`.
- **Lista de verificação** das opções da Steam, só como guia; o app **não lê nem altera** arquivos de configuração da Steam. O `registry.vdf` não é confiável para isso: ele diverge do que a interface mostra até a Steam reiniciar. Use um `info_label` com itens:
  - Configurações → Interface: aceleração por GPU nas visualizações web **ligada**; rolagem suave **desligada**; "Notify me about additions or changes…" **desligado**.
  - Configurações → Biblioteca: **Modo de baixo desempenho** ligado.
  - Configurações → Amigos e chat: não entrar no chat automaticamente.
  - Configurações → Em jogo: overlay desligado, ou a opção "Desativar overlay da Steam" no perfil do jogo.
  - Configurações → Downloads: desativar o processamento de shaders Vulkan em segundo plano enquanto joga.
  - Feche as janelas da Steam (fica na bandeja) antes de jogar.
- Botão **"Abrir configurações da Steam"**: `Gio.AppInfo.launch_default_for_uri("steam://open/settings", None)`. Em erro, mensagem no status.

### B3. Integração com a aba

- As ações desta seção rodam direto, sem helper e sem pkexec. São rápidas; podem rodar na thread principal, exceto `gs_quit`, que roda em thread por causa do timeout.
- O resultado vai para a saída de comandos da aba, como os outros, e o `refresh()` é chamado depois.
- Os checks não podem disparar ação quando o `refresh()` muda o estado programaticamente. Use uma flag `_updating`, no mesmo padrão do `_updating_combo` da aba Diagnóstico.
- **"Restaurar tudo"** chama primeiro `background_restore_all`, que não pede senha. Depois segue com a chamada atual ao helper.
  - Se o helper falhar ou o usuário cancelar o pkexec, a parte do segundo plano já foi desfeita, e a mensagem diz isso.
- O INTRO da aba cita o segundo plano, e a opção "Manter após reiniciar" não se aplica a ele. Ajuste o tooltip: as opções do segundo plano já são permanentes até você desmarcar.

Teste de GUI opcional em `tests/test_gui_machine.py`, no padrão do teste do PL1: a seção aparece com `fake_status` contendo `background`.

---

## C. "Copiar tudo" no diálogo de resumo ([gpm/tabs/diagnostics_tab.py](../gpm/tabs/diagnostics_tab.py), `show_summary`)

- Novo botão **"Copiar tudo"**, antes de "Abrir pasta da sessão". Use um `ResponseType` próprio (por exemplo `Gtk.ResponseType.ACCEPT`), tratado em `_on_summary_response` **sem fechar o diálogo**.
- Copia o texto inteiro do buffer (`get_text(start, end, True)`) para a área de transferência: `Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)` e `store()`.
- Depois mostra `"Resumo copiado para a área de transferência."` no status da janela principal.
- Importe `Gdk` se o arquivo ainda não importa.

---

## Fora do escopo

- Alterar arquivos de configuração da Steam (`registry.vdf`, `localconfig.vdf`, `config.vdf`).
- Parar ou mascarar serviços do sistema (`packagekit`, `update-notifier`).
- KDE Discover ou outras lojas: o app só trata gnome-software.

## Depois de implementar

Rode os testes e liste os arquivos alterados. Não faça commit. Para testar no app real é preciso rodar `./install.sh`.
