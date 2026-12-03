# Portas de entrada do firewall: plano de implementação

> **Para agentes:** sub-skill obrigatória: superpowers:subagent-driven-development (recomendada) ou superpowers:executing-plans, para implementar o plano tarefa por tarefa. Os passos usam caixas de seleção (`- [ ]`).

**Objetivo:** mostrar na aba Firewall o que entra pela internet na sede. Para cada porta: as conexões que completaram, as tentativas sem resposta, os bloqueios, o destino interno, a regra, a origem e o detalhe por IP externo.

**Arquitetura:**
- O receptor de syslog lê só as linhas de entrada do SonicWall (`srcZone=WAN`, `m` 537/1198/1200).
- Ele soma por chave na memória e grava a soma de cada minuto em `entradas_fw`, que guarda 7 dias.
- A API agrega no Mongo.
- A aba Firewall ganha o card "Portas de entrada".
- O tradutor das regras da API do SonicOS fica pronto para a segunda etapa.

**Tecnologias:** Python 3.14 (FastAPI, motor, pytest em `backend/.venv`), Flutter web (`flutter_test`), Trade UI.

**Desenho:** `docs/superpowers/specs/2026-12-03-firewall-portas-entrada-design.md`

## Restrições globais

- **Idioma e visual:** pt-BR; Trade UI só com tokens; os dois temas.
- **O receptor não pode bloquear:**
  - por linha, só o filtro em bytes;
  - interpretação completa só das linhas de entrada;
  - um `Counter`.
- **Teto:** 5.000 chaves por minuto. O excesso vai para `descartes["entrada_teto", ""]`.
- **Guarda:** `entradas_fw` com TTL `NODEBEAT_ENTRADAS_DIAS`, padrão 7. A tela usa de 1 h a 168 h; o padrão é 24.
- **Resultados:** `conectou` (537 com `rpkt` > 0), `sem_resposta` (537 sem resposta), `bloqueado` (1198/1200).
- **Bloqueio contado uma vez:** um 537 `sem_resposta` cujo `(ip_externo, src_porta)` teve bloqueio nos últimos 60 s não conta.
- **Nome da regra:** sem o sufixo `_<número>` (`"RECPÇÃO DE ALARMES_256"` → `"RECPÇÃO DE ALARMES"`).
- **IP externo:** só IP público (`is_global`).
- **Segredos:** nunca no código nem no git. Nos testes, IPs públicos de documentação (203.0.113.x, 198.51.100.x, 192.0.2.x).
- **Comandos:**
  - backend: `cd backend && .venv/Scripts/python -m pytest -q`;
  - frontend: `cd frontend && flutter test` e `flutter analyze`.

## Foco da revisão

- **Linha cortada ou estranha** (sem `natDst`, `proto` sem barra, `rpkt` ausente, `rule` ausente): o tradutor devolve um valor coerente ou `None`, nunca levanta. Teste na Task 1.
- **Destino é o próprio SonicWall** (sem `natDst`, `dst` público, porta 4433 da VPN): aparece como "o próprio SonicWall", não como IP interno. Teste nas Tasks 1 (`ip_publico == ip_interno`) e 5.
- **Rajada de varredura** com milhares de IPs num minuto: o teto segura a memória e conta o descarte, e o dicionário de bloqueios recentes também tem teto. Teste na Task 2.
- **Bloqueio que chega depois do 537:** vira 1 sem resposta + 1 bloqueio, sem erro. Teste na Task 2 (documenta o limite).
- **Janela de 7 dias com muitos registros:** a API devolve no máximo 500 origens por porta, e o país só é calculado para os IPs devolvidos. Teste na Task 3.

---

### Task 1: tradutor `sonicwall.entrada()`

**Arquivos:**
- Alterar: `backend/nodebeat/sonicwall.py`
- Testes: `backend/tests/test_sonicwall.py`

