# Implantação do NodeBeat

Quatro pastas importam: `deploy/` (compose, nginx, `.env`, certificado), `backend/`, `frontend/` e o script RouterOS.
Só o nginx (`web`) escuta fora; Mongo, Redis, API e worker ficam na rede interna do compose.

## 1. VM (Proxmox)

1. Crie uma VM Linux com Docker e o plugin Compose, alcançável pelo SonicWall (IP `<IP_DA_VM>`).
2. Clone o repositório na VM.
3. `cp deploy/.env.example deploy/.env` e preencha tudo (veja os comentários no arquivo). As URLs do Mongo e do Redis são montadas no `compose.yml` a partir de `MONGO_PASSWORD` e `REDIS_PASSWORD`; gere essas senhas com `openssl rand -hex 32`. `NODEBEAT_BIND_IP` = `<IP_DA_VM>`.
   `MONGO_PASSWORD` só vale na primeira inicialização do volume do Mongo (`MONGO_INITDB_*`): trocá-la depois quebra a autenticação, a menos que o usuário seja alterado dentro do Mongo.
   A rede do compose usa a sub-rede fixa `172.30.0.0/24` (em `compose.yml`, junto com `--forwarded-allow-ips` da api); troque se colidir com a rede da VM.
   **Trocar a `NODEBEAT_SECRET_KEY` depois inutiliza as senhas de MK já guardadas** (é preciso recadastrá-las).
   `NODEBEAT_SEDE_REDES` = redes da sede (CIDRs separados por vírgula): o inventário de rede avisa quando a faixa de uma MK sobrepõe uma delas. `NODEBEAT_INVENTARIO_S` (padrão 3600) é o intervalo da leitura das MKs.
4. Certificado autoassinado:
   ```sh
   mkdir -p deploy/certs
   openssl req -x509 -newkey rsa:2048 -days 825 -nodes -subj "/CN=nodebeat" \
     -addext "subjectAltName=IP:<IP_DA_VM>" \
     -keyout deploy/certs/nodebeat.key -out deploy/certs/nodebeat.crt
   ```
   `deploy/certs/` é ignorado pelo git: nunca commite a chave.
5. Suba: `docker compose -f deploy/compose.yml --env-file deploy/.env up -d --build`
   (o build do frontend clona o Flutter 3.50.0 do GitHub; o primeiro build leva ~10 min).
6. Primeiro usuário:
   `docker compose -f deploy/compose.yml --env-file deploy/.env exec api python -m nodebeat.cli create-user admin`
7. Abra `https://<IP_DA_VM>` (aceite o certificado autoassinado) e entre.

### Em CT LXC do Proxmox (em vez de VM)

Funciona num CT Debian 12 sem privilégios, com estes ajustes:

- `features: nesting=1,keyctl=1` e `lxc.apparmor.profile: unconfined` no `/etc/pve/lxc/<ID>.conf`; sem o AppArmor liberado o runc não inicia containers.
- **4 GB de RAM**. A tela **não** é compilada no servidor: `bash deploy/deploy.sh` compila na máquina de quem publica (precisa do Flutter 3.50.0) e manda pronta. Compilar no CT esgotou a memória e derrubou o NodeBeat em 05/12/2026.
- **Faixa do Docker**: se alguma rede de MK cair em `172.17.0.0/16` (padrão do `docker0`), troque em `/etc/docker/daemon.json`, por exemplo `{"bip":"10.250.0.1/24","default-address-pools":[{"base":"10.251.0.0/16","size":24}]}`.
- **Origem coberta pelo IPsec**: se os túneis das MKs só aceitam uma rede da sede (ex.: `<REDE_SEDE_IPSEC>`), dê ao CT uma 2ª placa nessa rede (`<IP_CT_IPSEC>`) e um serviço no boot com rotas para as redes das MKs saindo com essa origem, mais SNAT dos containers (o MASQUERADE do Docker usaria o IP da outra placa):
  ```sh
  # + cada rede de NODEBEAT_REDES_TUNEL_EXTRA (LAN de MK fora da faixa privada)
  for n in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16; do
    ip route replace $n via <GATEWAY_SEDE> dev eth0 src <IP_CT_IPSEC>
    iptables -t nat -C POSTROUTING -o eth0 -d $n -j SNAT --to-source <IP_CT_IPSEC> 2>/dev/null \
      || iptables -t nat -I POSTROUTING 1 -o eth0 -d $n -j SNAT --to-source <IP_CT_IPSEC>
  done
  # antes das regras acima: tráfego para a própria LAN do CT não leva SNAT
  iptables -t nat -C POSTROUTING -o eth0 -d <REDE_LAN_CT> -j RETURN 2>/dev/null \
    || iptables -t nat -I POSTROUTING 1 -o eth0 -d <REDE_LAN_CT> -j RETURN
  ```
