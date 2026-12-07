import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../sessao.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/barra_carregamento.dart';
import '../widgets/bloqueio.dart';
import '../widgets/common.dart';
import '../widgets/seguranca_historico.dart';
import '../widgets/shell.dart';
import 'seguranca.dart';

const _avisoPendente = 'O NodeBeat perdeu a MK depois de aplicar. Ela desfaz sozinha em 5 min.';

/// Segurança de uma MK: achados, correções desfazíveis, atacantes (24 h) e bloqueados.
class SegurancaMkScreen extends StatefulWidget {
  const SegurancaMkScreen({super.key, required this.api, required this.id});
  final ApiClient api;
  final String id;

  @override
  State<SegurancaMkScreen> createState() => _SegurancaMkScreenState();
}

class _SegurancaMkScreenState extends State<SegurancaMkScreen> {
  SegurancaMk? _seg;
  String _nome = 'MK';
  String _ip = ''; // IP público, para o aviso do Winbox
  String? _erro;
  ({String texto, bool ruim})? _aviso; // resultado da última ação
  final _selecionados = <String>{};

  @override
  void initState() {
    super.initState();
    widget.api.mk(widget.id).then((m) {
      if (mounted) {
        setState(() {
          _nome = m.nome;
          _ip = m.ipPublico;
        });
      }
    }, onError: (_) {}); // só o nome: a tela funciona sem ele
    _load();
  }

