import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';

import 'abrir_cards.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/screens/firewall.dart';
import 'package:nodebeat/theme/theme.dart';

String _ha(Duration d) => DateTime.now().toUtc().subtract(d).toIso8601String();

Map<String, dynamic> _fw({String? api, Duration ultimo = const Duration(minutes: 2)}) => {
      'id': 'f1', 'nome': 'SonicWall sede', 'ip': '192.168.88.1', 'ultimo_evento': _ha(ultimo), 'snmp_ok': true,
      'alertas_abertos': 1, 'api_usuario': api == null ? null : 'nodebeat', 'api': api, 'versao': 'SonicOS 7.0.1',
      'licencas': [
        {'servico': 'Gateway Anti-Virus', 'vence_em': '2026-12-29'},
      ],
      'ficha': {'fabricante': 'SonicWall', 'modelo': 'TZ 370', 'firmware': 'SonicOS 7.3.4-7015-R10257', 'rom': '7.0.0.9',
        'serie': '2CB8EDAB4BE0', 'nome': 'Inviolavel Chapeco'},
    };

final _alerta = {
  'id': 'a1', 'tipo': 'botnet', 'chave': 'botnet:192.168.88.52', 'inicio': _ha(const Duration(minutes: 5)),
  'detalhe': 'DVR recepção (Hikvision · 192.168.88.52) contatou botnet em 203.0.113.9', 'visto': false,
};

final _aparelho = {
  'mac': 'aa:bb:cc:01:02:03', 'ip': '192.168.88.52', 'fabricante': 'Hikvision', 'apelido': null,
  'nome': 'Hikvision · 192.168.88.52', 'visto_primeiro': _ha(const Duration(hours: 2)),
  'visto_ultimo': _ha(const Duration(minutes: 1)), 'eventos_24h': 3, 'tipo': 'Câmera', 'tipo_provavel': false,
};

final _aleatorio = {
  'mac': '16:8b:b3:73:8f:e6', 'ip': '192.168.10.235', 'fabricante': null, 'apelido': null,
  'nome': 'MAC aleatório · 192.168.10.235', 'visto_primeiro': _ha(const Duration(days: 2)),
  'visto_ultimo': _ha(const Duration(minutes: 1)), 'eventos_24h': 0, 'tipo': 'MAC aleatório', 'tipo_provavel': false,
};

final _saude = {
  'atual': {'em': _ha(const Duration(minutes: 1)), 'cpu': 35, 'ram': 60, 'conexoes': 1200, 'conexoes_max': 500000},
  'serie': [
    for (var i = 0; i < 3; i++) {'em': _ha(Duration(minutes: 3 - i)), 'cpu': 30 + i, 'ram': 60, 'conexoes': 1000},
  ],
  'interfaces': [
    {'nome': 'X1', 'up': true, 'serie': [
      {'em': _ha(const Duration(minutes: 2)), 'rx_bps': 6000000.0, 'tx_bps': 500000.0},
      {'em': _ha(const Duration(minutes: 1)), 'rx_bps': 8000000.0, 'tx_bps': 1000000.0},
    ]},
    {'nome': 'X2', 'up': false, 'serie': []},
  ],
  'tuneis': [{'peer': '198.51.100.7', 'nome': 'Filial', 'rx': 1517693, 'tx': 608486, 'desde': null}],
  'conflitos_ip': [
    {'ip': '192.168.88.77', 'macs': ['00:00:00:00:00:0a', 'aa:bb:cc:01:02:03'], 'visto_em': _ha(const Duration(minutes: 1))},
  ],
};

