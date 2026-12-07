import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../sessao.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/exportar.dart';
import '../widgets/barra_carregamento.dart';
import '../widgets/bloqueio.dart';
import '../widgets/common.dart';
import '../widgets/grade.dart';
import '../widgets/seguranca_historico.dart';
import '../widgets/shell.dart';

export 'seguranca_mk.dart';

const msgPolicy = "Rode de novo o script 'permitir alterações' nesta MK"; // o 409 da Task 6
// o POST /limpar bloqueia junto quem entrou de fora (api.py, _logins_externos)
const msgBloqueioLimpeza = 'Também bloqueia na MK os IPs que entraram com sucesso nos últimos 30 dias, '
    'menos os do Winbox, que o NodeBeat pergunta um por um.';
const _ordemLimpeza = ['agendamento', 'script', 'ssh', 'usuario', 'chave_ssh', 'arquivo_export', 'dns_estatico'];

/// Pílula do estado: Invadida em negative, Exposta em warning, OK em positive.
Widget seloEstado(TradeTokens t, String estado) => switch (estado) {
      'invadida' => Selo('Invadida', t.negative, ponto: true),
      'exposta' => Selo('Exposta', t.warning, ponto: true),
      'ok' => Selo('OK', t.positive, ponto: true),
      _ => Selo('Sem leitura', t.fgSecondary, ponto: true),
    };

/// Usuário e chave SSH só saem com a policy no grupo nodebeat-rw.
bool semPolicy(SegurancaMk s, Achado a) => !s.rwPolicy && (a.tipo == 'usuario' || a.tipo == 'chave_ssh');

/// Linhas de comando que o NodeBeat roda na MK.
Widget comandos(BuildContext context, List<String> linhas) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [for (final c in linhas) SelectableText(c, style: dataStyle(context, TradeType.dataSm))],
    );

/// Diálogo de escrita: só age no botão [rotulo]; enquanto envia, trava os botões e o fechar.
/// O erro do servidor (detalhe) fica no diálogo. Devolve true se a ação deu certo.
Future<bool> confirmar(
  BuildContext context, {
  required String titulo,
  required List<Widget> corpo,
  required String rotulo,
  required Future<void> Function() acao,
}) async =>
    await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _Confirmacao(titulo: titulo, corpo: corpo, rotulo: rotulo, acao: acao),
    ) ==
    true;

class _Confirmacao extends StatefulWidget {
  const _Confirmacao({required this.titulo, required this.corpo, required this.rotulo, required this.acao});
  final String titulo, rotulo;
  final List<Widget> corpo;
  final Future<void> Function() acao;

  @override
  State<_Confirmacao> createState() => _ConfirmacaoState();
}

class _ConfirmacaoState extends State<_Confirmacao> {
  bool _enviando = false;
  String? _erro;

  Future<void> _enviar() async {
    setState(() => _enviando = true);
    try {
      await widget.acao();
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (!mounted) return;
      if (e is ApiError && e.status == 401) {
        Navigator.of(context).pop(false);
        sessionExpired(context, e);
        return;
      }
      setState(() {
        _enviando = false;
        _erro = errorText(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    return PopScope(
      canPop: !_enviando,
      child: AlertDialog(
        title: Text(widget.titulo),
        content: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 560),
          child: SingleChildScrollView(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
              ...widget.corpo,
              if (_erro != null)
                Padding(
                  padding: EdgeInsets.only(top: t.space3),
                  child: Text(_erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
                ),
            ]),
          ),
        ),
        actions: [
          TextButton(onPressed: _enviando ? null : () => Navigator.of(context).pop(false), child: const Text('Cancelar')),
          FilledButton(onPressed: _enviando ? null : _enviar, child: Text(widget.rotulo)),
        ],
      ),
    );
  }
}

/// "Limpar invasão": prévia (itens na ORDEM_LIMPEZA, marcados e desmarcáveis, com os comandos),
/// envio só dos marcados e o resultado. Quem abre recarrega ao fechar, dê certo ou não.
Future<void> abrirLimpeza(BuildContext context, ApiClient api, {required String mkId, required String mkNome, required SegurancaMk seg}) =>
    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _Limpeza(api: api, mkId: mkId, mkNome: mkNome, seg: seg),
    );

class _Limpeza extends StatefulWidget {
  const _Limpeza({required this.api, required this.mkId, required this.mkNome, required this.seg});
  final ApiClient api;
  final String mkId, mkNome;
  final SegurancaMk seg;

  @override
  State<_Limpeza> createState() => _LimpezaState();
}

