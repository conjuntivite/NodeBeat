# Lote 1 — ajustes de tela: plano

> **Para agentes:** use superpowers:executing-plans (execução inline + 1 revisor no fim). Passos com checkbox.

**Objetivo:** portas da MK em linha e painel de portas responsivo; rodapé fixo nos cards da Segurança; mapas de ataque numa aba só.
**Arquitetura:** só frontend Flutter; nada de backend.
**Stack:** Flutter web, `material_ui`, flutter_test.
**Spec:** `docs/superpowers/specs/2026-12-03-lote1-ajustes-tela-design.md`

## Restrições globais
- Trade UI: só tokens (`tokensOf(context)`), temas claro e escuro, sem emoji, números tabulares.
- Textos de interface em pt-BR.
- Comandos rodam em `frontend/`: `flutter test` e `flutter analyze` (este tem que terminar limpo).

## Foco da revisão
1. **MK com muitas portas em 360 px** (ex.: 24 ether + 2 SFP): nada pode estourar a largura nem gerar overflow. A fileira quebra.
2. **Switch sem portas ou só com SFP:** o painel não quebra.
3. **Card da Segurança dentro de `Grade(alturaIgual)`:** IntrinsicHeight não aceita LayoutBuilder nos filhos, então o rodapé não pode usar LayoutBuilder.
4. **Trocar de MKs para Sede e voltar:** o mapa recomeça com a fonte certa, sem misturar ataques das duas.
5. **Rota `/ataques/sede` salva no navegador:** continua abrindo, já com Sede selecionado.

---

### Tarefa 1: PainelPortas em linha e responsivo

**Arquivos:**
- Modificar: `frontend/lib/widgets/painel_portas.dart`, `frontend/lib/screens/mk_detail.dart:233`
- Testes: `frontend/test/painel_portas_test.dart`

**Interface:** `PainelPortas({required List<PortaVista> portas, void Function(PortaVista)? aoTocar, bool emLinha = false})`. As chaves `Key('porta-<nome>')` continuam.

- [ ] **Passo 1: escrever os testes que falham.** Envolver o painel em `SizedBox(width: W)`.
  - `em linha: ether1..ether5 na mesma fileira, em ordem`: dy igual e dx crescente.
  - `em linha: SFP à direita, encostada no fim`: a borda direita da sfp1 fica a até 1 px de W (W = 800).
  - `switch 24 portas em 1000 px ocupa a largura`: a borda direita da última porta (0/24) fica a até 1 px de 1000, e a largura da porta é maior que 24.
  - `porta presa em 64 px`: `ether1..ether3` em linha com W = 1200 dá largura de porta igual a 64.
  - `360 px com 24 ether + 2 sfp em linha não estoura`: sem exceção de overflow, e a borda direita de todas as portas fica ≤ 360.
  - `vazio não quebra`: `portas: []` renderiza sem erro.
  - Os testes antigos (ímpar em cima, SFP à direita, cores) continuam passando, pois não usam emLinha.
- [ ] **Passo 2: rodar e ver falhar.** `flutter test test/painel_portas_test.dart`. Esperado: FAIL, porque o parâmetro `emLinha` não existe.
- [ ] **Passo 3: implementar.**
  - **Medidas.**
    - LayoutBuilder; cada grupo conta como colunas: em duas fileiras, `ceil(n/2)`; em linha, `n`.
    - A largura de uma porta é `((W - espaços entre grupos) / colunas - t.space1)`, presa em [24, 64]; a altura é 0,8 disso.
  - **Distribuição.**
    - Se a largura natural cabe em W, usar `Row(mainAxisAlignment: spaceBetween)` com os grupos; senão, `Wrap`.
    - No modo em linha, a fileira do grupo é um `Wrap`.
  - **Uso na MK.** `mk_detail.dart` passa `emLinha: true`.
- [ ] **Passo 4: rodar e ver passar.** O mesmo comando de antes, mais `flutter test test/mk_detail_test.dart test/switch_detail_test.dart`. Esperado: PASS.
- [ ] **Passo 5: commit** `feat(portas): MK com portas em linha e painel que ocupa a largura do card`

### Tarefa 2: rodapé fixo nos cards da Segurança

