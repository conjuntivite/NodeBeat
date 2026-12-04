import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';
import 'inventario.dart';
import 'paginador.dart';
import 'shell.dart';

const _semRw = "Para alterar esta MK pelo NodeBeat, aplique o script 'permitir alterações' da página Preparar MK e preencha a senha no cadastro.";

String _via(String? v) => v == 'tunel' ? 'pelo túnel' : 'pelo IP público';

List<int>? _ipv4(String s) {
  final p = s.split('.');
  if (p.length != 4 || !p.every((x) => RegExp(r'^\d{1,3}$').hasMatch(x) && int.parse(x) <= 255)) return null;
  return [for (final x in p) int.parse(x)];
}

bool _naFaixa(List<int> ip, String rede) {
  final [base, bits] = rede.split('/');
  int n(List<int> o) => o.fold(0, (a, b) => a * 256 + b);
  final m = bits == '0' ? 0 : (0xFFFFFFFF << (32 - int.parse(bits))) & 0xFFFFFFFF;
  return (n(ip) & m) == (n(_ipv4(base)!) & m);
}

const _privadas = ['10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'];

/// Espelha o `is_global` do backend (Python ipaddress) nas faixas que importam.
const _naoGlobais = [
  ..._privadas, '0.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16', '192.0.0.0/24', '192.0.2.0/24',
  '198.18.0.0/15', '198.51.100.0/24', '203.0.113.0/24', '224.0.0.0/3',
];

bool _ipPrivado(String s) {
  final ip = _ipv4(s);
  return ip != null && _privadas.any((r) => _naFaixa(ip, r));
}

bool _ipPublico(String s) {
  final ip = _ipv4(s);
  return ip != null && !_naoGlobais.any((r) => _naFaixa(ip, r));
}

final _descOk = RegExp(r'^[A-Za-z0-9 ._-]{1,40}$');

/// Base dos cartões de alteração: lê a MK e guarda o resultado da última ação.
abstract class _EstadoAlteracao<W extends StatefulWidget, T> extends State<W> {
  T? dados;
  String? erro, msg;
  bool carregando = false, alerta = false; // alerta: msg de sucesso parcial (cor warning)

  Future<T> buscar();

  Future<void> carregar() => executar(() async => dados = await buscar());

  /// Roda [acao] e mostra o erro (exceto 401) no cartão; [sucesso] vira a mensagem se a ação não definir outra.
  Future<void> executar(Future<void> Function() acao, {String? sucesso}) async {
    setState(() {
      carregando = true;
      erro = null;
      msg = null;
      alerta = false;
    });
    try {
      await acao();
      if (mounted) setState(() => msg ??= sucesso);
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      // 422 por campo: a mensagem do servidor, não o "Requisição inválida" genérico
      setState(() => erro = e is ApiError && e.fields.isNotEmpty ? e.fields.values.join(' · ') : errorText(e));
    } finally {
      if (mounted) setState(() => carregando = false);
    }
  }

  Widget aviso(TradeTokens t, bool temRw) => temRw
      ? const SizedBox.shrink()
      : Padding(
          padding: EdgeInsets.only(bottom: t.space3),
          child: Text(_semRw, style: TradeType.bodyMd.copyWith(color: t.warning)),
        );

  Widget retorno(TradeTokens t) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (erro != null) Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
        if (msg != null) Text(msg!, style: TradeType.bodyMd.copyWith(color: alerta ? t.warning : t.positive)),
      ]);
}

class IpsecCard extends StatefulWidget {
  const IpsecCard({super.key, required this.api, required this.id, required this.temRw, required this.ipsSede});
  final ApiClient api;
  final String id;
  final bool temRw;
  final List<String> ipsSede;

  @override
  State<IpsecCard> createState() => _IpsecCardState();
}

class _IpsecCardState extends _EstadoAlteracao<IpsecCard, List<PeerIpsec>> {
  @override
  Future<List<PeerIpsec>> buscar() async => (await widget.api.peers(widget.id)).peers;

