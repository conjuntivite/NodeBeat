import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/barra_carregamento.dart';

Widget _app(bool ativo) => MaterialApp(theme: tradeTheme(Brightness.light), home: Scaffold(body: BarraCarregamento(ativo: ativo)));

double _valor(WidgetTester t) => t.widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator)).value!;

void main() {
  testWidgets('comeca em 0% e sobe sem chegar a 100% enquanto carrega', (t) async {
    await t.pumpWidget(_app(true));
    expect(find.text('0%'), findsOneWidget);
    await t.pump(const Duration(seconds: 2));
    final v2 = _valor(t);
    expect(v2, greaterThan(0));
    await t.pump(const Duration(seconds: 60));
    expect(_valor(t), greaterThan(v2));
    expect(_valor(t), lessThan(1));
    expect(find.text('100%'), findsNothing);
  });

  testWidgets('ao terminar mostra 100% e some', (t) async {
    await t.pumpWidget(_app(true));
    await t.pump(const Duration(seconds: 1));
    await t.pumpWidget(_app(false));
    await t.pump();
    expect(find.text('100%'), findsOneWidget);
    await t.pump(const Duration(milliseconds: 500));
    expect(t.binding.hasScheduledFrame, isFalse); // ticker parado: nada fica animando
    expect(find.byType(LinearProgressIndicator), findsNothing);
  });

  testWidgets('nova carga recomeca do 0%', (t) async {
    await t.pumpWidget(_app(true));
    await t.pump(const Duration(seconds: 3));
    await t.pumpWidget(_app(false));
    await t.pump(const Duration(milliseconds: 500));
    await t.pumpWidget(_app(true));
    expect(find.text('0%'), findsOneWidget);
  });

  testWidgets('inativa desde o inicio nao mostra nada', (t) async {
    await t.pumpWidget(_app(false));
    expect(find.byType(LinearProgressIndicator), findsNothing);
  });
}
