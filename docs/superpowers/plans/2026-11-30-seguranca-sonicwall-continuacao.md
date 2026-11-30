# Aba Firewall (SonicWall): continuação

Data: 2026-11-30 · Ramo: `feat/seguranca-sonicwall` (11 commits locais, sem push)

## Onde paramos

- O código está pronto e foi revisado: tarefas 1, 2 e 4 a 9 do plano `2026-11-30-seguranca-sonicwall.md`.
  - Backend: 741 testes passando.
  - Front: 400 testes passando; `flutter analyze` limpo.
- **Pendentes:**
  - Tarefa 3: amostra real do syslog.
  - Tarefa 10: deploy e conferência.
- **Esperando:**
  - a equipe do firewall aplicar o texto de ajustes (syslog, categorias, SNMP, API) que foi encaminhado em 30/11;
  - a aprovação do dono para o deploy.
- Registro detalhado das decisões: `.superpowers/sdd/2026-11-30-seguranca-sonicwall/progress.md` (fora do git).

## O que pedir ou receber da equipe do firewall

1. **Versão do SonicOS** e modelo do equipamento.
2. **IP da interface LAN** do SonicWall (a origem do syslog).
3. **Confirmação** de que fizeram cada ajuste:
   - syslog Enhanced para `NODEBEAT_SYSLOG_BIND_IP`, porta 514/UDP;
   - categorias de segurança enviadas, e Connections/Traffic e Content Filter fora;
   - SNMP v2c só leitura;
   - opcional: API do SonicOS com um administrador só leitura.
4. **Community SNMP** e **usuário/senha da API**: chegam por canal seguro e vão **direto no cadastro do NodeBeat**. Nunca pelo chat nem pelo git.

## Passos quando responderem

1. **Deploy com captura**, só com a aprovação do dono:
   - no CT 119, `deploy/.env` com `NODEBEAT_FW_CAPTURA=1`;
   - deploy pelo procedimento de sempre (`git archive` + `docker compose -f deploy/compose.yml --env-file deploy/.env up -d --build`);
   - `conntrack -D -p udp --dport 514` no host depois que o `syslog` subir;
   - conferir que `NODEBEAT_IPS_PUBLICOS_SEDE` tem o IP público da sede, que é o que faz o login vindo da WAN contar como externo.
2. **Cadastrar o firewall** na aba Firewall com o IP da LAN e a community. Se houver API, o usuário e a senha vão em Editar.
3. **Conferir a chegada:**
   - `db.eventos_fw.countDocuments()` > 0;
   - se não chegar nada, o log do `syslog` mostra `('desconhecido', '<ip>')`, e esse IP é o que vai no cadastro;
   - `SNMP ok` na tela; aparelhos aparecendo depois de cerca de 10 min.
4. **Depois de 2 ou 3 dias de captura (Tarefa 3):**
   - exportar uma linha `bruto` de cada `m=` distinto;
   - anonimizar: IPs para as faixas de exemplo, `sn=` para `C0EAE4000000`, usuários para `admin`/`usuario1`;
   - juntar em `backend/tests/amostras_sonicwall.txt` (comentário `# m=<n> <tipo>` antes de cada linha);
   - ajustar `_POR_MSG_ID` em `backend/nodebeat/sonicwall.py` até `test_classifica_amostra` passar.
   - Medir também:
     - a frequência dos eventos de segurança (se o "firewall mudo" está calibrado);
     - o volume de ruído IKE e de IPS de entrada por dia;
     - em que posição da mensagem de PPPoE conectado vem o IP público (`alertas_fw.ip_pppoe`).
5. **Conferir no aparelho real (Tarefa 10):**
   - um walk SNMP dos OIDs em `backend/nodebeat/fw_snmp.py` (`OIDS`): CPU, RAM, conexões, interfaces, tabela de SAs nas colunas 2 e 14;
   - se a tabela de SAs inclui clientes Global VPN, porque eles gerariam "túnel caiu" falso;
   - os caminhos da API em `backend/nodebeat/sonicos_api.py` (`CAMINHOS`) e os nomes dos campos das respostas;
   - anotar a versão e o que mudou no commit.
6. **Fechar:**
   - `NODEBEAT_FW_CAPTURA=0` e novo deploy;
   - teste de mudo: desligar o syslog no SonicWall e ver `firewall_mudo` em até 30 min, e fechar quando voltar;
   - painel web do SonicWall continua logado durante as consultas da API;
   - finalizar o ramo (merge na `main`), só com o OK do dono.

## Pequenos ajustes registrados para depois

- Cursor `> recebido_em` com `limit 5000` pode pular um evento no mesmo milissegundo da borda.
- `syslog.gravar` grava MKs e firewall no mesmo `try`: se a gravação das MKs falhar, o lote do firewall se perde junto.
- Sem teto de datagramas por segundo do firewall antes do parse.
- Linhas brutas do modo captura ficam 30 dias (`syslog_dias`).
- Contagem de eventos 24 h por aparelho carrega todos os eventos (trocar por `$group`).
- Dedupe dos alertas por IP, não por MAC.
- Filtro por IP em `/eventos` sem índice.
- API do SonicOS consultada a cada 5 min. O spec falava em "poucas por dia"; o dono decide.

## Ideia anotada para depois do SonicWall

Monitorar os port forwards das MKs (DVRs e câmeras expostos):
- inventário dos forwards;
- alerta de forward novo;
- volume por porta pelos contadores;
- marcar os forwards "abertos para o mundo".
