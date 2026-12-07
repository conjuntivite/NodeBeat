# Auditoria, reinvasão e configuração suspeita: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** responder "a limpeza funcionou e alguém voltou?". O plano tem três partes:
1. trilha de auditoria do NodeBeat;
2. histórico de segurança, com aviso de reinvasão;
3. alerta de configuração suspeita no backup diário, com um backup de referência.

**Architecture:**
- **Ponto 1:** um middleware HTTP no `create_app` grava as escritas na coleção Mongo `auditoria`. O detalhe vem de `_registrar_alteracao`, por contextvar.
- **Ponto 2:** `worker.verificar_mk` passa a gravar as mudanças em `seg_hist` e compara cada invasão nova com `seg_limpos`.
- **Ponto 3:** `backups.mudancas` ganha seção e marca de suspeita. O worker avisa depois de cada backup, e a rotação preserva a referência.

**Tech Stack:** FastAPI + Motor/Mongo + Redis (fakeredis e mongomock nos testes), pytest; Flutter web (flutter_test + MockClient).

**Spec:** `docs/superpowers/specs/2026-12-06-auditoria-reinvasao-config-design.md`

## Global Constraints

- Auditoria guardada por **365 dias** (TTL em `em`); `seg_hist` por **400 dias**.
- Escrita auditada: POST/PUT/PATCH/DELETE com usuário logado, ou GET que gerou detalhe. Fora: `/api/auth/tema`, `/api/auth/destaque`, `/api/auth/login` (tem registro próprio) e `/api/tv/*`.
- Nunca gravar corpo de requisição, senha ou token.
- Leitura da auditoria, encerrar sessões, referência de backup, evolução e linha do tempo: só admin (`auth.admin_user`).
- Horas mostradas em São Paulo; na API, ISO com fuso.
- Telas: Trade UI (só tokens), os dois temas, `Paginado` em lista longa, sem emoji, números com `dataStyle` (tabulares).
- Comandos de teste:
  - backend: `cd backend && python -m pytest -q`;
  - frontend: `cd frontend && flutter test`.

## Review Focus

1. Logout: o usuário precisa aparecer na linha, mesmo com a sessão apagada pela própria rota. Lê-se o cookie antes de `call_next`.
2. Requisição que levanta exceção (500) ou `_Falha502`: a linha sai com `ok=false` e não derruba a resposta. Falha ao gravar a auditoria só vai para o log (`log.warning`), nunca vira erro 500.
3. Sessão expirada fazendo POST (401): não grava, porque não há usuário. Não pode lotar a auditoria com anônimos.
4. Reinvasão: a chave limpa que volta numa MK **diferente** não conta como reinvasão.
5. Rotação do backup: com a referência fora dos 3 dias mais recentes, a rotação apaga o 4º dia, mas a referência fica.

---

## Ponto 1: trilha de auditoria

### Task 1: módulo `auditoria` (gravar, listar, rótulos)

**Files:**
- Create: `backend/nodebeat/auditoria.py`
- Modify: `backend/nodebeat/worker.py` (chamar `auditoria.garantir_indices(db)` junto de `garantir_indices_fw_amostras`, no mesmo try)
- Test: `backend/tests/test_auditoria.py`

**Interfaces:**
- Produces:
  - `TTL_S = 365 * 86400`
  - `detalhes_atuais: ContextVar[list[dict] | None]` (default None)
  - `def anexar(mk_id: str | None, mk_nome: str | None, texto: str) -> None`: acrescenta à lista do contextvar se houver (fora de requisição, não faz nada)
  - `async def registrar(db, *, usuario: str | None, acao: str, ip: str | None, metodo: str, rota: str, status: int, detalhes: list[dict] = ()) -> None`: grava `{em: agora UTC, usuario, ip, acao, metodo, rota, status, ok: status < 400, detalhes}`
  - `async def listar(db, desde: datetime, *, usuario: str | None = None, mk_id: str | None = None, so_falhas: bool = False, limite: int = 2000) -> list[dict]`: mais novas primeiro, sem `_id`, `em` com fuso (`store._utc`)
  - `async def ultimos_logins(db) -> dict[str, datetime]`: usuário → `em` do último `acao == "Login"`
  - `async def garantir_indices(db) -> None`: TTL em `em` (nome `ttl_em`) + índice `usuario`
  - `ROTULOS: dict[tuple[str, str], str]`: `(metodo, rota_modelo) → rótulo`
  - `def rotulo(metodo: str, rota: str) -> str`: `ROTULOS.get(...)`, ou `f"{metodo} {rota}"`

