import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';

import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/screens/mk_detail.dart';
import 'package:nodebeat/screens/seguranca.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/common.dart';

const _msgPolicy = "Rode de novo o script 'permitir alterações' nesta MK";
const _chaveSsh = 'chave_ssh:admin|i49-builtin-test|2048';

http.Response _res(Object? o, [int code = 200]) => o == null
    ? http.Response('', code)
    : http.Response(jsonEncode(o), code, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _achado(String chave, String titulo,
        {String gravidade = 'invasao', bool corrigivel = true, String? nota, List<String>? comandos}) =>
    {
      'chave': chave, 'tipo': chave.split(':').first, 'gravidade': gravidade, 'titulo': titulo, 'detalhe': '',
      'alvo': chave.contains(':') ? chave.split(':').skip(1).join(':') : '', 'corrigivel': corrigivel, 'nota': nota,
      'comandos': comandos ?? ['/cmd $chave'],
    };

final _lista = [
  {'mk_id': 'm1', 'nome': 'MK Beta', 'estado': 'invadida', 'resumo': ['Usuário desconhecido: usr_x (full)'],
    'pendencias': ['Trocar a senha do admin'], 'verificado_em': DateTime.now().subtract(const Duration(minutes: 5)).toIso8601String(), 'erro': null},
  {'mk_id': 'm2', 'nome': 'MK Gama', 'estado': 'exposta', 'resumo': ['SSH aberto para a internet'], 'pendencias': [],
    'verificado_em': null, 'erro': null},
  {'mk_id': 'm3', 'nome': 'MK Alfa', 'estado': 'ok', 'resumo': [], 'pendencias': [], 'verificado_em': null, 'erro': null},
];

Map<String, dynamic> _seg({
  String estado = 'invadida',
  List<Map<String, dynamic>>? achados,
  List<String> corrigidas = const [],
  bool rwPolicy = true,
  String? erro,
}) =>
    {
      'estado': estado,
      'achados': achados ??
          [
            _achado('agendamento:sched_log', 'Agendamento suspeito: sched_log'),
            _achado('usuario:usr_x', 'Usuário desconhecido: usr_x (full)'),
            _achado(_chaveSsh, 'Chave SSH desconhecida: admin|i49-builtin-test|2048'),
            _achado('ssh', 'SSH aberto para a internet', gravidade: 'exposicao'),
            _achado('drop_final', 'Sem drop final no input vindo da WAN', gravidade: 'exposicao'),
            _achado('www', 'Web (www) aberto para a internet', gravidade: 'exposicao'),
          ],
      'pendencias': ['Trocar a senha do admin'],
      'verificado_em': '2026-12-02T10:00:00+00:00',
      'erro': erro,
      'rw_policy': rwPolicy,
      'bloqueados': ['198.51.100.9'],
      'corrigidas': [for (final c in corrigidas) {'chave': c}],
      'atacantes': [
        {'ip': '198.51.100.7', 'pais': 'CN', 'pais_nome': 'China', 'lat': 1.0, 'lon': 2.0, 'mk_id': 'm1', 'mk_nome': 'MK Beta',
          'via': 'ssh', 'n': 3, 'sucesso': true, 'quando': '2026-12-02T09:00:00+00:00', 'usuario': 'admin'},
        {'ip': '198.51.100.8', 'pais': null, 'pais_nome': null, 'lat': null, 'lon': null, 'mk_id': 'm1', 'mk_nome': 'MK Beta',
          'via': 'winbox', 'n': 9, 'sucesso': false, 'quando': '2026-12-02T09:30:00+00:00'},
      ],
    };

/// Servidor falso: [responder] decide as escritas; GETs vêm de [seg] (mutável pelo teste).
class _Srv {
  _Srv(this.seg);
  Map<String, dynamic> seg;
  final reqs = <http.Request>[];
  http.Response? Function(http.Request)? responder;

  List<http.Request> get escritas => [for (final r in reqs) if (r.method != 'GET') r];

  late final api = ApiClient(client: MockClient((req) async {
    reqs.add(req);
    if (req.method != 'GET') return responder?.call(req) ?? _res(null, 204);
    return switch (req.url.path) {
      '/api/seguranca' => _res(_lista),
      '/api/mks/m1/seguranca' => _res(seg),
      '/api/mks/m1' => _res({'id': 'm1', 'nome': 'MK Beta', 'ip_tunel': '10.8.0.2', 'ip_publico': '198.51.100.20',
          'usuario': 'monitor', 'interfaces_vigiadas': []}),
      '/api/mks/m1/historico' => _res([]),
      '/api/seguranca/evolucao' => _res({'dias': []}),
      '/api/mks/m1/seguranca/linha-do-tempo' => _res([]),
      _ => _res(null, 404),
    };
  }));
}

Future<void> _abrir(WidgetTester t, Widget tela, {bool admin = true, Brightness tema = Brightness.light}) async {
  t.view.physicalSize = const Size(1400, 3000);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  usuarioAtual.value = Eu.fromJson({'usuario': 'ana', 'admin': admin});
  await t.pumpWidget(MaterialApp(
    theme: tradeTheme(tema),
    home: tela,
    onGenerateRoute: (s) => MaterialPageRoute(settings: s, builder: (_) => Text('ROTA ${s.name}')),
  ));
  await t.pump();
  await t.pump();
}

Future<void> _detalhe(WidgetTester t, _Srv s, {bool admin = true, Brightness tema = Brightness.light}) =>
    _abrir(t, SegurancaMkScreen(api: s.api, id: 'm1'), admin: admin, tema: tema);

Finder _noDialogo(String texto) => find.descendant(of: find.byType(AlertDialog), matching: find.text(texto));

/// Botão do cartão do achado cujo título é [titulo].
Finder _botao(String titulo, String rotulo) => find.descendant(
    of: find.ancestor(
        of: find.text(titulo),
        matching: find.byWidgetPredicate((w) => w.key is ValueKey<String> && (w.key as ValueKey<String>).value.startsWith('achado:'))),
    matching: find.text(rotulo));

Future<void> _toque(WidgetTester t, Finder f) async {
  await t.ensureVisible(f);
  await t.tap(f);
  await t.pump();
  await t.pump();
}

void main() {
  setUp(() => usuarioAtual.value = null);

  testWidgets('lista ordena invadida, exposta, ok', (t) async {
    final s = _Srv(_seg());
    await _abrir(t, SegurancaScreen(api: s.api));
    // grade: ordem de leitura (linha, depois coluna)
    final pos = [for (final n in ['MK Beta', 'MK Gama', 'MK Alfa']) t.getTopLeft(find.text(n))];
    bool antes(Offset a, Offset b) => a.dy < b.dy || (a.dy == b.dy && a.dx < b.dx);
    expect(antes(pos[0], pos[1]) && antes(pos[1], pos[2]), true);
    for (final p in ['Invadida', 'Exposta', 'OK']) {
      expect(find.text(p), findsOneWidget);
    }
    expect(find.text('Usuário desconhecido: usr_x (full)'), findsOneWidget);
    expect(find.text('Trocar a senha do admin'), findsOneWidget);
    expect(find.textContaining('verificado há 5 min'), findsOneWidget);
    expect(find.text('Verificar agora'), findsOneWidget);
    expect(find.text('Ver detalhes'), findsNWidgets(3));
    expect(find.text('Limpar invasão (prévia)'), findsOneWidget); // só a invadida
    await _toque(t, find.text('Ver detalhes').first);
    await t.pumpAndSettle();
    expect(find.text('ROTA /seguranca/m1'), findsOneWidget);
  });

  testWidgets('indicadores e filtro mostra só expostas', (t) async {
    final s = _Srv(_seg());
    await _abrir(t, SegurancaScreen(api: s.api));
    expect(find.text('2/3'), findsOneWidget); // expostas ou invadidas
    expect(find.text('Pendências'), findsOneWidget);
    await _toque(t, find.text('Expostas · 1'));
    expect(find.text('MK Gama'), findsOneWidget);
    expect(find.text('MK Beta'), findsNothing);
    expect(find.text('MK Alfa'), findsNothing);
    await _toque(t, find.text('Todas · 3'));
    expect(find.text('MK Alfa'), findsOneWidget);
  });

  testWidgets('cartões ocupam a coluna inteira e têm a mesma altura na linha', (t) async {
    final s = _Srv(_seg());
    await _abrir(t, SegurancaScreen(api: s.api));
    Size card(String n) => t.getSize(find.ancestor(of: find.text(n), matching: find.byType(TradeCard)).first);
    expect(card('MK Alfa'), card('MK Beta'));
  });

  testWidgets('Ver detalhes alinhado no rodapé dos cartões da mesma linha', (t) async {
    final s = _Srv(_seg());
    await _abrir(t, SegurancaScreen(api: s.api));
    final ys = [
      for (var i = 0; i < 3; i++)
        t.getBottomLeft(find.ancestor(of: find.text('Ver detalhes').at(i), matching: find.byType(Wrap)).first).dy,
    ];
    expect(ys.toSet().length, 1, reason: 'botões em alturas diferentes: $ys');
    // no rodapé: abaixo do texto mais baixo do cartão mais alto (MK Beta tem pendência)
    expect(ys.first, greaterThan(t.getBottomLeft(find.text('Trocar a senha do admin')).dy));
  });

  testWidgets('filtro vazio avisa', (t) async {
    final s = _Srv(_seg());
    final antiga = List.of(_lista);
    _lista.removeAt(0); // sem invadida
    addTearDown(() => _lista..clear()..addAll(antiga));
    await _abrir(t, SegurancaScreen(api: s.api));
    await _toque(t, find.text('Invadidas · 0'));
    expect(find.text('Nenhuma MK neste filtro.'), findsOneWidget);
  });

  testWidgets('não admin não vê botões de ação', (t) async {
    final s = _Srv(_seg(corrigidas: ['dns_aberto']));
    await _abrir(t, SegurancaScreen(api: s.api), admin: false);
    expect(find.text('Ver detalhes'), findsNWidgets(3));
    expect(find.text('Verificar agora'), findsNothing);
    expect(find.text('Limpar invasão (prévia)'), findsNothing);
    expect(find.text('Exportar IPs bloqueados nas MKs'), findsOneWidget); // exportar é leitura: todos veem
    await t.pumpWidget(const SizedBox());
    await _detalhe(t, s, admin: false);
    expect(find.text('Sem drop final no input vindo da WAN'), findsOneWidget);
    expect(find.text('Ver comandos'), findsWidgets);
    for (final b in ['Corrigir', 'Desfazer', 'É nosso', 'Desbloquear', 'Bloquear selecionados', 'Limpar invasão (prévia)']) {
      expect(find.text(b), findsNothing, reason: b);
    }
    expect(find.byType(Checkbox), findsNothing);
  });

  testWidgets('limpar mostra prévia, envia só os marcados e mostra o que voltou', (t) async {
    final s = _Srv(_seg())
      ..responder = (r) => _res({'feitos': ['agendamento:sched_log', 'usuario:usr_x'], 'voltaram': ['usuario:usr_x'],
            'falhas': [], 'bloqueados': [], 'recusados': [], 'pedem_confirmacao': []});
    await _detalhe(t, s);
    await _toque(t, find.text('Limpar invasão (prévia)'));
    expect(s.escritas, isEmpty); // um toque só abre a prévia
    final dialogo = find.byType(AlertDialog);
    // ORDEM_LIMPEZA: agendamento, script, ssh, usuario, chave_ssh...; o drop_final (exposição) fica de fora
    final y = [
      for (final x in ['Agendamento suspeito: sched_log', 'SSH aberto para a internet', 'Usuário desconhecido: usr_x (full)'])
        t.getTopLeft(find.descendant(of: dialogo, matching: find.text(x))).dy
    ];
    expect(y[0] < y[1] && y[1] < y[2], true);
    expect(find.descendant(of: dialogo, matching: find.text('Sem drop final no input vindo da WAN')), findsNothing);
    expect(find.descendant(of: dialogo, matching: find.text('/cmd usuario:usr_x')), findsOneWidget);
    expect(find.descendant(of: dialogo, matching: find.text(msgBloqueioLimpeza)), findsOneWidget); // o bloqueio que vai junto
    await _toque(t, find.descendant(of: dialogo, matching: find.text('SSH aberto para a internet')));
    await _toque(t, find.descendant(of: dialogo, matching: find.text('Chave SSH desconhecida: admin|i49-builtin-test|2048')));
    await _toque(t, _noDialogo('Limpar'));
    expect(s.escritas, hasLength(1));
    expect(s.escritas.single.url.path, '/api/mks/m1/limpar');
    expect(jsonDecode(s.escritas.single.body), {'chaves': ['agendamento:sched_log', 'usuario:usr_x']});
    expect(find.textContaining('a invasão voltou'), findsOneWidget);
    expect(find.textContaining('Não foi possível reler'), findsNothing);
  });

  testWidgets('limpar sem releitura (voltaram null) nunca diz limpo', (t) async {
    final s = _Srv(_seg())
      ..responder = (r) => _res({'feitos': ['usuario:usr_x'], 'voltaram': null,
            'falhas': [{'chave': 'releitura', 'detalhe': 'caiu'}], 'bloqueados': [], 'recusados': [], 'pedem_confirmacao': []});
    await _detalhe(t, s);
    await _toque(t, find.text('Limpar invasão (prévia)'));
    await _toque(t, _noDialogo('Limpar'));
    expect(find.textContaining('Não foi possível reler a MK'), findsOneWidget);
    expect(find.textContaining(RegExp('limp[oa]\\b', caseSensitive: false)), findsNothing);
    expect(find.textContaining('voltou'), findsNothing);
  });

  testWidgets('limpar oferece bloquear quem entrou pelo Winbox, com confirmação', (t) async {
    final s = _Srv(_seg())
      ..responder = (r) => r.url.path.endsWith('/limpar')
          ? _res({'feitos': ['usuario:usr_x'], 'voltaram': [], 'falhas': [], 'bloqueados': ['198.51.100.7'],
              'recusados': [], 'pedem_confirmacao': ['198.51.100.8']})
          : _res({'detalhe': 'Esse IP já entrou pelo Winbox com sucesso. É você?'}, 409);
    await _detalhe(t, s);
    await _toque(t, find.text('Limpar invasão (prévia)'));
    await _toque(t, _noDialogo('Limpar'));
    expect(find.textContaining('198.51.100.7'), findsWidgets);
    expect(find.textContaining('entrou pelo Winbox'), findsOneWidget);
    expect(s.escritas, hasLength(1)); // nada é bloqueado sem pedir
    await _toque(t, find.byKey(const ValueKey('bloquear-198.51.100.8')));
    expect(find.text('/ip firewall address-list add list=nodebeat-bloqueio address=198.51.100.8'), findsOneWidget);
    await _toque(t, _noDialogo('Bloquear'));
    expect(s.escritas.last.url.path, '/api/mks/m1/bloqueios');
    expect(jsonDecode(s.escritas.last.body), {'ips': ['198.51.100.8'], 'confirmar_winbox': false});
    expect(find.text('Sou eu'), findsOneWidget); // a caixa do Winbox do confirmarBloqueio
  });

  testWidgets('achado com limpo_em mostra Voltou e a data da limpeza', (t) async {
    final s = _Srv(_seg(achados: [
      {..._achado('usuario:svc', 'Usuário desconhecido: svc (full)'), 'limpo_em': '2026-12-03T15:00:00+00:00'},
      _achado('ssh', 'SSH aberto para a internet', gravidade: 'exposicao'),
    ]));
    await _detalhe(t, s);
    expect(find.text('Voltou'), findsOneWidget);
    expect(find.textContaining('limpo em 03/12'), findsOneWidget);
    expect(find.text('Linha do tempo'), findsOneWidget);
  });

  testWidgets('é nosso envia PUT e some da lista', (t) async {
    final s = _Srv(_seg());
    s.responder = (r) {
      s.seg = _seg(achados: [_achado('ssh', 'SSH aberto para a internet', gravidade: 'exposicao')]);
      return _res(null, 204);
    };
    await _detalhe(t, s);
    await _toque(t, _botao('Web (www) aberto para a internet', 'É nosso'));
    expect(s.escritas, isEmpty);
    await _toque(t, _noDialogo('É nosso'));
    expect(s.escritas.single.method, 'PUT');
    expect(s.escritas.single.url.path, '/api/mks/m1/conhecidos');
    expect(jsonDecode(s.escritas.single.body), {'tipo': 'www', 'alvo': '', 'nosso': true});
    expect(find.text('Web (www) aberto para a internet'), findsNothing);
  });

  testWidgets('corrigir winbox_porta mostra aviso forte com o IP e a porta nova', (t) async {
    const aviso = 'Atenção: muda a porta do Winbox para 18291. Depois disso, use 198.51.100.20:18291 no Winbox.';
    final s = _Srv(_seg(achados: [
      _achado('winbox_porta', 'Opcional: Winbox na porta padrão 8291', gravidade: 'exposicao'),
      _achado('drop_final', 'Sem drop final no input vindo da WAN', gravidade: 'exposicao'),
    ]));
    await _detalhe(t, s);
    await _toque(t, _botao('Sem drop final no input vindo da WAN', 'Corrigir'));
    expect(find.text(aviso), findsNothing);
    await _toque(t, find.text('Cancelar'));
    await _toque(t, _botao('Opcional: Winbox na porta padrão 8291', 'Corrigir'));
    expect(find.descendant(of: find.byType(AlertDialog), matching: find.text(aviso)), findsOneWidget);
  });

  testWidgets('correção com rede pendente mostra o aviso de 5 min', (t) async {
    final s = _Srv(_seg())..responder = (r) => _res({'ok': true, 'revert': 'pendente'});
    await _detalhe(t, s);
    await _toque(t, _botao('Sem drop final no input vindo da WAN', 'Corrigir'));
    expect(find.descendant(of: find.byType(AlertDialog), matching: find.text('/cmd drop_final')), findsOneWidget);
    expect(s.escritas, isEmpty);
    await _toque(t, _noDialogo('Corrigir'));
    expect(s.escritas.single.url.path, '/api/mks/m1/correcoes/drop_final');
    expect(find.text('O NodeBeat perdeu a MK depois de aplicar. Ela desfaz sozinha em 5 min.'), findsOneWidget);
  });

  testWidgets('chave com | e : vai codificada na URL', (t) async {
    final s = _Srv(_seg(corrigidas: ['arquivo_export:flash/x.rsc']))..responder = (r) => _res({'ok': true, 'revert': null});
    await _detalhe(t, s);
    await _toque(t, _botao('Chave SSH desconhecida: admin|i49-builtin-test|2048', 'Corrigir'));
    await _toque(t, _noDialogo('Corrigir'));
    expect(s.escritas.single.url.toString(), endsWith('/api/mks/m1/correcoes/${Uri.encodeComponent(_chaveSsh)}'));
    expect(s.escritas.single.url.toString(), contains('%7C'));
    s.responder = (r) => _res(null, 204);
    await _toque(t, find.text('Desfazer'));
    await _toque(t, _noDialogo('Desfazer'));
    expect(s.escritas.last.method, 'DELETE');
    expect(s.escritas.last.url.toString(), endsWith('/correcoes/${Uri.encodeComponent('arquivo_export:flash/x.rsc')}'));
  });

  testWidgets('Desfazer só nas corrigidas, e não com estado desconhecido', (t) async {
    final s = _Srv(_seg(corrigidas: ['dns_aberto']));
    await _detalhe(t, s);
    expect(find.text('Desfazer'), findsOneWidget);
    expect(_botao('Sem drop final no input vindo da WAN', 'Desfazer'), findsNothing);
    expect(find.text('dns_aberto'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
    s.seg = _seg(estado: 'desconhecido', achados: [], corrigidas: ['dns_aberto'], erro: 'API sem resposta (timeout)');
    await _detalhe(t, s);
    expect(find.text('Desfazer'), findsNothing);
    expect(find.textContaining('API sem resposta'), findsOneWidget);
  });

  testWidgets('Desfazer some quando a última leitura falhou, mesmo com achados velhos', (t) async {
    final s = _Srv(_seg(corrigidas: ['dns_aberto'], erro: 'API sem resposta (timeout)'));
    await _detalhe(t, s);
    expect(find.text('Sem drop final no input vindo da WAN'), findsOneWidget); // achados da leitura anterior
    expect(find.text('dns_aberto'), findsOneWidget);
    expect(find.text('Desfazer'), findsNothing);
  });

  testWidgets('limpar sem nada feito diz Nada foi feito', (t) async {
    final s = _Srv(_seg())
      ..responder = (r) => _res({'feitos': [], 'voltaram': [], 'falhas': [], 'bloqueados': [], 'recusados': [], 'pedem_confirmacao': []});
    await _detalhe(t, s);
    await _toque(t, find.text('Limpar invasão (prévia)'));
    await _toque(t, _noDialogo('Limpar'));
    expect(find.text('Nada foi feito.'), findsOneWidget);
    expect(find.text('Nada voltou na releitura.'), findsNothing);
  });

  testWidgets('fechar um diálogo de escrita depois de erro recarrega a tela', (t) async {
    final s = _Srv(_seg())..responder = (r) => _res({'detalhe': 'A conexão caiu no meio da alteração'}, 502);
    await _detalhe(t, s);
    int leituras() => s.reqs.where((r) => r.method == 'GET' && r.url.path == '/api/mks/m1/seguranca').length;
    final antes = leituras();
    await _toque(t, _botao('Sem drop final no input vindo da WAN', 'Corrigir'));
    await _toque(t, _noDialogo('Corrigir'));
    s.seg = _seg(achados: [_achado('ssh', 'SSH aberto para a internet', gravidade: 'exposicao')]); // aplicou em parte
    await _toque(t, _noDialogo('Cancelar'));
    expect(leituras(), antes + 1);
    expect(find.text('Sem drop final no input vindo da WAN'), findsNothing);
  });

  testWidgets('confirmarBloqueio não fecha com clique fora', (t) async {
    final s = _Srv(_seg());
    await _detalhe(t, s);
    await _toque(t, find.byKey(const ValueKey('atacante-198.51.100.7')));
    await _toque(t, find.text('Bloquear selecionados'));
    await t.tapAt(const Offset(5, 5));
    await t.pump();
    expect(find.byType(AlertDialog), findsOneWidget);
    expect(s.escritas, isEmpty);
  });

  testWidgets('erro detalhe do servidor aparece no diálogo', (t) async {
    final s = _Srv(_seg())..responder = (r) => _res({'detalhe': 'Usuário nodebeat-rw sem permissão de escrita'}, 502);
    await _detalhe(t, s);
    await _toque(t, _botao('Sem drop final no input vindo da WAN', 'Corrigir'));
    await _toque(t, _noDialogo('Corrigir'));
    expect(find.text('Usuário nodebeat-rw sem permissão de escrita'), findsOneWidget);
    expect(find.byType(AlertDialog), findsOneWidget);
    s.responder = (r) => _res({'detail': 'MK sem usuário nodebeat-rw'}, 409);
    await _toque(t, _noDialogo('Corrigir'));
    expect(find.text('MK sem usuário nodebeat-rw'), findsOneWidget);
  });

  testWidgets('sem policy: usuário e chave desabilitados com o texto', (t) async {
    final s = _Srv(_seg(rwPolicy: false));
    await _detalhe(t, s);
    expect(find.text(_msgPolicy), findsWidgets);
    final corrigir = t.widget<ButtonStyleButton>(
        find.ancestor(of: _botao('Usuário desconhecido: usr_x (full)', 'Corrigir'), matching: find.bySubtype<ButtonStyleButton>()));
    expect(corrigir.onPressed, isNull);
    final drop = t.widget<ButtonStyleButton>(find.ancestor(
        of: _botao('Sem drop final no input vindo da WAN', 'Corrigir'), matching: find.bySubtype<ButtonStyleButton>()));
    expect(drop.onPressed, isNotNull);
  });

  testWidgets('atacantes selecionados vão para o confirmarBloqueio; bloqueado tem Desbloquear', (t) async {
    final s = _Srv(_seg())..responder = (r) => r.method == 'DELETE' ? _res(null, 204) : _res({'bloqueados': ['198.51.100.7'], 'recusados': []});
    await _detalhe(t, s);
    await _toque(t, find.byKey(const ValueKey('atacante-198.51.100.7')));
    await _toque(t, find.text('Bloquear selecionados'));
    expect(s.escritas, isEmpty);
    await _toque(t, _noDialogo('Bloquear'));
    expect(jsonDecode(s.escritas.single.body), {'ips': ['198.51.100.7'], 'confirmar_winbox': false});
    await _toque(t, find.text('Desbloquear'));
    await _toque(t, _noDialogo('Desbloquear'));
    expect(s.escritas.last.method, 'DELETE');
    expect(s.escritas.last.url.path, '/api/mks/m1/bloqueios/198.51.100.9');
  });

  testWidgets('tema escuro desenha lista e detalhe', (t) async {
    final s = _Srv(_seg(corrigidas: ['dns_aberto']));
    await _abrir(t, SegurancaScreen(api: s.api), tema: Brightness.dark);
    expect(t.takeException(), isNull);
    await _detalhe(t, s, tema: Brightness.dark);
    expect(t.takeException(), isNull);
    expect(find.text('Invadida'), findsOneWidget);
  });

  testWidgets('detalhe da MK mostra o resumo e o link', (t) async {
    final s = _Srv(_seg());
    await _abrir(t, MkDetailScreen(api: s.api, id: 'm1'));
    expect(find.text('Segurança'), findsWidgets);
    expect(find.text('Invadida'), findsOneWidget);
    await _toque(t, find.text('Segurança').last); // abre o card
    await _toque(t, find.text('Ver segurança'));
    await t.pumpAndSettle();
    expect(find.text('ROTA /seguranca/m1'), findsOneWidget);
  });
}
