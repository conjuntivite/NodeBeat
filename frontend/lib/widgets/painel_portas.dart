import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';

const _porGrupo = 12;
const _minPorta = 24.0, _maxPorta = 64.0, _proporcao = 0.8, _pontoUplink = 6.0, _bordaUplink = 2.0;
const _semNumero = 1 << 30;

/// Número natural no nome ("0/12" -> 12, "ether5" -> 5); sem número vai para o fim.
int _numero(String nome) => int.tryParse(RegExp(r'(\d+)\D*$').firstMatch(nome)?.group(1) ?? '') ?? _semNumero;

bool _sfp(String n) => n.toLowerCase().startsWith('sfp') || n.toLowerCase().startsWith('qsfp');

/// Frente do equipamento. Switch (padrão): grupos de 12, ímpar em cima / par embaixo.
/// [emLinha] (RouterBoard): uma fileira só. SFP sempre num grupo à direita.
/// O tamanho da porta acompanha a largura (24 a 64 px); sem espaço, os grupos quebram linha.
class PainelPortas extends StatelessWidget {
  const PainelPortas({super.key, required this.portas, this.aoTocar, this.emLinha = false});
  final List<PortaVista> portas;
  final void Function(PortaVista)? aoTocar;
  final bool emLinha;

  /// Fileiras de cada grupo (1 em linha; 2 no switch: número ímpar em cima, par embaixo).
  List<List<PortaVista>> _fileiras(List<PortaVista> g) {
    if (emLinha) return [g];
    final cima = <PortaVista>[], baixo = <PortaVista>[];
    var semNum = 0;
    for (final p in g) {
      final n = _numero(p.nome);
      final emCima = n == _semNumero ? semNum++ % 2 == 0 : n.isOdd;
      (emCima ? cima : baixo).add(p);
    }
    return [cima, if (baixo.isNotEmpty) baixo];
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    int cmp(PortaVista a, PortaVista b) {
      final n = _numero(a.nome).compareTo(_numero(b.nome));
      return n != 0 ? n : a.nome.compareTo(b.nome);
    }
    final normais = portas.where((p) => !_sfp(p.nome)).toList()..sort(cmp);
    final sfps = portas.where((p) => _sfp(p.nome)).toList()..sort(cmp);
    final tam = emLinha ? normais.length : _porGrupo;
    final grupos = [
      for (var i = 0; i < normais.length; i += tam)
        _fileiras(normais.sublist(i, i + tam > normais.length ? normais.length : i + tam)),
      if (sfps.isNotEmpty) _fileiras(sfps),
    ];
    if (grupos.isEmpty) return const SizedBox.shrink();
    final gap = t.space4, entre = t.space1;
    int colunas(List<List<PortaVista>> g) => g.map((f) => f.length).reduce((a, b) => a > b ? a : b);
    return LayoutBuilder(builder: (_, cs) {
      final cols = grupos.fold(0, (a, g) => a + colunas(g));
      final fixo = gap * (grupos.length - 1) + grupos.fold(0.0, (a, g) => a + (colunas(g) - 1) * entre);
      final w = cs.maxWidth.isFinite ? cs.maxWidth : 0.0;
      final larg = ((w - fixo) / cols).clamp(_minPorta, _maxPorta).floorToDouble();
      final cabe = cs.maxWidth.isFinite && cols * larg + fixo <= w;
      final blocos = [for (final g in grupos) _grupo(context, g, larg, entre)];
      return cabe
          ? Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, crossAxisAlignment: CrossAxisAlignment.start, children: blocos)
          : Wrap(spacing: gap, runSpacing: gap, children: blocos);
    });
  }

  Widget _grupo(BuildContext context, List<List<PortaVista>> fileiras, double larg, double entre) {
    // Wrap também na fileira: em linha numa tela estreita, a própria fileira quebra
    Widget fileira(List<PortaVista> l) => Wrap(spacing: entre, runSpacing: entre, children: [for (final p in l) _porta(context, p, larg)]);
    return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
      for (final (i, f) in fileiras.indexed) ...[if (i > 0) SizedBox(height: entre), fileira(f)],
    ]);
  }

  Widget _porta(BuildContext context, PortaVista p, double larg) {
    final t = tokensOf(context);
    final cor = switch (p.estado) { 'up' => t.positiveFill, 'caiu' => t.negativeFill, _ => t.borderStrong }; // sem link: neutro visível nos dois temas
    final txt = switch (p.estado) { 'up' => 'com link', 'caiu' => 'caiu', _ => 'sem link' };
    final rotulo = '${p.nome} · $txt';
    return Semantics(
      label: rotulo,
      button: aoTocar != null,
      child: Tooltip(
        message: rotulo,
        child: GestureDetector(
          onTap: aoTocar == null ? null : () => aoTocar!(p),
          child: Container(
            key: Key('porta-${p.nome}'),
            width: larg,
            height: (larg * _proporcao).roundToDouble(),
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: cor,
              borderRadius: BorderRadius.circular(t.radiusXs),
              border: p.uplink ? Border.all(color: t.fgPrimary, width: _bordaUplink) : null,
            ),
            child: p.uplink ? Container(width: _pontoUplink, height: _pontoUplink, decoration: BoxDecoration(color: t.fgPrimary, shape: BoxShape.circle)) : null,
          ),
        ),
      ),
    );
  }
}
