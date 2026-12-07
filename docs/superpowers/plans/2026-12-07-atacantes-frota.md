# Atacantes da frota: desenho e plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** uma tabela única com os IPs da internet que atacaram as MKs: em quantas MKs cada IP bateu, quantas tentativas fez, por quais serviços, se conseguiu entrar e se também atacou a sede.

**Pedido:** do dono, em 07/12/2026: é a 4ª sugestão da análise de segurança de 06/12.

**Architecture:**
- Função pura `atacantes_frota.agrupar` sobre os eventos de login (`painel.categoria`, a mesma classificação que o painel de Eventos e o feed de ataques já usam).
- A rota lê os eventos do período, agrupa numa thread e guarda o resultado em cache por 120 s. Depois soma os hits do SonicWall só para os IPs da tabela.
- No frontend, uma tela `/seguranca/atacantes`, aberta por um botão na tela Segurança.

## Decisões (dados medidos em produção em 07/12)

- **Volume medido:** cerca de 19 mil eventos de login por dia, 144 mil em 7 dias e 473 mil em 30 dias; o SonicWall teve 253 mil linhas em 7 dias.
  - Períodos: **24 h e 7 dias** (30 dias fica lento demais para uma tela).
  - A rota calcula com `asyncio.to_thread` e cache de 120 s por período.
- **Leitura:** qualquer usuário logado, como o resto da Segurança. Exportação em CSV e PDF.
- **Sem bloqueio pela tabela nesta versão.** O bloqueio continua MK por MK (regra do dono); cada linha leva à segurança da MK atacada.
- **Força bruta que deu certo:** um login aceito de um IP que errou a senha **5 ou mais vezes** na mesma MK, antes, dentro do período.
- **Fora desta versão:** "usuário entrou de um IP que nunca usou" (precisa de um histórico mais longo que 7 dias).
- **Teto de 500 linhas.** Ordem:
  1. quem entrou;
  2. depois, em quantas MKs bateu;
  3. depois, o número de tentativas.

  `truncado` avisa quando o teto cortou linhas.

## Global Constraints

- Trade UI: só tokens, os dois temas, `Paginado`, números tabulares, sem emoji.
- Testes:
  - backend: `cd backend && .venv/Scripts/python -m pytest -q`;
  - frontend: `cd frontend && flutter test && flutter analyze`.
- Escrita: nenhuma (não entra em `auditoria.ROTULOS`).

## Review Focus

1. Um IP interno ou da sede nunca aparece. Isso vem de `painel.categoria`, que só devolve `falha_externa` e `login_externo_ok` para IP de fora.
2. Login aceito sem nenhuma falha antes não é "força bruta"; falhas **depois** do login também não contam.
3. MK apagada (eventos órfãos) não aparece.
4. IP sem país (geoip desconhecido) não quebra a tela nem a exportação.

---

### Task 1: `atacantes_frota.agrupar` (puro)

**Files:** Create `backend/nodebeat/atacantes_frota.py`; Test `backend/tests/test_atacantes_frota.py`.

**Interfaces:**
- `FORCA_BRUTA = 5`
- `MAX_LINHAS = 500`
- `def agrupar(eventos: list[dict], nomes: dict[str, str], ctx: painel.Ctx, pais_de=geoip.pais, provedor_de=geoip.provedor, max_linhas: int = MAX_LINHAS) -> tuple[list[dict], bool]`
  - recebe os eventos em ordem crescente de `recebido_em`;
  - cada linha: `{ip, pais, pais_nome, provedor, mks: [{mk_id, nome}], tentativas, entrou, usuarios: [str], forca_bruta, vias: [str], primeiro, ultimo}`;
  - `mks` vem por nome; `primeiro` e `ultimo` em ISO;
  - devolve `(linhas, truncado)`.
- [ ] Testes:
  - `test_junta_o_mesmo_ip_em_varias_mks`;
  - `test_login_depois_de_5_falhas_e_forca_bruta`;
  - `test_login_sem_falhas_antes_nao_e_forca_bruta`: inclui falhas depois do login;
  - `test_ip_interno_e_mk_apagada_ficam_de_fora`;
  - `test_ordem_entrou_mks_tentativas_e_teto`.
- [ ] Vermelho → implementar → verde → commit `feat(seguranca): agrupa os atacantes da frota`.

### Task 2: rota, cache e exportação

**Files:** Modify `backend/nodebeat/api.py`; Test `backend/tests/test_api_seguranca.py`.

**Interfaces:**
- `GET /api/seguranca/atacantes?horas=24|168` devolve `{"linhas": [... + "sede": int], "truncado": bool, "horas": int}`.
  - `sede` é a soma de `n` em `ataques_sonicwall` para o IP no mesmo período (um `aggregate` com `$in` nos IPs da tabela).
- `GET /api/seguranca/atacantes.{csv|pdf}?horas=` (via `_arquivo`): colunas `IP; País; Provedor; MKs; Tentativas; Entrou; Usuários; Serviços; Sede; Último`.
- Cache: `dict` local `horas → (monotonic, resultado)`, 120 s, como `_painel_cache`.
- [ ] Testes:
  - `test_atacantes_da_frota_junta_mks_e_soma_sede`;
  - `test_atacantes_horas_invalidas_422`;
  - `test_atacantes_csv`.
- [ ] Vermelho → implementar → verde → commit `feat(seguranca): rota e exportação dos atacantes da frota`.

### Task 3: tela

**Files:**
- Create `frontend/lib/screens/atacantes_frota.dart`.
- Modify `frontend/lib/api/client.dart`, `frontend/lib/main.dart` (rota `['seguranca', 'atacantes']`, antes de `['seguranca', final id]`) e `frontend/lib/screens/seguranca.dart` (botão "Atacantes da frota" nas ações).
- Test `frontend/test/atacantes_frota_test.dart`.

**Interfaces:**
- `class AtacanteFrota` com `fromJson`, com os campos da Task 2.
- `Future<({List<AtacanteFrota> linhas, bool truncado})> atacantesFrota({int horas = 24})`.

**Tela:**
- Filtros: `AbasPilula` com 24 h e 7 dias; chips "Só quem entrou" e "Em 2+ MKs"; campo "Filtrar IP" (filtrados no cliente).
- Linha 1: IP (mono) · `Bandeira` + país · provedor, mais os selos:
  - `Selo('Entrou', negative)`;
  - `Selo('Força bruta', negative)`;
  - `Selo('Também na sede', info)` quando `sede > 0`.
- Linha 2 (`fgSecondary`): "N MKs: A, B, C (+k)" · "X tentativas" · serviços · "último há …".
- Linha clicável: com uma MK, abre `/seguranca/<id>`; com várias, abre um menu para escolher a MK.
- `Paginado(porPagina: 20)`, exportar CSV e PDF, aviso de `truncado`.
- [ ] Testes de widget:
  - `mostra selos e segunda linha`;
  - `trocar para 7 dias pede horas=168`;
  - `só quem entrou filtra`;
  - `filtrar IP`;
  - `tema escuro sem erro`.
- [ ] Vermelho → implementar → verde → `flutter analyze` → commit `feat(seguranca): tela de atacantes da frota`.

**Fim:** revisão, deploy com o OK do dono, conferir os dois temas.
