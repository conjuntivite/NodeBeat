import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';
import 'paginador.dart';

/// Túneis IPsec e WireGuard da MK (lote 5b), do estado lido a cada ciclo.
class TuneisMkCard extends StatelessWidget {
  const TuneisMkCard({super.key, required this.tuneis});
  final List<TunelMk> tuneis;

  static String _detalhe(TunelMk x) => [
        if (x.contatoS != null) '${x.tipo == 'ipsec' ? 'De pé há' : 'Último contato há'} ${formatDuration(x.contatoS!)}',
        if (x.rx != null) '↓ ${bytesCurto(x.rx!)}',
        if (x.tx != null) '↑ ${bytesCurto(x.tx!)}',
      ].join(' · ');

  Widget _linha(TradeTokens t, TunelMk x) {
    final (rotulo, cor) = switch (x.situacao) {
      'de_pe' => ('De pé', t.positive),
      'caido' => ('Caído', t.negative),
      _ => ('Nunca conectou', t.fgSecondary),
    };
    final num = TradeType.bodySm.copyWith(color: t.fgSecondary, fontFeatures: const [FontFeature.tabularFigures()]);
    final detalhe = _detalhe(x);
    return Container(
      padding: EdgeInsets.symmetric(vertical: t.space2),
      decoration: BoxDecoration(border: Border(top: BorderSide(color: t.borderSubtle))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(
            child: Text('${x.tipo == 'ipsec' ? 'IPsec' : 'WireGuard'} · ${x.nome}',
                style: TradeType.bodyMd.copyWith(color: t.fgPrimary), overflow: TextOverflow.ellipsis),
          ),
          Text(rotulo, style: TradeType.label.copyWith(color: cor)),
        ]),
        if (detalhe.isNotEmpty) Text(detalhe, style: num),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (tuneis.isEmpty) return const SizedBox.shrink();
    final t = tokensOf(context);
    final dePe = tuneis.where((x) => x.situacao == 'de_pe').length;
    final caidos = tuneis.where((x) => x.situacao == 'caido').length;
    return TradeCard(
      titulo: 'Túneis',
      resumo: [
        Selo('$dePe de pé', t.positive),
        if (caidos > 0) Selo(caidos == 1 ? '1 caído' : '$caidos caídos', t.negative),
      ],
      child: Paginado(itens: [for (final x in tuneis) _linha(t, x)]),
    );
  }
}
