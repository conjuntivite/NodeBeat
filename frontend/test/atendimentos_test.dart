import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/screens/atendimentos.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/common.dart';

String _ha(Duration d) => DateTime.now().toUtc().subtract(d).toIso8601String();

Map<String, dynamic> _card(String id, String titulo, String tipo, String coluna,
        {String origem = 'mk', String prioridade = 'normal', String? atendente, String? numero = '2026/12/07/001',
        String? fechamento, String? finalizadoPor, int? duracao}) =>
    {
      'origem': origem, 'id': id, 'numero': numero, 'titulo': titulo, 'tipo': tipo, 'detalhe': 'det $id',
      'prioridade': prioridade, 'coluna': coluna, 'aberto_em': _ha(const Duration(minutes: 4)),
      'atendente': atendente, 'fechamento': fechamento, 'finalizado_por': finalizadoPor,
      'finalizado_em': coluna == 'finalizado' ? _ha(const Duration(minutes: 1)) : null, 'duracao_s': duracao,
      'notas': [], 'link': origem == 'mk' ? '/mk/m1' : '/firewall',
    };

final _cards = [
  _card('a', 'BASE - XANXERE', 'offline', 'novo', prioridade: 'alta'),
  _card('b', 'SonicWall sede', 'botnet', 'novo', origem: 'firewall', prioridade: 'alta', numero: null),
  _card('c', 'COSMOBRITA', 'cpu_alta', 'atendimento', atendente: 'ana'),
  _card('d', 'PLAZA', 'vpn_caiu', 'finalizado', fechamento: 'auto', duracao: 2220),
];

Future<List<http.Request>> _show(WidgetTester t,
    {Brightness b = Brightness.light, double largura = 1400, List<Map<String, dynamic>>? cards}) async {
  t.view.physicalSize = Size(largura, 1000);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final reqs = <http.Request>[];
  final api = ApiClient(client: MockClient((req) async {
    reqs.add(req);
    if (req.method == 'POST') return http.Response('', 204);
    return http.Response(jsonEncode(cards ?? _cards), 200, headers: {'content-type': 'application/json; charset=utf-8'});
  }));
  apiSessao = api;
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': false, 'tema': null});
  addTearDown(() => usuarioAtual.value = null);
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: AtendimentosScreen(api: api)));
  await t.pump();
  await t.pump();
  return reqs;
}

Finder _coluna(String c) => find.byKey(Key('coluna-$c'));
Finder _cardKey(String id) => find.byKey(Key('card-$id'));

Future<void> _fim(WidgetTester t) async {
  await t.pumpWidget(const SizedBox());
}

