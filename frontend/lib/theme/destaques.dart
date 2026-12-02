import 'package:material_ui/material_ui.dart';

import 'tokens.g.dart';

/// Cor de destaque que o usuário escolhe (botões, aba ativa, links, foco, barra de carregamento).
/// Só troca a marca: alertas (positive/negative/warning) nunca mudam. Grafite é o padrão e a
/// cor do logo, que não muda com a escolha. Sem vermelho: se confundiria com os alertas.
class Destaque {
  Destaque._(this.id, this.nome, this.amostra, this._claro, this._escuro);
  final String id, nome;
  final Color amostra; // bolinha no seletor
  final TradeTokens _claro, _escuro;

  TradeTokens tokens(Brightness b) => b == Brightness.dark ? _escuro : _claro;
}

// Cada destaque passa 4,5:1 nos dois temas: texto da marca sobre a superfície e texto sobre a marca.
TradeTokens _marca(TradeTokens t,
        {required Color marca, required Color funda, required Color hover, required Color tint, required Color sobre, required Color texto, Color? info, Color? infoBg}) =>
    t.copyWith(
      bgBrand: marca,
      bgBrandDeep: funda,
      brandHover: hover,
      brandTint: tint,
      fgOnBrand: sobre,
      brandText: texto,
      actionPrimary: marca,
      actionPrimaryFg: sobre,
      actionAccent: marca,
      focusRing: texto,
      info: info,
      infoFill: info,
      infoBg: infoBg,
    );

final destaques = <Destaque>[
  Destaque._('grafite', 'Grafite & Aço', const Color(0xFF8A9099), TradeTokens.light, TradeTokens.dark),
  Destaque._(
    'ciano',
    'Ciano Monitor',
    const Color(0xFF22D3EE),
    // o "info" vira índigo: azul-petróleo ficaria igual à marca
    _marca(TradeTokens.light, marca: const Color(0xFF0E7490), funda: const Color(0xFF164E63), hover: const Color(0xFF155E75),
        tint: const Color(0xFFE0F7FA), sobre: const Color(0xFFFFFFFF), texto: const Color(0xFF0E7490),
        info: const Color(0xFF4352C9), infoBg: const Color(0xFFECEFFF)),
    _marca(TradeTokens.dark, marca: const Color(0xFF22D3EE), funda: const Color(0xFFA5F3FC), hover: const Color(0xFF67E8F9),
        tint: const Color(0xFF0A2A30), sobre: const Color(0xFF04141A), texto: const Color(0xFF67E8F9),
        info: const Color(0xFF8EA2FF), infoBg: const Color(0xFF161B3A)),
  ),
  Destaque._(
    'indigo',
    'Índigo NOC',
    const Color(0xFF818CF8),
    _marca(TradeTokens.light, marca: const Color(0xFF4F46E5), funda: const Color(0xFF3730A3), hover: const Color(0xFF4338CA),
        tint: const Color(0xFFEEF0FF), sobre: const Color(0xFFFFFFFF), texto: const Color(0xFF4338CA)),
    _marca(TradeTokens.dark, marca: const Color(0xFF818CF8), funda: const Color(0xFFC7D2FE), hover: const Color(0xFFA5B4FC),
        tint: const Color(0xFF1C1B3A), sobre: const Color(0xFF0B0B1F), texto: const Color(0xFFA5B4FC)),
  ),
  Destaque._(
    'violeta',
    'Violeta Elétrico',
    const Color(0xFF8B5CF6),
    _marca(TradeTokens.light, marca: const Color(0xFF6D28D9), funda: const Color(0xFF4C1D95), hover: const Color(0xFF5B21B6),
        tint: const Color(0xFFF1EAFE), sobre: const Color(0xFFFFFFFF), texto: const Color(0xFF5B21B6)),
    _marca(TradeTokens.dark, marca: const Color(0xFFA78BFA), funda: const Color(0xFFDDD6FE), hover: const Color(0xFFC4B5FD),
        tint: const Color(0xFF24163F), sobre: const Color(0xFF12062B), texto: const Color(0xFFC4B5FD)),
  ),
];

/// Id nulo ou desconhecido (nunca escolheu, ou um destaque que saiu da lista) cai no grafite.
Destaque destaquePorId(String? id) => destaques.firstWhere((d) => d.id == id, orElse: () => destaques.first);

/// Destaque ativo; o app raiz escuta e refaz o tema.
final destaqueAtual = ValueNotifier<Destaque>(destaques.first);
