# Lote 3 — portas da MK: plano

> Execução inline, com 1 revisor no fim. **Spec:** `docs/superpowers/specs/2026-12-04-lote3-portas-mk-design.md`

**Foco da revisão:**
1. **Regra mudou entre a leitura e a ação** (id reaproveitado, porta trocada): a ação é recusada e nada é escrito.
2. **Comentário com os dois prefixos**, vazio ou com caracteres estranhos: desfazer volta exatamente ao original.
3. **Par tcp+udp de liberação do NodeBeat:** bloquear e desfazer pegam as duas regras.
4. **Limitar com IP privado ou inválido:** recusado na API (422).
5. **Conexão caindo no meio do set:** erro claro, registrado no histórico, sem estado meio aplicado escondido.

### Tarefa 1: `alteracoes.py`
- `regras_nat(nat_rows) -> list[dict]`: agrupa protocolos iguais.
- `aplicar(api, acao, ids, impressao, ip=None, ao_escrever=None) -> int`.
- `liberar_porta` passa a aceitar `so_de`.
- Testes em `tests/test_alteracoes.py`.

### Tarefa 2: API
- `GET /mks/{id}/portas` lê regras e serviços ao vivo.
- `POST /mks/{id}/portas/acao` com body `{acao, ids, impressao, ip?}`: 409 quando a regra mudou, 422 para IP inválido, e registro no histórico.
- `PortaIn.so_de` opcional.
- Testes em `tests/test_api_alteracoes.py`.

### Tarefa 3: frontend
- `PortasMkCard` em `lib/widgets/portas_mk.dart`, que substitui `PortasCard` e `PortasLiberadasCard` no detalhe da MK.
- Diálogos de confirmação, limitar e liberar (este com o campo "Permitir só deste IP externo").
- Filtros, `Paginado` de 10, menu ⋮ e Desfazer.
- Testes de widget e conferência visual nos dois temas e em 360 px.