Future<List<http.Request>> _show(WidgetTester t, {List<Map<String, dynamic>>? fws, Brightness tema = Brightness.light, bool abrir = true}) async {
  t.view.physicalSize = const Size(1400, 900);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final reqs = <http.Request>[];
  var alertas = [_alerta];
  final api = ApiClient(client: MockClient((req) async {
    reqs.add(req);
    final p = req.url.path;
    Object? body;
    if (p == '/api/firewalls') {
      body = req.method == 'POST' ? {'id': 'f1'} : (fws ?? [_fw()]);
    } else if (p.endsWith('/encerrar')) {
      alertas = [];
      return http.Response('', 204);
    } else if (p.endsWith('/reconhecer') || p.endsWith('/responsavel') || p.endsWith('/notas')) {
      alertas = [
        {..._alerta, 'reconhecido_por': 'ana', 'reconhecido_em': _ha(const Duration(minutes: 1)),
         if (p.endsWith('/responsavel')) 'responsavel': 'ana'},
      ];
      return http.Response('', 204);
    } else if (p.endsWith('/alertas/tempos')) {
      body = {'dias': 30, 'alertas': 4, 'reconhecidos': 3, 'encerrados': 2, 'abertos_sem_reconhecer': 1,
              'mediana_reconhecer_min': 20, 'mediana_encerrar_min': 90};
    } else if (p.endsWith('/alertas')) {
      body = req.url.queryParameters['situacao'] == 'encerrados'
          ? [{..._alerta, 'id': 'a0', 'visto': true, 'encerrado_por': 'bia', 'encerrado_em': _ha(const Duration(hours: 2)),
              'motivo': 'falso_positivo'}]
          : alertas;
    } else if (p.endsWith('/saude')) {
      body = _saude;
    } else if (p.endsWith('/vpn')) {
      body = [{'usuario': 'joao', 'ip': '203.0.113.9', 'desde': '2026-11-30 08:00:00', 'pais': 'US'}];
    } else if (p.endsWith('/aparelhos')) {
      body = [_aparelho, _aleatorio];
    } else if (p.contains('/aparelhos/')) {
      return http.Response('', 204);
    } else if (p == '/api/tv/sonicwall/tops') {
      body = {'total': 782, 'por_via': {'geoip': 605, 'botnet': 127}};
    } else if (p.endsWith('/eventos')) {
      body = [
        {'recebido_em': _ha(const Duration(minutes: 5)), 'tipo': 'botnet', 'nome': 'Hikvision · 192.168.88.52',
         'interno_ip': '192.168.88.52', 'externo_ip': '203.0.113.9', 'texto': 'Botnet Filter'},
      ];
    } else {
      body = {'detail': 'x'};
    }
    return http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json'});
  }));
  await t.pumpWidget(MaterialApp(theme: tradeTheme(tema), home: Scaffold(body: FirewallTab(api: api))));
  for (var i = 0; i < 4; i++) {
    await t.pump();
  }
  if (abrir) await abrirCards(t);
  return reqs;
}

/// O ListView só monta o que está perto da tela: rola até o item.
Future<void> _rolar(WidgetTester t, Finder f) async {
  if (f.evaluate().isNotEmpty) {
    await t.ensureVisible(f); // já montado (cards abertos ficam no mesmo item da lista)
    return t.pump();
  }
  await t.scrollUntilVisible(f, 300, scrollable: find.byType(Scrollable).first);
}

Future<void> _settle(WidgetTester t) async {
  await t.pump();
  await t.pump(const Duration(milliseconds: 500));
}

