import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/bandeira.dart';
import '../widgets/barra_carregamento.dart';
import '../widgets/common.dart';
import '../widgets/exportar.dart';
import '../widgets/ips_barrados.dart';
import '../widgets/paginador.dart';
import '../widgets/shell.dart';

const _periodos = [('24 h', 24), ('7 dias', 168)];

/// Os IPs da internet que tentaram entrar nas MKs, um por linha, juntando todas as MKs em que bateram.
class AtacantesFrotaScreen extends StatefulWidget {
  const AtacantesFrotaScreen({super.key, required this.api});
  final ApiClient api;

  @override
  State<AtacantesFrotaScreen> createState() => _AtacantesFrotaScreenState();
}

class _AtacantesFrotaScreenState extends State<AtacantesFrotaScreen> {
  int _periodo = 0;
  bool _soEntrou = false, _variasMks = false;
  String _ip = '';
  String? _erro;
  ({List<AtacanteFrota> linhas, bool truncado, int total})? _dados;

  @override
  void initState() {
    super.initState();
    _carregar();
  }

  Future<void> _carregar() async {
    setState(() {
      _erro = null;
      _dados = null;
    });
    try {
      final d = await widget.api.atacantesFrota(horas: _periodos[_periodo].$2);
      if (mounted) setState(() => _dados = d);
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _erro = errorText(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = _dados;
    final linhas = [
      for (final x in d?.linhas ?? <AtacanteFrota>[])
        if ((!_soEntrou || x.entrou) && (!_variasMks || x.mks.length > 1) && x.ip.contains(_ip)) x,
    ];
    return AppShell(
      ativo: 'seguranca',
      titulo: 'Atacantes da frota',
      subtitulo: 'IPs da internet que tentaram entrar nas MKs',
      acoes: [
        ExportarBloqueados(
            rotulo: 'Exportar', caminho: '/api/seguranca/atacantes', consulta: {'horas': '${_periodos[_periodo].$2}'}),
      ],
      body: ListView(padding: margemPagina(context), children: [
        Wrap(spacing: t.space4, runSpacing: t.space3, crossAxisAlignment: WrapCrossAlignment.center, children: [
          AbasPilula(
            itens: [for (final p in _periodos) p.$1],
            valor: _periodo,
            aoMudar: (i) {
              _periodo = i;
              _carregar();
            },
          ),
          FilterChip(label: const Text('Só quem entrou'), selected: _soEntrou, onSelected: (v) => setState(() => _soEntrou = v)),
          FilterChip(label: const Text('Em 2+ MKs'), selected: _variasMks, onSelected: (v) => setState(() => _variasMks = v)),
          SizedBox(
            width: 200,
            child: TextField(
              decoration: const InputDecoration(hintText: 'Filtrar IP', isDense: true),
              onChanged: (v) => setState(() => _ip = v.trim()),
            ),
          ),
        ]),
        SizedBox(height: t.space4),
        if (_erro != null)
          Aviso(_erro!, cor: t.negative)
        else if (d == null)
          const Center(child: BarraCarregamento())
        else ...[
          if (d.truncado) Aviso('Mostrando os 500 primeiros de ${d.total} IPs (quem entrou e quem bateu em mais MKs vêm antes)', cor: t.warning),
          TradeCard(
            child: linhas.isEmpty
                ? Text('Nenhum atacante no período', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
                : Paginado(porPagina: 20, itens: [
                    for (var i = 0; i < linhas.length; i++)
                      Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                        if (i > 0) Divider(height: t.space4, color: t.borderSubtle),
                        _linha(context, t, linhas[i]),
                      ]),
                  ]),
          ),
        ],
      ]),
    );
  }

  Widget _linha(BuildContext context, TradeTokens t, AtacanteFrota x) {
    final nomes = x.mks.map((m) => m.nome).toList();
    final segunda = [
      x.mks.length == 1
          ? nomes.single
          : '${x.mks.length} MKs: ${nomes.take(3).join(', ')}${nomes.length > 3 ? ' (+${nomes.length - 3})' : ''}',
      '${x.tentativas} ${x.tentativas == 1 ? 'tentativa' : 'tentativas'}',
      if (x.entrou) 'entrou como ${x.usuarios.join(', ')}',
      if (x.vias.isNotEmpty) x.vias.join(', '),
      'último há ${relativo(x.ultimo)}',
    ].join(' · ');
    final conteudo = Padding(
      padding: EdgeInsets.symmetric(vertical: t.space1),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: t.space3, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text(x.ip, style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary)),
          Row(mainAxisSize: MainAxisSize.min, children: [
            Bandeira(x.pais),
            SizedBox(width: t.space2),
            Text(x.paisNome ?? 'País desconhecido', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
          ]),
          if (x.provedor != null) Text(x.provedor!, style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
          if (x.entrou) Selo('Entrou', t.negative),
          if (x.forcaBruta) Selo('Força bruta', t.negative),
          if (x.sede > 0) Selo('Também na sede', t.info),
        ]),
        Padding(
          padding: EdgeInsets.only(top: t.space1),
          child: Text(segunda, style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
        ),
        if (x.classificacao != null)
          Padding(padding: EdgeInsets.only(top: t.space2), child: seloClassificacao(context, x.classificacao!)),
      ]),
    );
    void abrir(String id) => Navigator.of(context).pushNamed('/seguranca/$id');
    if (x.mks.length == 1) return InkWell(onTap: () => abrir(x.mks.single.id), child: conteudo);
    return PopupMenuButton<String>(
      tooltip: 'Ver a segurança de uma das MKs',
      onSelected: abrir,
      itemBuilder: (_) => [for (final m in x.mks) PopupMenuItem(value: m.id, child: Text(m.nome))],
      child: conteudo,
    );
  }
}