- [ ] **Step 1: Write the failing tests** (`test_auditoria.py`, mongomock como em `test_api_usuarios.py`)

```python
async def test_registrar_e_listar_mais_nova_primeiro(db):
    await auditoria.registrar(db, usuario="ana", acao="A", ip="10.0.0.1", metodo="POST", rota="/x", status=204)
    await auditoria.registrar(db, usuario="bia", acao="B", ip=None, metodo="DELETE", rota="/y", status=409)
    linhas = await auditoria.listar(db, datetime.now(UTC) - timedelta(days=1))
    assert [l["acao"] for l in linhas] == ["B", "A"]
    assert linhas[0]["ok"] is False and linhas[1]["ok"] is True and "_id" not in linhas[0]

async def test_listar_filtra_usuario_mk_e_falhas(db): ...
    # mk_id casa com detalhes.mk_id; so_falhas => ok False

async def test_anexar_fora_de_requisicao_nao_quebra():
    auditoria.anexar("m1", "MK", "x")  # sem contextvar: no-op

async def test_ultimos_logins(db): ...  # dois "Login" da ana -> o mais recente; "Login falhou" ignorado

def test_rotulo_desconhecido_cai_no_metodo_e_rota():
    assert auditoria.rotulo("POST", "/api/zzz") == "POST /api/zzz"
```

- [ ] **Step 2: Run** `cd backend && python -m pytest tests/test_auditoria.py -q`. Esperado: FAIL (módulo não existe).
- [ ] **Step 3: Implementar `auditoria.py`.** Por enquanto `ROTULOS` cobre só as rotas de `/api/auth/*` e `/api/usuarios*`; a Task 2 completa.
- [ ] **Step 4: Run** de novo. Esperado: PASS.
- [ ] **Step 5: Commit** `feat(auditoria): coleção da trilha de auditoria`

### Task 2: middleware, login e detalhe das alterações

**Files:**
- Modify: `backend/nodebeat/api.py` (`create_app`: middleware; rota `login`; `_registrar_alteracao`)
- Modify: `backend/nodebeat/auditoria.py` (`ROTULOS` completo)
- Test: `backend/tests/test_api_auditoria.py`

**Interfaces:**
- Consumes: Task 1 inteira.
- Produces: linhas na coleção `auditoria`, com `rota` = `request.scope["route"].path` (modelo) quando houver rota; senão `request.url.path`.

Comportamento do middleware (`@app.middleware("http")`):
1. ignora o que não começa com `/api/`, `/api/tv`, `/api/auth/login`, `/api/auth/tema` e `/api/auth/destaque`;
2. **antes** de `call_next`, lê o usuário de `sess:<cookie>` no Redis e o IP de `request.client.host`;
3. faz `token = detalhes_atuais.set([])`;
4. chama `call_next` dentro de um try; numa exceção, grava com status 500 e relança;
5. grava se `usuario` existe **e** (o método é de escrita **ou** a lista de detalhes não está vazia);
6. no `finally`, faz `detalhes_atuais.reset(token)`;
7. `registrar` fica em try/except `Exception` com `log.warning("auditoria: %s", type(e).__name__)`.

`_registrar_alteracao(mk, detalhe)` também chama `auditoria.anexar(mk["id"], mk["nome"], detalhe)`.

Rota `login`: grava antes de responder, com `metodo="POST"` e `rota="/api/auth/login"`:
- sucesso: `acao="Login"`, `usuario=body.usuario.strip().lower()`, status 204;
- 401: `acao="Login falhou"`, com o usuário digitado;
- 429: `acao="Login bloqueado"`.

