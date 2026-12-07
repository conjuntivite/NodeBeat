# Quadro de atendimentos Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tela "Atendimentos" em quadro (Novo → Em atendimento → Finalizado) com todo erro de MK e alerta de firewall, fechando sozinho quando o erro normaliza.

**Architecture:** MK: coleção `atendimentos` reconciliada a cada ciclo do worker contra os rastreadores ativos do `AlertEngine` (chave + início identificam o card; o que sumiu do motor fecha `auto`). Firewall: o card é o próprio documento de `alertas_fw`, mapeado na API; três tipos ganham fechamento automático. Uma API `/api/atendimentos` junta os dois; a tela Flutter arrasta entre colunas.

**Tech Stack:** Python 3 / FastAPI / Motor (Mongo) / Redis no backend (testes: pytest, mongomock_motor, fakeredis); Flutter web (testes: flutter_test com MockClient).

**Spec:** `docs/superpowers/specs/2026-12-07-quadro-atendimentos-design.md`

## Global Constraints

- Colunas: `novo` | `atendimento` | `finalizado`. Fechamento: `auto` | `manual`.
- Motivos de fechamento manual: `resolvido`, `falso_positivo`, `esperado`, `outro` (os mesmos do firewall). Nota obrigatória, 1 a 500 caracteres.
- Finalizado não reabre (409). `atendimento → novo` permitido (limpa atendente).
- Coluna Finalizado na lista: só `finalizado_em` nas últimas 24 h.
- Prioridade MK: `alta` para `offline`, `vpn_caiu` e todo alerta de segurança da MK; `normal` para o resto (inclui `erro_acesso`).
- Alertas de segurança da MK (`Event("seguranca", ...)`: invasão da varredura, `reinvasao`, `config_suspeita` do backup) viram card e **só fecham à mão**; hoje só o webhook os leva a alguém, então precisam estar no quadro antes de desligá-lo.
- Prioridade firewall: `alta` para `wan_caiu`, `firewall_mudo`, `botnet`, `malware`, `ataque_interno`, `admin_externo`, `admin_forca_bruta`; `normal` para o resto.
- Fechamento automático do firewall só para `firewall_mudo` (já existe), `tunel_caiu`, `wan_caiu`, `cpu_alta`.
- Número do card: `AAAA/MM/DD/NNN` (sequência do dia, 3 dígitos), data em America/Sao_Paulo.
- Fora do escopo: coluna Agendados, switches/equipamentos, falha da sede, TV, reabrir.
- Tela segue Trade UI (só tokens, claro e escuro, `tabularFigures` em números, sem emoji); lista longa com `Paginado`.
- Webhook (`NODEBEAT_WEBHOOK_ATIVO=0`) só é desligado depois, com OK do usuário. Nenhuma task deste plano o desliga.

## Review Focus

- Card fechado à mão com a MK ainda fora: o próximo ciclo **não** pode recriá-lo (a identidade é chave + início, e o card finalizado conta). Teste na Task 1.
- Motor congelado (referência da sede fora): nenhum card pode fechar `auto` nesse ciclo. Teste na Task 1.
- MK em `reiniciando` pelo painel: não é observada, os rastreadores ficam; nada abre nem fecha. Coberto pelo mesmo teste do congelado (reconciliar só roda com o motor não congelado e usa só o que o motor tem).
- Dois usuários movendo o mesmo card ao mesmo tempo para Finalizado: o segundo recebe 409, não sobrescreve quem fechou. Teste na Task 3.
- Alerta antigo de firewall sem `numero`: a API devolve `numero: null` e a tela não quebra. Teste na Task 3 e Task 4.

---

### Task 1: Cards de MK abertos e fechados pelo worker

**Files:**
- Modify: `backend/nodebeat/rules.py` (novo método em `AlertEngine`)
- Create: `backend/nodebeat/atendimentos.py`
- Modify: `backend/nodebeat/store.py` (`proximo_numero`)
- Modify: `backend/nodebeat/worker.py:38-44` (`_emit`), `:376`, `:103-122` (`run_cycle`) e `main()` (índices)
- Modify: `backend/nodebeat/backups.py:213`
- Test: `backend/tests/test_atendimentos.py`

