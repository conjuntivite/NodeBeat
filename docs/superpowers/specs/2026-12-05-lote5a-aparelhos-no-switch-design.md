# Lote 5a: aparelhos ligados ao switch (design)

Pedido 8 da lista de 03/12 (`docs/2026-12-03-lista-melhorias-original.md`): "card com a lista geral dos IPs, MAC, status, porta e mais algum dado que desejar, como também um campo para filtrar o IP. Tudo isso de acordo com os IPs conectados abaixo deste switch."

## Intenção (palavras do dono, 05/12)

Quem abre o card quer:
1. **Achar em qual porta o equipamento está ligado.**
2. **Saber se existe faixa livre naquele switch.** Combinado: os dois sentidos, **portas livres** (onde ligar um cabo novo) e **IPs livres** na rede do switch (para um equipamento novo sem conflito).
3. **Ver se está dando link ou não.**

Também aprovados por ele (minha recomendação, 05/12):
- **Fabricante pelo MAC.**
- **Aparelho que trocou de porta ou sumiu:** "estava na porta 12, agora na 14"; "não aparece desde ontem".
- **IP repetido:** aviso quando dois MACs usam o mesmo IP.

Ficam para depois: dar nome ao aparelho pelo card e exportar CSV.

## Escopo

- **Dentro:** o card no detalhe de cada switch da aba Switches (`equipamentos` com `tipo="switch"`). Hoje são 3, todos na sede: 2 UniFi (via controlador) e 1 Dell (via SNMP). Um switch de MK entra sozinho se for cadastrado com acesso SNMP de leitura.
- **Fora:** switches de terceiros atrás das MKs (sem acesso SNMP). Para eles vale o mapa da MK, que já existe e mostra a porta **da MK**. Sem alerta por aparelho e sem escrever no switch.

## Abordagens consideradas

- **A. Leitura periódica guardada no banco (escolhida pelo dono).** O worker monta, a cada ciclo, a tabela MAC → porta de cada switch e guarda visto por último e porta anterior. O card só lê do banco. Abre na hora e funciona com o switch fora. É a única que sustenta "trocou de porta", "sumiu" e "IP livre (sem uso visto)".
- **B. Leitura na hora, ao abrir o card.** Mais simples, mas sem memória: perde "trocou/sumiu", o IP livre fica fraco e cada abertura espera o SNMP do Dell.

## Como funciona (decidido)

### Coleta (worker)

- Coleção nova `aparelhos_switch`, uma linha por (`eq_id`, `mac`): `porta`, `porta_anterior`, `trocou_em`, `ip`, `nome`, `fabricante`, `visto_primeiro`, `visto_ultimo`.
- **UniFi:** dentro de `run_unifi`, os `clientes` com fio por porta (`unifi.clientes_com_fio`, que já traz nome, IP, MAC e fabricante) viram linhas da coleção para o equipamento casado.
- **Dell e outros por SNMP:** depois que `_equipamento` (`run_equipamentos`) gravou o estado do switch com leitura de portas certa, numa tarefa à parte com timeout próprio (fora do `TIMEOUT_EQ_S`, para uma leitura lenta nunca cancelar o estado nem o alerta do switch), lê também a tabela de MACs (BRIDGE-MIB/Q-BRIDGE: `switches.FDB`/`QFDB` + `parse_fdb`, o mesmo código dos switches de MK). O IP vem do ARP dos firewalls cadastrados (`store.listar_aparelhos` de cada um, por MAC; hoje só o TZ370, e firewall não tem campo de local) quando `local == "sede"`, e de `inventario_ips` da MK quando o switch é de MK. Fabricante: `aparelhos.fabricante(mac)`.
- **MAC sempre em minúsculas** (`parse_fdb` devolve maiúsculas; UniFi e ARP usam minúsculas).
- **IP guardado é o último conhecido do MAC:** quando o ARP deixa de trazer o IP (o ARP zera o dono antigo quando outro MAC assume), a linha mantém o último IP. É isso que permite ver IP repetido e histórico de uso para o IP livre.
- **Trocou de porta:** se o MAC aparece numa porta diferente da gravada, `porta_anterior` recebe a antiga e `trocou_em` recebe o momento.
- **Limpeza:** linha com `visto_ultimo` há mais de 30 dias é apagada.
- **Porta de ligação a outro switch (uplink):** UniFi marca no próprio dado (`uplink`). No SNMP: **só** a porta onde aparece o MAC de outro switch cadastrado (de qualquer local) ou de um switch UniFi do controlador. Os aparelhos dessas portas **não** viram linhas do card; a porta aparece como "↳ outro switch (N aparelhos)". Porta com vários MACs sem switch cadastrado (switch de mesa, PC + telefone IP) continua listando cada aparelho, porque o objetivo nº 1 é achar a porta; o UniFi já faz assim (o cliente atrás de um switch burro aparece na porta do UniFi).

