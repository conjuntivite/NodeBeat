import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';
import 'inventario.dart';

/// Faixas de IP da MK (antes a tela "Faixas de IP"): redes lidas, sobreposições com outras MKs e conferir
/// uma faixa antes de usar (compara com todas as MKs e a sede).
class FaixasMkCard extends StatefulWidget {
  const FaixasMkCard({super.key, required this.api, required this.id, this.acoes});
  final ApiClient api;
  final String id;

  /// Botões no fim do card (ex.: "Criar rede"), quando a tela os oferece.
  final Widget? acoes;

  @override
  State<FaixasMkCard> createState() => _FaixasMkCardState();
}

class _FaixasMkCardState extends State<FaixasMkCard> with Carrega<FaixasMkCard, FaixasData> {
  @override
  Future<FaixasData> buscar() => widget.api.faixas();

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final mk = dados?.mks.where((m) => m.id == widget.id).firstOrNull;
    final sobre = [
      for (final s in dados?.sobreposicoes ?? const <Sobreposicao>[])
        if (mk != null && s.a == mk.nome) '${s.redeA} sobrepõe ${s.b} (${s.redeB})'
        else if (mk != null && s.b == mk.nome) '${s.redeB} sobrepõe ${s.a} (${s.redeA})',
    ];
    final redes = mk?.redes ?? const <FaixaRede>[];
    return TradeCard(
      titulo: 'Faixas de IP',
      recolhivel: true,
      resumo: [
        if (mk != null) Selo('${redes.length} redes', t.fgSecondary),
        if (sobre.isNotEmpty) Selo('${sobre.length} sobrepostas', t.warning),
      ],
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (erro != null) Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
        if (dados != null && redes.isEmpty)
          Text('Sem redes lidas. Use "Atualizar inventário".', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        for (final r in redes)
          Padding(
            padding: EdgeInsets.symmetric(vertical: t.space1),
            child: Row(children: [
              Expanded(child: Text(r.rede, style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary))),
              if (r.interface != null) Text(r.interface!, style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
              if (r.tunel) Padding(padding: EdgeInsets.only(left: t.space2), child: Selo('túnel', t.info)),
            ]),
          ),
        for (final s in sobre)
          Padding(
            padding: EdgeInsets.only(top: t.space2),
            child: Text(s, style: TradeType.bodyMd.copyWith(color: t.warning)),
          ),
        SizedBox(height: t.space4),
        ConferirCampo(label: 'Conferir faixa antes de usar (ex.: 10.30.0.0/24)', conferir: widget.api.conferirFaixa),
        if (widget.acoes != null) ...[SizedBox(height: t.space4), widget.acoes!],
      ]),
    );
  }
}