**Interfaces:**
- Produces:
  - `AlertEngine.ativos(self) -> list[Ativo]`; `Ativo` = `@dataclass(frozen=True)` em `rules.py` com `chave: str, mk: MkRef, tipo: str, detalhe: str, inicio: datetime`. Só rastreadores em `alerting`/`recovering`, com `mk`, sem `eq`, chave ≠ `"sede"`.
  - `store.proximo_numero(db, quando: datetime) -> str` → `"2026/12/07/001"`; contador em `db.contadores` (`_id: "atend:20261207"`, `$inc` com `upsert`, `return_document=AFTER`).
  - `atendimentos.reconciliar(db, ativos: list[Ativo], agora: datetime) -> None`.
  - `atendimentos.garantir_indices(db) -> None`: índices `[("chave",1),("aberto_em",1)]` e `[("coluna",1),("finalizado_em",-1)]`.
  - `atendimentos.PRIORIDADE_ALTA_MK = {"offline", "vpn_caiu"}`.
  - `atendimentos.abrir_seguranca(db, evs: list[Event], agora: datetime) -> None`: para cada evento `seguranca` com `mk`, cria card em `novo`, prioridade `alta`, `chave = f"seg:{mk.id}:{tipo}:{inicio.isoformat()}"`, `aberto_em = inicio`, `detalhe` do evento. `reconciliar` ignora cards com chave `seg:` (nunca fecham `auto`).
  - `worker._emit(r, evs, db=None)`: com `db`, chama `abrir_seguranca` depois do webhook; os dois emissores de segurança passam `db` (`worker.py` na varredura, `backups.py:213`).
  - Documento: `numero, mk_id, mk_nome, chave, tipo, detalhe, prioridade, aberto_em, coluna, atendente, atendido_em, finalizado_em, fechamento, finalizado_por, motivo, notas`.

- [ ] **Step 1: Write the failing tests** em `backend/tests/test_atendimentos.py` (fixtures `db` mongomock e `T0` como em `test_worker.py`):

```python
async def test_ativo_novo_abre_card_em_novo(db):
    await reconciliar(db, [ativo("m1|mk", "offline")], T0)
    c = await db.atendimentos.find_one()
    assert (c["coluna"], c["prioridade"], c["numero"]) == ("novo", "alta", "2026/01/01/001")

async def test_mesmo_ativo_nao_duplica_e_troca_de_tipo_atualiza_sem_mudar_coluna(db):
    await reconciliar(db, [ativo("m1|mk", "vpn_caiu")], T0)
    await db.atendimentos.update_one({}, {"$set": {"coluna": "atendimento", "atendente": "ana"}})
    await reconciliar(db, [ativo("m1|mk", "offline")], T0 + timedelta(minutes=1))
    assert await db.atendimentos.count_documents({}) == 1
    c = await db.atendimentos.find_one()
    assert (c["tipo"], c["coluna"], c["atendente"]) == ("offline", "atendimento", "ana")

async def test_ativo_que_sumiu_fecha_auto_em_qualquer_coluna(db):
    await reconciliar(db, [ativo("m1|mk", "offline"), ativo("m1|cpu_alta", "cpu_alta")], T0)
    await db.atendimentos.update_one({"chave": "m1|mk"}, {"$set": {"coluna": "atendimento"}})
    await reconciliar(db, [], T0 + timedelta(minutes=5))
    assert {(c["coluna"], c["fechamento"]) async for c in db.atendimentos.find()} == {("finalizado", "auto")}

async def test_fechado_a_mao_com_erro_ativo_nao_reabre(db):
    a = ativo("m1|mk", "offline")
    await reconciliar(db, [a], T0)
    await db.atendimentos.update_one({}, {"$set": {"coluna": "finalizado", "fechamento": "manual"}})
    await reconciliar(db, [a], T0 + timedelta(minutes=5))
    assert await db.atendimentos.count_documents({}) == 1

async def test_nova_queda_depois_do_retorno_abre_outro(db):
    await reconciliar(db, [ativo("m1|mk", "offline", inicio=T0)], T0)
    await reconciliar(db, [], T0 + timedelta(minutes=5))
    await reconciliar(db, [ativo("m1|mk", "offline", inicio=T0 + timedelta(minutes=9))], T0 + timedelta(minutes=9))
    assert await db.atendimentos.count_documents({}) == 2

async def test_alerta_de_seguranca_abre_card_alto_que_nao_fecha_sozinho(db):
    ev = Event("seguranca", "config_suspeita", MkRef("m1", "MK 1"), "MK 1: usuário novo", T0, None, None)
    await abrir_seguranca(db, [ev], T0)
    await reconciliar(db, [], T0 + timedelta(minutes=5))
    c = await db.atendimentos.find_one()
    assert (c["coluna"], c["prioridade"], c["tipo"]) == ("novo", "alta", "config_suspeita")

async def test_backup_com_config_suspeita_abre_card(db, r, tmp_path): ...  # mesmo cenário de test_worker_backups.py:229

def test_engine_ativos_so_mk_confirmadas():
    # pendente (antes de 2 min), sede e equipamento ficam fora; alerting e recovering entram
    ...  # monta AlertEngine(confirm_s=120), observa offline em T0 e T0+130s; observe_reference(False) etc.
    assert [a.chave for a in eng.ativos()] == ["m1|mk"]

async def test_run_cycle_congelado_nao_fecha_card(db, r):
    # um ciclo derruba m1 (card aberto); no seguinte a referência falha (motor congela): card segue aberto
```