- [ ] **Step 1: Write the failing tests** (fixtures copiadas de `test_api_usuarios.py`; `entrar`; um admin `ana`)

```python
async def test_login_ok_e_falho_ficam_na_auditoria(client, db):
    await client.post("/api/auth/login", json={"usuario": "ana", "senha": "errada-mas-longa-1"})
    await entrar(client)
    acoes = [(l["acao"], l["usuario"]) for l in await auditoria.listar(db, ONTEM)]
    assert acoes == [("Login", "ana"), ("Login falhou", "ana")]

async def test_logout_grava_o_usuario_mesmo_apagando_a_sessao(client, db):
    await entrar(client); await client.post("/api/auth/logout")
    l = (await auditoria.listar(db, ONTEM))[0]
    assert (l["acao"], l["usuario"], l["ok"]) == ("Logout", "ana", True)

async def test_escrita_grava_rota_modelo_status_e_ip(client, db):
    await entrar(client)
    await client.post("/api/usuarios", json={"usuario": "cadu", "senha": SENHA, "admin": False})
    l = (await auditoria.listar(db, ONTEM))[0]
    assert (l["acao"], l["rota"], l["status"], l["usuario"]) == ("Criar usuário", "/api/usuarios", 201, "ana")
    assert "senha" not in str(l)

async def test_get_sem_detalhe_e_tema_nao_gravam(client, db): ...  # GET /api/usuarios e PUT /api/auth/tema -> só a linha do Login

async def test_post_sem_sessao_nao_grava(app, db): ...  # 401 anônimo -> auditoria vazia

async def test_detalhe_de_registrar_alteracao_vai_junto(client, db, monkeypatch): ...
    # rota de escrita de MK que chama _registrar_alteracao (ex.: POST /api/mks/{id}/conhecidos com MK no mongomock)
    # -> detalhes == [{"mk_id": id, "mk_nome": "...", "texto": "Marcado como nosso: ..."}]

async def test_falha_ao_gravar_nao_quebra_a_resposta(client, monkeypatch): ...
    # monkeypatch auditoria.registrar para levantar -> POST /api/usuarios ainda 201

def test_toda_rota_de_escrita_tem_rotulo(app):
    for r in app.routes:
        for m in getattr(r, "methods", set()) & {"POST", "PUT", "PATCH", "DELETE"}:
            if r.path not in auditoria.IGNORADAS:
                assert (m, r.path) in auditoria.ROTULOS, (m, r.path)
```

(`auditoria.IGNORADAS`: tupla com as rotas fora da auditoria, usada pelo middleware e por este teste.)

- [ ] **Step 2: Run** `python -m pytest tests/test_api_auditoria.py -q`. Esperado: FAIL.
- [ ] **Step 3: Implementar** o middleware, a rota `login` e `_registrar_alteracao`. Completar `ROTULOS` com rótulos em pt-BR curtos e no infinitivo, por exemplo:
  - "Limpar invasão", "Corrigir achado", "Desfazer correção";
  - "Bloquear IP", "Desbloquear IP";
  - "Cadastrar MK", "Editar MK", "Remover MK";
  - "Pedir backup", "Liberar porta".
- [ ] **Step 4: Run** a suíte inteira do backend. Esperado: PASS, sem regressão.
- [ ] **Step 5: Commit** `feat(auditoria): registra escritas, logins e detalhes das alterações`

### Task 3: API de leitura, último login e encerrar sessões

**Files:**
- Modify: `backend/nodebeat/api.py`, `backend/nodebeat/store.py` (nada além do necessário), `backend/nodebeat/auditoria.py` (rótulo da rota nova)
- Test: `backend/tests/test_api_auditoria.py`, `backend/tests/test_api_usuarios.py`

