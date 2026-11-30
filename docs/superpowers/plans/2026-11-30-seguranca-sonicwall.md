# Segurança pelo SonicWall (Etapa 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A aba Firewall passa a cadastrar o SonicWall da sede, receber os eventos de segurança dele pelo syslog, listar os aparelhos da rede (ARP por SNMP), acompanhar túneis, link, saúde, banda, usuários de VPN e licenças, e mostrar alertas no painel.

**Architecture:** O serviço `syslog` reconhece o IP do firewall e entrega a linha a um leitor próprio (`sonicwall.py`, puro), que grava só eventos de segurança na coleção `eventos_fw`. O worker lê a ARP do SonicWall por SNMP (`aparelhos.py`) e avalia as regras de alerta (`alertas_fw.py`, puro). A API expõe cadastro, aparelhos, eventos e alertas; o front troca o texto fixo da aba Firewall pela tela nova.

**Tech Stack:** FastAPI + Motor + Redis (pytest, pytest-asyncio, mongomock-motor, fakeredis); SNMP v2c próprio (`snmp.py`); Flutter web (`material_ui`, `http/testing`).

**Spec:** `docs/superpowers/specs/2026-11-30-seguranca-sonicwall-design.md`

## Global Constraints

- **Sem webhook:** nada do firewall chama `webhook.enqueue`.
- **Só leitura no SonicWall:** syslog recebido e SNMP v2c `get`/`walk`. Nenhuma escrita.
- **Sem navegação guardada:** fora do modo captura, linha que `sonicwall.classificar` não reconhece como segurança é descartada antes da fila.
- **Coleção própria `eventos_fw`**, com TTL de `settings.syslog_dias` em `recebido_em`. A coleção `eventos` das MKs e o painel Eventos não mudam.
- **Limite do firewall:** 200 msg/s, separado do das MKs (50/s), com contadores de descarte próprios.
- **Community SNMP** cifrada (`crypto.encrypt`, `settings.secret_key`) em `community_cifrada`; nunca em resposta, log ou erro.
- **Aparelho:** chave = MAC em minúsculas `aa:bb:cc:dd:ee:ff`; `apelido` nunca é sobrescrito pela leitura automática.
- **Fabricante pelo MAC** a partir de `backend/nodebeat/dados/oui.csv.gz` (prefixo de 6 hex → nome), sem rede.
- **Interno** = IP dentro de `settings.sede_redes`; o resto é externo.
- **API do SonicOS é opcional:** sem ela (desligada, versão antiga, erro de login), os blocos que dependem dela mostram "API indisponível" e nada mais muda. Usuário só leitura, no máximo 1 consulta por minuto.
- **Fora desta etapa:** nomes por DHCP, mapa/TV, painel de segurança no estilo da tela Eventos (Etapa 2).
- **Dados reais** nunca no repositório: amostras com IPs de exemplo (`192.168.88.x`, `203.0.113.x`, `198.51.100.x`) e número de série trocado.
- **Front:** Trade UI do NodeBeat (`TradeCard`, `tokensOf`, `TradeType`), temas claro e escuro.
- **Comandos:** backend `cd backend && .venv/Scripts/python -m pytest -q`; front `cd frontend && flutter test` e `flutter analyze`.
- **Deploy no CT 119 só com aprovação do dono** (`git archive` + `docker compose ... up -d --build`), como nos planos anteriores.

## Review Focus

1. **Linha do SonicWall com aspas e espaços** (`msg="Possible port scan detected"`, `time="2026-11-30 10:42:01 UTC"`) e campo `src`/`dst` com porta e interface (`203.0.113.9:51234:X1`), ou sem porta. O parse não pode quebrar nem trocar campos. Teste na Task 2.
2. **Rajada de milhares de linhas do firewall** não pode atrasar nem descartar o syslog das MKs: limite e contadores separados. Teste na Task 2.
3. **Mesmo IP em dois MACs** (DHCP reaproveitou o IP) e **MAC que troca de IP**: o aparelho segue o MAC, e o evento usa o dono atual do IP. Teste na Task 5.
4. **Firewall mudo:** o SonicWall nunca mandou nada desde o cadastro, ou parou. Os dois casos abrem `firewall_mudo` depois de 30 min, e um evento novo fecha. Teste na Task 6.
5. **Dedupe entre ciclos:** a mesma botnet do mesmo aparelho a cada 30 s não gera alerta novo dentro de 6 h, nem depois de o worker reiniciar (o estado fica no Mongo). Teste na Task 6.

---

### Task 1: Cadastro do firewall (backend)

**Files:**
- Modify: `backend/nodebeat/store.py`, `backend/nodebeat/api.py`
- Test: `backend/tests/test_api_firewalls.py` (fixtures de `tests.test_api_inventario`, como `test_api_equipamentos.py`)

