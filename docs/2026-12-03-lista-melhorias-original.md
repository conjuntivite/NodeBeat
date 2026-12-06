# Lista de melhorias pedida pelo dono (03/12/2026)

Cópia exata do pedido original, tirada do histórico da conversa, para não se perder.
Abaixo dela, em que lote cada item ficou e a situação.

## Pedido original (texto como foi enviado)

```text
-  lista de melhorias. -- tratar como um plano de implementação com agentes revisores e testes.

lista: 
- na tela de MKS > dentro da MK > criar a possibilidade de bloquear portas dentro da MK. - exemplo, hoje só podemos visualizar as portas abertas, abrir novas portas, excluir as regras de portas que nós criamos pelo node, mas não podemos bloquear as portas que já tinham abertas. lembrando que deve ser criado de uma forma fácil de desfazer, com um unico clique. TAMBÉM SUGIRO INTEGRAR NUM MESMO CARD, AS PORTAS LIBERAS, AS LIBERADAS PELO NODE, E O MENU PARA ADICIONAR E BLOQUEAR PORTAS. 
- AINDA NA TELA DE MKS > DENTRO DA MK > AJUSTAR AQUELE DESENHO DAS PORTAS FISICAS DA MK, POIS HOJE ESTÃO UMA ACIMA DA OUTRA, MAS TODAS AS MKS DA NOSSA LISTA E AS QUE CONHEÇO, TEM AS PORTAS EM LINHA. ESSE PADRAO DE TER PORTAS EMPILHADAS É DOS SWITCHS.
- AINDA NA TELA DE MKS > DENTRO DA MK > NO CARD A ESQUERDA ONDE TEM OS BATIMENTOS, QUERO QUE TRAGA O NOME DA MIKROTIK, OU SEJA, O SEU MODELO (ROUTERBOARDS), VERSAO, E FIRMWARE. 
- SEGUINDO O PADRÃO DO PEDIDO ANTERIOR, PARA AS TELAS DE FIREWALL, TRAZER AS INFORMAÇÕES DE NOME, MODELO, FABRICANTE, VERSAO, FIRMWARE. 
- O MESMO PEDIDO ACIMA PARA A TELA DOS SWITCHS. 
- PARA OS PEDIDOS ACIMA QUE SOLICITAM VERSAO FIRMWARE E ETC, TAMBÉM DESEJO QUE O NODE VERIFIQUE SE EXISTE ATUALIZAÇÕES DE FIRMWARE PARA MK, FIREWALL OU SWITCH.
- DENTRO DA ABA SWITCHES > SWITCH: AJUSTAR PARA O DESENHO DAS PORTAS FISICAS DO SWITCH OCUPEM TODA A FAIXA HORIZONTAL DO CARD, E SE ADAPTE DE ACORDO COM A TELA. 
- AINDA DENTRO DA TELA DOS SWITCHS, VERIFICAR A POSSIBILIDADE DE TRAZER UM CARD COM A LISTA GERAL DOS IPS, MAC, STATUS, PORTA E MAIS ALGUM DADO QUE DESEJAR, COMO TAMBÉM UM CAMPO PARA FILTRAR O IP. TUDO ISSO DE ACORDO COM OS IPS CONECTADOS ABAIXO DESTE SWITCH.
- MONITORAR AS VPNS, WIREGUARD E CONFIGURAÇÕES.
- PODER FAZER UM BACKUP DAS MKS, SWITCHS E SE POSSÍVEL FIREWALL(CASO FIREWALL FOR COMPLICADO POR NAO TERMOS ACESSO ADMIN, FICA PARA UMA PROXIMA FASE) DIARIO E SALVAR NO SERVIDOR NO NODEBEAT, SEMPRE 3 BACKUPS, NO 4, O PRIMEIRO BACKUP É APAGADO DO SERVIDOR E DA ESPAÇO PARA O NOVO.
- poder criar faixas de rede dentro da mk de forma simplificada.
- fazer liberação de um equipamento para um IP específico externo poder acessar(EX: empresa de monitoramento nossa só terá acesso ao nosso dvr para monitorar as cameras).
- os mapas de ataque a sede firewall e ataques as MKS, deixar tudo numa aba só, e nesta aba poder escolher qual mapa quer ver, logo, também terá o botão para abrir as páginas /tv e /firewall.
- na aba segurança, dentro do cards, o botão "ver detalhes" deve ficar fixo no rodapé do card.
- na aba faixas de IP, jogar esse menu para dentro da CADA MK, ou seja esse menu nao vai mais existir, pois a informação das faixas de ip vão pra dentro das MKS. e o botão de conferir faixa antes de usar vai pra dentro do menu das MK's.
-
```

## Onde cada item ficou

| # | Item do pedido | Lote | Situação |
|---|---|---|---|
| 1 | Bloquear portas já abertas na MK, desfazer em 1 clique, tudo num card único | 3 | Em produção (04/12) |
| 2 | Portas físicas da MK em linha | 1 | Em produção (03/12) |
| 3 | Ficha da MK no card do batimento (modelo, versão, firmware) | 2 | Em produção (04/12); ficha recolhível pelo triângulo |
| 4 | Ficha do firewall (nome, modelo, fabricante, versão, firmware) | 2 | Em produção (04/12) |
| 5 | Ficha do switch | 2 | Em produção (04/12) |
| 6 | Verificar se há atualização de firmware (MK, firewall, switch) | 2 | Em produção: MK e UniFi; Dell e SonicWall sem fonte pública, mostram só a versão |
| 7 | Portas do switch ocupando a largura do card, responsivas | 1 | Em produção (03/12) |
| 8 | Card no switch com IP, MAC, status e porta dos aparelhos abaixo dele, com filtro por IP | 5a | No ar (05/12): card "Aparelhos" em cada switch |
| 9 | Monitorar VPNs, WireGuard e configurações | 5b | Feito em 05/12 (aguarda deploy): card Túneis na MK (IPsec e WireGuard), aviso de túnel caído em 2 min, SonicWall com pendente de 2 min e tráfego por túnel. Configurações ficaram fora, a pedido do dono |
| 10 | Backup diário de MKs e switches (firewall depois), guardando sempre 3 | 5c | No ar (05/12): backup diário das MKs, .backup + .rsc, 3 dias (v7 por SFTP, v6 por FTP); switches e firewall ficam para depois |
| 11 | Criar faixas de rede dentro da MK de forma simples | 4 | No ar (05/12). Rede nova pela VPN da sede **em standby** (decisão do dono, 05/12): só quando houver gerência do firewall |
| 12 | Liberar um equipamento só para um IP externo (ex.: DVR para a empresa de monitoramento) | 3 | Em produção (04/12) |
| 13 | Mapas de ataque numa aba só, com botões para /tv e /tv/sonicwall | 1 | Em produção (03/12) |
| 14 | "Ver detalhes" fixo no rodapé dos cards da Segurança | 1 | Em produção (03/12) |
| 15 | Menu "Faixas de IP" sai; faixas e "conferir faixa" vão para dentro de cada MK | 4 | No ar (05/12) |

## Decisões do dono já tomadas no lote 4 (04/12)

- Criar faixa = opção A: rede nova na MK (endereço, pool, DHCP), por exemplo 192.168.70.x numa MK que já tem 192.168.1.x.
- Na criação, escolher se as redes ficam **separadas** (sem ping entre elas) ou **se enxergam**.
- Três formas de ligar a rede nova: **numa porta livre**, **numa VLAN** ou **no mesmo cabo/bridge** (como hoje no firewall da sede).
- A rede nova é para gerenciamento interno, e **a sede, pela VPN, precisa alcançá-la**.
