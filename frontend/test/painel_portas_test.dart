import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/theme/tokens.g.dart';
import 'package:nodebeat/widgets/painel_portas.dart';

PortaVista _p(String n, [String e = 'up', bool uplink = false]) => PortaVista(nome: n, estado: e, uplink: uplink);

Widget _app(Widget w, [Brightness b = Brightness.light]) =>
    MaterialApp(theme: tradeTheme(b), home: Scaffold(body: SingleChildScrollView(child: w)));

void main() {
  testWidgets('ordena ímpar em cima e par embaixo', (tester) async {
    await tester.pumpWidget(_app(PainelPortas(portas: [_p('0/4'), _p('0/2'), _p('0/3'), _p('0/1')])));
    Offset at(String n) => tester.getTopLeft(find.byKey(Key('porta-$n')));
    expect(at('0/1').dy, at('0/3').dy);
    expect(at('0/2').dy, at('0/4').dy);
    expect(at('0/1').dy, lessThan(at('0/2').dy));
    expect(at('0/1').dx, lessThan(at('0/3').dx));
  });

  testWidgets('5 portas: fileira de baixo alinhada à esquerda com a de cima', (tester) async {
    await tester.pumpWidget(_app(PainelPortas(portas: [for (var i = 1; i <= 5; i++) _p('0/$i')])));
    Offset at(String n) => tester.getTopLeft(find.byKey(Key('porta-$n')));
    expect(at('0/2').dx, at('0/1').dx);
  });

  testWidgets('paridade pelo número do nome: ether2..ether5', (tester) async {
    await tester.pumpWidget(_app(PainelPortas(portas: [for (var i = 2; i <= 5; i++) _p('ether$i')])));
    Offset at(String n) => tester.getTopLeft(find.byKey(Key('porta-$n')));
    expect(at('ether3').dy, at('ether5').dy);
    expect(at('ether2').dy, at('ether4').dy);
    expect(at('ether3').dy, lessThan(at('ether2').dy));
  });

  testWidgets('SFP vai para o grupo da direita', (tester) async {
    await tester.pumpWidget(_app(PainelPortas(portas: [_p('sfp1'), _p('ether1'), _p('ether2')])));
    expect(tester.getTopLeft(find.byKey(const Key('porta-sfp1'))).dx,
        greaterThan(tester.getTopLeft(find.byKey(const Key('porta-ether2'))).dx));
  });

  testWidgets('cores por estado nos dois temas', (tester) async {
    for (final b in [Brightness.light, Brightness.dark]) {
      final t = b == Brightness.light ? TradeTokens.light : TradeTokens.dark;
      await tester.pumpWidget(_app(PainelPortas(portas: [_p('1', 'caiu'), _p('2', 'up'), _p('3', 'down')]), b));
      await tester.pumpAndSettle();
      Color? cor(String n) => ((tester.widget<Container>(find.byKey(Key('porta-$n'))).decoration) as BoxDecoration).color;
      expect(cor('1'), t.negativeFill);
      expect(cor('2'), t.positiveFill);
      expect(cor('3'), t.borderStrong); // sem link: neutro forte, visível sobre bgSurface
    }
  });

  test('estadoPorta respeita 24 h', () {
    final agora = DateTime.utc(2026, 1, 2, 12);
    expect(estadoPorta({'up': true}, agora), 'up');
    expect(estadoPorta({'up': false, 'caiu_em': '2026-01-02T00:00:00+00:00'}, agora), 'caiu');
    expect(estadoPorta({'up': false, 'caiu_em': '2026-01-01T11:00:00+00:00'}, agora), 'down');
    expect(estadoPorta({'up': false}, agora), 'down');
  });

  testWidgets('toque chama aoTocar', (tester) async {
    PortaVista? tocada;
    await tester.pumpWidget(_app(PainelPortas(portas: [_p('0/1')], aoTocar: (p) => tocada = p)));
    await tester.tap(find.byKey(const Key('porta-0/1')));
    expect(tocada?.nome, '0/1');
  });

  Widget larg(double w, Widget c) => _app(Align(alignment: Alignment.topLeft, child: SizedBox(width: w, child: c)));
  double dir(WidgetTester t, String n) => t.getTopRight(find.byKey(Key('porta-$n'))).dx;
  double larguraPorta(WidgetTester t, String n) => t.getSize(find.byKey(Key('porta-$n'))).width;

  testWidgets('em linha: ether1..ether5 na mesma fileira, em ordem', (tester) async {
    await tester.pumpWidget(larg(800, PainelPortas(emLinha: true, portas: [for (final i in [3, 1, 5, 2, 4]) _p('ether$i')])));
    Offset at(String n) => tester.getTopLeft(find.byKey(Key('porta-$n')));
    for (var i = 2; i <= 5; i++) {
      expect(at('ether$i').dy, at('ether1').dy);
      expect(at('ether$i').dx, greaterThan(at('ether${i - 1}').dx));
    }
  });

  testWidgets('em linha: SFP à direita, encostada no fim', (tester) async {
    await tester.pumpWidget(larg(800, PainelPortas(emLinha: true, portas: [_p('sfp1'), for (var i = 1; i <= 5; i++) _p('ether$i')])));
    expect(dir(tester, 'sfp1'), closeTo(800, 1));
  });

  testWidgets('switch 24 portas em 1000 px ocupa a largura', (tester) async {
    tester.view.physicalSize = const Size(1400, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(larg(1000, PainelPortas(portas: [for (var i = 1; i <= 24; i++) _p('0/$i')])));
    expect(dir(tester, '0/24'), closeTo(1000, 1));
    expect(larguraPorta(tester, '0/1'), greaterThan(24));
  });

  testWidgets('porta presa em 64 px', (tester) async {
    tester.view.physicalSize = const Size(1400, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(larg(1200, PainelPortas(emLinha: true, portas: [for (var i = 1; i <= 3; i++) _p('ether$i')])));
    expect(larguraPorta(tester, 'ether1'), 64);
  });

  testWidgets('360 px com 24 ether + 2 sfp em linha não estoura', (tester) async {
    await tester.pumpWidget(larg(360, PainelPortas(emLinha: true, portas: [
      for (var i = 1; i <= 24; i++) _p('ether$i'), _p('sfp1'), _p('sfp2'),
    ])));
    expect(tester.takeException(), isNull);
    for (final n in [for (var i = 1; i <= 24; i++) 'ether$i', 'sfp1', 'sfp2']) {
      expect(dir(tester, n), lessThanOrEqualTo(360));
    }
  });

  testWidgets('switch 48 portas em 360 px não estoura', (tester) async {
    await tester.pumpWidget(larg(360, PainelPortas(portas: [for (var i = 1; i <= 48; i++) _p('0/$i')])));
    expect(tester.takeException(), isNull);
    expect(dir(tester, '0/48'), lessThanOrEqualTo(360));
  });

  testWidgets('vazio não quebra', (tester) async {
    await tester.pumpWidget(larg(400, const PainelPortas(portas: [])));
    expect(tester.takeException(), isNull);
  });
}
