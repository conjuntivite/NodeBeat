# Lote 4: faixas de IP dentro da MK e criar rede nova (design)

Pedidos 11 e 15 da lista de 03/12 (`docs/2026-12-03-lista-melhorias-original.md`).

## Intenção

- O menu "Faixas de IP" deixa de existir. Cada MK mostra as próprias faixas, o aviso de sobreposição com outras MKs e a sede, e o "conferir faixa antes de usar".
- Criar uma rede nova na MK de forma simples. Uso: **gerenciamento interno**. Exemplo: uma MK com 192.168.1.x ganha 192.168.70.x.

## Decisões do dono (04/12)

- Opção A: rede nova na MK (gateway, e DHCP quando couber).
- Na criação, escolher **separada** (sem tráfego entre ela e as outras redes da MK) ou **se enxergam**.
- As três formas de ligar: **porta livre**, **VLAN** ou **mesmo cabo/bridge**.
- **A sede, pela VPN, precisa alcançar a rede nova.**

## Decisões minhas (o dono estava fora e delegou; marcar na revisão)

1. **Card "Faixas de IP" no detalhe da MK.** Reaproveita `GET /faixas` e `GET /faixas/conferir`, sem endpoint novo de leitura. Mostra as redes da MK (rede, interface, selo "túnel"), as sobreposições em que esta MK aparece e o campo Conferir. `/faixas` some do menu e do painel. A rota antiga leva ao painel.
2. **Criar rede** escreve pelo usuário de alterações (`nodebeat-rw`), como o card de portas. Tudo que cria leva o comentário `nodebeat-rede:<nome>`, para que **Remover rede** desfaça tudo de uma vez.
   - **Porta livre:** só ethernet que não está em bridge e não tem endereço. Coloca o endereço do gateway na porta. DHCP ligado.
   - **VLAN:** cria `/interface/vlan` (id 2–4094) sobre a bridge ou porta escolhida e coloca o endereço nela. DHCP ligado. O NodeBeat **não** configura switches; a tela avisa.
   - **Mesmo cabo/bridge:** endereço secundário na bridge. **Sem DHCP**, porque dois DHCP na mesma bridge brigam. Aviso na tela: a separação é frágil, porque um aparelho pode trocar o próprio IP.
   - **DHCP (porta e VLAN):** pool do .10 ao último útil, rede DHCP com gateway e DNS = gateway, servidor DHCP na interface.
   - **Separada:** duas regras `filter forward drop` (nova→outras redes locais da MK e o inverso), colocadas **no topo** da chain forward, para nenhuma regra anterior liberar. As redes da sede **não** são bloqueadas.
   - **Sede pela VPN:** copia a policy IPsec existente da MK (mesmo peer, tunnel, proposal) trocando o `src-address` pela rede nova, uma policy por rede da sede que a policy original atende. **O lado do SonicWall não é automático**: o usuário da API é só leitura. A tela mostra o passo manual: incluir a rede na rede remota da VPN desta MK.
3. **Conferência antes de escrever:** a rede não pode sobrepor nenhuma rede de nenhuma MK nem da sede (mesma regra do Conferir). Interface e VLAN são validadas contra a leitura ao vivo. Tudo é validado antes da 1ª escrita.
4. **Queda no meio:** o que foi criado fica marcado pelo comentário, e Remover rede limpa tudo que tiver o comentário. O histórico registra a ação e quem fez.
5. **Remover rede** apaga, nesta ordem: policies IPsec, regras de filtro, servidor DHCP, rede DHCP, pool, endereço, VLAN. Só o que tem o comentário `nodebeat-rede:<nome>`.

## Ajustes depois da revisão (04/12)

- **Porta livre** exclui também: escrava de bond ou switch, interface com cliente DHCP (WAN) e membro da lista WAN.
- **Caminho da sede:** só copia policy estática `encrypt`, com peer, cujo destino está nas redes da sede cadastradas. Usa `level=unique`, não copia `sa-*` e nasce **desligada**. O usuário liga em "Ligar acesso da sede" depois do passo no SonicWall.
- **Exceção de NAT:** se a MK tem um `srcnat accept` das redes locais para a sede, ganha uma igual para a rede nova, antes dela.
- **Bloqueio na forward:** o `place-before` pula a regra dinâmica do fasttrack.
- **Remover rede:** apaga só o que tem a etiqueta. Uma rede que ficou pela metade aparece na lista para ser removida.
- **Sobreposição:** só colide com redes **de túnel** de outras MKs e com a sede. Rede só local de outra MK não colide.

## Standby (decisão do dono, 05/12)

- **Caminho da sede pela VPN em standby** até o NodeBeat gerenciar o SonicWall. "Criar rede" não cria policy IPsec nem exceção de NAT, e o item "Ligar acesso da sede" saiu. A tela avisa que a sede ainda não alcança a rede. A versão com o caminho (policy desligada + NAT) está no commit `ae17488`. "Remover rede" ainda limpa policy/NAT etiquetados, se sobrar de antes.

## Fora deste lote

- Configurar o lado do SonicWall: falta usuário de API com escrita. Depois dá para ao menos **conferir** pela API (só leitura), que já lê as VPNs site-to-site.
- NAT de saída para a internet: rede de gerenciamento não precisa; não mexe.
- Configurar VLAN nos switches.

## Antianjos (o que seria falha mesmo funcionando)

- Derrubar a rede existente da MK, como tirar uma porta em uso da bridge ou mexer no DHCP atual.
- Perder o túnel da MK: a policy nova nunca altera a existente, só cria outra.
- Deixar sobra sem dono na MK, ou seja, escrita sem o comentário.
