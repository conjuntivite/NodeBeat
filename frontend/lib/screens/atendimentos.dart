import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/alertas_fw.dart' show motivosAlerta;
import '../widgets/barra_carregamento.dart';
import '../widgets/common.dart';
import '../widgets/paginador.dart';
import '../widgets/shell.dart';
import 'firewall.dart' show rotuloAlertaFw;

const _colunas = [
  ('novo', 'Novo', Icons.inbox_outlined),
  ('atendimento', 'Em atendimento', Icons.handyman_outlined),
  ('finalizado', 'Finalizado', Icons.task_alt),
];
const _larguraColuna = 320.0;
const _origens = ['Todos', 'MK', 'Firewall'];

const _rotuloMk = {
  'offline': 'Offline', 'vpn_caiu': 'VPN caiu', 'erro_acesso': 'Erro de acesso', 'cpu_alta': 'CPU alta',
  'memoria_alta': 'Memória alta', 'interface_caida': 'Interface caída', 'tunel_caido': 'Túnel caído',
  'aparelho_caiu': 'Aparelho caiu',
  'config_suspeita': 'Configuração suspeita', 'reinvasao': 'Reinvasão',
};
const _amarelos = {'cpu_alta', 'memoria_alta', 'interface_caida', 'aparelho_caiu', 'tunel_caido', 'tunel_caiu', 'erro_acesso'};

/// Interface ou aparelho: "Caiu em dd/MM/yyyy HH:mm · N quedas em 24 h"; null nos outros tipos.
String? _quedas(Atendimento a) => a.quedas24h == null
    ? null
    : 'Caiu em ${formatDateTime(a.abertoEm)} · ${a.quedas24h == 1 ? '1 queda' : '${a.quedas24h} quedas'} em 24 h';

String _rotuloTipo(String tipo) {
  final r = _rotuloMk[tipo] ?? rotuloAlertaFw[tipo];
  if (r != null) return r;
  final s = tipo.replaceAll('_', ' ');
  return s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);
}

/// Etiqueta do tipo: vermelho para fora do ar e segurança, amarelo para alerta, azul para o resto.
Color _corTipo(TradeTokens t, Atendimento a) =>
    _amarelos.contains(a.tipo) ? t.warning : a.prioridade == 'alta' ? t.negative : t.info;

/// Quadro de atendimentos: todo erro de MK e alerta de firewall, de Novo a Finalizado.
class AtendimentosScreen extends StatefulWidget {
  const AtendimentosScreen({super.key, required this.api});
  final ApiClient api;

  @override
  State<AtendimentosScreen> createState() => _AtendimentosScreenState();
}

class _AtendimentosScreenState extends State<AtendimentosScreen> with Carrega<AtendimentosScreen, List<Atendimento>> {
  Timer? _timer;
  int _origem = 0;
  String _busca = '';

  @override
  Future<List<Atendimento>> buscar() => widget.api.atendimentos();

