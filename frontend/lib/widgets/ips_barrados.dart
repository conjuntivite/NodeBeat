import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'bandeira.dart';
import 'common.dart';
import 'paginador.dart';
import 'shell.dart';

const _periodos = [24, 168];

/// Selo do comportamento e, embaixo, a ação sugerida em texto secundário.
Widget seloClassificacao(BuildContext context, Classificacao c) {
  final t = tokensOf(context);
  final cor = switch (c.comportamento) {
    'Cliente validado' => t.positive,
    'Mesma porta' => t.info,
    _ => t.negative,
  };
  return Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
    Selo(c.comportamento, cor),
    SizedBox(height: t.space1),
    Text(c.acao, style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
  ]);
}

/// IPs que o SonicWall barrou, com as portas tentadas e a ação sugerida. Busca só quando o card é aberto.
class IpsBarradosCard extends StatefulWidget {
  const IpsBarradosCard({super.key, required this.api, required this.fwId});
  final ApiClient api;
  final String fwId;

  @override
  State<IpsBarradosCard> createState() => _IpsBarradosCardState();
}

class _IpsBarradosCardState extends State<IpsBarradosCard> {
  int _periodo = 0;
  List<Barrado>? _ips;
  String? _erro;
  bool _carregando = false;

  Future<void> _carregar() async {
    setState(() {
      _carregando = true;
      _erro = null;
    });
    try {
      final d = await widget.api.barradosFw(widget.fwId, horas: _periodos[_periodo]);
      if (mounted) setState(() => _ips = d);
    } catch (e) {
      if (mounted) setState(() => _erro = '$e');
    } finally {
      if (mounted) setState(() => _carregando = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final ips = _ips;
    return TradeCard(
      titulo: 'IPs barrados',
      recolhivel: true,
      resumo: [if (ips != null) Selo('${ips.length} IPs', t.fgSecondary)],
      child: Builder(builder: (context) {
        if (ips == null && _erro == null && !_carregando) Future.microtask(_carregar);
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          AbasPilula(
            itens: const ['24 h', '7 dias'],
            valor: _periodo,
            aoMudar: (i) {
              if (i == _periodo) return;
              _periodo = i;
              _carregar();
            },
          ),
          SizedBox(height: t.space4),
          if (_erro != null) Text(_erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
          if (ips == null && _erro == null) const LinearProgressIndicator(),
          if (ips != null && ips.isEmpty)
            Text('Nenhum IP barrado no período.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
          if (ips != null && ips.isNotEmpty) Paginado(itens: [for (final x in ips) _linha(context, t, x)]),
        ]);
      }),
    );
  }

  Widget _linha(BuildContext context, TradeTokens t, Barrado x) {
    final segunda = [
      '${x.n} ${x.n == 1 ? 'tentativa' : 'tentativas'}',
      x.tipos.map((v) => v == 'geoip' ? 'GEO-IP' : v.toUpperCase()).join(', '),
      if (x.portas.isNotEmpty) x.portas.length > 4 ? '${x.portas.length} portas' : x.portas.join(', '),
      'último há ${relativo(x.ultimo)}',
    ].join(' · ');
    return Container(
      padding: EdgeInsets.symmetric(vertical: t.space2),
      decoration: BoxDecoration(border: Border(bottom: BorderSide(color: t.borderSubtle))),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Bandeira(x.pais),
              SizedBox(width: t.space2),
              Flexible(child: Text(x.ip, style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary))),
            ]),
            SizedBox(height: t.space1),
            Text(segunda, style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
          ]),
        ),
        if (x.classificacao != null) ...[SizedBox(width: t.space3), seloClassificacao(context, x.classificacao!)],
      ]),
    );
  }
}
