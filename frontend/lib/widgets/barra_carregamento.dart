import 'dart:async';
import 'dart:math';

import 'package:flutter/scheduler.dart';
import 'package:material_ui/material_ui.dart';

import '../theme/theme.dart';
import '../theme/tokens.g.dart';

/// Barra de 0 a 100% enquanto a tela espera o servidor.
/// O servidor não informa o progresso: o valor é estimado (sobe rápido e desacelera,
/// sem passar de 95%) e só chega a 100% quando [ativo] vira false; aí some.
class BarraCarregamento extends StatefulWidget {
  const BarraCarregamento({super.key, this.ativo = true, this.texto = 'Carregando informações'});
  final bool ativo;
  final String texto;

  @override
  State<BarraCarregamento> createState() => _BarraCarregamentoState();
}

class _BarraCarregamentoState extends State<BarraCarregamento> with SingleTickerProviderStateMixin {
  late final Ticker _ticker = createTicker(
    // painel frio leva ~12 s: chega a ~90% nesse tempo
    (d) => setState(() => _valor = .95 * (1 - exp(-d.inMilliseconds / 4000))),
  );
  double _valor = 0;
  bool _visivel = false;
  Timer? _sumir;

  @override
  void initState() {
    super.initState();
    if (widget.ativo) _iniciar();
  }

  @override
  void didUpdateWidget(BarraCarregamento old) {
    super.didUpdateWidget(old);
    if (widget.ativo && !old.ativo) _iniciar();
    if (!widget.ativo && old.ativo) _concluir();
  }

  void _iniciar() {
    _sumir?.cancel();
    _valor = 0;
    _visivel = true;
    _ticker
      ..stop()
      ..start();
  }

  void _concluir() {
    _ticker.stop();
    _valor = 1;
    _sumir = Timer(const Duration(milliseconds: 400), () {
      if (mounted) setState(() => _visivel = false);
    });
  }

  @override
  void dispose() {
    _sumir?.cancel();
    _ticker.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!_visivel) return const SizedBox.shrink();
    final t = tokensOf(context);
    final pct = '${(_valor * 100).floor()}%';
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 420),
        child: Padding(
          padding: EdgeInsets.symmetric(vertical: t.space4),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [
              Expanded(child: Text('${widget.texto}…', style: TradeType.bodySm.copyWith(color: t.fgSecondary))),
              Text(pct, style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary)),
            ]),
            SizedBox(height: t.space2),
            ClipRRect(
              borderRadius: BorderRadius.circular(t.radiusPill),
              child: LinearProgressIndicator(
                value: _valor,
                minHeight: 8,
                color: t.bgBrand,
                backgroundColor: t.borderSubtle,
                semanticsLabel: widget.texto,
                semanticsValue: pct,
              ),
            ),
          ]),
        ),
      ),
    );
  }
}
