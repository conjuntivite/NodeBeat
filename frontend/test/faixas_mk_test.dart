import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/faixas_mk.dart';

import 'abrir_cards.dart';

http.Response _json(Object o, [int code = 200]) =>
    http.Response(jsonEncode(o), code, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _mk(String id, String nome, List<Map<String, dynamic>> redes) =>
    {'id': id, 'nome': nome, 'lido_em': '2026-12-04T10:00:00+00:00', 'erro': null, 'desatualizado': false, 'redes': redes};

final _dados = {
  'mks': [
    _mk('a', 'condo-alfa', [
      {'rede': '192.168.1.0/24', 'origem': 'address', 'interface': 'bridge', 'tunel': true},
      {'rede': '10.30.0.0/24', 'origem': 'address', 'interface': 'ether5', 'tunel': false},
    ]),
    _mk('b', 'condo-beta', [{'rede': '10.31.0.0/24', 'origem': 'address', 'interface': 'bridge', 'tunel': true}]),
  ],
  'sede': ['192.168.0.0/24'],
  'sobreposicoes': [
    {'a': 'condo-alfa', 'rede_a': '10.30.0.0/24', 'b': 'condo-gama', 'rede_b': '10.30.0.0/25'},
    {'a': 'condo-beta', 'rede_a': '10.31.0.0/24', 'b': 'condo-gama', 'rede_b': '10.31.0.0/25'},
  ],
};

Future<List<String>> _show(WidgetTester t, String id, Brightness b) async {
  t.view.physicalSize = const Size(800, 1200);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final pedidos = <String>[];
  final api = ApiClient(client: MockClient((req) async {
    pedidos.add('${req.url.path}?${req.url.query}');
    return switch (req.url.path) {
      '/api/faixas' => _json(_dados),
      '/api/faixas/conferir' => _json({'faixa': '10.99.0.0/24', 'resultado': 'livre', 'colisoes': [], 'avisos': [], 'faltam': []}),
      _ => http.Response('', 404),
    };
  }));
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: Scaffold(body: SingleChildScrollView(child: FaixasMkCard(api: api, id: id)))));
  await t.pumpAndSettle();
  await abrirCards(t);
  return pedidos;
}

void main() {
  redes();
  for (final b in [Brightness.light, Brightness.dark]) {
    testWidgets('$b: só as redes desta MK, com interface e selo do túnel', (t) async {
      await _show(t, 'a', b);
      expect(find.text('192.168.1.0/24'), findsOneWidget);
      expect(find.text('10.30.0.0/24'), findsOneWidget);
      expect(find.text('10.31.0.0/24'), findsNothing); // é da outra MK
      expect(find.text('ether5'), findsOneWidget);
      expect(find.text('túnel'), findsOneWidget);
      expect(t.takeException(), isNull);
    });

    testWidgets('$b: aviso só das sobreposições desta MK', (t) async {
      await _show(t, 'a', b);
      expect(find.textContaining('10.30.0.0/24 sobrepõe condo-gama (10.30.0.0/25)'), findsOneWidget);
      expect(find.textContaining('10.31.0.0/24 sobrepõe'), findsNothing);
    });
  }

  testWidgets('conferir faixa consulta todas as MKs e a sede', (t) async {
    final pedidos = await _show(t, 'a', Brightness.light);
    await t.enterText(find.byType(TextField), '10.99.0.0/24');
    await t.tap(find.text('Conferir'));
    await t.pumpAndSettle();
    expect(pedidos.any((p) => p.startsWith('/api/faixas/conferir?cidr=10.99.0.0')), isTrue);
    expect(find.text('Livre'), findsOneWidget);
  });
}

// ---- criar rede (lote 4, parte B) ----
final _redes = {
  'via': 'tunel',
  'interfaces': [
    {'nome': 'ether1', 'tipo': 'ether', 'livre': false}, {'nome': 'ether5', 'tipo': 'ether', 'livre': true},
    {'nome': 'bridge', 'tipo': 'bridge', 'livre': false},
  ],
  'vlans': [],
  'criadas': [
    {'nome': 'cameras', 'cidr': '192.168.71.0/24', 'interface': 'vlan71', 'separada': true, 'sede': 'desligada', 'dhcp': true},
    {'nome': 'meia', 'cidr': null, 'interface': null, 'separada': false, 'sede': null, 'dhcp': false},
  ],
};

