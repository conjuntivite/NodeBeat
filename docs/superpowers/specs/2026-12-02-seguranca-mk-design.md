# Segurança das MKs pelo NodeBeat: bloquear atacantes e aplicar correções básicas

Data: 2026-12-02. Status: rascunho para aprovação.

## Intenção

Numa madrugada, uma MK de cliente teve ~1.100 tentativas de senha (SSH, FTP, Winbox) e dois logins `admin` aceitos
por SSH vindos do exterior. Causa raiz: firewall de entrada desativado e serviços (telnet, ftp, ssh, api 8728, www,
winbox) abertos para a internet. A leitura de todas as MKs mostrou que isso é a regra, não a exceção: quase todas sem
drop final na entrada, com serviços abertos e DNS respondendo para a internet.

O NodeBeat já **vê** os ataques (syslog → painel de eventos e mapa). Este projeto faz ele **agir**, sempre por clique
do operador:

1. **Bloquear** IPs atacantes na MK atacada.
2. **Diagnosticar e corrigir** a exposição básica de cada MK, uma correção por vez, com prévia e desfazer.
3. Tirar o mapa de ataques de dentro de Eventos → Acessos e dar a ele uma aba própria, onde o aviso de invasão ganha o
   botão **Bloquear**.

## Objetivos

- Na faixa "Login de fora aceito" (nova aba Ataques): botão **Bloquear** ao lado de **Ciente**.
- No detalhe da MK, seção **Segurança**: IPs atacando (24 h) com seleção e "Bloquear selecionados"; lista de
  bloqueados com "Desbloquear"; **correções recomendadas** com "Ver comandos", "Aplicar" e "Desfazer".
- Toda ação registrada (quem, quando, o quê), como as alterações de peer e porta.
- Rede de segurança: regra de firewall aplicada se desfaz sozinha em 5 min se o NodeBeat perder a MK depois de aplicar.

## Não objetivos

- Bloqueio ou correção **automáticos** (decisão do usuário: sempre o operador clica).
- Bloquear o IP em todas as MKs (decisão do usuário: só na MK atacada).
- Restringir o Winbox a uma lista de IPs (descartado: o operador acessa de casa, IP dinâmico, ou por VPN).
- Trocar senha, remover usuário ou chave SSH: o `nodebeat-rw` não tem `policy` (e não deve ter). Esses itens aparecem
  como "faça você no terminal", com o comando pronto.
- Atualizar o RouterOS.
- A tela `/tv`: continua exatamente como está (sem botão Bloquear).
- Firewall (SonicWall etc.): só MKs.

## Anti-objetivos (seria falha mesmo funcionando)

- **O operador perder o acesso pelo Winbox de fora.** Nenhuma correção pode fechar o Winbox para qualquer origem.
- O NodeBeat perder a MK (túnel IPsec ou api-ssl) por causa de uma correção, sem voltar sozinho.
- Bloquear IP da sede, do NodeBeat ou o próprio IP público da MK.
- Alterar ou apagar regra, serviço ou entrada que o NodeBeat não criou (exceto o que a correção diz explicitamente,
  como desligar telnet, e com desfazer).
- Qualquer ação sem clique do operador.
- Commitar IPs, nomes de clientes ou domínio reais (repositório público): testes e docs com IPs de documentação.

## Restrições do que existe hoje

- Escrita na MK: usuário `nodebeat-rw` (`read,write,api`), `routeros.sessao` + `api._na_mk` (túnel → IP público →
  porta alternativa), registro por `_registrar_alteracao`. Ver `2026-11-26-alteracoes-mk-design.md`.
- Leitura: usuário `monitor` (`read,api,reboot`).
- Ataques: eventos `login_falha`/`login` do syslog com `campos.ip`, `campos.usuario`, `campos.via`;
  `painel.categoria` já separa `falha_externa` e `login_externo_ok`; `ataques.agrupar` agrupa por IP/MK/via.
- Mapa: widget `MapaAtaques` (usado em Eventos → Acessos e em `/tv` com `tv: true`); a faixa de aviso e o "Ciente"
  vivem nele.
- WAN: `alteracoes.wan()` acha a interface pelo IP público ou pela rota default.
- MKs v6 (6.47+) e v7 (até 7.24) convivem; comandos têm de funcionar nas duas.
- Os IPs "nossos" já estão nas MKs: lista `nodebeat-sede` e o `address` do usuário `monitor`/api-ssl.

## Abordagens consideradas

