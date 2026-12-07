# Quadro de atendimentos (MK e firewall) — design

Data: 07/12/2026. Status: aguardando aprovação.

## Por que

Hoje cada queda de MK abre um ticket num sistema de chamados externo (webhook do worker), que não fecha sozinho quando
a MK volta. Os alertas do firewall têm fluxo próprio, só na tela do firewall. O objetivo é um lugar só, dentro do
NodeBeat, onde todo erro de MK e de firewall vira um card que a equipe trata, e que se fecha sozinho quando o erro
volta ao normal. Referência visual: o quadro de tickets do print `canban.jpg` (colunas com contador, card com
prioridade, etiqueta colorida, "Mover", atendente e idade).

## Objetivos

- Tela "Atendimentos" em quadro com três colunas: **Novo → Em atendimento → Finalizado**.
- Todo erro de MK e todo alerta de firewall entra como card em **Novo**.
- Arrastar para **Em atendimento** registra quem pegou e quando.
- Arrastar para **Finalizado** encerra à mão, com **nota obrigatória**, mesmo com o erro ainda ativo (decisão do
  usuário). Um card fechado à mão não reabre enquanto o mesmo problema seguir ativo; só uma nova queda abre outro.
- **Fechamento automático:** quando o erro volta ao normal, o card vai direto para **Finalizado** com a marca
  "fechado automaticamente" e a duração, **em qualquer coluna** (decisão do usuário: opção A).
- Depois do quadro no ar e testado, **desligar o webhook** de tickets externos (decisão do usuário).

## Não objetivos

- Coluna "Agendados" (existe no print; o usuário descreveu só três colunas).
- Switches, equipamentos e a falha da referência da sede: o pedido foi MK e firewall.
- Reabrir card finalizado, SLA, notificações, atribuir a outra pessoa.
- Mostrar o quadro na TV.

## Anti-objetivos

- O técnico tratar o mesmo erro em dois lugares (quadro e tela do firewall com dados diferentes, ou quadro e ticket
  externo ao mesmo tempo).
- Card que fica aberto para sempre porque o fechamento automático não alcançou aquele tipo de erro.

## Abordagens consideradas

1. **Lista própria de atendimentos alimentada pelo worker (escolhida).** O worker, que já detecta queda e retorno,
   abre e fecha o card. Fonte única, fechamento automático num lugar só, histórico guardado.
2. Quadro montado na hora sobre histórico + alertas + estado ao vivo, guardando só a coluna. Menos mudança no worker,
   mas o fechamento automático fica espalhado em três lógicas. Descartada por fragilidade.
3. Sistema de chamados externo via webhook. Foge do NodeBeat e o fechamento automático depende da integração.
   Descartada: o usuário quer a tela no NodeBeat.

## Como funciona hoje (o que o design usa)

- **MK:** `rules.AlertEngine` acompanha por chave `"<mk_id>|mk"` (offline, vpn_caiu, erro_acesso),
  `"<mk_id>|cpu_alta"`, `"|memoria_alta"`, `"|interface_caida:<nome>"`, `"|tunel_caido:<chave>"`. Emite `queda`
  (confirmada após 2 min), `retorno` (após a janela de recuperação) e `encerrado` (troca de tipo na chave `mk`, ou
  paralelas fechadas porque a MK inteira caiu). O estado do motor é salvo e recarregado, então sobrevive a reinício do
  worker. Tudo passa por `worker._emit`.
- **Firewall:** `alertas_fw` (Mongo) já é um registro de atendimento: `reconhecido_por/em`, `responsavel`, `notas`,
  `visto` + `encerrado_por/em` + `motivo` (encerrado à mão) e `fim` (fechado sozinho). Hoje só `firewall_mudo` ganha
  `fim` sozinho.
- **Webhook:** `worker._emit` manda para o sistema externo toda `queda` de MK (menos `erro_acesso`) e todo evento de
  segurança. Desliga com `NODEBEAT_WEBHOOK_ATIVO=0`.

## Design

### Dados

**MK: coleção nova `atendimentos`** (um documento por card):

