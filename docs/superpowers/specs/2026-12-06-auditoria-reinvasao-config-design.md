# Auditoria, reinvasão e configuração suspeita — desenho

Pedido do dono em 06/12/2026, depois da análise de segurança: implementar as 3 prioridades.
Pergunta que as três respondem juntas: **"a limpeza funcionou e alguém voltou?"**

## O que já existe (não refazer)

- Histórico por MK no Redis (`hist:<id>`, 90 dias) com as alterações feitas pelo NodeBeat (`_registrar_alteracao` em `api.py`).
- Limite de tentativas no login (`auth.py`), sessões `sess:<token>` e `sess_u:<usuario>`.
- `worker.verificar_mk` grava só o estado atual em `seg:<id>` e alerta a invasão nova (achado `invasao` que não estava na leitura anterior).
- `backups.mudancas(antes, depois)` + `GET /api/mks/{id}/backups/{dia}/mudancas` + botão "Mudanças" no card Backups: compara o `.rsc` do dia com o anterior. Rotação de 3 dias (`MANTER`).

## Ponto 1 — Trilha de auditoria do NodeBeat

- Coleção Mongo `auditoria`, TTL de **365 dias**. Linha: `em`, `usuario` (ou `null`), `ip` (cliente, via X-Forwarded-For que o nginx já manda e o uvicorn já aceita), `acao` (rótulo em pt-BR), `rota` (modelo da rota, ex. `/api/mks/{id}/limpar`), `metodo`, `status` (HTTP), `ok` (status < 400), `detalhes` (lista de `{mk_id, mk_nome, texto}`).
- **Quem grava:** um middleware HTTP registra toda requisição POST/PUT/PATCH/DELETE de usuário logado, e também qualquer GET que tenha gerado um detalhe (ex.: baixar backup). O usuário é lido do cookie **antes** de a rota rodar, porque o logout apaga a sessão. As preferências (`/api/auth/tema` e `/api/auth/destaque`) e as rotas `/api/tv` ficam de fora.
- **Detalhe rico:** `_registrar_alteracao` continua gravando no histórico da MK e passa a anexar o texto à requisição corrente (contextvar), que o middleware grava junto.
- **Login:** a própria rota de login grava `Login`, `Login falhou` (usuário digitado) e `Login bloqueado` (429), sem usuário de sessão. O middleware ignora `/api/auth/login`.
- **Rótulos:** um dicionário `rota modelo + método → rótulo`. Um teste garante que toda rota de escrita do app tem rótulo.
- **Tela "Auditoria"** (só admin, item no menu depois de "Usuários"):
  - filtros de período (24 h, 7 dias, 30 dias, 90 dias), usuário, MK e "só falhas";
  - cada linha mostra hora, usuário, ação e resultado; a segunda linha traz MK, detalhe e IP;
  - `Paginado`;
  - exportar CSV e PDF.
- **Usuários:** cada linha passa a mostrar "último login há X", vindo da auditoria, e o número de sessões ativas, com a ação "Encerrar sessões" (admin; nas próprias sessões, a sessão atual fica).

## Ponto 2 — Segurança ao longo do tempo e reinvasão

- Coleção `seg_hist` (TTL de 400 dias). Uma linha **só quando muda** o estado ou o conjunto de achados de uma MK: `mk_id`, `em`, `estado`, `chaves`, `entraram`, `sairam`. Leitura que falhou não grava.
- Coleção `seg_limpos`: `mk_id`, `chave`, `em` e `por` de cada achado removido com sucesso por "Limpar" ou "Corrigir".
- **Reinvasão:** quando um achado de invasão novo tem chave em `seg_limpos` daquela MK, o evento sai com tipo `reinvasao` e título "<MK>: voltou depois da limpeza de <data>: <título>". O achado ganha `limpo_em` e a tela mostra o selo "Voltou" em `negative`.
- **API:**
  - `GET /api/seguranca/evolucao?dias=30`: por dia, quantas MKs estavam invadidas, expostas, ok ou sem leitura, considerando o último estado de cada MK até o fim do dia;
  - `GET /api/mks/{id}/seguranca/linha-do-tempo`: as mudanças, da mais nova para a mais velha.
- **Telas:**
  - card "Evolução · 30 dias" na Segurança, com `GraficoLinha` de invadidas e expostas por dia e "Ver como tabela";
  - card "Linha do tempo" na segurança da MK, com data, estado, o que entrou e o que saiu, e `Paginado`.

## Ponto 3 — Configuração suspeita no backup e referência

- `mudancas` passa a devolver a seção de cada linha, ou seja, o último cabeçalho `/...` visto no export. Uma linha é **suspeita** quando entrou (`+`) numa destas seções: `/user`, `/user group`, `/user ssh-keys`, `/system scheduler`, `/system script`, `/ip dns static`, `/ip service`, `/file`, `/tool fetch`; ou quando tem `fetch` ou `ssh-keys import` em qualquer seção.
- **Alerta:** depois de cada backup do dia, o worker compara o `.rsc` com o do dia anterior (e com a referência, se houver). Linha suspeita gera o evento `seguranca/config_suspeita`: "<MK>: configuração suspeita no backup de <dia> (N linhas)".
- **Referência ("conhecida boa"):** um backup por MK pode ser marcado como referência (admin). A rotação de 3 dias nunca apaga a referência. A comparação aceita `?contra=referencia`.
- **Tela (card Backups):**
  - a linha da referência mostra o selo "Referência";
  - o menu da linha ganha "Marcar como referência";
  - a janela de Mudanças agrupa por seção, marca as suspeitas com o selo "Atenção" e tem o seletor "Comparar com: dia anterior | referência".

## Regras que valem para os três

- Escrita e leitura de auditoria, referência e linha do tempo: só admin, onde o resto do sistema já é só admin.
- Nada automático na MK: os pontos 2 e 3 só leem e avisam.
- Trade UI, os dois temas, `Paginado`, sem emoji, horas em São Paulo (`_hora`).
- Nunca gravar senha nem corpo de requisição na auditoria.
