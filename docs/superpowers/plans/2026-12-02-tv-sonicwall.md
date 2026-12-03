# TV do SonicWall — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** TV pública `/tv/sonicwall` com os ataques que o SonicWall da sede bloqueia (Geo-IP e Botnet), no layout da `/tv`.

**Architecture:** O receptor de syslog reconhece o IP do SonicWall (`.env`), descarta tudo que não é ataque pelo `m=` antes de traduzir, conta (tipo, IP) em memória e grava um lote a cada 10 s em `ataques_sonicwall`. Rotas públicas `/api/tv/sonicwall/*` respondem **no mesmo formato** das rotas `/api/tv/*` (com `mk_nome="Sede"`, `via=<tipo>`, `sucesso=false`), então o front reaproveita `MapaAtaques` trocando só o prefixo da URL e o título.

**Tech Stack:** Python 3 / FastAPI / motor (testes com mongomock_motor, pytest-asyncio); Flutter web (flutter_test); nginx.

**Spec:** `docs/superpowers/specs/2026-12-02-tv-sonicwall-design.md`

> **Executado em 03/12 sobre o ramo `feat/seguranca-sonicwall`** (aba Firewall, de 30/11, que esta sessão não conhecia).
> Mudanças em relação ao texto abaixo: sem `NODEBEAT_SONICWALL_IP` (o SonicWall é reconhecido pelo cadastro da aba
> Firewall, `fw:<id>` no mapa do syslog); `codigo`/`ataque` entraram no `sonicwall.py` do ramo em vez de um módulo novo;
> o ruído (m=97/98/537) sai antes do parse fora do modo captura. Tasks 1 a 4 feitas; falta a conferência no servidor.

## Global Constraints

- Tela e rotas **públicas, sem sessão**; resposta com lista fechada de campos (`tv.CAMPOS_ATAQUE`). Nunca: IP/porta de destino, MAC, nome de regra, `fw=` (IP público da sede), usuário. Destino é sempre `"Sede"`.
- Descartar Connection Opened/Closed (m=98/537), Web site hit (m=97) e qualquer `m=` fora da lista de permissão. Navegação dos usuários nunca é gravada.
- Tipos aceitos agora: `1198 → "geoip"`, `1200 → "botnet"`. Outros só com amostra real.
- Só ataque com **origem pública** (`ipaddress.ip_address(ip).is_global`).
- `NODEBEAT_SONICWALL_IP` vazio = recurso desligado (nenhum pacote vai para o caminho do SonicWall).
- Retenção = `syslog_dias` (TTL); lote a cada 10 s; tops de 24 h relidos no máximo a cada 60 s.
- UI segue Trade UI (tokens, temas claro/escuro); sem emoji.

## Review Focus

1. **Linha real com campos em outra ordem ou com `msg` contendo `=`** → o tradutor ainda acha `m=` e `src=` certos (teste com as linhas reais, Task 1).
2. **Rajada com milhares de IPs distintos (varredura distribuída)** → a memória do contador tem teto (`MAX_CHAVES_SONICWALL = 5000`); excedente vai para `descartes`, não derruba o receptor (Task 2).
3. **Mongo fora do ar na hora do lote** → o lote é perdido com aviso no log, o receptor continua (mesma regra de `gravar`) (Task 2).
4. **Cursor antigo/inválido na rota pública** → 400 para inválido; cursor velho não varre mais que 10 min (igual a `/api/tv/ataques`) (Task 3).
5. **SonicWall com IP que também é de MK/equipamento no mapa** → o SonicWall vence (checado antes do mapa) (Task 2).

---

### Task 1: Tradutor `sonicwall.py` (puro)

**Files:**
- Create: `backend/nodebeat/sonicwall.py`
- Create: `backend/tests/amostras_sonicwall.txt` (linhas reais da captura de 02/12, uma por tipo: 98, 537, 97, 1198, 1200; trocar `fw=` e `natDst`/`natSrc` da sede por `198.51.100.1`, manter IPs de atacantes)
- Test: `backend/tests/test_sonicwall.py`

**Interfaces:**
- Produces: `TIPOS: dict[int, str] = {1198: "geoip", 1200: "botnet"}`; `ataque(dado: bytes) -> tuple[str, str] | None` → `(tipo, ip_origem)` ou `None`; `codigo(dado: bytes) -> int | None` (o `m=` da linha).

- [ ] **Step 1: Testes**

