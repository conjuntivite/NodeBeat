# Lote 5a: aparelhos no switch — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** card "Aparelhos" no detalhe de cada switch: IP, MAC, nome, fabricante, porta, link, trocou/sumiu, IP repetido e faixa livre (portas e IPs), com filtro.

**Architecture:** o worker grava, a cada ciclo, uma linha por (switch, MAC) na coleção `aparelhos_switch`. Os UniFi gravam a partir dos clientes do controlador (`run_unifi`); os outros, a partir da tabela de MACs lida por SNMP (`run_equipamentos`, fora do timeout do switch). A API junta as linhas com o estado das portas e calcula uplinks, IP repetido e faixa livre num módulo puro. A tela ganha um card próprio.

**Tech Stack:** Python 3 / FastAPI / motor (Mongo) / Redis; pytest com mongomock_motor e fakeredis; Flutter web com flutter_test.

**Spec:** `docs/superpowers/specs/2026-12-05-lote5a-aparelhos-no-switch-design.md`

## Global Constraints

- Nada escreve no switch nem no controlador: só leitura SNMP/API.
- MAC sempre em minúsculas com `:` (`mapa.norm_mac(...).lower()`).
- Falha na leitura de MACs nunca muda status, estado gravado nem alerta do switch.
- `ip` de uma linha é o último conhecido: leitura sem IP não apaga o gravado.
- Linha com `visto_ultimo` há mais de 30 dias é apagada.
- IP livre: não calcula para rede maior que /22; texto da ressalva: "Aparelho desligado com IP fixo não aparece: livre quer dizer sem uso visto".
- Tela: Trade UI (só tokens, dois temas, `tabularFigures` nos números, sem emoji), lista com `Paginado`, duas linhas por item, ações no fim da linha (CLAUDE.md do repo).
- Testes: backend `backend/.venv/Scripts/python -m pytest -q`; frontend `flutter test` e `flutter analyze` em `frontend/`.
- Commit por tarefa, sem push.

## Review Focus

1. Switch sem nenhuma linha ainda (recém-cadastrado, Dell sem resposta à tabela de MACs): o card diz "Ainda sem leitura dos aparelhos" e não quebra. Teste na Task 5 e na Task 6.
2. Entrada da tabela de MACs numa porta que não existe no estado (porta da CPU, ifIndex sem nome): é ignorada, não vira aparelho. Teste na Task 3.
3. Switch cujo IP não está em nenhuma rede conhecida, ou rede /16: `ips_livres` devolve o motivo em vez de lista. Teste na Task 1.
4. Filtro por MAC digitado em maiúsculas ou sem `:` acha o aparelho. Teste na Task 6.
5. Leitura de MACs estoura o tempo: o status do switch e o estado gravado no Redis ficam como no ciclo sem a leitura. Teste na Task 3.

---

### Task 1: módulo puro `aparelhos_switch`

**Files:**
- Create: `backend/nodebeat/aparelhos_switch.py`
- Test: `backend/tests/test_aparelhos_switch.py`

**Interfaces:**
- Produces:
  - `num_porta(nome: str) -> str | None`: o número no fim do nome (`"0/12"` → `"12"`, `"12"` → `"12"`, `"Porta 3"` → `"3"`).
  - `ips_livres(rede: str | None, usados: set[str]) -> dict`: `{"rede": str|None, "faixas": [{"de", "ate", "n"}], "motivo": str|None}`.
  - `montar(linhas: list[dict], portas: dict[str, dict], ips_switches: set[str], portas_uplink_unifi: set[str], agora: datetime) -> dict`: `{"aparelhos", "uplinks", "ips_repetidos", "portas_livres"}`.
    - `linhas`: documentos de `aparelhos_switch` (`mac, porta, porta_anterior, trocou_em, ip, nome, fabricante, visto_primeiro, visto_ultimo`, datas `datetime` UTC).
    - `portas`: estado do equipamento (`{nome: {"up": bool, "velocidade": int|None, "desde": iso}}`).
    - `ips_switches`: IPs dos outros switches cadastrados.
    - `portas_uplink_unifi`: números de porta marcados `uplink` pelo controlador.

- [ ] **Step 1: testes que falham**

