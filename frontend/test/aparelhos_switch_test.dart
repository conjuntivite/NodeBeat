import 'dart:convert';

import 'package:flutter/gestures.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/aparelhos_switch.dart';
import 'package:nodebeat/widgets/common.dart';

http.Response _json(Object o) =>
    http.Response(jsonEncode(o), 200, headers: {'content-type': 'application/json; charset=utf-8'});

final _agora = DateTime.now().toUtc();
String _ha(Duration d) => _agora.subtract(d).toIso8601String();

Map<String, dynamic> _ap(String mac, String porta, {String? ip, String? nome, String? fab, bool presente = true,
        String? anterior, Map<String, dynamic>? link}) =>
    {
      'mac': mac, 'ip': ip, 'nome': nome, 'fabricante': fab, 'porta': porta,
      'link': link ?? {'up': true, 'velocidade': 100, 'desde': _ha(const Duration(days: 1))},
      'visto_ultimo': presente ? _ha(Duration.zero) : _ha(const Duration(hours: 2)), 'presente': presente,
      'porta_anterior': anterior, 'trocou_em': anterior == null ? null : _ha(const Duration(hours: 1)),
    };

final _cheio = {
  'lido': true,
  'aparelhos': [
    _ap('aa:00:00:00:00:01', '0/1', ip: '192.168.1.50', nome: 'DVR recepcao', fab: 'Hikvision', anterior: '0/3'),
    _ap('aa:00:00:00:00:02', '0/2', ip: '192.168.1.61', fab: 'Intelbras', presente: false,
        link: {'up': false, 'velocidade': null, 'desde': _ha(const Duration(hours: 2))}),
  ],
  'uplinks': [{'porta': '0/24', 'n': 2}],
  'ips_repetidos': [{'ip': '192.168.1.80', 'macs': ['aa:00:00:00:00:01', 'aa:00:00:00:00:02']}],
  'portas_livres': ['0/3'],
  'portas': [
    {'nome': '0/1', 'estado': 'uso'}, {'nome': '0/2', 'estado': 'uso'}, {'nome': '0/3', 'estado': 'livre'},
    {'nome': '0/24', 'estado': 'uplink'},
  ],
  'ips_livres': {
    'rede': '192.168.1.0/24', 'motivo': null,
    'faixas': [{'de': '192.168.1.5', 'ate': '192.168.1.6', 'n': 2}, {'de': '192.168.1.197', 'ate': '192.168.1.225', 'n': 29}],
  },
};

Future<void> _show(WidgetTester t, Map<String, dynamic> dados, Brightness b) async {
  t.view.physicalSize = const Size(800, 1400);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final api = ApiClient(client: MockClient((req) async =>
      req.url.path == '/api/equipamentos/e1/aparelhos' ? _json(dados) : http.Response('', 404)));
  await t.pumpWidget(MaterialApp(
      theme: tradeTheme(b), home: Scaffold(body: SingleChildScrollView(child: AparelhosSwitchCard(api: api, id: 'e1')))));
  await t.pumpAndSettle();
}

