import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';
import 'inventario.dart';
import 'paginador.dart';

/// Faixas de IP da MK (antes a tela "Faixas de IP"): redes lidas, sobreposições com outras MKs, conferir uma faixa
/// antes de usar (compara com todas as MKs e a sede) e as redes criadas pelo NodeBeat (criar, separar, remover).
class FaixasMkCard extends StatefulWidget {
  const FaixasMkCard({super.key, required this.api, required this.id, this.temRw = false});
  final ApiClient api;
  final String id;
  final bool temRw;

  @override
  State<FaixasMkCard> createState() => _FaixasMkCardState();
}

class _FaixasMkCardState extends State<FaixasMkCard> with Carrega<FaixasMkCard, FaixasData> {
  RedesMk? _redes;
  String? _erroRedes, _msg;
  bool _alerta = false, _ocupado = false;

  @override
  void initState() {
    super.initState();
    _lerRedes();
  }

  @override
  Future<FaixasData> buscar() => widget.api.faixas();

  Future<void> _lerRedes() async {
    try {
      final r = await widget.api.redesMk(widget.id);
      if (mounted) {
        setState(() {
          _redes = r;
          _erroRedes = null;
        });
      }
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      setState(() => _erroRedes = 'Redes da MK: ${errorText(e)}');
    }
  }

  /// Roda a escrita, mostra o resultado e relê (a MK pode ter ficado pela metade).
  Future<void> _escrever(Future<String> Function() acao) async {
    setState(() {
      _ocupado = true;
      _msg = null;
    });
    try {
      final m = await acao();
      if (mounted) {
        setState(() {
          _msg = m;
          _alerta = m.contains('SonicWall') || m.contains('frágil');
        });
      }
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      setState(() {
        _msg = errorText(e);
        _alerta = true;
      });
    } finally {
      await _lerRedes();
      await carregar();
      if (mounted) setState(() => _ocupado = false);
    }
  }

  Future<void> _criar() async {
    final r = _redes;
    if (r == null) return;
    final p = await showDialog<_PedidoRede>(context: context, builder: (_) => _CriarRedeDialog(interfaces: r.interfaces));
    if (p == null || !mounted) return;
    await _escrever(() async {
      final avisos = await widget.api.criarRede(widget.id,
          nome: p.nome, cidr: p.cidr, modo: p.modo, interface: p.interface, vlanId: p.vlan, separada: p.separada);
      return ['Rede ${p.nome} criada', ...avisos].join(' · ');
    });
  }

  Future<void> _remover(RedeCriada c) async {
    final ok = await showDialog<bool>(
          context: context,
          builder: (d) => AlertDialog(
            title: const Text('Remover rede'),
            content: Text('Remover a rede ${c.nome} (${c.cidr}) da MK? Sai tudo que o NodeBeat criou para ela: '
                'endereço, DHCP, bloqueios e o caminho da sede. Aparelhos nessa rede perdem a conexão.'),
            actions: [
              TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancelar')),
              FilledButton(onPressed: () => Navigator.pop(d, true), child: const Text('Remover')),
            ],
          ),
        ) ??
        false;
    if (!ok || !mounted) return;
    await _escrever(() async {
      await widget.api.removerRede(widget.id, c.nome);
      return 'Rede ${c.nome} removida';
    });
  }

  Future<void> _separar(RedeCriada c) => _escrever(() async {
        await widget.api.separarRede(widget.id, c.nome, !c.separada);
        return c.separada ? 'Rede ${c.nome} agora se enxerga com as outras' : 'Rede ${c.nome} separada das outras';
      });

  Future<void> _sede(RedeCriada c) => _escrever(() async {
        final ligar = c.sede != 'ligada';
        await widget.api.ligarSedeRede(widget.id, c.nome, ligar);
        return ligar ? 'Acesso da sede à rede ${c.nome} ligado' : 'Acesso da sede à rede ${c.nome} desligado';
      });