```python
from datetime import UTC, datetime, timedelta
from nodebeat import aparelhos_switch as a

T = datetime(2026, 12, 5, 12, tzinfo=UTC)

def linha(mac, porta, ip=None, visto=T, **kw):
    return {"mac": mac, "porta": porta, "ip": ip, "nome": None, "fabricante": None,
            "visto_primeiro": T - timedelta(days=3), "visto_ultimo": visto, "porta_anterior": None,
            "trocou_em": None} | kw

PORTAS = {"0/1": {"up": True, "velocidade": 1000, "desde": T.isoformat()},
          "0/2": {"up": False, "velocidade": None, "desde": T.isoformat()},
          "0/3": {"up": False, "velocidade": None, "desde": T.isoformat()},
          "0/24": {"up": True, "velocidade": 1000, "desde": T.isoformat()}}

def test_num_porta():
    assert [a.num_porta(n) for n in ("0/12", "12", "Porta 3", "ge-0")] == ["12", "12", "3", "0"]

def test_ips_livres_agrupa_faixas_e_tira_rede_e_broadcast():
    r = a.ips_livres("192.168.1.0/29", {"192.168.1.1", "192.168.1.4"})
    assert r == {"rede": "192.168.1.0/29", "motivo": None,
                 "faixas": [{"de": "192.168.1.2", "ate": "192.168.1.3", "n": 2},
                            {"de": "192.168.1.5", "ate": "192.168.1.6", "n": 2}]}

def test_ips_livres_rede_grande_ou_desconhecida_da_motivo():
    assert a.ips_livres("10.0.0.0/16", set())["motivo"] == "Rede maior que /22: não calculado"
    assert a.ips_livres(None, set()) == {"rede": None, "faixas": [], "motivo": "Rede do switch não identificada"}

def test_montar_porta_de_outro_switch_vira_uplink_e_resto_lista():
    linhas = [linha("aa:00:00:00:00:01", "0/1", "192.168.1.50"),
              linha("aa:00:00:00:00:02", "0/1", "192.168.1.51"),   # 2 na mesma porta, sem switch: lista os dois
              linha("bb:00:00:00:00:09", "0/24", "192.168.1.2"),    # IP de outro switch cadastrado
              linha("cc:00:00:00:00:03", "0/24", "192.168.1.60")]
    r = a.montar(linhas, PORTAS, {"192.168.1.2"}, set(), T)
    assert [x["mac"] for x in r["aparelhos"]] == ["aa:00:00:00:00:01", "aa:00:00:00:00:02"]
    assert r["uplinks"] == [{"porta": "0/24", "n": 2}]
    assert r["aparelhos"][0]["link"] == {"up": True, "velocidade": 1000, "desde": T.isoformat()}

def test_montar_uplink_do_unifi_pelo_numero():
    r = a.montar([linha("aa:00:00:00:00:01", "24")], PORTAS, set(), {"24"}, T)
    assert r["aparelhos"] == [] and r["uplinks"] == [{"porta": "24", "n": 1}]

def test_presente_trocou_e_ip_repetido():
    linhas = [linha("aa:00:00:00:00:01", "0/1", "192.168.1.80", porta_anterior="0/3", trocou_em=T - timedelta(hours=2)),
              linha("aa:00:00:00:00:02", "0/1", "192.168.1.80", visto=T - timedelta(minutes=30)),
              linha("aa:00:00:00:00:03", "0/1", "192.168.1.90", visto=T - timedelta(days=2),
                    porta_anterior="0/2", trocou_em=T - timedelta(days=2))]
    r = a.montar(linhas, PORTAS, set(), set(), T)
    ap = {x["mac"]: x for x in r["aparelhos"]}
    assert ap["aa:00:00:00:00:01"]["presente"] and ap["aa:00:00:00:00:01"]["porta_anterior"] == "0/3"
    assert not ap["aa:00:00:00:00:03"]["presente"] and ap["aa:00:00:00:00:03"]["porta_anterior"] is None  # troca > 24 h
    assert r["ips_repetidos"] == [{"ip": "192.168.1.80", "macs": ["aa:00:00:00:00:01", "aa:00:00:00:00:02"]}]

def test_portas_livres_sem_link_e_sem_mac_em_7_dias():
    linhas = [linha("aa:00:00:00:00:01", "0/2", visto=T - timedelta(days=6)),
              linha("aa:00:00:00:00:02", "0/3", visto=T - timedelta(days=8))]
    assert a.montar(linhas, PORTAS, set(), set(), T)["portas_livres"] == ["0/3"]
```

- [ ] **Step 2:** `backend/.venv/Scripts/python -m pytest tests/test_aparelhos_switch.py -q` → falha (módulo não existe).