**Interfaces:**
- Produces:
  - Mongo `firewalls`: `{nome, ip, community_cifrada, criado_em}`.
  - `store.listar_firewalls(db) -> list[dict]`, `store.get_firewall(db, id) -> dict | None`, `store.inserir_firewall(db, doc) -> str`, `store.atualizar_firewall(db, id, campos) -> bool`, `store.apagar_firewall(db, id) -> bool`. Usam `_oid`/`_out`, como os de equipamentos.
  - Rotas no router `mks` (exigem login): `GET /api/firewalls`, `POST /api/firewalls` (201 `{"id"}`), `GET /api/firewalls/{id}`, `PUT /api/firewalls/{id}` (204), `DELETE /api/firewalls/{id}` (204). Body `FirewallIn{nome: str (min 1), ip: IPv4, community: str = ""}`. Community vazia no POST vira `"public"`; no PUT, vazia mantém a atual.
  - Resposta: `{id, nome, ip, ultimo_evento: str | None (ISO), snmp_ok: bool | None, alertas_abertos: int}`. Os três últimos são preenchidos nas Tasks 2, 5 e 6; aqui saem `None`, `None` e `0`.

- [ ] **Step 1: Testes que falham**
  - `test_exige_login`: as cinco rotas respondem 401 sem sessão.
  - `test_criar_com_community_cifrada`: POST `{"nome": "SonicWall sede", "ip": "192.168.88.1", "community": "seg123"}` → o Mongo decifra para `"seg123"`; sem community → `"public"`.
  - `test_get_nunca_devolve_community`: o JSON de GET (lista e item) não contém `community` nem `seg123`.
  - `test_put_sem_community_mantem`: PUT com `community=""` → `community_cifrada` igual à anterior.
  - `test_422_ip_invalido`: `ip="999.1.1.1"` → 422.
  - `test_409_ip_repetido`: segundo POST com o mesmo IP → 409.
  - `test_delete_404`: id inexistente → 404.
- [ ] **Step 2:** `cd backend && .venv/Scripts/python -m pytest tests/test_api_firewalls.py -q` → falham.
- [ ] **Step 3:** Implementar os helpers no `store.py` e as rotas no `api.py`, logo depois das de `/equipamentos`, seguindo o mesmo padrão de 404/409/422.
- [ ] **Step 4:** Suite inteira do backend verde.
- [ ] **Step 5:** Commit `feat(api): cadastro do firewall (SonicWall)`.

### Task 2: Receptor aceita o firewall (parse e modo captura)

**Files:**
- Create: `backend/nodebeat/sonicwall.py`, `backend/tests/test_sonicwall.py`, `backend/tests/amostras_sonicwall.txt`
- Modify: `backend/nodebeat/syslog.py`, `backend/nodebeat/store.py`, `backend/nodebeat/config.py`, `backend/nodebeat/api.py` (`ultimo_evento`)
- Test: `backend/tests/test_syslog.py`, `backend/tests/test_store_eventos.py`

**Interfaces:**
- Consumes: `store.listar_firewalls` (Task 1).
- Produces:
  - `sonicwall.parse(dado: bytes) -> dict[str, str]`: tira o `<PRI>` inicial, lê pares `chave=valor` com valor entre aspas ou até o espaço, e trunca a entrada em 2048 bytes. Linha sem `=` devolve `{}`.
  - `sonicwall.endereco(v: str | None) -> tuple[str | None, int | None, str | None]`: `"203.0.113.9:51234:X1"` → `("203.0.113.9", 51234, "X1")`; `"203.0.113.9"` → `("203.0.113.9", None, None)`.
  - `sonicwall.classificar(campos: dict) -> str | None`. **Nesta task, sempre `None`.** A Task 4 implementa.
  - `sonicwall.evento(dado: bytes, fw_id: str, recebido_em: datetime, redes: list[str], captura: bool) -> dict | None`. Devolve `None` quando `classificar` dá `None` e `captura` é falso. Doc: `{fw_id, recebido_em, tipo: str | None, msg_id: int | None, categoria: str | None, prioridade: int | None, src_ip, src_porta, dst_ip, dst_porta, interno_ip: str | None, externo_ip: str | None, direcao: "entrada" | "saida" | "interna" | None, usuario: str | None, texto: str (msg), bruto: str | None}`. `bruto` só vem com `captura`. `direcao`/`interno_ip`/`externo_ip` saem de `redes` (src interno e dst externo = `saida`; o contrário = `entrada`; os dois internos = `interna`).
  - `syslog.mapa_ips` passa a incluir `ip do firewall -> "fw:<id>"`, com prioridade sobre equipamento com o mesmo IP. O empate com MK continua como hoje.
  - `Receptor(..., redes: list[str] = [], captura: bool = False, limite_fw_por_s: int = 200)`: dono `fw:<id>` usa `sonicwall.evento` e janela própria. Descartes em `self.descartes["limite_fw", fw_id]` e `["nao_seguranca", fw_id]`.
  - `gravar` separa por chave: doc com `fw_id` → `store.inserir_eventos_fw(db, docs)`; o resto segue em `store.inserir_eventos`.
  - `store.garantir_indices_eventos_fw(db, dias)` (índice `(fw_id, recebido_em desc)` + TTL `ttl_recebido_em`, mesma lógica de `garantir_indices_eventos`), `store.inserir_eventos_fw`, `store.ultimo_evento_fw(db, fw_id) -> datetime | None`.
  - `Settings.fw_captura: bool` de `NODEBEAT_FW_CAPTURA` (`"1"` liga; padrão desligado).
  - `GET /api/firewalls/{id}` passa a preencher `ultimo_evento`.