void main() {
  testWidgets('três colunas com contador e cards nas colunas certas', (t) async {
    await _show(t);
    expect(find.descendant(of: _coluna('novo'), matching: find.text('Novo')), findsOneWidget);
    expect(find.descendant(of: _coluna('novo'), matching: find.text('2')), findsOneWidget);
    expect(find.descendant(of: _coluna('atendimento'), matching: find.text('1')), findsOneWidget);
    expect(find.descendant(of: _coluna('finalizado'), matching: find.text('1')), findsOneWidget);
    expect(find.descendant(of: _coluna('novo'), matching: _cardKey('a')), findsOneWidget);
    expect(find.descendant(of: _coluna('atendimento'), matching: _cardKey('c')), findsOneWidget);
    expect(find.descendant(of: _coluna('finalizado'), matching: _cardKey('d')), findsOneWidget);
    await _fim(t);
  });

  testWidgets('card mostra número, título, etiqueta, atendente e idade; número nulo não quebra', (t) async {
    await _show(t);
    final a = _cardKey('a');
    for (final s in ['2026/12/07/001', 'BASE - XANXERE', 'Offline', 'Sem atendente', 'há 4 min', 'Alta']) {
      expect(find.descendant(of: a, matching: find.text(s)), findsOneWidget, reason: s);
    }
    expect(find.descendant(of: _cardKey('b'), matching: find.text('Botnet')), findsOneWidget);
    expect(find.descendant(of: _cardKey('c'), matching: find.text('ana')), findsOneWidget);
    await _fim(t);
  });

  testWidgets('aparelho que caiu mostra horário da queda e quedas em 24 h', (t) async {
    final ap = _card('e', 'BASE - XANXERE', 'aparelho_caiu', 'novo')..['quedas_24h'] = 3;
    await _show(t, cards: [ap, _card('a', 'PLAZA', 'cpu_alta', 'novo')]);
    final quando = formatDateTime(ap['aberto_em'] as String);
    expect(find.descendant(of: _cardKey('e'), matching: find.text('Aparelho caiu')), findsOneWidget);
    expect(find.descendant(of: _cardKey('e'), matching: find.text('Caiu em $quando · 3 quedas em 24 h')), findsOneWidget);
    expect(find.descendant(of: _cardKey('a'), matching: find.textContaining('quedas em 24 h')), findsNothing);
    await t.tap(_cardKey('e'));
    await t.pump();
    await t.pump(const Duration(milliseconds: 300));
    expect(find.text('Caiu em $quando · 3 quedas em 24 h'), findsNWidgets(2)); // card e detalhe
    await _fim(t);
  });

  testWidgets('finalizado automático mostra a marca e a duração', (t) async {
    await _show(t);
    expect(find.descendant(of: _cardKey('d'), matching: find.text('Fechado automaticamente · 37 min')), findsOneWidget);
    await _fim(t);
  });

  testWidgets('Mover leva para Em atendimento via POST', (t) async {
    final reqs = await _show(t);
    await t.tap(find.descendant(of: _cardKey('a'), matching: find.byTooltip('Mover')));
    await t.pumpAndSettle();
    await t.tap(find.text('Em atendimento').last);
    await t.pumpAndSettle();
    final post = reqs.firstWhere((r) => r.method == 'POST');
    expect(post.url.path, '/api/atendimentos/mk/a/mover');
    expect(jsonDecode(post.body), {'coluna': 'atendimento'});
    await _fim(t);
  });

  testWidgets('Mover para Finalizado pede motivo e nota; sem nota não envia', (t) async {
    final reqs = await _show(t);
    await t.tap(find.descendant(of: _cardKey('b'), matching: find.byTooltip('Mover')));
    await t.pumpAndSettle();
    await t.tap(find.text('Finalizado').last);
    await t.pumpAndSettle();
    expect(find.text('Finalizar atendimento'), findsOneWidget);
    await t.tap(find.text('Finalizar'));
    await t.pumpAndSettle();
    expect(reqs.where((r) => r.method == 'POST'), isEmpty);
    expect(find.text('Escreva a nota'), findsOneWidget);
    await t.enterText(find.byKey(const Key('nota-finalizar')), 'câmera de teste');
    await t.tap(find.text('Finalizar'));
    await t.pumpAndSettle();
    final post = reqs.firstWhere((r) => r.method == 'POST');
    expect(post.url.path, '/api/atendimentos/firewall/b/mover');
    expect(jsonDecode(post.body), {'coluna': 'finalizado', 'motivo': 'resolvido', 'nota': 'câmera de teste'});
    await _fim(t);
  });

  testWidgets('cancelar o diálogo não envia', (t) async {
    final reqs = await _show(t);
    await t.tap(find.descendant(of: _cardKey('a'), matching: find.byTooltip('Mover')));
    await t.pumpAndSettle();
    await t.tap(find.text('Finalizado').last);
    await t.pumpAndSettle();
    await t.tap(find.text('Cancelar'));
    await t.pumpAndSettle();
    expect(reqs.where((r) => r.method == 'POST'), isEmpty);
    await _fim(t);
  });

  testWidgets('arrastar para Em atendimento envia o POST', (t) async {
    final reqs = await _show(t);
    final g = await t.startGesture(t.getCenter(_cardKey('a')));
    await t.pump(const Duration(milliseconds: 100));
    await g.moveTo(t.getCenter(_coluna('atendimento')));
    await t.pump();
    await g.up();
    await t.pumpAndSettle();
    final post = reqs.firstWhere((r) => r.method == 'POST');
    expect(post.url.path, '/api/atendimentos/mk/a/mover');
    expect(jsonDecode(post.body), {'coluna': 'atendimento'});
    await _fim(t);
  });

  testWidgets('filtro de origem e busca por nome', (t) async {
    await _show(t);
    await t.tap(find.text('Firewall').first);
    await t.pump();
    expect(_cardKey('a'), findsNothing);
    expect(_cardKey('b'), findsOneWidget);
    await t.tap(find.text('Todos').first);
    await t.pump();
    await t.enterText(find.byKey(const Key('busca-atendimento')), 'cosmo');
    await t.pump();
    expect(_cardKey('c'), findsOneWidget);
    expect(_cardKey('a'), findsNothing);
    await _fim(t);
  });

  testWidgets('coluna Novo com muitos cards pagina de 10 em 10', (t) async {
    await _show(t, cards: [for (var i = 0; i < 12; i++) _card('n$i', 'MK $i', 'offline', 'novo')]);
    final novo = _coluna('novo');
    expect(find.descendant(of: novo, matching: _cardKey('n9')), findsOneWidget);
    expect(find.descendant(of: novo, matching: _cardKey('n10')), findsNothing);
    expect(find.descendant(of: novo, matching: find.text('1–10 de 12')), findsOneWidget);
    final proxima = find.descendant(of: novo, matching: find.byTooltip('Próxima página'));
    await t.ensureVisible(proxima);
    await t.pump();
    await t.tap(proxima);
    await t.pump();
    expect(find.descendant(of: novo, matching: _cardKey('n11')), findsOneWidget);
    await _fim(t);
  });

  for (final b in Brightness.values) {
    testWidgets('sem overflow no tema ${b.name} e em tela estreita', (t) async {
      await _show(t, b: b);
      expect(t.takeException(), isNull);
      await _fim(t);
      await _show(t, b: b, largura: 700);
      expect(t.takeException(), isNull);
      await _fim(t);
    });
  }
}