**Interfaces:**
- Produz: `entrada(dado: bytes) -> dict | None` com as chaves:
  - `proto` (str, `"tcp"` ou `"udp"`);
  - `porta` (int);
  - `ip_publico` (str);
  - `ip_interno` (str);
  - `porta_interna` (int | None);
  - `ip_externo` (str);
  - `src_porta` (int | None);
  - `regra` (str | None);
  - `resultado` (str);
  - `bytes` (int).
- Produz também `ENTRADA = frozenset({537, 1198, 1200})`.

- [ ] **Passo 1: escrever os testes que falham**, com linhas no formato real da amostra de 03/12 e IPs trocados por IPs de documentação:

```python
FECHOU_OK = (b'<134>  id=firewall sn=X time="2026-12-03 14:00:49" fw=203.0.113.150 pri=6 c=1024 gcat=6 m=537 '
             b'msg="Connection Closed" src=198.51.100.242:4039:X1 srcZone=WAN natSrc=198.51.100.242:4039 '
             b'dstMac=ec:eb:b8:98:5c:1c dst=192.168.1.104:9009:X0 dstZone=LAN natDst=203.0.113.150:9009 '
             b'proto=tcp/9009 sent=277 rcvd=184 spkt=6 rpkt=4 cdur=3066 rule="RECPÇÃO DE ALARMES" n=1 fw_action="NA"')
FECHOU_SEM = (b'<134>  id=firewall m=537 msg="Connection Closed" src=198.51.100.7:21569:X2-V200 srcZone=WAN '
              b'dst=192.168.1.104:2039:X0 dstZone=LAN natDst=203.0.113.123:2039 proto=tcp/2039 sent=44 spkt=1 '
              b'rule="RECPÇÃO DE ALARMES" fw_action="NA"')
GEO = (b'<129>  id=firewall m=1198 src=198.51.100.7:21569:X2-V200 srcZone=WAN dst=192.168.1.104:2039:X0 '
       b'dstZone=LAN natDst=203.0.113.123:2039 proto=tcp/2039 rcvd=44 rule="RECPÇÃO DE ALARMES_256" '
       b'msg="Initiator from country blocked: Initiator IP:198.51.100.7 Country Name:Chile" fw_action="drop"')
BOTNET_FW = (b'<129>  id=firewall m=1200 src=192.0.2.31:32012:X2-V200 srcZone=WAN dst=203.0.113.123:4433:X2-V200 '
             b'dstZone=WAN proto=tcp/4433 rcvd=60 rule="Default Access Rule_271" fw_action="drop"')

def test_entrada_conectou():
    e = sonicwall.entrada(FECHOU_OK)
    assert e == {"proto": "tcp", "porta": 9009, "ip_publico": "203.0.113.150", "ip_interno": "192.168.1.104",
                 "porta_interna": 9009, "ip_externo": "198.51.100.242", "src_porta": 4039,
                 "regra": "RECPÇÃO DE ALARMES", "resultado": "conectou", "bytes": 461}

def test_entrada_sem_resposta_e_bloqueio():
    assert sonicwall.entrada(FECHOU_SEM)["resultado"] == "sem_resposta"
    g = sonicwall.entrada(GEO)
    assert (g["resultado"], g["regra"], g["porta"], g["bytes"]) == ("bloqueado", "RECPÇÃO DE ALARMES", 2039, 44)

def test_entrada_para_o_proprio_firewall():
    b = sonicwall.entrada(BOTNET_FW)
    assert (b["ip_publico"], b["ip_interno"], b["porta"]) == ("203.0.113.123", "203.0.113.123", 4433)

def test_entrada_ignora_o_resto():
    assert sonicwall.entrada(FECHOU_OK.replace(b"srcZone=WAN", b"srcZone=LAN")) is None
    assert sonicwall.entrada(FECHOU_OK.replace(b"m=537", b"m=98")) is None
    assert sonicwall.entrada(FECHOU_OK.replace(b"198.51.100.242", b"10.0.0.5")) is None  # origem privada
    assert sonicwall.entrada(b"") is None
    assert sonicwall.entrada(b"\xff m=537 srcZone=WAN proto=lixo src=::: dst=") is None
```

