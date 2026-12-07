import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/screens/relatorio_diario.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';

http.Response _json(Object o) => http.Response(jsonEncode(o), 200, headers: {'content-type': 'application/json; charset=utf-8'});

const _rotulos = {
  'invasoes': 'Invasões novas', 'logins_fora': 'Logins de fora', 'fora_horario': 'Mudanças fora do horário',
  'backups_falharam': 'Backups que falharam', 'sem_log': 'MKs sem log', 'alertas_fw': 'Alertas do firewall abertos',
};

Map<String, dynamic> _rel(String dia, {bool vazio = false}) => {
      'dia': dia, 'desde': '${dia}T11:00:00+00:00', 'ate': '${dia}T11:00:00+00:00', 'gerado_em': '${dia}T11:00:30+00:00',
      'manual': false, 'rotulos': _rotulos,
      'secoes': {
        for (final k in _rotulos.keys) k: <Map<String, dynamic>>[],
        if (!vazio)
          'logins_fora': [
            {'mk_id': 'm1', 'nome': 'MK Alfa', 'quando': '${dia}T09:00:00+00:00', 'detalhe': 'admin de 203.0.113.5 via ssh'},
          ],
      },
    };

Future<List<http.Request>> _show(WidgetTester t, {bool admin = false, bool semRelatorio = false, Brightness b = Brightness.light}) async {
  t.view.physicalSize = const Size(1300, 2400);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final reqs = <http.Request>[];
  final api = ApiClient(client: MockClient((req) async {
    reqs.add(req);
    final p = req.url.path;
    if (p == '/api/relatorios') {
      return _json(semRelatorio
          ? []
          : [
              {'dia': '2026-12-07', 'manual': false, 'contagens': {'logins_fora': 1}},
              {'dia': '2026-12-06', 'manual': false, 'contagens': {}},
            ]);
    }
    if (p == '/api/relatorios/gerar') return _json(_rel('2026-12-07'));
    if (p == '/api/relatorios/2026-12-06') return _json(_rel('2026-12-06', vazio: true));
    return _json(_rel('2026-12-07'));
  }));
  apiSessao = api;
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': admin, 'tema': null});
  addTearDown(() => usuarioAtual.value = null);
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: RelatorioDiarioScreen(api: api)));
  await t.pumpAndSettle();
  return reqs;
}

void main() {
  testWidgets('abre o dia mais novo com as seções e o item', (t) async {
    final reqs = await _show(t);
    expect(reqs.map((r) => r.url.path), containsAll(['/api/relatorios', '/api/relatorios/2026-12-07']));
    expect(find.text('Logins de fora'), findsOneWidget);
    expect(find.text('MK Alfa'), findsOneWidget);
    expect(find.textContaining('admin de 203.0.113.5 via ssh'), findsOneWidget);
    expect(find.text('Invasões novas'), findsOneWidget);
    expect(find.text('Nada no período'), findsNWidgets(5));
    expect(find.text('Gerar agora'), findsNothing); // só admin
  });

  testWidgets('trocar o dia pede o relatório daquele dia', (t) async {
    final reqs = await _show(t);
    await t.tap(find.text('07/12/2026'));
    await t.pumpAndSettle();
    await t.tap(find.text('06/12/2026').last);
    await t.pumpAndSettle();
    expect(reqs.last.url.path, '/api/relatorios/2026-12-06');
    expect(find.text('Nada no período'), findsNWidgets(6));
  });

  testWidgets('sem relatório ainda: aviso e admin pode gerar agora', (t) async {
    final reqs = await _show(t, admin: true, semRelatorio: true, b: Brightness.dark);
    expect(find.textContaining('O primeiro relatório sai às 08:00'), findsOneWidget);
    await t.tap(find.text('Gerar agora'));
    await t.pumpAndSettle();
    expect(reqs.any((r) => r.method == 'POST' && r.url.path == '/api/relatorios/gerar'), isTrue);
    expect(find.text('MK Alfa'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
}