void main() {
  test('resumirPortas agrupa por prefixo e junta sequências', () {
    expect(resumirPortas(['Gi1/0/1', 'Gi1/0/2', 'Gi1/0/3', 'Gi1/0/5', 'Te1/0/25', 'Te1/0/26', 'Gi1/0/29', 'Gi1/0/30']),
        'Gi1/0/1–3, 5, 29–30 · Te1/0/25–26');
    expect(resumirPortas(['3', '4', '7']), '3–4, 7');
    expect(resumirPortas([]), 'nenhuma');
  });

  test('dicaPorta diz o que há na porta', () {
    final d = AparelhosSwitch.fromJson(_cheio);
    expect(dicaPorta('0/1', 'uso', d), 'Porta 0/1 · em uso · 192.168.1.50 DVR recepcao');
    expect(dicaPorta('0/3', 'livre', d), 'Porta 0/3 · livre');
    expect(dicaPorta('0/24', 'uplink', d), 'Porta 0/24 · outro switch · 2 aparelhos atrás');
    expect(dicaPorta('0/9', 'uso', d), 'Porta 0/9 · em uso');
    final varios = AparelhosSwitch.fromJson({..._cheio, 'aparelhos': [
      _ap('aa:00:00:00:00:01', '0/1', ip: '192.168.1.50', nome: 'DVR recepcao'),
      _ap('aa:00:00:00:00:03', '0/1', ip: '192.168.1.51'),
      _ap('aa:00:00:00:00:04', '0/1', fab: 'Intelbras'),
    ]});
    expect(dicaPorta('0/1', 'uso', varios), 'Porta 0/1 · em uso · 192.168.1.50 DVR recepcao e mais 2');
  });

  test('dicaIp diz se o IP está livre e quem usa', () {
    final d = AparelhosSwitch.fromJson(_cheio);
    expect(dicaIp('192.168.1.5', true, d), '192.168.1.5 · livre');
    expect(dicaIp('192.168.1.50', false, d), '192.168.1.50 · em uso · DVR recepcao · porta 0/1');
    expect(dicaIp('192.168.1.61', false, d), '192.168.1.61 · em uso · Intelbras · porta 0/2');
    expect(dicaIp('192.168.1.9', false, d), '192.168.1.9 · em uso');
  });

  test('curtoIp encurta faixas da mesma /24', () {
    expect(curtoFaixa('192.168.1.197', '192.168.1.225'), '.197–.225');
    expect(curtoFaixa('10.0.0.255', '10.0.1.3'), '10.0.0.255–10.0.1.3');
    expect(curtoFaixa('192.168.1.21', '192.168.1.21'), '.21');
  });

  for (final b in [Brightness.light, Brightness.dark]) {
    testWidgets('$b: sem leitura mostra o aviso', (t) async {
      await _show(t, {
        'lido': false, 'aparelhos': [], 'uplinks': [], 'ips_repetidos': [], 'portas_livres': [],
        'ips_livres': {'rede': null, 'faixas': [], 'motivo': 'Rede do switch não identificada'},
      }, b);
      expect(find.text('Ainda sem leitura dos aparelhos'), findsOneWidget);
    });

    testWidgets('$b: linha em duas partes, porta e troca', (t) async {
      await _show(t, _cheio, b);
      expect(find.text('192.168.1.50'), findsOneWidget);
      expect(find.text('DVR recepcao'), findsOneWidget);
      expect(find.textContaining('Hikvision'), findsOneWidget);
      expect(find.text('0/1'), findsOneWidget);
      expect(find.textContaining('era a porta 0/3'), findsOneWidget);
    });

    testWidgets('$b: ausente mostra visto há', (t) async {
      await _show(t, _cheio, b);
      expect(find.textContaining('visto há 2 h'), findsOneWidget);
    });

    testWidgets('$b: IP repetido, números do topo e faixa livre', (t) async {
      await _show(t, _cheio, b);
      expect(find.text('192.168.1.80 em uso por 2 aparelhos'), findsOneWidget);
      expect(find.text('Aparelhos aqui'), findsOneWidget);
      expect(find.text('1 de 4'), findsOneWidget); // portas livres
      expect(find.text('31 de 254'), findsOneWidget); // IPs livres
      expect(find.text('0/24'), findsOneWidget);
      expect(find.text('2 aparelhos atrás dele'), findsOneWidget);
      expect(find.text('0/3'), findsOneWidget); // texto resumido das portas livres
      expect(find.textContaining('Primeiro livre 192.168.1.5'), findsOneWidget);
      expect(find.textContaining('.197–.225 (29)'), findsOneWidget);
      expect(find.textContaining('Aparelho desligado com IP fixo não aparece: livre quer dizer sem uso visto'), findsOneWidget);
    });

    testWidgets('$b: legenda das portas com uplink em cor bem diferente de livre', (t) async {
      await _show(t, _cheio, b);
      Selo selo(String texto) => t.widget<Selo>(find.byWidgetPredicate((w) => w is Selo && w.texto == texto));
      final livre = selo('livre').cor, uplink = selo('uplink').cor;
      expect(selo('em uso').cor, isNot(livre));
      // matiz bem diferente: verde-água (~170°) e azul-claro (~195°) ficavam quase iguais
      final d = (HSVColor.fromColor(uplink).hue - HSVColor.fromColor(livre).hue).abs();
      expect(d > 180 ? 360 - d : d, greaterThan(60));
    });

    testWidgets('$b: ver as faixas abre a lista completa', (t) async {
      await _show(t, _cheio, b);
      await t.tap(find.text('ver as 2 faixas'));
      await t.pump();
      expect(find.text('192.168.1.5 – 192.168.1.6'), findsOneWidget);
    });
  }

  testWidgets('passar o mouse num traço aumenta o traço e mostra o balão', (t) async {
    await _show(t, _cheio, Brightness.dark);
    // uma barra de IPs com um traço por endereço numa /24
    expect(find.byTooltip('192.168.1.5 · livre'), findsOneWidget);
    final porta = find.byTooltip('Porta 0/3 · livre');
    expect(porta, findsOneWidget);
    double escala() => t.widget<AnimatedScale>(find.descendant(of: porta, matching: find.byType(AnimatedScale))).scale;
    expect(escala(), 1);
    final mouse = await t.createGesture(kind: PointerDeviceKind.mouse);
    addTearDown(mouse.removePointer);
    await mouse.addPointer(location: Offset.zero);
    await mouse.moveTo(t.getCenter(porta));
    await t.pumpAndSettle();
    expect(escala(), greaterThan(1));
    expect(find.text('Porta 0/3 · livre'), findsOneWidget);  // balão aberto
  });

  testWidgets('filtro por MAC sem dois-pontos e por nome', (t) async {
    await _show(t, _cheio, Brightness.light);
    await t.enterText(find.byType(TextField), 'AA0000000002');
    await t.pump();
    expect(find.text('192.168.1.61'), findsOneWidget);
    expect(find.text('192.168.1.50'), findsNothing);
    await t.enterText(find.byType(TextField), 'dvr');
    await t.pump();
    expect(find.text('192.168.1.50'), findsOneWidget);
    expect(find.text('192.168.1.61'), findsNothing);
    await t.enterText(find.byType(TextField), '192.168.1.6');
    await t.pump();
    expect(find.text('192.168.1.61'), findsOneWidget);
  });

  testWidgets('IP livre com motivo mostra o motivo', (t) async {
    await _show(t, {..._cheio, 'ips_livres': {'rede': '10.0.0.0/16', 'faixas': [], 'motivo': 'Rede maior que /22: não calculado'}},
        Brightness.light);
    expect(find.textContaining('Rede maior que /22: não calculado'), findsOneWidget);
  });
}