- [ ] **Passo 2:** rodar `.venv/Scripts/python -m pytest -q tests/test_sonicwall.py -k entrada`. Esperado: FAIL (`entrada` não existe).
- [ ] **Passo 3: implementar `entrada(dado: bytes) -> dict | None` em `sonicwall.py`.**
  - Filtro em bytes antes de `parse()`: `codigo(dado) in ENTRADA and b"srcZone=WAN" in dado[:MAX_LINHA]`.
  - Reusar `parse()`, `endereco()` e `_int()`.
  - `porta` e `ip_publico` vêm de `natDst`; sem `natDst`, de `dst`.
  - `proto`: o que vem antes da `/` em `proto=`.
  - Regra: `re.sub(r"_\d+$", "", rule)`.
  - `bytes` = `sent` + `rcvd`, com ausente valendo 0.
  - Qualquer campo obrigatório ausente ou inválido (porta, IPs) devolve `None`.
- [ ] **Passo 4:** rodar os testes da Task 1. Esperado: PASS.
- [ ] **Passo 5: commit** `feat(firewall): tradutor das linhas de entrada do SonicWall`.

### Task 2: soma no receptor e gravação por minuto

**Arquivos:**
- Alterar: `backend/nodebeat/syslog.py`, `backend/nodebeat/store.py`, `backend/nodebeat/config.py`
- Testes: `backend/tests/test_syslog.py`

**Interfaces:**
- Consome: `sonicwall.entrada`, `sonicwall.ENTRADA`.
- Produz:
  - `Receptor.entradas_n: Counter` e `Receptor.entradas_bytes: Counter`, com a mesma chave `(fw_id, proto, porta, ip_publico, ip_interno, porta_interna, ip_externo, regra, resultado)`;
  - `async gravar_entradas(db, rec: Receptor, intervalo_s: float = 60.0) -> None`. Troca os dois `Counter` por novos e grava em `entradas_fw` docs `{fw_id, quando, proto, porta, ip_publico, ip_interno, porta_interna, ip_externo, regra, resultado, n, bytes}`;
  - `store.garantir_indices_entradas(db, dias: int)`: TTL em `quando` e índice `(fw_id, quando)`;
  - `store.inserir_entradas_fw(db, docs)`;
  - `Settings.entradas_dias: int = 7`, lido de `NODEBEAT_ENTRADAS_DIAS`.

- [ ] **Passo 1: escrever os testes que falham** em `test_syslog.py`, com as linhas da Task 1 e o receptor mapeando `"10.0.0.1": "fw:f1"`:
  - `test_entrada_soma_por_chave`: dois `FECHOU_OK` geram `rec.entradas_n[chave] == 2` e `rec.entradas_bytes[chave] == 922`, e nada vai para `rec.fila`.
  - `test_entrada_bloqueio_nao_conta_duas_vezes`: `GEO` seguido de `FECHOU_SEM`, do mesmo `src` 198.51.100.7:21569, dá só `bloqueado == 1` e `sem_resposta == 0`. O `rec.sonicwall` (TV) continua recebendo o GEO.
  - `test_entrada_bloqueio_depois_do_537`: `FECHOU_SEM` antes de `GEO` dá `sem_resposta == 1` e `bloqueado == 1`. O teste documenta o limite.
  - `test_entrada_lembra_bloqueio_so_60s`: com relógio falso, se o 537 chega 61 s depois do GEO, conta como `sem_resposta`.
  - `test_entrada_teto`: com `MAX_CHAVES_ENTRADA = 3` via monkeypatch, 5 IPs externos distintos dão `len(rec.entradas_n) == 3` e `rec.descartes["entrada_teto", ""] == 2`. O dicionário de bloqueios recentes também tem teto: 20.000 entradas, e as mais antigas saem primeiro.
  - `test_gravar_entradas_lote(db)`: um ciclo com `intervalo_s=0` grava os docs com `n`/`bytes` e zera a soma. Seguir o molde de `test_gravar_sonicwall_lote`.
