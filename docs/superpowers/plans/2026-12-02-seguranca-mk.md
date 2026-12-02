# Segurança das MKs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O operador bloqueia IPs atacantes e aplica correções básicas de firewall numa MK por clique, sem nunca perder o Winbox; o mapa de ataques ganha aba própria com botão Bloquear na faixa de invasão.

**Architecture:**
- Módulo novo `backend/nodebeat/seguranca.py`: funções puras de detecção e comandos, e funções que recebem o `api` do librouteros (mesmo estilo de `alteracoes.py`).
- Rotas novas em `api.py` usando `_na_mk` + `routeros.sessao` com `nodebeat-rw` e `_registrar_alteracao`.
- Frontend: tela `/ataques`, `SegurancaCard` no detalhe da MK, e o botão Bloquear na faixa do `MapaAtaques` (fora da TV).

**Tech Stack:**
- Backend: FastAPI, librouteros, Mongo (motor) e pytest (`backend/.venv`).
- Frontend: Flutter web (`C:/src/flutter/bin/flutter`).

**Spec:** `docs/superpowers/specs/2026-12-02-seguranca-mk-design.md`

## Global Constraints

- **Nada é automático:** toda escrita na MK nasce de um clique (POST/DELETE do operador).
- **Winbox:** nenhuma regra criada pode bloquear a porta do Winbox, seja qual for a origem. O `drop_final` sempre tem `accept tcp <porta winbox>` sem `src-address`.
- **Bloqueio:**
  - só na MK atacada;
  - na lista `nodebeat-bloqueio`, com a regra `chain=input src-address-list=nodebeat-bloqueio action=drop comment=nodebeat-bloqueio` no topo do input.
- **Comentários do que o NodeBeat cria:**
  - `nodebeat-sec:<chave>`;
  - o agendamento chama `nodebeat-sec-revert-<chave>`, com `interval=5m`.
- **Escrita:** só com o usuário `nodebeat-rw`. O `monitor` não ganha escrita.
- **IPs protegidos** (o servidor recusa bloquear):
  - IP não público;
  - `settings.ips_publicos_sede` e `settings.ip_origem`;
  - IPs da lista `nodebeat-sede` e do `address` do usuário `monitor` na MK;
  - `ip_publico` da MK.
- **Repositório público:** só IPs de documentação (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24) e nomes fictícios nos testes e nos commits.
- **RouterOS:** v6 ≥ 6.47 e v7; os comandos usam só parâmetros comuns às duas.
- **Dependências:** nenhuma nova.
- **Ações externas:** deploy e escrita em MK real só com o usuário presente.
- **TV:** `/tv` e `/api/tv/*` não mudam de comportamento nem de campos.
- **Visual:** Trade UI (tokens do tema, temas claro e escuro, ícones de traço 1,5 px, sem emoji).

## Review Focus

1. **MK v6 sem `ipsec-policy` nem `connection-state=untracked`:** o `drop_final` precisa funcionar na v6.49 e na v6.47. Usar só `established,related`. → teste `test_drop_final_comandos_v6_compativeis` (Task 4).
2. **IP já bloqueado ou bloqueio repetido:** não duplica nem a entrada nem a regra do topo. → `test_bloquear_idempotente` (Task 3).
3. **Duas rotas default ativas:** `drop_final`, `dns_aberto` e `snmp` saem como "manual", sem comando. → `test_detectar_duas_wans_vira_manual` (Task 2).
4. **Login aceito pelo Winbox:** bloquear exige `confirmar_winbox=true`, ou devolve 409 com o aviso. → `test_bloquear_ip_que_entrou_pelo_winbox_pede_confirmacao` (Task 5).
5. **MK sem `nodebeat-rw`:** a leitura funciona, e escrever dá 409 com `_MSG_SEM_RW`, como nas outras alterações. → `test_seguranca_sem_rw` (Task 5).

---

### Task 1: Verificar o agendamento de desfazer numa MK real (bloqueante para a Task 4)

Feito **com o usuário**, numa MK que ele escolher. Spike descartável: o script não é commitado.

**Files:**
- Create (scratch, não commitar): `scratchpad/spike_revert.py`, rodado no container `api` com `docker compose exec -T api python -`

