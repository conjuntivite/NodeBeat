# Segurança das MKs pelo NodeBeat: detectar invasão, limpar e bloquear com poucos cliques

Data: 2026-12-02 (revisão 2, depois da varredura da frota em 2026-12-02). Status: rascunho para aprovação.

## Intenção

Uma MK de cliente teve logins `admin` por SSH vindos do exterior. A investigação mostrou que não era um caso isolado
nem recente: **várias MKs da frota estão comprometidas há semanas ou meses**, com persistência deixada pelo invasor:

- usuários `full` desconhecidos (`svc`, `usr_<aleatório>`, `mtk_<hex>`, `MikroTikTest`, nomes aleatórios);
- chaves SSH no `admin` ou num usuário do invasor (ex.: `key-owner=i49-builtin-test`, comentário "ops key upload");
- agendamento `sched_log` com `interval=1s` que recria o usuário do invasor e roda `export file=bckp_<x>` (a
  configuração inteira, com a chave do IPsec da sede e senhas de PPPoE/Wi-Fi, fica num arquivo pronto para levar);
- script `logrotate` que cria o usuário `zkadmin`;
- entrada DNS estática apontando um domínio de atualização de software para um IP do invasor;
- uma falha no SSH: depois de uma tentativa com o usuário `-2`, a chave aparece "importada" **sem login nenhum**, e o
  invasor entra pela chave. Trocar a senha não resolve; remover a chave não resolve (ela volta). Fechar o SSH resolve.

O NodeBeat já lê as MKs e recebe o syslog. Este projeto faz ele **vigiar** a segurança de cada MK sozinho (só
leitura) e **corrigir com poucos cliques** o que encontrar. A escrita é sempre do operador.

## Objetivos

1. **Tela "Segurança"** (item próprio na barra lateral): todas as MKs, ordenadas por gravidade (invadida → exposta →
   OK), com o que foi achado, "Limpar invasão" (sequência inteira, com prévia) e correção item a item.
2. **Vigilância periódica pelo worker** (só leitura, a cada 1 h): diagnóstico guardado e **alerta** (painel e webhook)
   quando aparece algo novo: usuário, chave, agendamento, script, arquivo de export, entrada DNS, chave importada no log.
3. **Bloquear IPs** atacantes na MK atacada: pela tela Segurança, pela faixa "Login de fora aceito" e **clicando num
   ataque do mapa** (linha ou lista ao vivo).
4. **Correções básicas** de exposição (serviços abertos, DNS aberto, SNMP público, sem drop final), com prévia e
   desfazer, e a **rede de segurança** de 5 min nas regras de firewall.
5. **Aba "Ataques"**: o mapa sai de Eventos → Acessos e ganha aba própria. `/tv` não muda.
6. **"É nosso"**: o operador marca um usuário, chave, agendamento ou script como legítimo naquela MK, e ele deixa de
   ser apontado.
7. Toda ação registrada (quem clicou, o quê, resultado).

## Não objetivos

- Corrigir ou bloquear **sozinho** (decisão do usuário). O worker só lê e avisa.
- Bloquear o IP em todas as MKs (decisão do usuário: só na MK atacada).
- Restringir o Winbox a uma lista de IPs (o operador entra de casa com IP dinâmico ou por VPN).
- Trocar a senha do `admin`, trocar a chave do IPsec, atualizar ou reinstalar o RouterOS: aparecem como **pendência
  com orientação**, não como botão.
- Encerrar sessões ativas do invasor (o RouterOS não oferece isso pela API de forma confiável).
- `/tv` e `/api/tv/*`: sem mudança de comportamento nem de campos.
- Firewall (SonicWall etc.): só MKs.

## Anti-objetivos (seria falha mesmo funcionando)

- **O operador perder o Winbox de fora.** Nenhuma correção fecha o Winbox para qualquer origem.
- O NodeBeat perder a MK (túnel IPsec ou api-ssl) por causa de uma correção sem voltar sozinho.
- Remover o `admin`, o `monitor` ou o `nodebeat-rw`, ou um item marcado "É nosso".
- Bloquear IP da sede, do NodeBeat ou o IP público da própria MK.
- Qualquer escrita na MK sem clique do operador.
- "Limpar invasão" dizer "limpo" quando a persistência voltou (o `sched_log` recria o usuário a cada 1 s).
- Commitar IPs, nomes de clientes ou domínio reais (repositório público).

## Restrições do que existe hoje