```python
LINHAS = {int(re.search(rb" m=(\d+) ", l)[1]): l for l in (Path(__file__).parent / "amostras_sonicwall.txt").read_bytes().splitlines() if l}

def test_geoip(): assert sonicwall.ataque(LINHAS[1198]) == ("geoip", "179.238.105.246")
def test_botnet(): assert sonicwall.ataque(LINHAS[1200]) == ("botnet", "77.91.71.30")
def test_ruido_descartado():
    for m in (97, 98, 537): assert sonicwall.ataque(LINHAS[m]) is None
def test_origem_privada_descartada():
    assert sonicwall.ataque(LINHAS[1198].replace(b"src=179.238.105.246", b"src=192.168.1.50")) is None
def test_lixo(): assert sonicwall.ataque(b"") is None and sonicwall.ataque(b"\xff\x00 m=1198 ") is None
def test_codigo(): assert sonicwall.codigo(LINHAS[98]) == 98 and sonicwall.codigo(b"x") is None
```

- [ ] **Step 2:** `cd backend && pytest tests/test_sonicwall.py -v` → FAIL (módulo não existe).
- [ ] **Step 3:** Implementar. `codigo` por regex em bytes `rb" m=(\d+) "` nos primeiros 2048 bytes; `ataque` sai cedo se `codigo` não estiver em `TIPOS`, depois pega `rb" src=([\d.]+):"` e exige `is_global` (ValueError → None).
- [ ] **Step 4:** `pytest tests/test_sonicwall.py -v` → PASS.
- [ ] **Step 5:** `git commit -m "feat(sonicwall): tradutor do syslog (Geo-IP e Botnet)"`

### Task 2: Receptor, gravação em lote e config

**Files:**
- Modify: `backend/nodebeat/config.py` (campo + leitura), `deploy/.env.example` (bloco comentado `NODEBEAT_SONICWALL_IP=`)
- Modify: `backend/nodebeat/store.py` (funções abaixo)
- Modify: `backend/nodebeat/syslog.py` (`Receptor`, `gravar_sonicwall`, `main`)
- Test: `backend/tests/test_syslog.py`, `backend/tests/test_store_eventos.py`

**Interfaces:**
- Consumes: `sonicwall.ataque`.
- Produces:
  - `Settings.sonicwall_ip: str | None = None` (via `_ip_opcional("NODEBEAT_SONICWALL_IP")`, passado como keyword no `load_settings`).
  - `store.garantir_indices_sonicwall(db, dias: int) -> None` — TTL em `quando` (nome `ttl_quando`, mesmo esquema de troca de `garantir_indices_eventos`).
  - `store.inserir_ataques_sonicwall(db, docs: list[dict]) -> None` — docs `{"ip": str, "tipo": str, "n": int, "quando": datetime}`.
  - `store.listar_ataques_sonicwall_apos(db, cursor: ObjectId | None, limite: int) -> list[dict]` — `_id > cursor`, ordem crescente, mantém `_id`, datas UTC (`_utc`).
  - `store.ultimo_ataque_sonicwall_id(db) -> ObjectId | None`.
  - `store.somar_ataques_sonicwall(db, desde: datetime) -> list[dict]` — `[{"ip", "tipo", "n"}]` somando `n` por (ip, tipo) com `quando >= desde` (em Python se o mongomock não tiver o `$group` necessário).
  - `Receptor(..., sonicwall_ip: str | None = None)`; atributo `Receptor.sonicwall: Counter[(tipo, ip)]`; constante `MAX_CHAVES_SONICWALL = 5000`.
  - `syslog.gravar_sonicwall(db, rec: Receptor, intervalo_s: float = 10.0) -> None` (laço infinito).

- [ ] **Step 1: Testes**

```python
async def test_sonicwall_conta_ataque_e_ignora_ruido():  # usa montar(...) com sonicwall_ip="127.0.0.1"
    rec, fila, pedir, transp = await montar({}, sonicwall_ip="127.0.0.1")
    await enviar(transp, LINHAS[1198], LINHAS[1198], LINHAS[98], LINHAS[97])
    assert rec.sonicwall == Counter({("geoip", "179.238.105.246"): 2})
    assert fila.empty() and not pedir.called  # não vira evento de MK nem pede recarga

async def test_sonicwall_vence_o_mapa():
    rec, fila, pedir, transp = await montar({"127.0.0.1": "mk1"}, sonicwall_ip="127.0.0.1")
    await enviar(transp, LINHAS[1200]);  assert fila.empty() and rec.sonicwall

async def test_sonicwall_teto_de_chaves():  # rec.sonicwall com MAX_CHAVES_SONICWALL chaves; IP novo -> descartes["sonicwall_teto", ""] += 1

async def test_sem_sonicwall_ip_segue_como_hoje():  # sonicwall_ip=None: pacote de IP desconhecido continua em descartes["desconhecido", ip]

async def test_gravar_sonicwall_lote(db):  # rec.sonicwall preenchido; roda gravar_sonicwall(db, rec, 0.01) até 1 doc; cancela
    # doc == {"ip": "179.238.105.246", "tipo": "geoip", "n": 2, "quando": <datetime UTC>}; rec.sonicwall vazio depois

async def test_gravar_sonicwall_mongo_fora(db):  # inserir lança -> log de aviso, laço segue (não propaga)
```