- [ ] **Step 1:** pelo `nodebeat-rw` (mesmo caminho de `routeros.sessao`), criar uma regra inofensiva `chain=input action=accept protocol=tcp dst-port=65000 comment=nodebeat-sec:spike`.
- [ ] **Step 2:** criar o agendamento:
  - `/system/scheduler/add name=nodebeat-sec-revert-spike interval=5m`;
  - `on-event=/ip firewall filter remove [find comment="nodebeat-sec:spike"]; /system scheduler remove [find name="nodebeat-sec-revert-spike"]`.
- [ ] **Step 3:** ler na hora: a regra **continua lá** (o agendamento não rodou na criação) e o agendamento existe. Se a regra sumiu, repetir com `start-time` = `[/system clock get time]` + 5 min.
- [ ] **Step 4:** esperar 6 min e ler: a regra e o agendamento sumiram.
- [ ] **Step 5:** anotar no fim deste plano: versão da MK, se precisou de `start-time`, se o `nodebeat-rw` conseguiu criar o agendamento e se o `on-event` rodou. **Se qualquer item falhar, parar e voltar ao usuário.**

### Task 2: Detecção pura das correções e dos atacantes

**Files:**
- Create: `backend/nodebeat/seguranca.py`
- Test: `backend/tests/test_seguranca.py`

**Interfaces:**
- Produces:
  - `Leitura = dict`, com as chaves `services`, `filter`, `dns`, `dns_static`, `snmp`, `routes`, `addresses`, `interfaces`, `address_lists`, `users`, `ssh_keys`, `ipsec_peers`, `versao`. Cada uma é a lista ou o dict cru dos `print`.
  - `detectar(leitura: dict, ip_publico: str | None) -> list[dict]`. Cada item é `{"chave", "titulo", "detalhe", "manual": bool, "comando_manual": str | None}`, e a ordem segue a tabela do spec. Os comandos de aplicar não saem daqui: a Task 5 os junta com `como_texto(comandos(...))`, da Task 4.
  - `wan_unica(leitura) -> str | None`: usa `alteracoes.wan`; devolve `None` se houver mais de uma rota `0.0.0.0/0` ativa.
  - `porta_winbox(leitura) -> int`.
  - `atacantes(eventos: list[dict], ctx: painel.Ctx, bloqueados: set[str], pais_de=geoip.pais) -> list[dict]`. Cada item é `{"ip", "pais", "pais_nome", "tentativas", "usuarios": list[str], "entrou": bool, "vias": list[str], "ultimo": iso, "bloqueado": bool}`, com o mais tentado primeiro. Usa `painel.categoria` com `falha_externa` e `login_externo_ok`.
  - `protegidos(leitura, settings, ip_publico) -> set[str]`.
  - `motivo_recusa(ip: str, protegidos: set[str]) -> str | None`. Devolve "IP inválido", "IP privado" ou "IP protegido (sede/NodeBeat/MK)".

- [ ] **Step 1: Write the failing tests.** Fixtures montam o `leitura` com IPs de documentação.
  - `test_detectar_servicos_abertos`: telnet, ftp e api sem `address` → item `servicos` com `detalhe` "telnet, ftp, api". Com `address` preenchido não aparece.
  - `test_detectar_ssh_www_abertos`
  - `test_detectar_dns_aberto`: `allow-remote-requests=True` → `dns_aberto`.
  - `test_detectar_snmp_publico`: `addresses` `::/0` ou `0.0.0.0/0` → `snmp`.
  - `test_detectar_sem_drop_final`: input só com `accept` → `drop_final`. Uma regra ativa `action=drop in-interface=<wan>` sem `src-address*` → não aparece.
  - `test_detectar_dns_estatico_publico`: `{"name": "x.exemplo.com", "address": "203.0.113.5"}` aparece; `router.lan → 192.168.88.1` não.
  - `test_detectar_ssh_keys_e_manual`: com chave → `ssh_keys` com `manual=True` e `comando_manual == '/user ssh-keys remove [find key-owner="<owner>"]'`.
  - `test_detectar_duas_wans_vira_manual`: duas rotas default ativas → `drop_final`, `dns_aberto` e `snmp` com `manual=True`.
  - `test_detectar_winbox_porta_opcional`: Winbox na 8291 → item `winbox_porta` cujo `titulo` começa com "Opcional:"; na 18291 não aparece.
  - `test_atacantes_agrupa_e_marca_entrou`: 3 falhas ssh de 198.51.100.7 mais 1 login aceito de 203.0.113.9 → dois itens; o primeiro com `tentativas=3`; o segundo com `entrou=True` e `vias=["ssh"]`.
  - `test_motivo_recusa`: `10.0.0.1` → "IP privado"; um IP de `protegidos` → protegido; `198.51.100.7` → `None`.
