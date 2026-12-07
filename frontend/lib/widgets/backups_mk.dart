import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../ataques/aba.dart';
import '../sessao.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';
import 'paginador.dart';
import 'shell.dart' show AbasPilula;

String _kb(int bytes) => '${(bytes / 1024).round()} KB';

String _diaMes(String dia) {
  final p = dia.split('-');
  return p.length == 3 ? '${p[2]}/${p[1]}' : dia;
}

String _hora(String iso) {
  final d = DateTime.tryParse(iso)?.toLocal();
  return d == null ? '' : '${two(d.hour)}:${two(d.minute)}';
}

String _diaHora(String iso) {
  final d = DateTime.tryParse(iso)?.toLocal();
  return d == null ? '' : '${two(d.day)}/${two(d.month)} ${two(d.hour)}:${two(d.minute)}';
}

/// Backups da MK (lote 5c): os 3 dias guardados, download e mudanças só para admin.
class BackupsMkCard extends StatefulWidget {
  const BackupsMkCard({super.key, required this.api, required this.id});
  final ApiClient api;
  final String id;

  @override
  State<BackupsMkCard> createState() => _BackupsMkCardState();
}

class _BackupsMkCardState extends State<BackupsMkCard> with Carrega<BackupsMkCard, BackupsMk> {
  bool _ocupado = false, _pedido = false;
  String? _msg, _feito;
  Timer? _vigia;

  /// Enquanto o backup roda no servidor, relê a cada 5 s até terminar.
  @override
  Future<BackupsMk> buscar() async {
    final d = await widget.api.backupsMk(widget.id);
    if (_pedido && !d.emAndamento) {  // o backup pedido terminou: a falha já aparece no aviso
      _pedido = false;
      if (d.situacao == 'ok' && d.ultimoOk != null) _feito = 'Backup feito às ${_hora(d.ultimoOk!)}';
    }
    _vigia?.cancel();
    if (d.emAndamento) _vigia = Timer(const Duration(seconds: 5), () => mounted ? carregar() : null);
    return d;
  }

  @override
  void dispose() {
    _vigia?.cancel();
    super.dispose();
  }

  Future<void> _acao(Future<void> Function() fazer) async {
    setState(() {
      _ocupado = true;
      _msg = null;
    });
    try {
      await fazer();
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      setState(() => _msg = errorText(e));
    } finally {
      if (mounted) setState(() => _ocupado = false);
      await carregar();
    }
  }

  Future<void> _mudancas(String dia, {required bool temAnterior, required bool temReferencia}) => showDialog<void>(
        context: context,
        builder: (_) => _DialogoMudancas(
            api: widget.api, id: widget.id, dia: dia, temAnterior: temAnterior, temReferencia: temReferencia),
      );

