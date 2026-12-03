import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/portas_entrada.dart';

http.Response _res(Object o) => http.Response(jsonEncode(o), 200, headers: {'content-type': 'application/json; charset=utf-8'});

final _portas = {
  'resumo': {'portas': 2, 'conectou': 30, 'sem_resposta': 0, 'bloqueado': 111, 'origens': 65},
  'portas': [
    {
      'proto': 'tcp', 'porta': 9009, 'conectou': 30, 'sem_resposta': 0, 'bloqueado': 50, 'bytes': 800, 'origens': 5,
      'paises': ['CL', 'BR'], 'liberado_para': null,
      'destinos': [{'ip_interno': '192.168.1.104', 'porta_interna': 9009, 'regra': 'RECPÇÃO DE ALARMES', 'proprio_fw': false}],
    },
    {
      'proto': 'tcp', 'porta': 4433, 'conectou': 0, 'sem_resposta': 0, 'bloqueado': 61, 'bytes': 0, 'origens': 60,
      'paises': ['RU'], 'liberado_para': ['198.51.100.9'],
      'destinos': [{'ip_interno': '203.0.113.123', 'porta_interna': 4433, 'regra': 'Default Access Rule', 'proprio_fw': true}],
    },
  ],
};

Future<List<Uri>> _show(WidgetTester t, {double largura = 1400, Brightness tema = Brightness.light}) async {
  t.view.physicalSize = Size(largura, 1000);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final urls = <Uri>[];
  final api = ApiClient(
    client: MockClient((req) async {
      urls.add(req.url);
      if (req.url.path == '/api/firewalls/f1/portas') return _res(_portas);
      if (req.url.path == '/api/firewalls/f1/portas/tcp/9009') {
        return _res([
          {'ip_externo': '179.238.105.35', 'pais': 'CL', 'conectou': 20, 'sem_resposta': 0, 'bloqueado': 0, 'ultimo': '2026-12-03T14:00:00+00:00'},
        ]);
      }
      return http.Response('', 404);
    }),
  );
  await t.pumpWidget(MaterialApp(
    theme: tradeTheme(tema),
    home: Scaffold(body: SingleChildScrollView(child: Padding(padding: const EdgeInsets.all(16), child: PortasEntradaCard(api: api, fwId: 'f1')))),
  ));
  return urls;
}

Future<void> _abrir(WidgetTester t) async {
  await t.tap(find.byKey(const Key('recolher-Portas de entrada')));
  await t.pump();
  await t.pump();
}

void main() {
  testWidgets('começa fechado e abre com indicadores e tabela', (t) async {
    final urls = await _show(t);
    expect(urls, isEmpty);
    await _abrir(t);
    expect(urls.single.queryParameters['horas'], '24');
    expect(find.text('tcp/9009'), findsOneWidget);
    expect(find.text('192.168.1.104:9009'), findsOneWidget);
    expect(find.text('RECPÇÃO DE ALARMES'), findsOneWidget);
    expect(find.text('111'), findsOneWidget); // indicador Bloqueado
    expect(find.text('2 portas'), findsOneWidget); // resumo no cabeçalho
  });

  testWidgets('próprio firewall e liberado para', (t) async {
    await _show(t);
    await _abrir(t);
    expect(find.text('o próprio SonicWall'), findsOneWidget);
    expect(find.text('198.51.100.9'), findsOneWidget);
    expect(find.byTooltip('sem leitura da API'), findsOneWidget);
  });

  testWidgets('7 dias refaz a busca com horas=168', (t) async {
    final urls = await _show(t);
    await _abrir(t);
    await t.tap(find.text('7 dias'));
    await t.pump();
    await t.pump();
    expect(urls.last.queryParameters['horas'], '168');
  });

  testWidgets('tocar na porta abre as origens', (t) async {
    final urls = await _show(t);
    await _abrir(t);
    await t.tap(find.text('tcp/9009'));
    await t.pump();
    await t.pump();
    expect(urls.last.path, '/api/firewalls/f1/portas/tcp/9009');
    expect(find.text('179.238.105.35'), findsOneWidget);
  });

  testWidgets('tema escuro e 360 px sem exceção', (t) async {
    await _show(t, largura: 360, tema: Brightness.dark);
    await _abrir(t);
    expect(t.takeException(), isNull);
    expect(find.text('tcp/9009'), findsOneWidget);
  });
}
