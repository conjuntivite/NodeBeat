import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/screens/ataques_sede.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/mapa_ataques.dart';

http.Response _res(Object o) => http.Response(jsonEncode(o), 200, headers: {'content-type': 'application/json; charset=utf-8'});

void main() {
  testWidgets('mapa da sede lê o feed do SonicWall, sem Bloquear', (t) async {
    t.view.physicalSize = const Size(1400, 1000);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    usuarioAtual.value = Eu.fromJson({'usuario': 'u', 'admin': true});
    addTearDown(() => usuarioAtual.value = null);
    final caminhos = <String>{};
    final api = ApiClient(
      client: MockClient((req) async {
        caminhos.add(req.url.path);
        if (req.url.path == '/api/tv/sonicwall/ataques') {
          return _res({'cursor': 'c', 'descartados': 0, 'ataques': [
            {'ip': '198.51.100.7', 'pais': 'CN', 'pais_nome': 'China', 'lat': 35.0, 'lon': 105.0, 'mk_nome': 'Sede',
             'via': 'GEO-IP', 'n': 1, 'sucesso': true, 'quando': '2026-12-03T10:00:00+00:00'},
          ]});
        }
        return http.Response('', 404);
      }),
    );
    await t.pumpWidget(MaterialApp(theme: tradeTheme(Brightness.light), home: AtaquesSedeScreen(api: api)));
    await t.pump();
    await t.pump();
    expect(find.byType(MapaAtaques), findsOneWidget);
    expect(find.text('Ataques à sede'), findsWidgets);
    expect(find.byKey(const Key('nav-ataques-sede')), findsOneWidget);
    expect(find.byTooltip('Abrir em tela cheia'), findsOneWidget);
    expect(find.text('Bloquear'), findsNothing);
    expect(caminhos, contains('/api/tv/sonicwall/ataques'));
    expect(caminhos.where((c) => c.startsWith('/api/eventos')), isEmpty); // nada do feed das MKs
  });
}
