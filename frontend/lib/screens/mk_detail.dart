import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../ataques/aba.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/barra_carregamento.dart';
import '../widgets/common.dart';
import '../widgets/faixas_mk.dart';
import '../widgets/ficha.dart';
import '../widgets/shell.dart';
import '../widgets/heartbeat.dart';
import '../widgets/eventos.dart';
import '../widgets/grade.dart';
import '../widgets/alteracoes.dart';
import '../widgets/tuneis_mk.dart';
import '../widgets/backups_mk.dart';
import '../widgets/inventario.dart';
import '../widgets/mapa.dart';
import '../widgets/painel_portas.dart';
import 'seguranca.dart';
import '../widgets/paginador.dart';

class MkDetailScreen extends StatefulWidget {
  const MkDetailScreen({super.key, required this.api, required this.id, this.chooseInterfaces = false});
  final ApiClient api;
  final String id;

  /// Logo depois de criar a MK: abre a escolha de interfaces.
  final bool chooseInterfaces;

  @override
  State<MkDetailScreen> createState() => _MkDetailScreenState();
}

class _MkDetailScreenState extends State<MkDetailScreen> {
  bool _fichaAberta = fichaMkAberta();
  MkDetail? _mk;
  List<HistEvent> _hist = const [];
  List<String> _ipsSede = const []; // atalhos do diálogo de trocar peer; falha vira lista vazia
  List<String> _alertas = const []; // mesmas regras do painel: vêm de /status
  String? _error;
  int _inv = 0; // muda ao atualizar o inventário: os cards recarregam
  Timer? _timer; // mesmo ritmo do painel: status, interfaces e histórico se atualizam sozinhos

  @override
  void initState() {
    super.initState();
    widget.api.prepararMk().then((p) {
      if (mounted) setState(() => _ipsSede = p.ipsSede);
    }, onError: (_) {});
    _timer = Timer.periodic(const Duration(seconds: 15), (_) => _load());
    _load().then((_) {
      if (mounted && widget.chooseInterfaces && _mk != null) _pickInterfaces();
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final mk = await widget.api.mk(widget.id);
      final hist = await widget.api.history(widget.id);
      var alertas = const <String>[];
      try {
        alertas = (await widget.api.status()).mks.where((m) => m.id == widget.id).firstOrNull?.alertas ?? alertas;
      } catch (e) {
        if (e is ApiError && e.status == 401) rethrow; // outras falhas: detalhe sem alertas
      }
      if (mounted) {
        setState(() {
          _mk = mk;
          _hist = hist;
          _alertas = alertas;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _error = errorText(e));
    }
  }

  Future<void> _run(Future<void> Function() action) async {
    try {
      await action();
      await _load();
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
    }
  }

  Future<bool> _confirm(String title, String body, String ok) async =>
      await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text(title),
          content: Text(body),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancelar')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(ok)),
          ],
        ),
      ) ??
      false;

