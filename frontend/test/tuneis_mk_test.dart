import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/common.dart';
import 'package:nodebeat/widgets/tuneis_mk.dart';

final _tuneis = MkEstado.fromJson({
  'status': 'no_ar',
  'tuneis': [
    {'tipo': 'wireguard', 'nome': 'matriz', 'situacao': 'de_pe', 'contato_s': 31, 'rx': 1572864, 'tx': 2048},
    {'tipo': 'ipsec', 'nome': '200.1.1.1', 'situacao': 'de_pe', 'contato_s': 3600, 'rx': null, 'tx': null},
    {'tipo': 'wireguard', 'nome': 'lago', 'situacao': 'caido', 'contato_s': 7200, 'rx': 10, 'tx': 10},
    {'tipo': 'wireguard', 'nome': 'casa', 'situacao': 'nunca', 'contato_s': null, 'rx': 0, 'tx': 0},
  ],
}).tuneis;

Future<void> _show(WidgetTester t, List<TunelMk> tuneis, Brightness b) async {
  await t.pumpWidget(MaterialApp(
      theme: tradeTheme(b), home: Scaffold(body: SingleChildScrollView(child: TuneisMkCard(tuneis: tuneis)))));
  await t.pumpAndSettle();
}

void main() {
  test('bytesCurto', () {
    expect([bytesCurto(500), bytesCurto(2048), bytesCurto(1572864), bytesCurto(3221225472)],
        ['500 B', '2,0 KB', '1,5 MB', '3,0 GB']);
  });

  for (final b in Brightness.values) {
    testWidgets('$b: mostra cada túnel com situação e detalhe', (t) async {
      await _show(t, _tuneis, b);
      expect(find.text('WireGuard · matriz'), findsOneWidget);
      expect(find.text('IPsec · 200.1.1.1'), findsOneWidget);
      expect(find.text('De pé'), findsNWidgets(2));
      expect(find.text('Caído'), findsOneWidget);
      expect(find.text('Nunca conectou'), findsOneWidget);
      expect(find.text('Último contato há 31 s · ↓ 1,5 MB · ↑ 2,0 KB'), findsOneWidget);
      expect(find.text('De pé há 1 h'), findsOneWidget);
    });

    testWidgets('$b: resumo conta de pé e caídos', (t) async {
      await _show(t, _tuneis, b);
      expect(find.text('2 de pé'), findsOneWidget);
      expect(find.text('1 caído'), findsOneWidget);
    });
  }

  test('nome que chega como número não quebra o estado', () {
    final e = MkEstado.fromJson({'status': 'no_ar', 'tuneis': [
      {'tipo': 'wireguard', 'nome': 123, 'situacao': 'de_pe', 'contato_s': 1, 'rx': 0, 'tx': 0},
    ]});
    expect(e.tuneis.single.nome, '123');
  });

  testWidgets('sem túneis não mostra o card', (t) async {
    await _show(t, const [], Brightness.light);
    expect(find.text('Túneis'), findsNothing);
  });
}