- O worker pinga com `net.ipv4.ping_group_range` (já no `compose.yml`), que funciona no LXC; `NET_RAW` não chega ao usuário não-root do container ali.

## 2. Cada MikroTik

No painel, abra **Preparar MK** (ícone de terminal no topo) e siga o passo a passo: copie o script e cole no terminal da MK (Winbox → New Terminal, logado como admin). Ele descobre sozinho a versão, a WAN, o IP público e o IP do túnel, cria o usuário `monitor` (grupo `read,api,reboot`), libera a `api-ssl` e o ping só para o NodeBeat e, no fim, mostra os dados do cadastro. Se algo não bater (sem rota padrão, duas WANs), para antes de alterar qualquer coisa.

- A página precisa de `NODEBEAT_IP_ORIGEM` (IP com que o NodeBeat chega na MK pelo túnel) e `NODEBEAT_IPS_PUBLICOS_SEDE` (IPs públicos de saída da sede, separados por vírgula, para a regra de ping) no `deploy/.env`.
- MK na mesma rede da sede (sem IPsec, acessada pelo IP interno): defina `NODEBEAT_IP_LAN_SEDE` = IP/máscara do NodeBeat nessa rede (ex.: `192.168.60.29/24`). O script reconhece a MK com endereço nessa rede, libera esse IP na api-ssl, no usuário `monitor` e no firewall, e manda escolher **Rede da sede** no cadastro.
- **IP do túnel** no cadastro = o IP da LAN da MK dentro da rede do IPsec; **IP público** = o IP fixo da WAN (para distinguir "VPN caiu" de "Offline"). O script mostra os dois.
- MK já cadastrada antes do botão Reiniciar: a página tem o comando de uma linha que só libera o reinício.

## 3. SonicWall

Regra de saída: origem = `<IP_DA_VM>`, destino = redes dos condomínios, serviços TCP 8729 + ICMP. Nada mais.

### SonicWall: syslog e SNMP (aba Firewall)

O NodeBeat só lê o SonicWall. No SonicWall (feito uma vez pela equipe do firewall):

- **Syslog:** servidor = `NODEBEAT_SYSLOG_BIND_IP`, porta 514/UDP, formato **Enhanced Syslog**.
- **Categorias enviadas:** Security Services (IPS, GAV, Anti-Spyware, Botnet, Geo-IP, Capture ATP), Attacks,
  Users/Authentication (admin e VPN), System/Administration, VPN (IKE/IPsec) e Network (PPPoE, WAN failover, link).
  Connections/Traffic e Content Filter (navegação dos usuários) não precisam vir. Na sede eles vêm (o filtro é
  global no SonicWall e cortaria o outro syslog da equipe), e o NodeBeat descarta `m=97/98/537` na entrada, sem gravar.
- **SNMP v2c só leitura**, community própria, hosts = `NODEBEAT_BIND_IP` e `NODEBEAT_SYSLOG_BIND_IP`, SNMP liberado
  em Management na interface LAN.
- **API do SonicOS (opcional):** habilitada com HTTP Basic, administrador local só leitura dedicado ao NodeBeat.

No NodeBeat: cadastrar o firewall na aba Firewall com o IP da LAN do SonicWall (a origem do syslog) e a community.

**Amostra real:** `NODEBEAT_FW_CAPTURA=1` no `deploy/.env` grava toda linha do firewall com o texto bruto (campo
`bruto` em `eventos_fw`), inclusive a que não é de segurança. Com Connections chegando (~600/s na sede), isso grava até
200 linhas/s: use só por alguns minutos e volte a `0`. Se nada chegar, o log do `syslog` mostra `('desconhecido', '<ip>')`: o SonicWall manda com outro IP de
origem, que é o que vai no cadastro.

### TV pública do SonicWall (`/tv/sonicwall`)

Geo-IP (`m=1198`) e Botnet (`m=1200`) vindos de IP público não viram evento um a um: o `syslog` conta por (tipo, IP) e
grava um lote a cada 10 s em `ataques_sonicwall` (retenção `NODEBEAT_SYSLOG_DIAS`). A TV lê
`/api/tv/sonicwall/ataques` e `/api/tv/sonicwall/tops`, públicas como `/api/tv/*`, sem destino, porta nem regra.

