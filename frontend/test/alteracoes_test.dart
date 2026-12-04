import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';

import 'abrir_cards.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/api/client.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/alteracoes.dart';

http.Response _json(Object o, [int code = 200]) =>
    http.Response(jsonEncode(o), code, headers: {'content-type': 'application/json; charset=utf-8'});

const _semRw = "Para alterar esta MK pelo NodeBeat, aplique o script 'permitir alterações' da página Preparar MK e preencha a senha no cadastro.";
const _peers = {
  'via': 'publico',
  'peers': [
    {'id': '*1', 'nome': 'sede', 'endereco': '203.0.113.5', 'desativado': false, 'comentario': null, 'por_dominio': false},
    {'id': '*2', 'nome': 'lb', 'endereco': 'vpn.exemplo.test', 'desativado': false, 'comentario': null, 'por_dominio': true},
  ],
};
Map<String, dynamic> _regra(String nome, {String porta = '8080', String origem = 'nodebeat', bool aberta = true,
        bool bloqueada = false, bool limitada = false, bool ativa = true, String? soDe}) =>
    {'ids': ['*$porta'], 'impressao': ['tcp|$porta|192.168.88.10|80'], 'protocolos': ['tcp'], 'porta_externa': porta,
      'destino': '192.168.88.10', 'porta_interna': '80', 'origem': origem, 'nome': nome, 'so_de': soDe, 'lista': null,
      'aberta': aberta, 'ativa': ativa, 'bloqueada': bloqueada, 'limitada': limitada};
final _lib = {
  'via': 'tunel',
  'regras': [
    _regra('camera'),
    _regra('DVR recepcao', porta: '8000', origem: 'mk'),
    _regra('RDP', porta: '3389', origem: 'mk', aberta: false, ativa: false, bloqueada: true),
  ],
  'servicos': [{'nome': 'winbox', 'porta': 8291, 'ativo': true, 'aberto': true}],
};

Future<void> _mostra(WidgetTester t, Widget Function(ApiClient) w, Brightness b, MockClientHandler h) async {
  t.view.physicalSize = const Size(1200, 1600);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  await t.pumpWidget(MaterialApp(theme: tradeTheme(b), home: Scaffold(body: SingleChildScrollView(child: w(ApiClient(client: MockClient(h)))))));
  await t.pumpAndSettle();
  await abrirCards(t);
}

Future<void> _toque(WidgetTester t, Finder f) async {
  await t.ensureVisible(f);
  await t.tap(f);
  await t.pumpAndSettle();
}

