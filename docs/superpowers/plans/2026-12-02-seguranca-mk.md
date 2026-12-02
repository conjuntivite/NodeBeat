# Segurança das MKs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O NodeBeat vigia a segurança de cada MK (só leitura, de hora em hora), alerta o que aparece de novo e deixa o admin limpar invasões, bloquear IPs (inclusive pelo mapa) e aplicar correções básicas com poucos cliques, sem nunca fechar o Winbox.

**Architecture:**
- Módulo novo `backend/nodebeat/seguranca.py`: leitura da MK, diagnóstico puro, comandos de correção, bloqueio e rede de segurança, no mesmo estilo de `alteracoes.py` (funções que recebem o `api` do librouteros).
- Worker: tarefa periódica de vigilância.
- API: rotas de leitura (qualquer usuário logado) e de escrita (só admin).
- Frontend:
  - tela nova `Segurança`;
  - aba nova `Ataques`;
  - bloqueio a partir do mapa;
  - resumo no detalhe da MK.

**Tech Stack:**
- Backend: FastAPI, librouteros, Mongo (motor), Redis e pytest (`backend/.venv`).
- Frontend: Flutter web (`C:/src/flutter/bin/flutter`).

**Spec:** `docs/superpowers/specs/2026-12-02-seguranca-mk-design.md` (revisão 2)

## Global Constraints

- **Nada é automático:** o worker só lê e alerta. Toda escrita na MK nasce de um POST/DELETE de um **admin** (`Depends(auth.admin_user)`, 403 para os demais).
- **Winbox:** nenhuma regra criada bloqueia a porta do Winbox, seja qual for a origem.
- **Nunca remover:** `admin`, `monitor`, `nodebeat-rw` nem item marcado "É nosso".
- **Bloqueio:**
  - só na MK atacada;
  - na lista `nodebeat-bloqueio`, com a regra `chain=input src-address-list=nodebeat-bloqueio action=drop comment=nodebeat-bloqueio` no topo do input.
- **O que o NodeBeat cria:**
  - comentário `nodebeat-sec:<chave>`;
  - agendamento de desfazer `nodebeat-sec-revert-<chave>`, com `interval=5m`.
- **IPs protegidos** (o servidor recusa bloquear):
  - IP não público;
  - `settings.ips_publicos_sede` e `settings.ip_origem`;
  - lista `nodebeat-sede` e `address` do usuário `monitor` na MK;
  - `ip_publico` da MK.
- **Escrita:** só com `nodebeat-rw`. O grupo passa a ter `policy=read,write,api,policy`. O `monitor` não muda.
- **Vigilância:** `NODEBEAT_SEGURANCA_S`, com padrão 3600. Estado no Redis em `seg:<mk_id>`.
- **Repositório público:** IPs de documentação (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24) e nomes fictícios nos testes e nos commits. Os nomes do invasor (`svc`, `sched_log`, `i49-builtin-test`…) podem aparecer.
- **RouterOS:** v6 ≥ 6.47 e v7. Só parâmetros comuns às duas.
- **Dependências:** nenhuma nova.
- **Ações externas:** deploy e escrita em MK real só com o usuário presente.
- **TV:** `/tv` e `/api/tv/*` sem mudança; `tv.CAMPOS_ATAQUE` não muda.
- **Visual:** Trade UI (tokens do tema, temas claro e escuro, ícones de traço 1,5 px, sem emoji, números com `dataStyle`).

## Review Focus

