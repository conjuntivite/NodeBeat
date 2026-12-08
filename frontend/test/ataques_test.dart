import 'dart:convert';
import 'dart:math';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/ataques/fila.dart';
import 'package:nodebeat/ataques/geo.dart';
import 'package:nodebeat/screens/ataques.dart';
import 'package:nodebeat/sessao.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/mapa_ataques.dart';

Ataque _a({double? lat = 10, double? lon = 20, int n = 1}) => Ataque(
      ip: '203.0.113.9', lat: lat, lon: lon, mkNome: 'mk', via: 'ssh', n: n, sucesso: false,
      quando: DateTime.utc(2026, 11, 25),
    );

void main() {
  final t0 = DateTime.utc(2026, 11, 25, 12);

  test('ataqueFromJson', () {
    final a = Ataque.fromJson({
      'ip': '1.2.3.4', 'pais': 'CN', 'pais_nome': 'China', 'lat': 31.2, 'lon': 121.4,
      'mk_nome': 'MK1', 'via': 'ssh', 'n': 3, 'sucesso': true,
      'quando': '2026-11-25T12:00:00+00:00', 'usuario': 'admin',
    });
    expect(a.ip, '1.2.3.4');
    expect(a.paisNome, 'China');
    expect(a.lat, 31.2);
    expect(a.n, 3);
    expect(a.sucesso, true);
    expect(a.usuario, 'admin');
    expect(a.quando.toUtc(), DateTime.utc(2026, 11, 25, 12));
    final b = Ataque.fromJson({
      'ip': '1.2.3.4', 'pais': null, 'pais_nome': null, 'lat': null, 'lon': null,
      'mk_nome': 'MK1', 'via': 'ssh', 'n': 1, 'sucesso': false, 'quando': '2026-11-25T12:00:00Z',
    });
    expect(b.lat, isNull);
    expect(b.usuario, isNull);
  });

  test('projetaCantos', () {
    const s = Size(360, 142);
    expect(projetar(84, -180, s), const Offset(0, 0));
    expect(projetar(-58, 180, s), const Offset(360, 142));
  });

  test('arcoComecaETermina', () {
    const a = Offset(10, 80), b = Offset(300, 100);
    final c = controleArco(a, b);
    expect(pontoNoArco(a, c, b, 0), a);
    expect(pontoNoArco(a, c, b, 1), b);
    expect(c.dy < min(a.dy, b.dy), true);
  });

  test('faseViagemCheiaSumico', () {
    expect(fase(Duration.zero).cabeca, 0);
    final v = fase(const Duration(milliseconds: 1500));
    expect(v.cabeca, 1);
    expect(v.opacidade, 1);
    expect(fase(const Duration(milliseconds: 3500)).opacidade, 1);
    expect(fase(const Duration(milliseconds: 4500)).opacidade, 0);
  });

  test('filaEspalhaNaJanela', () {
    final f = FilaAtaques()..receber([for (var i = 0; i < 5; i++) _a()], t0);
    expect(f.ativas(t0).length, 1);
    expect(f.ativas(t0.add(const Duration(seconds: 4))).length, 5);
  });

  test('filaIgnoraSemCoordenada', () {
    final f = FilaAtaques()..receber([_a(lat: null)], t0);
    expect(f.ativas(t0.add(const Duration(seconds: 1))), isEmpty);
  });

  test('filaRespeitaTeto', () {
    final f = FilaAtaques(teto: 60)..receber([for (var i = 0; i < 100; i++) _a()], t0);
    expect(f.ativas(t0.add(const Duration(seconds: 5))).length <= 60, true);
    expect(f.descartados, 40);
  });

  test('filaReceberLimpaExpiradas', () {
    // sem chamar ativas() (ticker parado), as expiradas não podem ocupar o teto
    final f = FilaAtaques(teto: 2)..receber([_a(), _a()], t0);
    f.receber([_a()], t0.add(const Duration(seconds: 20)));
    expect(f.descartados, 0);
    expect(f.ativas(t0.add(const Duration(seconds: 20))).length, 1);
  });

  test('filaRemoveTerminadas', () {
    final f = FilaAtaques()..receber([_a(), _a()], t0);
    final fim = t0.add(const Duration(seconds: 5, milliseconds: 4501));
    expect(f.ativas(fim), isEmpty);
    expect(f.ativas(t0), isEmpty);
  });

  test('apiAtaquesUsaCursor', () async {
    final urls = <Uri>[];
    final api = ApiClient(
      client: MockClient((req) async {
        urls.add(req.url);
        return http.Response(jsonEncode({'cursor': 'x', 'ataques': [], 'descartados': 2}), 200,
            headers: {'content-type': 'application/json; charset=utf-8'});
      }),
    );
    final r = await api.ataques(desde: 'abc');
    await api.ataques();
    expect(urls[0].path, '/api/eventos/ataques');
    expect(urls[0].query, 'desde=abc');
    expect(urls[1].query, '');
    expect(r.cursor, 'x');
    expect(r.descartados, 2);
  });

  bloqueioNoMapa();
}

