import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/screens/auditoria.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';

http.Response _json(Object o, [int code = 200]) =>
    http.Response(jsonEncode(o), code, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _linha(String acao, {bool ok = true, String usuario = 'ana', List<Map<String, dynamic>> det = const []}) => {
      'em': '2026-12-06T13:05:00+00:00',
      'usuario': usuario,
      'ip': '192.168.1.50',
      'acao': acao,
      'rota': '/api/x',
      'metodo': 'POST',
      'status': ok ? 204 : 502,
      'ok': ok,
      'detalhes': det,
      'mk_id': null,
      'mk_nome': null,
      'parametros': {},
    };

Future<List<http.Request>> _show(WidgetTester t, {List<Map<String, dynamic>>? linhas, bool truncado = false, Brightness b = Brightness.light}) async {
  t.view.physicalSize = const Size(1200, 2400);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final vistos = <http.Request>[];
  final api = ApiClient(
    client: MockClient((req) async {
      vistos.add(req);
      return _json({
        'linhas': linhas ??
            [
              _linha('Limpar invasão', ok: false, det: [
                {'mk_id': 'm1', 'mk_nome': 'MK Norte', 'texto': 'Falhou: sem resposta'},
              ]),
              _linha('Login', usuario: 'bia'),
            ],
        'truncado': truncado,
      });
    }),
  );
  apiSessao = api;
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': true, 'tema': null});
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: AuditoriaScreen(api: api)));
  await t.pumpAndSettle();
  return vistos;
}

void main() {
  testWidgets('mostra linhas com selo Falhou e detalhe da MK', (t) async {
    final vistos = await _show(t);
    expect(vistos.single.url.queryParameters['horas'], '168');
    expect(find.text('Limpar invasão'), findsOneWidget);
    expect(find.text('Falhou'), findsOneWidget);
    expect(find.textContaining('MK Norte · Falhou: sem resposta'), findsOneWidget);
    expect(find.textContaining('192.168.1.50'), findsNWidgets(2));
  });

  testWidgets('trocar período pede horas=720', (t) async {
    final vistos = await _show(t);
    await t.tap(find.text('30 dias'));
    await t.pumpAndSettle();
    expect(vistos.last.url.queryParameters['horas'], '720');
  });

  testWidgets('só falhas pede falhas=true', (t) async {
    final vistos = await _show(t);
    await t.tap(find.text('Só falhas'));
    await t.pumpAndSettle();
    expect(vistos.last.url.queryParameters['falhas'], 'true');
  });

  testWidgets('filtrar por usuário pede usuario=', (t) async {
    final vistos = await _show(t);
    await t.tap(find.text('Todos os usuários'));
    await t.pumpAndSettle();
    await t.tap(find.text('bia').last);
    await t.pumpAndSettle();
    expect(vistos.last.url.queryParameters['usuario'], 'bia');
  });

  testWidgets('lista grande pagina em 20 e avisa truncado', (t) async {
    await _show(t, linhas: [for (var i = 0; i < 25; i++) _linha('Ação $i')], truncado: true);
    expect(find.text('1–20 de 25'), findsOneWidget);
    expect(find.textContaining('2000 mais recentes'), findsOneWidget);
  });

  testWidgets('linha sem detalhe mostra a MK da rota e entra no filtro', (t) async {
    final vistos = await _show(t, linhas: [_linha('Reiniciar MK')..addAll({'mk_id': 'm9', 'mk_nome': 'MK Sul'})]);
    expect(find.text('MK Sul · 192.168.1.50'), findsOneWidget);
    await t.tap(find.text('Todas as MKs'));
    await t.pumpAndSettle();
    await t.tap(find.text('MK Sul').last);
    await t.pumpAndSettle();
    expect(vistos.last.url.queryParameters['mk'], 'm9');
  });

  testWidgets('sem linhas mostra vazio', (t) async {
    await _show(t, linhas: []);
    expect(find.text('Nada registrado no período'), findsOneWidget);
  });

  testWidgets('tema escuro renderiza sem erro', (t) async {
    await _show(t, b: Brightness.dark);
    expect(t.takeException(), isNull);
    expect(find.text('Auditoria'), findsWidgets);
  });
}