  @override
  void initState() {
    super.initState();
    _timer = Timer.periodic(const Duration(seconds: 30), (_) => carregar());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  bool _visivel(Atendimento a) =>
      (_origem == 0 || a.origem == (_origem == 1 ? 'mk' : 'firewall')) &&
      (_busca.isEmpty || a.titulo.toLowerCase().contains(_busca.toLowerCase()));

  Future<void> _mover(Atendimento a, String coluna) async {
    if (a.coluna == coluna || a.coluna == 'finalizado') return;
    String? motivo, nota;
    if (coluna == 'finalizado') {
      final r = await showDialog<(String, String)>(context: context, builder: (_) => const _DialogoFinalizar());
      if (r == null) return;
      (motivo, nota) = r;
    }
    try {
      await widget.api.moverAtendimento(a.origem, a.id, coluna, motivo: motivo, nota: nota);
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
      }
    }
    await carregar();
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = dados;
    final cards = [for (final a in d ?? const <Atendimento>[]) if (_visivel(a)) a];
    return AppShell(
      ativo: 'atendimentos',
      titulo: 'Atendimentos',
      subtitulo: 'Erros de MK e alertas de firewall, de Novo a Finalizado',
      body: d == null
          ? Center(child: erro == null ? const BarraCarregamento() : Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)))
          : ListView(padding: margemPagina(context), children: [
              Wrap(spacing: t.space4, runSpacing: t.space3, crossAxisAlignment: WrapCrossAlignment.center, children: [
                AbasPilula(itens: _origens, valor: _origem, aoMudar: (i) => setState(() => _origem = i)),
                SizedBox(
                  width: 280,
                  child: TextField(
                    key: const Key('busca-atendimento'),
                    decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'Buscar por nome'),
                    onChanged: (v) => setState(() => _busca = v.trim()),
                  ),
                ),
              ]),
              SizedBox(height: t.space6),
              LayoutBuilder(builder: (_, cs) {
                final cabe = cs.maxWidth >= _colunas.length * _larguraColuna + 2 * t.space4;
                final colunas = [
                  for (final (i, c) in _colunas.indexed) ...[
                    if (i > 0) SizedBox(width: t.space4),
                    cabe
                        ? Expanded(child: _coluna(t, c, cards))
                        : SizedBox(width: _larguraColuna, child: _coluna(t, c, cards)),
                  ],
                ];
                final linha = Row(crossAxisAlignment: CrossAxisAlignment.start, children: colunas);
                return cabe ? linha : SingleChildScrollView(scrollDirection: Axis.horizontal, child: linha);
              }),
            ]),
    );
  }

  Widget _coluna(TradeTokens t, (String, String, IconData) c, List<Atendimento> todos) {
    final (chave, rotulo, icone) = c;
    final cards = [for (final a in todos) if (a.coluna == chave) a];
    final itens = [for (final a in cards) _Cartao(key: Key('card-${a.id}'), a: a, aoMover: _mover, api: widget.api, aoMudar: carregar)];
    return DragTarget<Atendimento>(
      key: Key('coluna-$chave'),
      onWillAcceptWithDetails: (det) => det.data.coluna != chave && det.data.coluna != 'finalizado',
      onAcceptWithDetails: (det) => _mover(det.data, chave),
      builder: (_, candidatos, _) => Container(
        padding: EdgeInsets.all(t.space4),
        decoration: BoxDecoration(
          color: candidatos.isNotEmpty ? t.brandTint : t.bgSubtle,
          borderRadius: BorderRadius.circular(t.radiusXl),
          border: Border.all(color: t.borderSubtle),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Icon(icone, size: 20, color: t.fgSecondary),
            SizedBox(width: t.space2),
            Expanded(child: Text(rotulo, style: TradeType.heading4.copyWith(color: t.fgPrimary))),
            Selo('${cards.length}', chave == 'finalizado' ? t.positive : t.info),
          ]),
          SizedBox(height: t.space4),
          if (cards.isEmpty)
            Container(
              padding: EdgeInsets.all(t.space6),
              alignment: Alignment.center,
              decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(t.radiusLg), border: Border.all(color: t.borderSubtle)),
              child: Text('Nenhum atendimento', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
            )
          else
            Paginado(porPagina: 10, itens: [for (final w in itens) Padding(padding: EdgeInsets.only(bottom: t.space3), child: w)]),
        ]),
      ),
    );
  }
}