- [ ] **Step 1: Amostra de exemplo.** `tests/amostras_sonicwall.txt` com pelo menos 6 linhas no formato Enhanced Syslog, com IPs de exemplo, uma por linha:
  - uma de IPS (`c=32`), uma de botnet, uma de antivírus, uma de login de admin, uma de configuração e uma de conexão comum (`m=537`, "Connection Closed").
  - Pelo menos uma com `<134>` no início e uma com `msg="..."` contendo `=`.
  - Esta amostra é provisória; a Task 3 junta as linhas reais anonimizadas.
- [ ] **Step 2: Testes que falham** (`test_sonicwall.py`)
  - `test_parse_aspas_e_pri` (Review Focus 1): `parse(b'<134>id=firewall sn=C0EAE4000000 time="2026-11-30 10:42:01 UTC" m=82 c=32 msg="Port scan a=b" src=203.0.113.9:51234:X1 dst=192.168.88.52:554:X0')` devolve `m == "82"`, `msg == "Port scan a=b"`, `time == "2026-11-30 10:42:01 UTC"`, `src == "203.0.113.9:51234:X1"`.
  - `test_parse_linha_sem_pares`: `parse(b"lixo") == {}`.
  - `test_endereco`: os dois casos da interface, mais `endereco(None) == (None, None, None)`.
  - `test_evento_captura_guarda_bruto`: com `captura=True` e `redes=["192.168.88.0/24"]`, a linha do IPS vira `direcao == "entrada"`, `interno_ip == "192.168.88.52"`, `externo_ip == "203.0.113.9"` e `bruto` com a linha.
  - `test_evento_sem_captura_descarta`: com `captura=False`, devolve `None` (o `classificar` desta task sempre dá `None`).
- [ ] **Step 3: Testes que falham** (`test_syslog.py`)
  - `test_firewall_vai_para_fila_com_fw_id`: mapa `{"127.0.0.1": "fw:f1"}`, `captura=True` → o doc da fila tem `fw_id == "f1"` e não tem `mk_id`.
  - `test_limite_fw_separado_das_mks` (Review Focus 2): a janela do firewall cheia (`limite_fw_por_s=2`, 5 linhas) não descarta a linha da MK `mk1` enviada no mesmo segundo, e `descartes["limite_fw", "f1"] == 3`.
  - `test_mapa_ips_firewall_vence_equipamento`: equipamento e firewall com o mesmo IP → `"fw:<id>"`.
  - `test_gravar_separa_colecoes`: um doc com `fw_id` e um com `mk_id` → um em `eventos_fw`, outro em `eventos`.
- [ ] **Step 4:** Rodar os dois arquivos → falham.
- [ ] **Step 5:** Implementar. Em `syslog.main`, chamar `garantir_indices_eventos_fw` e passar `s.sede_redes` e `s.fw_captura` ao `Receptor`.
- [ ] **Step 6:** Suite inteira verde.
- [ ] **Step 7:** Commit `feat(syslog): receber o SonicWall em eventos_fw, com modo captura`.

### Task 3: Captura real (com o dono)

**Files:**
- Modify: `backend/tests/amostras_sonicwall.txt`, `deploy/README.md` (seção "SonicWall: syslog e SNMP")

- [ ] **Step 1:** No `deploy/README.md`, escrever os passos de configuração do SonicWall do design (seção 1): syslog para o IP do CT 119, porta 514/UDP, Enhanced Syslog, só as categorias de segurança; SNMP v2c só leitura, liberado só para o IP do CT 119.
- [ ] **Step 2:** Pedir aprovação ao dono e fazer o deploy das Tasks 1 e 2 no CT 119 com `NODEBEAT_FW_CAPTURA=1` no `deploy/.env`. O dono cadastra o firewall pelo `POST /api/firewalls` (ou por `curl` no CT, já que a tela vem só na Task 7) e configura o SonicWall.
- [ ] **Step 3:** Conferir que chegam linhas: `docker compose ... exec -T mongo` (com as credenciais do `.env`) → `db.eventos_fw.countDocuments()` > 0. Se nada chegar, ver `descartes["desconhecido", ...]` no log do `syslog`: o IP de origem do SonicWall pode ser outro.
- [ ] **Step 4:** Depois de 2 ou 3 dias, exportar uma linha `bruto` de cada `m=` distinto, anotar a versão do SonicOS (campo `fw` ou o painel do SonicWall) e **anonimizar** (IPs → faixas de exemplo, `sn=` → `C0EAE4000000`, usuários → `admin`/`usuario1`). Juntar em `tests/amostras_sonicwall.txt`, com um comentário `# m=<n> <categoria>` por linha.
- [ ] **Step 5:** `NODEBEAT_FW_CAPTURA` volta a desligado no próximo deploy (Task 10). Até lá, o TTL limpa as linhas cruas.
- [ ] **Step 6:** Commit `test(sonicwall): amostra real anonimizada` (o README entra junto).

### Task 4: Classificação dos eventos de segurança

**Files:**
- Modify: `backend/nodebeat/sonicwall.py`
- Test: `backend/tests/test_sonicwall.py`

