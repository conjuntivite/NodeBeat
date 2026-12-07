import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../screens/firewall.dart' show rotuloAlertaFw;
import '../sessao.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';
import 'paginador.dart';
import 'shell.dart' show AbasPilula;

const motivosAlerta = {
  'resolvido': 'Resolvido',
  'falso_positivo': 'Falso positivo',
  'esperado': 'Esperado ou autorizado',
  'outro': 'Outro',
};

String _minutos(int? m) => m == null
    ? '—'
    : m < 60
        ? '$m min'
        : m < 1440
            ? '${m ~/ 60} h${m % 60 == 0 ? '' : ' ${m % 60} min'}'
            : '${m ~/ 1440} d';

/// Card de alertas do firewall: abertos (atualizados pela tela) e encerrados, com o tratamento de cada um.
class AlertasFwCard extends StatefulWidget {
  const AlertasFwCard({super.key, required this.api, required this.fwId, required this.abertos, required this.aoMudar});
  final ApiClient api;
  final String fwId;
  final List<AlertaFw> abertos;

  /// Relê os abertos depois de uma ação.
  final Future<void> Function() aoMudar;

  @override
  State<AlertasFwCard> createState() => _AlertasFwCardState();
}

class _AlertasFwCardState extends State<AlertasFwCard> {
  int _aba = 0;
  List<AlertaFw>? _encerrados;
  TemposAlertas? _tempos;

  @override
  void initState() {
    super.initState();
    _lerTempos();
  }

  Future<void> _lerTempos() async {
    try {
      final t = await widget.api.temposAlertas(widget.fwId);
      if (mounted) setState(() => _tempos = t);
    } catch (_) {} // o indicador é acessório: sem ele o card continua útil
  }

  Future<void> _lerEncerrados() async {
    final l = await widget.api.alertasFw(widget.fwId, situacao: 'encerrados');
    if (mounted) setState(() => _encerrados = l);
  }

  Future<void> _acao(Future<void> Function() f) async {
    try {
      await f();
      await widget.aoMudar();
      await _lerTempos();
      if (_aba == 1) await _lerEncerrados();
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final abertos = widget.abertos;
    final tp = _tempos;
    final lista = _aba == 0 ? abertos : _encerrados;
    return TradeCard(
      titulo: 'Alertas',
      recolhivel: true,
      resumo: [Selo(abertos.isEmpty ? 'nenhum aberto' : '${abertos.length} abertos', abertos.isEmpty ? t.positive : t.warning)],
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        AbasPilula(
          itens: const ['Abertos', 'Encerrados'],
          valor: _aba,
          aoMudar: (i) {
            setState(() => _aba = i);
            if (i == 1) _acao(_lerEncerrados);
          },
        ),
        if (tp != null && tp.alertas > 0)
          Padding(
            padding: EdgeInsets.only(top: t.space3),
            child: Text(
              'Últimos 30 dias: mediana até reconhecer ${_minutos(tp.medianaReconhecerMin)} · '
              'até encerrar ${_minutos(tp.medianaEncerrarMin)}'
              '${tp.abertosSemReconhecer > 0 ? ' · ${tp.abertosSemReconhecer} sem ninguém ver' : ''}',
              style: dataStyle(context, TradeType.bodySm).copyWith(color: t.fgSecondary),
            ),
          ),
        SizedBox(height: t.space2),
        if (lista == null)
          const SizedBox(height: 48, child: Center(child: CircularProgressIndicator()))
        else if (lista.isEmpty)
          Text(_aba == 0 ? 'Nenhum alerta aberto.' : 'Nenhum alerta encerrado.',
              style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
        else
          Paginado(itens: [
            for (var i = 0; i < lista.length; i++)
              Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                if (i > 0) Divider(height: t.space3, color: t.borderSubtle),
                _linha(context, t, lista[i]),
              ]),
          ]),
      ]),
    );
  }

  bool _meu(AlertaFw a) => a.responsavel != null && a.responsavel == usuarioAtual.value?.usuario;

  Widget _linha(BuildContext context, TradeTokens t, AlertaFw a) {
    final aberto = a.encerradoEm == null && a.fim == null;
    final segunda = [
      if (a.encerradoEm != null)
        'encerrado por ${a.encerradoPor} há ${relativo(a.encerradoEm)} · ${motivosAlerta[a.motivo] ?? a.motivo}'
      else if (a.fim != null)
        'fechou sozinho há ${relativo(a.fim)}'
      else if (a.reconhecidoEm != null)
        'visto por ${a.reconhecidoPor} há ${relativo(a.reconhecidoEm)}'
      else
        'ninguém viu ainda',
      if (aberto && a.responsavel != null) 'com ${_meu(a) ? 'você' : a.responsavel}',
      if (a.notas.isNotEmpty) 'nota: ${a.notas.last.texto}${a.notas.length > 1 ? ' (+${a.notas.length - 1})' : ''}',
    ].join(' · ');
    return Padding(
      padding: EdgeInsets.symmetric(vertical: t.space1),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Wrap(spacing: t.space3, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Selo(rotuloAlertaFw[a.tipo] ?? a.tipo, aberto ? t.negative : t.fgSecondary),
              Text(a.detalhe, style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
              Text('há ${relativo(a.inicio)}', style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
            ]),
            Padding(
              padding: EdgeInsets.only(top: t.space1),
              child: Text(segunda,
                  style: TradeType.bodySm.copyWith(color: a.reconhecidoEm == null && aberto ? t.warning : t.fgSecondary)),
            ),
          ]),
        ),
        if (aberto) ...[
          if (a.reconhecidoEm == null)
            TextButton(onPressed: () => _acao(() => widget.api.reconhecerAlerta(widget.fwId, a.id)), child: const Text('Vi')),
          PopupMenuButton<String>(
            tooltip: 'Ações do alerta',
            icon: const Icon(Icons.more_vert, size: 20),
            onSelected: (v) => _escolher(v, a),
            itemBuilder: (_) => [
              PopupMenuItem(value: 'assumir', child: Text(_meu(a) ? 'Soltar' : 'Assumir')),
              const PopupMenuItem(value: 'nota', child: Text('Anotar…')),
              const PopupMenuItem(value: 'encerrar', child: Text('Encerrar…')),
            ],
          ),
        ] else
          IconButton(
            tooltip: 'Anotar',
            icon: const Icon(Icons.edit_note, size: 20),
            onPressed: () => _escolher('nota', a),
          ),
      ]),
    );
  }

  Future<void> _escolher(String v, AlertaFw a) async {
    final api = widget.api, fw = widget.fwId;
    switch (v) {
      case 'assumir':
        await _acao(() => api.assumirAlerta(fw, a.id, assumir: !_meu(a)));
      case 'nota':
        final texto = await showDialog<String>(context: context, builder: (_) => const _NotaDialogo());
        if (texto != null) await _acao(() => api.anotarAlerta(fw, a.id, texto));
      case 'encerrar':
        final r = await showDialog<({String motivo, String? nota})>(context: context, builder: (_) => const EncerrarAlertaDialogo());
        if (r != null) await _acao(() => api.encerrarAlerta(fw, a.id, r.motivo, nota: r.nota));
    }
  }
}

