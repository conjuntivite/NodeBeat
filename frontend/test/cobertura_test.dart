import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/screens/cobertura.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';

Map<String, dynamic> _it(String nivel, String texto) => {'nivel': nivel, 'texto': texto};

Map<String, dynamic> _mk(String id, String nome, String pior, {Map<String, dynamic>? itens}) => {
      'mk_id': id, 'nome': nome, 'pior': pior,
      'itens': {
        'conexao': _it('ok', 'No ar'), 'syslog': _it('ok', 'há 2 min'), 'seguranca': _it('ok', 'há 1 h'),
        'rw': _it('ok', 'Completo'), 'backup': _it('ok', 'há 5 h'), ...?itens,
      },
    };

Future<void> _show(WidgetTester t, {double largura = 1300, Brightness b = Brightness.light}) async {
  t.view.physicalSize = Size(largura, 1600);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final api = ApiClient(client: MockClient((req) async => http.Response(
      jsonEncode({
        'mks': [
          _mk('b', 'MK Beta', 'falha', itens: {'syslog': _it('falha', 'Sem log há 2 dias')}),
          _mk('c', 'MK Caju', 'atencao', itens: {'rw': _it('atencao', 'Faltam ftp')}),
          _mk('a', 'MK Alfa', 'ok'),
        ],
        'resumo': {'conexao': 0, 'syslog': 1, 'seguranca': 0, 'rw': 0, 'backup': 0},
      }),
      200,
      headers: {'content-type': 'application/json; charset=utf-8'})));
  apiSessao = api;
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': false, 'tema': null});
  addTearDown(() => usuarioAtual.value = null);
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: CoberturaScreen(api: api)));
  await t.pumpAndSettle();
}

void main() {
  testWidgets('tela larga: cabeçalho, linhas e resumo de falhas', (t) async {
    await _show(t);
    expect(find.text('Syslog'), findsWidgets);
    expect(find.text('Usuário rw'), findsWidgets);
    expect(find.text('Sem log há 2 dias'), findsOneWidget);
    expect(find.text('Faltam ftp'), findsOneWidget);
    expect(find.text('1 MK'), findsOneWidget); // indicador do syslog
    double y(String s) => t.getTopLeft(find.text(s)).dy;
    expect(y('MK Beta'), lessThan(y('MK Alfa')));
  });

  testWidgets('só com problema esconde as MKs ok', (t) async {
    await _show(t);
    await t.tap(find.text('Só com problema'));
    await t.pumpAndSettle();
    expect(find.text('MK Alfa'), findsNothing);
    expect(find.text('MK Caju'), findsOneWidget);
  });

  testWidgets('tela estreita e tema escuro: selos com o nome do item, sem overflow', (t) async {
    await _show(t, largura: 420, b: Brightness.dark);
    expect(find.text('Syslog: Sem log há 2 dias'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
}