Conferir depois do deploy: no log do `syslog`, `descartes` com `('nao_seguranca', '<fw_id>')`; em ~10 s,
`db.ataques_sonicwall.countDocuments()` > 0; abrir `https://<domínio>/tv/sonicwall`; `docker stats` do `syslog` a
~600 msg/s.

## Eventos (syslog)

**Atenção:** acrescente `NODEBEAT_SYSLOG_BIND_IP` ao `deploy/.env` ANTES de rodar qualquer `docker compose` com o compose novo. O compose usa `${NODEBEAT_SYSLOG_BIND_IP:?}`, então sem a variável todo comando falha, inclusive para api, worker e rollback.

O serviço `syslog` recebe o syslog UDP das MKs (host 514 -> container 5514) no IP `NODEBEAT_SYSLOG_BIND_IP` (o IP do NodeBeat no túnel). Ele tem IP fixo `172.30.0.50` na rede do compose. Depois de cada `up -d --build` (ou recriação do `syslog`), limpe o conntrack no host, senão fluxos antigos continuam indo ao destino anterior (veja `docs/spike-syslog.md`):

```
conntrack -D -p udp --dport 514
```

Rode **depois que o `syslog` já estiver de pé** (uns 10 s após o `up`). Se o log do `syslog` mostrar descartes `('desconhecido', '172.30.0.1')` (gateway do compose no lugar do IP da MK), rode de novo.

Conferência:

```
docker compose logs syslog
docker compose exec mongo mongosh ... db.eventos.countDocuments()
```

## Mapa de rede

No detalhe da MK, a tela mostra a árvore MK → porta → aparelhos, com online/offline por aparelho. Variável: `NODEBEAT_MAPA_S` (padrão 60) = intervalo, em segundos, do ping dos aparelhos (já presente em `deploy/compose.yml` e `deploy/.env.example`).

- Offline só depois de 2 ciclos sem resposta (~2 min).
- Só são pingados os aparelhos "vigiados": fabricante de equipamento (Hikvision, Dahua, Intelbras, Control iD, Haiz) ou lease fixa. Um clique por aparelho inverte a marcação.
- Só são pingadas as redes que vão pelo túnel IPsec.
- Se a MK está fora do ar, os aparelhos ficam "sem informação" (cinza), nunca offline. Aparelho offline continua sob a última porta onde foi visto.
- Rótulo de porta e apelido do aparelho são opcionais.

Limites:

- Switch burro (não gerenciável) não aparece; seus aparelhos ficam agrupados na porta da MK.
- A tabela de fabricantes (OUI) é parcial. A Haiz ainda não tem OUI e aparece como "Outro" até ser adicionada; aparelhos Haiz só são vigiados com lease fixa ou marcados à mão.
- Sem alerta, ticket ou webhook por aparelho: só tela.

### Switches gerenciáveis (SNMP)

O NodeBeat descobre sozinho os switches gerenciáveis, lê a tabela de MAC e mostra os aparelhos aninhados sob a porta certa do switch. Variáveis (já presentes em `backend/nodebeat/config.py`, `deploy/compose.yml` e `deploy/.env.example`):

- `NODEBEAT_SNMP_COMMUNITIES` (padrão `public`): lista separada por vírgula, tentadas em ordem. A que funcionar fica guardada, cifrada com a chave do NodeBeat.
- `NODEBEAT_SWITCH_S` (padrão 600): intervalo, em segundos, da leitura dos switches.

Para o switch aparecer, faça uma vez no próprio switch: ative o SNMP v2c somente leitura com uma community presente na lista e libere a UDP 161 do IP de origem do NodeBeat (`<IP_DO_NODEBEAT>`, o mesmo que as MKs veem) até o switch.

Como funciona:

- Candidatos a switch: aparelhos de fabricantes de rede (Intelbras, Haiz, Hikvision, TP-Link, MikroTik, Ubiquiti, Dahua) ou marcados "É um switch" no diálogo do aparelho. O NodeBeat tenta SNMP neles.
- Quem responde com a tabela de bridge (BRIDGE-MIB) ganha o selo "Gerenciável", passa a ser vigiado (ping) e mostra as portas com os aparelhos atrás. Quem responde SNMP sem tabela de bridge (ex.: câmera com `public` ligado) não vira "Gerenciável".
- Desmarcar "É um switch" no diálogo do aparelho desfaz o "Gerenciável" na leitura seguinte.
- A ligação (switch, porta) de cada aparelho fica guardada: o aparelho offline continua sob a última porta onde foi visto.
- Switch fora do ar: os aparelhos atrás dele ficam cinza ("sem informação"), nunca vermelhos.
- Aparelho que se anuncia como switch no LLDP (ou marcado "É um switch") e não responde SNMP mostra a dica "gerenciável detectado: ative o SNMP nele". Candidato só pelo fabricante não mostra a dica.