- **A) Sugerir e aplicar por clique, Winbox sempre aberto (escolhida pelo usuário).** O NodeBeat lê, diagnostica,
  mostra os comandos; o operador aplica item a item. Winbox nunca é restringido; a proteção dele vem de senha forte
  e de bloquear quem insiste. Contra: o Winbox segue exposto.
- B) A + Winbox restrito a uma lista com botão "liberar meu IP". Mais seguro, mas o operador fica de fora se o
  NodeBeat cair ou o IP de casa mudar. Descartada.
- C) Bloqueio automático na própria MK (regras clássicas de força bruta do RouterOS). É automático, contra a decisão
  do usuário. Descartada.

## Design

### 1. Aba Ataques (frontend)

- Item novo na barra lateral, **"Ataques"** (depois de "Eventos"), rota `/ataques`: `MapaAtaques(api)` ocupando a
  tela, com as faixas de aviso por cima, como hoje dentro do diálogo.
- Eventos → card Acessos: o diálogo volta a ser o de detalhe comum (sem mapa, sem botão "tela cheia").
- `/tv`: inalterado.
- Faixa "Login de fora aceito": botões **[Bloquear] [Ciente]**. Na TV (`tv: true`) só Ciente, como hoje.
  "Bloquear" abre a confirmação do item 3 para (MK do aviso, IP do aviso). Bloqueado com sucesso → a faixa vira ciente.
  O aviso precisa trazer o `mk_id` (hoje traz `mk_nome`): o endpoint do feed passa a incluí-lo (a TV pública não).

### 2. Seção Segurança no detalhe da MK

Carrega sob demanda (botão "Verificar segurança" ou ao abrir a seção), porque lê a MK pela API.

```
IPs atacando (24 h)           tentativas  usuários        entrou?
[x] 203.0.113.7  ID           318         admin, 1234…    não
[x] 198.51.100.9 HK           1           admin           SIM (ssh)
                                          [Bloquear selecionados]
Bloqueados (56)  · busca ·                [Desbloquear]

Correções recomendadas
• Telnet, FTP e API 8728 abertos            [Ver comandos] [Aplicar]
• DNS respondendo para a internet           [Ver comandos] [Aplicar]
• Sem drop final na entrada                 [Ver comandos] [Aplicar]
• Entrada DNS estática suspeita: x.y.z      [Remover]
• Chave SSH no admin — faça no terminal     [Ver comando]
Aplicadas pelo NodeBeat: … [Desfazer]
```

- "IPs atacando" = eventos `falha_externa` + `login_externo_ok` da MK nas últimas 24 h, agrupados por IP, com país,
  tentativas, usuários testados, se algum login foi aceito (e por qual via). Já bloqueados aparecem marcados.
- Desbloquear remove o IP da `nodebeat-bloqueio`.

### 3. Bloquear (backend + confirmação)

- `POST /api/mks/{id}/bloqueios {ips: [...]}`; `DELETE /api/mks/{id}/bloqueios/{ip}`; listagem dentro do
  `GET /api/mks/{id}/seguranca`.
- Na MK: `address-list` `nodebeat-bloqueio` (comentário com data e quem bloqueou) + uma regra
  `chain=input src-address-list=nodebeat-bloqueio action=drop comment=nodebeat-bloqueio` **no topo** do input
  (criada na primeira vez; se já existir, não duplica). Idempotente: IP já na lista é ignorado.
- **Travas (servidor, não só tela):** recusa IP não público, IP da sede (`NODEBEAT_IPS_PUBLICOS_SEDE`),
  `NODEBEAT_IP_ORIGEM`, IPs da lista `nodebeat-sede` e do `address` do usuário `monitor` na MK, e o IP público da
  própria MK. Recusados voltam na resposta com o motivo.
- **Aviso (não trava):** se o IP teve login aceito **pelo Winbox** nos últimos 30 dias, a confirmação diz
  "Esse IP já entrou pelo Winbox com sucesso. É você?" e exige marcar uma caixa para seguir.
- Confirmação mostra MK, IPs e os comandos exatos.
- A regra de bloqueio só derruba os IPs da lista, por isso não usa a rede de segurança.

### 4. Correções

Cada correção é um item com: `chave`, detecção (função pura sobre o que foi lido da MK), comandos de aplicar,
comandos de desfazer, e se usa a rede de segurança. Tudo que o NodeBeat cria leva comentário `nodebeat-sec:<chave>`;
o estado anterior do que ele altera (ex.: serviço que estava ligado) fica guardado no banco por MK, para o desfazer.