- [ ] **Step 3: implementar** com estas regras fixas:
  - `presente`: `visto_ultimo` ≥ `agora - 10 min`.
  - `porta_anterior`/`trocou_em` saem só se `trocou_em` ≥ `agora - 24 h`, senão `None`.
  - IP repetido: mesmo `ip` em 2+ linhas com `visto_ultimo` ≥ `agora - 1 h`, macs ordenados.
  - Uplink: porta com alguma linha cujo `ip` ∈ `ips_switches`, ou com `num_porta(porta)` ∈ `portas_uplink_unifi`. `n` = linhas da porta.
  - `link` de cada aparelho: o estado da porta casado pelo nome exato ou, sem isso, por `num_porta`. Sem par, `None`.
  - Ordem dos aparelhos: presentes primeiro, depois por `num_porta` numérico e MAC.
  - `portas_livres`: nomes do estado com `up` falso e sem linha (casada por `num_porta`) vista nos últimos 7 dias, em ordem numérica.
  - Datas na saída em ISO.

- [ ] **Step 4:** mesmo comando → passa.
- [ ] **Step 5:** `git commit -m "feat(aparelhos-switch): montar lista, uplinks, IP repetido e faixa livre"`

### Task 2: gravação e leitura no Mongo

**Files:**
- Modify: `backend/nodebeat/store.py` (perto de `registrar_aparelhos`)
- Test: `backend/tests/test_aparelhos_switch.py`

**Interfaces:**
- Produces:
  - `async gravar_aparelhos_switch(db, eq_id: str, vistos: list[dict], agora: datetime) -> None`. Cada visto: `{"mac", "porta", "ip"|None, "nome"|None, "fabricante"|None}`. Upsert por (`eq_id`, `mac`). Índice único criado aqui.
  - `async listar_aparelhos_switch(db, eq_id: str) -> list[dict]` (datas UTC, via `_utc`).

- [ ] **Step 1: testes que falham** (fixture `db` de `tests.test_worker`):

```python
async def test_gravar_upsert_troca_de_porta_ip_ultimo_conhecido_e_limpeza(db):
    await store.gravar_aparelhos_switch(db, "e1", [{"mac": "aa:00:00:00:00:01", "porta": "0/1", "ip": "192.168.1.5",
                                                   "nome": "dvr", "fabricante": "Hik"}], T)
    await store.gravar_aparelhos_switch(db, "e1", [{"mac": "aa:00:00:00:00:01", "porta": "0/2", "ip": None,
                                                   "nome": None, "fabricante": "Hik"}], T + timedelta(minutes=5))
    [l] = await store.listar_aparelhos_switch(db, "e1")
    assert (l["porta"], l["porta_anterior"], l["trocou_em"]) == ("0/2", "0/1", T + timedelta(minutes=5))
    assert l["ip"] == "192.168.1.5" and l["nome"] == "dvr"          # vazio não apaga o último conhecido
    assert l["visto_primeiro"] == T and l["visto_ultimo"] == T + timedelta(minutes=5)
    await store.gravar_aparelhos_switch(db, "e1", [], T + timedelta(days=31))
    assert await store.listar_aparelhos_switch(db, "e1") == []      # > 30 dias sem ver: some
```

- [ ] **Step 2:** rodar → falha.
- [ ] **Step 3:** implementar (mesma porta: não mexe em `porta_anterior`/`trocou_em`; limpeza `delete_many` de `eq_id` com `visto_ultimo < agora - 30 d`, em toda gravação).
- [ ] **Step 4:** rodar → passa.
- [ ] **Step 5:** `git commit -m "feat(aparelhos-switch): gravar e listar por switch"`

### Task 3: coleta por SNMP (Dell e afins)

**Files:**
- Modify: `backend/nodebeat/switches.py`, `backend/nodebeat/worker.py` (`_equipamento`, `run_equipamentos`)
- Test: `backend/tests/test_switches.py`, `backend/tests/test_worker_equipamentos.py`

**Interfaces:**
- Consumes: `store.gravar_aparelhos_switch` (Task 2), `store.listar_firewalls`/`store.listar_aparelhos`, `store.listar_ips`, `aparelhos.fabricante`.
- Produces:
  - `async switches.ler_fdb(ip: str, community: str, *, walk=snmp.walk) -> dict[str, str]`: `{mac_minúsculo: nome_da_porta}`, com `FDB`, e `QFDB` se a primeira vier vazia, via `parse_fdb`.
  - `_equipamento(...)` passa a devolver a community quando a leitura de portas deu certo (senão `None`).
  - `run_equipamentos(..., ler_fdb=switches.ler_fdb)`; constante `TIMEOUT_FDB_S = 30`.

