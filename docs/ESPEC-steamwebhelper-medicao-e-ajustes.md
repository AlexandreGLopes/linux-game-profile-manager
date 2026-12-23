# ESPEC: steamwebhelper (medição no diagnóstico, modo pequeno, limpar cache e checklist)

## Contexto

O steamwebhelper (a interface web da Steam, em CEF) teve picos de 22 a 28% de CPU durante o jogo. As dicas que circulam se contradizem, principalmente sobre ligar ou desligar a aceleração por GPU. Por isso:
- o diagnóstico passa a **medir** o uso de CPU da Steam durante a gameplay, para comparar sessões;
- a seção "Segundo plano" da aba Ajustes ganha "modo pequeno", "limpar cache do navegador da Steam" e uma checklist revisada.

Fatos verificados na máquina:
- o cache fica em `~/.steam/steam/config/htmlcache` (476 MB): `Default/Cache` tem 301 MB, `Default/Code Cache` tem 161 MB, e o resto é pequeno;
- na mesma pasta ficam cookies, Local Storage e `Local State`, que **não** podem ser apagados: apagá-los desloga as páginas da Loja e da Comunidade;
- o processo principal da Steam tem `comm` igual a `steam`, e os do navegador, `steamwebhelper`.

Leia antes: [ESPEC-ajustes-segundo-plano-e-copiar-resumo.md](ESPEC-ajustes-segundo-plano-e-copiar-resumo.md), e siga os padrões de [gpm/background.py](../gpm/background.py), [gpm/tabs/tweaks_tab.py](../gpm/tabs/tweaks_tab.py) e [gpm/diag/report.py](../gpm/diag/report.py).

Testes: `python3 -m unittest discover -s tests`. Todos os existentes devem continuar passando.

---

## 1. Checklist revisada (aba Ajustes → Segundo plano → Steam)

Troque o texto da checklist atual por estes itens, na ordem:
- Configurações → Interface: **aceleração por GPU nas visualizações web: teste ligada e desligada** e compare a linha "Steam durante a gameplay" no resumo do diagnóstico. Desligada, a interface é desenhada pela CPU; ligada, pela GPU integrada. A decodificação de vídeo por hardware só existe com ela ligada.
- Configurações → Interface: rolagem suave **desligada**; "Notify me about additions or changes…" **desligado**.
- Configurações → Biblioteca: **Modo de baixo desempenho** ligado.
- Configurações → Amigos e conversas: avatares animados e molduras **desligados**; não entrar no chat automaticamente.
- Configurações → Em jogo: overlay desligado, ou a opção "Desativar overlay da Steam" no perfil do jogo.
- Configurações → Downloads: desativar o processamento de shaders Vulkan em segundo plano enquanto joga.
- Antes de jogar: feche a janela da Steam (ela fica na bandeja) ou deixe-a na **Biblioteca** ou no **modo pequeno**, nunca na Loja. A Loja continua tocando vídeos com a janela minimizada.

O app continua sem ler nem alterar arquivos de configuração da Steam.

## 2. Botão "Steam em modo pequeno"

- Fica no subgrupo Steam da seção Segundo plano, ao lado de "Abrir configurações da Steam".
- Executa `Gio.AppInfo.launch_default_for_uri("steam://open/minigameslist", None)`. Em erro, mostra a mensagem no status.
- Tooltip: `"Abre só a lista compacta de jogos, sem a Loja nem a página inicial. Se a Steam estiver fechada, ela abre direto nesse modo."`

## 3. Limpar o cache do navegador da Steam

### 3a. Funções em `gpm/background.py`

- `STEAM_ROOTS`: reuse a constante de [gpm/diag/launch.py](../gpm/diag/launch.py), importando-a. Não duplique.
  - `steam_root(home)` devolve o primeiro root existente que tenha `config/`, ou None.
- `HTMLCACHE_DIRS`: tupla fixa, relativa a `<root>/config/htmlcache`:
  ```
  ("Default/Cache", "Default/Code Cache", "Default/GPUCache", "Default/DawnGraphiteCache",
   "Default/DawnWebGPUCache", "GrShaderCache", "GraphiteDawnCache", "ShaderCache")
  ```
  Só essas pastas são apagadas. Cookies, Local Storage, Session Storage, `Local State` e o resto ficam.
- `steam_running(run)`: True se `pgrep -x steam` **ou** `pgrep -x steamwebhelper` retorna 0.
- `htmlcache_size(home)` → bytes somados das pastas de `HTMLCACHE_DIRS` que existem, ou 0.
  - Percorra com `os.walk` e não siga links simbólicos.
- `htmlcache_clear(home, run)` → `(ok, msg)`:
  - se `steam_running(run)`, devolve `(False, "Feche a Steam antes (menu da bandeja → Sair).")`, sem apagar nada;
  - sem root da Steam → `(False, "pasta da Steam não encontrada")`;
  - para cada pasta da lista:
    - faça `os.path.realpath` e confira que o resultado continua dentro do `realpath` de `<root>/config/htmlcache`; se não estiver, pule a pasta (proteção contra links);
    - só então use `shutil.rmtree`;
    - não siga links: se a própria pasta for link, apague só o link (`os.unlink`);
  - continua se uma pasta falhar e agrega os erros;
  - mensagem de sucesso: `"Cache do navegador da Steam limpo ({MB} MB liberados)."`.