| Chave | Detecta | Aplicar | Rede de segurança |
|---|---|---|---|
| `servicos` | telnet, ftp, api (8728) ligados sem `address` | `disabled=yes` nos que estiverem abertos (o operador vê quais) | não (não afeta api-ssl nem Winbox) |
| `ssh_www` | ssh ou www abertos sem `address` | restringir `address` à lista do `monitor` (sede + NodeBeat) | não |
| `dns_aberto` | `allow-remote-requests=yes` | regras input drop udp/tcp 53 com `in-interface=<WAN>` | sim |
| `snmp` | community com `addresses` vazio ou `::/0`/`0.0.0.0/0` | regra input drop udp 161 com `in-interface=<WAN>` | sim |
| `drop_final` | nenhuma regra input ativa de drop geral vinda da WAN | ver abaixo | sim |
| `dns_estatico` | entrada `/ip dns static` cujo endereço é IP público (não privado): ninguém aponta nome local para fora de propósito | remover a entrada (guardando nome/endereço para desfazer) | não |
| `ssh_keys` | chave em `/user ssh-keys` | só mostra o comando (sem `policy`) | — |
| `winbox_porta` (opcional) | Winbox na 8291 | mudar para 18291, com aviso forte | sim |

**`drop_final`** — regras novas, nesta ordem, no **fim** do input:
1. accept `connection-state=established,related`
2. accept vindo de qualquer interface que não seja a WAN (LAN, túneis)
3. accept IPsec do peer da sede: udp 500/4500 e protocolo `ipsec-esp`
3b. accept `ipsec-policy=in,ipsec` — o tráfego decifrado do túnel (NodeBeat, syslog, sede) chega com
    `in-interface=<WAN>`; sem esta regra o drop final derrubaria o próprio NodeBeat
4. accept tcp `<porta do Winbox>` de **qualquer origem** (trava do usuário)
5. accept api-ssl (8729 e 18729) da lista `nodebeat-sede` + `NODEBEAT_IP_ORIGEM`
6. accept udp 68 na WAN (cliente DHCP)
7. accept ICMP
8. drop `in-interface=<WAN>`

Antes de aplicar, a prévia lista o que hoje responde na WAN e vai parar (ex.: servidor L2TP/SSTP/OVPN ligado,
portas de serviços abertos), para o operador decidir. Port forwards (cadeia forward/dstnat) não são afetados.
Se a MK tiver **mais de uma rota default ativa** (duas WANs), `drop_final`, `dns_aberto` e `snmp` não são oferecidos
("faça manualmente"): o `wan()` só acha uma.

### 5. Rede de segurança (agendamento de 5 minutos)

Para correções marcadas "sim":
1. Antes de aplicar, cria `/system scheduler` `nodebeat-sec-revert-<chave>` com `interval=5m` e `on-event` que
   remove as regras com comentário `nodebeat-sec:<chave>` (e restaura o que a correção alterou) e remove a si mesmo.
2. Aplica as regras.
3. Fecha a sessão e **abre uma nova** pelo mesmo caminho (túnel/IP público). Conseguiu → remove o agendamento.
   Não conseguiu → não faz nada: em 5 min a MK desfaz sozinha. A tela mostra "Aplicado, mas o NodeBeat perdeu a MK;
   ela vai desfazer em 5 min".
- **Precisa ser verificado na primeira MK real (pedido do usuário):**
  - se o agendamento **não** roda já na criação (com `interval` e sem `start-time`, algumas versões executam
    logo; se for o caso, usar `start-time` = relógio da MK + 5 min);
  - se o `nodebeat-rw` (`read,write,api`, sem
  `policy`/`test`) consegue criar o scheduler e se o `on-event` roda com permissão para remover as regras, nas v6 e
  v7. Primeiro passo da implementação é um teste isolado disso numa MK de teste; se não funcionar, parar e voltar
  ao usuário antes de seguir.

### 6. Registro

Cada bloqueio, desbloqueio, aplicar, desfazer e "a MK desfez sozinha" vira `_registrar_alteracao` com o usuário que
clicou (ex.: "Bloqueado 203.0.113.7 (SSH, 318 tentativas), por ana").

### Quem pode

Qualquer usuário logado, igual às alterações de peer e porta (decisão do builder; trocar para só admin é uma linha).

## O que fica para o builder

- Nomes exatos de rotas, modelos e widgets; dividir `alteracoes.py` ou criar `seguranca.py` (preferível: módulo novo,
  funções puras de detecção testáveis sem MK).
- Texto exato das mensagens.
- Onde guardar o estado para desfazer (coleção nova ou documento da MK).
- Ícone da aba Ataques (traço 1,5 px, sem emoji).