class _Cartao extends StatelessWidget {
  const _Cartao({super.key, required this.a, required this.aoMover, required this.api, required this.aoMudar});
  final Atendimento a;
  final Future<void> Function(Atendimento, String) aoMover;
  final ApiClient api;
  final Future<void> Function() aoMudar;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final fim = a.coluna == 'finalizado';
    final corpo = _corpo(context, t, fim);
    if (fim) return corpo;
    return Draggable<Atendimento>(
      data: a,
      feedback: Material(color: Colors.transparent, child: SizedBox(width: _larguraColuna - 32, child: _corpo(context, t, fim))),
      childWhenDragging: Opacity(opacity: 0.4, child: corpo),
      child: corpo,
    );
  }

  Widget _corpo(BuildContext context, TradeTokens t, bool fim) {
    final fraco = TradeType.bodySm.copyWith(color: t.fgSecondary);
    final dur = a.duracaoS == null ? '' : ' · ${formatDuration(a.duracaoS!)}';
    final rodape = !fim
        ? (a.atendente ?? 'Sem atendente')
        : a.fechamento == 'auto'
            ? 'Fechado automaticamente$dur'
            : 'Fechado por ${a.finalizadoPor ?? '?'}$dur';
    final idade = relativo(a.abertoEm);
    return Semantics(
      label: '${a.titulo}, ${_rotuloTipo(a.tipo)}',
      child: Material(
        color: t.bgSurface,
        borderRadius: BorderRadius.circular(t.radiusLg),
        child: InkWell(
          borderRadius: BorderRadius.circular(t.radiusLg),
          onTap: () => showDialog<void>(context: context, builder: (_) => _Detalhe(a: a, api: api, aoMudar: aoMudar)),
          child: Container(
            padding: EdgeInsets.all(t.space4),
            decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(t.radiusLg), border: Border.all(color: t.borderSubtle)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Selo(a.prioridade == 'alta' ? 'Alta' : 'Normal', a.prioridade == 'alta' ? t.negative : t.fgSecondary),
                SizedBox(width: t.space2),
                if (a.numero != null)
                  Flexible(
                    child: Text(a.numero!,
                        overflow: TextOverflow.ellipsis,
                        style: TradeType.bodySm.copyWith(color: t.fgSecondary, fontFeatures: const [FontFeature.tabularFigures()])),
                  ),
                const Spacer(),
                if (idade.isNotEmpty) Text('há $idade', style: fraco),
              ]),
              SizedBox(height: t.space2),
              Text(a.titulo, style: TradeType.heading4.copyWith(color: t.fgPrimary)),
              SizedBox(height: t.space2),
              Selo(_rotuloTipo(a.tipo), _corTipo(t, a)),
              if (a.detalhe.isNotEmpty) ...[
                SizedBox(height: t.space2),
                Text(a.detalhe, maxLines: 1, overflow: TextOverflow.ellipsis, style: fraco),
              ],
              if (_quedas(a) != null) Text(_quedas(a)!, maxLines: 1, overflow: TextOverflow.ellipsis, style: fraco),
              SizedBox(height: t.space2),
              Row(children: [
                Expanded(child: Text(rodape, overflow: TextOverflow.ellipsis, style: fraco)),
                if (!fim)
                  PopupMenuButton<String>(
                    tooltip: 'Mover',
                    icon: Icon(Icons.arrow_forward, size: 20, color: t.fgSecondary),
                    onSelected: (c) => aoMover(a, c),
                    itemBuilder: (_) => [
                      for (final (c, rotulo, _) in _colunas)
                        if (c != a.coluna) PopupMenuItem(value: c, child: Text(rotulo)),
                    ],
                  ),
              ]),
            ]),
          ),
        ),
      ),
    );
  }
}

/// Motivo + nota obrigatória para finalizar à mão. Devolve (motivo, nota) ou null se cancelar.
class _DialogoFinalizar extends StatefulWidget {
  const _DialogoFinalizar();

  @override
  State<_DialogoFinalizar> createState() => _DialogoFinalizarState();
}

class _DialogoFinalizarState extends State<_DialogoFinalizar> {
  final _nota = TextEditingController();
  String _motivo = 'resolvido';
  bool _faltaNota = false;