  Widget _criada(TradeTokens t, RedeCriada c) {
    final inteira = c.cidr != null;
    final estado = inteira
        ? [c.interface ?? '—', if (c.dhcp) 'DHCP', c.separada ? 'separada' : 'se enxerga com as outras',
            if (c.sede != null) 'acesso da sede ${c.sede == 'ligada' ? 'ligado' : 'desligado'}']
        : ['a criação ficou pela metade: remova e crie de novo'];
    final menu = <(String, VoidCallback)>[
      if (inteira) (c.separada ? 'Juntar com as outras redes' : 'Separar das outras redes', () => _separar(c)),
      if (inteira && c.sede != null)
        (c.sede == 'ligada' ? 'Desligar acesso da sede' : 'Ligar acesso da sede', () => _sede(c)),
      ('Remover rede', () => _remover(c)),
    ];
    return Padding(
      padding: EdgeInsets.symmetric(vertical: t.space1),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(inteira ? '${c.nome} · ${c.cidr}' : c.nome,
                style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary)),
            Text(estado.join(' · '), style: TradeType.bodySm.copyWith(color: inteira ? t.fgSecondary : t.warning)),
          ]),
        ),
        PopupMenuButton<int>(
          tooltip: 'Ações da rede ${c.nome}',
          enabled: widget.temRw && !_ocupado,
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
    final mk = dados?.mks.where((m) => m.id == widget.id).firstOrNull;
    final sobre = [
      for (final s in dados?.sobreposicoes ?? const <Sobreposicao>[])
        if (mk != null && s.a == mk.nome) '${s.redeA} sobrepõe ${s.b} (${s.redeB})'
        else if (mk != null && s.b == mk.nome) '${s.redeB} sobrepõe ${s.a} (${s.redeA})',
    ];
    final redes = mk?.redes ?? const <FaixaRede>[];
    final criadas = _redes?.criadas ?? const <RedeCriada>[];
    return TradeCard(
      titulo: 'Faixas de IP',
      recolhivel: true,
      resumo: [
        if (mk != null) Selo('${redes.length} redes', t.fgSecondary),
        if (sobre.isNotEmpty) Selo('${sobre.length} sobrepostas', t.warning),
      ],
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (erro != null) Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
        if (dados != null && redes.isEmpty)
          Text('Sem redes lidas. Use "Atualizar inventário".', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        if (redes.isNotEmpty)
          Paginado(porPagina: 10, itens: [
            for (final r in redes)
              Padding(
            padding: EdgeInsets.symmetric(vertical: t.space1),
            child: Row(children: [
              Expanded(child: Text(r.rede, style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary))),
              if (r.interface != null) Text(r.interface!, style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
              if (r.tunel) Padding(padding: EdgeInsets.only(left: t.space2), child: Selo('túnel', t.info)),
            ]),
          ),
          ]),
        for (final s in sobre)
          Padding(
            padding: EdgeInsets.only(top: t.space2),
            child: Text(s, style: TradeType.bodyMd.copyWith(color: t.warning)),
          ),
        SizedBox(height: t.space4),
        ConferirCampo(label: 'Conferir faixa antes de usar (ex.: 10.30.0.0/24)', conferir: widget.api.conferirFaixa),
        SizedBox(height: t.space6),
        eyebrow('Redes criadas pelo NodeBeat', cor: t.fgSecondary),
        SizedBox(height: t.space2),
        if (_erroRedes != null) Text(_erroRedes!, style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
        if (_redes != null && criadas.isEmpty)
          Text('Nenhuma ainda.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        if (criadas.isNotEmpty) Paginado(porPagina: 10, itens: [for (final c in criadas) _criada(t, c)]),
        if (_msg != null)
          Padding(
            padding: EdgeInsets.only(top: t.space2),
            child: Text(_msg!, style: TradeType.bodyMd.copyWith(color: _alerta ? t.warning : t.positive)),
          ),
        SizedBox(height: t.space3),
        Align(
          alignment: Alignment.centerLeft,
          child: FilledButton(
            onPressed: widget.temRw && _redes != null && !_ocupado ? _criar : null,
            child: const Text('Criar rede'),
          ),
        ),
      ]),
    );
  }
}

class _PedidoRede {
  _PedidoRede(this.nome, this.cidr, this.modo, this.interface, this.vlan, this.separada);
  final String nome, cidr, modo, interface;
  final int? vlan;
  final bool separada;
}

final _nomeOk = RegExp(r'^[A-Za-z0-9_-]{1,20}$');

/// "192.168.70.0/24" privada e de /16 a /29 (o servidor confere de novo, com as outras MKs e a sede).
bool faixaValida(String s) {
  final m = RegExp(r'^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})/(\d{1,2})$').firstMatch(s.trim());
  if (m == null) return false;
  final o = [for (var i = 1; i <= 4; i++) int.parse(m.group(i)!)];
  final bits = int.parse(m.group(5)!);
  if (o.any((x) => x > 255) || bits < 16 || bits > 29) return false;
  return o[0] == 10 || (o[0] == 172 && o[1] >= 16 && o[1] <= 31) || (o[0] == 192 && o[1] == 168);
}

class _CriarRedeDialog extends StatefulWidget {
  const _CriarRedeDialog({required this.interfaces});
  final List<({String nome, String tipo, bool livre})> interfaces;

