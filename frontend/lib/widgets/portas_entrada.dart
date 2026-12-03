import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'bandeira.dart';
import 'common.dart';
import 'grade.dart';
import 'paginador.dart';
import 'shell.dart';

const _periodos = [24, 168];

/// Portas que recebem entrada pela internet (SonicWall): conectou, sem resposta, bloqueado, destino e origens.
/// Busca só quando o card é aberto pela primeira vez e quando o período muda.
class PortasEntradaCard extends StatefulWidget {
  const PortasEntradaCard({super.key, required this.api, required this.fwId});
  final ApiClient api;
  final String fwId;

  @override
  State<PortasEntradaCard> createState() => _PortasEntradaCardState();
}

class _PortasEntradaCardState extends State<PortasEntradaCard> {
  int _periodo = 0;
  PortasFw? _dados;
  String? _erro;
  bool _carregando = false;

  Future<void> _carregar() async {
    setState(() {
      _carregando = true;
      _erro = null;
    });
    try {
      final d = await widget.api.portasFw(widget.fwId, horas: _periodos[_periodo]);
      if (mounted) setState(() => _dados = d);
    } catch (e) {
      if (mounted) setState(() => _erro = '$e');
    } finally {
      if (mounted) setState(() => _carregando = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = _dados;
    return TradeCard(
      titulo: 'Portas de entrada',
      recolhivel: true,
      resumo: [if (d != null) Selo('${d.resumo['portas'] ?? 0} portas', t.fgSecondary)],
      child: Builder(builder: (context) {
        // o corpo só é montado com o card aberto: a 1ª abertura dispara a busca
        if (d == null && _erro == null && !_carregando) Future.microtask(_carregar);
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
          if (d == null && _erro == null) const LinearProgressIndicator(),
          if (d != null) ...[
            Grade(minLargura: 160, alturaIgual: true, children: [
              Indicador(rotulo: 'Portas', valor: '${d.resumo['portas'] ?? 0}', dica: '${d.resumo['origens'] ?? 0} IPs de fora'),
              Indicador(rotulo: 'Conectou', valor: '${d.resumo['conectou'] ?? 0}', corValor: t.positive),
              Indicador(rotulo: 'Sem resposta', valor: '${d.resumo['sem_resposta'] ?? 0}'),
              Indicador(
                rotulo: 'Bloqueado',
                valor: '${d.resumo['bloqueado'] ?? 0}',
                corValor: (d.resumo['bloqueado'] ?? 0) > 0 ? t.negative : null,
              ),
            ]),
            SizedBox(height: t.space4),
            if (d.portas.isEmpty)
              Text('Nenhuma entrada pela internet no período.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
            else
              _tabela(context, t, d.portas),
          ],
        ]);
      }),
    );
  }

  Widget _tabela(BuildContext context, TradeTokens t, List<PortaEntrada> portas) {
    final head = TradeType.label.copyWith(color: t.fgSecondary);
    final cel = TradeType.bodyMd.copyWith(color: t.fgPrimary);
    final num = dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary);
    const flex = [2, 4, 4, 2, 2, 2, 2, 2, 3];
    Widget linha(List<Widget> c, {Color? fundo, VoidCallback? onTap}) => InkWell(
          onTap: onTap,
          hoverColor: t.bgHover,
          child: Container(
            padding: EdgeInsets.symmetric(vertical: t.space2, horizontal: t.space3),
            decoration: BoxDecoration(color: fundo, border: Border(bottom: BorderSide(color: t.borderSubtle))),
            child: Row(children: [for (var i = 0; i < c.length; i++) Expanded(flex: flex[i], child: c[i])]),
          ),
        );
    String destino(PortaEntrada p) => p.destinos
        .map((d) => d.proprioFw ? 'o próprio SonicWall' : '${d.ipInterno}${d.portaInterna == null ? '' : ':${d.portaInterna}'}')
        .toSet()
        .join(', ');
    String regras(PortaEntrada p) => {for (final d in p.destinos) d.regra ?? '—'}.join(', ');
    Widget liberado(PortaEntrada p) => p.liberadoPara == null
        ? Tooltip(message: 'sem leitura da API', child: Text('—', style: cel.copyWith(color: t.fgSecondary)))
        : Text(p.liberadoPara!.join(', '), overflow: TextOverflow.ellipsis, style: cel);
    return LayoutBuilder(
      builder: (_, box) => SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: SizedBox(
          width: box.maxWidth < 960 ? 960 : box.maxWidth,
          child: Container(
            clipBehavior: Clip.antiAlias,
            decoration: BoxDecoration(borderRadius: BorderRadius.circular(t.radiusMd), border: Border.all(color: t.borderSubtle)),
            child: Column(children: [
              linha([
                for (final h in ['Porta', 'Destino interno', 'Regra', 'Conectou', 'Sem resp.', 'Bloqueado', 'Origens', 'Países', 'Liberado para'])
                  Text(h, style: head),
              ], fundo: t.bgSubtle),
              Paginado(itens: [
                for (final p in portas)
                  linha(onTap: () => _origens(context, p), [
                    Text('${p.proto}/${p.porta}', style: TradeType.ticker.copyWith(color: t.fgPrimary)),
                    Text(destino(p), overflow: TextOverflow.ellipsis, style: cel),
                    Text(regras(p), overflow: TextOverflow.ellipsis, style: cel),
                    Text('${p.conectou}', style: num.copyWith(color: p.conectou > 0 ? t.positive : t.fgSecondary)),
                    Text('${p.semResposta}', style: num),
                    Text('${p.bloqueado}', style: num.copyWith(color: p.bloqueado > 0 ? t.negative : t.fgSecondary)),
                    Text('${p.origens}', style: num),
                    Text(p.paises.isEmpty ? '—' : p.paises.join(' '), style: cel),
                    liberado(p),
                  ]),
              ]),
            ]),
          ),
        ),
      ),
    );
  }

  void _origens(BuildContext context, PortaEntrada p) {
    final busca = widget.api.origensPorta(widget.fwId, p.proto, p.porta, horas: _periodos[_periodo]);
    showDialog<void>(
      context: context,
      builder: (c) {
        final t = tokensOf(c);
        final num = dataStyle(c, TradeType.dataSm).copyWith(color: t.fgPrimary);
        return AlertDialog(
          title: Text('Quem chegou na ${p.proto}/${p.porta}'),
          content: SizedBox(
            width: 640,
            child: FutureBuilder<List<OrigemPorta>>(
              future: busca,
              builder: (_, s) {
                if (s.hasError) return Text('${s.error}', style: TradeType.bodyMd.copyWith(color: t.negative));
                if (!s.hasData) return const LinearProgressIndicator();
                if (s.data!.isEmpty) return Text('Sem origens no período.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary));
                return SingleChildScrollView(
                  child: Paginado(itens: [
                    for (final o in s.data!)
                      Padding(
                        padding: EdgeInsets.symmetric(vertical: t.space2),
                        child: Row(children: [
                          Bandeira(o.pais),
                          SizedBox(width: t.space2),
                          Expanded(flex: 3, child: Text(o.ipExterno, style: num)),
                          Expanded(flex: 2, child: Text('${o.conectou} conectou', style: num.copyWith(color: o.conectou > 0 ? t.positive : t.fgSecondary))),
                          Expanded(flex: 2, child: Text('${o.semResposta} sem resp.', style: num)),
                          Expanded(flex: 2, child: Text('${o.bloqueado} bloq.', style: num.copyWith(color: o.bloqueado > 0 ? t.negative : t.fgSecondary))),
                          Text('há ${relativo(o.ultimo)}', style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
                        ]),
                      ),
                  ]),
                );
              },
            ),
          ),
          actions: [TextButton(onPressed: () => Navigator.of(c).pop(), child: const Text('Fechar'))],
        );
      },
    );
  }
}
