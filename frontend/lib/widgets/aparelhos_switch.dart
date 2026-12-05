import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'barra_carregamento.dart';
import 'common.dart';
import 'paginador.dart';

const ressalvaIpsLivres = 'Aparelho desligado com IP fixo não aparece: livre quer dizer sem uso visto';

/// Aparelhos ligados ao switch (lote 5a): achar a porta, ver o link, a faixa livre e o IP repetido.
class AparelhosSwitchCard extends StatefulWidget {
  const AparelhosSwitchCard({super.key, required this.api, required this.id});
  final ApiClient api;
  final String id;

  @override
  State<AparelhosSwitchCard> createState() => _AparelhosSwitchCardState();
}

class _AparelhosSwitchCardState extends State<AparelhosSwitchCard> with Carrega<AparelhosSwitchCard, AparelhosSwitch> {
  String _filtro = '';

  @override
  Future<AparelhosSwitch> buscar() => widget.api.aparelhosSwitch(widget.id);

  static String _norm(String? s) => (s ?? '').toLowerCase().replaceAll(':', '');

  bool _casa(AparelhoSwitch a) {
    final f = _norm(_filtro.trim());
    return f.isEmpty || [a.ip, a.mac, a.nome].any((c) => _norm(c).contains(f));
  }

  Widget _linha(TradeTokens t, AparelhoSwitch a) {
    final cor = a.presente ? t.fgPrimary : t.fgSecondary;
    final num = TradeType.bodyMd.copyWith(color: cor, fontFeatures: const [FontFeature.tabularFigures()]);
    final link = a.linkUp == true
        ? (a.velocidade != null ? '${a.velocidade} Mb' : 'com link')
        : 'sem link${a.linkDesde != null ? ' há ${relativo(a.linkDesde)}' : ''}';
    final detalhes = [
      a.mac,
      if (a.fabricante != null) a.fabricante!,
      if (a.linkUp != null) link,
      if (a.portaAnterior != null) 'era a porta ${a.portaAnterior}',
      if (!a.presente) 'visto há ${relativo(a.vistoUltimo)}',
    ];
    return Padding(
      padding: EdgeInsets.symmetric(vertical: t.space2),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          SizedBox(width: t.space16 * 2, child: Text(a.ip ?? '—', style: num)),
          Expanded(child: Text(a.nome ?? '', style: TradeType.bodyMd.copyWith(color: cor), overflow: TextOverflow.ellipsis)),
          Text('porta ${a.porta}', style: num),
          SizedBox(width: t.space2),
          Icon(Icons.circle, size: 10, color: a.linkUp == true ? t.positive : t.fgSecondary,
              semanticLabel: a.linkUp == true ? 'com link' : 'sem link'),
        ]),
        Text(detalhes.join(' · '),
            style: TradeType.bodySm.copyWith(color: t.fgSecondary, fontFeatures: const [FontFeature.tabularFigures()])),
      ]),
    );
  }

  Widget _faixaLivre(TradeTokens t, AparelhosSwitch d) {
    final sec = TradeType.bodySm.copyWith(color: t.fgSecondary);
    final num = TradeType.bodyMd.copyWith(color: t.fgPrimary, fontFeatures: const [FontFeature.tabularFigures()]);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      eyebrow('Faixa livre', cor: t.fgSecondary),
      SizedBox(height: t.space2),
      Text(d.portasLivres.isEmpty ? 'Portas: nenhuma livre' : 'Portas: ${d.portasLivres.join(', ')}', style: num),
      SizedBox(height: t.space1),
      if (d.ipsMotivo != null)
        Text('IPs: ${d.ipsMotivo}', style: sec)
      else
        Text(
            d.ipsFaixas.isEmpty
                ? 'IPs: nenhum livre'
                : 'IPs (sem uso visto em 30 dias): ${d.ipsFaixas.map((f) => f.de == f.ate ? '${f.de} (1)' : '${f.de} – ${f.ate} (${f.n})').join(' · ')}',
            style: num),
      Text(ressalvaIpsLivres, style: sec),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = dados;
    final Widget corpo;
    if (d == null) {
      corpo = erro != null
          ? Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative))
          : const BarraCarregamento();
    } else if (!d.lido) {
      corpo = Text('Ainda sem leitura dos aparelhos', style: TradeType.bodyMd.copyWith(color: t.fgSecondary));
    } else {
      final lista = d.aparelhos.where(_casa).toList();
      corpo = Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        for (final r in d.ipsRepetidos)
          Padding(
            padding: EdgeInsets.only(bottom: t.space2),
            child: Text('${r.ip} em uso por ${r.n} aparelhos', style: TradeType.bodyMd.copyWith(color: t.warning)),
          ),
        Row(children: [
          Expanded(
            child: TextField(
              decoration: const InputDecoration(labelText: 'Filtrar por IP, MAC ou nome'),
              onChanged: (v) => setState(() => _filtro = v),
            ),
          ),
          SizedBox(width: t.space4),
          Text('${lista.length} aparelhos',
              style: TradeType.bodySm.copyWith(color: t.fgSecondary, fontFeatures: const [FontFeature.tabularFigures()])),
        ]),
        SizedBox(height: t.space2),
        Paginado(key: ValueKey(_filtro), itens: [for (final a in lista) _linha(t, a)]),
        for (final u in d.uplinks)
          Padding(
            padding: EdgeInsets.only(top: t.space2),
            child: Text('↳ porta ${u.porta}: outro switch (${u.n} aparelhos)',
                style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
          ),
        SizedBox(height: t.space4),
        _faixaLivre(t, d),
      ]);
    }
    return TradeCard(titulo: 'Aparelhos', child: corpo);
  }
}
