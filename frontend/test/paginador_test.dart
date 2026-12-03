import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/paginador.dart';

Widget _app(int n) => MaterialApp(
      theme: tradeTheme(Brightness.light),
      home: Scaffold(body: SingleChildScrollView(child: Paginado(porPagina: 10, itens: [for (var i = 0; i < n; i++) Text('linha $i')]))),
    );

void main() {
  testWidgets('poucas linhas: sem paginador', (t) async {
    await t.pumpWidget(_app(10));
    expect(find.text('linha 9'), findsOneWidget);
    expect(find.byTooltip('Próxima página'), findsNothing);
  });

  testWidgets('muitas linhas: 10 por página, avança e volta', (t) async {
    await t.pumpWidget(_app(25));
    expect(find.text('linha 9'), findsOneWidget);
    expect(find.text('linha 10'), findsNothing);
    expect(find.text('1–10 de 25'), findsOneWidget);
    await t.tap(find.byTooltip('Próxima página'));
    await t.pump();
    expect(find.text('linha 10'), findsOneWidget);
    expect(find.text('linha 0'), findsNothing);
    await t.tap(find.byTooltip('Próxima página'));
    await t.pump();
    expect(find.text('21–25 de 25'), findsOneWidget);
    expect(t.widget<IconButton>(find.widgetWithIcon(IconButton, Icons.chevron_right)).onPressed, isNull);
    await t.tap(find.byTooltip('Página anterior'));
    await t.pump();
    expect(find.text('11–20 de 25'), findsOneWidget);
  });

  testWidgets('lista encolhe na atualização: volta para a última página que existe', (t) async {
    await t.pumpWidget(_app(25));
    await t.tap(find.byTooltip('Próxima página'));
    await t.pump();
    await t.tap(find.byTooltip('Próxima página'));
    await t.pump();
    await t.pumpWidget(_app(12));
    expect(find.text('11–12 de 12'), findsOneWidget);
  });
}