**Arquivos:**
- Modificar: `frontend/lib/screens/seguranca.dart` (`_cartaoCorpo`)
- Testes: `frontend/test/seguranca_test.dart`

- [ ] **Passo 1: teste que falha:** `Ver detalhes alinhado no rodapé`.
  - Montar duas MKs na mesma linha (largura 1400): uma com 3 pendências e outra sem nenhuma.
  - Os dois botões "Ver detalhes" têm o mesmo `dy`.
- [ ] **Passo 2: rodar e ver falhar.** `flutter test test/seguranca_test.dart`. Esperado: FAIL, com dy diferente.
- [ ] **Passo 3: implementar.** Trocar o `SizedBox(height: space3)` antes do Wrap de botões por `SizedBox(height: space3)` seguido de `Spacer()`. Sem LayoutBuilder.
  - Conferir que `TradeCard` repassa a altura esticada. Se não repassar, fazer o card esticar dentro da linha.
- [ ] **Passo 4: rodar e ver passar.** Esperado: PASS.
- [ ] **Passo 5: commit** `fix(seguranca): Ver detalhes fixo no rodapé do card`

### Tarefa 3: mapas de ataque numa aba só

**Arquivos:**
- Modificar: `frontend/lib/screens/ataques.dart`, `frontend/lib/main.dart:6,51`, `frontend/lib/widgets/shell.dart:20,28`
- Apagar: `frontend/lib/screens/ataques_sede.dart`, `frontend/test/ataques_sede_test.dart`
- Testes: `frontend/test/ataques_test.dart`. A cobertura do teste da sede migra para cá.

**Interface:** `AtaquesScreen({required ApiClient api, bool sede = false})`.

- [ ] **Passo 1: testes que falham** em `ataques_test.dart`:
  - **`seletor troca para a sede e lê /tv/sonicwall`:**
    - tocar em "Sede (firewall)" leva a ler `/api/tv/sonicwall/ataques`;
    - "Bloquear" some;
    - o subtítulo vira "Tentativas barradas pelo firewall da sede, ao vivo".
  - **`sede: true abre com Sede selecionado`:** a primeira leitura é de `/api/tv/sonicwall/ataques`, e nada de `/api/eventos`.
  - **`botões de TV`:** os tooltips "TV das MKs" e "TV da sede" estão presentes.
  - **`menu sem Mapa da sede`:** `find.byKey(Key('nav-ataques-sede'))` não acha nada, e `nav-ataques` existe.
- [ ] **Passo 2: rodar e ver falhar.** `flutter test test/ataques_test.dart`. Esperado: FAIL.
- [ ] **Passo 3: implementar.**
  - **Tela.** `AtaquesScreen` vira StatefulWidget, com o estado `_sede` iniciando em `widget.sede`.
    - `AbasPilula(itens: ['MKs', 'Sede (firewall)'])` no topo do body.
    - Mapa: `MapaAtaques(key: ValueKey(_sede), ...)`. Com sede, `fonteTv: '/tv/sonicwall'` e sem `aoBloquear`; sem sede, o comportamento atual.
    - Ações: dois `TextButton.icon` com `Icons.open_in_new`, chamando `abrirMapaEmNovaAba('/tv')` e `abrirMapaEmNovaAba('/tv/sonicwall')`, com tooltip igual ao rótulo.
  - **Menu e rotas.**
    - Em `shell.dart`, tirar a entrada `ataques-sede` e a rota dela.
    - Em `main.dart`, `['ataques','sede']` passa a dar `AtaquesScreen(api: api, sede: true)`, e o import é removido.
    - Apagar os dois arquivos da sede.
- [ ] **Passo 4: rodar e ver passar.** Primeiro `flutter test test/ataques_test.dart`, depois `flutter test` e `flutter analyze`. Esperado: tudo PASS e analyze limpo.
- [ ] **Passo 5: commit** `feat(ataques): mapas das MKs e da sede numa aba só, com botões de TV`

### Fim

- [ ] **Conferência visual (golden temporário).** Detalhe da MK, detalhe do switch, Segurança e Ataques, cada um nos temas claro e escuro e em 1400 e 360 px. Olhar as imagens e não commitar os goldens.
- [ ] **Revisão do branch inteiro** por um revisor novo.
- [ ] **Corrigir o que for Crítico ou Importante**, cada correção com teste vermelho → verde.