**Interfaces:**
- Produces:
  - `sonicwall.TIPOS = ("ips", "malware", "botnet", "geoip", "login_admin", "login_admin_falha", "login_vpn", "login_vpn_falha", "config", "vpn_tunel", "wan")`. `vpn_tunel` e `wan` levam `estado: "up" | "down" | None` e, quando houver, `motivo` (texto do `msg`).
  - `classificar(campos) -> str | None`, nesta ordem:
    1. tabela `_POR_MSG_ID: dict[int, str]`, montada com os `m=` da amostra real (Task 3);
    2. se o `m=` não estiver na tabela, palavras do `msg`, sem diferenciar maiúsculas:
       - `botnet` ou `command and control` → `botnet`;
       - `virus`, `malware`, `spyware` ou `capture atp` → `malware`;
       - `ips detection`, `ips prevention` ou `intrusion` → `ips`;
       - `geo ip` ou `geo-ip` → `geoip`;
       - `administrator login allowed` → `login_admin`;
       - `administrator login denied` ou `admin login failed` → `login_admin_falha`;
       - `vpn` junto com `login`/`authentication` e `fail`/`denied` → `login_vpn_falha`; com `success`/`allowed`/`connected` → `login_vpn`;
       - `ike`, `ipsec` ou `tunnel` (sem ser login) → `vpn_tunel`;
       - `pppoe`, `wan failover` ou `link down`/`link up` de interface WAN → `wan`;
       - `configuration` junto com `change`/`modified` → `config`;
    3. senão, `None`.
  - O `usuario` do evento sai de `usr=` ou `user=`, quando houver.

- [ ] **Step 1: Testes que falham**
  - `test_classifica_amostra`: parametrizado sobre cada linha de `amostras_sonicwall.txt` com o tipo esperado anotado no comentário `# m=<n> <tipo>`; a linha de conexão comum dá `None`.
  - `test_tunel_e_wan`: linhas de exemplo de túnel IKE caído e de PPPoE desconectado → `vpn_tunel`/`down` com `motivo` e `wan`/`down`.
  - `test_palavras_sem_msg_id_conhecido`: `{"m": "99999", "msg": "Botnet Filter: blocked"}` → `"botnet"`; `{"msg": "Connection Opened"}` → `None`.
  - `test_evento_sem_captura_guarda_seguranca`: a linha de botnet com `captura=False` → doc com `tipo == "botnet"` e `bruto is None`.
- [ ] **Step 2:** Rodar → falham.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Suite inteira verde.
- [ ] **Step 5:** Commit `feat(sonicwall): classificar eventos de seguranca e descartar o resto`.

### Task 5: Aparelhos da rede (ARP por SNMP)

**Files:**
- Create: `backend/nodebeat/aparelhos.py`, `backend/nodebeat/dados/oui.csv.gz`, `backend/scripts/atualizar_oui.py`, `backend/tests/test_aparelhos.py`
- Modify: `backend/nodebeat/store.py`, `backend/nodebeat/worker.py`, `backend/nodebeat/api.py`
- Test: `backend/tests/test_api_firewalls.py`, `backend/tests/test_worker.py`

**Interfaces:**
- Consumes: `snmp.walk(ip, community, oid, timeout=2.0)`; `store.get_firewall`.
- Produces:
  - `aparelhos.OID_ARP = "1.3.6.1.2.1.4.22.1.2"` (`ipNetToMediaPhysAddress`; o IP são os 4 últimos números do OID).
  - `aparelhos.ler_arp(ip: str, community: str, walk=snmp.walk) -> list[tuple[str, str]]` → `[(ip, mac)]`, com o MAC normalizado; ignora MAC `00:00:00:00:00:00` e `ff:ff:ff:ff:ff:ff`.
  - `aparelhos.fabricante(mac: str) -> str | None`, com a tabela OUI carregada uma vez (`functools.cache`).
  - `scripts/atualizar_oui.py`: baixa o CSV público da IEEE (`https://standards-oui.ieee.org/oui/oui.csv`) e grava `prefixo,nome` em gzip. Roda à mão, fora do container; o arquivo gerado é commitado.
  - Mongo `aparelhos`: `{fw_id, mac, ip, fabricante, apelido: str | None, visto_primeiro, visto_ultimo}`, com índice único `(fw_id, mac)`.
  - `store.registrar_aparelhos(db, fw_id, pares: list[tuple[str, str]], agora) -> list[str]` (MACs novos, vazio na leitura de base): upsert por MAC atualizando `ip`, `fabricante` e `visto_ultimo` (com `visto_primeiro`/`apelido: None` só no insert); outro MAC com o mesmo IP perde o `ip` (vira `None`).
  - `store.listar_aparelhos(db, fw_id) -> list[dict]`; `store.aparelho_por_ip(db, fw_id) -> dict[str, dict]` (ip → aparelho); `store.apelidar_aparelho(db, fw_id, mac, apelido: str | None) -> bool`.
  - `worker.run_aparelhos(db, r, settings, now, *, ler=aparelhos.ler_arp)`: para cada firewall, decifra a community, lê, registra (os MACs novos vão para `firewalls.novos_pendentes`, que a Task 6 transforma em alerta) e salva `r.set("fw:snmp:<id>", "1"|"0")`. Erro de SNMP não derruba o laço. É agendado em `main` a cada `s.switch_s`, no mesmo padrão try/except dos outros.
  - API: `GET /api/firewalls/{id}/aparelhos` → `[{mac, ip, fabricante, apelido, nome, visto_ultimo, eventos_24h}]`, em que `nome = apelido or f"{fabricante or 'Aparelho'} · {ip}"`. `PUT /api/firewalls/{id}/aparelhos/{mac}` com `{"apelido": str | null}` (até 40 caracteres) → 204 ou 404. O `snmp_ok` do GET do firewall vem de `fw:snmp:<id>`.