Em `test_store_eventos.py`: `somar_ataques_sonicwall` soma dois docs do mesmo (ip, tipo) e ignora doc com `quando` anterior a `desde`; `listar_ataques_sonicwall_apos` respeita cursor e limite; `garantir_indices_sonicwall(db, 30)` cria `ttl_quando` com `expireAfterSeconds == 2592000`.

- [ ] **Step 2:** `pytest tests/test_syslog.py tests/test_store_eventos.py -v` → os novos FAIL.
- [ ] **Step 3:** Implementar. Em `datagram_received`, logo após `ip = addr[0]`: se `ip == self.sonicwall_ip`, chama `sonicwall.ataque`; `None` → `descartes["sonicwall", ""] += 1` e retorna; senão incrementa o contador (respeitando o teto) e retorna. `gravar_sonicwall`: dorme `intervalo_s`, troca `rec.sonicwall` por um `Counter()` novo, monta os docs com `quando = datetime.now(UTC)`, chama `store.inserir_ataques_sonicwall`; exceção → `log.warning(...type(e).__name__)` (lote perdido, como `gravar`). `main`: `garantir_indices_sonicwall(db, s.syslog_dias)`, passa `sonicwall_ip=s.sonicwall_ip` e adiciona `gravar_sonicwall(db, rec)` às tarefas.
- [ ] **Step 4:** `pytest -q` (backend inteiro) → PASS.
- [ ] **Step 5:** `git commit -m "feat(sonicwall): receptor conta ataques e grava em lote"`

### Task 3: Rotas públicas `/api/tv/sonicwall/*`

**Files:**
- Modify: `backend/nodebeat/tv.py`, `backend/nodebeat/api.py` (junto das rotas `tv`)
- Test: `backend/tests/test_tv.py` (criar se não houver testes puros de `tv`), `backend/tests/test_api_tv.py`

**Interfaces:**
- Consumes: funções de store da Task 2; `geoip.pais`.
- Produces:
  - `tv.ataques_sonicwall(docs: list[dict], pais_de=geoip.pais) -> list[dict]` — cada item com exatamente `CAMPOS_ATAQUE`: `ip`, `pais`/`pais_nome`/`lat`/`lon` do `pais_de`, `mk_nome="Sede"`, `via=doc["tipo"]`, `n`, `sucesso=False`, `quando=iso`; junta por (ip, via) somando `n` e pegando o maior `quando`; ordem do mais antigo para o mais novo.
  - `tv.tops_sonicwall(linhas: list[dict], pais_de=geoip.pais) -> dict` — mesmas chaves de `tops_publicos`: `total` (soma de n), `top_ips` (10, com `pais`/`pais_nome`), `top_paises` (5, `{"pais","pais_nome","n"}`), `por_via` (`{tipo: n}`, maior primeiro), `logins_externos=[]`, `por_mk=[{"nome": "Sede", "n": total}]` (vazio se total 0).
  - `GET /api/tv/sonicwall/ataques?desde=` — mesma lógica de cursor de `/api/tv/ataques` (vazio → refixa no último; inválido → 400; piso de 10 min); resposta `{"cursor", "ataques", "descartados": 0}`.
  - `GET /api/tv/sonicwall/tops` — cache em memória do processo `(monotonic, resposta)` válido por 60 s; recalcula com `somar_ataques_sonicwall(db, agora - 24h)`.

- [ ] **Step 1: Testes**

```python
def test_ataques_sonicwall_campos_e_juntar():
    docs = [{"ip": "77.91.71.30", "tipo": "botnet", "n": 2, "quando": t1}, {"ip": "77.91.71.30", "tipo": "botnet", "n": 3, "quando": t2}]
    [a] = tv.ataques_sonicwall(docs, pais_de=lambda ip: None)
    assert set(a) == set(tv.CAMPOS_ATAQUE) and a["n"] == 5 and a["mk_nome"] == "Sede" and a["via"] == "botnet" and a["sucesso"] is False

def test_tops_sonicwall_chaves_iguais_ao_da_tv():
    assert set(tv.tops_sonicwall([], pais_de=lambda ip: None)) == set(tv.tops_publicos(None))

async def test_tv_sonicwall_ataques_publico(anon, db):  # insere doc, pega cursor, insere outro, lê com desde: 1 ataque, chaves == CAMPOS_ATAQUE, sem "dst"/"porta"/"regra"
async def test_tv_sonicwall_cursor(anon, db):  # "" refixa; "xyz" -> 400
async def test_tv_sonicwall_tops(anon, db):  # doc de 25 h atrás fica fora; total == soma dos de dentro
```