  Future<void> _trocar(PeerIpsec p) async {
    final novo = await showDialog<String>(
      context: context,
      builder: (c) => _TrocarPeerDialog(atual: p.endereco, ipsSede: widget.ipsSede, porDominio: p.porDominio),
    );
    if (!mounted) return;
    if (novo == null) return;
    await executar(() async {
      final r = await widget.api.trocarPeer(widget.id, p.id, novo);
      msg = r.confirmado ? 'Peer trocado ${_via(r.via)}' : 'Enviado; não deu para confirmar';
      if (r.policiesErro.isNotEmpty) msg = '$msg; policy ${r.policiesErro.join(', ')} não foi atualizada';
      alerta = !r.confirmado || r.policiesErro.isNotEmpty;
      dados = await buscar();
    });
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final mono = dataStyle(context, TradeType.dataSm);
    final pode = widget.temRw && !carregando;
    return TradeCard(
      titulo: 'IPsec',
      recolhivel: true,
      resumo: [if (dados != null) Selo('${dados!.length} peers', t.fgSecondary)],
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        aviso(t, widget.temRw),
        OutlinedButton(onPressed: pode ? carregar : null, child: Text(dados == null ? 'Carregar peers' : 'Recarregar peers')),
        SizedBox(height: t.space3),
        if (dados != null && dados!.isEmpty) Text('Nenhum peer.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        for (final p in dados ?? const <PeerIpsec>[])
          Padding(
            padding: EdgeInsets.symmetric(vertical: t.space1),
            child: Wrap(spacing: t.space3, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Text(p.nome ?? p.id, style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
              Text(p.endereco, style: mono),
              if (p.desativado) Selo('desativado', t.fgSecondary),
              if (p.porDominio)
                Text('pelo domínio: sobe sozinho pelo load balance', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
              OutlinedButton(onPressed: pode ? () => _trocar(p) : null, child: const Text('Trocar peer')),
            ]),
          ),
        retorno(t),
      ]),
    );
  }
}

class _TrocarPeerDialog extends StatefulWidget {
  const _TrocarPeerDialog({required this.atual, required this.ipsSede, required this.porDominio});
  final String atual;
  final bool porDominio;
  final List<String> ipsSede;

  @override
  State<_TrocarPeerDialog> createState() => _TrocarPeerDialogState();
}

class _TrocarPeerDialogState extends State<_TrocarPeerDialog> {
  final _ctl = TextEditingController();

  @override
  void dispose() {
    _ctl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final novo = _ctl.text.trim();
    final igual = novo == widget.atual.split('/').first;
    final ok = _ipPublico(novo) && !igual;
    return AlertDialog(
      title: const Text('Trocar peer'),
      content: SizedBox(
        width: 360,
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (widget.porDominio)
            Padding(
              padding: EdgeInsets.only(bottom: t.space3),
              child: Text('Este peer usa domínio e sobe sozinho pelo load balance; trocar para IP fixo tira isso.',
                  style: TradeType.bodyMd.copyWith(color: t.warning)),
            ),
          Wrap(spacing: t.space2, children: [
            for (final ip in widget.ipsSede) ActionChip(label: Text(ip), onPressed: () => setState(() => _ctl.text = ip)),
          ]),
          TextField(
            controller: _ctl,
            style: dataStyle(context, TradeType.dataSm),
            decoration: InputDecoration(
              labelText: 'Novo endereço (IPv4)',
              errorText: novo.isEmpty || ok ? null : (igual ? 'Igual ao atual' : 'Use um IPv4 público'),
            ),
            onChanged: (_) => setState(() {}),
          ),
          SizedBox(height: t.space3),
          Text('Atual: ${widget.atual} → Novo: ${novo.isEmpty ? '—' : novo}', style: dataStyle(context, TradeType.dataSm)),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
        FilledButton(onPressed: ok ? () => Navigator.pop(context, novo) : null, child: const Text('Trocar')),
      ],
    );
  }
}

/// Card único de portas: todas as regras dst-nat (da MK e do NodeBeat), liberar, bloquear e limitar com desfazer.
/// Lê ao vivo ao abrir; linha enxuta (porta → nome em cima, destino e origem embaixo), ações no menu e paginação.
class PortasMkCard extends StatefulWidget {
  const PortasMkCard({super.key, required this.api, required this.id, required this.temRw});
  final ApiClient api;
  final String id;
  final bool temRw;

  @override
  State<PortasMkCard> createState() => _PortasMkCardState();
}

const _filtrosPortas = <(String, bool Function(RegraPorta))>[
  ('Todas', _todas),
  ('Abertas', _abertaFiltro),
  ('Bloqueadas', _bloqueadaFiltro),
  ('NodeBeat', _nodebeatFiltro),
];
bool _todas(RegraPorta r) => true;
bool _abertaFiltro(RegraPorta r) => r.aberta;
bool _bloqueadaFiltro(RegraPorta r) => r.bloqueada;
bool _nodebeatFiltro(RegraPorta r) => r.nodebeat;

class _PortasMkCardState extends _EstadoAlteracao<PortasMkCard, PortasMk> {
  int _filtro = 0;
  String _proto = 'tcp';

  @override
  void initState() {
    super.initState();
    carregar();
  }