class _LimpezaState extends State<_Limpeza> {
  // o mesmo filtro do backend (seguranca.limpar): invasão, ou SSH aberto, com correção automática
  late final _itens = [
    for (final a in widget.seg.achados)
      if (_ordemLimpeza.contains(a.tipo) && a.corrigivel && (a.gravidade == 'invasao' || a.tipo == 'ssh')) a
  ]..sort((a, b) => _ordemLimpeza.indexOf(a.tipo).compareTo(_ordemLimpeza.indexOf(b.tipo)));
  late final _marcadas = {for (final a in _itens) if (!semPolicy(widget.seg, a)) a.chave};
  bool _enviando = false;
  String? _erro;
  Limpeza? _res;
  final _bloqueadosDepois = <String>{}; // os do Winbox que o admin confirmou bloquear

  String _titulo(String chave) => _itens.where((a) => a.chave == chave).firstOrNull?.titulo ?? chave;

  Future<void> _limpar() async {
    setState(() => _enviando = true);
    try {
      final r = await widget.api.limparInvasao(widget.mkId, [for (final a in _itens) if (_marcadas.contains(a.chave)) a.chave]);
      if (mounted) setState(() => _res = r);
    } catch (e) {
      if (!mounted) return;
      if (e is ApiError && e.status == 401) {
        Navigator.of(context).pop();
        sessionExpired(context, e);
        return;
      }
      setState(() => _erro = errorText(e));
    } finally {
      if (mounted) setState(() => _enviando = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final r = _res;
    final texto = TradeType.bodyMd.copyWith(color: t.fgPrimary);
    return PopScope(
      canPop: !_enviando,
      child: AlertDialog(
        title: Text(r == null ? 'Limpar invasão em ${widget.mkNome}?' : 'Resultado em ${widget.mkNome}'),
        content: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 640),
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: r == null ? _previa(context, t, texto) : _resultado(context, t, texto, r),
            ),
          ),
        ),
        actions: r != null
            ? [TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Fechar'))]
            : [
                TextButton(onPressed: _enviando ? null : () => Navigator.of(context).pop(), child: const Text('Cancelar')),
                FilledButton(onPressed: _enviando || _marcadas.isEmpty ? null : _limpar, child: const Text('Limpar')),
              ],
      ),
    );
  }

  List<Widget> _previa(BuildContext context, TradeTokens t, TextStyle texto) => [
        if (_itens.isEmpty) Text('Nada a limpar nesta MK.', style: texto),
        if (_itens.isNotEmpty)
          Text('Nesta ordem, o NodeBeat roda na MK os comandos dos itens marcados. Depois espera 5 s e relê a MK.',
              style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
        Padding(
          padding: EdgeInsets.only(top: t.space2),
          child: Text(msgBloqueioLimpeza, style: TradeType.bodySm.copyWith(color: t.warning)),
        ),
        for (final a in _itens)
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            controlAffinity: ListTileControlAffinity.leading,
            value: _marcadas.contains(a.chave),
            onChanged: _enviando || semPolicy(widget.seg, a)
                ? null
                : (v) => setState(() => v == true ? _marcadas.add(a.chave) : _marcadas.remove(a.chave)),
            title: Text(a.titulo, style: texto),
            subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (semPolicy(widget.seg, a)) Text(msgPolicy, style: TradeType.bodySm.copyWith(color: t.warning)),
              comandos(context, a.comandos),
            ]),
          ),
        if (_erro != null)
          Padding(
            padding: EdgeInsets.only(top: t.space3),
            child: Text(_erro!, style: texto.copyWith(color: t.negative)),
          ),
      ];

  List<Widget> _resultado(BuildContext context, TradeTokens t, TextStyle texto, Limpeza r) {
    final ruim = texto.copyWith(color: t.negative);
    final voltaram = r.voltaram;
    final pedem = [for (final ip in r.pedemConfirmacao) if (!_bloqueadosDepois.contains(ip)) ip];
    return [
      for (final c in r.feitos) Text('Feito: ${_titulo(c)}', style: texto),
      if (voltaram == null)
        Text('Não foi possível reler a MK: confira nela se a invasão saiu de vez.', style: ruim)
      else ...[
        for (final c in voltaram) Text('${_titulo(c)}: a invasão voltou', style: ruim),
        if (voltaram.isEmpty && r.feitos.isNotEmpty)
          Text('Nada voltou na releitura.', style: texto.copyWith(color: t.positive)),
        if (voltaram.isEmpty && r.feitos.isEmpty && r.falhas.isEmpty) Text('Nada foi feito.', style: texto),
      ],
      for (final f in r.falhas)
        if (f.chave != 'releitura') Text('Falhou ${_titulo(f.chave)}: ${f.detalhe}', style: ruim),
      if (r.bloqueados.isNotEmpty || _bloqueadosDepois.isNotEmpty)
        Text('Bloqueado: ${[...r.bloqueados, ..._bloqueadosDepois].join(', ')}', style: texto),
      for (final x in r.recusados) Text('Não bloqueado ${x.ip}: ${x.motivo}', style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
      for (final ip in pedem)
        Padding(
          padding: EdgeInsets.only(top: t.space2),
          child: Row(children: [
            Expanded(child: Text('$ip entrou pelo Winbox e não foi bloqueado. Pode ser você.', style: texto)),
            SizedBox(width: t.space2),
            OutlinedButton(
              key: ValueKey('bloquear-$ip'),
              onPressed: () async {
                if (await confirmarBloqueio(context, widget.api, mkId: widget.mkId, mkNome: widget.mkNome, ips: [ip]) &&
                    mounted) {
                  setState(() => _bloqueadosDepois.add(ip));
                }
              },
              child: const Text('Bloquear este IP'),
            ),
          ]),
        ),
    ];
  }
}

