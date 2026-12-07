import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../mk_script.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'barra_carregamento.dart';
import 'common.dart';
import 'paginador.dart';

const _filtros = [
  ('Todos', null),
  ('Logins', 'login'),
  ('Falhas de login', 'login_falha'),
  ('Configuração', 'config'),
  ('Interfaces', 'interface'),
  ('IPsec', 'ipsec'),
  ('DHCP', 'dhcp'),
  ('PPPoE', 'pppoe'),
  ('Reboot', 'reboot'),
  ('Erros', 'erro'),
];

/// Rótulo do selo de cada tipo (o id cru fica só na API).
/// Nome de cada tipo de evento do syslog, para mostrar na tela.
const rotulosEvento = {
  'login': 'Login',
  'login_falha': 'Falha de login',
  'logout': 'Logout',
  'config': 'Configuração',
  'interface': 'Interface',
  'ipsec': 'IPsec',
  'dhcp': 'DHCP',
  'pppoe': 'PPPoE',
  'reboot': 'Reboot',
  'erro': 'Erro',
  'outro': 'Outro',
};

const _periodos = [('24 h', Duration(hours: 24)), ('7 dias', Duration(days: 7)), ('30 dias', Duration(days: 30)), ('90 dias', Duration(days: 90))];

const _limite = 200;

/// "dd/MM HH:mm:ss" no horário local.
String formatEventoHora(DateTime utc) {
  final d = utc.toLocal();
  return '${two(d.day)}/${two(d.month)} ${two(d.hour)}:${two(d.minute)}:${two(d.second)}';
}

Color _corSelo(TradeTokens t, String tipo) => switch (tipo) {
      'login_falha' || 'erro' => t.negative,
      'login' || 'config' => t.info,
      _ => t.fgSecondary,
    };

class EventosCard extends StatefulWidget {
  const EventosCard({super.key, required this.api, required this.id, required this.ipTunel, this.semIpsec = false});
  final ApiClient api;
  final String id;
  final String ipTunel;
  final bool semIpsec; // sem túnel o syslog vai a um IP público da sede

  @override
  State<EventosCard> createState() => _EventosCardState();
}

class _EventosCardState extends State<EventosCard> with Carrega<EventosCard, EventosPagina> {
  String? _tipo;
  int _periodo = 0;
  final _busca = TextEditingController();
  final _extra = <Evento>[]; // páginas seguintes ("Mostrar mais")
  bool _temMais = false;

  @override
  void dispose() {
    _busca.dispose();
    super.dispose();
  }

  Future<EventosPagina> _pedir({DateTime? ate}) => widget.api.eventos(
        widget.id,
        tipos: [?_tipo],
        desde: DateTime.now().subtract(_periodos[_periodo].$2),
        ate: ate,
        q: _busca.text.trim(),
        limite: _limite,
      );

  int _seq = 0; // respostas de uma geração anterior são descartadas
  bool _buscandoMais = false, _carregando = false;

  @override
  Future<EventosPagina> buscar() => _pedir();

  /// Recarrega a primeira página; só a última chamada vale.
  @override
  Future<void> carregar() async {
    final s = ++_seq;
    _buscandoMais = false;
    _carregando = true;
    if (s > 1) setState(() {}); // a 1ª vem do initState, onde setState é proibido: o build já vem a seguir
    try {
      final p = await buscar();
      if (!mounted || s != _seq) return;
      setState(() {
        dados = p;
        erro = null;
        _extra.clear();
        _temMais = p.eventos.length >= _limite;
      });
    } catch (e) {
      if (!mounted || s != _seq || sessionExpired(context, e)) return;
      setState(() => erro = errorText(e));
    } finally {
      if (mounted && s == _seq) setState(() => _carregando = false);
    }
  }

  Future<void> _maisAntigos() async {
    if (_buscandoMais) return;
    final s = _seq;
    final todos = [...?dados?.eventos, ..._extra];
    setState(() => _buscandoMais = true);
    try {
      final p = await _pedir(ate: todos.last.recebidoEm);
      if (!mounted || s != _seq) return;
      setState(() {
        _extra.addAll(p.eventos);
        _temMais = p.eventos.length >= _limite;
        _buscandoMais = false;
      });
    } catch (e) {
      if (!mounted || s != _seq || sessionExpired(context, e)) return;
      setState(() {
        erro = errorText(e);
        _buscandoMais = false;
      });
    }
  }

  void _filtrar(VoidCallback mudar) {
    setState(mudar);
    carregar();
  }