Limites e cuidados:

- Switch não gerenciável continua invisível; seus aparelhos ficam agrupados na porta da MK acima.
- Só leitura (GET/GETBULK); o NodeBeat nunca escreve no switch.
- Se a community do switch for trocada para uma fora da lista, ele continua "Gerenciável" mostrando "Sem resposta SNMP" até a nova community entrar na lista (ou até desmarcar "É um switch" no diálogo do aparelho).
- Aparelho que muda de switch para uma porta direta da MK mantém a ligação antiga guardada até algum switch gerenciável voltar a enxergá-lo.
- A tabela de MAC só aprende aparelhos que transmitiram recentemente (por isso a ligação é guardada).
- A tela considera "leitura do switch antiga" após 30 min (limite fixo na tela, não acompanha `NODEBEAT_SWITCH_S`). Em "Sem resposta SNMP", a hora mostrada é a da última leitura boa.
- O mapa se atualiza sozinho a cada 30 s.

## Backup diário das MKs

- Às 03:00 (São Paulo) o worker pede a cada MK com túnel que gere `nb-backup.backup` e `nb-export.rsc` e os envie ao NodeBeat no IP do syslog (`NODEBEAT_SYSLOG_BIND_IP`). A v7 envia por SFTP ao serviço `backup` (porta **2222**). A v6, cujo `/tool fetch` não tem sftp, envia por FTP ao serviço `backup-ftp` (porta **2121**, passivas **30000-30009**). Depois os arquivos são apagados da MK, e os restos de um envio interrompido são apagados no começo do backup seguinte.
- Os dois receptores só aceitam escrita dos dois nomes, com uma senha por MK e por noite (2 logins, 15 min). No FTP a senha passa aberta dentro do túnel IPsec e no trecho da rede da sede entre o SonicWall e o servidor. A chave SSH do receptor SFTP fica no volume `backups` (`.chave_servidor`). As portas são publicadas sempre no IP do syslog: se definir `NODEBEAT_BACKUP_HOST`, use esse mesmo IP.
- Ficam os 3 dias mais recentes, **cifrados com `NODEBEAT_SECRET_KEY`**: trocar a chave torna os backups ilegíveis.
- A MK precisa da policy `test` no grupo `nodebeat-rw` (`/user group set nodebeat-rw policy=read,write,api,policy,ftp,sensitive,test`; o card "Backups" tem um botão para o admin fazer isso). Na v7 em device-mode `home`, o envio é bloqueado até liberar o modo em campo. MKs sem túnel IPsec ficam sem backup.

## Bases de IP (país e provedor)

O mapa de ataques localiza o país de cada IP com a base offline DB-IP "IP to Country Lite". O provedor de internet das MKs (e dos switches cadastrados, pelo local) vem da DB-IP "IP to ASN Lite", só com as faixas do Brasil; quando o nome registrado não é o comercial, preencha **Provedor de internet** no cadastro da MK. As duas ficam no repositório em `backend/nodebeat/dados/` (`geoip-pais.csv.gz`, `paises.csv` e `geoip-asn.csv.gz`). A DB-IP publica uma versão nova por mês; atualize uma vez por mês:

1. Em `backend/`, rode `python scripts/geoip_atualizar.py` (opcional: `AAAA-MM` para um mês específico).
2. Commite os arquivos alterados em `backend/nodebeat/dados/*`.
3. Faça o deploy de sempre. A API carrega a base no startup, em segundo plano.

Atribuição (licença CC-BY 4.0 da DB-IP): o mapa mostra "IP data by DB-IP" no canto. Não remova esse texto.

## 4. Checklist de verificação (manual)

- [ ] `docker compose ... ps`: os 5 serviços `running`.
- [ ] Login em `https://<IP_DA_VM>` funciona; `http://` redireciona para `https://`.
- [ ] Uma MK real cadastrada aparece "No ar" com CPU, memória e versão em até 60 s.
- [ ] Com `NODEBEAT_WEBHOOK_URL` apontando para um endpoint de teste: bloqueie a 8729 da VM no SonicWall; em ~2,5 min chega `queda` (`erro_acesso` ou `vpn_caiu`); desbloqueie; ~1 min depois o painel registra o retorno no histórico da MK (o webhook só envia a `queda`, que abre o ticket).
- [ ] `ss -tlnp` na VM: só 80/443 no `<IP_DA_VM>` (mais SSH e afins do próprio host).
- [ ] Os dois temas e o carregamento do app sem erros de CSP no console do navegador.