Helper no teste: `ativo(chave, tipo, inicio=T0)` → `Ativo(chave, MkRef(chave.split("|")[0], "MK 1"), tipo, "det", inicio)`.

- [ ] **Step 2: Run** `cd backend && python -m pytest tests/test_atendimentos.py -q` → FAIL (`ImportError: atendimentos`).

- [ ] **Step 3: Implement** `Ativo` e `AlertEngine.ativos()` em `rules.py`; `proximo_numero` em `store.py`; `reconciliar` e `garantir_indices` em `atendimentos.py`.
  `reconciliar`: para cada ativo, busca card por `{chave, aberto_em: inicio}` (qualquer coluna). Sem card: insere em `novo` com `numero = await store.proximo_numero(db, agora)`. Com card não finalizado: `$set` tipo, detalhe, prioridade, mk_nome. Depois: `update_many` dos cards `coluna != finalizado` cujo par `(chave, aberto_em)` não está entre os ativos → `coluna: finalizado, fechamento: auto, finalizado_em: agora`. Se a mesma MK tem a chave `<mk_id>|mk` entre os ativos, o card fechado ganha a nota de sistema "a MK inteira caiu" (usuário `sistema`).

- [ ] **Step 4: Hook no worker.** `_emit` ganha `db=None` e chama `abrir_seguranca` (try/except com `log.warning`); passar `db` em `worker.py:376` e `backups.py:213`. Em `run_cycle`, depois do `asyncio.gather` e dentro do `if not engine.frozen:`: `await atendimentos.reconciliar(db, engine.ativos(), now)` em `try/except Exception` com `log.warning` (o quadro não pode derrubar o ciclo). Em `main()`, junto dos outros índices: `await atendimentos.garantir_indices(db)`. MK apagada não precisa de código: `forget_mk` tira os rastreadores e o próximo `reconciliar` fecha `auto`.

- [ ] **Step 5: Run** `python -m pytest tests/test_atendimentos.py tests/test_rules.py tests/test_worker.py -q` → PASS.

- [ ] **Step 6: Commit** `feat(atendimentos): cards de MK abertos e fechados pelo worker`.

---

### Task 2: Firewall — número no alerta e fechamento automático

**Files:**
- Modify: `backend/nodebeat/store.py` (`inserir_alertas_fw`, novo `fechar_alertas_fw`)
- Modify: `backend/nodebeat/worker.py` (`_alertas_de_um_fw`, `_snmp_de_um_fw`)
- Test: `backend/tests/test_atendimentos.py` (seção firewall) e `backend/tests/test_worker.py` se já houver fixture de firewall lá; senão no mesmo arquivo novo.

**Interfaces:**
- Consumes: `store.proximo_numero` (Task 1).
- Produces: `store.fechar_alertas_fw(db, fw_id: str, tipo: str, quando: datetime, *, ip_externo: list[str] | None = None) -> None` — `update_many` em `{"fw_id", "tipo", "em" < quando} | _ABERTO` (+ `ip_externo $in` quando dado) com `$set fim: quando`. Alertas novos passam a ter `numero`.

- [ ] **Step 1: Write the failing tests:**

```python
async def test_alerta_fw_novo_ganha_numero(db): ...  # inserir_alertas_fw → doc["numero"] == "2026/01/01/001"
async def test_tunel_que_voltou_fecha_so_o_dele(db):
    # alertas tunel_caiu abertos para 198.51.100.7 e 198.51.100.8; fechar com ip_externo=["198.51.100.7"]
    # → só o .7 ganha fim
async def test_fechar_nao_mexe_em_alerta_encerrado_a_mao(db): ...  # visto=True continua com fim None
async def test_snmp_cpu_normal_fecha_cpu_alta(db, r): ...  # _snmp_de_um_fw com cpu 20 → cpu_alta aberto ganha fim
async def test_snmp_tunel_de_volta_fecha_tunel_caiu(db, r): ...  # peer de volta na tabela → fim
async def test_evento_wan_up_fecha_wan_caiu(db): ...  # eventos_fw tipo wan estado up depois do alerta → fim
```