- [ ] **Step 2:** rodar `.venv/Scripts/python -m pytest -q tests/test_seguranca.py`. Esperado: FAIL (módulo não existe).
- [ ] **Step 3:** implementar as funções acima em `seguranca.py`. A detecção de "drop geral" é `action=drop`, sem `disabled`, sem `src-address`, sem `src-address-list` e sem `dst-port`.
- [ ] **Step 4:** rodar os testes. Esperado: PASS.
- [ ] **Step 5:** commit `feat(seguranca): detecção de correções e atacantes`.

### Task 3: Leitura da MK e bloqueio

**Files:**
- Modify: `backend/nodebeat/seguranca.py`
- Test: `backend/tests/test_seguranca.py`, usando o `FakeApi` no estilo de `tests/test_alteracoes.py`

**Interfaces:**
- Produces:
  - `ler(api) -> dict`, que é a `Leitura`. Comandos:
    - `/ip/service/print`, `/ip/firewall/filter/print`, `/ip/dns/print`, `/ip/dns/static/print`, `/snmp/community/print`;
    - `/ip/route/print`, `/ip/address/print`, `/interface/print`, `/ip/firewall/address-list/print`;
    - `/user/print`, `/user/ssh-keys/print`, `/ip/ipsec/peer/print`, `/system/resource/print`.
    - Um comando que falhar vira lista vazia, para que a falta de permissão não derrube a leitura.
  - `bloqueados(leitura) -> set[str]`.
  - `bloquear(api, ips: list[str], comentario: str) -> list[str]`: devolve os adicionados.
  - `desbloquear(api, ip: str) -> bool`.
  - `LISTA = "nodebeat-bloqueio"`.

- [ ] **Step 1: Write the failing tests.**
  - `test_bloquear_cria_lista_e_regra_no_topo`: o `add` da address-list para cada IP, e depois o `/ip/firewall/filter/add` com `chain=input action=drop src-address-list=nodebeat-bloqueio comment=nodebeat-bloqueio place-before=<.id da 1ª regra input>`.
  - `test_bloquear_idempotente`: IP já na lista não gera `add`; a regra já existente não é recriada.
  - `test_bloquear_sem_regras_input`: sem nenhuma regra input, o `add` sai sem `place-before`.
  - `test_desbloquear_remove_so_da_lista_nodebeat`: o mesmo IP numa outra lista não é removido.
  - `test_ler_tolera_comando_sem_permissao`: `TrapError` em `/user/ssh-keys/print` → `ssh_keys == []`.
- [ ] **Step 2:** rodar os testes. Esperado: FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar os testes. Esperado: PASS.
- [ ] **Step 5:** commit `feat(seguranca): leitura da MK e bloqueio por address-list`.

### Task 4: Aplicar e desfazer correções, com o agendamento de 5 min

Depende do resultado da Task 1: usar `start-time` se ela mandar.

**Files:**
- Modify: `backend/nodebeat/seguranca.py`
- Test: `backend/tests/test_seguranca.py`

**Interfaces:**
- Produces:
  - `REDE = {"dns_aberto", "snmp", "drop_final", "winbox_porta"}`: as chaves que usam o agendamento.
  - `comandos(chave: str, leitura: dict) -> list[tuple[str, dict]]`: pares `(cmd, kw)` do librouteros. É a fonte única do que é escrito; a tela mostra `como_texto(pares) -> list[str]` (ex.: `/ip firewall filter add chain=input action=drop in-interface=pppoe-out1 comment=nodebeat-sec:drop_final`).
  - `winbox_porta` usa `set port=18291` no serviço winbox; `ssh_www` usa `set address=<address do usuário monitor>` em ssh e www.
  - `aplicar(api, chave, leitura) -> dict`: devolve `{"anterior": dict}`, o estado guardado para o desfazer (ex.: os serviços que estavam ligados, as entradas DNS removidas).
  - `armar_revert(api, chave) -> None` e `desarmar_revert(api, chave) -> None`.
  - `desfazer(api, chave, anterior: dict) -> None`.