- [ ] **Step 1: testes que falham**
  - `test_switches.py::test_ler_fdb_minusculas_e_qbridge`: um walk falso com FDB vazio e QFDB preenchido devolve MACs em minúsculas mapeados ao ifName.
  - `test_worker_equipamentos.py`:
    - `test_dell_grava_aparelhos_com_ip_do_arp_e_ignora_porta_inexistente`: switch manual na sede no ar. `ler_fdb` falso devolve `{"aa:...:01": "0/1", "aa:...:02": "CPU"}`; o estado tem só `0/1`. Um firewall com aparelho ARP `aa:...:01 → 192.168.1.50`. Depois de `run_equipamentos`, `listar_aparelhos_switch` tem uma linha com `ip == "192.168.1.50"` e fabricante preenchido; `"CPU"` não entra.
    - `test_fdb_lento_nao_muda_status_nem_estado`: `ler_fdb` falso faz `await asyncio.sleep(1)` com `TIMEOUT_FDB_S` trocado para `0.01` via monkeypatch. O estado do equipamento no Redis fica `status == "no_ar"`, igual ao do ciclo sem leitura, e nenhuma linha é gravada.
    - `test_switch_unifi_nao_le_fdb`: com `unifi:eq:{id}` no Redis, `ler_fdb` não é chamado.
    - `test_switch_de_mk_usa_ip_do_inventario`: equipamento com `local` = id de uma MK; o IP vem de `inventario_ips` da MK pelo MAC.
- [ ] **Step 2:** rodar → falham.
- [ ] **Step 3: implementar.** Em `um(eq)`, depois do bloco `asyncio.timeout(TIMEOUT_EQ_S)`: se veio community e não existe `unifi:eq:{id}`, então, num `try` próprio com `asyncio.timeout(TIMEOUT_FDB_S)`, `ler_fdb`. Filtra as portas que existem no estado salvo, junta IP (sede: ARP de todos os firewalls por MAC; MK: `listar_ips` da MK por `mac`) e fabricante, e chama `gravar_aparelhos_switch`. Qualquer exceção só gera `log.warning`.
- [ ] **Step 4:** `backend/.venv/Scripts/python -m pytest tests/test_switches.py tests/test_worker_equipamentos.py -q` → passa.
- [ ] **Step 5:** `git commit -m "feat(aparelhos-switch): tabela de MACs por SNMP fora do timeout do switch"`

### Task 4: coleta pelo UniFi

**Files:**
- Modify: `backend/nodebeat/worker.py` (`run_unifi`)
- Test: `backend/tests/test_worker_unifi.py`

**Interfaces:**
- Consumes: `store.gravar_aparelhos_switch` (Task 2).

- [ ] **Step 1: teste que falha** — `test_unifi_grava_clientes_com_fio_no_switch`: com o controlador falso já usado no arquivo (switch casado a um equipamento e um cliente com fio na porta 12, com IP, MAC em maiúsculas, nome e oui), depois de `run_unifi` o switch tem uma linha `{"porta": "12", "mac": <minúsculo>, "ip", "nome", "fabricante"}`.
- [ ] **Step 2:** rodar → falha.
- [ ] **Step 3: implementar.** No laço dos `devs`, depois de anexar `clientes`, chama `gravar_aparelhos_switch(db, eq["id"], vistos, now)` com todos os clientes de todas as portas (porta = `str(idx)`). Fica num `try` próprio: erro aqui não tira o switch do estado.
- [ ] **Step 4:** `... -m pytest tests/test_worker_unifi.py -q` → passa.
- [ ] **Step 5:** `git commit -m "feat(aparelhos-switch): clientes com fio do UniFi"`

### Task 5: rota da API

**Files:**
- Modify: `backend/nodebeat/api.py` (perto de `obter_eq`)
- Test: `backend/tests/test_api_equipamentos.py`

