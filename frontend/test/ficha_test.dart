import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/theme/theme.dart';
import 'package:nodebeat/widgets/ficha.dart';

Widget _app(Widget w, [Brightness b = Brightness.light]) =>
    MaterialApp(theme: tradeTheme(b), home: Scaffold(body: SizedBox(width: 320, child: w)));

void main() {
  testWidgets('MK: selo do RouterOS com a versão nova e do firmware', (t) async {
    await t.pumpWidget(_app(FichaEquipamento(itens: fichaMk({
      'modelo': 'RB4011iGS+', 'serie': 'HF1', 'routeros': '7.24.2', 'atualizacao': '7.25.2',
      'firmware': '7.24.2', 'firmware_novo': true,
    }))));
    expect(find.text('RB4011iGS+'), findsOneWidget);
    expect(find.text('RouterOS: atualização disponível · 7.25.2'), findsOneWidget);
    expect(find.text('Firmware: atualização disponível'), findsOneWidget);
    expect(t.takeException(), isNull);
  });

  testWidgets('MK: avisos de atualização ficam no fim, abaixo de todos os itens', (t) async {
    await t.pumpWidget(_app(FichaEquipamento(itens: fichaMk({
      'modelo': 'RB4011iGS+', 'serie': 'HF1', 'routeros': '7.24.2', 'atualizacao': '7.25.2', 'firmware': '7.24.2',
    }))));
    final serie = t.getBottomLeft(find.text('HF1')).dy;
    expect(t.getTopLeft(find.text('RouterOS: atualização disponível · 7.25.2')).dy, greaterThan(serie));
    // valores alinhados: o 7.24.2 do RouterOS termina na mesma borda que o modelo
    expect(t.getTopRight(find.text('7.24.2').first).dx, t.getTopRight(find.text('RB4011iGS+')).dx);
  });

  testWidgets('recolhida: só os avisos de atualização', (t) async {
    await t.pumpWidget(_app(FichaEquipamento(recolhida: true, itens: fichaMk({
      'modelo': 'RB4011iGS+', 'routeros': '7.24.2', 'atualizacao': '7.25.2',
    }))));
    expect(find.text('RB4011iGS+'), findsNothing);
    expect(find.text('RouterOS: atualização disponível · 7.25.2'), findsOneWidget);
  });

  testWidgets('sem atualização: nenhum selo; item vazio some', (t) async {
    await t.pumpWidget(_app(FichaEquipamento(itens: fichaMk({
      'modelo': 'CHR', 'serie': null, 'routeros': '7.25.2', 'atualizacao': null, 'firmware': null, 'firmware_novo': false,
    }))));
    expect(find.textContaining('atualização'), findsNothing);
    expect(find.text('Série'), findsNothing);
    expect(find.text('Firmware'), findsNothing);
    expect(find.text('CHR'), findsOneWidget);
  });

  testWidgets('sem ficha não desenha nada', (t) async {
    await t.pumpWidget(_app(FichaEquipamento(itens: fichaMk(null))));
    expect(find.byType(Text), findsNothing);
  });

  testWidgets('firewall em linha e switch UniFi com selo, nos dois temas', (t) async {
    for (final b in [Brightness.light, Brightness.dark]) {
      await t.pumpWidget(_app(Column(children: [
        FichaEquipamento(emLinha: true, itens: fichaFirewall({'fabricante': 'SonicWall', 'modelo': 'TZ 370', 'firmware': 'SonicOS 7.3.4'})),
        FichaEquipamento(emLinha: true, itens: fichaSwitch({'fabricante': 'Ubiquiti', 'modelo': 'US48PRO', 'firmware': '7.6.11', 'atualizacao': true})),
        FichaEquipamento(emLinha: true, itens: fichaSwitch({'fabricante': 'Dell', 'modelo': 'N1148T-ON', 'firmware': '6.4.2.8', 'atualizacao': false})),
      ]), b));
      expect(find.text('TZ 370'), findsOneWidget);
      expect(find.text('atualização disponível'), findsOneWidget); // só o UniFi
      expect(t.takeException(), isNull);
    }
  });
}
