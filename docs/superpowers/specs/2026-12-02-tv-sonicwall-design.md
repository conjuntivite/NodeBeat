# TV do SonicWall — `https://<domínio>/tv/sonicwall` sem login

Data: 2026-12-02 · Status: aprovado pelo dono (abordagem A)

## Intenção

O NOC quer ver em tempo real, numa TV, os ataques que o SonicWall da sede (TZ370, 192.168.1.1, SonicOS 7.3.4) bloqueia — no mesmo layout e esquema público da `/tv` das MKs (mapa, lista ao vivo, tops de 24 h). É a primeira etapa da integração do SonicWall (depois: SNMP, depois API REST).

## O que o SonicWall manda (amostra real de 2 min, 02/12/2026)

Enhanced Syslog para 192.168.1.253:514, ~610 msg/s:

| m= | msg | 2 min | Destino |
|---|---|---|---|
| 537 / 98 | Connection Closed / Opened | 64.959 | descartar |
| 97 | Web site hit (Content Filter = navegação dos usuários) | 7.890 | descartar |
| 1198 | Initiator from country blocked (Geo-IP) | 565 | TV |
| 1200 | Suspected Botnet initiator blocked | 139 | TV |

Linha: `<PRI>  id=firewall sn=… time="…" fw=… pri=1 c=0 gcat=3 m=1198 … src=<ip>:<porta>:<if> srcZone=WAN … dst=<ip>:<porta>:<if> … msg="…" n=… fw_action="drop"`. O filtro de categorias no SonicWall é global (cortaria o outro syslog deles), então todo o descarte é do nosso lado.

## Decisões do dono

- Tela **pública** como a `/tv` (sem login, de qualquer lugar), **separada** da `/tv` das MKs.

## Desenho

**Receptor (`syslog.py`)**
- `NODEBEAT_SONICWALL_IP` (vazio = desligado). Pacote dessa origem vai para o caminho do SonicWall, antes do mapa de MKs/equipamentos.
- Descarte barato antes de traduzir: só segue se o `m=` estiver na lista de ataques (lista de permissão, não de bloqueio — o que não conhecemos é descartado e contado em `descartes`).
- Tradutor puro `sonicwall.py` (molde do `dell.py`): extrai `m`, `msg`, IP de origem, `srcZone`; só fica ataque com origem pública. Tipos iniciais: `geoip` (1198), `botnet` (1200); IPS/GAV/Anti-Spyware/Attacks entram quando aparecerem em amostra real (o código `m=` e a assinatura vêm da amostra, não de memória).
- Agregação em memória por (IP de origem, tipo) e gravação em lote a cada ~10 s numa coleção própria (`ataques_sonicwall`: ip, tipo, n, primeiro, ultimo), TTL de `syslog_dias`. Evita ~500 mil documentos/dia.

**Servidor (rotas públicas, sem sessão, campos fechados)**
- `GET /api/tv/sonicwall/ataques?desde=<cursor>` — `ip`, `pais`, `pais_nome`, `lat`, `lon`, `tipo`, `n`, `quando`.
- `GET /api/tv/sonicwall/tops` — 24 h: `total`, `top_ips`, `top_paises`, `por_tipo`; recalculado em segundo plano a cada 60 s, a rota só lê o último pronto.
- **Nunca** na resposta: IP/porta de destino, MAC, nome de regra, IP público da sede, usuário. Destino é sempre "Sede". Teste trava a lista exata de chaves.

**nginx:** `/tv/sonicwall` → `/#/tv/sonicwall`; `/api/tv/` já é só GET/HEAD com `limit_req`.

**Tela:** rota `#/tv/sonicwall`, mesmo layout e componentes da TV das MKs (mapa, 8 linhas ao vivo, coluna de tops com bandeiras, tema claro/escuro no navegador). Rótulos: Geo-IP, Botnet (e os que vierem).

## Abordagens

- **A — TV separada com agregação no receptor (escolhida):** tela própria, volume controlado, reaproveita a TV atual.
- B — ataques do SonicWall na `/tv` atual como alvo "Sede" (descartada: mistura as telas; o dono quer separada).
- C — gravar cada evento cru e agrupar na leitura (descartada: ~500 mil docs/dia).

## Fora do escopo

SNMP, API REST, logins/VPN/configuração (são internos; tela com login numa etapa futura); bloquear IPs; cadastrar o SonicWall como equipamento.

## Decisões minhas (corrigíveis)

- IP do SonicWall por `.env`, não como equipamento: o worker lê todos os equipamentos como switch (`worker.py:316`, `:452`). O cadastro vem com o SNMP.
- Porta de destino fora da tela pública (revela os serviços expostos da sede).
- Lote a cada ~10 s: a TV consulta a cada 5 s, então o atraso fica em ~15 s.

## Deixado ao implementador

Formato exato do cursor; nome dos campos internos; medir o custo de CPU do receptor a ~610 msg/s (o descarte por `m=` deve bastar).