- Leitura: usuário `monitor` (`read,api,reboot`). Escrita: `nodebeat-rw`, via `routeros.sessao` + `api._na_mk`
  (túnel → IP público → porta alternativa), registro por `_registrar_alteracao`.
- **O `nodebeat-rw` hoje tem `read,write,api`** e não remove usuários nem chaves (exige `policy`).
- Script "permitir alterações" da Preparar MK (`frontend/lib/mk_script.dart`, `scriptLiberarAlteracoes`) cria o grupo
  e o usuário `nodebeat-rw`, aceito só do NodeBeat e dos IPs públicos da sede.
- Worker: lê cada MK a cada minuto (`worker.run_cycle`), já emite eventos (`history.record`) e webhook.
- Ataques: eventos `login_falha`/`login` do syslog (`campos.ip/usuario/via`); `painel.categoria` separa
  `falha_externa` e `login_externo_ok`; `ataques.agrupar` alimenta o mapa.
- O syslog não traz "public key imported" (tópico `ssh` não é enviado) e falha quando o túnel cai: por isso a
  vigilância lê a MK (inclusive `/log`), não só o syslog.
- MKs v6 (6.47+) e v7 (até 7.24) convivem.

## Abordagens consideradas

Credencial de escrita:
- **`nodebeat-rw` ganha `policy` (escolhida pelo usuário).** O NodeBeat remove usuários e chaves por clique. Exige
  rodar uma vez, como admin, o script "permitir alterações" atualizado em cada MK. Risco aceito: a senha do
  `nodebeat-rw` passa a controlar a MK inteira (já controlava quase tudo com `write`); o usuário só aceita login do
  NodeBeat e da sede.
- Sem `policy`, gerando script por MK para colar como admin. Descartada: muitos passos manuais.

Detecção:
- A) Sob demanda, ao abrir a tela. Descartada: os backdoors ficaram meses sem ninguém abrir nada.
- **B) Worker lê de hora em hora (só leitura) e alerta o que é novo; correção por clique (escolhida pelo usuário).**
- C) Só pelo syslog. Descartada: a importação da chave não chega ao syslog e o túnel cai.

Bloqueio/correções (da revisão 1, mantidas): sugerir e aplicar por clique com Winbox sempre aberto; descartados o
Winbox restrito a lista e o bloqueio automático na própria MK.

## Design

### 1. Credencial: `nodebeat-rw` com `policy`

- `scriptLiberarAlteracoes` passa a usar `policy=read,write,api,policy` no grupo `nodebeat-rw` (criar e `set`).
  O cartão da Preparar MK explica: "permite ao NodeBeat remover usuários e chaves de invasores".
- O NodeBeat detecta se o grupo tem `policy` (lendo `/user/group`): sem ela, os botões de usuário/chave ficam
  desabilitados com "Rode de novo o script 'permitir alterações' nesta MK".

### 2. Leitura de segurança (`seguranca.ler`)

Do `monitor`: `/user`, `/user/group`, `/user/ssh-keys`, `/user/active`, `/system/scheduler`, `/system/script`,
`/file`, `/ip/service`, `/ip/firewall/filter`, `/ip/firewall/address-list`, `/ip/dns`, `/ip/dns/static`,
`/snmp/community`, `/ip/route`, `/ip/address`, `/interface`, `/ip/ipsec/peer`, `/system/resource`, e as linhas de
`/log` com `key imported` ou `publickey accepted`. Comando que falhar vira lista vazia (não derruba a leitura).

### 3. Diagnóstico (funções puras)

Cada achado: `{chave, tipo, gravidade: "invasao"|"exposicao", titulo, detalhe, alvo, corrigivel: bool, nota}`.
`alvo` identifica o objeto na MK (nome do usuário, `.id` da chave, nome do agendamento…). Itens marcados "É nosso"
não viram achado.

