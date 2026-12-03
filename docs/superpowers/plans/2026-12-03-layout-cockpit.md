# Layout "Cockpit" (versão B) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Aplicar no Flutter web a versão B aprovada no canvas às 7 telas dos prints: painel de MKs, detalhe da MK, Segurança, detalhe do switch, Firewall, Faixas de IP e Preparar MK.

**Architecture:** O menu lateral de ícones (`AppShell`) já é o da versão B e fica como está. Três peças compartilhadas resolvem os pedidos dos prints:
- `Grade`: colunas iguais que se ajustam à largura da tela;
- `TradeCard` recolhível: fechado por padrão, com resumo no cabeçalho;
- `DuasColunas`: cards do detalhe em 2 colunas.

Cada tela passa a montar o corpo com essas peças. Nenhuma rota nem chamada de API muda.

**Tech Stack:** Flutter web (`material_ui`), `flutter_test`, tokens Trade UI em `lib/theme/tokens.g.dart`.

**Spec:** canvas https://claude.ai/artifact/7k53L3Koif1kYZqZydtHpu, linha "Versão B". Arquivos em `.superpowers/layout-canvas/project/B-*.dc.html`. Instruções dos prints: ver resumo abaixo.

## Global Constraints

- Trade UI: só tokens de `tokensOf(context)` e `TradeType`, nunca cor ou espaço à mão.
- Os dois temas são obrigatórios: conferir claro e escuro a cada tela.
- Uma única cor de marca por tela. O card de destaque usa `t.bgBrand` / `t.fgOnBrand`, que seguem a cor de destaque escolhida pelo usuário. Ele não usa o verde-petróleo do canvas, que não é token.
- Números com `dataStyle` (tabular). Variação sempre com sinal e seta.
- Cards recolhíveis começam **fechados**.
- Indicadores de uma mesma faixa têm a **mesma largura e a mesma altura**.
- Só dados que a API já entrega. Disponibilidade de 30 dias e latência ficam fora: precisam de backend novo, então nem aparecem como `[N]`.
- Celular (< 600 px): tudo vira uma coluna, sem estouro horizontal.

## Review Focus

- **Tela estreita (< 600 px) e janela de 1024 px:** grade e duas colunas não podem estourar. Coberto pelos testes de `Grade` e `DuasColunas` em larguras 360/1024/1600.
- **Card fechado não esconde erro de carga:** o erro aparece no resumo do cabeçalho (`resumoErro`). Teste no Task 2.
- **Leitor de tela:** o cabeçalho recolhível é botão com `expanded` true/false. Teste no Task 2.
- **Lista vazia:** Segurança sem MKs, Faixas sem MKs e filtro sem resultado mostram texto, não grade vazia. Teste no Task 5.
- **Testes atuais que procuram texto dentro de cards agora fechados:** abrir o card no teste (`tap(find.text(<título>))`) em vez de apagar a verificação.

---

### Task 1: `Grade` e `DuasColunas`

**Files:**
- Create: `lib/widgets/grade.dart`
- Test: `test/grade_test.dart`

**Interfaces:**
- Produces:
  - `Grade({required double minLargura, required List<Widget> children, int? maxColunas, Set<int> largos = const {}})`. Quando há 4 colunas ou mais, um índice em `largos` ocupa 2 colunas (largura `2*col + gap`). É assim que o card de marca ocupa "2 colunas" nas Tasks 3 a 7. O número de colunas é `max(1, floor((w + gap) / (minLargura + gap)))`, limitado por `maxColunas` e por `children.length`. Cada filho fica num `SizedBox(width: (w - gap*(n-1))/n)` dentro de um `Wrap`. O `gap` padrão é `t.space4`.
  - `DuasColunas({required List<Widget> children, double larguraMin = 960})`. Abaixo de `larguraMin`, empilha tudo numa `Column`. Acima, distribui os filhos alternados (par → esquerda, ímpar → direita) em duas `Column` dentro de uma `Row` com `crossAxisAlignment.start`. O espaço vertical entre os cards é `t.space4`.

- [ ] Teste `grade divide em colunas iguais`: 5 filhos, `minLargura: 160`, largura 1000, gap 16. As colunas são `min(5, floor(1016/176)=5)`, todas com largura `(1000-64)/5`.
- [ ] Teste `largo ocupa duas colunas`: 4 filhos, `largos: {0}`, largura 1000 e `maxColunas: 5` dão o filho 0 com largura `2*col + 16`.
- [ ] Teste `grade vira uma coluna em 360 px`: com `minLargura: 300`, cada filho tem largura 360.
- [ ] Teste `duas colunas alterna e empilha em tela estreita`: em 1600 px o filho 0 e o filho 1 ficam com `dx` diferente; em 800 px ficam com o mesmo `dx`.
- [ ] Implementar, rodar `flutter test test/grade_test.dart` e ver passar.
- [ ] Commit `feat(ui): grade de colunas iguais e duas colunas`.

