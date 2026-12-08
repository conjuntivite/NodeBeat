# Classificação dos IPs atacantes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cada IP atacante (lista das MKs e IPs barrados pelo SonicWall) mostra comportamento e ação sugerida; o NodeBeat não bloqueia nada.

**Architecture:** Função pura `classificacao.classificar` no backend, alimentada por sinais por IP; a lista das MKs (`atacantes_frota.agrupar`) e a montagem nova dos IPs barrados do firewall devolvem `classificacao` em cada linha; a exportação CSV/PDF ganha a coluna; as telas só exibem.

**Tech Stack:** Python/FastAPI/Motor (pytest, mongomock_motor); Flutter web (flutter_test, MockClient).

**Spec:** `docs/superpowers/specs/2026-12-08-classificacao-atacantes-design.md`

## Global Constraints

- Ordem das regras (primeira que bater): 1 cliente validado, 2 botnet, 3 flood, 4 port scan, 5 estrangeiro recorrente, 6 mesma porta; nenhuma = `None`.
- Textos exatos (comportamento → ação):
  - `Cliente validado` → `Monitoramento de disponibilidade`
  - `Botnet` → `Bloqueio pelo SonicWall`
  - `Possível flood` → `Investigar possível flood`
  - `Possível port scan` → `Alerta de possível port scan`
  - `Estrangeiro recorrente` → `Alerta de segurança`
  - `Mesma porta` → `Verificar possível equipamento de cliente`
- Limites (constantes em `classificacao.py`): `RAJADA_N = 10`, `RAJADA_JANELA = timedelta(minutes=10)`, `PORTAS_SCAN = 10`, `DIAS_RECORRENTE = 2`, `MESMA_PORTA_MIN = 2`.
- Cliente validado = IP igual ao `ip_publico` de uma MK cadastrada. Dias contados no horário de Brasília (`rules.SP`).
- Nada de bloqueio, nada de card no quadro, nada gravado no banco.
- Trade UI: só tokens, dois temas, `Paginado` em lista longa, sem emoji.

## Review Focus

- IP de cliente que também aparece como botnet: tem que sair "Cliente validado", nunca "Bloqueio pelo SonicWall". Teste na Task 1.
- IP sem país (geoip desconhecido): não pode cair em "Estrangeiro recorrente" nem em "Mesma porta" (exigem BR / não-BR conhecido). Teste na Task 1.
- Lista das MKs com 7 dias (~150 mil eventos): o cálculo extra (dias, rajada) roda dentro do mesmo `asyncio.to_thread` e em uma passada. Coberto por estrutura; teste de rajada na Task 2.
- Firewall sem portas registradas (entradas_fw guarda só 7 dias): IP sem portas não pode virar port scan nem mesma porta. Teste na Task 3.
- Exportação com `horas` acima de 168 (até 720): continua funcionando, com a coluna nova. Teste na Task 3.

---

### Task 1: Regras de classificação

**Files:** Create `backend/nodebeat/classificacao.py`; Test `backend/tests/test_classificacao.py`

**Interfaces — Produces:** `classificar(*, cliente: bool, botnet: bool, rajada: bool, portas: set[str], pais: str | None, dias: set[date], tentativas: int) -> dict | None` devolvendo `{"comportamento": str, "acao": str}`; `rajada(tempos: list[datetime]) -> bool` (algum intervalo de `RAJADA_JANELA` com ≥ `RAJADA_N` tentativas; `tempos` em ordem); `dia_br(d: datetime) -> date`.

