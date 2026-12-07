import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../sessao.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/barra_carregamento.dart';
import '../widgets/common.dart';
import '../widgets/exportar.dart';
import '../widgets/grade.dart';
import '../widgets/paginador.dart';
import '../widgets/shell.dart';

String _ddmmaaaa(String dia) => '${dia.substring(8, 10)}/${dia.substring(5, 7)}/${dia.substring(0, 4)}';

/// Seções que pedem ação quando têm itens; as outras ficam em atenção.
const _graves = {'invasoes', 'logins_fora', 'sem_log'};

/// Relatório diário das 8h: o que aconteceu nas 24 h anteriores, guardado pelo worker.
class RelatorioDiarioScreen extends StatefulWidget {
  const RelatorioDiarioScreen({super.key, required this.api});
  final ApiClient api;

  @override
  State<RelatorioDiarioScreen> createState() => _RelatorioDiarioScreenState();
}

class _RelatorioDiarioScreenState extends State<RelatorioDiarioScreen> {
  List<String>? _dias;
  String? _dia, _erro;
  RelatorioDiario? _rel;
  bool _gerando = false;

  @override
  void initState() {
    super.initState();
    _carregarDias();
  }

  Future<void> _carregarDias() async {
    try {
      final l = await widget.api.relatorios();
      if (!mounted) return;
      setState(() => _dias = [for (final x in l) x.dia]);
      if (_dias!.isNotEmpty) await _abrir(_dias!.first);
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _erro = errorText(e));
    }
  }

  Future<void> _abrir(String dia) async {
    setState(() {
      _dia = dia;
      _rel = null;
      _erro = null;
    });
    try {
      final r = await widget.api.relatorio(dia);
      if (mounted && _dia == dia) setState(() => _rel = r);
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _erro = errorText(e));
    }
  }

  Future<void> _gerar() async {
    setState(() => _gerando = true);
    try {
      final r = await widget.api.gerarRelatorio();
      if (!mounted) return;
      setState(() {
        _rel = r;
        _dia = r.dia;
        _dias = [r.dia, ...?_dias?.where((d) => d != r.dia)];
      });
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _erro = errorText(e));
    } finally {
      if (mounted) setState(() => _gerando = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final rel = _rel;
    return ValueListenableBuilder<Eu?>(
      valueListenable: usuarioAtual,
      builder: (_, eu, _) => AppShell(
        ativo: 'relatorio',
        titulo: 'Relatório diário',
        subtitulo: 'O que aconteceu nas 24 h até as 08:00',
        acoes: [
          if (_dia != null) ExportarBloqueados(rotulo: 'Exportar', caminho: '/api/relatorios/$_dia'),
          if (eu?.admin == true)
            OutlinedButton(onPressed: _gerando ? null : _gerar, child: const Text('Gerar agora')),
        ],
        body: ListView(padding: margemPagina(context), children: [
          if (_erro != null) Aviso(_erro!, cor: t.negative),
          if (_dias == null && _erro == null)
            const Center(child: BarraCarregamento())
          else if (_dias != null && _dias!.isEmpty && rel == null)
            Text('Ainda não há relatório. O primeiro relatório sai às 08:00.',
                style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
          else ...[
            Wrap(spacing: t.space4, runSpacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
              DropdownButtonHideUnderline(
                child: DropdownButton<String>(
                  value: _dia,
                  borderRadius: BorderRadius.circular(t.radiusMd),
                  style: dataStyle(context, TradeType.label).copyWith(color: t.fgPrimary),
                  items: [for (final d in _dias ?? <String>[]) DropdownMenuItem(value: d, child: Text(_ddmmaaaa(d)))],
                  onChanged: (d) => d == null ? null : _abrir(d),
                ),
              ),
              if (rel != null)
                Text(
                  'de ${formatDateTime(rel.desde)} a ${formatDateTime(rel.ate)}'
                  '${rel.manual ? ' · gerado à mão; o das 08:00 substitui' : ''}',
                  style: dataStyle(context, TradeType.bodySm).copyWith(color: t.fgSecondary),
                ),
            ]),
            SizedBox(height: t.space4),
            if (rel == null)
              const Center(child: BarraCarregamento())
            else
              DuasColunas(children: [for (final e in rel.rotulos.entries) _secao(context, t, e.key, e.value, rel.secoes[e.key] ?? [])]),
          ],
        ]),
      ),
    );
  }

  Widget _secao(BuildContext context, TradeTokens t, String chave, String rotulo, List<ItemRelatorio> itens) {
    final cor = itens.isEmpty ? t.positive : (_graves.contains(chave) ? t.negative : t.warning);
    return TradeCard(
      titulo: rotulo,
      resumo: [Selo(itens.isEmpty ? 'nenhum' : '${itens.length}', cor)],
      child: itens.isEmpty
          ? Text('Nada no período', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
          : Paginado(porPagina: 10, itens: [
              for (var i = 0; i < itens.length; i++)
                Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  if (i > 0) Divider(height: t.space3, color: t.borderSubtle),
                  Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    if (itens[i].nome != null)
                      Text(itens[i].nome!, style: TradeType.bodyMd.copyWith(color: t.fgPrimary, fontWeight: FontWeight.w500)),
                    Text(
                      [itens[i].detalhe, if (itens[i].quando != null) formatDateTime(itens[i].quando)].join(' · '),
                      style: TradeType.bodySm.copyWith(color: t.fgSecondary),
                    ),
                  ]),
                ]),
            ]),
    );
  }
}