- [ ] **Step 1: Testes que falham**
  - `test_ler_arp_normaliza`: um walk falso devolvendo `("1.3.6.1.2.1.4.22.1.2.3.192.168.88.52", b"\xAA\xBB\xCC\x01\x02\x03")` → `[("192.168.88.52", "aa:bb:cc:01:02:03")]`; MAC zerado é ignorado.
  - `test_fabricante`: um prefixo conhecido do arquivo (escolher um da tabela, por exemplo da Hikvision) → nome; `"02:00:00:00:00:01"` → `None`.
  - `test_ip_reaproveitado` (Review Focus 3): registrar `[(".52", mac1)]` e depois `[(".52", mac2)]` → `mac1.ip is None`, `mac2.ip == ".52"`, e `aparelho_por_ip` devolve o `mac2`.
  - `test_apelido_nao_sobrescrito`: apelidar, registrar de novo → o apelido continua.
  - `test_novos_depois_da_base`: `registrar_aparelhos` devolve os MACs inseridos; na primeira leitura do firewall (`firewalls.arp_base` ausente) devolve `[]` e grava `arp_base = agora`.
  - `test_run_aparelhos_snmp_falha`: `ler` levanta `SnmpErro` → `fw:snmp:<id> == "0"` e nenhuma exceção sai.
  - `test_api_aparelhos_nome`: com e sem apelido; PUT com apelido de 41 caracteres → 422.
- [ ] **Step 2:** Rodar → falham.
- [ ] **Step 3:** Gerar o `oui.csv.gz` com o script e implementar.
- [ ] **Step 4:** Suite inteira verde.
- [ ] **Step 5:** Commit `feat(firewall): aparelhos da rede pela ARP do SonicWall`.

### Task 6: Alertas no painel

**Files:**
- Create: `backend/nodebeat/alertas_fw.py`, `backend/tests/test_alertas_fw.py`
- Modify: `backend/nodebeat/store.py`, `backend/nodebeat/worker.py`, `backend/nodebeat/api.py`
- Test: `backend/tests/test_api_firewalls.py`, `backend/tests/test_worker.py`

**Interfaces:**
- Consumes: docs de `eventos_fw` (Tasks 2 e 4); `store.aparelho_por_ip` (Task 5); `painel.HABITUAL_MIN`, `painel.HABITUAL_FATOR`.
- Produces:
  - `alertas_fw.REGRAS`, com as janelas de dedupe do spec: `botnet` 6 h, `malware` 6 h, `ataque_interno` 6 h, `admin_externo` 0 (sempre), `admin_forca_bruta` 1 h, `config_alterada` 30 min, `surto_ataques` 6 h, `firewall_mudo` (um por silêncio), `aparelho_novo` (um por MAC, para sempre), `tunel_caiu` 30 min por peer, `vpn_login_estranho` 0 (sempre), `wan_caiu` 10 min, `ip_publico_mudou` 0, `failover` 10 min. As regras de SNMP e API ficam nas Tasks 7 e 8.
  - `alertas_fw.avaliar(eventos: list[dict], ultimo_evento: datetime | None, cadastro_em: datetime, ultimos: dict[str, datetime], agora: datetime, contagem_7d: int) -> list[dict]`. É pura e devolve os alertas novos `{tipo, chave, inicio, detalhe, ip_interno: str | None, ip_externo: str | None}`.
    - `eventos`: as janelas desde a última avaliação.
    - `ultimos`: `chave → último alerta`, com `chave = f"{tipo}:{ip_interno or ''}"`.
    - Regras:
      - `botnet`, `malware`: `tipo` igual e `interno_ip` presente.
      - `ataque_interno`: `tipo == "ips"` e `direcao in ("saida", "interna")`.
      - `admin_externo`: `login_admin` com `externo_ip`.
      - `admin_forca_bruta`: 10 ou mais (`login_admin_falha` + `login_vpn_falha`) em 10 min.
      - `config_alterada`: `config`.
      - `surto_ataques`: `ips` com `direcao == "entrada"` nas últimas 24 h ≥ `HABITUAL_MIN` e > `HABITUAL_FATOR * contagem_7d / 7`.
      - `firewall_mudo`: `agora - (ultimo_evento or cadastro_em) >= 30 min`.
      - `tunel_caiu`: `vpn_tunel` com `estado == "down"`; chave pelo peer (`externo_ip`); `detalhe` com o `motivo`.
      - `vpn_login_estranho`: `login_vpn` com país (`geoip.pais`) diferente de `BR` ou hora BRT entre 0h e 5h.
      - `wan_caiu` / `failover` / `ip_publico_mudou`: `wan` com `estado == "down"`, texto de failover, ou IP novo na mensagem de PPPoE conectado.
    - `aparelho_novo` não sai de `avaliar`: o worker cria um alerta por MAC de `firewalls.novos_pendentes` e limpa a lista.
  - Mongo `alertas_fw`: `{fw_id, tipo, chave, inicio, detalhe, ip_interno, ip_externo, visto: bool, fim: datetime | None}`, com campos compatíveis com `Event.to_payload()` para um webhook futuro. `firewall_mudo` recebe `fim` quando chega um evento.
  - `store.inserir_alertas_fw`, `store.ultimos_alertas_fw(db, fw_id) -> dict[str, datetime]`, `store.listar_alertas_fw(db, fw_id, abertos: bool) -> list[dict]`, `store.marcar_visto(db, fw_id, alerta_id) -> bool`, `store.fechar_mudo(db, fw_id, quando)`, `store.contar_alertas_abertos(db) -> int` (não vistos e sem `fim`).
  - `worker.run_alertas_fw(db, settings, now)`: a cada ciclo (`interval_s`), lê `eventos_fw` desde o cursor salvo em `firewalls.avaliado_ate`, avalia, grava e avança o cursor. O `detalhe` é montado com o nome do aparelho (`apelido` ou `fabricante · ip`). Exemplo: `"DVR recepção (Hikvision · 192.168.88.52) contatou botnet em 203.0.113.9"`.
  - API: `GET /api/firewalls/{id}/alertas?abertos=1`, `POST /api/firewalls/{id}/alertas/{alerta_id}/visto` (204), `GET /api/firewalls/{id}/eventos?tipo=&ip=&limite=100` (mais recentes primeiro, com `nome` do aparelho), `alertas_abertos` no GET do firewall e `alertas_fw: int` no `GET /api/status`.

