# Lote 5b — Túneis (IPsec e WireGuard) — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** mostrar os túneis IPsec e WireGuard de cada MK e do SonicWall, e avisar túnel caído há 2 min.

**Architecture:** a sondagem de cada ciclo (`routeros.fetch`) passa a ler os peers; o `AlertEngine` trata cada peer
WireGuard como paralela `tunel_caido:<nome>`, igual a `interface_caida`. No SonicWall, o "túnel sumiu da tabela"
ganha pendente de 2 min no Redis e supressão quando a MK do peer já está fora do ar.

**Tech Stack:** Python 3.14 (FastAPI, motor, redis, librouteros), Flutter (material_ui, Trade UI).

**Spec:** `docs/superpowers/specs/2026-12-05-lote5b-tuneis-design.md`

## Global Constraints

- Aviso de túnel caído depois de **2 min** (`confirm_s` do motor = 120; SonicWall: ausente ≥ 120 s).
- WireGuard **de pé** se último contato ≤ **180 s**; **caído** se > 180 s; **nunca conectou** sem `last-handshake` (não avisa).
- Peer WireGuard com `disabled` = true não entra.
- IPsec da MK: só exibição; o aviso continua sendo o `vpn_caiu` atual.
- Leitura de túneis nunca derruba a sondagem (trap/menu ausente/sem permissão = lista vazia daquele tipo; v6 não tem WireGuard).
- Tela: só tokens Trade UI, temas claro e escuro, números tabulares, sem emoji, lista com `Paginado`.
- Nunca logar `str(e)` de exceção da MK (pode conter senha).
- SonicWall `sonicSAStatEntry` (`1.3.6.1.4.1.8741.1.3.2.1.1.1.<col>`), conferido no TZ370 em 05/12: 2 = peer, 7 = criado
  (`MM/DD/YYYY HH:MM:SS`), 9 = bytes cifrados (enviados), 11 = bytes decifrados (recebidos), 14 = nome da política.

## Review Focus

1. Dois peers WireGuard com o mesmo nome (ou sem nome/comment) na mesma MK → chaves distintas, sem um sobrescrever o outro (Task 1: `test_nomes_repetidos_ganham_sufixo`).
2. `last-handshake` em formatos longos (`1w2d3h4m5s`, `2d`, `500ms`) → segundos corretos; texto estranho → None, nunca exceção (Task 1: `test_segundos_ros`).
3. Peer que deixa de existir enquanto pendente/alertando → some sem evento falso (Task 2: `test_tunel_removido_some_sem_evento`).
4. SonicWall: túnel que some e volta antes de 2 min → nenhum aviso; worker reiniciado não perde o pendente (está no Redis) (Task 5: `test_pendente_volta_antes_sem_aviso`).
5. SonicWall: peer de MK em `vpn_caiu` → sem aviso e sai do pendente; MK no ar → avisa (Task 5: `test_peer_de_mk_fora_nao_avisa`).

---

### Task 1: ler túneis na sondagem da MK

**Files:**
- Modify: `backend/nodebeat/routeros.py` (Snapshot, `fetch`, funções novas)
- Test: `backend/tests/test_routeros.py`

**Interfaces:**
- Produces:
  - `segundos_ros(texto: str | None) -> int | None` — duração RouterOS (`w d h m s ms`) em segundos inteiros (ms arredonda para baixo).
  - `ler_tuneis(api) -> list[dict]` — cada item: `{"tipo": "wireguard"|"ipsec", "nome": str, "situacao": "de_pe"|"caido"|"nunca", "contato_s": int|None, "rx": int|None, "tx": int|None}`. WireGuard: `contato_s` = segundos desde o handshake; IPsec: `contato_s` = uptime em segundos, `situacao` = `de_pe` se `state == "established"`, senão `caido`.
  - `Snapshot.tuneis: list[dict] = field(default_factory=list)`; `fetch` preenche com `ler_tuneis(api)`.
- Nome WireGuard: `name` → `comment` → `f"{interface} {endpoint-address}"`; repetido na mesma leitura ganha ` (2)`, ` (3)`. IPsec: `remote-address`.
- WireGuard: `/interface/wireguard/peers/print` (`last-handshake`, `rx`, `tx`, `disabled`). IPsec: `/ip/ipsec/active-peers/print` (`remote-address`, `state`, `uptime`, `rx-bytes`, `tx-bytes`). Cada menu num try/except próprio (`Exception` → lista vazia).