| campo | conteúdo |
|---|---|
| `numero` | `AAAA/MM/DD/NNN`, sequência do dia (como no print), para citar o card em conversa |
| `mk_id`, `mk_nome` | origem |
| `chave` | a chave do motor (`<mk_id>|mk`, `<mk_id>|cpu_alta`...) |
| `tipo`, `detalhe` | do evento (`offline`, "Interface ether2 caída"...) |
| `prioridade` | `alta` (offline, vpn_caiu) ou `normal` (o resto) |
| `aberto_em` | início do problema (`Event.inicio`) |
| `coluna` | `novo` \| `atendimento` \| `finalizado` |
| `atendente`, `atendido_em` | quem moveu para Em atendimento |
| `finalizado_em`, `fechamento` | `auto` \| `manual` |
| `finalizado_por`, `motivo` | só no manual; motivos iguais aos do firewall (`resolvido`, `falso_positivo`, `esperado`, `outro`) |
| `notas` | `[{usuario, em, texto}]`, como no firewall |

Índice: `{chave, coluna}` para achar o card aberto de uma chave; `{coluna, finalizado_em}` para a lista.

**Firewall: sem coleção nova.** O card de firewall é o próprio documento de `alertas_fw`, lido e mapeado:
`novo` = aberto e sem `responsavel`; `atendimento` = aberto com `responsavel`; `finalizado` = `visto` ou `fim`. Mover
um card de firewall chama as funções que já existem (`assumir_alerta`, `encerrar_alerta`, `anotar_alerta`). Assim o
card de alertas da tela do firewall e o quadro são a mesma informação. (Decisão do construtor: evita duas fontes para
o mesmo alerta, que era o anti-objetivo.)

### Abertura e fechamento (worker)

> Alertas de segurança da MK (invasão achada na varredura, reinvasão depois da limpeza, configuração suspeita
> no backup) também viram card, prioridade alta, e só fecham à mão. Hoje só o webhook os leva a alguém: sem isso,
> desligar o webhook calaria um sinal de invasão.

> Nota do plano: em vez de reagir evento a evento, o worker reconcilia a cada ciclo os cards abertos com os
> rastreadores ativos do motor (identidade = chave + início). O comportamento abaixo é o mesmo; a MK apagada fecha
> `auto` sem nota própria, porque o motor a esquece e o card some dos ativos.

Em `worker._emit`, para eventos com `mk` e sem `equipamento`:

- `queda` → se não há card aberto com a mesma `chave`, cria em `novo`. Se há (troca de tipo na chave `mk`, por
  exemplo vpn_caiu → offline), **atualiza tipo/detalhe/prioridade do card aberto e mantém a coluna**, para não tirar
  o card de quem já está atendendo.
- `retorno` → card aberto daquela `chave` vai para `finalizado` com `fechamento: auto`.
- `encerrado` → se veio de troca de tipo, é seguido de `queda` na mesma rodada e o card é atualizado (acima). Se veio
  das paralelas fechadas pela queda da MK inteira (CPU, interface, túnel), fecha `auto` com a nota "a MK inteira
  caiu", porque o card da queda da MK cobre o caso.
- Fechado à mão com o erro ativo: o motor segue em `alerting`, não emite outra `queda` até haver `retorno` e nova
  queda; o `retorno` não acha card aberto e não faz nada. A regra "não reabre enquanto ativo" sai de graça.
- MK apagada: fecha `auto` os cards abertos dela, com a nota "MK removida" (o motor esquece a MK e nunca emitiria o
  retorno).
- **Partida:** ao subir o worker (e no primeiro deploy), para cada chave de MK que o motor tem em `alerting` ou
  `recovering` sem card aberto, cria o card. Sem isso, as quedas já em andamento no deploy não apareceriam.

**Firewall — fechamento automático:** hoje só `firewall_mudo` fecha sozinho. Passam a ganhar `fim` sozinhos:

- `tunel_caiu`: quando o túnel daquele peer volta à tabela de SAs.
- `wan_caiu`: quando chega o evento de WAN de pé.
- `cpu_alta`: quando a CPU volta abaixo do limite.