  Widget _aviso(TradeTokens t, BackupsMk d, bool admin) {
    final sec = TradeType.bodyMd.copyWith(color: t.fgSecondary);
    switch (d.situacao) {
      case 'falhou':
        return Text('Último backup falhou: ${d.motivo ?? ''}', style: TradeType.bodyMd.copyWith(color: t.negative));
      case 'sem_permissao':
        return Wrap(spacing: t.space3, runSpacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text(d.motivo ?? '', style: TradeType.bodyMd.copyWith(color: t.warning)),
          if (admin && d.podeAdicionarTest)
            OutlinedButton(
              onPressed: _ocupado ? null : () => _acao(() => widget.api.permitirBackup(widget.id)),
              child: const Text('Adicionar permissão'),
            ),
        ]);
      case 'device_mode' || 'sem_tunel':
        return Text(d.motivo ?? '', style: sec);
      default:
        return const SizedBox.shrink();
    }
  }

  Widget _linha(TradeTokens t, ({String dia, String em, int tamanhoBackup, int tamanhoRsc, bool manual, bool referencia}) b,
      bool admin, bool temAnterior, bool temReferencia) {
    final num = TradeType.bodyMd.copyWith(fontFeatures: const [FontFeature.tabularFigures()]);
    return Container(
      padding: EdgeInsets.symmetric(vertical: t.space2),
      decoration: BoxDecoration(border: Border(top: BorderSide(color: t.borderSubtle))),
      child: Row(children: [
        Text(_diaMes(b.dia), style: num.copyWith(color: t.fgPrimary)),
        SizedBox(width: t.space2),
        Text(b.manual ? '${_hora(b.em)} · manual' : _hora(b.em), style: num.copyWith(color: t.fgSecondary)),
        SizedBox(width: t.space4),
        Expanded(
          child: Wrap(spacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
            Text('${_kb(b.tamanhoBackup)} · ${_kb(b.tamanhoRsc)}', style: num.copyWith(color: t.fgSecondary)),
            if (b.referencia) Selo('Referência', t.info),
          ]),
        ),
        if (admin) ...[
          if (!b.referencia)
            IconButton(
              tooltip: 'Marcar ${_diaMes(b.dia)} como referência',
              icon: const Icon(Icons.bookmark_border, size: 20),
              color: t.fgSecondary,
              onPressed: _ocupado ? null : () => _acao(() => widget.api.marcarReferencia(widget.id, b.dia)),
            ),
          PopupMenuButton<String>(
            tooltip: 'Baixar o backup de ${_diaMes(b.dia)}',
            onSelected: (f) => baixarArquivo(widget.api.urlBackup(widget.id, b.dia, f)),
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'backup', child: Text('.backup — restaurar nesta MK')),
              PopupMenuItem(value: 'rsc', child: Text('.rsc — outro modelo')),
            ],
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: t.space2, vertical: t.space1),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Text('Baixar', style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
                Icon(Icons.arrow_drop_down, size: 20, color: t.fgSecondary),
              ]),
            ),
          ),
          SizedBox(
            width: t.space16 * 1.5,
            child: temAnterior || temReferencia
                ? TextButton(
                    onPressed: () => _mudancas(b.dia, temAnterior: temAnterior, temReferencia: temReferencia),
                    child: const Text('Mudanças'))
                : const SizedBox.shrink(),
          ),
        ],
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = dados;
    return ValueListenableBuilder<Eu?>(
      valueListenable: usuarioAtual,
      builder: (_, eu, _) {
        final admin = eu?.admin == true;
        return TradeCard(
          titulo: 'Backups',
          resumo: [
            if (d != null) Selo('${d.backups.length} de 3', t.fgSecondary),
            if (d?.situacao == 'falhou' || d?.situacao == 'sem_permissao') Selo('Backup falhou', t.warning),
          ],
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (erro != null) Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
            if (d != null) ...[
              _aviso(t, d, admin),
              SizedBox(height: t.space2),
              if (d.backups.isEmpty)
                Text('Nenhum backup guardado ainda', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
              else
                for (var i = 0; i < d.backups.length; i++)
                  _linha(t, d.backups[i], admin, i < d.backups.length - 1,
                      d.backups.any((x) => x.referencia && x.dia != d.backups[i].dia)),
              SizedBox(height: t.space3),
              Row(children: [
                Expanded(
                  child: Text(d.proximo == null ? '' : 'Próximo: ${_diaHora(d.proximo!)}',
                      style: TradeType.bodySm.copyWith(color: t.fgMuted)),
                ),
                if (d.emAndamento)
                  Text('Backup em andamento…', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
                else if (admin)
                  OutlinedButton(
                    onPressed: _ocupado
                        ? null
                        : () => _acao(() async {
                              _feito = null;
                              await widget.api.fazerBackup(widget.id);
                              _pedido = true;
                            }),
                    child: const Text('Fazer backup agora'),
                  ),
              ]),
              if (_feito != null)
                Padding(
                  padding: EdgeInsets.only(top: t.space2),
                  child: Text(_feito!, style: TradeType.bodyMd.copyWith(color: t.positive)),
                ),
              if (_msg != null)
                Padding(
                  padding: EdgeInsets.only(top: t.space2),
                  child: Text(_msg!, style: TradeType.bodyMd.copyWith(color: t.negative)),
                ),
            ],
          ]),
        );
      },
    );
  }
}