Future<List<http.Request>> _comRedes(WidgetTester t, {bool temRw = true}) async {
  t.view.physicalSize = const Size(800, 1600);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final envios = <http.Request>[];
  final api = ApiClient(client: MockClient((req) async {
    if (req.method != 'GET') {
      envios.add(req);
      return _json(req.method == 'POST'
          ? {'gateway': '192.168.70.1', 'interface': 'ether5', 'dhcp': true, 'sede': 1, 'via': 'tunel',
              'avisos': ['No SonicWall da sede, inclua 192.168.70.0/24 na rede remota da VPN desta MK']}
          : {'via': 'tunel'}, req.method == 'POST' ? 201 : 200);
    }
    return switch (req.url.path) {
      '/api/faixas' => _json(_dados),
      '/api/mks/a/redes' => _json(_redes),
      _ => http.Response('', 404),
    };
  }));
  await t.pumpWidget(MaterialApp(theme: tradeTheme(Brightness.light),
      home: Scaffold(body: SingleChildScrollView(child: FaixasMkCard(api: api, id: 'a', temRw: temRw)))));
  await t.pumpAndSettle();
  await abrirCards(t);
  return envios;
}

Future<void> _toque(WidgetTester t, Finder f) async {
  await t.ensureVisible(f);
  await t.tap(f);
  await t.pumpAndSettle();
}

void redes() {
  testWidgets('redes criadas: nome e faixa em cima, interface e estado embaixo', (t) async {
    await _comRedes(t);
    expect(find.text('cameras · 192.168.71.0/24'), findsOneWidget);
    expect(find.textContaining('vlan71 · DHCP · separada · acesso da sede desligado'), findsOneWidget);
    expect(find.textContaining('criação ficou pela metade'), findsOneWidget);
  });

  testWidgets('criar rede em porta livre: só portas livres, manda o pedido e mostra o passo do SonicWall', (t) async {
    final envios = await _comRedes(t);
    await _toque(t, find.text('Criar rede'));
    final campos = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
    await t.enterText(campos.at(0), 'gerencia');
    await t.enterText(campos.at(1), '192.168.70.0/24');
    await t.pump();
    await _toque(t, find.byKey(const Key('interface-rede')));
    expect(find.text('ether1').hitTestable(), findsNothing); // tem IP: não aparece
    await _toque(t, find.text('ether5').last);
    await _toque(t, find.widgetWithText(FilledButton, 'Criar'));
    expect(jsonDecode(envios.single.body), {'nome': 'gerencia', 'cidr': '192.168.70.0/24', 'modo': 'porta',
      'interface': 'ether5', 'vlan_id': null, 'separada': true});
    expect(find.textContaining('SonicWall'), findsOneWidget);
  });

  testWidgets('faixa pública ou máscara fora de /16–/29 não deixa criar', (t) async {
    await _comRedes(t);
    await _toque(t, find.text('Criar rede'));
    final campos = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
    await t.enterText(campos.at(0), 'gerencia');
    await t.enterText(campos.at(1), '8.8.8.0/24');
    await t.pump();
    expect(t.widget<FilledButton>(find.widgetWithText(FilledButton, 'Criar')).onPressed, isNull);
    await t.enterText(campos.at(1), '192.168.70.0/30');
    await t.pump();
    expect(t.widget<FilledButton>(find.widgetWithText(FilledButton, 'Criar')).onPressed, isNull);
  });

  testWidgets('mesmo cabo avisa que a separação é frágil e não tem DHCP', (t) async {
    await _comRedes(t);
    await _toque(t, find.text('Criar rede'));
    await _toque(t, find.text('Mesmo cabo'));
    expect(find.textContaining('trocar o próprio IP'), findsOneWidget);
  });

  testWidgets('remover pede confirmação; juntar redes manda separada=false', (t) async {
    final envios = await _comRedes(t);
    await _toque(t, find.byTooltip('Ações da rede cameras'));
    await _toque(t, find.text('Juntar com as outras redes'));
    expect(envios.single.method, 'PUT');
    expect(jsonDecode(envios.single.body), {'separada': false});
    await _toque(t, find.byTooltip('Ações da rede cameras'));
    await _toque(t, find.text('Remover rede').last);
    expect(envios.length, 1);
    await _toque(t, find.widgetWithText(FilledButton, 'Remover'));
    expect(envios.last.method, 'DELETE');
    expect(envios.last.url.path, '/api/mks/a/redes/cameras');
  });

  testWidgets('ligar acesso da sede manda ligada=true; rede pela metade só tem Remover', (t) async {
    final envios = await _comRedes(t);
    await _toque(t, find.byTooltip('Ações da rede cameras'));
    await _toque(t, find.text('Ligar acesso da sede'));
    expect(envios.single.method, 'PUT');
    expect(envios.single.url.path, '/api/mks/a/redes/cameras/sede');
    expect(jsonDecode(envios.single.body), {'ligada': true});
    await _toque(t, find.byTooltip('Ações da rede meia'));
    expect(find.text('Separar das outras redes'), findsNothing);
    expect(find.text('Remover rede'), findsOneWidget);
  });

  testWidgets('sem senha de alterações: Criar rede desabilitado', (t) async {
    await _comRedes(t, temRw: false);
    expect(t.widget<FilledButton>(find.widgetWithText(FilledButton, 'Criar rede')).onPressed, isNull);
  });
}