  @override
  Future<PortasMk> buscar() => widget.api.portasMk(widget.id);

  String _rotulo(RegraPorta r) => '${r.portaExterna ?? '—'} → ${r.nome.isEmpty ? (r.destino ?? '—') : r.nome}';

  Future<bool> _confirmar(String titulo, String texto, String acao) async =>
      await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text(titulo),
          content: Text(texto),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancelar')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(acao)),
          ],
        ),
      ) ??
      false;

  Future<void> _acao(RegraPorta r, String acao, {String? ip}) => executar(() async {
        final String? via;
        try {
          via = await widget.api.acaoPorta(widget.id, acao, r, ip: ip);
        } catch (_) {
          try {
            dados = await buscar(); // pode ter ficado pela metade: mostra o que a MK tem agora
          } catch (_) {}
          rethrow;
        }
        msg = '${_rotulo(r)}: ${switch (acao) {
          'bloquear' => 'bloqueada',
          'desbloquear' => 'desbloqueada',
          'limitar' => 'limitada a $ip',
          _ => 'aberta de novo para todos',
        }} ${_via(via)}';
        dados = await buscar();
      });

  Future<void> _bloquear(RegraPorta r) async {
    if (!await _confirmar('Bloquear porta', 'Bloquear ${_rotulo(r)}? A regra fica desativada na MK, com o motivo no '
        'comentário, e volta com um clique em Desfazer.', 'Bloquear')) {
      return;
    }
    if (mounted) await _acao(r, 'bloquear');
  }

  Future<void> _deslimitar(RegraPorta r) async {
    if (!await _confirmar('Abrir para todos', '${_rotulo(r)} volta a aceitar qualquer IP da internet, '
        'não só ${r.soDe ?? 'o IP limitado'}.', 'Abrir para todos')) {
      return;
    }
    if (mounted) await _acao(r, 'deslimitar');
  }

  Future<void> _limitar(RegraPorta r) async {
    final ip = await showDialog<String>(context: context, builder: (c) => _LimitarDialog(rotulo: _rotulo(r)));
    if (ip != null && mounted) await _acao(r, 'limitar', ip: ip);
  }

  Future<void> _remover(RegraPorta r) async {
    if (!await _confirmar('Remover liberação', "Remover a liberação '${r.nome}' da MK?", 'Remover')) return;
    if (!mounted) return;
    await executar(() async {
      await widget.api.removerLiberacao(widget.id, r.nome);
      dados = await buscar();
    }, sucesso: 'Liberação removida');
  }

  Future<void> _liberar() async {
    var ips = const <IpVisto>[];
    try {
      ips = await widget.api.ips(widget.id);
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return; // sem sugestões, o campo continua livre
    }
    if (!mounted) return;
    final f = await showDialog<_Form>(context: context, builder: (c) => _LiberarDialog(ips: [for (final i in ips) i.ip]));
    if (f == null || !mounted) return;
    await executar(() async {
      final r = await widget.api.liberarPorta(widget.id,
          protocolo: f.protocolo, portaExterna: f.externa, ipInterno: f.ip, portaInterna: f.interna, descricao: f.descricao,
          soDe: f.soDe);
      msg = 'Porta liberada ${_via(r.via)}${r.wan != null ? ' · WAN ${r.wan}' : ''}'
          '${r.avisos.isEmpty ? '' : ' · ${r.avisos.join(' · ')}'}';
      dados = await buscar();
    });
  }

  Widget _linha(TradeTokens t, RegraPorta r, bool pode) {
    final mono = dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary);
    final fraco = TradeType.bodySm.copyWith(color: t.fgSecondary);
    final acesso = !r.ativa
        ? (r.bloqueada ? 'sem acesso enquanto bloqueada' : 'sem acesso')
        : r.soDe != null ? 'só de ${r.soDe}' : r.lista != null ? 'lista ${r.lista}' : 'aberta para todos';
    final desfazer = r.bloqueada ? 'desbloquear' : r.limitada ? 'deslimitar' : null;
    final menu = <(String, VoidCallback)>[
      if (!r.bloqueada && r.ativa) ('Bloquear', () => _bloquear(r)),
      if (!r.nodebeat && r.aberta) ('Limitar a um IP', () => _limitar(r)),
      if (r.bloqueada && r.limitada) ('Desfazer limitação', () => _deslimitar(r)),
      if (r.nodebeat) ('Remover', () => _remover(r)),
    ];
    return Padding(
      padding: EdgeInsets.symmetric(vertical: t.space2),
      child: Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Wrap(spacing: t.space2, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Text(_rotulo(r), style: mono),
              Selo(r.nodebeat ? 'NodeBeat' : 'da MK', t.fgSecondary),
              if (r.bloqueada) Selo('bloqueada', t.negative) else if (!r.ativa) Selo('desativada', t.fgSecondary),
              if (r.limitada && !r.bloqueada) Selo('limitada', t.info),
            ]),
            SizedBox(height: t.space1),
            Text('${r.destino ?? '—'}:${r.portaInterna ?? r.portaExterna ?? '—'} · ${r.protocolos.join('+').toUpperCase()} · $acesso',
                style: fraco),
          ]),
        ),
        if (desfazer != null)
          TextButton(
            onPressed: pode ? () => desfazer == 'deslimitar' ? _deslimitar(r) : _acao(r, desfazer) : null, // desbloquear: 1 clique
            child: Text('Desfazer', semanticsLabel: 'Desfazer ${_rotulo(r)}'),
          ),
        if (menu.isNotEmpty)
          PopupMenuButton<int>(
            tooltip: 'Ações de ${_rotulo(r)}',
            enabled: pode,
            icon: const Icon(Icons.more_vert, size: 20),
            onSelected: (i) => menu[i].$2(),
            itemBuilder: (_) => [for (final (i, m) in menu.indexed) PopupMenuItem(value: i, child: Text(m.$1))],
          ),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final pode = widget.temRw && !carregando;
    final regras = dados?.regras ?? const <RegraPorta>[];
    final filtradas = regras.where(_filtrosPortas[_filtro].$2).toList();
    final servicos = [...?dados?.servicos.where((s) => s.ativo)];
    return TradeCard(
      titulo: 'Portas',
      recolhivel: true,
      resumo: [
        if (dados != null) Selo('${regras.length} regras', regras.any((r) => r.aberta) ? t.warning : t.fgSecondary),
        if (regras.any((r) => r.bloqueada)) Selo('${regras.where((r) => r.bloqueada).length} bloqueadas', t.negative),
      ],
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        aviso(t, widget.temRw),
        Wrap(spacing: t.space2, runSpacing: t.space2, children: [
          FilledButton(onPressed: pode ? _liberar : null, child: const Text('Liberar porta')),
          OutlinedButton(onPressed: carregando ? null : carregar, child: const Text('Recarregar')),
        ]),
        SizedBox(height: t.space4),
        if (dados != null && regras.isNotEmpty)
          Align(
            alignment: Alignment.centerLeft,
            child: AbasPilula(
              itens: [for (final f in _filtrosPortas) '${f.$1} · ${regras.where(f.$2).length}'],
              valor: _filtro,
              aoMudar: (i) => setState(() => _filtro = i),
            ),
          ),
        if (dados != null && regras.isEmpty)
          Text('Nenhum redirecionamento de porta nesta MK.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
        else if (dados != null && filtradas.isEmpty)
          Padding(
            padding: EdgeInsets.only(top: t.space3),
            child: Text('Nenhuma regra neste filtro.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
          ),
        if (filtradas.isNotEmpty)
          Paginado(key: ValueKey(_filtro), porPagina: 10, itens: [for (final r in filtradas) _linha(t, r, pode)]),
        SizedBox(height: t.space2),
        retorno(t),
        if (servicos.isNotEmpty) ...[
          SizedBox(height: t.space4),
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            shape: const Border(),
            collapsedShape: const Border(),
            title: Text('Serviços da MK · ${servicos.length}', style: TradeType.label.copyWith(color: t.fgSecondary)),
            children: [
              for (final s in servicos)
                Padding(
                  padding: EdgeInsets.symmetric(vertical: t.space1),
                  child: Row(children: [
                    Expanded(child: Text('${s.nome} ${s.porta ?? ''}'.trim(), style: dataStyle(context, TradeType.dataSm))),
                    if (s.aberto) Selo('aberto para todos', t.warning),
                  ]),
                ),
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton(
                  onPressed: () => Navigator.of(context).pushNamed('/seguranca/${widget.id}'),
                  child: const Text('Corrigir em Segurança'),
                ),
              ),
            ],
          ),
        ],
        SizedBox(height: t.space4),
        ConferirCampo(
          label: 'Conferir porta',
          numerico: true,
          conferir: (v) => widget.api.conferirPorta(widget.id, int.tryParse(v) ?? -1, _proto),
          trailing: StatefulBuilder(
            builder: (c, setS) => SegmentedButton<String>(
              segments: const [
                ButtonSegment(value: 'tcp', label: Text('TCP')),
                ButtonSegment(value: 'udp', label: Text('UDP')),
              ],
              selected: {_proto},
              onSelectionChanged: (v) => setS(() => _proto = v.first),
            ),
          ),
        ),
      ]),
    );
  }
}