1. **O `sched_log` recria o usuário a cada 1 s:** o "Limpar invasão" remove o agendamento antes do usuário e, na releitura, reporta "a invasão voltou" se o usuário reaparecer. → `test_limpar_ordem_e_releitura_detecta_volta` (Task 4).
2. **MK com grupo `nodebeat-rw` sem `policy`** (script antigo): o diagnóstico marca `rw_policy=false`, e as correções de usuário e chave devolvem 409 com "Rode de novo o script 'permitir alterações' nesta MK". → `test_correcao_usuario_sem_policy_409` (Task 6).
3. **Primeira leitura do worker numa MK já invadida:** alerta tudo uma vez. A segunda leitura igual não realerta, e item removido e reaparecido realerta. → `test_vigilancia_alerta_so_o_novo` (Task 5).
4. **Login aceito pelo Winbox:** bloquear sem `confirmar_winbox` → 409 com o aviso. → `test_bloquear_ip_que_entrou_pelo_winbox_pede_confirmacao` (Task 6).
5. **MK inacessível na vigilância:** não apaga o diagnóstico anterior. Guarda `erro` e `verificado_em` antigo, e não alerta nada. → `test_vigilancia_mk_inacessivel_mantem_anterior` (Task 5).

---

### Task 1: Verificar na MK real (com o usuário; bloqueia as Tasks 4 e 6)

Spike descartável, rodado no container `api` (`docker compose exec -T api python -`), numa MK escolhida pelo usuário, **depois** de o usuário rodar nela o script "permitir alterações" com `policy` (Task 7 entrega o script; para o spike, o usuário roda à mão `/user group set nodebeat-rw policy=read,write,api,policy`).

- [ ] **Step 1:** pelo `nodebeat-rw`, criar a regra `chain=input action=accept protocol=tcp dst-port=65000 comment=nodebeat-sec:spike` e o agendamento:
  - `name=nodebeat-sec-revert-spike interval=5m`;
  - `on-event='/ip firewall filter remove [find comment="nodebeat-sec:spike"]; /system scheduler remove [find name="nodebeat-sec-revert-spike"]'`.
- [ ] **Step 2:** ler na hora. A regra precisa continuar lá. Se sumiu, repetir com `start-time` = relógio da MK + 5 min.
- [ ] **Step 3:** depois de 6 min, a regra e o agendamento precisam ter sumido.
- [ ] **Step 4:** pelo `nodebeat-rw`, com aprovação do usuário para cada item:
  - criar e remover um usuário de teste `nodebeat-teste`;
  - importar e remover uma chave de teste, ou remover uma chave do invasor que o usuário apontar;
  - remover um arquivo de teste criado por `/file print file=nodebeat-teste`.
  - Se o `/file remove` falhar por permissão, testar o grupo com `ftp`.
- [ ] **Step 5:** anotar no fim deste plano: versão da MK, se precisou de `start-time`, a política final do grupo e cada resultado. **Se algo falhar, parar e voltar ao usuário.**

### Task 2: Leitura e diagnóstico puro

**Files:**
- Create: `backend/nodebeat/seguranca.py`
- Test: `backend/tests/test_seguranca.py` (com o `FakeApi` no estilo de `tests/test_alteracoes.py`)

**Interfaces:**
- Produces:
  - `ler(api) -> dict`: a **Leitura**, com as chaves `users`, `groups`, `ssh_keys`, `scheduler`, `scripts`, `files`, `services`, `filter`, `address_lists`, `dns`, `dns_static`, `snmp`, `routes`, `addresses`, `interfaces`, `ipsec_peers`, `resource`, `log_chaves`.
    - `log_chaves` traz as linhas de `/log/print` cuja mensagem contém `key imported` ou `publickey accepted`.
    - Um comando que falhar vira `[]`.
  - `diagnosticar(leitura: dict, conhecidos: list[dict], tentativas_menos2: int, ip_publico: str | None) -> dict` → `{"estado": "invadida"|"exposta"|"ok", "achados": [Achado], "pendencias": [str], "rw_policy": bool}`.
  - `Achado = {"chave": str, "tipo": str, "gravidade": "invasao"|"exposicao", "titulo": str, "detalhe": str, "alvo": str, "corrigivel": bool, "nota": str | None}`.
    - `chave` é `f"{tipo}:{alvo}"` para os itens que têm objeto (usuário, chave, agendamento, script, arquivo, dns_estatico) e só `tipo` para os outros.
  - `conhecidos` é uma lista de `{"tipo", "alvo"}` ("É nosso"). O `alvo` da chave SSH é `f"{user}|{key-owner}|{bits}"`.
  - `wan_unica(leitura) -> str | None`: `None` se houver mais de uma rota `0.0.0.0/0` ativa.
  - `porta_winbox(leitura) -> int`.
  - `SUSPEITO = re.compile(r"user add|ssh-keys|export|fetch|/file", re.I)`.
