# Cobertura, tratamento de alertas, retenção de 90 dias e relatório diário

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Pedido do dono (07/12/2026, noite):** "organize e estruture tudo certinho com testes e implemente o tratamento de alertas (reconhecer, responsável, encerrar com motivo), guardar os logs por 90 dias e o relatório diário das 8h". Antes disso ele tinha pedido a grade de cobertura. **Sem deploy:** o dono publica amanhã.

**Origem:** sugestões 5, 8, 9 e 10 da análise de segurança de 06/12.

## Decisões (dados medidos em produção em 07/12)

- **Retenção:**
  - Os eventos das MKs ocupam 33 MB no disco para cerca de 20 dias (656 mil documentos); 90 dias dá cerca de 150 MB, num disco com 12 GB livres.
  - Por isso basta subir o padrão de `NODEBEAT_SYSLOG_DIAS` de 30 para **90**, sem TTL por tipo de evento.
  - O `.env` de produção não define a variável, então o padrão do `compose.yml` vale.
  - O mesmo valor vale para `eventos_fw` e `ataques_sonicwall`, que também são pequenos.
  - A lista de eventos da MK ganha o período "90 dias".
- **Alertas:**
  - Os únicos alertas com estado são os do firewall (`alertas_fw`, campo `visto`).
  - Os avisos das MKs vão ao sistema de chamados pelo webhook, que já faz esse controle.
  - Fluxo: **aberto → reconhecido (quem, quando) → encerrado (quem, quando, motivo, nota)**.
    - Pode ter um **responsável**, pelo botão "Assumir"/"Soltar", que usa o usuário logado. Escolher outro usuário fica fora: precisaria abrir a lista de usuários, que é só de admin.
    - Pode ter **notas**.
  - Motivos de encerramento: `resolvido`, `falso_positivo`, `esperado`, `outro`; `outro` exige nota.
  - Quem trata: qualquer usuário logado, como o "visto" de hoje.
  - "Encerrado" continua sendo `visto: true`, para manter o contador da barra e a lista de abertos.
  - A rota `/visto` sai, substituída por `/encerrar`.
  - Métricas: a mediana do tempo até reconhecer e até encerrar, nos alertas abertos nos últimos 30 dias.
- **Cobertura:**
  - Uma linha por MK, com 5 itens; cada item tem um nível `ok | atencao | falha | desconhecido` e um texto curto:
    1. **Conexão:** o status do worker.
    2. **Syslog:** o último evento recebido (ok até 6 h; atenção até 24 h; falha depois disso ou nunca).
    3. **Segurança:** a última leitura (ok até 3 h; atenção até 24 h; falha com erro ou mais velha que isso).
    4. **Usuário rw:** cadastrado, e com as policies `policy`, `ftp` e `sensitive` na última leitura.
    5. **Backup:** a situação e o `ultimo_ok` (ok até 36 h).
  - As MKs com problema vêm primeiro.
  - É uma tela própria, `/cobertura`, no menu lateral, para todo usuário logado.
- **Relatório diário:**
  - O worker gera, a partir das 08:00 de São Paulo, uma vez por dia, o resumo das 24 h anteriores. Ele fica guardado em `relatorios_diarios` (`_id` = dia), com TTL de 400 dias.
  - Seções:
    - invasões novas (`seg_hist` com estado `invadida` no período);
    - logins de fora (`login_externo_ok`);
    - mudanças fora do horário (config fora de 07–19 h, mesma regra do painel);
    - backups que falharam (estado atual);
    - MKs sem log (item Syslog da cobertura em falha);
    - alertas do firewall ainda abertos.
  - Sem e-mail: não há SMTP configurado, e um chamado por dia no webhook seria ruído. O dono decide o canal depois.
  - Tela `/relatorio`: escolha do dia, cartões por seção e exportação em PDF/CSV, numa tabela única `Seção; MK; Detalhe; Quando`.

