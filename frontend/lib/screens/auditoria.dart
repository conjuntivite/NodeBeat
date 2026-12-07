import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/barra_carregamento.dart';
import '../widgets/common.dart';
import '../widgets/eventos.dart' show formatEventoHora;
import '../widgets/exportar.dart';
import '../widgets/paginador.dart';
import '../widgets/shell.dart';

const _periodos = [('24 h', 24), ('7 dias', 168), ('30 dias', 720), ('90 dias', 2160)];

/// Quem fez o quê no NodeBeat (só admin): logins, escritas e o detalhe das alterações nas MKs.
class AuditoriaScreen extends StatefulWidget {
  const AuditoriaScreen({super.key, required this.api});
  final ApiClient api;

  @override
  State<AuditoriaScreen> createState() => _AuditoriaScreenState();
}

class _AuditoriaScreenState extends State<AuditoriaScreen> {
  int _periodo = 1;
  String? _usuario, _mk, _erro;
  bool _falhas = false;
  ({List<LinhaAuditoria> linhas, bool truncado})? _dados;
  // opções dos filtros: tudo o que já apareceu, para o filtro não sumir com as próprias opções
  final _usuarios = <String>{};
  final _mks = <String, String>{};

  @override
  void initState() {
    super.initState();
    _carregar();
  }

  Map<String, String> get _filtros =>
      ApiClient.filtrosAuditoria(horas: _periodos[_periodo].$2, usuario: _usuario, mk: _mk, falhas: _falhas);

  Future<void> _carregar() async {
    setState(() => _erro = null);
    try {
      final d = await widget.api.auditoria(horas: _periodos[_periodo].$2, usuario: _usuario, mk: _mk, falhas: _falhas);
      if (!mounted) return;
      setState(() {
        _dados = d;
        for (final l in d.linhas) {
          if (l.usuario != null) _usuarios.add(l.usuario!);
          if (l.mkId != null) _mks[l.mkId!] = l.mkNome ?? l.mkId!;
          for (final x in l.detalhes) {
            if (x.mkId != null) _mks[x.mkId!] = x.mkNome ?? x.mkId!;
          }
        }
      });
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _erro = errorText(e));
    }
  }

  void _filtrar(VoidCallback mudar) {
    setState(mudar);
    _carregar();
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = _dados;
    return AppShell(
      ativo: 'auditoria',
      titulo: 'Auditoria',
      subtitulo: 'Quem fez o quê no NodeBeat',
      acoes: [ExportarBloqueados(rotulo: 'Exportar', caminho: '/api/auditoria', consulta: _filtros)],
      body: ListView(padding: margemPagina(context), children: [
        _barraFiltros(t),
        SizedBox(height: t.space4),
        if (_erro != null)
          Aviso(_erro!, cor: t.negative)
        else if (d == null)
          const Center(child: BarraCarregamento())
        else ...[
          if (d.truncado) Aviso('Mostrando as 2000 mais recentes; filtre para ver o resto', cor: t.warning),
          TradeCard(
            child: d.linhas.isEmpty
                ? Text('Nada registrado no período', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
                : Paginado(porPagina: 20, itens: [
                    for (var i = 0; i < d.linhas.length; i++)
                      Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                        if (i > 0) Divider(height: t.space4, color: t.borderSubtle),
                        _linha(context, t, d.linhas[i]),
                      ]),
                  ]),
          ),
        ],
      ]),
    );
  }

  Widget _dropdown<T>(TradeTokens t, T? valor, String todos, Map<T, String> opcoes, ValueChanged<T?> mudar) => SizedBox(
        width: 220,
        child: DropdownButtonHideUnderline(
          child: DropdownButton<T?>(
            isExpanded: true,
            value: valor,
            borderRadius: BorderRadius.circular(t.radiusMd),
            style: TradeType.label.copyWith(color: t.fgPrimary),
            items: [
              DropdownMenuItem<T?>(value: null, child: Text(todos)),
              for (final e in opcoes.entries)
                DropdownMenuItem<T?>(value: e.key, child: Text(e.value, overflow: TextOverflow.ellipsis)),
            ],
            onChanged: mudar,
          ),
        ),
      );

  Widget _barraFiltros(TradeTokens t) => Wrap(
        spacing: t.space4,
        runSpacing: t.space3,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          AbasPilula(
            itens: [for (final p in _periodos) p.$1],
            valor: _periodo,
            aoMudar: (i) => _filtrar(() => _periodo = i),
          ),
          _dropdown<String>(t, _usuario, 'Todos os usuários', {for (final u in _usuarios.toList()..sort()) u: u},
              (v) => _filtrar(() => _usuario = v)),
          _dropdown<String>(t, _mk, 'Todas as MKs', _mks, (v) => _filtrar(() => _mk = v)),
          FilterChip(label: const Text('Só falhas'), selected: _falhas, onSelected: (v) => _filtrar(() => _falhas = v)),
        ],
      );

  Widget _linha(BuildContext context, TradeTokens t, LinhaAuditoria l) {
    final det = l.detalhes;
    final segunda = [
      if (det.isEmpty && l.mkId != null) l.mkNome ?? l.mkId!,
      if (det.isNotEmpty)
        '${det.first.mkNome == null ? '' : '${det.first.mkNome} · '}${det.first.texto}'
            '${det.length > 1 ? ' (+${det.length - 1})' : ''}',
      ?l.ip,
    ].join(' · ');
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Wrap(spacing: t.space3, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
        Text(formatEventoHora(l.em), style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgSecondary)),
        Text(l.usuario ?? '—', style: TradeType.bodyMd.copyWith(color: t.fgPrimary, fontWeight: FontWeight.w500)),
        Text(l.acao, style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
        if (!l.ok) Selo('Falhou', t.negative),
      ]),
      if (segunda.isNotEmpty)
        Padding(
          padding: EdgeInsets.only(top: t.space1),
          child: Text(segunda, style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
        ),
    ]);
  }
}