- Tipos e gravidades: exatamente a tabela da seção 3 do spec.
- Pendências de MK invadida, exatamente estas três:
  - "Trocar a senha do admin pelo Winbox"
  - "Trocar a chave do IPsec com a sede (a configuração pode ter sido exportada)"
  - "Atualizar o RouterOS (ou reinstalar, se a invasão for antiga)"

- [ ] **Step 1: Write the failing tests** (fixtures com nomes do invasor e IPs de documentação):
  - `test_usuario_desconhecido_full_e_invasao`: o `svc` no grupo `full` → `usuario:svc` com gravidade `invasao`. O `admin`, o `monitor` e o `nodebeat-rw` nunca aparecem.
  - `test_usuario_marcado_nosso_some`: `conhecidos=[{"tipo": "usuario", "alvo": "SystemISP"}]` → sem achado.
  - `test_agendamento_sched_log_e_invasao`: `on-event` com `user add name=usr_x ... ;export file=bckp_x` → `agendamento:sched_log`, `invasao`. Um agendamento inofensivo (`/system reboot`) → `exposicao`, com título iniciado por "Revisar".
  - `test_script_logrotate_e_invasao`
  - `test_arquivo_bckp_invasao_e_rsc_exposicao`
  - `test_chave_ssh_e_invasao_com_alvo`: o `alvo` é `"admin|i49-builtin-test|2048"`.
  - `test_ssh_aberto_com_menos2_e_invasao`: `tentativas_menos2=3` → `ssh` com `invasao`; com `0` → `exposicao`.
  - `test_estado_e_pendencias`: qualquer invasão → `estado="invadida"` com as 3 pendências; só exposição → `"exposta"` e `[]`; nada → `"ok"`.
  - `test_duas_wans_drop_final_nao_corrigivel`: duas rotas default ativas → `drop_final`, `dns_aberto` e `snmp` com `corrigivel=False` e `nota="faça manualmente (duas WANs)"`.
  - `test_rw_policy`: grupo `nodebeat-rw` com `policy=read,write,api` → `False`; com `,policy` → `True`.
  - `test_ler_tolera_comando_sem_permissao`: `TrapError` em `/log/print` → `log_chaves == []`.
- [ ] **Step 2:** rodar `.venv/Scripts/python -m pytest -q tests/test_seguranca.py`. Esperado: FAIL.
- [ ] **Step 3:** implementar. "Drop geral" é `action=drop`, ativa, sem `src-address`, sem `src-address-list` e sem `dst-port`. Os demais detalhes de detecção estão na tabela do spec.
- [ ] **Step 4:** rodar os testes. Esperado: PASS.
- [ ] **Step 5:** commit `feat(seguranca): leitura e diagnóstico das MKs`.

### Task 3: Bloqueio

**Files:**
- Modify: `backend/nodebeat/seguranca.py`
- Test: `backend/tests/test_seguranca.py`

**Interfaces:**
- Produces:
  - `LISTA = "nodebeat-bloqueio"`;
  - `bloqueados(leitura) -> set[str]`;
  - `protegidos(leitura, settings, ip_publico: str | None) -> set[str]`;
  - `motivo_recusa(ip: str, protegidos: set[str]) -> str | None`, que devolve "IP inválido", "IP privado" ou "IP protegido (sede/NodeBeat/MK)";
  - `bloquear(api, ips: list[str], comentario: str) -> list[str]`, que devolve os adicionados;
  - `desbloquear(api, ip: str) -> bool`.

- [ ] **Step 1: Write the failing tests:**
  - `test_bloquear_cria_lista_e_regra_no_topo`: o `add` na address-list e o `/ip/firewall/filter/add` com `place-before=<.id da 1ª regra input>`.
  - `test_bloquear_idempotente`
  - `test_bloquear_sem_regras_input`: sem `place-before`.
  - `test_desbloquear_so_na_lista_nodebeat`
  - `test_protegidos_e_motivo`