- Regras do `drop_final`, nesta ordem, no fim do input e todas com `comment=nodebeat-sec:drop_final`:
  1. `connection-state=established,related` accept
  2. `in-interface=!<wan>` accept
  3. `in-interface=<wan> protocol=udp dst-port=500,4500 src-address=<peer>` accept (um par por peer IPsec ativo) e `protocol=ipsec-esp src-address=<peer>` accept
  4. `ipsec-policy=in,ipsec` accept
  5. `protocol=tcp dst-port=<winbox>` accept
  6. `protocol=tcp dst-port=8729 src-address-list=nodebeat-sede` accept
  7. `protocol=udp dst-port=68 in-interface=<wan>` accept
  8. `protocol=icmp` accept
  9. `in-interface=<wan>` drop

- [ ] **Step 1: Write the failing tests.**
  - `test_drop_final_ordem_e_winbox_sempre_aberto`: a regra do Winbox não tem `src-address` nem `src-address-list` e vem antes do drop.
  - `test_drop_final_comandos_v6_compativeis`: nenhum `kw` usa `untracked` nem parâmetro exclusivo da v7.
  - `test_aplicar_com_rede_arma_antes_e_desarma_depois_nao`: em `REDE`, o scheduler `add` vem antes da primeira regra. O `aplicar` **não** desarma, quem desarma é a rota depois de reconectar.
  - `test_servicos_guarda_anterior_e_desfaz`: `aplicar("servicos")` faz `set disabled=yes` só nos abertos; `desfazer` religa exatamente esses.
  - `test_dns_estatico_remove_e_desfaz_recria`
  - `test_ssh_www_restringe_a_lista_do_monitor`: o `set` de ssh e www usa o `address` do usuário `monitor` lido; o desfazer volta o `address` anterior (vazio).
  - `test_desfazer_remove_so_regras_nodebeat_sec_da_chave`
  - `test_chave_manual_recusa`: `aplicar` de `ssh_keys` levanta `ValueError`.
- [ ] **Step 2:** rodar os testes. Esperado: FAIL.
- [ ] **Step 3:** implementar. O `on-event` do agendamento é texto ASCII:
  - remove `[find comment="nodebeat-sec:<chave>"]` em `/ip firewall filter`;
  - na `winbox_porta`, volta a `port` anterior;
  - remove o próprio agendamento.
- [ ] **Step 4:** rodar os testes. Esperado: PASS.
- [ ] **Step 5:** commit `feat(seguranca): aplicar e desfazer correções com rede de segurança`.

### Task 5: Rotas da API, travas e registro

**Files:**
- Modify: `backend/nodebeat/api.py` (rotas novas perto das de portas liberadas); `backend/nodebeat/ataques.py` (incluir `mk_id` no item)
- Modify: `backend/nodebeat/store.py`: `get_seguranca(db, mk_id) -> dict` e `set_seguranca(db, mk_id, chave, anterior | None)`, na coleção `seguranca`, documento `{_id: mk_id, aplicadas: {chave: {anterior, quando, por}}}`
- Test: `backend/tests/test_api_seguranca.py`, com as fixtures `client`/`sessao` no estilo de `tests/test_api_alteracoes.py`

**Interfaces:**
- Consumes: tudo das Tasks 2 a 4.
- Produces:
  - `GET /api/mks/{id}/seguranca` → `{"atacantes": [...], "bloqueados": [ip], "correcoes": [...detectar + "comandos": como_texto(comandos(...)) (vazio se manual) + "aplicada": bool], "tem_rw": bool, "via": "tunel"|"publico"}`. Lê com o `monitor`; os eventos são das últimas 24 h, por `store.listar_eventos(db, id, tipos=["login_falha", "login"], desde=...)`.
  - `POST /api/mks/{id}/bloqueios` com corpo `{"ips": [str], "confirmar_winbox": bool = false}` → `{"bloqueados": [ip], "recusados": [{"ip", "motivo"}]}`.
  - `DELETE /api/mks/{id}/bloqueios/{ip}` → 204.
  - `POST /api/mks/{id}/correcoes/{chave}` → `{"ok": true, "revert": "desarmado" | "pendente"}`.
  - `DELETE /api/mks/{id}/correcoes/{chave}` → 204.
  - O item de `/api/eventos/ataques` ganha `mk_id`. `tv.CAMPOS_ATAQUE` **não** muda.