- [ ] **Step 2: Run** → FAIL.

- [ ] **Step 3: Implement.** `inserir_alertas_fw`: cada alerta recebe `numero` (uma chamada a `proximo_numero` por alerta). Em `_snmp_de_um_fw`, depois de gravar a amostra: se `d["cpu"] is not None and d["cpu"] < alertas_fw.CPU_ALTA`, fecha `cpu_alta`; fecha `tunel_caiu` com `ip_externo=[t["peer"] for t in d.get("tuneis") or []]` quando a lista não estiver vazia. Em `_alertas_de_um_fw`: se algum evento `tipo == "wan" and estado == "up"`, fecha `wan_caiu` com `quando` = `recebido_em` do último desses eventos.

- [ ] **Step 4: Run** `python -m pytest tests -q -k "atendimentos or alertas_fw or worker"` → PASS.

- [ ] **Step 5: Commit** `feat(firewall): número no alerta e fechamento automático de túnel, WAN e CPU`.

---

### Task 3: API `/api/atendimentos`

**Files:**
- Modify: `backend/nodebeat/atendimentos.py` (listar, mover, anotar)
- Modify: `backend/nodebeat/api.py` (rotas no router `mks`, que já exige login; modelo `MoverIn`)
- Test: `backend/tests/test_api_atendimentos.py` (padrão de `test_api_firewalls.py`)

**Interfaces:**
- Consumes: documentos da Task 1; `store.assumir_alerta`, `store.encerrar_alerta`, `store.anotar_alerta`, `_ABERTO`.
- Produces (JSON de cada card, usado pela Task 4):
  `{origem: "mk"|"firewall", id, numero: str|null, titulo, tipo, detalhe, prioridade: "alta"|"normal", coluna, aberto_em, atendente: str|null, fechamento: "auto"|"manual"|null, finalizado_por: str|null, finalizado_em: str|null, notas: [{usuario, em, texto}], link: "/mk/<id>"|"/firewall"}`.
  Firewall: `titulo` = nome do firewall; `coluna` mapeada (`finalizado` se `visto` ou `fim`; `atendimento` se `responsavel`; senão `novo`); `atendente` = `responsavel`; `fechamento` = `manual` se `visto`, `auto` se `fim`.
- Rotas:
  - `GET /api/atendimentos` → `list[card]`: abertos de MK e firewall + finalizados das últimas 24 h; ordem: prioridade alta primeiro, depois `aberto_em` mais antigo.
  - `POST /api/atendimentos/{origem}/{id}/mover`, corpo `MoverIn{coluna: Literal["novo","atendimento","finalizado"], motivo: Literal[...] | None, nota: str | None (max 500)}` → 204. 422 se `finalizado` sem motivo ou nota vazia; 404 card inexistente; 409 card já finalizado.
  - `POST /api/atendimentos/{origem}/{id}/notas`, corpo `NotaIn` (já existe) → 204.
  - Contador no menu: `GET /api/atendimentos/abertos` → `{"total": int}`.

- [ ] **Step 1: Write the failing tests:**

```python
async def test_lista_junta_mk_e_firewall_alta_primeiro(cli): ...
async def test_finalizado_so_ultimas_24h(cli): ...
async def test_mover_para_atendimento_grava_usuario_logado(cli): ...  # atendente == usuário do token
async def test_devolver_para_novo_limpa_atendente(cli): ...
async def test_finalizar_exige_motivo_e_nota(cli): ...  # 422 sem nota
async def test_finalizar_duas_vezes_da_409(cli): ...    # segundo usuário não sobrescreve finalizado_por
async def test_mover_card_firewall_usa_alerta(cli):
    # atendimento → alertas_fw.responsavel == usuário; finalizado → visto True, motivo, nota em notas
async def test_alerta_fw_antigo_sem_numero(cli): ...  # numero is None, sem erro
async def test_rotas_exigem_login(cli_sem_token): ...  # 401
```

- [ ] **Step 2: Run** `python -m pytest tests/test_api_atendimentos.py -q` → FAIL.

- [ ] **Step 3: Implement** `atendimentos.listar(db, agora) -> list[dict]`, `atendimentos.mover(db, origem, id, coluna, usuario, agora, motivo=None, nota=None) -> Literal["ok","nao_existe","ja_finalizado"]`, `atendimentos.anotar(db, origem, id, usuario, texto, agora) -> bool`. MK finalizar: `update_one` filtrando `coluna != "finalizado"` (atômico: é o que garante o 409 sem sobrescrever). Firewall delega às funções de `store` que já existem. Rotas em `api.py` no router `mks`.

