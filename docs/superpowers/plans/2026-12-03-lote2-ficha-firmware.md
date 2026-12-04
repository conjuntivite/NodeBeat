# Lote 2 — ficha e firmware: plano

> Execução inline (superpowers:executing-plans), com um revisor independente no fim.

**Spec:** `docs/superpowers/specs/2026-12-03-lote2-ficha-firmware-design.md`

**Restrições:**
- Trade UI: tokens, dois temas, números tabulares.
- Textos em pt-BR.
- Backend: `pytest` em `backend/` deve passar.
- Frontend: `flutter test` e `flutter analyze` limpos.

**Foco da revisão:**
1. **Versões fora do padrão:** "7.6", "7.19rc1", "6.49.17", texto vazio, feed com lixo. Nunca pode haver exceção nem selo falso.
2. **MK sem RouterBoard (CHR) ou usuário sem leitura de `/system/routerboard`:** o monitoramento não pode cair; a ficha fica parcial.
3. **MK offline:** a ficha mostra a última leitura conhecida e não some.
4. **SNMP do firewall sem as OIDs da MIB SonicWall:** a saúde continua sendo lida.
5. **Selo da linha 6 contra a 7:** proibido.

### Tarefa 1: `backend/nodebeat/firmware.py`, só lógica pura, mais o ciclo diário no worker

Funções:
- `versao(v) -> tuple[int, ...] | None`: devolve None para rc, beta ou lixo.
- `ultima_do_feed(texto) -> str | None`: lê a 1ª palavra se for uma versão.
- `atualizacao_routeros(atual, ultimas: dict[str, str]) -> str | None`: compara com a última da mesma linha (o 1º número da versão).
- `firmware_novo(atual, upgrade) -> bool`.
- `ficha_descr(descr) -> dict`: devolve fabricante, modelo e firmware.
- `async atualizar_ultimas(r, client, agora)`: roda 1 vez a cada 24 h e guarda em Redis `routeros:ultimas`, com JSON `{"6": "...", "7": "...", "lido_em": ...}`. Falha só gera log e nunca levanta exceção.

Testes: `tests/test_firmware.py`. Commit.

### Tarefa 2: MK

- `routeros.fetch` lê `/system/routerboard/print` dentro de try. Se falhar, segue sem a ficha.
- `Snapshot.rb: dict | None` com modelo, série, firmware e upgrade.
- O worker grava `rb` no state e mantém o anterior quando não houver leitura.
- A API do detalhe da MK expõe `ficha`: modelo, série, firmware, `firmware_novo`, RouterOS e `atualizacao`, esta lida de `routeros:ultimas`.
- Testes nos testes existentes de routeros, worker e api. Commit.

### Tarefa 3: firewall e switch

- `fw_snmp.ler` acrescenta `ficha` (modelo, série, firmware, rom, nome). OID sem resposta vira None.
- O worker grava `fw:ficha:<id>`, e a API dos firewalls expõe `ficha`.
- Equipamento: `_equipamento` lê `sysDescr` depois das portas e grava `ficha` no estado.
- A API do switch expõe `ficha`. Quando houver UniFi, usa modelo e firmware do controlador e o `atualizacao`; senão, usa `ficha_descr`.
- Testes. Commit.

### Tarefa 4: frontend

- Widget `FichaEquipamento(linhas: [(rotulo, valor, selo?)])` em `lib/widgets/ficha.dart`. Linhas com valor nulo não aparecem.
- Modelos `MkDetail`, `Firewall` e `Equipamento` ganham `ficha`.
- Na MK, o bloco fica no `_header`. No firewall, no `_Status`. No switch, num card no topo; o firmware sai do subtítulo.
- Testes de widget: aparecimento do selo e linhas que somem quando o valor é nulo.
- Conferência visual nos dois temas. Commit.

### Fim
Revisor independente, correção do que for Crítico ou Importante, e deploy com o OK do dono.