- [ ] **Step 2:** `pytest tests/test_tv.py tests/test_api_tv.py -v` → novos FAIL.
- [ ] **Step 3:** Implementar as duas funções em `tv.py` e as duas rotas no router `tv` de `api.py`.
- [ ] **Step 4:** `pytest -q` → PASS.
- [ ] **Step 5:** `git commit -m "feat(sonicwall): rotas públicas da TV do SonicWall"`

### Task 4: Tela `#/tv/sonicwall`, nginx e deploy

**Files:**
- Modify: `frontend/lib/api/client.dart:1117-1120` — `ataquesTv({String? desde, String base = '/tv'})` e `topsTv({String base = '/tv'})` usam `'$base/ataques'` / `'$base/tops'`.
- Modify: `frontend/lib/widgets/mapa_ataques.dart` — novo parâmetro `final String fonteTv` (padrão `'/tv'`) repassado às duas chamadas de TV.
- Modify: `frontend/lib/screens/mapa_ataques_tv.dart` — parâmetros `titulo` (padrão `'Ataques às MKs'`) e `fonte` (padrão `'/tv'`).
- Modify: `frontend/lib/main.dart` — rota `['tv', 'sonicwall'] => MapaAtaquesTvScreen(api: api, titulo: 'Ataques à Sede · SonicWall', fonte: '/tv/sonicwall')` (o `ehTv` já cobre: primeiro segmento é `tv`).
- Modify: `frontend/lib/widgets/ataques_tv.dart` — `rotuloVia(String via)`: `geoip → 'GEO-IP'`, `botnet → 'BOTNET'`, resto `via.toUpperCase()`; usar nas duas ocorrências de `toUpperCase()`; `corVia` dá a `geoip`/`botnet` as cores `p.vias[0]`/`p.vias[1]` (`const viasSonicwall = ['geoip', 'botnet']`, procurado depois de `viasAtaque`).
- Modify: `deploy/nginx.conf` — `location ~ ^/tv/sonicwall/?$ { return 302 /#/tv/sonicwall; }` antes da regra `/tv`. O `limit_req` de 30 r/min por IP já cobre as duas TVs abertas juntas (~13 + ~13).
- Modify: `deploy/README.md` — seção SonicWall: `NODEBEAT_SONICWALL_IP=192.168.1.1`, recriar `syslog`, `conntrack -D -p udp --dport 514`, abrir `/tv/sonicwall`.
- Test: `frontend/test/mapa_ataques_tv_test.dart`

**Interfaces:**
- Consumes: formato das rotas da Task 3 (idêntico ao de `/api/tv/*`).

- [ ] **Step 1: Testes** (no padrão de `_semSessao`, respondendo também `/api/tv/sonicwall/ataques` e `/api/tv/sonicwall/tops`, este último com `por_via: {"geoip": 3}` e um ataque `via: "botnet"`):
  - `tvSonicwallUsaRotasProprias`: abre `#/tv/sonicwall` → as chamadas feitas são só `/api/tv/sonicwall/*`; aparece `'Ataques à Sede · SonicWall'`, `'GEO-IP'` e `'BOTNET'`.
  - `ehTv(Uri.parse('https://x/#/tv/sonicwall'))` é `true`.
  - O teste atual `tvAbreSemLogin` continua passando (só `/api/tv/ataques` e `/api/tv/tops`).
- [ ] **Step 2:** `cd frontend && flutter test test/mapa_ataques_tv_test.dart` → novos FAIL.
- [ ] **Step 3:** Implementar as mudanças listadas.
- [ ] **Step 4:** `flutter test` (inteiro) → PASS; `flutter analyze` sem avisos novos.
- [ ] **Step 5:** Conferir no navegador `#/tv/sonicwall` nos temas claro e escuro (paleta clara e escura).
- [ ] **Step 6:** `git commit -m "feat(sonicwall): tela pública /tv/sonicwall"`

### Depois do merge (manual, com o dono)

No servidor: `NODEBEAT_SONICWALL_IP=192.168.1.1` no `deploy/.env`, rebuild de `syslog`, `api` e `web`, `conntrack -D -p udp --dport 514` no host; conferir no log do `syslog` que `descartes` mostra `("sonicwall", "")` e, depois de ~10 s, documentos em `ataques_sonicwall`; medir CPU do container `syslog` (`docker stats`) a ~610 msg/s.
