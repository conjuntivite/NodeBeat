# Lote 5b — Túneis (IPsec e WireGuard) — desenho

Pedido 9 da lista de 03/12 ("Monitorar VPNs, WireGuard e configurações"). O dono escolheu em 05/12:
ver os túneis na tela e ser avisado de túnel caído. **Configurações ficaram fora.**

## Por quê

Hoje o NodeBeat só enxerga o túnel IPsec de cada MK até a sede (estado `vpn_caiu`). O WireGuard não aparece
em lugar nenhum, e a COSMOBRITA já chega à sede só por ele (IPsec inativo em 05/12). O concentrador
INVIOLAVEL -VPNS tem 5 peers WireGuard; um peer cair hoje passa despercebido.

## O que o dono decidiu

- Ver, por túnel: de pé ou caído, último contato (handshake), tráfego. Também os túneis IPsec do SonicWall.
- Aviso de túnel caído para **todos os túneis**, depois de **2 minutos** (o padrão das outras quedas).
- Caminho A: ler os túneis junto com a sondagem normal da MK e avisar pelo mesmo motor de alertas.
- Peer que **nunca conectou** aparece como "nunca conectou" e **não avisa** (17 MKs têm um peer WireGuard criado e nunca usado).

## Situação real (leitura de 05/12, 29 MKs)

- IPsec: 1 peer por MK (o da sede); `active-peers` mostra `established`/`expired`.
- WireGuard: 17 MKs com 1 interface e 1 peer sem `last-handshake`; INVIOLAVEL -VPNS com 5 peers
  (3 com contato, 2 nunca); COSMOBRITA e COSMOBRITA 2 com 1 peer "matriz" de pé.
- RouterOS v6 não tem `/interface/wireguard` (o comando dá trap).

## Abordagens consideradas

- **A (escolhida):** ler na sondagem de cada ciclo (`routeros.fetch`) e avisar pelo `AlertEngine`
  como as interfaces vigiadas. Pouco código, mesmo padrão de confirmação e retorno.
- B: ciclo separado só de túneis, com lógica de aviso própria. Duplica o motor; sem ganho visível.
- C: só pelo SonicWall. Não cobre o WireGuard (não passa por ele; o concentrador é uma MK).

## Desenho

### Leitura na MK (`routeros.fetch`)

- `Snapshot` ganha `tuneis: list[dict]`, lido em função à parte que nunca derruba a sondagem
  (como `_ficha`: trap, menu ausente ou sem permissão = lista vazia daquele tipo).
- WireGuard: `/interface/wireguard/peers/print`. Por peer: nome (`name` na v7.15+, senão `comment`,
  senão interface + endpoint), interface, `last-handshake` (texto RouterOS, ex. `31s`, `1h2m`), `rx`, `tx`,
  `disabled`. Peer desabilitado não entra.
- IPsec: `/ip/ipsec/active-peers/print`. Por peer: `remote-address`, `state`, `uptime`, `rx-bytes`, `tx-bytes`.
- Situação do peer WireGuard: **de pé** se o último contato for ≤ 180 s; **caído** se > 180 s;
  **nunca conectou** sem `last-handshake`. (O WireGuard renova o contato a cada 2 min com tráfego/keepalive.)
- Situação do IPsec: só exibição (de pé = `established`); o aviso dele continua sendo o `vpn_caiu` atual.

### Aviso (MK)

- `Observation` ganha `tuneis: dict[str, bool]` só com os peers WireGuard que já conectaram (nome → de pé).
- `AlertEngine.observe_mk` trata cada um como paralela `tunel_caido:<nome>`, igual a `interface_caida`:
  confirma em 2 min (`confirm_s`), retorno pelo `recover_s` atual, paralela some sem evento quando o peer
  deixa de existir, e fecha junto quando a MK inteira cai (já é assim).
- Detalhe do evento: `Túnel WireGuard <nome> sem contato há <tempo>`.
- `queda` de túnel segue a regra atual do webhook (abre chamado como `interface_caida`).
- Rótulos novos na tela (histórico, painel de eventos): `tunel_caido` = "Túnel caído".

### Tela da MK

- Estado salvo (`history.save_state`) ganha `tuneis` (a lista lida; vazia fora do ar).
- Card **"Túneis"** em `mk_detail`: uma linha por túnel — tipo (IPsec/WireGuard) e nome;
  situação (de pé / caído / nunca conectou, nas cores `positive`/`negative`/`fg-secondary`);
  segunda linha em texto secundário com último contato (ou "de pé há" no IPsec) e tráfego ↓/↑ em números
  tabulares. Selo no resumo: `N de pé` e, se houver, `N caído(s)`. Usa `Paginado`.
  Some quando a MK não tem túnel nenhum. Atualiza no ritmo da tela (15 s), como o resto do estado.
- Temas claro e escuro; sem emoji.

### SonicWall

- O alerta "túnel sumiu da tabela" (`alertas_fw.avaliar_saude`) passa a esperar **2 minutos**: o peer
  que sumiu entra em pendente (com a hora, no Redis); só avisa se seguir ausente por ≥ 120 s; volta antes = sem aviso.
- Queda de túnel pelo syslog (`vpn_tunel` down) deixa de avisar quando há tabela de SAs (a tabela, com os 2 min,
  é a fonte); sem tabela, continua como hoje.
- **Sem aviso duplicado:** não avisa o túnel do SonicWall cujo peer é o `ip_publico` de uma MK que está
  fora do ar (`vpn_caiu`/`offline`) — a MK já avisou.
- Tela do firewall: a lista "Túneis VPN ativos" ganha o tráfego por túnel **se** a tabela de SAs do
  SonicWall trouxer os contadores de bytes (conferir com walk no TZ370; se não trouxer, fica como está).

## Fora do escopo

- Configurações / mudanças de configuração (pedido 9, parte 3).
- Gráfico de tráfego ao longo do tempo (só o acumulado lido agora).
- Criar, editar ou derrubar túneis.

## Decisões minhas (o dono pode corrigir)

- Limite de 180 s para o WireGuard contar como caído.
- Peer WireGuard desabilitado não aparece.
- Túnel caído abre chamado pelo webhook, como interface caída.
- Na estreia, peer que já está sem contato há muito tempo avisa depois de 2 min (é queda real).
- Tráfego do SonicWall só se o SNMP der os bytes sem trabalho extra.

## Para o builder

- Testes: parse do `last-handshake`; leitura sem WireGuard (v6/trap); motor com `tunel_caido`
  (confirma, volta, some, fecha com a MK); SonicWall pendente 2 min e supressão pela MK; card nos dois temas.
- Conferir no TZ370 as colunas de bytes da `sonicSAStatEntry` antes de mexer na tela do firewall.
