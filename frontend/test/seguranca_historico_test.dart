import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/seguranca_historico.dart';

http.Response _json(Object o) =>
    http.Response(jsonEncode(o), 200, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _dia(String d, int inv, int exp) =>
    {'dia': d, 'invadida': inv, 'exposta': exp, 'ok': 1, 'sem_leitura': 0};

Map<String, dynamic> _mudanca(int i) => {
      'mk_id': 'm1',
      'em': '2026-12-0${1 + i % 6}T12:00:00+00:00',
      'estado': i.isEven ? 'invadida' : 'ok',
      'chaves': <String>[],
      'entraram': i.isEven ? ['usuario:svc'] : <String>[],
      'sairam': i.isEven ? <String>[] : ['usuario:svc'],
    };

Future<List<http.Request>> _show(WidgetTester t, Widget Function(ApiClient) card, {Brightness b = Brightness.light}) async {
  t.view.physicalSize = const Size(1000, 1800);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final vistos = <http.Request>[];
  final api = ApiClient(
    client: MockClient((req) async {
      vistos.add(req);
      if (req.url.path == '/api/seguranca/evolucao') {
        return _json({'dias': [_dia('2026-12-05', 3, 10), _dia('2026-12-06', 1, 8)]});
      }
      return _json([for (var i = 0; i < 18; i++) _mudanca(i)]);
    }),
  );
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: Scaffold(body: ListView(children: [card(api)]))));
  await t.pumpAndSettle();
  return vistos;
}

void main() {
  testWidgets('evolução desenha as séries e alterna para tabela', (t) async {
    final vistos = await _show(t, (api) => EvolucaoSegurancaCard(api: api));
    expect(vistos.single.url.queryParameters['dias'], '30');
    expect(find.text('Invadidas'), findsOneWidget);
    expect(find.text('Expostas'), findsOneWidget);
    await t.tap(find.text('Ver como tabela'));
    await t.pumpAndSettle();
    expect(find.text('06/12'), findsOneWidget);
    expect(find.text('Ver como gráfico'), findsOneWidget);
  });

  testWidgets('linha do tempo pagina e mostra o que entrou e saiu', (t) async {
    final vistos = await _show(t, (api) => LinhaDoTempoCard(api: api, id: 'm1'));
    expect(vistos.single.url.path, '/api/mks/m1/seguranca/linha-do-tempo');
    expect(find.text('1–15 de 18'), findsOneWidget);
    expect(find.textContaining('entrou: usuario:svc'), findsWidgets);
    expect(find.textContaining('saiu: usuario:svc'), findsWidgets);
  });

  testWidgets('tema escuro sem erro', (t) async {
    await _show(t, (api) => EvolucaoSegurancaCard(api: api), b: Brightness.dark);
    expect(t.takeException(), isNull);
  });
}