  @override
  State<_CriarRedeDialog> createState() => _CriarRedeDialogState();
}

class _CriarRedeDialogState extends State<_CriarRedeDialog> {
  final _nome = TextEditingController(), _cidr = TextEditingController(), _vlan = TextEditingController();
  String _modo = 'porta';
  String? _iface;
  bool _separada = true;

  @override
  void dispose() {
    for (final c in [_nome, _cidr, _vlan]) {
      c.dispose();
    }
    super.dispose();
  }

  List<String> get _opcoes => [
        for (final i in widget.interfaces)
          if (switch (_modo) { 'porta' => i.livre, 'bridge' => i.tipo == 'bridge', _ => i.tipo == 'bridge' || i.tipo == 'ether' })
            i.nome,
      ];

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final nome = _nome.text.trim(), cidr = _cidr.text.trim();
    final vlan = int.tryParse(_vlan.text.trim());
    final iface = _opcoes.contains(_iface) ? _iface : null;
    final valido = _nomeOk.hasMatch(nome) && faixaValida(cidr) && iface != null &&
        (_modo != 'vlan' || (vlan != null && vlan >= 2 && vlan <= 4094));
    String? erro(String txt, bool ok, String m) => txt.isEmpty || ok ? null : m;
    final aviso = switch (_modo) {
      'bridge' => 'Mesmo cabo: um aparelho pode trocar o próprio IP e entrar na outra rede (separação frágil). Sem DHCP.',
      'vlan' => 'A VLAN também precisa existir nos switches entre a MK e os aparelhos.',
      _ => null,
    };
    return AlertDialog(
      title: const Text('Criar rede'),
      content: SizedBox(
        width: 400,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            TextField(
              controller: _nome,
              maxLength: 20,
              decoration: InputDecoration(labelText: 'Nome (ex.: gerencia)',
                  errorText: erro(nome, _nomeOk.hasMatch(nome), 'Letras sem acento, números, - ou _')),
              onChanged: (_) => setState(() {}),
            ),
            TextField(
              controller: _cidr,
              decoration: InputDecoration(labelText: 'Faixa (ex.: 192.168.70.0/24)',
                  errorText: erro(cidr, faixaValida(cidr), 'Faixa privada, de /16 a /29')),
              onChanged: (_) => setState(() {}),
            ),
            SizedBox(height: t.space3),
            Text('Onde ligar', style: TradeType.label.copyWith(color: t.fgSecondary)),
            SizedBox(height: t.space1),
            Wrap(spacing: t.space2, children: [
              for (final (v, r) in const [('porta', 'Porta livre'), ('vlan', 'VLAN'), ('bridge', 'Mesmo cabo')])
                ChoiceChip(label: Text(r), selected: _modo == v, onSelected: (_) => setState(() => _modo = v)),
            ]),
            SizedBox(height: t.space2),
            DropdownButtonFormField<String>(
              key: const Key('interface-rede'),
              initialValue: iface,
              decoration: InputDecoration(labelText: _modo == 'vlan' ? 'Sobre a interface' : 'Interface',
                  helperText: _modo == 'porta' && _opcoes.isEmpty ? 'Nenhuma porta livre nesta MK' : null),
              items: [for (final o in _opcoes) DropdownMenuItem(value: o, child: Text(o))],
              onChanged: (v) => setState(() => _iface = v),
            ),
            if (_modo == 'vlan')
              TextField(
                controller: _vlan,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(labelText: 'Número da VLAN (2 a 4094)',
                    errorText: erro(_vlan.text.trim(), vlan != null && vlan >= 2 && vlan <= 4094, 'De 2 a 4094')),
                onChanged: (_) => setState(() {}),
              ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Separada das outras redes da MK'),
              subtitle: Text(_separada ? 'Sem ping entre ela e as outras' : 'Ela e as outras se enxergam'),
              value: _separada,
              onChanged: (v) => setState(() => _separada = v),
            ),
            Text('Acesso da sede: o caminho pela VPN é criado desligado. Inclua a rede na VPN desta MK no SonicWall '
                'e depois use "Ligar acesso da sede" no menu da rede.', style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
            if (aviso != null)
              Padding(
                padding: EdgeInsets.only(top: t.space2),
                child: Text(aviso, style: TradeType.bodySm.copyWith(color: t.warning)),
              ),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
        FilledButton(
          onPressed: valido
              ? () => Navigator.pop(context, _PedidoRede(nome, cidr, _modo, iface, _modo == 'vlan' ? vlan : null, _separada))
              : null,
          child: const Text('Criar'),
        ),
      ],
    );
  }
}
