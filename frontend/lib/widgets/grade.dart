import 'dart:math';

import 'package:material_ui/material_ui.dart';

import '../theme/theme.dart';

/// Colunas de largura igual que se ajustam à tela (o `auto-fill` do CSS).
/// Com 4 colunas ou mais, cada índice em [largos] ocupa 2 colunas (o card de destaque).
class Grade extends StatelessWidget {
  const Grade({super.key, required this.minLargura, required this.children, this.maxColunas, this.largos = const {}});
  final double minLargura;
  final List<Widget> children;
  final int? maxColunas;
  final Set<int> largos;

  @override
  Widget build(BuildContext context) {
    final gap = tokensOf(context).space4;
    return LayoutBuilder(builder: (_, cs) {
      final w = cs.maxWidth;
      final cabem = max(1, ((w + gap) / (minLargura + gap)).floor());
      var n = min(cabem, maxColunas ?? cabem);
      final esticar = min(n, children.length + largos.length) >= 4;
      n = max(1, min(n, children.length + (esticar ? largos.length : 0)));
      final col = (w - gap * (n - 1)) / n;
      return Wrap(spacing: gap, runSpacing: gap, children: [
        for (var i = 0; i < children.length; i++)
          SizedBox(width: esticar && largos.contains(i) ? 2 * col + gap : col, child: children[i]),
      ]);
    });
  }
}

/// Cards em duas colunas (par à esquerda, ímpar à direita); abaixo de [larguraMin], uma coluna só.
class DuasColunas extends StatelessWidget {
  const DuasColunas({super.key, required this.children, this.larguraMin = 960});
  final List<Widget> children;
  final double larguraMin;

  @override
  Widget build(BuildContext context) {
    final gap = tokensOf(context).space4;
    Widget coluna(Iterable<Widget> ws) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [for (final (i, w) in ws.indexed) ...[if (i > 0) SizedBox(height: gap), w]],
        );
    return LayoutBuilder(builder: (_, cs) {
      if (cs.maxWidth < larguraMin) return coluna(children);
      return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(child: coluna([for (var i = 0; i < children.length; i += 2) children[i]])),
        SizedBox(width: gap),
        Expanded(child: coluna([for (var i = 1; i < children.length; i += 2) children[i]])),
      ]);
    });
  }
}