**Interfaces:**
- Consumes: `aparelhos_switch.montar`, `aparelhos_switch.ips_livres` (Task 1), `store.listar_aparelhos_switch` (Task 2).
- Produces: `GET /api/equipamentos/{id}/aparelhos` → `montar(...) | {"ips_livres": ips_livres(...), "lido": bool}`. `lido` é falso quando não há linha nenhuma.
  - `portas`: `history.load_eq_states(r)[id]["portas"]`.
  - `ips_switches`: IPs dos outros equipamentos `tipo="switch"`.
  - `portas_uplink_unifi`: portas com `uplink` em `unifi:eq:{id}`.
  - `nome`: se a linha não tem nome, usa o `apelido` do aparelho de mesmo MAC no firewall (sede).
  - rede: sede → a de `settings.sede_redes` que contém o IP do switch; MK → a rede do inventário da MK (`store.get_inventario`) que contém o IP.
  - usados: o IP do próprio switch e dos outros equipamentos, IPs do ARP dos firewalls com `visto_ultimo` em 30 dias, `ip` das linhas vistas em 30 dias e, se for MK, `listar_ips`.

- [ ] **Step 1: testes que falham**
  - `test_aparelhos_do_switch_sem_leitura`: equipamento novo → 200, `lido` falso, `aparelhos == []`.
  - `test_aparelhos_do_switch_monta_e_calcula_ips_livres`: settings com `sede_redes=["192.168.1.0/29"]`, switch `192.168.1.1`, uma linha com `ip=192.168.1.4`, um aparelho ARP `192.168.1.2` com apelido "DVR" e o mesmo MAC da linha sem nome → o nome é "DVR"; `ips_livres["faixas"] == [{"de": "192.168.1.3", "ate": "192.168.1.3", "n": 1}, {"de": "192.168.1.5", "ate": "192.168.1.6", "n": 2}]`.
  - `test_aparelhos_equipamento_inexistente_404`.
- [ ] **Step 2:** rodar → falham.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** `... -m pytest tests/test_api_equipamentos.py -q`, depois a suíte inteira → passa.
- [ ] **Step 5:** `git commit -m "feat(aparelhos-switch): rota GET /equipamentos/{id}/aparelhos"`

### Task 6: card "Aparelhos" na tela do switch

**Files:**
- Modify: `frontend/lib/api/client.dart`, `frontend/lib/screens/switch_detail.dart`
- Create: `frontend/lib/widgets/aparelhos_switch.dart`
- Test: `frontend/test/aparelhos_switch_test.dart`

**Interfaces:**
- Consumes: a rota da Task 5.
- Produces:
  - `ApiClient.aparelhosSwitch(String id) -> Future<AparelhosSwitch>`, com modelos `AparelhosSwitch` e `AparelhoSwitch` (campos do JSON da Task 5).
  - `AparelhosSwitchCard({required ApiClient api, required String id})`, colocado logo depois do card Portas.

- [ ] **Step 1: testes que falham** (`MockClient` como em `faixas_mk_test.dart`):
  - `sem leitura mostra o aviso`: com `lido` falso aparece "Ainda sem leitura dos aparelhos".
  - `linha em duas partes e porta`: aparece `192.168.1.50` e `DVR recepcao`; a segunda linha contém `Hikvision` e `porta 0/1`, e "era a porta 0/3" quando houver `porta_anterior`.
  - `filtro por IP, MAC sem dois-pontos e nome`: digitar `AA0000000002` deixa só esse aparelho; digitar `dvr` deixa só o DVR.
  - `ausente mostra visto há`: aparelho com `presente` falso mostra "visto há".
  - `ip repetido no topo`: `ips_repetidos` com um item mostra "192.168.1.80 em uso por 2 aparelhos".
  - `uplink resumido`: mostra "porta 0/24: outro switch (2 aparelhos)".
  - `faixa livre`: mostra "Portas: 0/3" e "192.168.1.5 – 192.168.1.6 (2)", junto com a ressalva exata da Global Constraints; com `motivo`, mostra o motivo.
- [ ] **Step 2:** `flutter test test/aparelhos_switch_test.dart` → falha.
- [ ] **Step 3: implementar** com `TradeCard(titulo: 'Aparelhos')`, `TextField` de filtro e `Paginado(porPagina: 15)`.
  - O filtro compara em minúsculas e sem `:` com IP, MAC e nome.
  - Contagem tabular ao lado do filtro.
  - Seção "Faixa livre" no fim, com eyebrow.
  - Ponto de link: `positive` com link, `fgSecondary` sem link.
  - Ausentes em `fgSecondary`.
- [ ] **Step 4:** `flutter analyze` sem avisos e `flutter test` inteiro → passa.
- [ ] **Step 5:** `git commit -m "feat(aparelhos-switch): card Aparelhos no detalhe do switch"`