void main() {
  for (final b in [Brightness.light, Brightness.dark]) {
    group('$b', () {
      testWidgets('sem temRw: aviso e botões desabilitados', (t) async {
        await _mostra(t, (a) => Column(children: [
              IpsecCard(api: a, id: 'x', temRw: false, ipsSede: const []),
              PortasMkCard(api: a, id: 'x', temRw: false),
            ]), b, (r) async => _json({}));
        expect(find.text(_semRw), findsNWidgets(2));
        expect(t.widget<OutlinedButton>(find.widgetWithText(OutlinedButton, 'Carregar peers')).onPressed, isNull);
        expect(t.widget<FilledButton>(find.widgetWithText(FilledButton, 'Liberar porta')).onPressed, isNull);
      });

      testWidgets('IPsec: lista, troca o peer e mostra o caminho', (t) async {
        final puts = <http.Request>[];
        await _mostra(t, (a) => IpsecCard(api: a, id: 'x', temRw: true, ipsSede: const ['8.8.4.4']), b, (r) async {
          if (r.method == 'PUT') {
            puts.add(r);
            return _json({'antigo': '203.0.113.5', 'novo': '8.8.4.4', 'confirmado': true, 'policies_erro': [], 'via': 'publico'});
          }
          return _json(_peers);
        });
        await _toque(t, find.text('Carregar peers'));
        expect(find.text('pelo domínio: sobe sozinho pelo load balance'), findsOneWidget);
        expect(find.text('Trocar peer'), findsNWidgets(2));
        for (final bt in find.widgetWithText(OutlinedButton, 'Trocar peer').evaluate()) {
          expect((bt.widget as OutlinedButton).onPressed, isNotNull);
        }
        await _toque(t, find.text('Trocar peer').last);
        expect(find.textContaining('trocar para IP fixo tira isso'), findsOneWidget);
        await _toque(t, find.text('Cancelar'));
        await _toque(t, find.text('Trocar peer').first);
        expect(find.textContaining('trocar para IP fixo tira isso'), findsNothing);
        await _toque(t, find.widgetWithText(ActionChip, '8.8.4.4'));
        expect(find.text('Atual: 203.0.113.5 → Novo: 8.8.4.4'), findsOneWidget);
        await _toque(t, find.widgetWithText(FilledButton, 'Trocar'));
        expect(jsonDecode(puts.single.body), {'endereco': '8.8.4.4'});
        expect(puts.single.url.path, '/api/mks/x/ipsec/peers/*1');
        expect(find.textContaining('pelo IP público'), findsOneWidget);
      });

      testWidgets('IPsec: não confirmado e policy com erro', (t) async {
        await _mostra(t, (a) => IpsecCard(api: a, id: 'x', temRw: true, ipsSede: const []), b, (r) async {
          if (r.method == 'PUT') {
            return _json({'antigo': 'a', 'novo': 'b', 'confirmado': false, 'policies_erro': ['*9'], 'via': 'tunel'});
          }
          return _json(_peers);
        });
        await _toque(t, find.text('Carregar peers'));
        await _toque(t, find.text('Trocar peer').first);
        await t.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)), '8.8.4.4');
        await t.pump();
        await _toque(t, find.widgetWithText(FilledButton, 'Trocar'));
        expect(find.textContaining('Enviado; não deu para confirmar'), findsOneWidget);
        expect(find.textContaining('policy *9 não foi atualizada'), findsOneWidget);
        final cor = t.widget<Text>(find.textContaining('Enviado; não deu para confirmar')).style!.color;
        expect(cor, tokensOf(t.element(find.byType(IpsecCard))).warning);
      });

      testWidgets('IPsec: diálogo recusa IP não público e o atual, sem fechar', (t) async {
        await _mostra(t, (a) => IpsecCard(api: a, id: 'x', temRw: true, ipsSede: const []), b, (r) async => _json(_peers));
        await _toque(t, find.text('Carregar peers'));
        await _toque(t, find.text('Trocar peer').first);
        final campo = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
        FilledButton trocar() => t.widget<FilledButton>(find.widgetWithText(FilledButton, 'Trocar'));
        for (final ruim in ['192.168.88.1', '10.8.0.2', '100.64.0.1', '127.0.0.1', '192.0.2.1', '203.0.113.9', '8.8.4']) {
          await t.enterText(campo, ruim);
          await t.pump();
          expect(trocar().onPressed, isNull, reason: ruim);
        }
        expect(find.text('Use um IPv4 público'), findsOneWidget);
        await t.enterText(campo, '203.0.113.5');
        await t.pump();
        expect(trocar().onPressed, isNull);
        await t.enterText(campo, '8.8.4.4');
        await t.pump();
        expect(trocar().onPressed, isNotNull);
        expect(find.byType(AlertDialog), findsOneWidget);
      });

      testWidgets('Portas: diálogo valida portas, IP privado e descrição antes de enviar', (t) async {
        await _mostra(t, (a) => PortasMkCard(api: a, id: 'x', temRw: true), b,
            (r) async => _json(r.url.path.endsWith('/ips') ? [] : _lib));
        await _toque(t, find.text('Liberar porta'));
        final campos = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
        FilledButton liberar() => t.widget<FilledButton>(find.widgetWithText(FilledButton, 'Liberar'));
        Future<void> preenche(String ext, String ip, String desc) async {
          await t.enterText(campos.at(0), ext);
          await t.enterText(campos.at(1), ip);
          await t.enterText(campos.at(3), desc);
          await t.pump();
        }
        expect(find.text('sem acentos'), findsOneWidget);
        expect(t.widget<TextField>(campos.at(3)).maxLength, 40);
        await preenche('70000', '192.168.88.20', 'camera');
        expect(liberar().onPressed, isNull);
        await preenche('8081', '8.8.4.4', 'camera');
        expect(liberar().onPressed, isNull);
        expect(find.text('Use um IPv4 privado'), findsOneWidget);
        await preenche('8081', '192.168.88.20', 'câmera');
        expect(liberar().onPressed, isNull);
        await preenche('8081', '192.168.88.20', 'a"b');
        expect(liberar().onPressed, isNull);
        await preenche('8081', '192.168.88.20', 'camera_1.b-2');
        expect(liberar().onPressed, isNotNull);
      });

      testWidgets('Portas: 422 por campo mostra a mensagem do servidor', (t) async {
        await _mostra(t, (a) => PortasMkCard(api: a, id: 'x', temRw: true), b, (r) async {
          if (r.method == 'POST') {
            return _json({'detail': [{'loc': ['body', 'descricao'], 'msg': 'Descrição inválida'}]}, 422);
          }
          return _json(r.url.path.endsWith('/ips') ? [] : _lib);
        });
        await _toque(t, find.text('Liberar porta'));
        final campos = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
        await t.enterText(campos.at(0), '8081');
        await t.enterText(campos.at(1), '192.168.88.20');
        await t.enterText(campos.at(3), 'camera');
        await t.pump();
        await _toque(t, find.widgetWithText(FilledButton, 'Liberar'));
        expect(find.text('Descrição inválida'), findsOneWidget);
        expect(find.text('Requisição inválida'), findsNothing);
      });

      testWidgets('Portas: libera, mostra WAN e avisos; 422 mostra o detalhe', (t) async {
        final posts = <http.Request>[];
        var falha = false;
        await _mostra(t, (a) => PortasMkCard(api: a, id: 'x', temRw: true), b, (r) async {
          if (r.url.path.endsWith('/ips')) {
            return _json([{'ip': '192.168.88.20', 'mac': null, 'host_name': null, 'fixo': false, 'ultimo_visto': null, 'em_uso': true}]);
          }
          if (r.method == 'POST') {
            posts.add(r);
            return falha
                ? _json({'detail': 'Porta 8291 reservada'}, 422)
                : _json({'wan': 'ether1', 'via': 'tunel', 'avisos': ['cuidado']});
          }
          return _json(_lib);
        });
        expect(find.text('8080 → camera'), findsOneWidget);
        await _toque(t, find.text('Liberar porta'));
        final campos = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
        await t.enterText(campos.at(0), '8081');
        await _toque(t, find.widgetWithText(ActionChip, '192.168.88.20'));
        await t.enterText(campos.at(3), 'impressora');
        await t.pump();
        await _toque(t, find.widgetWithText(FilledButton, 'Liberar'));
        expect(jsonDecode(posts.single.body), {
          'protocolo': 'tcp', 'porta_externa': 8081, 'ip_interno': '192.168.88.20', 'porta_interna': 8081, 'descricao': 'impressora',
        });
        expect(find.textContaining('ether1'), findsWidgets);
        expect(find.textContaining('cuidado'), findsOneWidget);
        expect(find.textContaining('pelo túnel'), findsOneWidget);

        falha = true;
        await _toque(t, find.text('Liberar porta'));
        await t.enterText(campos.at(0), '8291');
        await t.enterText(campos.at(1), '192.168.88.20');
        await t.enterText(campos.at(3), 'x');
        await t.pump();
        await _toque(t, find.widgetWithText(FilledButton, 'Liberar'));
        expect(find.text('Porta 8291 reservada'), findsOneWidget);
      });

      testWidgets('Portas: remover pede confirmação e faz DELETE com a descrição', (t) async {
        final dels = <http.Request>[];
        await _mostra(t, (a) => PortasMkCard(api: a, id: 'x', temRw: true), b, (r) async {
          if (r.method == 'DELETE') {
            dels.add(r);
            return _json({});
          }
          return _json(_lib);
        });
        await _toque(t, find.byTooltip('Ações de 8080 → camera'));
        await _toque(t, find.text('Remover').last);
        expect(dels, isEmpty);
        await _toque(t, find.widgetWithText(FilledButton, 'Remover'));
        expect(dels.single.url.queryParameters['descricao'], 'camera');
      });
    });
  
    group('$b card único', () {
      Future<List<http.Request>> abre(WidgetTester t, {Map<String, dynamic>? dados}) async {
        final posts = <http.Request>[];
        await _mostra(t, (a) => PortasMkCard(api: a, id: 'x', temRw: true), b, (r) async {
          if (r.method == 'POST') {
            posts.add(r);
            return _json({'regras': 1, 'via': 'tunel'});
          }
          return _json(r.url.path.endsWith('/ips') ? [] : dados ?? _lib);
        });
        return posts;
      }

      testWidgets('lista enxuta: origem, estado, acesso e filtros com contagem', (t) async {
        await abre(t);
        expect(find.text('8000 → DVR recepcao'), findsOneWidget);
        expect(find.text('da MK'), findsNWidgets(2));
        expect(find.text('bloqueada'), findsOneWidget);
        expect(find.textContaining('aberta para todos'), findsNWidgets(2));
        expect(find.text('Desfazer'), findsOneWidget); // só na bloqueada
        await _toque(t, find.text('Bloqueadas · 1'));
        expect(find.text('3389 → RDP'), findsOneWidget);
        expect(find.text('8080 → camera'), findsNothing);
        await _toque(t, find.text('NodeBeat · 1'));
        expect(find.text('8080 → camera'), findsOneWidget);
      });

      testWidgets('bloquear pede confirmação e manda ids e impressão; desfazer em 1 clique', (t) async {
        final posts = await abre(t);
        await _toque(t, find.byTooltip('Ações de 8000 → DVR recepcao'));
        await _toque(t, find.text('Bloquear').last);
        expect(posts, isEmpty);
        await _toque(t, find.widgetWithText(FilledButton, 'Bloquear'));
        expect(jsonDecode(posts.single.body), {'acao': 'bloquear', 'ids': ['*8000'], 'impressao': ['tcp|8000|192.168.88.10|80']});
        expect(find.textContaining('bloqueada pelo túnel'), findsOneWidget);
        await _toque(t, find.text('Desfazer'));
        expect(jsonDecode(posts.last.body)['acao'], 'desbloquear');
        expect(posts.last.url.path, '/api/mks/x/portas/acao');
      });

      testWidgets('limitar só aceita IP público e manda o IP', (t) async {
        final posts = await abre(t);
        await _toque(t, find.byTooltip('Ações de 8000 → DVR recepcao'));
        await _toque(t, find.text('Limitar a um IP').last);
        final campo = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
        FilledButton limitar() => t.widget<FilledButton>(find.widgetWithText(FilledButton, 'Limitar'));
        await t.enterText(campo, '192.168.1.9');
        await t.pump();
        expect(limitar().onPressed, isNull);
        await t.enterText(campo, '200.1.2.3');
        await t.pump();
        await _toque(t, find.widgetWithText(FilledButton, 'Limitar'));
        expect(jsonDecode(posts.single.body), {'acao': 'limitar', 'ids': ['*8000'], 'impressao': ['tcp|8000|192.168.88.10|80'],
          'ip': '200.1.2.3'});
      });

      testWidgets('regra do NodeBeat não tem "Limitar"; da MK não tem "Remover"', (t) async {
        await abre(t);
        await _toque(t, find.byTooltip('Ações de 8080 → camera'));
        expect(find.text('Limitar a um IP'), findsNothing);
        expect(find.text('Remover'), findsOneWidget);
        await t.tapAt(Offset.zero);
        await t.pumpAndSettle();
        await _toque(t, find.byTooltip('Ações de 8000 → DVR recepcao'));
        expect(find.text('Remover'), findsNothing);
      });

      testWidgets('liberar com "só deste IP" manda so_de; IP privado não deixa', (t) async {
        final posts = await abre(t);
        await _toque(t, find.text('Liberar porta'));
        final campos = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
        await t.enterText(campos.at(0), '8081');
        await t.enterText(campos.at(1), '192.168.88.20');
        await t.enterText(campos.at(3), 'dvr');
        await t.enterText(campos.at(4), '10.0.0.1');
        await t.pump();
        expect(t.widget<FilledButton>(find.widgetWithText(FilledButton, 'Liberar')).onPressed, isNull);
        await t.enterText(campos.at(4), '200.1.2.3');
        await t.pump();
        await _toque(t, find.widgetWithText(FilledButton, 'Liberar'));
        expect(jsonDecode(posts.single.body)['so_de'], '200.1.2.3');
      });

      testWidgets('mais de 10 regras: paginador', (t) async {
        await abre(t, dados: {'via': 'tunel', 'regras': [for (var i = 1; i <= 23; i++) _regra('r$i', porta: '${8000 + i}')],
          'servicos': []});
        expect(find.text('8001 → r1'), findsOneWidget);
        expect(find.text('8011 → r11'), findsNothing);
        expect(find.textContaining('1–10 de 23'), findsOneWidget);
      });
    });
  
    group('$b revisão', () {
      testWidgets('desfazer limitação pede confirmação (reabre a porta para todos)', (t) async {
        final posts = <http.Request>[];
        await _mostra(t, (a) => PortasMkCard(api: a, id: 'x', temRw: true), b, (r) async {
          if (r.method == 'POST') {
            posts.add(r);
            return _json({'regras': 1, 'via': 'tunel'});
          }
          return _json({'via': 'tunel', 'servicos': [], 'regras': [
            _regra('Monit', porta: '37777', origem: 'mk', aberta: false, limitada: true, soDe: '200.1.2.3')]});
        });
        await _toque(t, find.text('Desfazer'));
        expect(posts, isEmpty);
        await _toque(t, find.widgetWithText(FilledButton, 'Abrir para todos'));
        expect(jsonDecode(posts.single.body)['acao'], 'deslimitar');
      });

      testWidgets('ação que falha relê a MK (a regra pode ter ficado pela metade)', (t) async {
        var leituras = 0;
        await _mostra(t, (a) => PortasMkCard(api: a, id: 'x', temRw: true), b, (r) async {
          if (r.method == 'POST') return _json({'detalhe': 'Conexão caiu'}, 502);
          leituras++;
          return _json(_lib);
        });
        final antes = leituras;
        await _toque(t, find.byTooltip('Ações de 8000 → DVR recepcao'));
        await _toque(t, find.text('Bloquear').last);
        await _toque(t, find.widgetWithText(FilledButton, 'Bloquear'));
        expect(find.text('Conexão caiu'), findsOneWidget);
        expect(leituras, antes + 1);
      });
    });
  }
}