- [ ] **Step 1: Testes que falham** (`test_alertas_fw.py`, puro)
  - `test_botnet_gera_um_por_aparelho`: dois eventos de botnet do `.52` e um do `.31` → 2 alertas.
  - `test_dedupe_6h` (Review Focus 5): `ultimos = {"botnet:192.168.88.52": agora - 5h}` → nada; com `agora - 7h` → 1.
  - `test_ips_entrada_nao_alerta_um_a_um`: 3 IPS de entrada e `contagem_7d=700` → nada.
  - `test_surto`: IPS de entrada em 24 h acima do limiar → 1 `surto_ataques`.
  - `test_forca_bruta_10_em_10min`: 10 falhas em 9 min → 1; 9 falhas → 0.
  - `test_admin_externo_sempre`: dois logins de fora → 2 alertas.
  - `test_vpn_login_estranho`: login de VPN de IP com país `US` → 1; de `BR` às 14h → 0; de `BR` às 3h BRT → 1.
  - `test_tunel_caiu_por_peer`: dois peers caindo → 2 alertas; o mesmo peer de novo em 20 min → nada.
  - `test_mudo_sem_nunca_receber` (Review Focus 4): `ultimo_evento=None` e `cadastro_em = agora - 31min` → `firewall_mudo`; com 29 min → nada.
- [ ] **Step 2: Testes que falham** (worker e API)
  - `test_dedupe_sobrevive_reinicio` (Review Focus 5): `run_alertas_fw` duas vezes com o mesmo evento novo entre elas → 1 alerta no Mongo.
  - `test_aparelho_novo_alerta_uma_vez`: `novos_pendentes = [mac]` → 1 alerta `aparelho_novo` com fabricante e IP no `detalhe`; segunda rodada → nada.
  - `test_mudo_fecha_com_evento`: abre `firewall_mudo`, insere evento, roda → o alerta tem `fim`.
  - `test_status_conta_alertas_fw`: 2 abertos e 1 visto → `alertas_fw == 2`.
  - `test_visto_404` e `test_eventos_filtra_por_tipo_e_ip`.
- [ ] **Step 3:** Rodar → falham.
- [ ] **Step 4:** Implementar. `run_alertas_fw` entra em `main` logo depois do `run_cycle`, em try/except próprio.
- [ ] **Step 5:** Suite inteira verde.
- [ ] **Step 6:** Commit `feat(firewall): alertas de seguranca no painel`.

### Task 7: Saúde, interfaces, banda e túneis por SNMP

**Files:**
- Create: `backend/nodebeat/fw_snmp.py`, `backend/tests/test_fw_snmp.py`
- Modify: `backend/nodebeat/worker.py`, `backend/nodebeat/alertas_fw.py`, `backend/nodebeat/store.py`, `backend/nodebeat/api.py`

