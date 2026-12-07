import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/barra_carregamento.dart';
import '../widgets/common.dart';
import '../widgets/paginador.dart';
import '../widgets/shell.dart';

const _itens = [
  ('conexao', 'Conexão'),
  ('syslog', 'Syslog'),
  ('seguranca', 'Segurança'),
  ('rw', 'Usuário rw'),
  ('backup', 'Backup'),
];
const _larga = 900.0;

/// Cobertura do monitoramento: o que o NodeBeat está (ou não) vendo de cada MK.
class CoberturaScreen extends StatefulWidget {
  const CoberturaScreen({super.key, required this.api});
  final ApiClient api;

  @override
  State<CoberturaScreen> createState() => _CoberturaScreenState();
}

class _CoberturaScreenState extends State<CoberturaScreen> with Carrega<CoberturaScreen, ({List<CoberturaMk> mks, Map<String, int> resumo})> {
  bool _soProblema = false;

  @override
  Future<({List<CoberturaMk> mks, Map<String, int> resumo})> buscar() => widget.api.cobertura();

  Color _cor(TradeTokens t, String nivel) => switch (nivel) {
        'ok' => t.positive,
        'atencao' => t.warning,
        'falha' => t.negative,
        _ => t.fgSecondary,
      };

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = dados;
    final mks = [for (final m in d?.mks ?? <CoberturaMk>[]) if (!_soProblema || m.pior != 'ok') m];
    return AppShell(
      ativo: 'cobertura',
      titulo: 'Cobertura',
      subtitulo: 'O que o NodeBeat está vendo de cada MK',
      body: d == null
          ? Center(child: erro == null ? const BarraCarregamento() : Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)))
          : ListView(padding: margemPagina(context), children: [
              Wrap(spacing: t.space4, runSpacing: t.space4, children: [
                for (final (k, rotulo) in _itens)
                  SizedBox(
                    width: 180,
                    child: Indicador(
                      rotulo: '$rotulo em falha',
                      valor: '${d.resumo[k] ?? 0} ${(d.resumo[k] ?? 0) == 1 ? 'MK' : 'MKs'}',
                      corValor: (d.resumo[k] ?? 0) > 0 ? t.negative : null,
                    ),
                  ),
              ]),
              SizedBox(height: t.space4),
              FilterChip(
                label: const Text('Só com problema'),
                selected: _soProblema,
                onSelected: (v) => setState(() => _soProblema = v),
              ),
              SizedBox(height: t.space4),
              TradeCard(
                child: LayoutBuilder(builder: (context, c) {
                  final larga = c.maxWidth >= _larga;
                  if (mks.isEmpty) {
                    return Text('Todas as MKs com cobertura completa', style: TradeType.bodyMd.copyWith(color: t.fgSecondary));
                  }
                  return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    if (larga) _cabecalho(t),
                    Paginado(porPagina: 25, itens: [
                      for (var i = 0; i < mks.length; i++)
                        Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                          if (i > 0 || larga) Divider(height: t.space3, color: t.borderSubtle),
                          larga ? _linhaLarga(context, t, mks[i]) : _linhaEstreita(context, t, mks[i]),
                        ]),
                    ]),
                  ]);
                }),
              ),
            ]),
    );
  }

  Widget _nome(BuildContext context, TradeTokens t, CoberturaMk m) => InkWell(
        onTap: () => Navigator.of(context).pushNamed('/mk/${m.id}'),
        child: Text(m.nome, style: TradeType.bodyMd.copyWith(color: t.fgPrimary, fontWeight: FontWeight.w500)),
      );

  Widget _cabecalho(TradeTokens t) {
    final cab = TradeType.label.copyWith(color: t.fgSecondary);
    return Row(children: [
      Expanded(flex: 2, child: Text('MK', style: cab)),
      for (final (_, rotulo) in _itens) Expanded(flex: 2, child: Text(rotulo, style: cab)),
    ]);
  }

  Widget _linhaLarga(BuildContext context, TradeTokens t, CoberturaMk m) => Row(children: [
        Expanded(flex: 2, child: _nome(context, t, m)),
        for (final (k, _) in _itens)
          Expanded(
            flex: 2,
            child: Padding(
              padding: EdgeInsets.only(right: t.space2),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Selo(m.itens[k]?.texto ?? '—', _cor(t, m.itens[k]?.nivel ?? ''), ponto: true),
              ),
            ),
          ),
      ]);

  Widget _linhaEstreita(BuildContext context, TradeTokens t, CoberturaMk m) =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _nome(context, t, m),
        SizedBox(height: t.space2),
        Wrap(spacing: t.space2, runSpacing: t.space2, children: [
          for (final (k, rotulo) in _itens)
            if (m.itens[k] != null) Selo('$rotulo: ${m.itens[k]!.texto}', _cor(t, m.itens[k]!.nivel), ponto: true),
        ]),
      ]);
}