- [ ] **Passo 2:** rodar `-k entrada`. Esperado: FAIL.
- [ ] **Passo 3: implementar.**
  - No `datagram_received`, ramo `fw:`, chamar `sonicwall.entrada` antes do `if m in AGREGADOS or ... RUIDO`. A soma da TV (`rec.sonicwall`) continua igual.
  - Bloqueios recentes: um `dict[(ip, src_porta)] -> instante` com `rec.relogio()`, teto de 20.000; quando passa do teto, sai o mais antigo.
  - Criar `gravar_entradas` no molde de `gravar_sonicwall` e incluir no `main()`, com `garantir_indices_entradas(db, s.entradas_dias)`.
  - `MAX_CHAVES_ENTRADA = 5000`.
- [ ] **Passo 4:** rodar `tests/test_syslog.py` e `tests/test_sonicwall.py`, depois a suíte toda. Esperado: PASS.
- [ ] **Passo 5: commit** `feat(firewall): receptor soma as entradas do SonicWall por minuto`.

### Task 3: API de portas e de origens

**Arquivos:**
- Alterar: `backend/nodebeat/store.py`, `backend/nodebeat/api.py`
- Testes: `backend/tests/test_api_firewalls.py`

**Interfaces:**
- Consome: a coleção `entradas_fw` (Task 2) e `firewalls.regras_entrada` (Task 4; ausente equivale a `[]`).
- Produz:
  - **`GET /api/firewalls/{id}/portas?horas=24`** (`horas` de 1 a 168):
    ```json
    {"resumo": {"portas": int, "conectou": int, "sem_resposta": int, "bloqueado": int, "origens": int},
     "portas": [{"proto": str, "porta": int,
                 "destinos": [{"ip_interno": str, "porta_interna": int|null, "regra": str|null, "proprio_fw": bool}],
                 "conectou": int, "sem_resposta": int, "bloqueado": int, "bytes": int,
                 "origens": int, "paises": [str], "liberado_para": [str]|null}]}
    ```
    - Ordem: `conectou + sem_resposta + bloqueado`, do maior para o menor.
    - `paises`: os 3 códigos ISO com mais origens.
    - `proprio_fw`: `ip_interno == ip_publico` ou `ip_interno` em `settings.ips_publicos_sede`.
    - `liberado_para`: `null` enquanto não houver regras lidas da API.
  - **`GET /api/firewalls/{id}/portas/{proto}/{porta}?horas=24`**: `[{ip_externo, pais, conectou, sem_resposta, bloqueado, ultimo}]`. No máximo 500; os mais ativos primeiro; `ultimo` em ISO UTC.
  - `store.somar_portas(db, fw_id, desde) -> list[dict]` e `store.origens_porta(db, fw_id, proto, porta, desde, limite=500) -> list[dict]`, as duas com `$match` e `$group` no Mongo.
  - O endpoint `DELETE /firewalls/{id}` também apaga `entradas_fw` do firewall, em `store.apagar_dados_fw`.

- [ ] **Passo 1: escrever os testes que falham** em `test_api_firewalls.py`, inserindo docs direto em `db.entradas_fw`:
  - `test_portas_resumo_e_ordem`:
    - tcp/9009 com conectou 30 (2 IPs), sem_resposta 0 e bloqueado 50 (3 IPs);
    - tcp/8811 com conectou 45 (1 IP);
    - um doc de 30 h atrás, que fica fora.
    - Confere: `[p["porta"] for p in portas] == [9009, 8811]`, `resumo == {"portas": 2, "conectou": 75, "sem_resposta": 0, "bloqueado": 50, "origens": 6}`, os `destinos` da 9009 e `liberado_para is None`.
  - `test_portas_proprio_firewall`: um doc com `ip_interno == ip_publico` dá `destinos[0]["proprio_fw"] is True`.
  - `test_origens_da_porta`: soma por IP; `ultimo` é o `quando` mais recente; `?horas=169` dá 422; um firewall de outro `fw_id` não aparece.
  - `test_origens_limite_500`: 501 IPs dão `len == 500`.