- [ ] **Step 1: Failing tests:** uma por regra com os textos exatos; `test_cliente_vence_botnet`; `test_botnet_vence_flood`; `test_pais_desconhecido_nao_e_estrangeiro_nem_mesma_porta`; `test_brasileiro_mesma_porta_com_uma_tentativa_fica_sem_classificacao`; `test_sem_sinal_e_none`; `rajada`: 10 tempos em 9 min → True, 10 em 11 min → False; `dia_br`: 02:30 UTC de 08/12 → 07/12.
- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_classificacao.py -q` → FAIL (import).
- [ ] **Step 3:** Implementar. Estrangeiro: `pais is not None and pais != "BR" and len(dias) >= DIAS_RECORRENTE`. Mesma porta: `pais == "BR" and len(portas) == 1 and tentativas >= MESMA_PORTA_MIN`. Port scan: `len(portas) >= PORTAS_SCAN`.
- [ ] **Step 4:** → PASS. **Step 5:** commit `feat(classificacao): regras de comportamento e ação sugerida`.

### Task 2: Lista de atacantes das MKs

**Files:** Modify `backend/nodebeat/atacantes_frota.py` (`agrupar`), `backend/nodebeat/api.py` (`_atacantes`); Test `backend/tests/test_atacantes_frota.py`, `backend/tests/test_api_seguranca.py` (ou onde a rota `/seguranca/atacantes` já é testada).

**Interfaces — Consumes:** Task 1. **Produces:** `agrupar(..., ips_clientes: frozenset[str] = frozenset(), ips_botnet: frozenset[str] = frozenset())`; cada linha ganha `"classificacao": dict | None`. Sinais: `portas` = vias do IP; `dias` = `dia_br` de cada falha; `rajada` = `rajada(tempos das falhas do IP, todas as MKs)`; `tentativas` = falhas.

- [ ] **Step 1: Failing tests:** IP de MK cadastrada → "Cliente validado"; IP em `ips_botnet` → "Botnet"; 10 falhas em 5 min → "Possível flood"; IP BR com 3 falhas só em `ssh` → "Mesma porta"; linha sem sinal → `classificacao is None`. Na rota: `ip_publico` de uma MK do banco vira cliente; IP com doc `tipo: botnet` em `ataques_sonicwall` no período vira botnet.
- [ ] **Step 2:** → FAIL. **Step 3:** Implementar; em `_atacantes`, `ips_clientes` = `{m["ip_publico"] for m in mks if m.get("ip_publico")}` e `ips_botnet` = `distinct("ip", {"tipo": "botnet", "quando": {"$gte": desde}})` em `ataques_sonicwall`, passados ao `to_thread`.
- [ ] **Step 4:** suíte backend → PASS. **Step 5:** commit `feat(classificacao): ação sugerida na lista de atacantes das MKs`.

### Task 3: IPs barrados do firewall (rota e exportação)

**Files:** Modify `backend/nodebeat/classificacao.py` (montagem), `backend/nodebeat/api.py` (rota nova e `exportar_bloqueados_fw`), `backend/nodebeat/store.py` (lotes); Test `backend/tests/test_api_firewalls.py`.

**Interfaces — Produces:**
- `store.lotes_sonicwall(db, desde) -> list[dict]` (`ip, tipo, n, quando`, ordem de `quando`).
- `classificacao.barrados(lotes, portas: dict[str, list[str]], ips_clientes: set[str], pais_de=geoip.pais) -> list[dict]` → `[{ip, pais, pais_nome, tipos: [..], n, primeiro, ultimo, portas: [..], classificacao}]`, mais tentativas primeiro. Rajada: cada lote conta `n` tentativas no seu `quando` (expandir em `n` tempos iguais para `rajada`).
- `GET /api/firewalls/{id}/barrados?horas=24|168` → essa lista (datas ISO); 422 fora disso; exige login.
- Exportação: mesma montagem; colunas atuais + "Ação sugerida" (texto da ação ou vazio).

- [ ] **Step 1: Failing tests:** rota devolve classificacao (botnet; port scan com 10 portas em `entradas_fw`; cliente pelo `ip_publico` de MK); IP sem portas não vira port scan nem mesma porta; 422 em `horas=48`; 401 sem login; CSV tem cabeçalho "Ação sugerida" e o texto "Bloqueio pelo SonicWall"; `horas=720` continua 200.
- [ ] **Step 2:** → FAIL. **Step 3:** Implementar. **Step 4:** suíte backend → PASS. **Step 5:** commit `feat(classificacao): IPs barrados do firewall com ação sugerida`.

### Task 4: Telas

**Files:** Modify `frontend/lib/api/client.dart` (`AtacanteFrota.classificacao`, classe `Barrado`, `ApiClient.barradosFw(String fwId, {int horas = 24})`), `frontend/lib/screens/atacantes_frota.dart` (`_linha`), `frontend/lib/screens/firewall.dart` (card no `DuasColunas`); Create `frontend/lib/widgets/ips_barrados.dart` (`IpsBarradosCard({api, fwId})`); Test `frontend/test/atacantes_frota_test.dart`, `frontend/test/ips_barrados_test.dart`.

**Interfaces — Produces:** `({String comportamento, String acao})? classificacao` nos dois modelos; `Widget seloClassificacao(BuildContext, ({String comportamento, String acao}) c)` em `ips_barrados.dart`, usado pelas duas telas (selo + ação em texto secundário). Cores: `positive` cliente validado; `info` mesma porta; `negative` o resto.

- [ ] **Step 1: Failing tests:** lista das MKs mostra 'Botnet' e 'Bloqueio pelo SonicWall' na linha do IP e nada quando `classificacao` é null; card "IPs barrados" lista IP, portas, selo e ação, troca 24 h/7 dias (pede `?horas=168`), pagina com mais de 15 IPs; dois temas sem overflow.
- [ ] **Step 2:** → FAIL. **Step 3:** Implementar (TradeCard recolhível, `AbasPilula(['24 h', '7 dias'])`, `Paginado`). **Step 4:** `flutter analyze` + `flutter test` → PASS. **Step 5:** commit `feat(classificacao): selo e ação sugerida nas telas`.

### Task 5: Deploy

- [ ] Pedir OK; `bash deploy/deploy.sh`; conferir containers e a rota `/barrados` com 401 sem login; `git push`.

### Task 6: Menu lateral (pedido do usuário em 08/12)

O menu tem 12 itens e está ficando lotado; o ícone de Atendimentos aparece invisível para o usuário.

Já verificado: o ícone `view_kanban_outlined` (0xf0690) existe no `material_ui` e está na fonte de ícones servida em produção; o servidor manda `Cache-Control: no-cache`, e o service worker do Flutter é o que se autodesinstala. A causa do "invisível" ainda não foi reproduzida.

- [ ] Ver o menu na tela do usuário (print dele) e achar a causa do ícone invisível; corrigir com teste.
- [ ] Propor ao usuário um agrupamento do menu (decisão dele antes de mexer) e implementar o escolhido, com teste de navegação.
