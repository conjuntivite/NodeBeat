import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/screens/atacantes_frota.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';

http.Response _json(Object o) => http.Response(jsonEncode(o), 200, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _linha(String ip,
        {List<String> mks = const ['MK Norte'], bool entrou = false, bool forca = false, int sede = 0, int tentativas = 7}) =>
    {
      'ip': ip, 'pais': null, 'pais_nome': 'China', 'provedor': 'CHINANET',
      'mks': [for (final m in mks) {'mk_id': 'id-$m', 'nome': m}],
      'tentativas': tentativas, 'entrou': entrou, 'usuarios': entrou ? ['admin'] : [], 'forca_bruta': forca,
      'vias': ['ssh', 'winbox'], 'primeiro': '2026-12-07T10:00:00+00:00', 'ultimo': '2026-12-07T11:00:00+00:00',
      'sede': sede,
      'classificacao': ip == '203.0.113.5' ? {'comportamento': 'Botnet', 'acao': 'Bloqueio pelo SonicWall'} : null,
    };

Future<List<http.Request>> _show(WidgetTester t, {Brightness b = Brightness.light, bool truncado = false}) async {
  t.view.physicalSize = const Size(1200, 2400);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final vistos = <http.Request>[];
  final api = ApiClient(client: MockClient((req) async {
    vistos.add(req);
    return _json({
      'linhas': [
        _linha('203.0.113.9', entrou: true, forca: true, sede: 4),
        _linha('203.0.113.5', mks: ['MK A', 'MK B', 'MK C', 'MK D'], tentativas: 40),
        _linha('192.0.2.1', tentativas: 1),
      ],
      'truncado': truncado,
      'total': 3412,
      'horas': 24,
    });
  }));
  apiSessao = api;
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': false, 'tema': null});
  addTearDown(() => usuarioAtual.value = null);
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: AtacantesFrotaScreen(api: api)));
  await t.pumpAndSettle();
  return vistos;
}

void main() {
  testWidgets('mostra selos e segunda linha', (t) async {
    final vistos = await _show(t);
    expect(vistos.single.url.path, '/api/seguranca/atacantes');
    expect(vistos.single.url.queryParameters['horas'], '24');
    expect(find.text('203.0.113.9'), findsOneWidget);
    expect(find.text('Entrou'), findsOneWidget);
    expect(find.text('Força bruta'), findsOneWidget);
    expect(find.text('Também na sede'), findsOneWidget);
    expect(find.textContaining('4 MKs: MK A, MK B, MK C (+1)'), findsOneWidget);
    expect(find.textContaining('40 tentativas'), findsOneWidget);
    expect(find.textContaining('entrou como admin'), findsOneWidget);
  });

  testWidgets('mostra o comportamento e a ação sugerida só de quem foi classificado', (t) async {
    await _show(t);
    expect(find.text('Botnet'), findsOneWidget);
    expect(find.text('Bloqueio pelo SonicWall'), findsOneWidget);
  });

  testWidgets('trocar para 7 dias pede horas=168', (t) async {
    final vistos = await _show(t);
    await t.tap(find.text('7 dias'));
    await t.pumpAndSettle();
    expect(vistos.last.url.queryParameters['horas'], '168');
  });

  testWidgets('só quem entrou e em 2+ MKs filtram', (t) async {
    await _show(t);
    await t.tap(find.text('Só quem entrou'));
    await t.pumpAndSettle();
    expect(find.text('203.0.113.9'), findsOneWidget);
    expect(find.text('203.0.113.5'), findsNothing);
    await t.tap(find.text('Só quem entrou'));
    await t.tap(find.text('Em 2+ MKs'));
    await t.pumpAndSettle();
    expect(find.text('203.0.113.5'), findsOneWidget);
    expect(find.text('203.0.113.9'), findsNothing);
  });

  testWidgets('filtrar IP', (t) async {
    await _show(t);
    await t.enterText(find.byType(TextField), '192.0');
    await t.pumpAndSettle();
    expect(find.text('192.0.2.1'), findsOneWidget);
    expect(find.text('203.0.113.9'), findsNothing);
  });

  testWidgets('aviso de truncado e tema escuro sem erro', (t) async {
    await _show(t, b: Brightness.dark, truncado: true);
    expect(find.textContaining('500 primeiros de 3412 IPs'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
}