/// Janela de Mudanças: compara com o dia anterior ou com a referência; seções com linha suspeita vêm primeiro.
class _DialogoMudancas extends StatefulWidget {
  const _DialogoMudancas(
      {required this.api, required this.id, required this.dia, required this.temAnterior, required this.temReferencia});
  final ApiClient api;
  final String id, dia;
  final bool temAnterior, temReferencia;

  @override
  State<_DialogoMudancas> createState() => _DialogoMudancasState();
}

class _DialogoMudancasState extends State<_DialogoMudancas> {
  late bool _referencia = !widget.temAnterior;
  late var _pedido = _pedir();

  Future<({String? anterior, List<({String tipo, String? secao, String texto, bool suspeita})> linhas})> _pedir() =>
      widget.api.mudancasBackup(widget.id, widget.dia, referencia: _referencia);

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final mono = TradeType.dataSm.copyWith(fontFeatures: const [FontFeature.tabularFigures()]);
    return AlertDialog(
      title: FutureBuilder(
        future: _pedido,
        builder: (_, snap) => Text(snap.data?.anterior == null ? 'Mudanças' : 'Mudanças desde ${_diaMes(snap.data!.anterior!)}'),
      ),
      content: SizedBox(
        width: 640,
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          AbasPilula(
            itens: const ['Dia anterior', 'Referência'],
            valor: _referencia ? 1 : 0,
            desabilitados: {if (!widget.temAnterior) 0, if (!widget.temReferencia) 1},
            dicaDesabilitado: 'Sem backup para comparar',
            aoMudar: (i) => setState(() {
              _referencia = i == 1;
              _pedido = _pedir();
            }),
          ),
          SizedBox(height: t.space3),
          Flexible(
            child: FutureBuilder(
              future: _pedido,
              builder: (_, snap) {
                if (snap.hasError) return Text(errorText(snap.error!), style: TradeType.bodyMd.copyWith(color: t.negative));
                final d = snap.data;
                if (snap.connectionState != ConnectionState.done || d == null) {
                  return const SizedBox(height: 48, child: Center(child: CircularProgressIndicator()));
                }
                if (d.linhas.isEmpty) return Text('Nenhuma mudança', style: TradeType.bodyMd.copyWith(color: t.fgSecondary));
                // agrupa por seção, na ordem do export; seção com linha suspeita sobe, e dentro dela a suspeita vem antes
                final grupos = <String?, List<({String tipo, String? secao, String texto, bool suspeita})>>{};
                for (final l in d.linhas) {
                  (grupos[l.secao] ??= []).add(l);
                }
                final ordem = grupos.keys.toList()
                  ..sort((a, b) => (grupos[b]!.any((l) => l.suspeita) ? 1 : 0) - (grupos[a]!.any((l) => l.suspeita) ? 1 : 0));
                final itens = <Widget>[
                  for (final secao in ordem) ...[
                    if (secao != null)
                      Padding(
                        padding: EdgeInsets.only(top: t.space2),
                        child: Text(secao, style: TradeType.label.copyWith(color: t.fgSecondary)),
                      ),
                    for (final l in [...grupos[secao]!.where((l) => l.suspeita), ...grupos[secao]!.where((l) => !l.suspeita)])
                      Padding(
                        padding: EdgeInsets.symmetric(vertical: t.space1 / 2),
                        child: Wrap(spacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
                          if (l.suspeita) Selo('Atenção', t.negative),
                          Text('${l.tipo == '+' ? '+' : '−'} ${l.texto}',
                              style: mono.copyWith(color: l.tipo == '+' ? t.positive : t.negative)),
                        ]),
                      ),
                  ],
                ];
                return SingleChildScrollView(child: Paginado(porPagina: 25, itens: itens));
              },
            ),
          ),
        ]),
      ),
      actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Fechar'))],
    );
  }
}
