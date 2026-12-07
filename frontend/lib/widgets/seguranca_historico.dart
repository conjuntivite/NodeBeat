import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../screens/seguranca.dart' show seloEstado;
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';
import 'graficos.dart';
import 'paginador.dart';

String _ddmm(String dia) => '${dia.substring(8, 10)}/${dia.substring(5, 7)}';

/// Card "Evolução · 30 dias": MKs invadidas e expostas por dia, com alternância para tabela.
class EvolucaoSegurancaCard extends StatefulWidget {
  const EvolucaoSegurancaCard({super.key, required this.api});
  final ApiClient api;

  @override
  State<EvolucaoSegurancaCard> createState() => _EvolucaoSegurancaCardState();
}

class _EvolucaoSegurancaCardState extends State<EvolucaoSegurancaCard> {
  late final _pedido = widget.api.evolucaoSeguranca();
  bool _tabela = false;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    return TradeCard(
      titulo: 'Evolução · 30 dias',
      acoes: [
        TextButton(
          onPressed: () => setState(() => _tabela = !_tabela),
          child: Text(_tabela ? 'Ver como gráfico' : 'Ver como tabela'),
        ),
      ],
      child: FutureBuilder(
        future: _pedido,
        builder: (context, snap) {
          if (snap.hasError) {
            return Text('Não foi possível carregar a evolução.', style: TradeType.bodyMd.copyWith(color: t.negative));
          }
          final dias = snap.data;
          if (dias == null) return const SizedBox(height: 180);
          if (_tabela) return _tabelaDias(context, t, dias);
          return GraficoLinha(series: const ['invadida', 'exposta'], pontos: [
            // meio-dia: o rótulo dd/mm não muda de dia pelo fuso do navegador
            for (final d in dias)
              PontoSerie(DateTime.parse('${d.dia}T12:00:00'), {'invadida': d.invadida, 'exposta': d.exposta}),
          ]);
        },
      ),
    );
  }

  Widget _tabelaDias(BuildContext context, TradeTokens t, List<({String dia, int invadida, int exposta, int ok, int semLeitura})> dias) {
    final cab = TradeType.label.copyWith(color: t.fgSecondary);
    final num = dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary);
    Widget linha(List<Widget> c) => Padding(
          padding: EdgeInsets.symmetric(vertical: t.space1),
          child: Row(children: [for (final w in c) Expanded(child: w)]),
        );
    String n(int v) => '$v';
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      linha([Text('Dia', style: cab), Text('Invadidas', style: cab), Text('Expostas', style: cab),
        Text('OK', style: cab), Text('Sem leitura', style: cab)]),
      Paginado(porPagina: 10, itens: [
        for (final d in dias.reversed)
          linha([Text(_ddmm(d.dia), style: num), Text(n(d.invadida), style: num), Text(n(d.exposta), style: num),
            Text(n(d.ok), style: num), Text(n(d.semLeitura), style: num)]),
      ]),
    ]);
  }
}

/// Card "Linha do tempo" de uma MK: cada mudança de estado ou de achados, da mais nova para a mais velha.
class LinhaDoTempoCard extends StatefulWidget {
  const LinhaDoTempoCard({super.key, required this.api, required this.id});
  final ApiClient api;
  final String id;

  @override
  State<LinhaDoTempoCard> createState() => _LinhaDoTempoCardState();
}

class _LinhaDoTempoCardState extends State<LinhaDoTempoCard> {
  late final _pedido = widget.api.linhaDoTempo(widget.id);

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final fraco = TradeType.bodySm.copyWith(color: t.fgSecondary);
    return TradeCard(
      titulo: 'Linha do tempo',
      child: FutureBuilder(
        future: _pedido,
        builder: (context, snap) {
          if (snap.hasError) {
            return Text('Não foi possível carregar a linha do tempo.', style: TradeType.bodyMd.copyWith(color: t.negative));
          }
          final linhas = snap.data;
          if (linhas == null) return const SizedBox.shrink();
          if (linhas.isEmpty) return Text('Nenhuma mudança registrada ainda.', style: fraco);
          return Paginado(itens: [
            for (var i = 0; i < linhas.length; i++)
              Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                if (i > 0) Divider(height: t.space4, color: t.borderSubtle),
                Wrap(spacing: t.space3, crossAxisAlignment: WrapCrossAlignment.center, children: [
                  Text(formatDateTime(linhas[i].em.toIso8601String()),
                      style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgSecondary)),
                  seloEstado(t, linhas[i].estado),
                ]),
                if (linhas[i].entraram.isNotEmpty || linhas[i].sairam.isNotEmpty)
                  Padding(
                    padding: EdgeInsets.only(top: t.space1),
                    child: Text(
                      [
                        if (linhas[i].entraram.isNotEmpty) '+ entrou: ${linhas[i].entraram.join(', ')}',
                        if (linhas[i].sairam.isNotEmpty) '− saiu: ${linhas[i].sairam.join(', ')}',
                      ].join('   '),
                      style: fraco,
                    ),
                  ),
              ]),
          ]);
        },
      ),
    );
  }
}