- [ ] **Passo 2:** rodar `-k "portas or origens"`. Esperado: FAIL (404).
- [ ] **Passo 3: implementar** as funções do store e os dois endpoints, no molde de `saude_fw`. O país vem de `geoip.pais(ip)`, só para as origens devolvidas e para a contagem dos `paises`. Para o top 3, quem implementa pode limitar aos IPs da agregação.
- [ ] **Passo 4:** rodar a suíte toda do backend. Esperado: PASS.
- [ ] **Passo 5: commit** `feat(firewall): API de portas de entrada e origens`.

### Task 4: preparo para as regras da API do SonicOS

**Arquivos:**
- Alterar: `backend/nodebeat/sonicos_api.py`, `backend/nodebeat/api.py` (preencher `liberado_para`)
- Testes: `backend/tests/test_sonicos_api.py`, `backend/tests/test_api_firewalls.py`

**Interfaces:**
- Produz:
  - `sonicos_api.regras_entrada(dados) -> list[dict]` com `[{"nome": str, "origens": list[str] | None}]`. `None` quer dizer "qualquer origem"; a lista traz os endereços ou nomes de objeto.
  - `Sessao.regras_entrada() -> list[dict]`, que lê `CAMINHOS["regras"] = "/api/sonicos/access-rules/ipv4"`, com comentário `# shortcut: caminho e formato pela documentação do SonicOS 7; conferir quando o login da API funcionar`.
  - Na API de portas, `liberado_para` de cada porta é a união das `origens` das regras cujo `nome` sem sufixo bate com algum `destinos[].regra`. `["qualquer"]` quando a origem é qualquer uma; `null` quando `firewalls.regras_entrada` não existe.
- **Fora desta task:** a chamada no worker. O login está recusado; isso fica para a segunda etapa, anotado no registro de progresso.

- [ ] **Passo 1: escrever os testes que falham.**
  - `test_regras_entrada_traduz`: com `{"access_rules": [{"ipv4": {"name": "My Rule", "from": "WAN", "to": "LAN", "source": {"address": {"host": "198.51.100.9"}}}}, {"ipv4": {"name": "RECPÇÃO DE ALARMES", "from": "WAN", "source": {"address": {"any": True}}}}, {"ipv4": {"name": "Saída", "from": "LAN", "source": {"address": {"any": True}}}}]}`, devolve `[{"nome": "My Rule", "origens": ["198.51.100.9"]}, {"nome": "RECPÇÃO DE ALARMES", "origens": None}]` (só regras com `from == "WAN"`).
  - Formatos estranhos (lista vazia, `source` ausente, `address` com `name` ou `group`) não levantam; `name`/`group` viram o nome do objeto.
  - Em `test_api_firewalls.py`, `test_portas_liberado_para`: com `firewalls.regras_entrada` preenchido como acima, tcp/8811 da regra "My Rule" dá `liberado_para == ["198.51.100.9"]` e tcp/9009 dá `["qualquer"]`.
- [ ] **Passo 2:** rodar. Esperado: FAIL.
- [ ] **Passo 3: implementar** o tradutor puro e o `Sessao.regras_entrada`, reusando `_lista` e `_campo`, e preencher `liberado_para`.
- [ ] **Passo 4:** rodar a suíte toda. Esperado: PASS.
- [ ] **Passo 5: commit** `feat(firewall): tradutor das regras de entrada da API do SonicOS (preparo)`.

### Task 5: card "Portas de entrada" na aba Firewall

**Arquivos:**
- Alterar: `frontend/lib/api/client.dart`, `frontend/lib/screens/firewall.dart`
- Criar: `frontend/lib/widgets/portas_entrada.dart`
- Testes: `frontend/test/portas_entrada_test.dart`; ajuste do mock em `frontend/test/firewall_test.dart`