### Leitura (API)

`GET /api/equipamentos/{id}/aparelhos` devolve:
- `aparelhos`: `ip`, `mac`, `nome` (UniFi, ou o apelido do aparelho no firewall da sede quando existir), `fabricante`, `porta`, `link` da porta (do estado do equipamento: up, velocidade, desde), `visto_ultimo`, `presente` (visto no último ciclo), `porta_anterior`/`trocou_em` (só se trocou nas últimas 24 h).
- `uplinks`: `[{porta, n}]`.
- `ips_repetidos`: IP cujo último IP conhecido é o mesmo em 2+ MACs vistos na última hora (no UniFi também vale; o evento `CLIENT_IP_CONFLICT` do controlador fica de fora).
- `portas_livres`: portas sem link agora **e** sem nenhum MAC visto nos últimos 7 dias.
- `ips_livres`: `{rede, faixas: [{de, ate, n}]}`. A rede é a de `settings.sede_redes` que contém o IP do switch (switch de MK: a rede da MK que contém o IP dele). "Usado" = IP atual no ARP dos firewalls (MAC visto nos últimos 30 dias), último IP conhecido em `aparelhos_switch` (visto nos últimos 30 dias) ou IP no inventário da MK. O ARP só guarda o dono atual de cada IP, então o resultado é um pouco otimista: a ressalva na tela cobre isso. Rede maior que /22: não calcula e diz isso.

- **Nome das portas:** o UniFi usa o índice (`"12"`) e o estado SNMP o ifName (`"0/12"`). `link` e `portas_livres` casam pelo número no fim do nome, como `_unifi_eq` já faz em `api.py`.

### Tela

Card **"Aparelhos"** no detalhe do switch, depois do card Portas:
```
┌─ Aparelhos ──────────────────────────────────────────┐
│ ! 192.168.1.80 em uso por 2 aparelhos                │
│ [ Filtrar por IP, MAC ou nome      ]   48 aparelhos  │
│ 192.168.1.50   DVR recepcao              porta 12  ● │
│ 3c:ef:8c:..  · Hikvision · 100 Mb · era a porta 9    │
│ 192.168.1.61   Intelbras                 porta 14  ○ │
│ 00:1a:2b:..  · sem link há 2 h · visto há 2 h        │
│ ↳ porta 24: outro switch (31 aparelhos)              │
│                                      [ 1 2 3 › ]     │
│ FAIXA LIVRE                                          │
│ Portas: 18, 19, 23                                   │
│ IPs (sem uso visto em 30 dias): .100–.149 (50) · ... │
└──────────────────────────────────────────────────────┘
```
- O filtro casa por parte do IP, do MAC ou do nome. Lista com `Paginado`, duas linhas por aparelho, ordenada por porta.
- Ausentes primeiro em cinza, com "visto há X". Os avisos de IP repetido ficam no topo.
- Trade UI: tokens, dois temas, números tabulares, sem emoji.
- Texto da ressalva junto aos IPs livres: aparelho desligado com IP fixo não aparece, então "livre" quer dizer "sem uso visto".

## Antiobjetivos (falharia mesmo funcionando)

- Escrever qualquer coisa no switch ou no controlador.
- Lista inflada com os aparelhos de outro switch atrás de uma porta.
- Dizer "IP livre" sem a ressalva. Calcular IP livre numa rede enorme travando a API.
- Leitura de MACs do Dell atrasar o ciclo dos equipamentos ou derrubar o alerta do switch: falha na leitura de MACs nunca muda o status do switch.

## Decisões minhas depois da revisão (05/12; marcar para o dono)

- Uplink no SNMP só pela presença de switch cadastrado, não por contagem de MACs.
- Último IP conhecido guardado por MAC, para IP repetido e IP livre.
- "Firewall da sede" = todos os firewalls cadastrados.
- Leitura de MACs do Dell fora do timeout do switch, depois do estado salvo.

## Deixado para quem constrói

- Nomes internos, índices da coleção, formato exato do JSON além do listado.
- Frequência da leitura de MACs no SNMP: no mesmo ciclo das portas, ou a cada 5 min com uma trava no Redis como o retrato do UniFi.
