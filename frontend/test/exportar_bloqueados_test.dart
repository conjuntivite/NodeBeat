import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/exportar.dart';

Future<List<String>> _show(WidgetTester t, Widget Function(void Function(String)) botao, {Brightness tema = Brightness.light}) async {
  final urls = <String>[];
  await t.pumpWidget(MaterialApp(theme: tradeTheme(tema), home: Scaffold(body: Center(child: botao(urls.add)))));
  return urls;
}

void main() {
  testWidgets('firewall: escolhe o período e baixa o PDF', (t) async {
    final urls = await _show(
      t,
      (b) => ExportarBloqueados(
        rotulo: 'Exportar IPs bloqueados',
        caminho: '/api/firewalls/f1/bloqueados',
        periodos: periodosBloqueio,
        baixar: b,
      ),
    );
    await t.tap(find.text('Exportar IPs bloqueados'));
    await t.pumpAndSettle();
    expect(find.text('30 dias'), findsOneWidget);
    await t.tap(find.text('7 dias'));
    await t.pump();
    await t.tap(find.text('PDF'));
    await t.pumpAndSettle();
    expect(urls, ['/api/firewalls/f1/bloqueados.pdf?horas=168']);
    expect(find.text('PDF'), findsNothing); // o diálogo fecha
  });

  testWidgets('MKs: sem período, baixa o CSV no tema escuro', (t) async {
    final urls = await _show(
      t,
      (b) => ExportarBloqueados(rotulo: 'Exportar IPs bloqueados nas MKs', caminho: '/api/seguranca/bloqueados', baixar: b),
      tema: Brightness.dark,
    );
    await t.tap(find.text('Exportar IPs bloqueados nas MKs'));
    await t.pumpAndSettle();
    expect(find.text('7 dias'), findsNothing);
    await t.tap(find.text('CSV (Excel)'));
    await t.pumpAndSettle();
    expect(urls, ['/api/seguranca/bloqueados.csv']);
    expect(t.takeException(), isNull);
  });
}