**Interfaces:**
- Produces:
  - `GET /api/auditoria?horas=168&usuario=&mk=&falhas=false` (admin)
    - devolve `{"linhas": [...], "truncado": bool}`, com até 2000 linhas;
    - `GET /api/auditoria.csv` ou `.pdf` (mesmos filtros; segue o padrão do `ExportarBloqueados`, que ganhou o parâmetro `consulta`) devolve o arquivo via `_arquivo`, colunas `["Quando", "Usuário", "Ação", "Resultado", "MK", "Detalhe", "IP"]`, horas por `_hora`;
    - `horas` entre 1 e 2160 (90 dias), padrão 168.
  - `GET /api/usuarios`: cada item ganha `ultimo_login` (ISO ou null) e `sessoes` (int: tokens de `sess_u:<u>` cujo `sess:<t>` ainda existe).
  - `POST /api/usuarios/{u}/encerrar-sessoes` (admin, 204; 404 se o usuário não existe): `auth.encerrar_sessoes(r, u, manter=me["token"] if u == me["usuario"] else None)`. Rótulo: "Encerrar sessões".

- [ ] **Step 1: Write the failing tests**:
  - `test_auditoria_so_admin` (403 para usuário comum);
  - `test_auditoria_filtra_por_horas_e_falhas`;
  - `test_auditoria_csv_tem_colunas`: o cabeçalho começa com `Quando;Usuário;Ação`;
  - `test_usuarios_traz_ultimo_login_e_sessoes`: ana logada uma vez dá `sessoes == 1` e `ultimo_login` preenchido;
  - `test_encerrar_sessoes_de_outro_derruba_o_login_dele`: o cliente do cadu recebe 401 depois;
  - `test_encerrar_as_proprias_mantem_a_atual`.
- [ ] **Step 2: Run.** Esperado: FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Run** a suíte do backend. Esperado: PASS.
- [ ] **Step 5: Commit** `feat(auditoria): consulta, exportação e encerrar sessões`

### Task 4: tela Auditoria e Usuários com sessões

**Files:**
- Create: `frontend/lib/screens/auditoria.dart`
- Modify:
  - `frontend/lib/api/client.dart`: classe `LinhaAuditoria` e métodos;
  - `frontend/lib/widgets/shell.dart`: item `auditoria`, só admin, como `usuarios`; rota `/auditoria`;
  - `frontend/lib/main.dart`: rota;
  - `frontend/lib/screens/usuarios.dart`.
- Test: `frontend/test/auditoria_test.dart`, `frontend/test/usuarios_test.dart`

**Interfaces:**
- Consumes: Task 3 (JSON).
- Produces:
  - `class LinhaAuditoria { DateTime em; String? usuario, ip; String acao, rota; int status; bool ok; List<({String? mkId, String? mkNome, String texto})> detalhes; }` com `fromJson`;
  - `Future<({List<LinhaAuditoria> linhas, bool truncado})> auditoria({int horas = 168, String? usuario, String? mk, bool falhas = false})`;
  - `Future<void> encerrarSessoes(String u)`;
  - `Usuario` ganha `ultimoLogin` (`DateTime?`) e `sessoes` (`int`).

Tela (`ShellPage` com `titulo: 'Auditoria'` e o subtítulo "Quem fez o quê no NodeBeat"):
- **filtros:** `AbasPilula` com 24 h, 7 dias, 30 dias e 90 dias; dropdown de usuário (os usuários que aparecem nas linhas); dropdown de MK (as MKs que aparecem nos detalhes); chip "Só falhas";
- **ações:** `ExportarBloqueados`, ou o mesmo padrão de exportação já usado, com CSV e PDF de `/api/auditoria?...&formato=`;
- **lista** num `TradeCard`, com `Paginado(porPagina: 20)`:
  - 1ª linha: hora (`dataStyle`), usuário, ação, e o `Selo` "Falhou" em `negative` quando `!ok`;
  - 2ª linha, em `fgSecondary`: MK · texto do detalhe (o 1º, mais "+N") · IP;
- **avisos:** com `truncado`, mostrar "Mostrando as 2000 mais recentes; filtre para ver o resto". Sem linhas: "Nada registrado no período".

