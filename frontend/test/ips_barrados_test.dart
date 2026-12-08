import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/ips_barrados.dart';

http.Response _res(Object o) => http.Response(jsonEncode(o), 200, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _ip(String ip, {Map<String, String>? c, List<String> portas = const [], int n = 3}) => {
      'ip': ip, 'pais': 'RU', 'pais_nome': 'Rússia', 'tipos': ['botnet'], 'n': n,
      'primeiro': '2026-12-08T10:00:00+00:00', 'ultimo': '2026-12-08T11:00:00+00:00', 'portas': portas, 'classificacao': c,
    };

Future<List<Uri>> _show(WidgetTester t, {int qtd = 2, Brightness tema = Brightness.light, double largura = 1200}) async {
  t.view.physicalSize = Size(largura, 2400);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final urls = <Uri>[];
  final api = ApiClient(client: MockClient((req) async {
    urls.add(req.url);
    return _res({
      'horas': 24,
      'ips': [
        _ip('77.91.71.30', c: {'comportamento': 'Botnet', 'acao': 'Bloqueio pelo SonicWall'}, portas: ['tcp/4433'], n: 9),
        _ip('45.0.0.2', c: {'comportamento': 'Mesma porta', 'acao': 'Verificar possível equipamento de cliente'}),
        for (var i = 0; i < qtd - 2; i++) _ip('10.0.0.$i'),
      ],
    });
  }));
  await t.pumpWidget(MaterialApp(
    theme: tradeTheme(tema),
    home: Scaffold(body: SingleChildScrollView(child: Padding(padding: const EdgeInsets.all(16), child: IpsBarradosCard(api: api, fwId: 'f1')))),
  ));
  await t.tap(find.byKey(const Key('recolher-IPs barrados')));
  await t.pumpAndSettle();
  return urls;
}

void main() {
  testWidgets('lista IP, portas, comportamento e ação sugerida', (t) async {
    final urls = await _show(t);
    expect(urls.single.path, '/api/firewalls/f1/barrados');
    expect(urls.single.queryParameters['horas'], '24');
    expect(find.text('77.91.71.30'), findsOneWidget);
    expect(find.text('Botnet'), findsOneWidget);
    expect(find.text('Bloqueio pelo SonicWall'), findsOneWidget);
    expect(find.textContaining('tcp/4433'), findsOneWidget);
    expect(find.text('45.0.0.2'), findsOneWidget);
  });

  testWidgets('7 dias pede horas=168', (t) async {
    final urls = await _show(t);
    await t.tap(find.text('7 dias'));
    await t.pumpAndSettle();
    expect(urls.last.queryParameters['horas'], '168');
  });

  testWidgets('pagina com muitos IPs e tema escuro sem erro', (t) async {
    await _show(t, qtd: 30, tema: Brightness.dark);
    expect(find.text('10.0.0.27'), findsNothing);
    expect(t.takeException(), isNull);
  });

  testWidgets('360 px sem estourar a linha', (t) async {
    await _show(t, largura: 360);
    expect(t.takeException(), isNull);
    expect(find.text('Verificar possível equipamento de cliente'), findsOneWidget);
  });
}
