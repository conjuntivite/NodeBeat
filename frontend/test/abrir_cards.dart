import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

/// Abre todos os cards recolhíveis da tela (começam fechados) e volta ao topo.
/// Um card aberto pode empurrar os seguintes para fora da lista preguiçosa: rola até cada um antes do toque.
Future<void> abrirCards(WidgetTester t) async {
  final cabecalhos = find.byWidgetPredicate(
      (w) => w.key is ValueKey<String> && (w.key! as ValueKey<String>).value.startsWith('recolher-'));
  final chaves = [for (final e in cabecalhos.evaluate()) e.widget.key!];
  if (chaves.isEmpty) return;
  // a rolagem da página é a mais próxima do primeiro card
  final pagina = find.ancestor(of: find.byKey(chaves.first), matching: find.byType(Scrollable));
  final ScrollableState? rolagem = pagina.evaluate().isEmpty ? null : t.state<ScrollableState>(pagina.first);
  for (final k in chaves) {
    if (find.byKey(k).evaluate().isEmpty && rolagem != null) {
      await t.scrollUntilVisible(find.byKey(k), 300, scrollable: find.byWidget(rolagem.widget));
    }
    await t.ensureVisible(find.byKey(k));
    await t.pump(); // ensureVisible só pula a rolagem; o desenho vem no pump
    await t.tap(find.byKey(k));
    await t.pump();
  }
  if (rolagem != null && rolagem.mounted) {
    rolagem.position.jumpTo(0); // volta ao topo, como o teste espera
    await t.pump();
  }
}
