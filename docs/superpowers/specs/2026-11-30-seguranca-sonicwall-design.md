# Segurança da rede pelo SonicWall (aba Firewall)

Data: 2026-11-30 · Status: aguardando aprovação

## Intenção

O dono quer usar o NodeBeat para **segurança**. O SonicWall da sede é a borda de toda a empresa: o PPPoE do link de
internet está nele, e o resto da rede (switches, MKs, computadores, câmeras, DVRs e outros equipamentos IP) fica atrás
dele. Por ele passa todo o tráfego de entrada e de saída, então ele vê **o que acontece de suspeito com cada aparelho da
rede**, e não só com as MKs.

Hoje a aba Firewall do painel é só um texto fixo (`frontend/lib/screens/dashboard.dart:338`, "O suporte a firewall vem
na próxima etapa."). Não há cadastro, coleta nem alerta de firewall no backend.

O dono escolheu **ver e ser avisado**. Nesta fase o aviso fica **só no painel**: o firewall **não** entra no webhook
(decisão do dono em 2026-11-30). Bloquear IPs pelo NodeBeat também fica para depois.

O dono não sabe o modelo nem a versão do SonicOS e pediu **um caminho que funcione em qualquer cenário**.

## Objetivos

1. Receber do SonicWall os eventos de segurança: IPS (intrusão), Gateway Anti-Virus / anti-spyware, botnet e C&C,
   Geo-IP, logins (admin e VPN) e mudanças de configuração.
2. Dizer **qual aparelho** está envolvido em cada evento: o interno (computador, câmera, DVR) e, quando houver, o externo
   (IP e país).
3. Montar a lista de aparelhos da rede automaticamente (IP, MAC, fabricante), com apelido editável no painel.
4. Destacar no painel o que for grave (regras abaixo), sem virar spam.
5. Avisar quando o SonicWall **parar de mandar eventos**: um vigia mudo é pior que nenhum.
6. Funcionar em qualquer SonicOS (5, 6 ou 7). O que só a API dá é bônus, ligado sozinho quando a API responde.

## Fora do escopo

- **Bloquear IP** ou alterar qualquer coisa no SonicWall. O NodeBeat só lê.
- **Saúde interna dos aparelhos**: HD do DVR com defeito, câmera sem gravar, disco cheio no PC. Isso não passa pelo
  SonicWall como evento de segurança. Seria outro projeto.
- Consumo de banda por aparelho, relatórios de navegação e filtro de conteúdo.
- Mais de um firewall. O modelo de dados não impede, mas a tela e os testes cobrem um.
- Derrubar usuário da VPN ou qualquer outra ação no firewall (segue só leitura).

## O que tornaria isso um fracasso

- **Spam de alertas.** Se o painel acender toda hora, vão parar de olhar. Cada regra tem dedupe por aparelho e janela.
- **Guardar a navegação dos funcionários.** O receptor descarta o que não é evento de segurança (conexões normais, sites
  visitados, filtro de conteúdo) **antes** de gravar.
- **Derrubar o syslog das MKs.** O volume do SonicWall não pode encher a fila nem o limite por segundo das MKs.
- **Vigia mudo sem ninguém perceber.** Se a configuração de syslog do SonicWall mudar, ou ele reiniciar sem voltar a
  mandar, o NodeBeat precisa avisar.
- **Derrubar quem está no painel web do SonicWall.** Em algumas versões, o login pela API derruba a sessão do admin. A
  API só é usada com um usuário próprio, só leitura, com poucas consultas por dia, e pode ser desligada no cadastro.

## Restrições

- Backend Python (FastAPI + Mongo + Redis), worker e serviço `syslog` já existentes. Front em Flutter web com o design
  system do NodeBeat (Trade UI), nos dois temas.
- O serviço `syslog` (`backend/nodebeat/syslog.py`) aceita só origens conhecidas (`mapa_ips`), limita 50 msg/s por
  origem e grava em lotes na coleção `eventos` (TTL `NODEBEAT_SYSLOG_DIAS`, padrão 30).
- SNMP sem dependência nova: `backend/nodebeat/snmp.py` (`get`/`walk`, v2c), já usado nos switches.
- Fabricante pelo MAC **sem serviço externo**: a tabela OUI vai em `backend/nodebeat/dados/`, como o `geoip-pais.csv.gz`.
- Senhas e communities cifradas com `crypto.encrypt` e `NODEBEAT_SECRET_KEY`, como as senhas das MKs.
- **Sem webhook nesta fase:** nenhum alerta do firewall vai para `webhook.enqueue`.
- IPs reais nunca no repositório: só no cadastro e em `deploy/.env` do CT 119.
- Deploy pelo procedimento de sempre no CT 119, com aprovação.

## Abordagens consideradas

| | Como funciona | Prós | Contras |
|---|---|---|---|
| **A. Syslog + SNMP + API opcional (escolhida)** | Eventos pelo syslog; lista de aparelhos pela tabela ARP via SNMP (MIB-II padrão); licenças e nomes de DHCP pela API quando ela responder | Funciona em qualquer SonicOS; reaproveita o receptor de syslog e o `snmp.py`; a API é só bônus | O texto do syslog muda entre versões: o leitor usa os campos estáveis (`m=`, `c=`, `src=`, `dst=`) e é testado com logs reais |
| B. Tudo pela API REST do SonicOS | Consulta periódica de logs e relatórios pela API | Dados organizados | Só a partir do 6.5.4; login da API pode derrubar o admin do painel web; não serve para "qualquer cenário" |
| C. Ferramenta pronta (Graylog, Wazuh) | Servidor à parte recebe e analisa | Muita coisa pronta | Mais um servidor para manter; alertas fora do webhook e do mapa do NodeBeat |

O dono deixou a escolha comigo, e fui com **A**.

## Decisões do dono

- Foco em segurança, não em disponibilidade.
- Ver e ser avisado, **só no painel**; sem webhook e sem bloqueio nesta fase.
- Todos os aparelhos da rede, não só as MKs.
- Caminho que funcione sem saber o modelo e a versão.

## Como funciona (proposta)

### 1. Cadastro do firewall

Um registro `firewalls` no Mongo: nome, IP da LAN (origem do syslog e alvo do SNMP), community SNMP (cifrada) e,
opcionalmente, URL, usuário e senha da API (cifrada). Tela de cadastro na aba Firewall, no lugar do texto fixo, com um
cartão "Como configurar o SonicWall" com os passos abaixo.

**No SonicWall** (passos que o dono faz uma vez, descritos na tela):
- Log → Syslog: servidor = IP do CT 119, porta 514 UDP, formato **Enhanced Syslog** (`id=… sn=… m=… c=… src=… dst=…`).
- Log → Settings: mandar ao syslog só as categorias de segurança (Security Services, Attacks, Botnet, Geo-IP,
  Authentication/User, VPN, System/Administration). Conexões normais ficam de fora.
- SNMP: habilitar v2c só leitura, com acesso só do IP do CT 119.
- API (opcional): habilitar e criar um usuário próprio só leitura.

### 2. Receber os eventos (serviço `syslog`)

- `mapa_ips` passa a conhecer o IP do firewall como `fw:<id>`.
- Um leitor próprio para SonicWall (`sonicwall.py`, puro, sem I/O) transforma a linha em evento:
  `{origem: "fw", fw_id, categoria, msg_id, prioridade, src_ip, src_porta, src_iface, dst_ip, dst_porta, dst_iface, texto}`.
  A **classificação usa o número da mensagem (`m=`) e a categoria (`c=`)**, que são estáveis entre versões, e não o texto.
- O que não for de segurança é descartado antes da fila, como o `ruido` das MKs.
- O firewall tem **limite e contador próprios**, separados dos das MKs (proposta: 200 msg/s), para não disputar a fila.
- Grava na mesma coleção `eventos`, com o mesmo TTL.

### 3. Aparelhos da rede (worker)

- A cada 10 min, o worker lê a tabela ARP do SonicWall por SNMP (`ipNetToMediaPhysAddress`, `1.3.6.1.2.1.4.22.1.2`) e
  atualiza a coleção `aparelhos`: MAC (chave), IP atual, fabricante (tabela OUI), visto pela primeira e última vez e
  apelido.
- Se a API responder, os nomes do DHCP completam o nome do aparelho.
- Um evento chega com IP; o painel e o alerta resolvem IP → aparelho pela tabela atual. O MAC é a chave porque o IP muda.
- O apelido é editado no painel e nunca é sobrescrito pela leitura automática.

### 4. Alertas no painel (worker)

O worker avalia as regras e grava alertas abertos (coleção ou chave Redis própria, a critério de quem constrói). Cada
alerta tem `tipo` = nome da regra, o aparelho interno, `inicio` e `detalhe` em português legível ("DVR recepção (Hikvision · 192.168.x.x)
contatou servidor de botnet em 45.x.x.x, Rússia").

Regras propostas (minha escolha; o dono pode ajustar):

| Regra | Quando | Dedupe |
|---|---|---|
| `botnet` | aparelho interno contatou botnet ou C&C | 1 por aparelho a cada 6 h |
| `malware` | antivírus ou anti-spyware barrou algo num aparelho interno | 1 por aparelho a cada 6 h |
| `ataque_interno` | IPS pegou ataque com **origem** interna (aparelho atacando) | 1 por aparelho a cada 6 h |
| `admin_externo` | login de admin no SonicWall aceito vindo de fora das redes da sede | sempre |
| `admin_forca_bruta` | 10 ou mais falhas de login de admin ou VPN em 10 min | 1 a cada 1 h |
| `config_alterada` | mudança de configuração no SonicWall | 1 a cada 30 min (junta as mudanças) |
| `surto_ataques` | ataques recebidos acima do habitual (mesma conta do painel de eventos) | 1 a cada 6 h |
| `firewall_mudo` | nenhum evento do SonicWall há 30 min | 1 por silêncio; fecha sozinho quando voltar a chegar |
| `licenca_vencendo` | serviço de segurança vence em 30 dias ou menos (**só com API**) | 1 por serviço por semana |

Os ataques recebidos (IPS de fora para dentro) entram no painel e no mapa, mas **não** viram alerta um a um: só o surto.

Onde o alerta aparece: no topo da aba Firewall (lista de alertas abertos, com botão "visto") e como contador no item
Firewall da barra lateral, para ser notado de qualquer tela. O formato do alerta segue o de `Event.to_payload()`
(`evento: "seguranca"`), para que ligar o webhook depois seja só enfileirar.

### 5. Tela (aba Firewall)

**Etapa 1:** cadastro, o cartão de configuração, o status do firewall (última mensagem recebida, SNMP ok, API ok ou
"API indisponível nesta versão"), a lista de aparelhos (com apelido editável e contagem de eventos 24 h) e a lista dos
últimos eventos de segurança, com filtro por aparelho e por tipo.

**Etapa 2:** painel de segurança no estilo da tela Eventos (cards por tipo, "acima do habitual", top aparelhos e países),
ataques recebidos pelo SonicWall no mapa de ataques e na TV.

```
Firewall · SonicWall sede                      ● recebendo há 2 min · SNMP ok · API indisponível
┌ Aparelhos (148) ───────────────────────┐ ┌ Últimos eventos ──────────────────────────────┐
│ DVR recepção   Hikvision  .52   3 ⚠    │ │ 10:42 botnet   DVR recepção → 45.x.x.x  RU   │
│ PC financeiro  Dell       .31   1      │ │ 10:15 malware  PC financeiro  Trojan.X       │
│ Intelbras      Intelbras  .47   0      │ │ 09:58 ips      185.x.x.x CN → .52:554        │
└────────────────────────────────────────┘ └───────────────────────────────────────────────┘
```

### 6. Monitoramento ampliado (decisão do dono em 2026-11-30: "coloca os 7 pontos")

| # | O que | Fonte | Alerta no painel |
|---|---|---|---|
| 1 | **Aparelho novo na rede**: MAC nunca visto na ARP | SNMP (ARP, seção 3) | `aparelho_novo`. A primeira leitura depois do cadastro é a linha de base e não alerta |
| 2 | **Túneis VPN do lado da sede**: ativos, quedas e motivo da falha | syslog (categoria VPN) + SNMP (tabela de SAs do SonicWall) | `tunel_caiu`, com o motivo do syslog quando houver |
| 3 | **Usuários conectados na VPN remota** (SSL VPN / Global VPN): quem, de onde (IP e país), desde quando | API (lista ao vivo) + syslog (logins) | `vpn_login_estranho`: login de VPN aceito vindo de país fora do Brasil ou entre 0h e 5h (BRT) |
| 4 | **Link de internet**: PPPoE caiu/reconectou, IP público mudou, failover | syslog (PPPoE, WAN failover) + SNMP (`ifOperStatus`) | `wan_caiu`, `ip_publico_mudou`, `failover` |
| 5 | **Saúde do firewall**: CPU, memória e conexões simultâneas | SNMP (MIB da SonicWall, `1.3.6.1.4.1.8741.1.3.1`) | `conexoes_surto`: conexões acima de 3x a média de 7 dias no mesmo horário; `cpu_alta`: CPU ≥ 90% por 10 min |
| 6 | **Licenças e firmware**: vencimento dos serviços de segurança e versão | API | `licenca_vencendo` (30 dias) |
| 7 | **Banda por interface**: entrada e saída de cada link e rede | SNMP (`ifHCInOctets`/`ifHCOutOctets`) | sem alerta nesta fase, só o gráfico |

Os itens que dependem da API (3 ao vivo e 6) aparecem como "API indisponível" quando ela não responder, e o resto segue
funcionando. A API é acessada com um administrador **só leitura**, para não disputar a sessão de quem configura o
firewall.

## Etapas

1. **Amostra real (antes de qualquer código de leitura):** configurar o syslog do SonicWall para o CT 119, capturar
   alguns dias de mensagens reais e anotar a versão do SonicOS. O leitor e os testes são feitos em cima dessa amostra
   (sem IPs reais no repositório).
2. Etapa 1: cadastro, receptor, aparelhos, alertas e os 7 itens da seção 6 (inclusive a API opcional).
3. Etapa 2: painel de segurança no estilo da tela Eventos, ataques no mapa e na TV.

## Respostas à revisão (minhas escolhas, marcadas para o dono conferir)

- **Onde fica o CT 119:** na LAN da sede, atrás do SonicWall (`deploy/README.md`: "alcançável pelo SonicWall"). O syslog
  do SonicWall chega com o IP da interface LAN dele, que é o IP do cadastro, e o SNMP vai para o mesmo IP. O tráfego do
  próprio NodeBeat não é evento de segurança e já cai no descarte.
- **Alcance da lista de aparelhos:** cobre quem o SonicWall vê na ARP, ou seja, toda sub-rede ou VLAN em que ele é o
  gateway. Um aparelho atrás de outro roteador com NAT aparece como esse roteador. As MKs dos condomínios ficam fora: são
  redes de clientes, com o monitoramento que já existe. Evento com IP fora da ARP aparece só com o IP, sem aparelho.
- **Etapa do plano:** o plano cobre a Etapa 1. A primeira tarefa é um modo de captura crua no receptor (origem = IP do
  firewall, grava as linhas brutas por alguns dias, com TTL curto). O leitor começa pela lista de `m=` da documentação do
  SonicOS e é ajustado com a amostra antes do deploy final.
- **SonicWall já cadastrado como equipamento:** se existir um equipamento com o mesmo IP, o firewall tem prioridade no
  `mapa_ips` para o syslog. O equipamento continua no mapa e na TV, como hoje.

## Deixado para quem constrói

- Nomes de coleções, campos e rotas, seguindo os padrões do código.
- A lista exata de `m=` por regra, tirada da amostra real e da documentação de log events do SonicOS.
- O formato da tabela OUI em `dados/` e como atualizá-la.
- O limite por segundo do firewall, depois de medir a amostra.