  Future<void> _pickInterfaces() async {
    List<IfaceInfo> all;
    try {
      all = await widget.api.interfaces(widget.id);
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
      return;
    }
    if (!mounted) return;
    final chosen = {...?_mk?.interfacesVigiadas};
    final saved = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, setS) => AlertDialog(
          title: const Text('Escolher interfaces'),
          content: SizedBox(
            width: 360,
            child: all.isEmpty
                ? const Text('Nenhuma interface encontrada.')
                : ListView(shrinkWrap: true, children: [
                    for (final i in all)
                      CheckboxListTile(
                        value: chosen.contains(i.nome),
                        title: Text(i.nome),
                        subtitle: Text(i.running ? 'ativa' : 'inativa'),
                        onChanged: (v) => setS(() => v! ? chosen.add(i.nome) : chosen.remove(i.nome)),
                      ),
                  ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancelar')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Salvar')),
          ],
        ),
      ),
    );
    if (saved == true) await _run(() => widget.api.setWatched(widget.id, chosen.toList()));
  }

  Future<void> _acceptCert() async {
    if (await _confirm('Aceitar novo certificado',
        'Confirme só se a troca do aparelho ou do certificado foi esperada. O monitor passará a confiar no certificado atual.', 'Aceitar')) {
      await _run(() => widget.api.acceptCert(widget.id));
    }
  }

  Future<void> _atualizarInventario() async {
    try {
      await widget.api.atualizarInventario(widget.id);
      if (mounted) setState(() => _inv++);
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
    }
  }

  Future<void> _reiniciar() async {
    final nome = _mk!.nome;
    final ctrl = TextEditingController();
    final ok = await showDialog<bool>(
          context: context,
          builder: (c) => AlertDialog(
            title: const Text('Reiniciar MK'),
            content: SizedBox(
              width: 400,
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('A MK fica fora do ar enquanto reinicia e derruba os clientes dela. '
                    'Por 5 minutos a queda não gera alerta nem chamado; se não voltar nesse tempo, alerta normal.'),
                SizedBox(height: tokensOf(c).space4),
                TextField(controller: ctrl, autofocus: true, decoration: InputDecoration(labelText: 'Digite "$nome" para confirmar')),
              ]),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancelar')),
              ListenableBuilder(
                listenable: ctrl,
                builder: (c, _) => FilledButton(
                    onPressed: ctrl.text.trim() == nome ? () => Navigator.pop(c, true) : null,
                    child: const Text('Reiniciar agora')),
              ),
            ],
          ),
        ) ??
        false; // sem ctrl.dispose(): o diálogo ainda usa o controlador na animação de saída
    if (!ok) return;
    String? via;
    await _run(() async => via = await widget.api.reiniciar(widget.id));
    if (via == null || !mounted) return; // erro: _run já avisou
    final caminho = via == 'publico' ? 'pelo IP público' : 'pelo túnel';
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Reinício enviado $caminho')));
  }

  Future<void> _delete() async {
    if (!await _confirm('Remover MK', 'Remover "${_mk!.nome}" do monitoramento?', 'Remover')) return;
    try {
      await widget.api.deleteMk(widget.id);
      if (mounted) Navigator.of(context).pushNamedAndRemoveUntil('/painel', (_) => false);
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final mk = _mk;
    return AppShell(
      ativo: 'mk',
      titulo: mk?.nome ?? 'MK',
      migalhas: Migalhas(anterior: 'MKs', atual: mk?.nome ?? 'MK', aoVoltar: () => voltar(context)),
      body: mk == null
          ? Center(
              child: _error == null
                  ? const BarraCarregamento()
                  : Text(_error!, style: TradeType.bodyMd.copyWith(color: t.negative)))
          : LayoutBuilder(builder: (_, cs) {
              final larga = cs.maxWidth >= 1100;
              final ficha = _header(context, t, mk);
              final e = mk.estado;
              final quedas = _hist.where((h) => h.evento == 'queda').length;
              final ok = mk.interfacesVigiadas.where((n) => e?.ifaces[n] == true).length;
              final conteudo = Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                if (e != null && e.portas.isNotEmpty) ...[
                  PainelPortas(emLinha: true, portas: [
                    for (final p in e.portas)
                      PortaVista(
                          nome: p.nome, estado: p.estado, velocidade: p.velocidade, desde: p.desde,
                          uplink: mk.interfacesVigiadas.contains(p.nome)),
                  ]),
                  SizedBox(height: t.space4),
                ],
                Grade(minLargura: 150, maxColunas: 4, alturaIgual: true, children: [
                  Indicador(rotulo: 'CPU', valor: e?.cpu == null ? '—' : '${e!.cpu!.round()}%'),
                  Indicador(rotulo: 'Memória', valor: e?.mem == null ? '—' : '${e!.mem!.round()}%'),
                  Indicador(rotulo: 'Uptime', valor: e?.uptime ?? '—'),
                  Indicador(rotulo: 'Versão', valor: e?.versao ?? '—'),
                  Indicador(
                      rotulo: 'Interfaces',
                      valor: mk.interfacesVigiadas.isEmpty ? '—' : '$ok/${mk.interfacesVigiadas.length}',
                      dica: 'vigiadas de pé'),
                  Indicador(rotulo: 'Quedas', valor: '$quedas', dica: 'no histórico'),
                  Indicador(rotulo: 'Eventos', valor: '${_hist.length}', dica: 'no histórico'),
                  Indicador(
                      rotulo: 'Alertas',
                      valor: '${_alertas.length}',
                      corValor: _alertas.isEmpty ? null : t.warning),
                ]),
                SizedBox(height: t.space4),
                DuasColunas(children: [
                  _interfaces(context, t, mk),
                  MapaRedeCard(key: ValueKey('m$_inv'), api: widget.api, id: widget.id),
                  IpsCard(key: ValueKey('i$_inv'), api: widget.api, id: widget.id),
                  FaixasMkCard(key: ValueKey('f$_inv'), api: widget.api, id: widget.id, temRw: mk.temRw),
                  if (!mk.semIpsec && !mk.interna)
                    IpsecCard(key: ValueKey('ipsec$_inv'), api: widget.api, id: widget.id, temRw: mk.temRw, ipsSede: _ipsSede),
                  TuneisMkCard(tuneis: mk.estado?.tuneis ?? const []),
                  PortasMkCard(key: ValueKey('pl$_inv'), api: widget.api, id: widget.id, temRw: mk.temRw),
                  BackupsMkCard(key: ValueKey('bk$_inv'), api: widget.api, id: widget.id),
                  SegurancaResumoCard(key: ValueKey('s$_inv'), api: widget.api, id: widget.id), // some sem leitura
                  EventosCard(key: ValueKey('e$_inv'), api: widget.api, id: widget.id, ipTunel: mk.ipTunel, semIpsec: mk.semIpsec),
                  _history(t),
                ]),
              ]);
              return ListView(padding: margemPagina(context), children: [
                if (larga)
                  Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    SizedBox(width: 320, child: ficha),
                    SizedBox(width: t.space4),
                    Expanded(child: conteudo),
                  ])
                else ...[ficha, SizedBox(height: t.space4), conteudo],
              ]);
            }),
    );
  }

  Widget _header(BuildContext context, TradeTokens t, MkDetail mk) {
    final e = mk.estado;
    final status = e?.status ?? 'aguardando';
    final alert = _alertas.isNotEmpty;
    final nums = dataStyle(context, TradeType.dataSm);
    // copiavel: ícone (só, com tooltip) ao lado do valor, para colar o IP em outro lugar
    Widget metric(String label, String value, {bool copiavel = false}) => Padding(
          padding: EdgeInsets.symmetric(vertical: t.space1),
          child: Row(children: [
            Expanded(child: Text(label, style: TradeType.label.copyWith(color: t.fgSecondary))),
            Row(mainAxisSize: MainAxisSize.min, children: [
              Flexible(child: Text(value.trim().isEmpty ? '—' : value, overflow: TextOverflow.ellipsis, style: nums)),
              if (copiavel && value.trim().isNotEmpty) ...[
                SizedBox(width: t.space1),
                IconButton(
                  tooltip: 'Copiar $label',
                  icon: const Icon(Icons.copy, size: 16),
                  color: t.fgSecondary,
                  style: IconButton.styleFrom(
                      minimumSize: Size.zero, padding: EdgeInsets.all(t.space1), tapTargetSize: MaterialTapTargetSize.shrinkWrap),
                  onPressed: () async {
                    await Clipboard.setData(ClipboardData(text: value.trim()));
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('IP copiado')));
                    }
                  },
                ),
              ],
            ]),
          ]),
        );
    return TradeCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: t.space4, runSpacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
          StatusPill(status: status, alert: alert, desde: e?.desde),
          if (e?.detalhe != null) Text(e!.detalhe!, style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        ]),
        SizedBox(height: t.space4),
        if (alert)
          Padding(
            padding: EdgeInsets.only(top: t.space3),
            child: Text(_alertas.join(' · '), style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
          ),
        SizedBox(height: t.space4),
        HeartbeatLine(status: status, alert: alert, width: double.infinity, height: 56),
        SizedBox(height: t.space4),
        if (mk.interna)
          metric('IP interno', mk.ipTunel, copiavel: true)
        else if (!mk.semIpsec)
          metric('IP no túnel', mk.ipTunel, copiavel: true)
        else
          metric('Acesso', 'IP público (sem IPsec)'),
        if (!mk.interna) metric('IP público', mk.ipPublico, copiavel: true),
        if (mk.provedor != null) metric('Provedor', mk.provedor!),
        metric('Usuário', mk.usuario),
        if (fichaMk(mk.ficha).any((i) => i.valor != null)) ...[
          SizedBox(height: t.space4),
          Row(children: [
            Expanded(child: eyebrow('Equipamento', cor: t.fgSecondary)),
            IconButton(
              tooltip: _fichaAberta ? 'Recolher equipamento' : 'Mostrar equipamento',
              visualDensity: VisualDensity.compact,
              icon: Icon(_fichaAberta ? Icons.arrow_drop_down : Icons.arrow_right, size: 24, color: t.fgSecondary),
              onPressed: () {
                setState(() => _fichaAberta = !_fichaAberta);
                salvarFichaMkAberta(_fichaAberta);
              },
            ),
          ]),
          if (_fichaAberta) FichaEquipamento(itens: fichaMk(mk.ficha)),
        ],
        SizedBox(height: t.space4),
        // ações empilhadas na largura da ficha; remover por último, em vermelho
        for (final b in [
          FilledButton(
              onPressed: () => Navigator.of(context).pushNamed('/mk/${mk.id}/editar').then((_) => _load()),
              child: const Text('Editar')),
          OutlinedButton(onPressed: _pickInterfaces, child: const Text('Escolher interfaces')),
          OutlinedButton(onPressed: _atualizarInventario, child: const Text('Atualizar inventário')),
          OutlinedButton(onPressed: _acceptCert, child: const Text('Aceitar novo certificado')),
          OutlinedButton(onPressed: _reiniciar, child: const Text('Reiniciar')),
          FilledButton(
              onPressed: _delete,
              style: FilledButton.styleFrom(backgroundColor: t.negative, foregroundColor: t.fgInverse),
              child: const Text('Remover')),
        ])
          Padding(padding: EdgeInsets.only(bottom: t.space2), child: SizedBox(width: double.infinity, child: b)),
      ]),
    );
  }

  Widget _interfaces(BuildContext context, TradeTokens t, MkDetail mk) {
    final ifaces = mk.estado?.ifaces ?? const <String, bool>{};
    final ok = mk.interfacesVigiadas.where((n) => ifaces[n] == true).length;
    return TradeCard(
      titulo: 'Interfaces vigiadas',
      recolhivel: true,
      resumo: [
        if (mk.interfacesVigiadas.isNotEmpty)
          Selo('$ok/${mk.interfacesVigiadas.length} de pé', ok < mk.interfacesVigiadas.length ? t.negative : t.positive),
      ],
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (mk.interfacesVigiadas.isEmpty)
          Text('Nenhuma interface escolhida.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        for (final n in mk.interfacesVigiadas)
          Padding(
            padding: EdgeInsets.symmetric(vertical: t.space1),
            child: Row(children: [
              Expanded(child: Text(n, style: dataStyle(context, TradeType.dataSm))),
              Text(
                ifaces[n] == null ? 'sem leitura' : (ifaces[n]! ? 'de pé' : 'caída'),
                style: TradeType.label.copyWith(color: ifaces[n] == null ? t.fgSecondary : (ifaces[n]! ? t.positive : t.negative)),
              ),
            ]),
          ),
      ]),
    );
  }

  Widget _history(TradeTokens t) => TradeCard(
        titulo: 'Histórico',
        recolhivel: true,
        resumo: [Selo('${_hist.length} eventos', t.fgSecondary)],
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (_hist.isEmpty) Text('Sem eventos.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
          Paginado(itens: [for (final h in _hist)
            Padding(
              padding: EdgeInsets.symmetric(vertical: t.space1),
              child: Text(
                [
                  _tipos[h.tipo] ?? statusLabel(h.tipo, false),
                  _eventos[h.evento] ?? h.evento,
                  if (h.detalhe != null) h.detalhe!,
                  formatDateTime(h.fim ?? h.inicio), // retorno/encerrado: quando acabou
                  if (h.duracaoS != null) formatDuration(h.duracaoS!),
                ].where((x) => x.isNotEmpty).join(' · '),
                style: TradeType.bodyMd.copyWith(color: t.fgPrimary),
              ),
            )]),
        ]),
      );
}

const _eventos = {'queda': 'Queda', 'retorno': 'Retorno', 'encerrado': 'Encerrado', 'reinicio': '', 'alteracao': ''};

// Tipos que não são status de MK; os demais vêm de statusLabel.
const _tipos = {
  'cpu_alta': 'CPU alta',
  'memoria_alta': 'Memória alta',
  'interface_caida': 'Interface caída',
  'tunel_caido': 'Túnel caído',
  'falha_sede': 'Falha da sede',
  'reinicio': 'Reinício',
  'alteracao': 'Alteração',
};
