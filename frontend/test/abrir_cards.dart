import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

/// Abre todos os cards recolhíveis da tela (começam fechados).
Future<void> abrirCards(WidgetTester t) async {
  final cabecalhos = find.byWidgetPredicate(
      (w) => w.key is ValueKey<String> && (w.key! as ValueKey<String>).value.startsWith('recolher-'));
  for (final k in [for (final e in cabecalhos.evaluate()) e.widget.key!]) {
    await t.ensureVisible(find.byKey(k));
    await t.tap(find.byKey(k));
    await t.pump();
  }
}