### Task 2: `TradeCard` recolhível e `Indicador` de altura igual

**Files:**
- Modify: `lib/widgets/common.dart` (`TradeCard`)
- Modify: `lib/widgets/shell.dart` (`Indicador`)
- Test: `test/trade_card_test.dart`

**Interfaces:**
- Produces:
  - `TradeCard` ganha `bool recolhivel = false` e `List<Widget> resumo = const []` (selos exibidos ao lado do título). Vira `StatefulWidget`.
  - Com `recolhivel`, o cabeçalho é um `InkWell` com `Semantics(button: true, expanded: aberto)` e um chevron 16 px que gira 180° quando aberto. A `key` do cabeçalho é `Key('recolher-<titulo>')`. O `child` só é construído aberto.
  - `resumo` aparece aberto ou fechado. Exige `titulo`.
  - `Indicador` sempre reserva a linha da dica (`dica ?? ''` com a mesma altura) e perde o `minWidth: 160`, porque quem dá a largura é a `Grade`.

- [ ] Teste `card recolhível começa fechado`: o filho `Text('corpo')` não aparece, o `Text('resumo')` aparece, e a semântica tem `isExpanded: false`.
- [ ] Teste `toque abre e fecha`: um tap em `Key('recolher-Título')` mostra o corpo; outro tap esconde.
- [ ] Teste `indicadores sem dica têm a mesma altura que com dica`: dois `Indicador` numa `Row` com alturas iguais (`tester.getSize`).
- [ ] Implementar, rodar o teste novo mais `flutter test` inteiro e anotar quais testes quebraram por cards fechados (os cards só ficam recolhíveis nas Tasks 4 a 7).
- [ ] Commit `feat(ui): card recolhível e indicador de altura fixa`.

### Task 3: Painel de MKs (TELA1)

**Files:**
- Modify: `lib/screens/dashboard.dart` (`_mkBody`, `_Summary`)
- Create: `lib/widgets/cartao_mk.dart` (bloco de uma MK)
- Test: `test/dashboard_test.dart`

**Interfaces:**
- Consumes: `Grade` (Task 1); `StatusData`, `MkRow`, `HeartbeatLine` (já existem).
- Produces: `CartaoMk({required MkRow mk, required VoidCallback aoAbrir})`. Mostra ponto de status, nome, há quanto tempo, provedor, CPU e memória com barra, uptime e interfaces `ok/total`.

Layout, de cima para baixo:
1. **Faixa de status** em uma linha de selos: "Rede estável" (`fora + comAlerta == 0`) ou "N com problema"; "Monitor ok" / "Monitor parado" (`dadosOk`); "Sede ok" / "Sem conexão da sede" (`sedeOk`); "Firewall · N alertas" (`alertasFw`). Os `Aviso` de hoje continuam acima para os casos graves.
2. **Linha de destaque**, `Grade(minLargura: 220, maxColunas: 4, largos: {0})`:
   - card de marca "Saúde da rede" (`largos: {0}`), com `noAr/total` grande, a `HeartbeatLine` e "interfaces de pé X/Y" (soma de `ifacesOk`/`ifacesTotal`);
   - `Indicador` "Com alerta" (`comAlerta`);
   - `Indicador` "Fora do ar" (`fora`).
   - É isso que ocupa o espaço vazio do TELA1.
3. **Alternância** `AbasPilula(['Blocos', 'Lista'])`, com Blocos como padrão. A escolha fica no `State` (não persiste). Blocos usa `Grade(minLargura: 280)` de `CartaoMk`; Lista é a `_table` atual, sem mudanças.

- [ ] Teste `painel mostra faixa de status e saúde da rede`: com um `StatusData` falso de 22 no ar, 0 alerta e 0 fora, aparecem `'22/22'` e `'Rede estável'`.
- [ ] Teste `blocos é o padrão e lista mostra a tabela`: abre com `CartaoMk`; um tap em `'Lista'` mostra o cabeçalho `'Batimento'`.
- [ ] Ajustar os testes atuais de `dashboard_test.dart` que procuram a tabela (tocar em `'Lista'` antes). Manter as chaves `resumo-no_ar`, `resumo-alerta` e `resumo-fora` nos novos cards.
- [ ] Rodar `flutter test test/dashboard_test.dart` e ver passar.
- [ ] Commit `feat(painel): saúde da rede, faixa de status e MKs em blocos`.