void main() {
  testWidgets('sem firewall mostra cadastro e passos', (t) async {
    final reqs = await _show(t, fws: []);
    expect(find.text('Como configurar o SonicWall'), findsOneWidget);
    await t.enterText(find.widgetWithText(TextField, 'Nome'), 'SonicWall sede');
    await t.enterText(find.widgetWithText(TextField, 'IP da LAN'), '192.168.88.1');
    await t.tap(find.text('Salvar'));
    await _settle(t);
    final post = reqs.firstWhere((r) => r.method == 'POST');
    expect(jsonDecode(post.body), {'nome': 'SonicWall sede', 'ip': '192.168.88.1', 'community': ''});
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('alertas começam fechados; destaque mostra ataques da sede', (t) async {
    await _show(t, abrir: false);
    expect(find.text('782'), findsOneWidget);
    expect(find.text('GEO-IP 605 · BOTNET 127'), findsOneWidget);
    expect(find.text('Alertas abertos'), findsWidgets);
    expect(find.text('Portas de entrada'), findsOneWidget);
    expect(find.text('Exportar IPs bloqueados'), findsOneWidget);
    expect(find.text('TZ 370'), findsOneWidget); // ficha pelo SNMP
    expect(find.text('Inviolavel Chapeco'), findsOneWidget);
    expect(find.text('Vi'), findsNothing);
    await t.tap(find.byKey(const Key('recolher-Alertas')));
    await t.pump();
    expect(find.text('Vi'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('IPs em conflito: resumo no cabeçalho e MACs com o nome do aparelho', (t) async {
    await _show(t, abrir: false);
    expect(find.text('IPs em conflito'), findsOneWidget);
    expect(find.text('1 IP'), findsOneWidget);
    await t.ensureVisible(find.byKey(const Key('recolher-IPs em conflito')));
    await t.pump();
    await t.tap(find.byKey(const Key('recolher-IPs em conflito')));
    await t.pump();
    expect(find.text('192.168.88.77'), findsOneWidget);
    expect(find.textContaining('00:00:00:00:00:0a'), findsOneWidget);
    expect(find.textContaining('aa:bb:cc:01:02:03 · Hikvision'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('alerta: tempos, "Vi" reconhece e ninguém viu fica em destaque', (t) async {
    final reqs = await _show(t);
    expect(find.textContaining('contatou botnet em 203.0.113.9'), findsOneWidget);
    expect(find.textContaining('mediana até reconhecer 20 min · até encerrar 1 h 30 min · 1 sem ninguém ver'), findsOneWidget);
    expect(find.text('ninguém viu ainda'), findsOneWidget);
    await _rolar(t, find.text('Vi'));
    await t.tap(find.text('Vi'));
    await _settle(t);
    expect(reqs.any((r) => r.method == 'POST' && r.url.path == '/api/firewalls/f1/alertas/a1/reconhecer'), isTrue);
    expect(find.textContaining('visto por ana'), findsOneWidget);
    expect(find.text('Vi'), findsNothing);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('alerta: assumir pelo menu', (t) async {
    final reqs = await _show(t);
    await _rolar(t, find.byTooltip('Ações do alerta'));
    await t.tap(find.byTooltip('Ações do alerta'));
    await _settle(t);
    await t.tap(find.text('Assumir'));
    await _settle(t);
    final put = reqs.lastWhere((r) => r.method == 'PUT');
    expect(put.url.path, '/api/firewalls/f1/alertas/a1/responsavel');
    expect(jsonDecode(put.body), {'assumir': true});
    expect(find.textContaining('com ana'), findsOneWidget); // sem usuário logado no teste: mostra o nome
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('alerta: encerrar com "Outro" exige nota', (t) async {
    final reqs = await _show(t);
    await _rolar(t, find.byTooltip('Ações do alerta'));
    await t.tap(find.byTooltip('Ações do alerta'));
    await _settle(t);
    await t.tap(find.text('Encerrar…'));
    await _settle(t);
    await t.tap(find.text('Outro'));
    await t.pump();
    final botao = find.widgetWithText(FilledButton, 'Encerrar');
    expect(t.widget<FilledButton>(botao).onPressed, isNull);
    await t.enterText(find.widgetWithText(TextField, 'Nota (obrigatória)'), 'teste do técnico');
    await t.pump();
    await t.tap(botao);
    await _settle(t);
    final post = reqs.lastWhere((r) => r.method == 'POST');
    expect(post.url.path, '/api/firewalls/f1/alertas/a1/encerrar');
    expect(jsonDecode(post.body), {'motivo': 'outro', 'nota': 'teste do técnico'});
    expect(find.textContaining('contatou botnet em 203.0.113.9'), findsNothing);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('alerta: aba Encerrados mostra quem encerrou e o motivo', (t) async {
    await _show(t, tema: Brightness.dark);
    await _rolar(t, find.text('Encerrados'));
    await t.tap(find.text('Encerrados'));
    await _settle(t);
    expect(find.textContaining('encerrado por bia'), findsOneWidget);
    expect(find.textContaining('Falso positivo'), findsOneWidget);
    expect(find.byTooltip('Anotar'), findsOneWidget);
    expect(t.takeException(), isNull);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('tipo do aparelho e filtro por tipo', (t) async {
    await _show(t);
    await _rolar(t, find.byKey(const Key('apelidar-aa:bb:cc:01:02:03')));
    expect(find.text('Câmera'), findsWidgets);
    expect(find.byTooltip('Celular ou notebook pessoal: o aparelho troca o MAC em cada rede'), findsOneWidget);
    await t.tap(find.byKey(const Key('filtro-tipo-MAC aleatório')));
    await _settle(t);
    expect(find.text('MAC aleatório · 192.168.10.235'), findsOneWidget);
    expect(find.text('Hikvision · 192.168.88.52'), findsNothing);
    await t.tap(find.byKey(const Key('filtro-tipo-Câmeras')));
    await _settle(t);
    expect(find.text('MAC aleatório · 192.168.10.235'), findsNothing);
    expect(find.text('Hikvision · 192.168.88.52'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('apelido salva por PUT', (t) async {
    final reqs = await _show(t);
    await _rolar(t, find.byKey(const Key('apelidar-aa:bb:cc:01:02:03')));
    await t.tap(find.byKey(const Key('apelidar-aa:bb:cc:01:02:03')));
    await _settle(t);
    await t.enterText(find.widgetWithText(TextField, 'Apelido'), 'DVR recepção');
    await t.tap(find.text('Salvar'));
    await _settle(t);
    final put = reqs.firstWhere((r) => r.method == 'PUT');
    expect(put.url.path, '/api/firewalls/f1/aparelhos/aa:bb:cc:01:02:03');
    expect(jsonDecode(put.body), {'apelido': 'DVR recepção'});
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('editar manda a porta da API', (t) async {
    final reqs = await _show(t);
    await t.tap(find.text('Editar'));
    await _settle(t);
    final porta = find.widgetWithText(TextField, 'Porta HTTPS da gerência');
    expect(t.widget<TextField>(porta).controller!.text, '443');
    await t.enterText(porta, '10075');
    await t.tap(find.text('Salvar'));
    await _settle(t);
    final put = reqs.firstWhere((r) => r.method == 'PUT');
    expect(jsonDecode(put.body)['api_porta'], 10075);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('api indisponível', (t) async {
    await _show(t, fws: [_fw(api: 'Login recusado')]);
    expect(find.text('API indisponível: Login recusado'), findsOneWidget);
    expect(find.text('CPU 35%'), findsOneWidget); // o resto carrega
    expect(find.textContaining('joao'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('mudo em vermelho', (t) async {
    await _show(t, fws: [_fw(ultimo: const Duration(minutes: 45))]);
    expect(find.text('sem eventos há 45 min'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('interfaces no desenho de portas; a mais usada abre com o gráfico de banda', (t) async {
    await _show(t);
    await _rolar(t, find.byKey(const Key('porta-X1')));
    expect(find.byKey(const Key('porta-X2')), findsOneWidget);
    expect(find.text('Interface X1'), findsOneWidget);
    expect(find.text('↓ Recebido'), findsOneWidget); // legenda do gráfico
    await t.tap(find.byKey(const Key('porta-X2')));
    await t.pump();
    expect(find.text('Interface X2'), findsOneWidget);
    expect(find.text('Sem leitura de banda nesta interface.'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('novo, túnel, banda e licença aparecem', (t) async {
    await _show(t, fws: [_fw(api: 'ok')]);
    await _rolar(t, find.text('novo'));
    expect(find.text('novo'), findsOneWidget);
    expect(find.textContaining('198.51.100.7'), findsOneWidget);
    expect(find.textContaining('8,0 Mbps'), findsOneWidget);
    expect(find.text('↓ 1,4 MB · ↑ 594,2 KB'), findsOneWidget); // tráfego do túnel
    expect(find.textContaining('Gateway Anti-Virus'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('dois temas sem overflow', (t) async {
    for (final b in [Brightness.light, Brightness.dark]) {
      await _show(t, tema: b);
      await _rolar(t, find.textContaining('Botnet Filter')); // até o último cartão
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox());
    }
  });
}