/// Lista de MKs por gravidade, com o resumo e as pendências.
class SegurancaScreen extends StatefulWidget {
  const SegurancaScreen({super.key, required this.api});
  final ApiClient api;

  @override
  State<SegurancaScreen> createState() => _SegurancaScreenState();
}

class _SegurancaScreenState extends State<SegurancaScreen> with Carrega<SegurancaScreen, List<SegurancaResumo>> {
  int _filtro = 0;
  static final _filtros = <(String, bool Function(SegurancaResumo))>[
    ('Todas', (_) => true),
    ('Invadidas', (m) => m.estado == 'invadida'),
    ('Expostas', (m) => m.estado == 'exposta'),
    ('Protegidas', (m) => m.estado == 'ok'),
  ];
  bool _verificando = false;
  String? _aviso;

  @override
  Future<List<SegurancaResumo>> buscar() => widget.api.listaSeguranca();

  Future<void> _verificar() async {
    setState(() => _verificando = true);
    try {
      final l = await widget.api.verificarSeguranca();
      if (mounted) {
        setState(() {
          dados = l;
          _aviso = null;
        });
      }
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _aviso = errorText(e));
    } finally {
      if (mounted) setState(() => _verificando = false);
    }
  }

  Future<void> _limpar(SegurancaResumo m) async {
    try {
      final seg = await widget.api.seguranca(m.mkId);
      if (!mounted) return;
      await abrirLimpeza(context, widget.api, mkId: m.mkId, mkNome: m.nome, seg: seg);
      carregar();
    } catch (e) {
      if (mounted && !sessionExpired(context, e)) setState(() => _aviso = errorText(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final lista = dados;
    final datas = [for (final m in lista ?? <SegurancaResumo>[]) ?m.verificadoEm]..sort();
    return ValueListenableBuilder<Eu?>(
      valueListenable: usuarioAtual,
      builder: (_, eu, _) => AppShell(
        ativo: 'seguranca',
        titulo: 'Segurança',
        subtitulo: datas.isEmpty ? 'Ainda não verificado' : 'verificado há ${relativo(datas.last)}',
        acoes: [
          TextButton(
              onPressed: () => Navigator.of(context).pushNamed('/seguranca/atacantes'),
              child: const Text('Atacantes da frota')),
          const ExportarBloqueados(rotulo: 'Exportar IPs bloqueados nas MKs', caminho: '/api/seguranca/bloqueados'),
          if (eu?.admin == true)
            OutlinedButton(onPressed: _verificando ? null : _verificar, child: const Text('Verificar agora')),
        ],
        body: lista == null
            ? Center(
                child: erro == null ? const BarraCarregamento() : Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)))
            : ListView(padding: margemPagina(context), children: [
                if (_aviso != null) Aviso(_aviso!, cor: t.negative),
                if (lista.isEmpty)
                  Text('Nenhuma MK cadastrada.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
                else ...[
                  _indicadores(t, lista),
                  SizedBox(height: t.space4),
                  EvolucaoSegurancaCard(api: widget.api),
                  SizedBox(height: t.space6),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: AbasPilula(
                      itens: [for (final f in _filtros) '${f.$1} · ${lista.where(f.$2).length}'],
                      valor: _filtro,
                      aoMudar: (i) => setState(() => _filtro = i),
                    ),
                  ),
                  SizedBox(height: t.space4),
                  if (!lista.any(_filtros[_filtro].$2))
                    Text('Nenhuma MK neste filtro.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
                  else
                    Grade(minLargura: 320, alturaIgual: true, children: [
                      for (final m in lista.where(_filtros[_filtro].$2)) _cartao(context, t, m, eu?.admin == true),
                    ]),
                ],
              ]),
      ),
    );
  }

  /// Card de marca (situação geral) + verificadas, expostas e pendências, todos da mesma altura.
  Widget _indicadores(TradeTokens t, List<SegurancaResumo> lista) {
    final expostas = lista.where((m) => m.estado == 'exposta' || m.estado == 'invadida').length;
    final invadidas = lista.where((m) => m.estado == 'invadida').length;
    final fg = t.fgOnBrand;
    return Grade(minLargura: 200, maxColunas: 5, largos: const {0}, alturaIgual: true, children: [
      Container(
        padding: EdgeInsets.all(t.space6),
        decoration: BoxDecoration(color: t.bgBrand, borderRadius: BorderRadius.circular(t.radiusXl)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          eyebrow('Situação geral', cor: fg),
          SizedBox(height: t.space2),
          Text('$expostas/${lista.length}', style: dataStyle(context, TradeType.dataXl).copyWith(color: fg)),
          Text(
            invadidas > 0
                ? 'MKs expostas ou invadidas · $invadidas com invasão'
                : 'MKs expostas ou invadidas',
            style: TradeType.bodySm.copyWith(color: fg),
          ),
        ]),
      ),
      Indicador(rotulo: 'Verificadas', valor: '${lista.where((m) => m.verificadoEm != null).length}', dica: 'de ${lista.length} MKs'),
      Indicador(rotulo: 'Expostas', valor: '$expostas', corValor: expostas > 0 ? t.warning : null, dica: 'exposta ou invadida'),
      Indicador(rotulo: 'Pendências', valor: '${lista.fold(0, (a, m) => a + m.pendencias.length)}', dica: 'fora do NodeBeat'),
    ]);
  }

  Widget _cartao(BuildContext context, TradeTokens t, SegurancaResumo m, bool admin) {
    final fraco = TradeType.bodySm.copyWith(color: t.fgSecondary);
    final cor = switch (m.estado) { 'invadida' => t.negative, 'exposta' => t.warning, 'ok' => t.positive, _ => t.borderSubtle };
    // faixa de gravidade no topo, presa dentro do raio do card
    return ClipRRect(
      borderRadius: BorderRadius.circular(t.radiusLg),
      child: Stack(fit: StackFit.passthrough, children: [
        _cartaoCorpo(context, t, m, admin, fraco),
        Positioned(left: 0, right: 0, top: 0, child: Container(height: 4, color: cor)),
      ]),
    );
  }

  Widget _cartaoCorpo(BuildContext context, TradeTokens t, SegurancaResumo m, bool admin, TextStyle fraco) {
    return TradeCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: t.space3, runSpacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text(m.nome, style: TradeType.heading4.copyWith(color: t.fgPrimary)),
          seloEstado(t, m.estado),
          if (m.verificadoEm != null) Text('há ${relativo(m.verificadoEm)}', style: fraco),
        ]),
        if (m.erro != null) Text(m.erro!, style: TradeType.bodySm.copyWith(color: t.warning)),
        if (m.resumo.isNotEmpty) SizedBox(height: t.space2),
        for (final r in m.resumo) Text(r, style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
        if (m.pendencias.isNotEmpty) ...[
          SizedBox(height: t.space2),
          Text('Pendências (fora do NodeBeat)', style: fraco),
          for (final p in m.pendencias) Text(p, style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
        ],
        SizedBox(height: t.space3),
        const Spacer(), // botões no rodapé: a Grade iguala a altura da linha
        Wrap(spacing: t.space2, runSpacing: t.space2, children: [
          TextButton(
            onPressed: () => Navigator.of(context).pushNamed('/seguranca/${m.mkId}').then((_) => carregar()),
            child: const Text('Ver detalhes'),
          ),
          if (admin && m.estado == 'invadida')
            OutlinedButton(onPressed: () => _limpar(m), child: const Text('Limpar invasão (prévia)')),
        ]),
      ]),
    );
  }
}