### 3b. Na aba

- Botão **"Limpar cache do navegador da Steam"** no subgrupo Steam.
  - Label ao lado: `cache: {MB} MB`, calculado no `refresh()`. Calcular pode levar alguns décimos de segundo, o que é aceitável. Se `htmlcache_size` passar de 0,5 s nos testes manuais, mova o cálculo para uma thread; não é obrigatório agora.
  - Insensível quando `steam_running`, com tooltip `"Feche a Steam (menu da bandeja → Sair) para limpar o cache."`.
  - Insensível também quando o tamanho é 0.
  - Tooltip quando sensível: `"Apaga só os caches de páginas, scripts e shaders do navegador interno da Steam (ela recria). Logins e configurações ficam."`.
- A ação roda numa thread, porque `rmtree` em centenas de MB demora. O resultado vai para a saída de comandos, e o `refresh()` é chamado depois.
- Isto **não** entra em "Restaurar tudo": não há o que restaurar.

### 3c. Testes (`tests/test_background.py`)

Com tmpdir imitando `<home>/.steam/steam/config/htmlcache`:
- só as pastas da lista são apagadas; `Default/Cookies`, `Default/Local Storage` e `Local State` ficam;
- recusa sem apagar nada com a Steam rodando (`run` falso com `pgrep` devolvendo 0);
- link simbólico em `Default/Cache` apontando para fora: o alvo **não** é apagado;
- `htmlcache_size` soma corretamente.

## 4. Steam no resumo do diagnóstico

### 4a. Coleta ([gpm/diag/collectors/processes.py](../gpm/diag/collectors/processes.py), `ExternalProcessCollector.tick`)

Acrescente ao `self.sample(...)`:
- `"steamweb_pct"`: soma de `pct` dos itens de `usage` com `comm == "steamwebhelper"`;
- `"steam_pct"`: soma dos itens com `comm == "steam"`.

Arredonde a uma casa decimal. São % de um núcleo: 100 é um núcleo inteiro.

Detalhes:
- `usage` só inclui processos cujo tempo de CPU mudou desde o tick anterior. Se nenhum processo da Steam usou CPU, a soma é 0. Grave 0 mesmo assim, para a média não ficar inflada.
- Isso adiciona duas colunas ao CSV, o que é desejado.

### 4b. Estatística ([gpm/diag/report.py](../gpm/diag/report.py))

`steam_cpu_stats(rings, min_samples=10, max_gap_s=2.5)`:
- usa as amostras do ring `proc` cujo tempo está a até `max_gap_s` de uma amostra do ring `game` com `cpu_pct >= 100`. Esse é o mesmo critério de gameplay de `cpu_freq_stats`; reaproveite a lógica de vizinho mais próximo de lá, extraindo-a para um helper comum se ficar limpo;
- devolve `{"n": int, "web_avg", "web_p95", "web_max", "steam_avg", "steam_max"}`;
- com menos de `min_samples` amostras de gameplay, devolve None.

### 4c. Linha no resumo

Na seção `## Gameplay (...)`, depois das linhas de frametime e antes de "Excluídos", quando `steam_cpu_stats` não for None:
```
- Steam durante a gameplay: steamwebhelper média {web_avg:.0f}%, p95 {web_p95:.0f}%, pico {web_max:.0f}% · steam média {steam_avg:.0f}% (100% = 1 núcleo, {n} amostras)
```

Se a seção Gameplay não existir porque não houve split de fases, coloque a linha na seção "Estatísticas de frametime".

### 4d. Recomendação de processos externos ([gpm/diag/rules.py](../gpm/diag/rules.py))

O texto de ação para `steamwebhelper` passa a apontar para o app: `"Use a aba Ajustes → Segundo plano: Steam na bandeja (-silent) ou modo pequeno, e siga a lista de verificação da Steam. Compare a linha 'Steam durante a gameplay' entre sessões para saber o que ajudou."`

O resto da recomendação não muda.

### 4e. Testes

- O collector grava `steamweb_pct` e `steam_pct`, com fixture de `/proc` e dois `steamwebhelper` somados; grava 0 quando eles não usam CPU.
- `steam_cpu_stats`:
  - só conta amostras próximas de gameplay;
  - None com poucas amostras;
  - p95 e máximo corretos.
- A linha do resumo aparece com stats e não aparece sem.
- O texto novo da ação do steamwebhelper está na recomendação.

---

## Fora do escopo

- Ler ou alterar `registry.vdf`, `localconfig.vdf` ou outros arquivos de configuração da Steam.
- `-no-browser`: não funciona no cliente atual, cuja interface inteira é web.
- Matar processos da Steam.

## Depois de implementar

Rode os testes e liste os arquivos alterados. Não faça commit. Para testar no app real é preciso rodar `./install.sh`.