### Task 4: Detalhe da MK (PRINT2)

**Files:**
- Modify: `lib/screens/mk_detail.dart`
- Modify (só `recolhivel: true` mais `resumo`, e trocar o `Text` de título por `titulo:` onde precisar): `MapaRedeCard`, `PortasCard`, `IpsCard`, `IpsecCard`, `PortasLiberadasCard` (`lib/widgets/inventario.dart`, `lib/widgets/mapa.dart`), `EventosCard` (`lib/widgets/eventos.dart`), `SegurancaResumoCard` (`lib/screens/seguranca.dart`)
- Test: `test/mk_detail_test.dart`

**Interfaces:**
- Consumes: `Grade`, `DuasColunas`, `TradeCard(recolhivel, resumo)`.

Layout:
- **≥ 1100 px:** `Row`. À esquerda, a **ficha** com 320 px: status, IPs com cópia, provedor, versão, usuário e os botões de ação empilhados em largura total (Editar em `FilledButton`, Remover em negativo por último). À direita, o conteúdo.
- **< 1100 px:** a ficha vai para o topo.
- **Conteúdo:**
  - `PainelPortas`, como hoje.
  - `Grade(minLargura: 150)` com 8 indicadores: CPU, Memória, Uptime, Versão, Interfaces `ok/total`, Eventos no histórico (`_hist.length`), Quedas (`_hist` com `evento == 'queda'`) e Alertas (`_alertas.length`).
  - `DuasColunas` com Interfaces vigiadas (resumo "X/Y de pé") e Mapa de rede lado a lado, depois os demais cards, todos recolhíveis.
  - Histórico também recolhível, com resumo "N eventos".

- [ ] Teste `interfaces e mapa começam fechados`: aparecem `'Interfaces vigiadas'` e `'Mapa de rede'`, mas não o nome de uma interface vigiada. Depois de um tap no título, ela aparece.
- [ ] Teste `ficha lateral em tela larga`: com `tester.view.physicalSize = Size(1600, 1000)`, o botão `'Editar'` fica à esquerda do texto `'CPU'`.
- [ ] Ajustar os testes de `mk_detail_test.dart` e `mk_reiniciar_test.dart` que dependem de conteúdo de card (abrir o card antes).
- [ ] Rodar `flutter test` e ver passar.
- [ ] Commit `feat(mk): ficha lateral, indicadores iguais e cards recolhíveis em 2 colunas`.

### Task 5: Segurança (TELA5)

**Files:**
- Modify: `lib/screens/seguranca.dart` (`build`, `_cartao`)
- Test: `test/seguranca_test.dart`

**Interfaces:**
- Consumes: `Grade`, `AbasPilula`, `SegurancaResumo.estado` (valores `invadida`, `exposta`, `ok` e outros como `desconhecido` ou erro).

Layout:
1. Linha de destaque, `Grade(minLargura: 200, maxColunas: 5, largos: {0})`:
   - card de marca com o estado mais grave e o texto "N de M MKs expostas ou invadidas";
   - `Indicador` "Verificadas" (com `verificadoEm`);
   - "Expostas" (`exposta + invadida`);
   - "Pendências" (soma de `pendencias.length`).
2. Filtro `AbasPilula(['Todas · N', 'Invadidas · N', 'Expostas · N', 'Protegidas · N'])`. "Protegidas" é `ok`; os demais estados só aparecem em "Todas".
3. `Grade(minLargura: 320)` com `_cartao` de cada MK filtrada. O cartão de hoje continua; a única mudança é uma faixa de gravidade de 4 px no topo, na cor do estado, presa dentro do raio do card (não é borda lateral).
4. Filtro sem MKs: `Text('Nenhuma MK neste filtro.')`.

- [ ] Teste `filtro mostra só expostas`: com 3 resumos (`ok`, `exposta`, `invadida`), um tap em `'Expostas · 1'` deixa só o nome da MK exposta.
- [ ] Teste `filtro vazio avisa`: sem `invadida`, um tap em `'Invadidas · 0'` mostra `'Nenhuma MK neste filtro.'`.
- [ ] Rodar `flutter test test/seguranca_test.dart` e ver passar.
- [ ] Commit `feat(seguranca): indicadores, filtro por situação e grade adaptável`.

### Task 6: Switch (TELA3) e Firewall (TELA4)

