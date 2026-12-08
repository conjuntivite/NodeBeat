import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/shell.dart';

Future<void> _show(WidgetTester t, {double largura = 1400, Brightness b = Brightness.light}) async {
  t.view.physicalSize = Size(largura, 1000);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': true, 'tema': null});
  addTearDown(() => usuarioAtual.value = null);
  await t.pumpWidget(MaterialApp(
    theme: tradeTheme(b),
    home: AppShell(ativo: 'eventos', titulo: 'Eventos', body: const SizedBox(), aoNavegar: (_) {}),
  ));
  await t.pumpAndSettle();
}

void main() {
  testWidgets('menu em três blocos: equipamentos, operação e administração', (t) async {
    await _show(t);
    expect(find.byKey(const Key('nav-divisoria-atendimentos')), findsOneWidget);
    expect(find.byKey(const Key('nav-divisoria-preparar')), findsOneWidget);
    double y(String k) => t.getTopLeft(find.byKey(Key(k))).dy;
    expect(y('nav-firewall') < y('nav-divisoria-atendimentos'), isTrue);
    expect(y('nav-divisoria-atendimentos') < y('nav-atendimentos'), isTrue);
    expect(y('nav-relatorio') < y('nav-divisoria-preparar'), isTrue);
    expect(y('nav-divisoria-preparar') < y('nav-preparar'), isTrue);
  });

  testWidgets('ícone de Atendimentos aparece na barra, nos dois temas e no menu estreito', (t) async {
    for (final b in Brightness.values) {
      await _show(t, b: b);
      expect(find.descendant(of: find.byKey(const Key('nav-atendimentos')), matching: find.byIcon(Icons.view_kanban_outlined)),
          findsOneWidget);
    }
    await _show(t, largura: 400);
    await t.tap(find.byTooltip('Menu'));
    await t.pumpAndSettle();
    expect(find.text('Atendimentos'), findsOneWidget);
    expect(find.byKey(const Key('nav-divisoria-atendimentos')), findsOneWidget);
    expect(t.takeException(), isNull);
  });
}