Usuários: a 2ª linha de cada usuário ganha "último login há X" (ou "nunca entrou") · "N sessões". O menu da linha, que já existe, ganha "Encerrar sessões", com confirmação.

- [ ] **Step 1: Write the failing widget tests** (padrão do `usuarios_test.dart` com `MockClient`):
  - `mostra linhas com selo Falhou e detalhe da MK`;
  - `trocar período pede horas=720`;
  - `só falhas pede falhas=true`;
  - `lista grande pagina em 20`;
  - `tema escuro renderiza sem erro`;
  - em `usuarios_test`: `mostra último login e sessões` e `encerrar sessões faz POST`.
- [ ] **Step 2: Run** `cd frontend && flutter test test/auditoria_test.dart test/usuarios_test.dart`. Esperado: FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Run** `flutter test` e `flutter analyze`. Esperado: tudo passa, sem avisos novos.
- [ ] **Step 5: Commit** `feat(auditoria): tela de auditoria e sessões em Usuários`

**Fim do ponto 1:** revisão da branch (ponytail-review), depois deploy com o OK do dono e a conferência nos dois temas.

---

## Ponto 2: segurança ao longo do tempo e reinvasão

### Task 5: `seg_hist`, `seg_limpos` e evento de reinvasão

**Files:**
- Modify: `backend/nodebeat/store.py`, `backend/nodebeat/worker.py` (`verificar_mk`), `backend/nodebeat/api.py` (rotas `limpar` e `corrigir`)
- Test: `backend/tests/test_worker_seguranca.py`, `backend/tests/test_api_seguranca.py`

**Interfaces:**
- Produces (`store.py`):
  - `async def garantir_indices_seg(db) -> None`: TTL de 400 dias em `seg_hist.em`; índice `(mk_id, em)`;
  - `async def gravar_seg_hist(db, mk_id: str, em: datetime, estado: str, chaves: list[str], antes: dict | None) -> bool`: só grava quando `estado` ou `set(chaves)` mudou em relação a `antes` (o `seg:<id>` anterior); devolve se gravou; `entraram` e `sairam` vêm ordenados;
  - `async def marcar_limpos(db, mk_id: str, chaves: list[str], por: str, em: datetime) -> None`: faz upsert por `(mk_id, chave)`;
  - `async def limpos(db, mk_id: str) -> dict[str, datetime]`.
- `verificar_mk`, quando a leitura dá certo:
  - chama `gravar_seg_hist`;
  - uma invasão nova com chave em `limpos` vira `Event("seguranca", "reinvasao", ..., f"{nome}: voltou depois da limpeza de {dd/mm}: {titulo}")`;
  - o achado ganha `limpo_em` (ISO).
- As rotas `limpar` e `corrigir`, quando a remoção dá certo, chamam `marcar_limpos` com as chaves feitas e `por=user["usuario"]`.

- [ ] **Step 1: Write the failing tests**:
  - `test_seg_hist_grava_so_quando_muda`: três leituras iguais dão 1 linha; um achado novo dá a 2ª linha, com `entraram == [chave]`;
  - `test_leitura_falha_nao_grava_seg_hist`;
  - `test_reinvasao_vira_evento_proprio`: a chave em `seg_limpos` volta e gera um evento com tipo `reinvasao`, e o achado traz `limpo_em`;
  - `test_chave_limpa_em_outra_mk_nao_e_reinvasao`;
  - `test_limpar_marca_limpos` (API).
- [ ] **Step 2: Run.** Esperado: FAIL.
- [ ] **Step 3: Implementar.** `garantir_indices_seg` entra no startup do worker, junto dos outros índices.
- [ ] **Step 4: Run** a suíte do backend. Esperado: PASS.
- [ ] **Step 5: Commit** `feat(seguranca): histórico das verificações e aviso de reinvasão`

### Task 6: API de evolução e linha do tempo

**Files:**
- Create: `backend/nodebeat/seg_evolucao.py` (só cálculo, puro)
- Modify: `backend/nodebeat/api.py`
- Test: `backend/tests/test_seg_evolucao.py`, `backend/tests/test_api_seguranca.py`

