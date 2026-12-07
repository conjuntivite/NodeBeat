import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/backups_mk.dart';
import 'package:nodebeat/widgets/cartao_mk.dart';

http.Response _json(Object o, [int status = 200]) =>
    http.Response(jsonEncode(o), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _dados({String? situacao = 'ok', String? motivo, int n = 3, bool emAndamento = false, String? ref}) => {
      'em_andamento': emAndamento,
      'situacao': situacao, 'motivo': motivo, 'ultimo_ok': '2026-12-05T06:02:00+00:00',
      'proximo': '2026-12-06T06:00:00+00:00', 'admin_pode_adicionar_test': situacao == 'sem_permissao',
      'backups': [
        for (final d in ['05', '04', '03'].take(n))
          {'dia': '2026-12-$d', 'em': '2026-12-${d}T06:02:00+00:00', 'tamanhos': {'backup': 319488, 'rsc': 49152},
            'referencia': ref == d},
      ],
    };

final _pedidos = <String>[];
final _urls = <Uri>[];

Future<void> _show(WidgetTester t, Map<String, dynamic> dados,
    {bool admin = true, Brightness b = Brightness.light, Map<String, dynamic>? mudancas}) async {
  t.view.physicalSize = const Size(900, 1400);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  _pedidos.clear();
  _urls.clear();
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': admin});
  addTearDown(() => usuarioAtual.value = null);
  final api = ApiClient(client: MockClient((req) async {
    _pedidos.add('${req.method} ${req.url.path}');
    _urls.add(req.url);
    if (req.url.path == '/api/mks/m1/backups' && req.method == 'GET') return _json(dados);
    if (req.url.path.endsWith('/mudancas')) return _json(mudancas ?? {'anterior': '2026-12-04', 'linhas': []});
    if (req.url.path == '/api/mks/m1/backups' && req.method == 'POST') return _json({'situacao': 'em_andamento'}, 202);
    if (req.url.path == '/api/mks/m1/backups/permissao') return http.Response('', 204);
    if (req.url.path.endsWith('/referencia')) return http.Response('', 204);
    return http.Response('', 404);
  }));
  await t.pumpWidget(MaterialApp(
      theme: tradeTheme(b), home: Scaffold(body: SingleChildScrollView(child: BackupsMkCard(api: api, id: 'm1')))));
  await t.pumpAndSettle();
}

void main() {
  for (final b in Brightness.values) {
    testWidgets('$b: admin vê os 3 dias, tamanhos e as ações', (t) async {
      await _show(t, _dados(), b: b);
      expect(find.text('05/12'), findsOneWidget);
      expect(find.textContaining('312 KB · 48 KB'), findsNWidgets(3));
      expect(find.text('Baixar'), findsNWidgets(3));
      expect(find.text('Mudanças'), findsNWidgets(2)); // o dia mais antigo não tem anterior
      expect(find.text('Fazer backup agora'), findsOneWidget);
      expect(find.textContaining('Próximo: 06/12 03:00'), findsOneWidget);
    });

    testWidgets('$b: falha aparece em destaque', (t) async {
      await _show(t, _dados(situacao: 'falhou', motivo: 'API sem resposta (timeout)'), b: b);
      expect(find.text('Último backup falhou: API sem resposta (timeout)'), findsOneWidget);
    });
  }

  testWidgets('backup manual aparece marcado na linha do dia', (t) async {
    final d = _dados();
    (d['backups'] as List).first['manual'] = true;
    await _show(t, d);
    expect(find.text('03:02 · manual'), findsOneWidget);
    expect(find.textContaining('manual'), findsOneWidget); // só o do dia 05
  });

  testWidgets('não-admin vê a lista sem as ações', (t) async {
    await _show(t, _dados(), admin: false);
    expect(find.textContaining('312 KB'), findsNWidgets(3));
    expect(find.text('Baixar'), findsNothing);
    expect(find.text('Mudanças'), findsNothing);
    expect(find.text('Fazer backup agora'), findsNothing);
  });

  testWidgets('sem permissão mostra o motivo e o botão para o admin', (t) async {
    await _show(t, _dados(situacao: 'sem_permissao', motivo: 'precisa da permissão test', n: 0));
    expect(find.text('precisa da permissão test'), findsOneWidget);
    await t.tap(find.text('Adicionar permissão'));
    await t.pumpAndSettle();
    expect(_pedidos, contains('POST /api/mks/m1/backups/permissao'));
  });

  testWidgets('sem túnel e device-mode em texto secundário, sem botão', (t) async {
    await _show(t, _dados(situacao: 'sem_tunel', motivo: 'Sem túnel: backup quando houver caminho', n: 0));
    expect(find.text('Sem túnel: backup quando houver caminho'), findsOneWidget);
    expect(find.text('Adicionar permissão'), findsNothing);
    expect(find.text('Nenhum backup guardado ainda'), findsOneWidget);
  });

  testWidgets('fazer backup agora chama a rota e relê', (t) async {
    await _show(t, _dados());
    await t.tap(find.text('Fazer backup agora'));
    await t.pumpAndSettle();
    expect(_pedidos.where((p) => p == 'POST /api/mks/m1/backups'), hasLength(1));
    expect(_pedidos.where((p) => p == 'GET /api/mks/m1/backups'), hasLength(2));
  });

  testWidgets('fazer backup agora avisa quando termina', (t) async {
    await _show(t, _dados());
    expect(find.textContaining('Backup feito às'), findsNothing);
    await t.tap(find.text('Fazer backup agora'));
    await t.pumpAndSettle();
    expect(find.textContaining('Backup feito às'), findsOneWidget);
  });

  testWidgets('backup em andamento: aviso e sem o botão', (t) async {
    await _show(t, _dados(emAndamento: true));
    expect(find.text('Backup em andamento…'), findsOneWidget);
    expect(find.text('Fazer backup agora'), findsNothing);
  });

  testWidgets('mudanças coloridas', (t) async {
    await _show(t, _dados(), mudancas: {
      'anterior': '2026-12-04',
      'linhas': [{'tipo': '+', 'texto': 'add chain=input action=drop'}, {'tipo': '-', 'texto': 'add chain=forward'}],
    });
    await t.tap(find.text('Mudanças').first);
    await t.pumpAndSettle();
    expect(find.text('Mudanças desde 04/12'), findsOneWidget);
    final mais = t.widget<Text>(find.text('+ add chain=input action=drop'));
    final menos = t.widget<Text>(find.text('− add chain=forward'));
    final tk = tokensOf(t.element(find.text('Mudanças desde 04/12')));
    expect(mais.style?.color, tk.positive);
    expect(menos.style?.color, tk.negative);
  });

  testWidgets('mudanças agrupa por seção e marca suspeitas primeiro', (t) async {
    await _show(t, _dados(), mudancas: {
      'anterior': '2026-12-04',
      'linhas': [
        {'tipo': '+', 'secao': '/ip address', 'texto': 'add address=10.0.1.1/24', 'suspeita': false},
        {'tipo': '+', 'secao': '/user', 'texto': 'add name=svc group=full', 'suspeita': true},
      ],
    });
    await t.tap(find.text('Mudanças').first);
    await t.pumpAndSettle();
    expect(find.text('Atenção'), findsOneWidget);
    double y(String s) => t.getTopLeft(find.text(s)).dy;
    expect(y('/user'), lessThan(y('/ip address')));
    expect(y('+ add name=svc group=full'), lessThan(y('+ add address=10.0.1.1/24')));
  });

  testWidgets('comparar com referência pede contra=referencia', (t) async {
    await _show(t, _dados(ref: '03'));
    expect(find.text('Referência'), findsOneWidget); // selo na linha de 03/12
    await t.tap(find.text('Mudanças').first);
    await t.pumpAndSettle();
    expect(_urls.last.queryParameters['contra'], isNull);
    await t.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Referência')));
    await t.pumpAndSettle();
    expect(_urls.last.queryParameters['contra'], 'referencia');
  });

  testWidgets('marcar referência faz POST e relê', (t) async {
    await _show(t, _dados());
    await t.tap(find.byTooltip('Marcar 04/12 como referência'));
    await t.pumpAndSettle();
    expect(_pedidos, contains('POST /api/mks/m1/backups/2026-12-04/referencia'));
    expect(_pedidos.where((p) => p == 'GET /api/mks/m1/backups').length, 2);
  });

  testWidgets('não-admin não vê marcar referência', (t) async {
    await _show(t, _dados(ref: '03'), admin: false);
    expect(find.byTooltip('Marcar 04/12 como referência'), findsNothing);
    expect(find.text('Referência'), findsOneWidget);
  });

  testWidgets('sem mudanças diz isso', (t) async {
    await _show(t, _dados());
    await t.tap(find.text('Mudanças').first);
    await t.pumpAndSettle();
    expect(find.text('Nenhuma mudança'), findsOneWidget);
  });

  testWidgets('cartão da MK no painel mostra o selo de backup falhou', (t) async {
    Map<String, dynamic> mk(bool falhou) => {
          'id': 'm1', 'nome': 'PLAZA', 'status': 'no_ar', 'desde': null, 'cpu': 1, 'mem': 1, 'uptime': null,
          'ifaces_ok': 0, 'ifaces_total': 0, 'alertas': <String>[], 'versao': null, 'provedor': null, 'backup_falhou': falhou,
        };
    for (final falhou in [true, false]) {
      await t.pumpWidget(MaterialApp(
          theme: tradeTheme(Brightness.light),
          home: Scaffold(body: CartaoMk(mk: MkRow.fromJson(mk(falhou)), aoAbrir: () {}))));
      expect(find.text('Backup falhou'), falhou ? findsOneWidget : findsNothing);
    }
  });
}