- [ ] **Step 4: Run** `python -m pytest tests -q` → toda a suíte PASS.

- [ ] **Step 5: Commit** `feat(atendimentos): API do quadro`.

---

### Task 4: Tela "Atendimentos"

**Files:**
- Modify: `frontend/lib/api/client.dart` (classe `Atendimento` + métodos)
- Create: `frontend/lib/screens/atendimentos.dart`
- Modify: `frontend/lib/widgets/shell.dart` (item `(chave: 'atendimentos', rotulo: 'Atendimentos', icone: Icons.view_kanban_outlined)` logo após `firewall`; `_rotas['atendimentos'] = '/atendimentos'`)
- Modify: `frontend/lib/main.dart` (`_route`: `['atendimentos'] => AtendimentosScreen(api: api)`)
- Test: `frontend/test/atendimentos_test.dart` (padrão de `firewall_test.dart`: `MockClient`, 1400×900, dois temas)

**Interfaces:**
- Consumes: JSON da Task 3.
- Produces: `Atendimento.fromJson`, `ApiClient.atendimentos() -> Future<List<Atendimento>>`, `ApiClient.moverAtendimento(String origem, String id, String coluna, {String? motivo, String? nota})`, `ApiClient.anotarAtendimento(String origem, String id, String texto)`, `AtendimentosScreen({required ApiClient api})`.

- [ ] **Step 1: Write the failing tests:**

```dart
testWidgets('três colunas com contador e cards nas colunas certas', ...);  // 'Novo' '2', 'Em atendimento' '1', 'Finalizado' '1'
testWidgets('card mostra número, título, etiqueta do tipo, atendente e idade', ...); // 'Sem atendente' quando null; numero null não quebra
testWidgets('Mover leva para Em atendimento via POST', ...);  // corpo {'coluna': 'atendimento'}
testWidgets('Mover para Finalizado pede motivo e nota; sem nota não envia', ...);
testWidgets('arrastar para Finalizado abre o mesmo diálogo', ...);  // t.drag do card até a coluna
testWidgets('finalizado automático mostra "fechado automaticamente" e a duração', ...);
testWidgets('filtro MK/Firewall e busca por nome', ...);
testWidgets('dois temas sem overflow', ...);
```

- [ ] **Step 2: Run** `cd frontend && flutter test test/atendimentos_test.dart` → FAIL.

- [ ] **Step 3: Implement** a tela: `AppShell(ativo: 'atendimentos', titulo: 'Atendimentos')`; três colunas em `Row` dentro de `SingleChildScrollView` horizontal quando a largura < 3 × 320; cada coluna é um `DragTarget<Atendimento>` com cabeçalho (título, ícone, `Selo` com contador) e `LongPressDraggable`/`Draggable` por card. Botão "Mover" abre menu com as colunas válidas (com `Semantics`/`tooltip`). Soltar ou escolher Finalizado abre diálogo com `DropdownButton` de motivo (`Resolvido`, `Falso positivo`, `Esperado`, `Outro`) e nota obrigatória; cancelar não envia. Tocar no card abre detalhe (linha do tempo, notas, campo de nota, botão para `link`). Etiqueta do tipo: `negative` para offline/vpn_caiu/wan_caiu/firewall_mudo/botnet/malware/ataques e segurança da MK (config_suspeita, reinvasao, tipos da varredura), `warning` para cpu_alta/memoria_alta/interface_caida/tunel_caido/tunel_caiu, `info` para o resto. Finalizado em `Paginado`. `Timer.periodic(30 s)` recarrega; cancelado no `dispose`. Erro de mover mostra `SnackBar` com a mensagem da API e recarrega.

- [ ] **Step 4: Run** `flutter analyze` e `flutter test` (suíte toda) → sem issues, PASS.

- [ ] **Step 5: Commit** `feat(atendimentos): tela do quadro`.

---

### Task 5: Deploy e conferência

- [ ] **Step 1:** Pedir OK ao usuário para o deploy. Com OK: `bash deploy/deploy.sh` (recria api, worker e web).
- [ ] **Step 2:** Conferir: `docker ps` todos de pé; `GET /api/atendimentos` sem login → 401; tela `/#/atendimentos` abre (navegador) e mostra as quedas atuais (ex.: COSMOBRITA).
- [ ] **Step 3:** `git push`. Avisar o usuário que o webhook segue ligado até ele conferir o quadro e pedir para desligar (`NODEBEAT_WEBHOOK_ATIVO=0` no `.env` do servidor + recriar o worker, com novo OK).