class _NotaDialogo extends StatefulWidget {
  const _NotaDialogo();

  @override
  State<_NotaDialogo> createState() => _NotaDialogoState();
}

class _NotaDialogoState extends State<_NotaDialogo> {
  final _c = TextEditingController();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Anotar no alerta'),
        content: SizedBox(
          width: 420,
          child: TextField(
            controller: _c,
            maxLength: 500,
            maxLines: 3,
            autofocus: true,
            decoration: const InputDecoration(labelText: 'Nota', hintText: 'O que você viu ou fez'),
            onChanged: (_) => setState(() {}),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancelar')),
          FilledButton(
            onPressed: _c.text.trim().isEmpty ? null : () => Navigator.of(context).pop(_c.text.trim()),
            child: const Text('Salvar'),
          ),
        ],
      );
}

/// Encerrar com motivo; "Outro" exige a nota.
class EncerrarAlertaDialogo extends StatefulWidget {
  const EncerrarAlertaDialogo({super.key});

  @override
  State<EncerrarAlertaDialogo> createState() => _EncerrarAlertaDialogoState();
}

class _EncerrarAlertaDialogoState extends State<EncerrarAlertaDialogo> {
  String _motivo = 'resolvido';
  final _c = TextEditingController();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final nota = _c.text.trim();
    final pode = _motivo != 'outro' || nota.isNotEmpty;
    return AlertDialog(
      title: const Text('Encerrar alerta'),
      content: SizedBox(
        width: 420,
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          RadioGroup<String>(
            groupValue: _motivo,
            onChanged: (v) => setState(() => _motivo = v ?? _motivo),
            child: Column(children: [
              for (final m in motivosAlerta.entries)
                RadioListTile<String>(value: m.key, title: Text(m.value), dense: true, contentPadding: EdgeInsets.zero),
            ]),
          ),
          TextField(
            controller: _c,
            maxLength: 500,
            maxLines: 2,
            decoration: InputDecoration(labelText: _motivo == 'outro' ? 'Nota (obrigatória)' : 'Nota (opcional)'),
            onChanged: (_) => setState(() {}),
          ),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancelar')),
        FilledButton(
          onPressed: pode ? () => Navigator.of(context).pop((motivo: _motivo, nota: nota.isEmpty ? null : nota)) : null,
          child: const Text('Encerrar'),
        ),
      ],
    );
  }
}