## Global Constraints

- Trade UI: só tokens, os dois temas, `Paginado` em lista longa, números tabulares, sem emoji.
- Toda rota de escrita entra em `auditoria.ROTULOS`; `test_toda_rota_de_escrita_tem_rotulo` cobra isso.
- Testes:
  - backend: `cd backend && .venv/Scripts/python -m pytest -q`;
  - frontend: `cd frontend && flutter test && flutter analyze`.
- Rotina do worker: nunca levanta, e loga só `type(e).__name__`.
- Um commit por task, sem push e sem deploy.

## Review Focus

1. Um alerta encerrado não volta para os abertos. Reconhecer duas vezes mantém o primeiro reconhecimento.
2. O motivo `outro` sem nota dá 422; uma nota com mais de 500 caracteres também dá 422.
3. Uma MK sem nenhum evento ou nunca verificada aparece como `falha` ou `desconhecido`, nunca como `ok`.
4. O relatório não é gerado duas vezes no mesmo dia, nem antes das 08:00 (o worker reinicia).
5. Um relatório de dia inexistente dá 404 na tela e na exportação.

---

### Task 1: retenção de 90 dias
- `config.py`, `compose.yml`, `.env.example`, `deploy/README.md`: padrão 90.
- Teste `test_syslog_dias_minimo_1`: o padrão vira 90.
- Frontend `widgets/eventos.dart`: período "90 dias".
- Commit `feat(eventos): guarda 90 dias de log`.

### Task 2: tratamento de alertas do firewall
- `store.py`: `reconhecer_alerta`, `assumir_alerta(responsavel | None)`, `anotar_alerta`, `encerrar_alerta`, `tempos_alertas`; sai `marcar_visto`.
- `api.py` (todo logado):
  - `POST .../alertas/{aid}/reconhecer`;
  - `PUT .../alertas/{aid}/responsavel {assumir: bool}`;
  - `POST .../alertas/{aid}/notas {texto}`;
  - `POST .../alertas/{aid}/encerrar {motivo, nota?}`;
  - `GET .../alertas/tempos`;
  - `GET .../alertas?situacao=abertos|encerrados`, que continua aceitando `abertos=1`.
- `auditoria.ROTULOS`: as 4 rotas novas; sai a do `/visto`.
- Frontend:
  - `AlertaFw` com os campos novos;
  - a linha do alerta com a segunda linha (reconhecido por, responsável, notas) e um menu de ações;
  - diálogos para encerrar e para anotar;
  - indicador de tempos;
  - aba "Encerrados".
- Commit `feat(firewall): tratamento de alertas`.

### Task 3: grade de cobertura
- `cobertura.py` (puro): `montar(mks, estados, ultimos_logs, seg, backups, agora, backup_ativo) -> list[dict]`.
- `api.py`: `GET /api/cobertura`.
- Frontend:
  - `screens/cobertura.dart`: tabela em tela larga e selos em tela estreita, com o filtro "Só com problema";
  - item "Cobertura" no menu;
  - rota `/cobertura`.
- Commit `feat(cobertura): grade de cobertura do monitoramento`.

### Task 4: relatório diário das 8h
- `relatorio_diario.py`:
  - `montar(...)`, puro;
  - `gerar(db, r, settings, agora)`;
  - `run_relatorio(...)`, chamado pelo laço do worker.
- `store.py`: índice TTL de `relatorios_diarios`.
- `api.py`:
  - `GET /api/relatorios` (últimos dias, com as contagens);
  - `GET /api/relatorios/{dia}`;
  - `GET /api/relatorios/{dia}.{csv|pdf}`.
- Frontend:
  - `screens/relatorio_diario.dart`;
  - item "Relatório" no menu;
  - rota `/relatorio`.
- Commit `feat(relatorio): resumo diário das 8h`.

**Fim:** revisão do conjunto, notas na memória e no plano, e entrega ao dono para o deploy.
