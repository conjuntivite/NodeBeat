import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/shell.dart';

Future<List<String>> _show(WidgetTester t,
    {double largura = 1400, Brightness b = Brightness.light, bool admin = true, String ativo = 'eventos'}) async {
  final idos = <String>[];
  t.view.physicalSize = Size(largura, 1000);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': admin, 'tema': null});
  addTearDown(() => usuarioAtual.value = null);
  await t.pumpWidget(MaterialApp(
    theme: tradeTheme(b),
    home: AppShell(ativo: ativo, titulo: 'X', body: const SizedBox(), aoNavegar: idos.add, contadores: const {'seguranca': 2, 'ataques': 1}),
  ));
  await t.pumpAndSettle();
  return idos;
}

void main() {
  testWidgets('menu em três blocos: equipamentos, operação e administração', (t) async {
    await _show(t);
    expect(find.byKey(const Key('nav-divisoria-atendimentos')), findsOneWidget);
    expect(find.byKey(const Key('nav-divisoria-grupo-admin')), findsOneWidget);
    double y(String k) => t.getTopLeft(find.byKey(Key(k))).dy;
    expect(y('nav-firewall') < y('nav-divisoria-atendimentos'), isTrue);
    expect(y('nav-divisoria-atendimentos') < y('nav-atendimentos'), isTrue);
    expect(y('nav-grupo-relatorios') < y('nav-divisoria-grupo-admin'), isTrue);
    expect(y('nav-divisoria-grupo-admin') < y('nav-grupo-admin'), isTrue);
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

  testWidgets('8 itens na barra: os demais ficam nos submenus', (t) async {
    await _show(t);
    for (final k in ['mk', 'switch', 'firewall', 'atendimentos', 'eventos', 'grupo-seguranca', 'grupo-relatorios', 'grupo-admin']) {
      expect(find.byKey(Key('nav-$k')), findsOneWidget, reason: k);
    }
    for (final k in ['ataques', 'seguranca', 'cobertura', 'relatorio', 'preparar', 'usuarios', 'auditoria']) {
      expect(find.byKey(Key('nav-$k')), findsNothing, reason: k);
    }
  });

  testWidgets('submenu abre ao lado e navega para o item escolhido', (t) async {
    final idos = await _show(t);
    await t.tap(find.byKey(const Key('nav-grupo-seguranca')));
    await t.pumpAndSettle();
    expect(find.text('Ataques'), findsOneWidget);
    expect(t.getTopLeft(find.byKey(const Key('nav-ataques'))).dx > t.getTopRight(find.byKey(const Key('nav-grupo-seguranca'))).dx,
        isTrue);
    await t.tap(find.byKey(const Key('nav-ataques')));
    await t.pumpAndSettle();
    expect(idos, ['ataques']);
  });

  testWidgets('grupo soma os contadores e fica ativo quando um filho está aberto', (t) async {
    await _show(t, ativo: 'cobertura');
    expect(find.descendant(of: find.byKey(const Key('contador-grupo-seguranca')), matching: find.text('3')), findsOneWidget);
    final sem = t.widget<Semantics>(find.ancestor(of: find.byKey(const Key('nav-grupo-relatorios')), matching: find.byType(Semantics)).first);
    expect(sem.properties.selected, isTrue);
  });

  testWidgets('Usuários e Auditoria só no submenu do admin', (t) async {
    await _show(t, admin: false);
    await t.tap(find.byKey(const Key('nav-grupo-admin')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('nav-preparar')), findsOneWidget);
    expect(find.byKey(const Key('nav-usuarios')), findsNothing);
    expect(find.byKey(const Key('nav-auditoria')), findsNothing);
  });

  testWidgets('no celular o submenu funciona dentro do menu', (t) async {
    final idos = await _show(t, largura: 400);
    await t.tap(find.byTooltip('Menu'));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('nav-grupo-relatorios')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('nav-cobertura')));
    await t.pumpAndSettle();
    expect(idos, ['cobertura']);
    expect(find.byType(Drawer), findsNothing);
  });

  testWidgets('notebook com Chrome (600 px úteis) não precisa rolar o menu, com som e sair no rodapé', (t) async {
    t.view.physicalSize = const Size(1400, 600);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': true, 'tema': null});
    addTearDown(() => usuarioAtual.value = null);
    await t.pumpWidget(MaterialApp(theme: tradeTheme(Brightness.light), home: AppShell(
      ativo: 'mk', titulo: 'X', body: const SizedBox(),
      rodape: [IconButton(tooltip: 'Som', onPressed: () {}, icon: const Icon(Icons.volume_up_outlined))],
      fim: [IconButton(tooltip: 'Sair', onPressed: () {}, icon: const Icon(Icons.logout))],
    )));
    await t.pumpAndSettle();
    final rolagem = find.descendant(of: find.bySemanticsLabel('Navegação principal'), matching: find.byType(Scrollable));
    expect(t.state<ScrollableState>(rolagem.first).position.maxScrollExtent, 0);
  });
}