class _LimitarDialog extends StatefulWidget {
  const _LimitarDialog({required this.rotulo});
  final String rotulo;

  @override
  State<_LimitarDialog> createState() => _LimitarDialogState();
}

class _LimitarDialogState extends State<_LimitarDialog> {
  final _ip = TextEditingController();

  @override
  void dispose() {
    _ip.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ip = _ip.text.trim();
    final ok = _ipPublico(ip);
    return AlertDialog(
      title: const Text('Limitar a um IP'),
      content: SizedBox(
        width: 380,
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('${widget.rotulo} passa a aceitar só este IP externo. Desfazer volta a deixar aberta para todos.'),
          TextField(
            controller: _ip,
            decoration: InputDecoration(labelText: 'IP externo', errorText: ip.isEmpty || ok ? null : 'Use um IPv4 público'),
            onChanged: (_) => setState(() {}),
          ),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
        FilledButton(onPressed: ok ? () => Navigator.pop(context, ip) : null, child: const Text('Limitar')),
      ],
    );
  }
}

class _Form {
  _Form(this.protocolo, this.externa, this.ip, this.interna, this.descricao, this.soDe);
  final String protocolo, ip, descricao;
  final int externa, interna;
  final String? soDe; // só este IP externo acessa (vazio = todos)
}

