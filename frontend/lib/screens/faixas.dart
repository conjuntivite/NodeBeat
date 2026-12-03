import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/barra_carregamento.dart';
import '../widgets/common.dart';
import '../widgets/grade.dart';
import '../widgets/shell.dart';
import '../widgets/inventario.dart';

class FaixasScreen extends StatefulWidget {
  const FaixasScreen({
    super.key,
    required this.api,
    this.pollEvery = const Duration(seconds: 5),
    this.pollMax = const Duration(minutes: 2),
  });
  final ApiClient api;

  /// Depois de "Atualizar": recarrega a cada [pollEvery] até algum `lido_em` mudar ou passar [pollMax].
  final Duration pollEvery, pollMax;

  @override
  State<FaixasScreen> createState() => _FaixasScreenState();
}

class _FaixasScreenState extends State<FaixasScreen> {
  FaixasData? _data;
  String? _error;
  Timer? _poll;
  bool _atualizando = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<FaixasData?> _load() async {
    try {
      final d = await widget.api.faixas();
      if (mounted) {
        setState(() {
          _data = d;
          _error = null;
        });
      }
      return d;
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _error = errorText(e));
      return null;
    }
  }

  Map<String, String?> _lidos(FaixasData? d) => {for (final m in d?.mks ?? const <FaixaMk>[]) m.id: m.lidoEm};

  Future<void> _atualizar() async {
    final antes = _lidos(_data);
    try {
      await widget.api.pedirAtualizarFaixas();
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
      return;
    }
    if (!mounted) return;
    setState(() => _atualizando = true);
    final fim = DateTime.now().add(widget.pollMax);
    _poll?.cancel();
    _poll = Timer.periodic(widget.pollEvery, (timer) async {
      final d = await _load();
      final mudou = d != null && _lidos(d).entries.any((e) => antes[e.key] != e.value);
      if (mudou || DateTime.now().isAfter(fim)) {
        timer.cancel();
        if (mounted) setState(() => _atualizando = false);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = _data;
    return AppShell(
      ativo: 'faixas',
      titulo: 'Faixas de IP',
      body: d == null
          ? Center(
              child: _error == null
                  ? const BarraCarregamento()
                  : Text(_error!, style: TradeType.bodyMd.copyWith(color: t.negative)))
          : ListView(padding: margemPagina(context), children: [
              if (d.sobreposicoes.isNotEmpty) ...[_sobreposicoes(t, d), SizedBox(height: t.space4)],
              Grade(minLargura: 220, maxColunas: 4, largos: const {0}, alturaIgual: true, children: [
                // card de marca: o que mais se usa aqui é conferir uma faixa antes de usar
                Container(
                  padding: EdgeInsets.all(t.space6),
                  decoration: BoxDecoration(color: t.bgBrand, borderRadius: BorderRadius.circular(t.radiusXl)),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    eyebrow('Conferir faixa antes de usar', cor: t.fgOnBrand),
                    SizedBox(height: t.space3),
                    ConferirCampo(label: 'Faixa (ex.: 10.30.0.0/24)', conferir: widget.api.conferirFaixa),
                  ]),
                ),
                Indicador(rotulo: 'Condomínios', valor: '${d.mks.length}', dica: '${d.mks.where((m) => m.desatualizado).length} desatualizados'),
                Indicador(
                    rotulo: 'Redes lidas',
                    valor: '${d.mks.fold(0, (a, m) => a + m.redes.length)}',
                    dica: '${d.mks.fold(0, (a, m) => a + m.redes.where((r) => r.tunel).length)} pelo túnel'),
              ]),
              SizedBox(height: t.space4),
              Row(children: [
                Expanded(child: Text('Condomínios', style: TradeType.heading4.copyWith(color: t.fgPrimary))),
                if (_atualizando)
                  Padding(
                    padding: EdgeInsets.only(right: t.space3),
                    child: Text('Atualizando…', style: TradeType.label.copyWith(color: t.fgSecondary)),
                  ),
                OutlinedButton(onPressed: _atualizando ? null : _atualizar, child: const Text('Atualizar')),
              ]),
              SizedBox(height: t.space3),
              Grade(minLargura: 300, children: [
                for (final m in d.mks) _mk(context, t, m),
                TradeCard(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('Sede', style: TradeType.heading4.copyWith(color: t.fgPrimary)),
                    SizedBox(height: t.space3),
                    if (d.sede.isEmpty) Text('Redes da sede não cadastradas', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
                    for (final r in d.sede)
                      Padding(
                        padding: EdgeInsets.symmetric(vertical: t.space1),
                        child: Text(r, style: dataStyle(context, TradeType.dataSm)),
                      ),
                  ]),
                ),
              ]),
            ]),
    );
  }

  Widget _sobreposicoes(TradeTokens t, FaixasData d) => TradeCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('Faixas sobrepostas', style: TradeType.heading4.copyWith(color: t.warning)),
          SizedBox(height: t.space3),
          for (final s in d.sobreposicoes)
            Padding(
              padding: EdgeInsets.symmetric(vertical: t.space1),
              child: Text('${s.a} (${s.redeA}) sobrepõe ${s.b} (${s.redeB})',
                  style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
            ),
        ]),
      );

  Widget _mk(BuildContext context, TradeTokens t, FaixaMk m) {
    final hora = formatHora(m.lidoEm);
    return TradeCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: t.space3, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text(m.nome, style: TradeType.heading4.copyWith(color: t.fgPrimary)),
          if (hora.isNotEmpty) Text('lido $hora', style: TradeType.label.copyWith(color: t.fgSecondary)),
          if (m.desatualizado) Text('dados desatualizados', style: TradeType.label.copyWith(color: t.warning)),
          if (m.erro != null) Text(m.erro!, style: TradeType.label.copyWith(color: t.warning)),
        ]),
        SizedBox(height: t.space3),
        if (m.redes.isEmpty) Text('Sem redes lidas.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        for (final r in m.redes)
          Padding(
            padding: EdgeInsets.symmetric(vertical: t.space1),
            child: Wrap(spacing: t.space3, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
              SizedBox(width: 168, child: Text(r.rede, style: dataStyle(context, TradeType.dataSm))),
              if (r.interface != null) Text(r.interface!, style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
              if (r.tunel) Selo('túnel', t.info),
            ]),
          ),
      ]),
    );
  }
}