  @override
  void dispose() {
    _nota.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Finalizar atendimento'),
        content: SizedBox(
          width: 420,
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            DropdownButtonFormField<String>(
              initialValue: _motivo,
              decoration: const InputDecoration(labelText: 'Motivo'),
              items: [for (final e in motivosAlerta.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
              onChanged: (v) => setState(() => _motivo = v ?? _motivo),
            ),
            const SizedBox(height: 16),
            TextField(
              key: const Key('nota-finalizar'),
              controller: _nota,
              maxLength: 500,
              maxLines: 3,
              autofocus: true,
              decoration: InputDecoration(
                  labelText: 'Nota', hintText: 'O que foi feito ou por que fechar', errorText: _faltaNota ? 'Escreva a nota' : null),
            ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
          FilledButton(
            onPressed: () {
              final n = _nota.text.trim();
              if (n.isEmpty) return setState(() => _faltaNota = true);
              Navigator.pop(context, (_motivo, n));
            },
            child: const Text('Finalizar'),
          ),
        ],
      );
}

/// Linha do tempo do card, notas e atalho para a tela da MK ou do firewall.
class _Detalhe extends StatefulWidget {
  const _Detalhe({required this.a, required this.api, required this.aoMudar});
  final Atendimento a;
  final ApiClient api;
  final Future<void> Function() aoMudar;

  @override
  State<_Detalhe> createState() => _DetalheState();
}

class _DetalheState extends State<_Detalhe> {
  final _c = TextEditingController();
  late final _notas = [...widget.a.notas];

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  Future<void> _anotar() async {
    final texto = _c.text.trim();
    if (texto.isEmpty) return;
    try {
      await widget.api.anotarAtendimento(widget.a.origem, widget.a.id, texto);
      setState(() {
        _notas.add((usuario: 'você', em: DateTime.now().toUtc().toIso8601String(), texto: texto));
        _c.clear();
      });
      unawaited(widget.aoMudar());
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
      }
    }
  }

  void _abrir() {
    Navigator.pop(context);
    final a = widget.a;
    a.origem == 'firewall' ? irPara(context, 'firewall') : Navigator.of(context).pushNamed(a.link);
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final a = widget.a;
    final fraco = TradeType.bodySm.copyWith(color: t.fgSecondary);
    return AlertDialog(
      title: Text(a.titulo),
      content: SizedBox(
        width: 480,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Wrap(spacing: t.space2, children: [
              Selo(_rotuloTipo(a.tipo), _corTipo(t, a)),
              if (a.numero != null) Text(a.numero!, style: fraco),
            ]),
            SizedBox(height: t.space3),
            if (a.detalhe.isNotEmpty) Text(a.detalhe, style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
            SizedBox(height: t.space3),
            Text('Aberto em ${formatDateTime(a.abertoEm)}', style: fraco),
            if (_quedas(a) != null) Text(_quedas(a)!, style: fraco),
            if (a.atendente != null) Text('Em atendimento com ${a.atendente}', style: fraco),
            SizedBox(height: t.space4),
            Text('Notas', style: TradeType.label.copyWith(color: t.fgSecondary)),
            if (_notas.isEmpty) Text('Sem notas.', style: fraco),
            for (final n in _notas)
              Padding(
                padding: EdgeInsets.only(top: t.space2),
                child: Text('${n.usuario} · ${formatDateTime(n.em)} · ${n.texto}',
                    style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
              ),
            SizedBox(height: t.space3),
            TextField(
              controller: _c,
              maxLength: 500,
              decoration: const InputDecoration(labelText: 'Nova nota'),
              onSubmitted: (_) => _anotar(),
            ),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: _abrir, child: Text(a.origem == 'firewall' ? 'Abrir o firewall' : 'Abrir a MK')),
        TextButton(onPressed: _anotar, child: const Text('Anotar')),
        FilledButton(onPressed: () => Navigator.pop(context), child: const Text('Fechar')),
      ],
    );
  }
}
