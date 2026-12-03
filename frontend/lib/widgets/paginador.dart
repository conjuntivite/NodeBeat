import 'dart:math';

import 'package:material_ui/material_ui.dart';

import '../theme/theme.dart';
import '../theme/tokens.g.dart';

/// Linhas de um card em páginas de [porPagina]; com poucas linhas, mostra tudo sem controles.
/// A lista pode encolher na atualização automática: a página volta para a última que existe.
class Paginado extends StatefulWidget {
  const Paginado({super.key, required this.itens, this.porPagina = 15});
  final List<Widget> itens;
  final int porPagina;

  @override
  State<Paginado> createState() => _PaginadoState();
}

class _PaginadoState extends State<Paginado> {
  int _pagina = 0;

  @override
  Widget build(BuildContext context) {
    final n = widget.itens.length, por = widget.porPagina;
    if (n <= por) return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: widget.itens);
    final t = tokensOf(context);
    final ultima = (n - 1) ~/ por;
    final p = min(_pagina, ultima);
    final ini = p * por, fim = min(ini + por, n);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      ...widget.itens.sublist(ini, fim),
      SizedBox(height: t.space2),
      Row(mainAxisAlignment: MainAxisAlignment.end, children: [
        Text('${ini + 1}–$fim de $n', style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgSecondary)),
        SizedBox(width: t.space2),
        IconButton(
          tooltip: 'Página anterior',
          icon: const Icon(Icons.chevron_left, size: 20),
          onPressed: p == 0 ? null : () => setState(() => _pagina = p - 1),
        ),
        IconButton(
          tooltip: 'Próxima página',
          icon: const Icon(Icons.chevron_right, size: 20),
          onPressed: p == ultima ? null : () => setState(() => _pagina = p + 1),
        ),
      ]),
    ]);
  }
}