  Future<void> _ligar() async {
    PrepararMkInfo? info;
    String? falha;
    try {
      info = await widget.api.prepararMk();
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      falha = errorText(e);
    }
    if (!mounted) return;
    final ipOrigem = info?.ipOrigem;
    final ipSede = info == null || info.ipsSede.isEmpty ? null : info.ipsSede.first;
    List<(String, String, String)>? scripts;
    if (ipOrigem == null) {
      falha ??= 'Configure NODEBEAT_IP_ORIGEM no servidor';
    } else if (!widget.semIpsec) {
      scripts = [('Cole no terminal da MK:', scriptLigarEventos(ipOrigem: ipOrigem, ipTunel: widget.ipTunel), 'copiar-mk')];
    } else if (ipSede == null) {
      falha = 'Configure NODEBEAT_IPS_PUBLICOS_SEDE no servidor';
    } else {
      // sem túnel o IP do NodeBeat não é alcançável: o log vai a um IP público da sede, que o redireciona
      scripts = [
        ('1. Na MK da sede (uma vez para esta MK):',
            scriptSedeSyslog(ipMk: widget.ipTunel, ipSede: ipSede, ipOrigem: ipOrigem), 'copiar-sede'),
        ('2. No terminal desta MK:', scriptLigarEventosSemIpsec(ipSede: ipSede), 'copiar-mk'),
      ];
    }
    await showDialog<void>(context: context, builder: (c) => _LigarDialogo(scripts: scripts, falha: falha));
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final p = dados;
    final eventos = [...?p?.eventos, ..._extra];
    return TradeCard(
      titulo: 'Eventos',
      recolhivel: true,
      resumo: [
        if (erro != null) Selo('falha na leitura', t.negative),
        if (p != null) Selo('${eventos.length} eventos', t.fgSecondary),
      ],
      acoes: [
        IconButton(icon: const Icon(Icons.terminal), tooltip: 'Ligar eventos', onPressed: _ligar),
        IconButton(icon: const Icon(Icons.refresh), tooltip: 'Atualizar', onPressed: carregar),
      ],
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: t.space2, runSpacing: t.space2, children: [
          for (final (nome, tipo) in _filtros)
            ChoiceChip(label: Text(nome), selected: _tipo == tipo, onSelected: (_) => _filtrar(() => _tipo = tipo)),
        ]),
        SizedBox(height: t.space3),
        Wrap(spacing: t.space2, runSpacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
          for (var i = 0; i < _periodos.length; i++)
            ChoiceChip(label: Text(_periodos[i].$1), selected: _periodo == i, onSelected: (_) => _filtrar(() => _periodo = i)),
          SizedBox(
            width: t.space16 * 4,
            child: TextField(
              controller: _busca,
              decoration: const InputDecoration(labelText: 'Buscar'),
              textInputAction: TextInputAction.search,
              onSubmitted: (_) => carregar(),
            ),
          ),
        ]),
        SizedBox(height: t.space4),
        BarraCarregamento(ativo: _carregando),
        if (erro != null) Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
        if (p != null && !p.syslogAtivo && eventos.isEmpty)
          Wrap(spacing: t.space3, runSpacing: t.space2, crossAxisAlignment: WrapCrossAlignment.center, children: [
            Text('Esta MK não está mandando eventos', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
            OutlinedButton(onPressed: _ligar, child: const Text('Ligar eventos')),
          ])
        else if (p != null && eventos.isEmpty)
          Text('Nenhum evento no período.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        Paginado(itens: [for (final e in eventos)
          Padding(
            padding: EdgeInsets.symmetric(vertical: t.space1),
            child: Wrap(spacing: t.space3, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Text(formatEventoHora(e.recebidoEm), style: dataStyle(context, TradeType.dataSm)),
              Selo(rotulosEvento[e.tipo] ?? e.tipo, _corSelo(t, e.tipo)),
              Text(e.mensagem, style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
            ]),
          )]),
        if (_temMais)
          Padding(
            padding: EdgeInsets.only(top: t.space3),
            child: OutlinedButton(onPressed: _buscandoMais ? null : _maisAntigos, child: const Text('Mostrar mais')),
          ),
      ]),
    );
  }
}

class _LigarDialogo extends StatelessWidget {
  const _LigarDialogo({required this.scripts, this.falha});

  /// (instrução, script, chave do botão Copiar); null = mostrar [falha].
  final List<(String, String, String)>? scripts;
  final String? falha;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final ss = scripts;
    return AlertDialog(
      title: const Text('Ligar eventos'),
      content: SingleChildScrollView(
        child: ss == null
            ? Text(falha ?? '', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
            : Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                for (final (i, (instrucao, s, chave)) in ss.indexed) ...[
                  if (i > 0) SizedBox(height: t.space6),
                  Text(instrucao, style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
                  SizedBox(height: t.space3),
                  SelectableText(s, style: dataStyle(context, TradeType.dataSm)),
                  SizedBox(height: t.space2),
                  OutlinedButton(
                    key: Key(chave),
                    onPressed: () async {
                      await Clipboard.setData(ClipboardData(text: s));
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Script copiado')));
                      }
                    },
                    child: const Text('Copiar'),
                  ),
                ],
              ]),
      ),
      actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Fechar'))],
    );
  }
}