Os demais (botnet, malware, ataque interno, admin externo, força bruta, configuração alterada, login de VPN estranho,
aparelho novo, IP público mudou, failover, surto de conexões, licença vencendo, conflito de IP) **só fecham à mão**.

Prioridade do firewall: `alta` para wan_caiu, firewall_mudo, botnet, malware, ataque_interno, admin_externo e
admin_forca_bruta; `normal` para o resto.

### API

- `GET /atendimentos?coluna=` → cards de MK e firewall já no mesmo formato (`origem: mk|firewall`, `id`, `numero`,
  `titulo`, `tipo`, `rotulo_tipo`, `prioridade`, `aberto_em`, `coluna`, `atendente`, `fechamento`, `duracao_s`,
  `link`). `finalizado` traz só as últimas 24 h; o resto fica no histórico.
- `POST /atendimentos/{origem}/{id}/mover` com `{coluna, motivo?, nota?}`. Regras:
  - `novo → atendimento`: registra o usuário logado como atendente.
  - `atendimento → novo`: devolve (limpa atendente). (Decisão do construtor: o print permite mover livre; devolver é
    útil quando alguém pegou por engano.)
  - `* → finalizado`: exige `motivo` e `nota` (não vazia, até 500 caracteres). 409 se já finalizado.
  - `finalizado → *`: 409 (não reabre).
- `POST /atendimentos/{origem}/{id}/notas`.
- Tudo atrás do login, como as outras rotas; cada movimento entra na auditoria que já existe.

### Tela (Flutter)

- Item de menu novo **"Atendimentos"**, com o contador de abertos.
- Três colunas lado a lado, cada uma com título, ícone e contador (como no print). Em tela estreita, as colunas rolam
  na horizontal.
- Card: selo de prioridade, número, idade ("há 4 min"), título (nome da MK ou do firewall), etiqueta colorida do tipo
  (Offline, VPN caiu, Interface caída, CPU alta, Botnet, Túnel caiu...), detalhe em uma linha, atendente (ou "Sem
  atendente") e, no Finalizado, "fechado automaticamente" ou quem fechou, com a duração.
- Arrastar com `Draggable`/`DragTarget` do Flutter (sem dependência nova). Botão **"Mover"** no card faz o mesmo sem
  mouse, com `aria-label`/`Semantics`.
- Soltar em Finalizado abre um diálogo com motivo e nota obrigatória; cancelar devolve o card.
- Tocar no card abre o detalhe: linha do tempo (aberto, pego por, notas, fechado), campo de nota e link para a tela da
  MK ou do firewall.
- Filtro simples no topo: origem (Todos / MK / Firewall) e busca por nome.
- Atualiza a cada 30 s, como as outras telas. Finalizado com `Paginado`.
- Trade UI: só tokens, temas claro e escuro, números tabulares, sem emoji. Cores das etiquetas pelos tokens
  semânticos (`negative` para fora do ar/ataque, `warning` para alerta amarelo, `info` para o resto).

### Desligar o webhook

Depois do quadro no ar e conferido pelo usuário: `NODEBEAT_WEBHOOK_ATIVO=0` no `.env` do servidor e recriar o worker.
Passo separado, com OK do usuário na hora.

## Testes

- Motor → atendimento (puro, sem I/O): queda abre; retorno fecha auto em qualquer coluna; troca de tipo atualiza sem
  mudar coluna; paralelas fechadas pela queda da MK; fechado à mão + retorno não faz nada + nova queda abre outro;
  partida cria card para chave já em alerta.
- Firewall: tunel_caiu, wan_caiu e cpu_alta ganham `fim` ao normalizar.
- API: regras de mover (nota obrigatória no Finalizado, 409 ao reabrir, devolver para Novo), mapeamento do firewall.
- Tela: colunas com contador, mover pelo botão, diálogo de nota, dois temas sem overflow.

## Fica para o construtor

Nomes de funções e arquivos, formato exato do JSON, textos das etiquetas, como gerar a sequência do `numero`
(contador diário no Redis ou contagem no Mongo).
