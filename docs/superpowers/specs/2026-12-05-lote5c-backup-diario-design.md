# Lote 5c: backup diário das MKs (design)

Pedido 10 da lista de 03/12 (`docs/2026-12-03-lista-melhorias-original.md`): "PODER FAZER UM BACKUP DAS MKS, SWITCHS E SE POSSÍVEL FIREWALL (...) DIARIO E SALVAR NO SERVIDOR NO NODEBEAT, SEMPRE 3 BACKUPS, NO 4, O PRIMEIRO BACKUP É APAGADO DO SERVIDOR E DA ESPAÇO PARA O NOVO."

## Intenção (palavras do dono, 05/12)

O backup serve para **os três casos**:
1. **A MK foi resetada e volta a mesma:** restaurar tudo, até as senhas. É o `.backup`.
2. **Trocar por outro modelo:** só a configuração em texto serve. É o `.rsc` (`/export`).
3. **Descobrir o que alguém mudou:** comparar o backup de hoje com o anterior.

Por isso, **os dois formatos** em todo backup.

## Escopo

- **Dentro:** todas as MKs cadastradas, 1x por dia, sempre os 3 backups mais recentes de cada uma (o 4º só apaga o mais antigo depois de chegar inteiro).
- **Fora (proposta aceita pelo dono):**
  - **Dell:** volta quando houver um usuário SSH somente leitura nele (hoje só há SNMP, que não baixa a configuração).
  - **UniFi:** o controlador já faz o backup deles.
  - **Firewall:** outra fase, como o pedido diz.
  - **MKs sem túnel IPsec (`sem_ipsec`, decisão do dono 05/12):** hoje 5 delas (Z - Convivence, DRUMMOND, UNOCHAPECO, BASE - XANXERE, ANA CURITIBANOS) só são alcançadas pelo IP público e não chegam ao servidor. Expor o receptor exigiria NAT no SonicWall, que fica de lado por enquanto. Elas ficam **sem backup**: a rotina pula as MKs `sem_ipsec`, e o card mostra "Sem túnel: backup quando houver caminho". Não contam como falha nem ganham o selo. A MK interna (`interna`) alcança o servidor pela LAN e entra normalmente. Também pula quando o túnel estiver fora (a rotina só usa o caminho do túnel, nunca o IP público).

## Quem pode o quê (decisão do dono, 05/12)

- **Só administradores** (`auth.admin_user`): baixar `.backup` ou `.rsc`, ver "Mudanças" e "Fazer backup agora".
- Os outros usuários veem a lista de backups (data e tamanho) e o aviso de falha, sem os botões.

## O que a recon mostrou (05/12, só leitura nas MKs)

- 28 de 29 MKs responderam. A maioria é **RouterOS v6** (6.47 a 6.49); 10 são v7 (7.6 a 7.24).
- Na v6 a API **não lê arquivos** (`/file/read` não existe). FTP e SSH estão **desligados** em boa parte delas, e a tela de Segurança manda desligar.
- As MKs já alcançam o servidor pelo túnel: o syslog delas chega em `NODEBEAT_SYSLOG_BIND_IP` (192.168.1.253).

## Abordagens consideradas

- **A. A MK envia o arquivo ao NodeBeat por SFTP (escolhida pelo dono).** O NodeBeat pede, pela API, que a MK gere os arquivos e os envie com `/tool fetch mode=sftp upload=yes` a um receptor SFTP do servidor. Funciona na v6 e na v7, não liga FTP nem SSH na MK e o tráfego vai dentro do túnel. Custo: um serviço novo no servidor.
- **B. Ligar o FTP da MK por alguns minutos e baixar.** Mexe no FTP das 29 MKs todo dia; se cair no meio, o FTP fica ligado. Rejeitada.
- **C. Como A, mas com receptor FTP.** Senha em texto aberto e portas passivas brigando com o Docker. Sem vantagem sobre A.

## Como funciona (decidido)

### Receptor SFTP (serviço novo)

- Serviço novo no compose, `backup`, com o mesmo `build: ../backend` e `cap_drop: [ALL]`. Escuta **só** em `${NODEBEAT_SYSLOG_BIND_IP}:2222`, o IP que as MKs já alcançam.
- Biblioteca: `asyncssh` (dependência nova; não há servidor SFTP na stdlib).
- Chave do servidor gerada na 1ª subida e guardada no volume, para não mudar a cada deploy.
- **Login:** usuário `mk-<id>` e uma **senha de uso único**, gerada pelo worker para aquela MK naquela noite e guardada no Redis só como hash, com validade de 15 minutos. Qualquer outro login é recusado.
- **Só escrita**, só os dois nomes de arquivo esperados, na pasta daquela MK; sem shell, sem listar, sem ler, sem `..`. Limite de 50 MB por arquivo.
- Volume novo `backups`, montado no `backup` (recebe), no `worker` (cifra e gira) e na `api` (baixa e compara).

### Rotina (worker)