http.Response _res(Object o, [int code = 200]) =>
    http.Response(jsonEncode(o), code, headers: {'content-type': 'application/json; charset=utf-8'});

// `quando` único por teste: o "ciente" é global e sobreviveria entre os testes.
Map<String, dynamic> _feedAtaque(String quando) => {
      'ip': '198.51.100.7', 'pais': 'CN', 'pais_nome': 'China', 'lat': 35.0, 'lon': 105.0, 'mk_id': 'm1',
      'mk_nome': 'MK Feed', 'via': 'ssh', 'n': 1, 'sucesso': true, 'quando': quando, 'usuario': 'admin',
    };

Future<List<http.Request>> _abrirAtaques(
  WidgetTester t,
  String quando, {
  bool admin = true,
  bool sede = false,
  http.Response? Function(http.Request)? bloqueio,
  Set<String>? caminhos,
}) async {
  t.view.physicalSize = const Size(1400, 1000);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  usuarioAtual.value = Eu.fromJson({'usuario': 'u', 'admin': admin});
  final posts = <http.Request>[];
  final api = ApiClient(
    client: MockClient((req) async {
      caminhos?.add(req.url.path);
      if (req.url.path == '/api/tv/sonicwall/ataques') {
        return _res({'cursor': 'c', 'descartados': 0, 'ataques': [
          {..._feedAtaque(quando), 'mk_id': null, 'mk_nome': 'Sede', 'via': 'GEO-IP', 'usuario': null, 'ip': '203.0.113.50'},
        ]});
      }
      if (req.url.path == '/api/eventos/ataques') {
        return _res({'cursor': 'c', 'ataques': [_feedAtaque(quando)], 'descartados': 0});
      }
      if (req.method == 'POST' && req.url.path == '/api/mks/m1/bloqueios') {
        posts.add(req);
        return bloqueio?.call(req) ?? _res({'bloqueados': ['198.51.100.7'], 'recusados': []});
      }
      return http.Response('', 404);
    }),
  );
  await t.pumpWidget(MaterialApp(theme: tradeTheme(Brightness.light), home: AtaquesScreen(api: api, sede: sede)));
  await t.pump();
  await t.pump();
  return posts;
}

Finder _noDialogo(String texto) => find.descendant(of: find.byType(AlertDialog), matching: find.text(texto));

