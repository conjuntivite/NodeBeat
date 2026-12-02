import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:nodebeat/theme/destaques.dart';
import 'package:nodebeat/theme/tokens.g.dart';

double _contraste(Color a, Color b) {
  final (x, y) = (a.computeLuminance(), b.computeLuminance());
  return (x > y ? x + .05 : y + .05) / (x > y ? y + .05 : x + .05);
}

List<Color> _alertas(TradeTokens t) => [
      t.positive, t.positiveFill, t.positiveBg, t.negative, t.negativeFill, t.negativeBg, //
      t.warning, t.warningFill, t.warningBg,
    ];

void main() {
  test('grafite é o padrão: branco no claro, preto no escuro', () {
    expect(destaques.first.id, 'grafite');
    expect(destaqueAtual.value.id, 'grafite');
    expect(TradeTokens.light.bgPage, const Color(0xFFFFFFFF));
    expect(TradeTokens.dark.bgPage, const Color(0xFF000000));
  });

  test('nenhum destaque mexe nas cores dos alertas nem nos neutros', () {
    for (final d in destaques) {
      for (final (b, base) in [(Brightness.light, TradeTokens.light), (Brightness.dark, TradeTokens.dark)]) {
        final t = d.tokens(b);
        expect(_alertas(t), _alertas(base), reason: '${d.id} ${b.name}');
        expect([t.bgPage, t.bgSurface, t.fgPrimary, t.fgSecondary], [base.bgPage, base.bgSurface, base.fgPrimary, base.fgSecondary],
            reason: '${d.id} ${b.name}');
      }
    }
  });

  test('todo destaque passa 4,5:1 nos dois temas', () {
    for (final d in destaques) {
      for (final b in Brightness.values) {
        final t = d.tokens(b);
        expect(_contraste(t.fgOnBrand, t.bgBrand), greaterThanOrEqualTo(4.5), reason: 'texto sobre a marca ${d.id} ${b.name}');
        expect(_contraste(t.actionPrimaryFg, t.actionPrimary), greaterThanOrEqualTo(4.5), reason: 'botão ${d.id} ${b.name}');
        expect(_contraste(t.brandText, t.bgSurface), greaterThanOrEqualTo(4.5), reason: 'link ${d.id} ${b.name}');
        expect(_contraste(t.info, t.bgSurface), greaterThanOrEqualTo(4.5), reason: 'info ${d.id} ${b.name}');
      }
    }
  });

  test('sem vermelho na lista: se confundiria com os alertas', () {
    expect(destaques.map((d) => d.id), ['grafite', 'ciano', 'indigo', 'violeta']);
    expect(destaquePorId('rubi').id, 'grafite');
    expect(destaquePorId(null).id, 'grafite');
  });
}