**Interfaces:**
- Produces:
  - `def por_dia(linhas: list[dict], mk_ids: list[str], hoje: date, dias: int) -> list[dict]`:
    - recebe as linhas de `seg_hist` em ordem crescente de `em`;
    - para cada dia (fuso SP), o estado de cada MK é o da última linha com `em` até o fim daquele dia; sem linha, conta como `sem_leitura`;
    - devolve `[{"dia": "2026-12-06", "invadida": n, "exposta": n, "ok": n, "sem_leitura": n}]` em ordem crescente;
  - `GET /api/seguranca/evolucao?dias=30` (admin; `dias` entre 7 e 90): `{"dias": por_dia(...)}`. Lê também a última linha anterior ao período, para cada MK começar com o estado que tinha;
  - `GET /api/mks/{id}/seguranca/linha-do-tempo` (admin): as linhas de `seg_hist` daquela MK, da mais nova para a mais velha, até 200.
- [ ] **Step 1: Write the failing tests**:
  - `test_por_dia_carrega_estado_para_os_dias_sem_mudanca`;
  - `test_por_dia_mk_sem_historico_e_sem_leitura`;
  - `test_por_dia_vira_o_dia_em_sao_paulo`: 02:30 UTC conta como o dia anterior;
  - `test_evolucao_so_admin`.
- [ ] **Step 2–4:** red, implementar, green.
- [ ] **Step 5: Commit** `feat(seguranca): evolução diária e linha do tempo por MK`

### Task 7: telas: evolução, linha do tempo e selo "Voltou"

**Files:**
- Modify: `frontend/lib/api/client.dart`, `frontend/lib/screens/seguranca.dart`, `frontend/lib/screens/seguranca_mk.dart`
- Test: `frontend/test/seguranca_test.dart`

**Interfaces:**
- Consumes: Task 6.
- Produces:
  - na Segurança, o card "Evolução · 30 dias", com `GraficoLinha` (confira a assinatura em `widgets/graficos.dart`), séries Invadidas (`negative`) e Expostas (`warning`) por dia, e o "Ver como tabela" já usado nos gráficos;
  - em `seguranca_mk.dart`, o card "Linha do tempo", com `Paginado`: data · selo do estado; 2ª linha "+ entrou: …  − saiu: …";
  - nos achados com `limpo_em`, o `Selo('Voltou', t.negative)` e a dica "limpo em dd/mm".
- [ ] **Step 1:** testes de widget:
  - `evolução desenha as séries e alterna para tabela`;
  - `linha do tempo pagina`;
  - `achado com limpo_em mostra Voltou`.
- [ ] **Step 2–4:** red, implementar, green, mais `flutter analyze`.
- [ ] **Step 5: Commit** `feat(seguranca): telas de evolução, linha do tempo e reinvasão`

**Fim do ponto 2:** revisão, deploy com OK, conferir os dois temas.

---

## Ponto 3: configuração suspeita no backup e referência

### Task 8: `mudancas` com seção e suspeita; referência na rotação

**Files:**
- Modify: `backend/nodebeat/backups.py`, `backend/nodebeat/api.py` (rota `mudancas_backup`, rota nova de referência)
- Test: `backend/tests/test_backups.py`, `backend/tests/test_api_backups.py`