- [ ] **Step 1: testes que falham** — com uma `api` falsa (função `cmd -> list[dict]`, levanta `TrapError` para menu ausente):
  - `test_segundos_ros`: `"31s"→31`, `"1h2m"→3720`, `"1w2d3h4m5s"→788645`, `"2d"→172800`, `"500ms"→0`, `None→None`, `"xyz"→None`.
  - `test_wireguard_situacoes`: handshake `"2m59s"`→`de_pe`, `"3m1s"`→`caido`, sem campo→`nunca` com `contato_s None`; `disabled=True` fora; `rx`/`tx` vêm como int.
  - `test_ipsec_ativos`: `established` com `uptime "1h"` → `de_pe`, `contato_s 3600`, `rx`=`rx-bytes`.
  - `test_sem_wireguard_v6`: menu do WireGuard levanta trap → só os IPsec, sem exceção.
  - `test_nomes_repetidos_ganham_sufixo`: dois peers `comment "matriz"` → `"matriz"`, `"matriz (2)"`; sem name/comment → `"wg1 1.2.3.4"`.
  - `test_fetch_inclui_tuneis`: o `fetch` existente (como nos testes atuais dele) devolve `snap.tuneis` preenchido.
- [ ] **Step 2:** `cd backend && .venv/Scripts/python -m pytest tests/test_routeros.py -q` → FAIL (nomes não existem).
- [ ] **Step 3:** implementar como em Interfaces.
- [ ] **Step 4:** mesmo comando → PASS.
- [ ] **Step 5:** commit `feat(tuneis): sondagem da MK lê peers WireGuard e IPsec ativos`.

### Task 2: aviso de túnel WireGuard caído no motor

**Files:**
- Modify: `backend/nodebeat/rules.py` (Observation, `observe_mk`), `backend/nodebeat/classify.py`
- Test: `backend/tests/test_rules.py`, `backend/tests/test_classify.py`

**Interfaces:**
- Consumes: `Snapshot.tuneis` (Task 1).
- Produces:
  - `Observation.tuneis: dict[str, bool] = field(default_factory=dict)` — só WireGuard com `situacao != "nunca"`: nome → `situacao == "de_pe"`.
  - `classify` preenche `tuneis` a partir de `snapshot.tuneis` quando há snapshot.
  - Motor: chave `"<mk_id>|tunel_caido:<nome>"`, tipo `"tunel_caido"`, detalhe `f"Túnel WireGuard {nome} sem contato"`. Mesmo tratamento das interfaces: paralela fora de `obs.tuneis` é descartada sem evento.

- [ ] **Step 1: testes que falham:**
  - `test_classify_tuneis`: snapshot com 3 WG (de_pe, caido, nunca) e 1 IPsec → `obs.tuneis == {"a": True, "b": False}`.
  - `test_tunel_caido_confirma_em_2min`: `b` caído em t0, t60 → nada; t120 → `queda` tipo `tunel_caido`, detalhe `"Túnel WireGuard b sem contato"`.
  - `test_tunel_volta`: depois da queda, de pé até passar `recover_s` → `retorno`.
  - `test_tunel_removido_some_sem_evento`: alertando, peer some de `obs.tuneis` → nenhum evento e chave sai do motor.
  - `test_queda_da_mk_encerra_tunel`: túnel alertando e MK passa a `vpn_caiu` confirmada → `encerrado` tipo `tunel_caido`.
- [ ] **Step 2:** `pytest tests/test_rules.py tests/test_classify.py -q` → FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** → PASS; rodar também `tests/test_worker.py` (não pode quebrar).
- [ ] **Step 5:** commit `feat(tuneis): aviso de túnel WireGuard caído em 2 min`.

### Task 3: estado da MK guarda os túneis

**Files:**
- Modify: `backend/nodebeat/worker.py` (`_check` → `history.save_state`)
- Test: `backend/tests/test_worker.py`