- Todo dia às **03:00 (America/Sao_Paulo)**, com marca diária no Mongo (como o `api_diario_em` das regras de entrada do SonicWall), numa tarefa à parte que **nunca** atrasa o ciclo de monitoramento.
- Para cada MK (algumas em paralelo), com o usuário de alterações `nodebeat-rw`:
  1. `/system/backup/save name=nb-backup dont-encrypt=yes` e `/export file=nb-export` (na v7, com `show-sensitive`, para o `.rsc` restaurar as senhas também).
  2. Espera os dois arquivos aparecerem em `/file` com tamanho estável.
  3. Gera a senha de uso único e roda `/tool fetch mode=sftp upload=yes address=<bind ip> port=2222 user=mk-<id> password=<senha> src-path=<arquivo> dst-path=<nome>` para cada arquivo.
  4. **Sempre** (mesmo com falha) apaga `nb-backup.backup` e `nb-export.rsc` da MK.
  5. Confere se os dois arquivos chegaram com o tamanho que a MK informou. Só então **cifra** (Fernet com `secret_key`, como as senhas), grava em `backups/<mk_id>/` e registra o backup no banco (data, tamanhos, sha256).
  6. Só depois disso apaga os mais antigos, deixando **3**.
- **Falha** (MK fora, permissão, envio não chegou): grava o motivo no estado de backup da MK. Os 3 anteriores ficam intactos. Nova tentativa só na noite seguinte ou pelo botão "Fazer backup agora".
- **Permissão:** se o `nodebeat-rw` não puder usar `/tool fetch` (ou salvar backup), a mensagem diz o comando para ajustar o grupo, como já é feito com `ftp` e `sensitive` (`_MSG_FTP` em `api.py`).

### Tela

Card **"Backups"** no detalhe da MK:
```
┌─ Backups ─────────────────────────────────────────────┐
│ ! Último backup falhou há 1 d: MK fora do ar          │
│ 05/12 03:02   312 KB · 48 KB   [Baixar ▾]  Mudanças   │
│ 04/12 03:01   311 KB · 48 KB   [Baixar ▾]  Mudanças   │
│ 03/12 03:02   311 KB · 47 KB   [Baixar ▾]             │
│ Próximo: hoje 03:00            [Fazer backup agora]   │
└───────────────────────────────────────────────────────┘
```
- **Baixar:** `.backup` (restaurar na mesma MK) ou `.rsc` (outro modelo). O arquivo sai decifrado só no download. Cada download entra no histórico da MK, com quem baixou.
- **Mudanças:** compara o `.rsc` com o do backup anterior e mostra só as linhas que entraram (verde) e saíram (vermelho), com paginação. Ignora a linha de data que o `/export` põe no topo.
- **Lista de MKs:** selo "backup falhou" na MK cujo último backup falhou.
- Trade UI: tokens, dois temas, números tabulares, sem emoji.

## Decisões minhas depois da revisão (05/12; marcar para o dono)

- **Um backup por dia por MK:** "Fazer backup agora" substitui o backup daquele dia (se houver) e a rotina das 03:00 pula a MK que já tem backup no dia. Assim, apertar o botão várias vezes nunca apaga os dias anteriores, que são a base para ver o que mudou. Os 3 guardados são sempre de 3 dias diferentes.
- **Sem senha do `nodebeat-rw`:** conta como falha, com a mensagem de cadastrar a senha (hoje todas as 29 têm).
- **`fetch` recusado ou sem suporte na versão:** falha com a mensagem do que ajustar (grupo do usuário ou atualizar o RouterOS). Não há plano B: ligar FTP é antiobjetivo.

## Antiobjetivos (falharia mesmo funcionando)

- Ligar FTP ou SSH em alguma MK.
- Deixar arquivo de backup na MK depois da rotina.
- Apagar um backup antigo antes de o novo estar inteiro no servidor.
- Backup legível no disco do servidor (eles têm senhas e a chave do IPsec).
- Receptor que aceite login sem a senha de uso único, ou que deixe ler ou listar arquivos.
- Rotina de backup atrasar o monitoramento.

## Teste de 05/12 (KALAHARI, COSMOBRITA, PLAZA)

- **`/tool fetch` exige a policy `test`** no grupo `nodebeat-rw` (sem ela: "not enough permissions"). Adicionada pelo NodeBeat, com registro no histórico, na KALAHARI, COSMOBRITA e PLAZA. As outras MKs precisam dela também: a rotina detecta a falta e o card mostra o comando (`/user group set nodebeat-rw policy=read,write,api,policy,ftp,sensitive,test`) e um botão para o admin adicionar pelo NodeBeat.
- **Device-mode `home` bloqueia o `fetch`** na v7 ("not allowed by device-mode"), e só se muda com acesso físico. Hoje: NDTV, RESERVA DO LAGO, FEAT COLIVING, KALAHARI e GRAN PALAZZO (as 5 já anotadas para liberar em campo). A rotina pula essas MKs, sem contar como falha, e o card mostra "Envio bloqueado pelo device-mode da MK".
- **A porta 2222 passa:** COSMOBRITA (v7) e PLAZA (v6) buscaram um arquivo em `192.168.1.253:2222` pelo túnel. A origem chega com NAT (192.168.60.250 e 192.168.50.254), então o receptor **não** pode filtrar pelo IP da MK: a senha de uso único é o que identifica a MK.

## Riscos a confirmar na 1ª MK de teste

- Se o `fetch` com `mode=sftp upload=yes` funciona nas versões mais antigas (6.47).

## Deixado para quem constrói

- Quantas MKs em paralelo, tempos de espera e nomes internos.
- Formato exato do JSON e da coleção.