**Interfaces:**
- Produces:
  - `SECOES_SUSPEITAS = ("/user", "/user group", "/user ssh-keys", "/system scheduler", "/system script", "/ip dns static", "/ip service", "/file", "/tool fetch")`;
  - `def mudancas(antes: str, depois: str) -> list[dict]`:
    - devolve `{"tipo": "+"|"-", "secao": str | None, "texto": str, "suspeita": bool}`;
    - a seção é o último cabeçalho `/...` (linha que começa com `/`) visto até a linha, no arquivo de onde ela veio;
    - `suspeita` = `tipo == "+"` e (seção em `SECOES_SUSPEITAS`, ou `"fetch"` ou `"ssh-keys import"` no texto);
    - **atenção:** isto muda o retorno atual, de tuplas para dicts; ajuste a rota e o teste que já existem;
  - `guardar(...)`: a rotação nunca apaga o documento com `referencia: True`; essa referência também não conta nos `MANTER` dias;
  - `async def marcar_referencia(db, mk_id: str, dia: str) -> bool`: tira a marca dos outros dias e põe neste; `False` se o dia não existe;
  - `POST /api/mks/{id}/backups/{dia}/referencia` (admin, 204/404; rótulo de auditoria "Marcar backup de referência"). `GET .../mudancas?contra=referencia` compara o dia com a referência (409 "Nenhuma referência marcada" se não houver);
  - `listar` passa a trazer `referencia` (bool) em cada item.
- [ ] **Step 1: Write the failing tests**:
  - `test_mudancas_traz_secao`: um `add name=x` sob `/system scheduler` vem com `secao == "/system scheduler"` e `suspeita`;
  - `test_linha_que_saiu_nunca_e_suspeita`;
  - `test_fetch_em_qualquer_secao_e_suspeito`;
  - `test_rotacao_preserva_referencia` (Review Focus 5);
  - `test_mudancas_contra_referencia`;
  - `test_referencia_inexistente_404`.
- [ ] **Step 2–4:** red, implementar, green.
- [ ] **Step 5: Commit** `feat(backups): seção, linhas suspeitas e backup de referência`

### Task 9: alerta de configuração suspeita depois do backup

**Files:**
- Modify: `backend/nodebeat/backups.py` (`_fazer`, depois de `guardar`)
- Test: `backend/tests/test_worker_backups.py`

**Interfaces:**
- Consumes: Task 8.
- Produces: depois de guardar o `.rsc` do dia, o worker compara com o dia anterior (se existir) e com a referência (se existir e for outro dia). Junta as linhas suspeitas sem repetir. Se houver alguma, emite `Event("seguranca", "config_suspeita", MkRef(...), f"{nome}: configuração suspeita no backup de {dd/mm} ({n} linhas)", agora, None, None)`, usando o mesmo envio de eventos do worker (`_emit`/`webhook.enqueue`; veja como `worker.py` faz). Falhar ao comparar não pode marcar o backup como falho: só vai para o log.
- [ ] **Step 1:**
  - `test_backup_com_usuario_novo_emite_config_suspeita`;
  - `test_backup_sem_mudanca_suspeita_nao_emite`;
  - `test_primeiro_backup_sem_anterior_nao_emite`;
  - `test_erro_na_comparacao_nao_falha_o_backup`.
- [ ] **Step 2–4:** red, implementar, green.
- [ ] **Step 5: Commit** `feat(backups): avisa configuração suspeita no backup diário`

### Task 10: card Backups: referência e janela de mudanças

**Files:**
- Modify: `frontend/lib/api/client.dart` (`mudancasBackup` ganha `contra` e os campos `secao` e `suspeita`; `marcarReferencia`), `frontend/lib/widgets/backups_mk.dart`
- Test: `frontend/test/backups_mk_test.dart`

**Interfaces:**
- Produces:
  - a linha da referência mostra o `Selo('Referência', t.info)`;
  - as ações da linha ganham "Marcar como referência" (admin);
  - a janela de Mudanças tem `AbasPilula` "Dia anterior | Referência" (a segunda desabilitada sem referência), mostra o cabeçalho de cada seção e o `Selo('Atenção', t.negative)` nas linhas suspeitas. As suspeitas vêm primeiro.
- [ ] **Step 1:**
  - `mudanças agrupa por seção e marca suspeitas`;
  - `comparar com referência pede contra=referencia`;
  - `marcar referência faz POST e mostra selo`.
- [ ] **Step 2–4:** red, implementar, green, mais `flutter analyze`.
- [ ] **Step 5: Commit** `feat(backups): referência e linhas suspeitas na tela`

**Fim do ponto 3:** revisão, deploy com OK e conferência dos dois temas. Atualizar a memória do projeto.
