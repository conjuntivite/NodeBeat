import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/grade.dart';

Widget _app(double largura, Widget w) => MaterialApp(
      theme: tradeTheme(Brightness.light),
      home: Scaffold(body: SingleChildScrollView(child: Align(alignment: Alignment.topLeft, child: SizedBox(width: largura, child: w)))),
    );

List<Widget> _caixas(int n) => [for (var i = 0; i < n; i++) SizedBox(key: Key('c$i'), height: 40)];

void main() {
  setUp(() {
    final v = TestWidgetsFlutterBinding.instance.platformDispatcher.views.first;
    v.physicalSize = const Size(1700, 900);
    v.devicePixelRatio = 1;
  });
  tearDown(() => TestWidgetsFlutterBinding.instance.platformDispatcher.views.first.reset());
  double larg(WidgetTester t, int i) => t.getSize(find.byKey(Key('c$i'))).width;

  testWidgets('grade divide em colunas iguais', (tester) async {
    await tester.pumpWidget(_app(1000, Grade(minLargura: 160, children: _caixas(5))));
    final gap = tester.getTopLeft(find.byKey(const Key('c1'))).dx - tester.getTopRight(find.byKey(const Key('c0'))).dx;
    for (var i = 0; i < 5; i++) {
      expect(larg(tester, i), closeTo((1000 - 4 * gap) / 5, .01));
    }
    expect(tester.getTopLeft(find.byKey(const Key('c4'))).dy, tester.getTopLeft(find.byKey(const Key('c0'))).dy);
  });

  testWidgets('largo ocupa duas colunas', (tester) async {
    await tester.pumpWidget(_app(1000, Grade(minLargura: 160, maxColunas: 5, largos: const {0}, children: _caixas(4))));
    final gap = tester.getTopLeft(find.byKey(const Key('c1'))).dx - tester.getTopRight(find.byKey(const Key('c0'))).dx;
    final col = (1000 - 4 * gap) / 5;
    expect(larg(tester, 0), closeTo(2 * col + gap, .01));
    expect(larg(tester, 1), closeTo(col, .01));
  });

  testWidgets('altura igual estica a linha até o mais alto', (tester) async {
    await tester.pumpWidget(_app(1000, Grade(minLargura: 160, maxColunas: 4, largos: const {0}, alturaIgual: true, children: [
      const SizedBox(key: Key('c0'), height: 120),
      Container(key: const Key('c1'), height: 40),
      Container(key: const Key('c2')),
    ])));
    expect(tester.getSize(find.byKey(const Key('c1'))).height, 120);
    expect(tester.getSize(find.byKey(const Key('c2'))).height, 120);
  });

  testWidgets('grade vira uma coluna em 360 px', (tester) async {
    await tester.pumpWidget(_app(360, Grade(minLargura: 300, largos: const {0}, children: _caixas(3))));
    for (var i = 0; i < 3; i++) {
      expect(larg(tester, i), 360);
    }
  });

  testWidgets('duas colunas alterna e empilha em tela estreita', (tester) async {
    await tester.pumpWidget(_app(1600, DuasColunas(children: _caixas(3))));
    double dx(int i) => tester.getTopLeft(find.byKey(Key('c$i'))).dx;
    expect(dx(1), greaterThan(dx(0)));
    expect(dx(2), dx(0));
    await tester.pumpWidget(_app(800, DuasColunas(children: _caixas(3))));
    expect(dx(1), dx(0));
  });
}