**Interfaces:**
- Consumes: `Snapshot.tuneis`.
- Produces: estado salvo ganha `"tuneis": snap.tuneis if ok else []`; chega à tela por `GET /api/mks/{id}` em `estado.tuneis` (já devolve o estado inteiro).

- [ ] **Step 1:** `test_estado_guarda_tuneis`: no padrão dos testes de `run_cycle` existentes, `fetch` falso com `tuneis=[{...}]` → `history.load_states(r)[id]["tuneis"]` igual; MK fora do ar → `[]`.
- [ ] **Step 2:** FAIL. **Step 3:** implementar. **Step 4:** PASS.
- [ ] **Step 5:** commit `feat(tuneis): estado da MK guarda os túneis lidos`.

### Task 4: card "Túneis" na tela da MK

**Files:**
- Create: `frontend/lib/widgets/tuneis_mk.dart`
- Modify: `frontend/lib/api/client.dart` (`MkEstado`), `frontend/lib/screens/mk_detail.dart` (card na coluna, `_tipos`)
- Test: `frontend/test/tuneis_mk_test.dart`

**Interfaces:**
- Consumes: `estado.tuneis` (Task 3).
- Produces:
  - `MkEstado.tuneis: List<({String tipo, String nome, String situacao, int? contatoS, int? rx, int? tx})>`.
  - `class TuneisMkCard extends StatelessWidget { const TuneisMkCard({super.key, required this.tuneis}); }` — `TradeCard(titulo: 'Túneis')`, `SizedBox.shrink()` com lista vazia.
- Linha: 1ª linha `IPsec|WireGuard · nome` (fgPrimary) + situação no fim (`De pé` positive / `Caído` negative / `Nunca conectou` fgSecondary); 2ª linha bodySm fgSecondary tabular: WireGuard `Último contato há <tempo>`, IPsec `De pé há <tempo>`, depois ` · ↓ <rx> · ↑ <tx>` (rx/tx em KB/MB/GB, 1 casa, vírgula). Sem dado → omitir a parte. `<tempo>` usa `formatDuration` existente.
- Resumo: `Selo('N de pé', t.positive)` e, se houver, `Selo('N caído(s)', t.negative)`. Lista em `Paginado`.
- Colocar o card logo após `IpsecCard`/antes de `PortasMkCard` em `mk_detail.dart`; `_tipos['tunel_caido'] = 'Túnel caído'`.

- [ ] **Step 1:** testes (claro e escuro) em `tuneis_mk_test.dart`:
  - `mostra cada túnel com situação e detalhe`: 3 túneis → textos `'WireGuard · matriz'`, `'De pé'`, `'Caído'`, `'Nunca conectou'`; `find.textContaining('↓ 1,5 MB')`.
  - `resumo conta de pé e caídos`: `'2 de pé'`, `'1 caído'`.
  - `sem túneis não mostra o card`: `find.text('Túneis')` → nothing.
- [ ] **Step 2:** `flutter test test/tuneis_mk_test.dart` → FAIL. **Step 3:** implementar. **Step 4:** PASS + `flutter analyze lib` sem issues + `flutter test test/mk_detail_test.dart`.
- [ ] **Step 5:** commit `feat(tuneis): card Túneis na tela da MK`.

### Task 5: SonicWall — pendente de 2 min, supressão e bytes

**Files:**
- Modify: `backend/nodebeat/fw_snmp.py`, `backend/nodebeat/alertas_fw.py`, `backend/nodebeat/worker.py` (`_snmp_de_um_fw`, chamada de `avaliar` com `peers_vpn`)
- Test: `backend/tests/test_fw_snmp.py`, `backend/tests/test_alertas_fw.py`, `backend/tests/test_worker.py` (ou o arquivo onde estão os testes de `run_fw_snmp`)