- [ ] **Step 2:** rodar os testes. Esperado: FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar os testes. Esperado: PASS.
- [ ] **Step 5:** commit `feat(seguranca): bloqueio por address-list`.

### Task 4: Correções, "Limpar invasão" e rede de segurança

Depende da Task 1: usar `start-time` se ela mandar.

**Files:**
- Modify: `backend/nodebeat/seguranca.py`
- Test: `backend/tests/test_seguranca.py`

**Interfaces:**
- Consumes: `Achado`, `ler`, `diagnosticar` e `wan_unica` (Task 2); `bloquear` (Task 3).
- Produces:
  - `REDE = {"dns_aberto", "snmp", "drop_final", "winbox_porta"}`;
  - `comandos(achado: dict, leitura: dict) -> list[tuple[str, dict]]`, a fonte única do que é escrito;
  - `como_texto(pares) -> list[str]`, por exemplo `/user remove [find name="svc"]` ou `/ip firewall filter add chain=input action=drop in-interface=pppoe-out1 comment=nodebeat-sec:drop_final`;
  - `aplicar(api, achado, leitura) -> dict`: devolve `{"anterior": dict}` para o desfazer, por exemplo o `on-event` e o `interval` do agendamento removido ou os serviços que estavam ligados;
  - `desfazer(api, achado_chave: str, anterior: dict) -> None`: levanta `ValueError` para tipos sem desfazer (`usuario`, `chave_ssh`, `arquivo_export`);
  - `armar_revert(api, chave: str) -> None` e `desarmar_revert(api, chave: str) -> None`;
  - `ORDEM_LIMPEZA = ("agendamento", "script", "ssh", "usuario", "chave_ssh", "arquivo_export", "dns_estatico")`;
  - `limpar(api, achados: list[dict], leitura: dict, conhecidos: list[dict], tentativas_menos2: int, ip_publico, espera=time.sleep) -> dict`:
    - aplica os achados de invasão corrigíveis na `ORDEM_LIMPEZA`;
    - chama `espera(5)`;
    - relê com `ler(api)` e `diagnosticar`;
    - devolve `{"feitos": [chave], "voltaram": [chave], "falhas": [{"chave", "detalhe"}]}`.
  - O bloqueio de IPs do passo 5 do spec é feito pela rota (Task 6), não aqui.
- Regras do `drop_final`: a lista de 9 itens da seção 4 do spec, nesta ordem, todas com `comment=nodebeat-sec:drop_final`.

- [ ] **Step 1: Write the failing tests:**
  - `test_drop_final_ordem_e_winbox_sempre_aberto`
  - `test_drop_final_comandos_v6_compativeis`: nenhum `kw` contém `untracked`.
  - `test_aplicar_rede_arma_antes`: em `REDE`, o `scheduler/add` vem antes da primeira regra, e o `aplicar` não desarma.
  - `test_limpar_ordem_e_releitura_detecta_volta`: com `sched_log` mais o usuário `usr_x`, o `remove` do agendamento vem antes do `/user/remove`. O `FakeApi` devolve `usr_x` de novo na releitura, e o resultado tem `"usuario:usr_x"` em `voltaram`.
  - `test_limpar_pula_conhecidos_e_nunca_remove_protegidos`: `admin`, `monitor`, `nodebeat-rw` e os conhecidos nunca recebem `remove`.
  - `test_agendamento_removido_desfaz_recria`
  - `test_servicos_guarda_anterior_e_desfaz`
  - `test_desfazer_usuario_recusa`
- [ ] **Step 2:** rodar os testes. Esperado: FAIL.
- [ ] **Step 3:** implementar. O `on-event` do revert é ASCII e:
  - remove `[find comment="nodebeat-sec:<chave>"]` em `/ip firewall filter`;
  - no `winbox_porta`, volta a `port` anterior;
  - remove o próprio agendamento.