void bloqueioNoMapa() {
  setUp(() => usuarioAtual.value = null);

  testWidgets('aba Ataques abre o mapa', (t) async {
    await _abrirAtaques(t, '2026-12-01T10:00:00+00:00');
    expect(find.byType(MapaAtaques), findsOneWidget);
    expect(find.byKey(const Key('nav-grupo-seguranca')), findsOneWidget);
    expect(find.byTooltip('TV das MKs'), findsOneWidget);
    expect(find.byTooltip('TV da sede'), findsOneWidget);
    expect(find.byKey(const Key('nav-ataques-sede')), findsNothing); // a sede virou opção desta aba
  });

  testWidgets('seletor troca para a sede: feed do SonicWall, sem Bloquear', (t) async {
    final caminhos = <String>{};
    await _abrirAtaques(t, '2026-12-01T10:00:10+00:00', caminhos: caminhos);
    expect(find.text('Tentativas de acesso às MKs, ao vivo'), findsOneWidget);
    expect(find.text('Bloquear'), findsOneWidget);
    await t.tap(find.text('Sede (firewall)'));
    await t.pump();
    await t.pump();
    expect(caminhos, contains('/api/tv/sonicwall/ataques'));
    expect(find.text('Tentativas barradas pelo firewall da sede, ao vivo'), findsOneWidget);
    expect(find.text('Bloquear'), findsNothing);
    expect(find.byKey(const Key('nav-grupo-seguranca')), findsOneWidget);
  });

  testWidgets('sede: true abre já na sede e não lê o feed das MKs', (t) async {
    final caminhos = <String>{};
    await _abrirAtaques(t, '2026-12-01T10:00:20+00:00', sede: true, caminhos: caminhos);
    expect(caminhos, contains('/api/tv/sonicwall/ataques'));
    expect(caminhos.where((c) => c.startsWith('/api/eventos')), isEmpty);
    expect(find.text('Tentativas barradas pelo firewall da sede, ao vivo'), findsOneWidget);
  });

  testWidgets('faixa tem Bloquear para admin e não para não admin', (t) async {
    await _abrirAtaques(t, '2026-12-01T10:01:00+00:00');
    expect(find.text('Bloquear'), findsOneWidget);
    expect(find.text('Ciente'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
    await _abrirAtaques(t, '2026-12-01T10:01:30+00:00', admin: false);
    expect(find.textContaining('Login de fora aceito'), findsOneWidget);
    expect(find.text('Bloquear'), findsNothing);
  });

  testWidgets('TV continua como está: sem Bloquear e o toque na lista não abre nada', (t) async {
    t.view.physicalSize = const Size(1400, 1000);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    final api = ApiClient(
      client: MockClient((req) async => req.url.path == '/api/tv/ataques'
          ? _res({'cursor': 'c', 'ataques': [{..._feedAtaque('2026-12-01T10:02:00+00:00')}..remove('usuario')..remove('mk_id')], 'descartados': 0})
          : http.Response('', 404)),
    );
    await t.pumpWidget(MaterialApp(theme: tradeTheme(Brightness.dark), home: Scaffold(body: MapaAtaques(api: api, tv: true))));
    await t.pump();
    await t.pump();
    expect(find.text('Bloquear'), findsNothing);
    await t.tap(find.text('198.51.100.7'));
    await t.pump();
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets('tocar num ataque da lista ao vivo abre a confirmação de bloqueio', (t) async {
    await _abrirAtaques(t, '2026-12-01T10:03:00+00:00');
    await t.tap(find.text('198.51.100.7').last);
    await t.pump();
    expect(find.byType(AlertDialog), findsOneWidget);
    expect(find.textContaining('MK Feed'), findsWidgets);
    expect(find.text('/ip firewall address-list add list=nodebeat-bloqueio address=198.51.100.7'), findsOneWidget);
  });

  testWidgets('Bloquear confirma, envia o POST e marca ciente', (t) async {
    final posts = await _abrirAtaques(t, '2026-12-01T10:04:00+00:00');
    await t.tap(find.text('Bloquear'));
    await t.pump();
    expect(posts, isEmpty); // um toque só não bloqueia
    await t.tap(_noDialogo('Bloquear'));
    await t.pump();
    await t.pump();
    expect(posts, hasLength(1));
    expect(jsonDecode(posts.single.body), {'ips': ['198.51.100.7'], 'confirmar_winbox': false});
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.textContaining('Login de fora aceito'), findsNothing);
  });

  testWidgets('409 do Winbox pede a caixa e reenvia com confirmar_winbox true', (t) async {
    final posts = await _abrirAtaques(t, '2026-12-01T10:05:00+00:00', bloqueio: (r) =>
        jsonDecode(r.body)['confirmar_winbox'] == true
            ? _res({'bloqueados': ['198.51.100.7'], 'recusados': []})
            : _res({'detalhe': 'Esse IP já entrou pelo Winbox com sucesso. É você?'}, 409));
    await t.tap(find.text('Bloquear'));
    await t.pump();
    await t.tap(_noDialogo('Bloquear'));
    await t.pump();
    await t.pump();
    expect(find.textContaining('Esse IP já entrou pelo Winbox'), findsOneWidget);
    expect(find.text('Sou eu'), findsOneWidget);
    await t.tap(find.text('Não, bloquear mesmo assim'));
    await t.pump();
    await t.pump();
    expect(posts, hasLength(2));
    expect(jsonDecode(posts.last.body)['confirmar_winbox'], true);
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets('erro do servidor aparece no diálogo e não marca ciente', (t) async {
    await _abrirAtaques(t, '2026-12-01T10:06:00+00:00',
        bloqueio: (_) => _res({'detalhe': 'MK sem usuário nodebeat-rw'}, 409));
    await t.tap(find.text('Bloquear'));
    await t.pump();
    await t.tap(_noDialogo('Bloquear'));
    await t.pump();
    await t.pump();
    expect(find.text('MK sem usuário nodebeat-rw'), findsOneWidget);
    expect(find.byType(AlertDialog), findsOneWidget);
    await t.tap(_noDialogo('Cancelar'));
    await t.pump();
    expect(find.textContaining('Login de fora aceito'), findsOneWidget);
  });

  testWidgets('IP recusado é mostrado', (t) async {
    await _abrirAtaques(t, '2026-12-01T10:07:00+00:00',
        bloqueio: (_) => _res({'bloqueados': [], 'recusados': [{'ip': '198.51.100.7', 'motivo': 'IP interno'}]}));
    await t.tap(find.text('Bloquear'));
    await t.pump();
    await t.tap(_noDialogo('Bloquear'));
    await t.pump();
    await t.pump();
    expect(find.textContaining('IP interno'), findsOneWidget);
    expect(find.textContaining('Login de fora aceito'), findsOneWidget); // nada bloqueado: continua
  });
}