- Fluxo do POST de correção com `REDE`: `sessao(rw, armar + aplicar)`, depois uma nova `sessao(rw, desarmar)` pelo **mesmo** `via`. Se a segunda der `SemConexao`, a resposta é `revert: "pendente"` e o registro diz "a MK desfaz sozinha em 5 min".
- Registro por `_registrar_alteracao`, por exemplo:
  - "Bloqueado 198.51.100.7, por ana"
  - "Correção drop_final aplicada, por ana"
  - "Correção drop_final desfeita, por ana"

- [ ] **Step 1: Write the failing tests.**
  - `test_get_seguranca_lista_atacantes_e_correcoes`
  - `test_bloquear_recusa_protegidos`: o IP da sede, o `ip_publico` da MK e `10.0.0.1` vão para `recusados`, e nada é escrito.
  - `test_bloquear_ip_que_entrou_pelo_winbox_pede_confirmacao`: com evento `login` via winbox do IP nos últimos 30 dias, sem `confirmar_winbox` → 409 com `{"detalhe": "Esse IP já entrou pelo Winbox com sucesso. É você?"}`; com `confirmar_winbox` → 200.
  - `test_bloquear_usa_rw_e_registra`: o login foi feito como `nodebeat-rw` e o histórico tem "Bloqueado 198.51.100.7, por ana".
  - `test_correcao_rede_reconecta_e_desarma`: duas sessões; na segunda aparece o `remove` do agendamento; `revert == "desarmado"`.
  - `test_correcao_rede_sem_reconectar_fica_pendente`: a segunda sessão levanta `SemConexao` → `revert == "pendente"` e o registro avisa.
  - `test_desfazer_usa_anterior_guardado`
  - `test_seguranca_sem_rw`: o GET funciona com `tem_rw=false`, e o POST de bloqueio e de correção dá 409.
  - `test_feed_ataques_tem_mk_id_e_tv_nao`
- [ ] **Step 2:** rodar `.venv/Scripts/python -m pytest -q tests/test_api_seguranca.py`. Esperado: FAIL.
- [ ] **Step 3:** implementar as rotas. Os erros seguem o padrão das alterações: `RouterOsError` → 502 `{"detalhe"}`, e qualquer outra exceção → 502 "Resposta inesperada da API", sem ecoar `str(e)`.
- [ ] **Step 4:** rodar a suíte inteira (`.venv/Scripts/python -m pytest -q`). Esperado: tudo PASS.
- [ ] **Step 5:** commit `feat(seguranca): rotas de segurança, bloqueio e correções`.

### Task 6: Aba Ataques e Bloquear na faixa de invasão

**Files:**
- Create: `frontend/lib/screens/ataques.dart` (`AtaquesScreen`: `AppShell(ativo: 'ataques')` com `MapaAtaques(api)` ocupando o corpo)
- Modify: `frontend/lib/main.dart` (rota `['ataques']`)
- Modify: `frontend/lib/widgets/shell.dart` (item `(chave: 'ataques', rotulo: 'Ataques', icone: Icons.public)` depois de Eventos; `_rotas['ataques'] = '/ataques'`)
- Modify: `frontend/lib/screens/painel_eventos.dart` (`_abrirDetalhe`: tira o mapa e o botão "tela cheia"; Acessos usa o mesmo diálogo das outras categorias)
- Modify: `frontend/lib/widgets/mapa_ataques.dart`:
  - `_Aviso` ganha `mkId`;
  - `_faixa` mostra `[Bloquear]` quando `!widget.tv`;
  - a confirmação vem de `confirmarBloqueio(context, api, mkId, mkNome, ips)`, em `frontend/lib/widgets/seguranca.dart` (Task 7);
  - bloqueou → a chave vai para `_cientes`.
- Modify: `frontend/lib/api/client.dart`:
  - `Ataque.mkId`;
  - `bloquear(String mkId, List<String> ips, {bool confirmarWinbox = false}) -> Future<BloqueioResultado>`;
  - `BloqueioResultado { List<String> bloqueados; List<({String ip, String motivo})> recusados; }`