- [ ] **Step 4:** rodar os testes. Esperado: PASS.
- [ ] **Step 5:** commit `feat(seguranca): correções, limpeza de invasão e rede de segurança`.

### Task 5: Vigilância pelo worker

**Files:**
- Modify: `backend/nodebeat/config.py` (`seguranca_s: int = 3600`, lido de `NODEBEAT_SEGURANCA_S` como os outros intervalos)
- Modify: `backend/nodebeat/rules.py` (`Event.evento` aceita `"seguranca"`)
- Modify: `backend/nodebeat/worker.py`:
  - `run_seguranca(db, r, settings, now, *, ler=None) -> None`;
  - agendada no `main()` como `run_switches`, com `ultimo_seg` e `seg_task`;
  - `_emit` passa a mandar webhook também para `ev.evento == "seguranca"`.
- Modify: `backend/nodebeat/store.py`:
  - `get_conhecidos(db, mk_id) -> list[dict]`;
  - `contar_menos2(db, mk_id, desde) -> int`, que conta os eventos `login_falha` com `campos.usuario == "-2"` nos últimos 30 dias.
- Test: `backend/tests/test_worker_seguranca.py`

**Interfaces:**
- Consumes: `ler`, `diagnosticar` (Task 2).
- Produces:
  - Redis `seg:<mk_id>` = JSON `{"verificado_em": iso, "erro": str | None, **diagnostico}`;
  - `ler_seguranca(r, mk_id) -> dict | None` em `history.py`, ou junto dos outros leitores de estado;
  - `verificar_mk(db, r, settings, mk, now, ler) -> dict`, usada pelo worker e pela rota "Verificar agora".
- Alerta: um `Event("seguranca", achado["tipo"], MkRef(id, nome), f"{nome}: {achado['titulo']}", now, None, None)` por achado de **invasão** cuja `chave` não estava no `seg:<mk_id>` anterior.

- [ ] **Step 1: Write the failing tests:**
  - `test_vigilancia_alerta_so_o_novo`: a 1ª leitura com `svc` → 1 evento e 1 item no webhook; a 2ª igual → 0; a 3ª sem `svc` → 0; a 4ª com `svc` → 1.
  - `test_vigilancia_mk_inacessivel_mantem_anterior`: `ler` levanta `SemConexao` → o `seg:<id>` mantém os achados anteriores, com `erro` preenchido, e não gera evento.
  - `test_vigilancia_usa_monitor`: a sessão usa `mk["usuario"]`, e não `nodebeat-rw`.
- [ ] **Step 2:** rodar `.venv/Scripts/python -m pytest -q tests/test_worker_seguranca.py`. Esperado: FAIL.
- [ ] **Step 3:** implementar.
  - A leitura usa `routeros.sessao` com o `monitor` via `_na_mk`; mover `_na_mk` de `api.py` para `routeros.py` se o worker precisar, mantendo o comportamento e ajustando os imports dos chamadores.
  - As MKs são lidas em paralelo com `asyncio.Semaphore(4)`.
- [ ] **Step 4:** rodar a suíte inteira. Esperado: tudo PASS.
- [ ] **Step 5:** commit `feat(seguranca): vigilância periódica pelo worker com alerta do que é novo`.

### Task 6: Rotas da API

**Files:**
- Modify: `backend/nodebeat/api.py`
- Modify: `backend/nodebeat/ataques.py` (o item ganha `mk_id`)
- Modify: `backend/nodebeat/store.py`:
  - `set_conhecido(db, mk_id, tipo, alvo, sim: bool)`;
  - `get_anterior(db, mk_id, chave) -> dict | None`;
  - `set_anterior(db, mk_id, chave, anterior | None)`.
  - Tudo na coleção `seguranca`, documento `{_id: mk_id, conhecidos: [...], anteriores: {chave: {...}}}`.
- Test: `backend/tests/test_api_seguranca.py` (fixtures `client` e `sessao` como em `tests/test_api_alteracoes.py`, mais um usuário não admin)

**Interfaces:**
- Consumes: Tasks 2 a 5.
- Produces:

| Rota | Quem | Resposta |
|---|---|---|
| `GET /api/seguranca` | logado | `[{"mk_id", "nome", "estado", "resumo": [titulo], "verificado_em", "erro"}]`, invadida primeiro |
| `GET /api/mks/{id}/seguranca` | logado | `seg:<id>`, mais `atacantes` (24 h), `bloqueados` e, em cada achado, `comandos: como_texto(...)` e `aplicada: bool` |
| `POST /api/seguranca/verificar` (`{"mk_id": str \| null}`) | admin | `verificar_mk` na hora, em uma ou em todas |
| `POST /api/mks/{id}/bloqueios` (`{"ips": [str], "confirmar_winbox": bool = false}`) | admin | `{"bloqueados": [ip], "recusados": [{"ip", "motivo"}]}` |
| `DELETE /api/mks/{id}/bloqueios/{ip}` | admin | 204 |
| `POST /api/mks/{id}/correcoes/{chave}` | admin | `{"ok": true, "revert": "desarmado" \| "pendente" \| null}` |
| `DELETE /api/mks/{id}/correcoes/{chave}` | admin | 204 |
| `POST /api/mks/{id}/limpar` (`{"chaves": [str]}`, os itens marcados na prévia) | admin | o resultado de `limpar`, mais `{"bloqueados": [ip]}` |
| `PUT /api/mks/{id}/conhecidos` (`{"tipo", "alvo", "nosso": bool}`) | admin | 204 |

- Com `REDE`: `sessao(rw, armar_revert + aplicar)`, depois uma nova `sessao(rw, desarmar_revert)` pelo **mesmo** `via`. Uma `SemConexao` aí resulta em `revert: "pendente"`.
- Bloqueio no `limpar`: os IPs de `login_externo_ok` dos últimos 30 dias, sem os protegidos.
- Registro (`_registrar_alteracao`), por exemplo:
  - "Bloqueado 198.51.100.7, por ana"
  - "Removido usuário svc, por ana"
  - "Limpeza de invasão: 6 itens, 1 voltou (usuario:usr_x), por ana"
  - "Correção drop_final aplicada, por ana"
  - "Marcado como nosso: usuario SystemISP, por ana"
- Erros como nas alterações: `RouterOsError` → 502 `{"detalhe"}`; outras exceções → 502 "Resposta inesperada da API", sem ecoar `str(e)`.
- Sem `senha_rw_cifrada`: escrita → 409 com `_MSG_SEM_RW`.
- Correção de `usuario` ou `chave_ssh` com `rw_policy=false` → 409 "Rode de novo o script 'permitir alterações' nesta MK".

- [ ] **Step 1: Write the failing tests:**
  - `test_lista_seguranca_ordem_por_gravidade`
  - `test_escrita_so_admin`: um usuário não admin recebe 403 em todas as rotas de escrita da tabela, e 200 nos GET.
  - `test_bloquear_recusa_protegidos`
  - `test_bloquear_ip_que_entrou_pelo_winbox_pede_confirmacao`: 409 `{"detalhe": "Esse IP já entrou pelo Winbox com sucesso. É você?"}`; com `confirmar_winbox` → 200.
  - `test_correcao_rede_reconecta_e_desarma` e `test_correcao_rede_sem_reconectar_fica_pendente`
  - `test_correcao_usuario_sem_policy_409`
  - `test_limpar_registra_e_bloqueia_quem_entrou`
  - `test_conhecido_some_do_diagnostico`
  - `test_sem_rw_409`
  - `test_feed_ataques_tem_mk_id_e_tv_nao`
- [ ] **Step 2:** rodar `.venv/Scripts/python -m pytest -q tests/test_api_seguranca.py`. Esperado: FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar a suíte inteira. Esperado: tudo PASS.
- [ ] **Step 5:** commit `feat(seguranca): rotas de segurança (leitura para todos, escrita só admin)`.

### Task 7: Script "permitir alterações" com `policy`