/// Resumo "Segurança: Invadida / Exposta / OK" no detalhe da MK, com o link para a tela da MK.
class SegurancaResumoCard extends StatefulWidget {
  const SegurancaResumoCard({super.key, required this.api, required this.id});
  final ApiClient api;
  final String id;

  @override
  State<SegurancaResumoCard> createState() => _SegurancaResumoCardState();
}

class _SegurancaResumoCardState extends State<SegurancaResumoCard> with Carrega<SegurancaResumoCard, SegurancaMk> {
  @override
  Future<SegurancaMk> buscar() => widget.api.seguranca(widget.id);

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final s = dados;
    if (s == null) return const SizedBox.shrink(); // falha na leitura: o resto do detalhe segue
    return TradeCard(
      titulo: 'Segurança',
      recolhivel: true,
      resumo: [
        seloEstado(t, s.estado),
        if (s.achados.isNotEmpty)
          Text('${s.achados.length} ${s.achados.length == 1 ? 'achado' : 'achados'}',
              style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
      ],
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        for (final a in s.achados) Text('▲ ${a.titulo}', style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
        SizedBox(height: t.space2),
        TextButton(onPressed: () => Navigator.of(context).pushNamed('/seguranca/${widget.id}'), child: const Text('Ver segurança')),
      ]),
    );
  }
}