**Interfaces:**
- Consumes: `snmp.get`/`snmp.walk`; community decifrada (Task 5); `store.inserir_alertas_fw` (Task 6).
- Produces:
  - `fw_snmp.OIDS`:
    - CPU `1.3.6.1.4.1.8741.1.3.1.3.0`, RAM `1.3.6.1.4.1.8741.1.3.1.4.0`, conexões atuais `1.3.6.1.4.1.8741.1.3.1.2.0` e máximo `1.3.6.1.4.1.8741.1.3.1.1.0` (MIB SonicWall);
    - `ifName` `1.3.6.1.2.1.31.1.1.1.1`, `ifOperStatus` `1.3.6.1.2.1.2.2.1.8`, `ifHCInOctets` `1.3.6.1.2.1.31.1.1.1.6`, `ifHCOutOctets` `1.3.6.1.2.1.31.1.1.1.10`;
    - tabela de SAs `1.3.6.1.4.1.8741.1.3.2.1.1.1`.
    - **Confirmar cada OID com um walk no SonicWall real antes de fechar** e anotar no commit. O que não responder vira `None` na tela, sem erro.
  - `fw_snmp.ler(ip, community, get=snmp.get, walk=snmp.walk) -> dict` → `{cpu, ram, conexoes, conexoes_max, interfaces: [{nome, up, rx_bytes, tx_bytes}], tuneis: [{peer, nome}]}`.
  - Mongo `fw_amostras` (TTL 30 dias), uma por leitura: `{fw_id, em, cpu, ram, conexoes, interfaces}`. A banda é a diferença de bytes entre duas amostras; um contador que voltou para trás indica reinício, e o ponto é descartado.
  - `alertas_fw.avaliar_saude(amostras: list[dict], agora) -> list[dict]`:
    - `cpu_alta`: CPU ≥ 90% em todas as amostras dos últimos 10 min; dedupe 1 h.
    - `conexoes_surto`: conexões acima de 3x a média das amostras da mesma hora nos 7 dias anteriores, com pelo menos 3 dias de histórico; dedupe 6 h.
    - Um túnel que some da tabela de SAs entre duas leituras gera `tunel_caiu`, com a mesma chave da Task 6 e sem duplicar.
  - `worker.run_fw_snmp(db, r, settings, now)`, a cada 60 s (`mapa_s`), em try/except próprio.
  - API: `GET /api/firewalls/{id}/saude?horas=24` → `{atual: {...}, serie: [{em, cpu, ram, conexoes}], interfaces: [{nome, up, serie: [{em, rx_bps, tx_bps}]}], tuneis: [...]}`.

- [ ] **Step 1: Testes que falham**
  - `test_ler_monta_dict` com `get`/`walk` falsos; OID sem resposta → campo `None`.
  - `test_banda_descarta_contador_zerado`: amostras de 1000 → 5000 → 200 bytes → só um ponto de banda.
  - `test_cpu_alta_10min`: 20 amostras de 95% → 1 alerta; uma de 80% no meio → nada.
  - `test_conexoes_surto_precisa_historico`: só 2 dias de histórico → nada; 7 dias com média 1000 e atual 3500 → 1.
  - `test_tunel_some_da_tabela`: peer presente e depois ausente → 1 `tunel_caiu`; se o syslog já abriu o alerta para o mesmo peer → nada.
- [ ] **Step 2:** Rodar → falham.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Suite inteira verde.
- [ ] **Step 5:** Commit `feat(firewall): saude, interfaces, banda e tuneis por SNMP`.

### Task 8: API opcional do SonicOS (VPN conectada, licenças, firmware)

**Files:**
- Create: `backend/nodebeat/sonicos_api.py`, `backend/tests/test_sonicos_api.py`
- Modify: `backend/nodebeat/api.py` (`FirewallIn` ganha `api_usuario` e `api_senha`), `backend/nodebeat/store.py`, `backend/nodebeat/worker.py`, `backend/nodebeat/alertas_fw.py`

**Interfaces:**
- Produces:
  - Cadastro: `api_usuario: str = ""` e `api_senha: str = ""`. A senha fica cifrada em `api_senha_cifrada`; vazia no PUT mantém a atual, e `remover_api: bool` apaga. A URL é `https://<ip>/api/sonicos`.
  - `sonicos_api.Sessao(ip, usuario, senha, client: httpx.AsyncClient)` com:
    - `async entrar()` e `async sair()`: autenticação Basic (`POST /auth`), com `sair()` sempre no `finally`;
    - `async usuarios_vpn() -> list[{usuario, ip, desde}]`;
    - `async licencas() -> list[{servico, vence_em: date | None}]`;
    - `async versao() -> str | None`.
    - Os caminhos exatos de cada recurso são confirmados no SonicWall real (versão anotada na Task 3) e ficam em constantes no topo do módulo.
  - Erro de rede, ou 401/403/404 em `/auth` → `ApiIndisponivel(motivo)`. O worker grava em `fw:api:<id>` o valor `"ok"` ou o motivo, e segue.
  - `worker.run_fw_api(db, r, settings, now)`:
    - usuários de VPN a cada 5 min, em Redis `fw:vpn:<id>`, com o país por `geoip.pais`;
    - licenças e versão uma vez por dia, em Mongo `firewalls.licencas` e `firewalls.versao`.
  - `alertas_fw.licencas_vencendo(licencas, hoje) -> list[dict]`: `licenca_vencendo` quando faltam 30 dias ou menos; dedupe de 7 dias por serviço.
  - API: `GET /api/firewalls/{id}` ganha `api: "ok" | <motivo> | null`, `versao` e `licencas`; `GET /api/firewalls/{id}/vpn` → usuários conectados.

- [ ] **Step 1: Testes que falham** (`httpx.MockTransport`)
  - `test_sessao_sempre_sai`: erro no meio de `licencas()` → o logout é chamado mesmo assim.
  - `test_401_vira_indisponivel`: `/auth` responde 401 → `ApiIndisponivel("Login recusado")`; o worker grava o motivo e não levanta exceção.
  - `test_sem_api_cadastrada_nao_chama`: firewall sem `api_usuario` → nenhuma requisição, e `api` vem null.
  - `test_licenca_vencendo_30d`: vence em 29 dias → 1; em 31 → 0; a mesma licença no dia seguinte → nada.
  - `test_get_nunca_devolve_senha_api`.