  Future<void> _load() async {
    try {
      final s = await widget.api.seguranca(widget.id);
      if (mounted) {
        setState(() {
          _seg = s;
          _erro = null;
          _selecionados.retainAll({for (final a in s.atacantes) a.ip});
        });
      }
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _erro = errorText(e));
    }
  }

  /// Confirma, executa e recarrega; [depois] diz o aviso a mostrar (null = nenhum).
  Future<void> _acao({
    required String titulo,
    required List<Widget> corpo,
    required String rotulo,
    required Future<void> Function() acao,
    ({String texto, bool ruim})? Function()? depois,
  }) async {
    final ok = await confirmar(context, titulo: titulo, corpo: corpo, rotulo: rotulo, acao: acao);
    if (!mounted) return;
    if (ok) setState(() => _aviso = depois?.call());
    await _load(); // mesmo cancelado depois de um erro: a MK pode ter mudado em parte
  }

  Widget _texto(String s) => Text(s, style: TradeType.bodyMd.copyWith(color: tokensOf(context).fgPrimary));

  Widget _rodaNaMk(List<String> linhas) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('O NodeBeat roda na MK:', style: TradeType.bodySm.copyWith(color: tokensOf(context).fgSecondary)),
        SizedBox(height: tokensOf(context).space1),
        comandos(context, linhas),
      ]);

  void _corrigir(Achado a) {
    String? revert;
    _acao(
      titulo: 'Corrigir: ${a.titulo}',
      corpo: [
        if (a.tipo == 'winbox_porta') ...[
          Text('Atenção: muda a porta do Winbox para 18291. Depois disso, use ${_ip.isEmpty ? 'o IP da MK' : _ip}:18291 no Winbox.',
              style: TradeType.bodyMd.copyWith(color: tokensOf(context).negative, fontWeight: FontWeight.w600)),
          SizedBox(height: tokensOf(context).space3),
        ],
        _rodaNaMk(a.comandos),
      ],
      rotulo: 'Corrigir',
      acao: () async => revert = await widget.api.aplicarCorrecao(widget.id, a.chave),
      depois: () => revert == 'pendente' ? (texto: _avisoPendente, ruim: false) : null,
    );
  }

  void _nosso(Achado a) => _acao(
        titulo: 'Marcar como nosso?',
        corpo: [_texto('${a.titulo}\n\nEsse item deixa de aparecer nos achados desta MK. Nada muda na MK.')],
        rotulo: 'É nosso',
        acao: () => widget.api.marcarNosso(widget.id, a.tipo, a.alvo, true),
      );

  void _desfazer(String chave) => _acao(
        titulo: 'Desfazer $chave?',
        corpo: [_texto('Volta a configuração que o NodeBeat guardou antes de corrigir.')],
        rotulo: 'Desfazer',
        acao: () => widget.api.desfazerCorrecao(widget.id, chave),
      );

  void _desbloquear(String ip) => _acao(
        titulo: 'Desbloquear $ip?',
        corpo: [_rodaNaMk(['/ip firewall address-list remove [find list=nodebeat-bloqueio address=$ip]'])],
        rotulo: 'Desbloquear',
        acao: () => widget.api.desbloquear(widget.id, ip),
      );

  void _verComandos(Achado a) => showDialog<void>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text(a.titulo),
          content: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 560), child: SingleChildScrollView(child: _rodaNaMk(a.comandos))),
          actions: [TextButton(onPressed: () => Navigator.of(c).pop(), child: const Text('Fechar'))],
        ),
      );

  Future<void> _bloquear() async {
    if (await confirmarBloqueio(context, widget.api, mkId: widget.id, mkNome: _nome, ips: _selecionados.toList())) {
      _selecionados.clear();
    }
    await _load();
  }

  Future<void> _limpar(SegurancaMk s) async {
    await abrirLimpeza(context, widget.api, mkId: widget.id, mkNome: _nome, seg: s);
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final s = _seg;
    return ValueListenableBuilder<Eu?>(
      valueListenable: usuarioAtual,
      builder: (_, eu, _) {
        final admin = eu?.admin == true;
        return AppShell(
          ativo: 'seguranca',
          titulo: _nome,
          migalhas: Migalhas(anterior: 'Segurança', atual: _nome, aoVoltar: () => voltar(context)),
          body: s == null
              ? Center(
                  child: _erro == null
                      ? const BarraCarregamento()
                      : Text(_erro!, style: TradeType.bodyMd.copyWith(color: t.negative)))
              : ListView(padding: margemPagina(context), children: [
                  if (_aviso != null) Aviso(_aviso!.texto, cor: _aviso!.ruim ? t.negative : t.warning),
                  _cabecalho(t, s, admin),
                  SizedBox(height: t.space4),
                  _achados(t, s, admin),
                  if (s.corrigidas.isNotEmpty) ...[SizedBox(height: t.space4), _corrigidas(t, s, admin)],
                  SizedBox(height: t.space4),
                  _atacantes(t, s, admin),
                  SizedBox(height: t.space4),
                  _bloqueados(t, s, admin),
                  SizedBox(height: t.space4),
                  LinhaDoTempoCard(api: widget.api, id: widget.id),
                ]),
        );
      },
    );
  }

  Widget _cabecalho(TradeTokens t, SegurancaMk s, bool admin) => TradeCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Wrap(spacing: t.space3, runSpacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
            seloEstado(t, s.estado),
            if (s.verificadoEm != null)
              Text('verificado há ${relativo(s.verificadoEm)}', style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
            if (admin && s.estado == 'invadida')
              OutlinedButton(onPressed: () => _limpar(s), child: const Text('Limpar invasão (prévia)')),
          ]),
          if (s.erro != null) ...[
            SizedBox(height: t.space2),
            Text('Última leitura falhou: ${s.erro}', style: TradeType.bodyMd.copyWith(color: t.warning)),
          ],
          if (s.pendencias.isNotEmpty) ...[
            SizedBox(height: t.space3),
            Text('Pendências (fora do NodeBeat)', style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
            for (final p in s.pendencias) _texto(p),
          ],
        ]),
      );

  Widget _achados(TradeTokens t, SegurancaMk s, bool admin) => TradeCard(
        titulo: 'Achados',
        child: s.achados.isEmpty
            ? Text('Nenhum achado.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
            : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                for (var i = 0; i < s.achados.length; i++) ...[
                  if (i > 0) Divider(height: t.space6, color: t.borderSubtle),
                  _achado(t, s, s.achados[i], admin),
                ],
              ]),
      );

  Widget _achado(TradeTokens t, SegurancaMk s, Achado a, bool admin) {
    final fraco = TradeType.bodySm.copyWith(color: t.fgSecondary);
    final bloqueado = semPolicy(s, a);
    return Column(key: ValueKey('achado:${a.chave}'), crossAxisAlignment: CrossAxisAlignment.start, children: [
      Wrap(spacing: t.space2, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
        a.gravidade == 'invasao' ? Selo('Invasão', t.negative) : Selo('Exposição', t.warning),
        Text(a.titulo, style: TradeType.bodyMd.copyWith(color: t.fgPrimary, fontWeight: FontWeight.w500)),
        if (a.limpoEm != null) Selo('Voltou', t.negative),
      ]),
      if (a.limpoEm != null)
        Text('limpo em ${formatDateTime(a.limpoEm).split(' ').first.substring(0, 5)} e apareceu de novo',
            style: TradeType.bodySm.copyWith(color: t.negative)),
      if (a.detalhe.isNotEmpty) Text(a.detalhe, style: fraco),
      if (a.nota != null) Text(a.nota!, style: TradeType.bodySm.copyWith(color: t.warning)),
      if (admin && bloqueado && a.corrigivel) Text(msgPolicy, style: TradeType.bodySm.copyWith(color: t.warning)),
      SizedBox(height: t.space2),
      Wrap(spacing: t.space2, runSpacing: t.space2, children: [
        if (a.comandos.isNotEmpty) TextButton(onPressed: () => _verComandos(a), child: const Text('Ver comandos')),
        if (admin && a.corrigivel)
          OutlinedButton(onPressed: bloqueado ? null : () => _corrigir(a), child: const Text('Corrigir')),
        if (admin) TextButton(onPressed: () => _nosso(a), child: const Text('É nosso')),
      ]),
    ]);
  }

  Widget _corrigidas(TradeTokens t, SegurancaMk s, bool admin) {
    // sem leitura confiável da MK, desfazer seria às cegas
    final podeDesfazer = admin && s.estado != 'desconhecido' && s.erro == null; // erro: achados velhos
    return TradeCard(
      titulo: 'Corrigidas pelo NodeBeat',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        for (final c in s.corrigidas)
          Row(children: [
            Expanded(child: Text(c, style: TradeType.ticker.copyWith(color: t.fgPrimary))),
            if (podeDesfazer) TextButton(onPressed: () => _desfazer(c), child: const Text('Desfazer')),
          ]),
      ]),
    );
  }

  Widget _atacantes(TradeTokens t, SegurancaMk s, bool admin) => TradeCard(
        titulo: 'Atacantes (24 h)',
        acoes: [
          if (admin && s.atacantes.isNotEmpty)
            OutlinedButton(onPressed: _selecionados.isEmpty ? null : _bloquear, child: const Text('Bloquear selecionados')),
        ],
        child: s.atacantes.isEmpty
            ? Text('Nenhuma tentativa nas últimas 24 h.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
            : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                for (final a in s.atacantes)
                  Row(children: [
                    if (admin)
                      Checkbox(
                        key: ValueKey('atacante-${a.ip}'),
                        value: _selecionados.contains(a.ip),
                        onChanged: (v) => setState(() => v == true ? _selecionados.add(a.ip) : _selecionados.remove(a.ip)),
                      ),
                    SizedBox(width: t.space2),
                    Text(a.ip, style: TradeType.ticker.copyWith(color: t.fgPrimary)),
                    SizedBox(width: t.space3),
                    Expanded(
                      child: Text(
                        [a.paisNome ?? 'País desconhecido', a.via, '${a.n}×', if (a.usuario != null) a.usuario!].join(' · '),
                        style: TradeType.bodySm.copyWith(color: t.fgSecondary),
                      ),
                    ),
                    if (a.sucesso) Selo('Entrou', t.negative),
                  ]),
              ]),
      );

  Widget _bloqueados(TradeTokens t, SegurancaMk s, bool admin) => TradeCard(
        titulo: 'Bloqueados',
        child: s.bloqueados.isEmpty
            ? Text('Nenhum IP bloqueado pelo NodeBeat.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
            : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                for (final ip in s.bloqueados)
                  Row(children: [
                    Expanded(child: Text(ip, style: TradeType.ticker.copyWith(color: t.fgPrimary))),
                    if (admin) TextButton(onPressed: () => _desbloquear(ip), child: const Text('Desbloquear')),
                  ]),
              ]),
      );
}