class _LiberarDialog extends StatefulWidget {
  const _LiberarDialog({required this.ips});
  final List<String> ips;

  @override
  State<_LiberarDialog> createState() => _LiberarDialogState();
}

class _LiberarDialogState extends State<_LiberarDialog> {
  final _ext = TextEditingController(), _ip = TextEditingController(), _int = TextEditingController(), _desc = TextEditingController(),
      _soDe = TextEditingController();
  String _proto = 'tcp';

  @override
  void dispose() {
    for (final c in [_ext, _ip, _int, _desc, _soDe]) {
      c.dispose();
    }
    super.dispose();
  }

  int? _porta(String s) {
    final n = int.tryParse(s.trim());
    return n != null && n >= 1 && n <= 65535 ? n : null;
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final externa = _porta(_ext.text);
    final interna = _int.text.trim().isEmpty ? externa : _porta(_int.text);
    final ip = _ip.text.trim(), desc = _desc.text.trim(), soDe = _soDe.text.trim();
    final valido = externa != null && interna != null && _ipPrivado(ip) && _descOk.hasMatch(desc) && (soDe.isEmpty || _ipPublico(soDe));
    String? erroSe(String texto, bool ok, String msg) => texto.trim().isEmpty || ok ? null : msg;
    Widget campo(TextEditingController c, String label, {bool num = false, String? erro, String? ajuda, int? max}) => TextField(
          controller: c,
          keyboardType: num ? TextInputType.number : TextInputType.text,
          maxLength: max,
          decoration: InputDecoration(labelText: label, errorText: erro, helperText: ajuda),
          onChanged: (_) => setState(() {}),
        );
    return AlertDialog(
      title: const Text('Liberar porta'),
      content: SizedBox(
        width: 380,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Wrap(spacing: t.space2, children: [
              for (final p in const ['tcp', 'udp', 'ambos'])
                ChoiceChip(label: Text(p), selected: _proto == p, onSelected: (_) => setState(() => _proto = p)),
            ]),
            campo(_ext, 'Porta externa', num: true, erro: erroSe(_ext.text, externa != null, 'Porta de 1 a 65535')),
            campo(_ip, 'IP interno', erro: erroSe(ip, _ipPrivado(ip), 'Use um IPv4 privado')),
            Wrap(spacing: t.space2, children: [
              for (final s in widget.ips.take(8)) ActionChip(label: Text(s), onPressed: () => setState(() => _ip.text = s)),
            ]),
            campo(_int, 'Porta interna (padrão: a externa)', num: true,
                erro: erroSe(_int.text, _porta(_int.text) != null, 'Porta de 1 a 65535')),
            campo(_desc, 'Descrição', ajuda: 'sem acentos', max: 40,
                erro: erroSe(desc, _descOk.hasMatch(desc), 'Só letras sem acento, números, espaço, . _ -')),
            campo(_soDe, 'Permitir só deste IP externo (opcional)', ajuda: 'vazio = qualquer IP',
                erro: erroSe(soDe, _ipPublico(soDe), 'Use um IPv4 público')),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
        FilledButton(
          onPressed: valido ? () => Navigator.pop(context, _Form(_proto, externa, ip, interna, desc, soDe.isEmpty ? null : soDe)) : null,
          child: const Text('Liberar'),
        ),
      ],
    );
  }
}