- Test: `frontend/test/ataques_test.dart`, `frontend/test/eventos_test.dart`

- [ ] **Step 1: Write the failing tests.**
  - `aba Ataques abre o mapa`: a rota `/ataques` mostra o `MapaAtaques`.
  - `Acessos não tem mais mapa`: abrir o card Acessos não encontra o `MapaAtaques`.
  - `faixa de invasão tem Bloquear fora da TV e não na TV`
  - `Bloquear confirma e marca ciente`: o mock recebe o POST `/api/mks/m1/bloqueios` com `{"ips": ["198.51.100.7"], "confirmar_winbox": false}` e a faixa some.
  - `409 do Winbox pede a caixa e reenvia com confirmar_winbox true`
- [ ] **Step 2:** rodar `flutter test`. Esperado: FAIL.
- [ ] **Step 3:** implementar. Na confirmação aparecem a MK, os IPs e o comando em texto (`/ip firewall address-list add list=nodebeat-bloqueio address=<ip>`).
- [ ] **Step 4:** rodar `flutter analyze` e `flutter test`. Esperado: nenhum problema e tudo PASS.
- [ ] **Step 5:** commit `feat(ataques): aba própria do mapa e Bloquear na faixa de invasão`.

### Task 7: Seção Segurança no detalhe da MK

**Files:**
- Create: `frontend/lib/widgets/seguranca.dart`, com:
  - `SegurancaCard({api, id, temRw})`;
  - `confirmarBloqueio(...) -> Future<bool>`.
- Modify: `frontend/lib/screens/mk_detail.dart` (o `SegurancaCard` entra antes do `EventosCard`)
- Modify: `frontend/lib/api/client.dart`:
  - `seguranca(id) -> Future<SegurancaMk>`, `desbloquear(id, ip)`, `aplicarCorrecao(id, chave) -> Future<String /*revert*/>`, `desfazerCorrecao(id, chave)`;
  - os modelos `SegurancaMk`, `Atacante` e `Correcao`, com os campos da Task 5.
- Test: `frontend/test/seguranca_test.dart`

O card:
- carrega quando a pessoa clica em "Verificar segurança";
- mostra a tabela de atacantes com caixas de seleção e "Bloquear selecionados";
- mostra os bloqueados com "Desbloquear";
- mostra as correções com "Ver comandos" (diálogo com o texto), "Aplicar" (confirmação), "Desfazer" (nas aplicadas) e "manual" (só o comando).

Também:
- Sem `temRw`, os botões ficam desabilitados com o texto de `_MSG_SEM_RW`.
- Com `revert: "pendente"`, aparece o aviso "O NodeBeat perdeu a MK depois de aplicar. Ela desfaz sozinha em 5 min."
- Números (tentativas) usam `dataStyle` com `tabular-nums`, e o "entrou: SIM" usa `negative`.

- [ ] **Step 1: Write the failing tests.**
  - `mostra atacantes, bloqueados e correções`
  - `bloquear selecionados envia só os marcados`
  - `aplicar correção pede confirmação e mostra pendente quando revert=pendente`
  - `sem rw desabilita ações`
  - `correção manual mostra só o comando`
- [ ] **Step 2:** rodar `flutter test`. Esperado: FAIL.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** rodar `flutter analyze` e `flutter test`. Esperado: nenhum problema e tudo PASS. Conferir o card no tema claro e no escuro.
- [ ] **Step 5:** commit `feat(seguranca): seção Segurança no detalhe da MK`.

### Task 8: Deploy e primeira MK (com o usuário)

- [ ] **Step 1:** merge da `feat/seguranca-mk` na `main` e deploy (`git archive main` → CT 119, `docker compose up -d --build`). Conferir os 6 serviços rodando e a ausência de erro nos logs.
- [ ] **Step 2:** na MK escolhida pelo usuário, abrir Segurança e conferir os atacantes contra o mapa.
- [ ] **Step 3:** aplicar `drop_final` com o usuário. Conferir:
  - `revert == "desarmado"`;
  - o Winbox de fora continua entrando, testado pelo usuário de casa ou pela VPN;
  - o NodeBeat continua lendo a MK;
  - os port forwards (DVR) continuam abrindo.
- [ ] **Step 4:** testar o "Desfazer" do `drop_final` e reaplicar.

---

## Resultado da Task 1

(preencher)