**Interfaces:**
- Consome: os dois endpoints da Task 3.
- Produz:
  - `ApiClient.portasFw(String fwId, {int horas = 24}) -> Future<PortasFw>`;
  - `ApiClient.origensPorta(String fwId, String proto, int porta, {int horas = 24}) -> Future<List<OrigemPorta>>`;
  - os modelos `PortasFw` (`resumo`, `portas`), `PortaEntrada` e `OrigemPorta`, com os nomes dos campos em camelCase;
  - o widget `PortasEntradaCard({required ApiClient api, required String fwId})`, que busca os próprios dados quando é aberto pela primeira vez e quando muda o período.
- **Layout:**
  - `TradeCard(titulo: 'Portas de entrada', recolhivel: true)`, com o resumo `Selo('N portas')` depois da primeira leitura;
  - corpo: `AbasPilula(['24 h', '7 dias'])`, depois `Grade(minLargura: 160, alturaIgual: true)` com 4 `Indicador` ("Portas", "Conectou", "Sem resposta", "Bloqueado"), depois a tabela no padrão das outras tabelas do projeto, dentro de `Paginado(porPagina: 15)`.
  - Colunas da tabela: Porta (`tcp/9009`, mono), Destino interno (`192.168.1.104:9009` ou "o próprio SonicWall"), Regra, Conectou (`positive`), Sem resp., Bloqueado (`negative` quando > 0), Origens, Países, Liberado para.
  - "Liberado para" mostra "—" com tooltip "sem leitura da API" quando `null`, e "qualquer" ou os IPs quando há valor.
  - Tocar numa linha abre um `Dialog` com as origens daquela porta (IP, país com `Bandeira` se existir, conectou, sem resposta, bloqueado, último), também paginado.
  - Números com `tabular-nums` (`dataStyle`).
- **Lugar na tela:** em `firewall.dart`, o card entra entre `_destaques` e `DuasColunas`, com o `SizedBox(height: t.space4)` igual.

- [ ] **Passo 1: escrever os testes que falham** em `portas_entrada_test.dart`, com `MockClient` devolvendo o JSON da Task 3:
  - `começa fechado e abre com indicadores e tabela`: fechado, nenhuma chamada; aberto, aparecem `tcp/9009`, `192.168.1.104:9009` e "RECPÇÃO DE ALARMES", e o indicador "Bloqueado" mostra `50`.
  - `próprio firewall e liberado para`: a linha com `proprio_fw` mostra "o próprio SonicWall"; `liberado_para: null` mostra "—"; `["198.51.100.9"]` mostra o IP.
  - `7 dias refaz a busca com horas=168`.
  - `tocar na porta abre as origens`: a chamada a `/portas/tcp/9009` e o diálogo mostra `198.51.100.242`.
  - `tema escuro sem exceção` e `360 px sem overflow`: a tabela rola na horizontal dentro do card.
  - No `firewall_test.dart`, o mock responde `/portas` com um resumo vazio, e o teste existente "alertas começam fechados" continua passando. Acrescentar a conferência de que `find.text('Portas de entrada')` aparece.
- [ ] **Passo 2:** rodar `flutter test test/portas_entrada_test.dart`. Esperado: FAIL.
- [ ] **Passo 3: implementar** os modelos, as chamadas, o widget e a inclusão na aba.
- [ ] **Passo 4:** rodar `flutter analyze` e `flutter test`. Esperado: sem problemas e tudo verde.
- [ ] **Passo 5: commit** `feat(firewall): card de portas de entrada`.

### Task 6: verificação e entrega

- [ ] Rodar as suítes completas de backend e frontend, `flutter analyze` e `flutter build web`.
- [ ] Conferir o card por captura temporária, em claro e escuro, em 1440 px e 360 px. Apagar as capturas depois.
- [ ] Medir a carga em produção, só leitura e depois do deploy autorizado:
  - `descartes` do receptor sem `entrada_teto`;
  - quantos docs `entradas_fw` foram gravados por minuto (a amostra de 03/12 deu cerca de 109);
  - tempo de resposta de `/portas?horas=168`.
- [ ] **Deploy:** só com o OK do dono, pelo procedimento do CT 119, incluindo o `conntrack` do syslog.