**Interfaces:**
- Produces:
  - `fw_snmp.ler` → cada túnel `{"peer", "nome", "rx": int|None (col 11), "tx": int|None (col 9), "desde": str|None (col 7 convertida para ISO, hora local de SP)}`.
  - `alertas_fw.tuneis_pendentes(antes: list[str] | None, sumidos: dict[str, str], agora_peers: list[str], agora: datetime, fora: set[str]) -> tuple[dict[str, str], list[str]]` — devolve `(novos_sumidos, caidos)`. `sumidos` = peer → ISO de quando sumiu. Peer em `antes` ou `sumidos` e fora de `agora_peers` fica pendente (mantém a hora mais antiga); de volta → sai; em `fora` → sai sem aviso; ausente ≥ 120 s → vai para `caidos` e sai do pendente (avisa uma vez). `antes is None` (primeira leitura) → só `sumidos` conta.
  - `avaliar_saude(..., tuneis_caidos: list[str] = ())` substitui `tuneis_antes`/`tuneis_agora`; texto do alerta igual ao atual.
  - Worker: pendente em `fw:tuneis_sumidos:{fw_id}` (JSON); `fora` = `ip_publico` das MKs com status em `{"offline","vpn_caiu"}` (`history.load_states` + `store.list_mks`).
  - `avaliar`: com `peers_vpn` não vazio, `vpn_tunel` down do syslog **não** avisa mais; sem tabela, como hoje.

- [ ] **Step 1: testes que falham:**
  - `test_fw_snmp`: walk falso com as colunas 2, 7, 9, 11, 14 → `tuneis[0] == {"peer": "170.231.243.51", "nome": "VPN-MONTECIANO", "rx": 1517693, "tx": 608486, "desde": "2026-12-05T21:21:09-03:00"}`; coluna ausente → None.
  - `test_pendente_volta_antes_sem_aviso`: some em t0, volta em t60 → `caidos == []` e pendente vazio.
  - `test_pendente_avisa_em_2min_uma_vez`: some em t0; t60 → nada; t120 → `caidos == ["p"]`; t180 → nada.
  - `test_peer_de_mk_fora_nao_avisa`: `fora={"p"}` em t120 → `caidos == []`, pendente sem `p`.
  - `test_syslog_nao_avisa_com_tabela`: `avaliar` com `peers_vpn={"p"}` e evento `vpn_tunel` down de `p` → sem `tunel_caiu`; com `peers_vpn=None` → avisa (comportamento atual).
  - worker: `test_fw_tunel_sumido_avisa_depois_de_2min`: duas rodadas de `run_fw_snmp` (t0 com peer, t0+60 sem, t0+180 sem) → um alerta `tunel_caiu` só na última.
- [ ] **Step 2:** FAIL. **Step 3:** implementar. **Step 4:** PASS; `pytest tests -q` inteiro verde.
- [ ] **Step 5:** commit `feat(tuneis): SonicWall avisa túnel sumido só após 2 min e sem duplicar a MK; bytes por túnel`.

### Task 6: tráfego na lista de túneis do firewall

**Files:**
- Modify: `frontend/lib/api/client.dart` (`tuneis` do firewall), `frontend/lib/screens/firewall.dart:381` (lista)
- Test: `frontend/test/firewall_test.dart`

**Interfaces:**
- Consumes: túnel do firewall com `rx`, `tx`, `desde` (Task 5; a API devolve `fw:tuneis` como está).
- Produces: record `({String peer, String? nome, int? rx, int? tx, String? desde})`; linha ganha 2ª linha bodySm fgSecondary tabular `De pé há <tempo> · ↓ <rx> · ↑ <tx>` com o mesmo formatador de bytes da Task 4 (mover para `widgets/common.dart` como `bytesCurto(int) -> String` e usar nos dois). Lista em `Paginado` se ainda não estiver.

- [ ] **Step 1:** teste `túneis mostram tráfego`: túnel com `rx 1517693, tx 608486` → `find.textContaining('↓ 1,4 MB · ↑ 594,2 KB')`, claro e escuro.
- [ ] **Step 2:** FAIL. **Step 3:** implementar. **Step 4:** PASS + `flutter analyze lib` + `flutter test` inteiro.
- [ ] **Step 5:** commit `feat(tuneis): tráfego por túnel na tela do firewall`.

### Fechamento

- [ ] Revisor do branch inteiro (superpowers:requesting-code-review), corrigir o que for real.
- [ ] Atualizar `docs/2026-12-03-lista-melhorias-original.md` (pedido 9) e a memória do projeto.
- [ ] Deploy só com OK do dono (`bash deploy/deploy.sh`, com VPN se fora da sede).