- [ ] **Step 2:** Rodar → falham.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Suite inteira verde.
- [ ] **Step 5:** Commit `feat(firewall): API opcional do SonicOS (VPN, licencas, firmware)`.

### Task 9: Tela Firewall (front)

**Files:**
- Create: `frontend/lib/screens/firewall.dart`, `frontend/test/firewall_test.dart`
- Modify: `frontend/lib/api/client.dart`, `frontend/lib/screens/dashboard.dart` (troca o texto fixo da linha ~338), `frontend/lib/widgets/shell.dart`

**Interfaces:**
- Consumes: as rotas das Tasks 1, 5 e 6.
- Produces:
  - `client.dart`: modelos `Firewall`, `Aparelho`, `EventoFw`, `AlertaFw`, `SaudeFw` e `UsuarioVpn` (`fromJson`), mais os métodos `firewalls()`, `criarFirewall(nome, ip, {community})`, `editarFirewall(id, {...})`, `apagarFirewall(id)`, `aparelhos(fwId)`, `apelidar(fwId, mac, String? apelido)`, `eventosFw(fwId, {tipo, ip})`, `alertasFw(fwId)`, `marcarVisto(fwId, alertaId)`, `saudeFw(fwId)` e `vpnFw(fwId)`. `StatusData` ganha `alertasFw` (padrão 0 se ausente).
  - `shell.dart`: `final alertasFirewall = ValueNotifier<int>(0);`, e o item `firewall` da barra lateral mostra um `Badge` com o número quando ele for maior que zero. O `dashboard.dart` atualiza o valor a cada `status()`.
  - `FirewallTab(api: Api)`:
    - **sem firewall:** formulário de cadastro (nome, IP, community) e o cartão "Como configurar o SonicWall", com o mesmo texto do README da Task 3;
    - **com firewall**, de cima para baixo:
      - faixa de status: "recebendo há X min" / "sem eventos há X min" em vermelho a partir de 30, "SNMP ok/sem resposta" e editar;
      - alertas abertos, cada um com o botão "Visto";
      - saúde (CPU, memória e conexões, com gráfico de 24 h), interfaces com banda, túneis VPN ativos e usuários de VPN conectados (país e desde quando);
      - licenças e versão do firmware, ou "API indisponível" com o motivo;
      - aparelhos, com busca, apelido editável, contagem de 24 h e marca "novo" nos que entraram nas últimas 24 h;
      - últimos eventos, com filtro por tipo e por aparelho.
    - Atualiza a cada 15 s, como o detalhe da MK.

- [ ] **Step 1: Testes que falham** (`firewall_test.dart`, `http/testing` como em `switches_test.dart`)
  - `sem firewall mostra cadastro e passos`: `GET /firewalls` → `[]` → acha "Como configurar o SonicWall" e o botão "Salvar".
  - `mostra alertas e marca visto`: um alerta aberto → toque em "Visto" → `POST .../visto` enviado e o alerta some.
  - `apelido salva por PUT`: editar "DVR recepção" → `PUT .../aparelhos/aa:bb:cc:01:02:03` com `{"apelido": "DVR recepção"}`.
  - `badge na barra lateral`: `alertasFirewall.value = 3` → o texto `3` aparece no item Firewall.
  - `api indisponível`: `api: "Login recusado"` → o bloco de licenças mostra "API indisponível: Login recusado" e o resto da tela carrega.
  - `mudo em vermelho`: `ultimo_evento` há 45 min → "sem eventos há 45 min".
  - Os dois temas renderizam sem overflow (padrão de `switches_test.dart`).
- [ ] **Step 2:** `cd frontend && flutter test test/firewall_test.dart` → falham.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `flutter test` e `flutter analyze` verdes.
- [ ] **Step 5:** Commit `feat(front): aba Firewall com aparelhos, eventos e alertas`.

### Task 10: Deploy e conferência (com o dono)

- [ ] **Step 1:** Grep de dados reais no diff do ramo (IPs da sede, `sn=` real, nomes de pessoas) → nada.
- [ ] **Step 2:** Pedir aprovação; deploy no CT 119 com `NODEBEAT_FW_CAPTURA` removido do `.env`; `up -d --build api web worker syslog`.
- [ ] **Step 3:** Conferir no painel:
  - a aba Firewall mostra "recebendo";
  - "SNMP ok";
  - a lista de aparelhos tem mais de 0 itens;
  - os eventos chegam.
  - No Mongo, `db.eventos_fw.find({bruto: {$ne: null}})` com eventos novos → 0.
- [ ] **Step 4:** Conferir saúde, banda, túneis (os das MKs aparecem) e, com a API ligada, licenças, versão e usuários de VPN. O painel web do SonicWall continua logado durante as consultas da API.
- [ ] **Step 5:** Teste de mudo: desligar o syslog no SonicWall por 35 min (com o dono), ver o alerta `firewall_mudo` e o badge; religar → o alerta fecha.
