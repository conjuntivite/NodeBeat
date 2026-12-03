import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/common.dart';
import 'package:nodebeat/widgets/shell.dart';

Widget _app(Widget w) => MaterialApp(theme: tradeTheme(Brightness.light), home: Scaffold(body: SingleChildScrollView(child: w)));

void main() {
  testWidgets('card recolhível começa fechado', (tester) async {
    final h = tester.ensureSemantics();
    await tester.pumpWidget(_app(const TradeCard(titulo: 'Título', recolhivel: true, resumo: [Text('resumo')], child: Text('corpo'))));
    expect(find.text('corpo'), findsNothing);
    expect(find.text('resumo'), findsOneWidget);
    expect(tester.getSemantics(find.byKey(const Key('recolher-Título'))), isSemantics(isButton: true, hasExpandedState: true, isExpanded: false));
    h.dispose();
  });

  testWidgets('seta do recolhível encosta na direita', (tester) async {
    await tester.pumpWidget(_app(const TradeCard(titulo: 'T', recolhivel: true, resumo: [Text('r')], child: Text('corpo'))));
    final seta = tester.getTopRight(find.byIcon(Icons.expand_more)).dx;
    final card = tester.getTopRight(find.byType(TradeCard)).dx;
    expect(card - seta, lessThan(24)); // só o padding do card
  });

  testWidgets('toque abre e fecha', (tester) async {
    await tester.pumpWidget(_app(const TradeCard(titulo: 'Título', recolhivel: true, child: Text('corpo'))));
    await tester.tap(find.byKey(const Key('recolher-Título')));
    await tester.pump();
    expect(find.text('corpo'), findsOneWidget);
    await tester.tap(find.byKey(const Key('recolher-Título')));
    await tester.pump();
    expect(find.text('corpo'), findsNothing);
  });

  testWidgets('grupo abre e fecha todos', (tester) async {
    final grupo = ValueNotifier(false);
    await tester.pumpWidget(_app(Column(children: [
      TradeCard(titulo: 'A', recolhivel: true, abertoGrupo: grupo, child: const Text('a')),
      TradeCard(titulo: 'B', recolhivel: true, abertoGrupo: grupo, child: const Text('b')),
    ])));
    grupo.value = true;
    await tester.pump();
    expect(find.text('a'), findsOneWidget);
    expect(find.text('b'), findsOneWidget);
    grupo.value = false;
    await tester.pump();
    expect(find.text('a'), findsNothing);
  });

  testWidgets('indicadores sem dica têm a mesma altura que com dica', (tester) async {
    await tester.pumpWidget(_app(const Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Expanded(child: Indicador(key: Key('a'), rotulo: 'CPU', valor: '4%')),
      Expanded(child: Indicador(key: Key('b'), rotulo: 'PoE', valor: '49 W', dica: 'de 195 W')),
    ])));
    expect(tester.getSize(find.byKey(const Key('a'))).height, tester.getSize(find.byKey(const Key('b'))).height);
  });
}