| Tipo | Detecta | Gravidade |
|---|---|---|
| `usuario` | usuário fora de {`admin`, `monitor`, `nodebeat-rw`} e não marcado | invasão se grupo com `write` ou `full`; senão exposição |
| `chave_ssh` | qualquer chave em `/user/ssh-keys` não marcada | invasão |
| `agendamento` | agendamento não marcado; `on-event` com `user add`, `ssh-keys`, `export`, `fetch`, `/file` | invasão se casar o padrão; senão exposição ("revisar") |
| `script` | script não marcado; mesmo padrão no `source` | idem |
| `arquivo_export` | arquivo `bckp_*`, `*.rsc` ou `*.backup` | invasão para `bckp_*`; exposição para os outros |
| `dns_estatico` | entrada com endereço público | invasão |
| `chave_importada` | linha de log `public key imported` | invasão (só informativo; a correção é `chave_ssh` + `ssh`) |
| `ssh` | serviço ssh ligado sem `address` | invasão se houver tentativa do usuário `-2` nos eventos; senão exposição |
| `servicos` | telnet, ftp, api (8728) ligados sem `address` | exposição |
| `www` | www ligado sem `address` | exposição |
| `dns_aberto` | `allow-remote-requests=yes` | exposição |
| `snmp` | community com `addresses` vazio, `::/0` ou `0.0.0.0/0` | exposição |
| `drop_final` | nenhuma regra input ativa de drop geral vinda da WAN | exposição |
| `winbox_porta` (opcional) | Winbox na 8291 | exposição, com título "Opcional:" |

Estado da MK: **invadida** se houver qualquer achado de invasão; **exposta** se só exposição; **OK** se nada.
Em MK com mais de uma rota default ativa, `drop_final`, `dns_aberto` e `snmp` ficam `corrigivel=false` com nota
"faça manualmente (duas WANs)".

**Pendências sem botão** (sempre listadas numa MK invadida): trocar a senha do `admin` pelo Winbox; trocar a chave do
IPsec com a sede (a configuração pode ter sido exportada); atualizar o RouterOS (ou reinstalar, se a invasão for
antiga).

### 4. Correções

Cada correção tem prévia (comandos em texto), aplicar, desfazer (quando faz sentido) e registro.

- `usuario`: `/user remove` (desfazer: não há; a prévia avisa).
- `chave_ssh`: `/user ssh-keys remove` (sem desfazer).
- `agendamento`, `script`: remover (desfazer recria com o mesmo conteúdo guardado no banco).
- `arquivo_export`: `/file remove` (sem desfazer).
- `dns_estatico`: remover (desfazer recria).
- `ssh`: `disabled=yes` (desfazer religa). Prioridade: é a porta de entrada.
- `servicos`, `www`, `dns_aberto`, `snmp`, `drop_final`, `winbox_porta`: como na revisão 1 (abaixo).

**"Limpar invasão"** (um clique depois da prévia), nesta ordem:
1. remover agendamentos e scripts suspeitos (antes do usuário: o `sched_log` recria o usuário a cada 1 s);
2. desligar o SSH;
3. remover usuários desconhecidos e chaves SSH;
4. remover arquivos `bckp_*` e entradas DNS estáticas suspeitas;
5. bloquear os IPs que entraram com sucesso (`login_externo_ok` dos últimos 30 dias, fora dos protegidos);
6. **esperar 5 s e ler de novo**: se algo voltou, a tela diz "a invasão voltou: <item>" em vez de "limpo".
Itens marcados "É nosso" ficam de fora. A prévia mostra cada comando; o operador pode desmarcar itens.

**`drop_final`** — regras novas, nesta ordem, no **fim** do input, todas com `comment=nodebeat-sec:drop_final`:
1. accept `connection-state=established,related`
2. accept `in-interface=!<WAN>`
3. accept IPsec do peer da sede: udp 500/4500 e `protocol=ipsec-esp`, com `src-address=<peer>`
4. accept `ipsec-policy=in,ipsec` (o tráfego decifrado do túnel chega com `in-interface=<WAN>`)
5. accept tcp `<porta do Winbox>` de **qualquer origem**
6. accept tcp 8729 de `src-address-list=nodebeat-sede`
7. accept udp 68 na WAN (cliente DHCP)
8. accept ICMP
9. drop `in-interface=<WAN>`

`servicos` desliga os abertos guardando quais eram; `www` restringe ao `address` do usuário `monitor`; `dns_aberto` e
`snmp` usam drop udp/tcp 53 e udp 161 com `in-interface=<WAN>`; `winbox_porta` muda para 18291 com aviso forte.

### 5. Rede de segurança (agendamento de 5 minutos)

Para `drop_final`, `dns_aberto`, `snmp` e `winbox_porta`:
1. antes de aplicar, cria `/system scheduler` `nodebeat-sec-revert-<chave>` (`interval=5m`) cujo `on-event` desfaz a
   correção e remove a si mesmo;
2. aplica;
3. abre **outra** sessão pelo mesmo caminho; conseguiu → remove o agendamento; não conseguiu → a MK desfaz sozinha em
   5 min, e a tela avisa.