**Files:**
- Modify: `frontend/lib/mk_script.dart` (`scriptLiberarAlteracoes`: `policy=read,write,api,policy`, mais `ftp` se a Task 1 mandar, nos dois ramos `add` e `set`)
- Modify: `frontend/lib/screens/preparar_mk.dart` (texto do cartão: "Cria o usuário nodebeat-rw, que o NodeBeat usa para alterar dados da MK: liberar portas, trocar o peer do IPsec e remover usuários e chaves de invasores.")
- Test: o teste existente de `mk_script` (procurar por `scriptLiberarAlteracoes` em `frontend/test`)

- [ ] **Step 1:** ajustar o teste: o script contém `policy=read,write,api,policy` duas vezes.
- [ ] **Step 2:** rodar `flutter test`. Esperado: FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar `flutter test`. Esperado: PASS.
- [ ] **Step 5:** commit `feat(preparar): nodebeat-rw com policy para limpar invasões`.

### Task 8: Aba Ataques e bloqueio pelo mapa

**Files:**
- Create: `frontend/lib/screens/ataques.dart` (`AtaquesScreen`: `AppShell(ativo: 'ataques')` com o `MapaAtaques` ocupando o corpo)
- Modify: `frontend/lib/main.dart` (rota `['ataques']`)
- Modify: `frontend/lib/widgets/shell.dart`:
  - item `(chave: 'ataques', rotulo: 'Ataques', icone: Icons.public)` depois de Eventos;
  - `(chave: 'seguranca', rotulo: 'Segurança', icone: Icons.security_outlined)` depois de Ataques;
  - as duas rotas em `_rotas`.
- Modify: `frontend/lib/screens/painel_eventos.dart` (Acessos sem mapa nem botão "tela cheia")
- Modify: `frontend/lib/widgets/mapa_ataques.dart`:
  - `_Aviso` ganha `mkId`;
  - novo parâmetro `aoBloquear: Future<bool> Function(String mkId, String mkNome, String ip)?`, `null` na TV;
  - a faixa mostra `[Bloquear] [Ciente]` quando `aoBloquear != null`;
  - tocar num item da lista ao vivo ou numa linha do mapa (hit-test no ponto da cabeça; se for difícil, só a lista) chama `aoBloquear`;
  - bloqueou → vira ciente.
- Modify: `frontend/lib/api/client.dart`:
  - `Ataque.mkId`;
  - `bloquear(String mkId, List<String> ips, {bool confirmarWinbox = false}) -> Future<BloqueioResultado>`;
  - `BloqueioResultado { List<String> bloqueados; List<({String ip, String motivo})> recusados; }`.
- Create: `frontend/lib/widgets/bloqueio.dart` com `confirmarBloqueio(BuildContext, ApiClient, {required String mkId, required String mkNome, required List<String> ips}) -> Future<bool>`:
  - mostra a MK, os IPs e o comando `/ip firewall address-list add list=nodebeat-bloqueio address=<ip>`;
  - trata o 409 do Winbox com uma caixa "Sou eu? Não, bloquear mesmo assim";
  - mostra os recusados.
- O `aoBloquear` só é passado para usuário admin (`sessao` já sabe se o usuário é admin).
- Test: `frontend/test/ataques_test.dart`, `frontend/test/eventos_test.dart`

- [ ] **Step 1: Write the failing tests:**
  - `aba Ataques abre o mapa`
  - `Acessos não tem mais mapa`
  - `faixa tem Bloquear para admin e não na TV nem para não admin`
  - `tocar num ataque da lista ao vivo abre a confirmação de bloqueio`
  - `Bloquear confirma, envia o POST e marca ciente`: o mock recebe `/api/mks/m1/bloqueios` com `{"ips": ["198.51.100.7"], "confirmar_winbox": false}`.
  - `409 do Winbox pede a caixa e reenvia com confirmar_winbox true`
- [ ] **Step 2:** rodar `flutter test`. Esperado: FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar `flutter analyze` e `flutter test`. Esperado: nenhum problema e tudo PASS.
- [ ] **Step 5:** commit `feat(ataques): aba própria do mapa e bloqueio pelo mapa`.

### Task 9: Tela Segurança