**Files:**
- Modify: `lib/screens/switch_detail.dart` (`_indicadores` e os cards)
- Modify: `lib/screens/firewall.dart` (`build`, `_Status`, `_Saude`, `_Licencas`, `_Aparelhos`, `_Eventos`)
- Test: `test/switch_detail_test.dart`, `test/firewall_test.dart`

**Interfaces:**
- Consumes: `Grade`, `TradeCard(recolhivel, resumo)`.

**Switch:**
- `_indicadores` deixa o `Wrap` e passa a usar `Grade(minLargura: 140)`, mantendo os mesmos indicadores. Isso resolve os tamanhos diferentes.
- Tabela de portas, histórico e syslog ficam recolhíveis, com resumos:
  - portas: "N com link · M sem link";
  - histórico: "N eventos";
  - syslog: "N mensagens".
- `PainelPortas` continua sempre aberto: é o visual principal do switch.

**Firewall:**
1. `_Status` continua, com os selos de syslog, SNMP e API.
2. Linha de destaque, `Grade(minLargura: 200, maxColunas: 5, largos: {0})`:
   - card de marca "Ataques barrados · 24 h" (`largos: {0}`). Usa `api.topsTv(base: '/tv/sonicwall')`, uma chamada que já existe: `total` em destaque e `porVia` (Geo-IP / Botnet) embaixo. Se a chamada falhar, o card mostra "—";
   - `Indicador` "Alertas abertos" (`fw.alertasAbertos`);
   - `Indicador` "Túneis VPN" (`saude.tuneis.length`);
   - "Aparelhos" (`aparelhos.length`). A grade fica com `maxColunas: 5`.
3. `DuasColunas` com os cards recolhíveis "Alertas abertos" (resumo "N"), Saúde, Licenças, Aparelhos e Eventos.

- [ ] Teste `indicadores do switch têm a mesma largura`: todos os `Indicador` com `getSize().width` iguais em 1400 px.
- [ ] Teste `alertas do firewall começam fechados`: aparece `'Alertas abertos'` e o resumo, mas não o botão `'Visto'`; depois de um tap ele aparece.
- [ ] Ajustar os testes atuais de `firewall_test.dart` e `switch_detail_test.dart` (abrir o card antes).
- [ ] Rodar `flutter test` e ver passar.
- [ ] Commit `feat(switch,firewall): indicadores iguais e cards recolhíveis`.

### Task 7: Faixas de IP (PRINT6/TELLA7) e Preparar MK (TELA8)

**Files:**
- Modify: `lib/screens/faixas.dart`
- Modify: `lib/screens/preparar_mk.dart`
- Test: `test/faixas_test.dart`, `test/preparar_mk_test.dart`

**Faixas:**
- Linha de destaque, `Grade(minLargura: 220, maxColunas: 4, largos: {0})`: o card de marca "Conferir faixa" (com `ConferirCampo`) ocupa 2 colunas, mais `Indicador` "Condomínios" (`d.mks.length`) e "Faixas" (soma das redes).
- O aviso de sobreposição fica acima, sem mudança.
- Os condomínios vão para `Grade(minLargura: 300)` de `_mk`, com o card da Sede por último dentro da grade.

**Preparar MK:**
- Cada `_card` (e os de `_novaMk`, `_reinicioPublico`, `_alteracoes`) vira `TradeCard(recolhivel: true)`, com o texto curto de hoje como resumo.
- "Expandir todos" e "Recolher todos" ficam nas `acoes` do `AppShell`. Para isso, o `TradeCard` aceita `ValueListenable<bool>? abertoGrupo`: o card abre ou fecha junto quando esse valor muda. A tela guarda um `ValueNotifier<bool>` próprio.

- [ ] Teste `faixas em grade`: em 1600 px, dois cards de condomínio têm o mesmo `dy` e `dx` diferentes.
- [ ] Teste `preparar começa tudo fechado e expandir abre todos`: não aparece nenhum comando (a chave do bloco de código de hoje); depois do tap em `'Expandir todos'` aparecem todos.
- [ ] Ajustar `preparar_mk_test.dart` e `faixas_test.dart`.
- [ ] Rodar `flutter test` e ver passar.
- [ ] Commit `feat(faixas,preparar): grade adaptável e passos recolhíveis`.

### Task 8: Conferência visual e deploy

- [ ] `flutter analyze` sem avisos novos e `flutter test` todo verde.
- [ ] Build web (`flutter build web`), abrir local e conferir as 7 telas no **claro e no escuro**, em 1440 px e em 390 px.
- [ ] Deploy só com OK do usuário, seguindo o procedimento da memória `deploy-servidor.md`.