- **Verificar na primeira MK real, com o usuário (pedido dele):** o agendamento não roda na criação (senão usar
  `start-time` = relógio da MK + 5 min); o `nodebeat-rw` cria o agendamento; o `on-event` roda com permissão para
  desfazer; o `nodebeat-rw` com `policy` remove usuário, chave e arquivo (se `/file remove` exigir `ftp`, incluir `ftp` no
  grupo e anotar aqui). Se algo falhar, parar e voltar ao usuário.

### 6. Bloqueio

- Lista `nodebeat-bloqueio` e regra `chain=input src-address-list=nodebeat-bloqueio action=drop
  comment=nodebeat-bloqueio` **no topo** do input (criada na primeira vez, idempotente).
- **Travas no servidor:** recusa IP não público, `NODEBEAT_IPS_PUBLICOS_SEDE`, `NODEBEAT_IP_ORIGEM`, IPs da lista
  `nodebeat-sede` e do `address` do `monitor` na MK, e o IP público da própria MK.
- **Aviso:** IP com login aceito **pelo Winbox** nos últimos 30 dias pede confirmação ("Esse IP já entrou pelo
  Winbox com sucesso. É você?").
- Origens do clique: tela Segurança (lista de IPs atacando), faixa "Login de fora aceito" e **clique num ataque do
  mapa** (linha ou item da lista ao vivo) → confirmação com MK, IP e comando. Na TV não há bloqueio.

### 7. Vigilância pelo worker

- A cada `NODEBEAT_SEGURANCA_S` (padrão 3600 s), por MK: `seguranca.ler` + diagnóstico, guardado no Redis
  (`seg:<mk_id>`, com `verificado_em`).
- Compara os achados de invasão com a leitura anterior; cada **novo** vira evento (`history.record`, tipo
  `seguranca`) e webhook, ex.: "MK X: usuário novo `svc` (full)". A primeira leitura de cada MK também alerta o que
  já existe (é assim que a frota atual aparece).
- "Verificar agora" na tela faz a mesma leitura na hora (todas as MKs ou só uma).

### 8. "É nosso"

Por MK, guardado no banco: `{tipo, alvo}` (usuário pelo nome; chave por usuário + `key-owner` + bits; agendamento e
script pelo nome). Desmarcar volta a apontar. Registrado como alteração.

### 9. Telas

```
Segurança · verificado há 12 min                       [Verificar agora]
┌ MK A ─────────────────────── Invadida ─────────────────────────┐
│ 4 usuários desconhecidos (full) · 4 chaves SSH · SSH aberto    │
│ Pendências: trocar senha do admin · trocar chave do IPsec      │
│                      [Ver detalhes] [Limpar invasão (prévia)]  │
└────────────────────────────────────────────────────────────────┘
┌ MK B ─────────────────────── Exposta: DNS aberto, sem drop final │
┌ MK C ─────────────────────── OK                                  │
```
- Detalhe da MK na tela Segurança: achados com [Corrigir] [É nosso], IPs atacando (24 h) com seleção e "Bloquear
  selecionados", bloqueados com "Desbloquear", correções básicas com [Ver comandos] [Aplicar] [Desfazer].
- O detalhe da MK (tela existente) ganha só um resumo com link para a Segurança daquela MK.
- Aba "Ataques": `MapaAtaques` em tela cheia; clique num ataque abre o bloqueio; faixa com [Bloquear] [Ciente].
- Eventos → Acessos: sem mapa.

### 10. Registro e permissão

Cada ação vira `_registrar_alteracao` com o usuário que clicou. **Só usuário admin do NodeBeat** pode escrever
(limpar, corrigir, desfazer, bloquear, desbloquear, "É nosso", "Verificar agora"): as rotas de escrita usam
`Depends(auth.admin_user)` (403 para os demais), e na tela os botões não aparecem para quem não é admin
(decisão do usuário). Ver a tela e o diagnóstico vale para qualquer usuário logado.

## O que fica para o builder

- Nomes exatos de rotas, modelos e widgets; módulo novo `seguranca.py` com funções puras testáveis sem MK.
- Onde guardar "É nosso" e o estado para desfazer (coleção `seguranca`, documento por MK).
- Texto exato das mensagens; ícones (traço 1,5 px, sem emoji).
- Detalhe do "clicar num ataque do mapa" (hit-test da linha ou só a lista ao vivo, se a linha for difícil).