**Files:**
- Create: `frontend/lib/screens/seguranca.dart`:
  - `SegurancaScreen` (lista);
  - `SegurancaMkScreen` (detalhe, rota `/seguranca/<mkId>`).
- Modify: `frontend/lib/main.dart` (rotas `['seguranca']` e `['seguranca', final id]`)
- Modify: `frontend/lib/screens/mk_detail.dart`: resumo "Segurança: Invadida / Exposta / OK" com link para `/seguranca/<id>`, antes do `EventosCard`.
- Modify: `frontend/lib/api/client.dart`:
  - `listaSeguranca()`, `seguranca(id)`, `verificarSeguranca({String? mkId})`, `desbloquear(id, ip)`, `aplicarCorrecao(id, chave) -> Future<String?>`, `desfazerCorrecao(id, chave)`, `limparInvasao(id, List<String> chaves)`, `marcarNosso(id, tipo, alvo, bool)`;
  - os modelos `SegurancaResumo`, `SegurancaMk`, `Achado`, `Atacante` e `Limpeza`, com os campos da Task 6.
- Test: `frontend/test/seguranca_test.dart`

Comportamento:
- **Lista:**
  - as MKs aparecem por gravidade, com a pílula de estado (Invadida em `negative`, Exposta em `warning`, OK em `positive`);
  - cada MK mostra o resumo e as pendências;
  - botões "Ver detalhes" e "Limpar invasão (prévia)";
  - no topo, "verificado há N min" e "Verificar agora".
- **Detalhe:**
  - achados com [Ver comandos] [Corrigir] [Desfazer] [É nosso];
  - atacantes (24 h) com seleção e "Bloquear selecionados" (usa `confirmarBloqueio`);
  - bloqueados com "Desbloquear".
- **Prévia do "Limpar invasão":**
  - lista os itens na `ORDEM_LIMPEZA`, todos marcados e desmarcáveis, com os comandos;
  - o resultado mostra feitos, voltaram (em `negative`, com "a invasão voltou") e falhas.
- **Rede de segurança:** `revert: "pendente"` → aviso "O NodeBeat perdeu a MK depois de aplicar. Ela desfaz sozinha em 5 min."
- **Quem não é admin:** só leitura, sem nenhum botão de ação.
- **Sem `policy`:** os botões de usuário e chave ficam desabilitados, com o texto da Task 6.

- [ ] **Step 1: Write the failing tests:**
  - `lista ordena invadida, exposta, ok`
  - `não admin não vê botões de ação`
  - `limpar mostra prévia, envia só os marcados e mostra o que voltou`
  - `é nosso envia PUT e some da lista`
  - `correção com rede pendente mostra o aviso de 5 min`
  - `detalhe da MK mostra o resumo e o link`
- [ ] **Step 2:** rodar `flutter test`. Esperado: FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar `flutter analyze` e `flutter test`. Esperado: nenhum problema e tudo PASS. Conferir a tela no tema claro e no escuro.
- [ ] **Step 5:** commit `feat(seguranca): tela Segurança e detalhe por MK`.

### Task 10: Deploy e primeiras MKs (com o usuário)

- [ ] **Step 1:** merge da `feat/seguranca-mk` na `main` e deploy (`git archive main` → CT 119, `docker compose up -d --build`). Conferir os 6 serviços rodando e a ausência de erro nos logs.
- [ ] **Step 2:** "Verificar agora" e conferir a lista contra a varredura de 2026-12-02. Marcar como "É nosso" o que o usuário confirmar.
- [ ] **Step 3:** com o usuário, numa MK invadida: rodar o script "permitir alterações" novo, depois "Limpar invasão". Conferir que nada voltou depois de 5 min, que o Winbox de fora entra e que o NodeBeat lê a MK.
- [ ] **Step 4:** numa MK exposta, aplicar o `drop_final`. Conferir:
  - `revert == "desarmado"`;
  - o Winbox de fora entra;
  - os port forwards abrem;
  - o "Desfazer" funciona.

---

## Resultado da Task 1

(preencher)
