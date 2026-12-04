import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/faixas_mk.dart';

import 'abrir_cards.dart';

http.Response _json(Object o, [int code = 200]) =>
    http.Response(jsonEncode(o), code, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _mk(String id, String nome, List<Map<String, dynamic>> redes) =>
    {'id': id, 'nome': nome, 'lido_em': '2026-12-04T10:00:00+00:00', 'erro': null, 'desatualizado': false, 'redes': redes};

final _dados = {
  'mks': [
    _mk('a', 'condo-alfa', [
      {'rede': '192.168.1.0/24', 'origem': 'address', 'interface': 'bridge', 'tunel': true},
      {'rede': '10.30.0.0/24', 'origem': 'address', 'interface': 'ether5', 'tunel': false},
    ]),
    _mk('b', 'condo-beta', [{'rede': '10.31.0.0/24', 'origem': 'address', 'interface': 'bridge', 'tunel': true}]),
  ],
  'sede': ['192.168.0.0/24'],
  'sobreposicoes': [
    {'a': 'condo-alfa', 'rede_a': '10.30.0.0/24', 'b': 'condo-gama', 'rede_b': '10.30.0.0/25'},
    {'a': 'condo-beta', 'rede_a': '10.31.0.0/24', 'b': 'condo-gama', 'rede_b': '10.31.0.0/25'},
  ],
};

Future<List<String>> _show(WidgetTester t, String id, Brightness b) async {
  t.view.physicalSize = const Size(800, 1200);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final pedidos = <String>[];
  final api = ApiClient(client: MockClient((req) async {
    pedidos.add('${req.url.path}?${req.url.query}');
    return switch (req.url.path) {
      '/api/faixas' => _json(_dados),
      '/api/faixas/conferir' => _json({'faixa': '10.99.0.0/24', 'resultado': 'livre', 'colisoes': [], 'avisos': [], 'faltam': []}),
      _ => http.Response('', 404),
    };
  }));
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: Scaffold(body: SingleChildScrollView(child: FaixasMkCard(api: api, id: id)))));
  await t.pumpAndSettle();
  await abrirCards(t);
  return pedidos;
}

void main() {
  for (final b in [Brightness.light, Brightness.dark]) {
    testWidgets('$b: só as redes desta MK, com interface e selo do túnel', (t) async {
      await _show(t, 'a', b);
      expect(find.text('192.168.1.0/24'), findsOneWidget);
      expect(find.text('10.30.0.0/24'), findsOneWidget);
      expect(find.text('10.31.0.0/24'), findsNothing); // é da outra MK
      expect(find.text('ether5'), findsOneWidget);
      expect(find.text('túnel'), findsOneWidget);
      expect(t.takeException(), isNull);
    });

    testWidgets('$b: aviso só das sobreposições desta MK', (t) async {
      await _show(t, 'a', b);
      expect(find.textContaining('10.30.0.0/24 sobrepõe condo-gama (10.30.0.0/25)'), findsOneWidget);
      expect(find.textContaining('10.31.0.0/24 sobrepõe'), findsNothing);
    });
  }

  testWidgets('conferir faixa consulta todas as MKs e a sede', (t) async {
    final pedidos = await _show(t, 'a', Brightness.light);
    await t.enterText(find.byType(TextField), '10.99.0.0/24');
    await t.tap(find.text('Conferir'));
    await t.pumpAndSettle();
    expect(pedidos.any((p) => p.startsWith('/api/faixas/conferir?cidr=10.99.0.0')), isTrue);
    expect(find.text('Livre'), findsOneWidget);
  });
}
