import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import '../widgets/alertas_fw.dart';
import '../widgets/ataques_tv.dart' show rotuloVia, viasSonicwall;
import '../widgets/common.dart';
import '../widgets/exportar.dart';
import '../widgets/ficha.dart';
import '../widgets/grade.dart';
import '../widgets/graficos.dart';
import '../widgets/ips_barrados.dart';
import '../widgets/paginador.dart';
import '../widgets/painel_portas.dart';
import '../widgets/portas_entrada.dart';
import '../widgets/shell.dart' show Indicador;
import '../widgets/tipo_aparelho.dart';

const rotuloEventoFw = {
  'botnet': 'Botnet', 'malware': 'Malware', 'ips': 'IPS', 'geoip': 'Geo-IP', 'login_admin': 'Login admin',
  'login_admin_falha': 'Falha login admin', 'login_vpn': 'Login VPN', 'login_vpn_falha': 'Falha login VPN',
  'config': 'Configuração', 'vpn_tunel': 'Túnel VPN', 'wan': 'Link WAN',
};

const rotuloAlertaFw = {
  'botnet': 'Botnet', 'malware': 'Malware', 'ataque_interno': 'Ataque interno', 'admin_externo': 'Admin de fora',
  'admin_forca_bruta': 'Força bruta', 'config_alterada': 'Configuração alterada', 'surto_ataques': 'Surto de ataques',
  'firewall_mudo': 'Firewall mudo', 'aparelho_novo': 'Aparelho novo', 'tunel_caiu': 'Túnel caiu',
  'vpn_login_estranho': 'Login VPN suspeito', 'wan_caiu': 'Link caiu', 'ip_publico_mudou': 'IP público mudou',
  'failover': 'Failover', 'cpu_alta': 'CPU alta', 'conexoes_surto': 'Surto de conexões',
  'licenca_vencendo': 'Licença vencendo', 'conflito_ip': 'Conflito de IP',
};

const _passos = [
  'Syslog: servidor = IP do NodeBeat na rede do SonicWall, porta 514/UDP, formato Enhanced Syslog.',
  'Enviar: Security Services (IPS, Anti-Virus, Anti-Spyware, Botnet, Geo-IP, Capture ATP), Attacks, '
      'Users/Authentication, System/Administration, VPN e Network (PPPoE, WAN failover).',
  'Não enviar Connections/Traffic nem Content Filter: o NodeBeat não guarda a navegação.',
  'SNMP v2c só leitura, com community própria, liberado para os IPs do NodeBeat na interface LAN.',
  'Opcional: API do SonicOS com autenticação HTTP Basic e um administrador só leitura para o NodeBeat.',
];

/// "De pé há 2 h · ↓ 1,4 MB · ↑ 594,2 KB" com o que o SNMP der; vazio sem nada.
String _trafego(TunelFw x) {
  final desde = x.desde == null ? null : DateTime.tryParse(x.desde!);
  return [
    if (desde != null) 'De pé há ${formatDuration(DateTime.now().difference(desde).inSeconds.clamp(0, 1 << 31))}',
    if (x.rx != null) '↓ ${bytesCurto(x.rx!)}',
    if (x.tx != null) '↑ ${bytesCurto(x.tx!)}',
  ].join(' · ');
}

String _mbps(Object? bps) => '${((bps as num? ?? 0) / 1e6).toStringAsFixed(1).replaceAll('.', ',')} Mbps';

String _data(String? iso) {
  final d = iso == null ? null : DateTime.tryParse(iso);
  if (d == null) return iso ?? '';
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(d.day)}/${two(d.month)}/${d.year}';
}

/// Aba Firewall: cadastro (sem firewall) ou o painel de segurança do SonicWall. Atualiza a cada 15 s.
class FirewallTab extends StatefulWidget {
  const FirewallTab({super.key, required this.api});
  final ApiClient api;

  @override
  State<FirewallTab> createState() => _FirewallTabState();
}

class _FirewallTabState extends State<FirewallTab> {
  static const _intervalo = Duration(seconds: 15);
  Timer? _timer;
  List<Firewall>? _fws;
  String? _erro;
  List<AlertaFw> _alertas = [];
  SaudeFw? _saude;
  List<UsuarioVpn> _vpn = [];
  List<Aparelho> _aparelhos = [];
  List<EventoFw> _eventos = [];
  BlocoPainel? _tops; // ataques à sede em 24 h (o mesmo da TV pública)
  String? _tipo, _ip, _busca;
  String _filtroTipo = 'Todos';

  ApiClient get api => widget.api;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(_intervalo, (_) => _load());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final fws = await api.firewalls();
      if (fws.isEmpty) {
        if (mounted) setState(() { _fws = fws; _erro = null; });
        return;
      }
      final id = fws.first.id;
      // destaque: falha aqui não derruba a tela, o card mostra "—"
      api.topsTv(base: '/tv/sonicwall').then((b) {
        if (mounted) setState(() => _tops = b);
      }).catchError((_) {});
      final r = await Future.wait([
        api.alertasFw(id), api.saudeFw(id), api.vpnFw(id), api.aparelhos(id), api.eventosFw(id, tipo: _tipo, ip: _ip),
      ]);
      if (!mounted) return;
      setState(() {
        _fws = fws;
        _erro = null;
        _alertas = r[0] as List<AlertaFw>;
        _saude = r[1] as SaudeFw;
        _vpn = r[2] as List<UsuarioVpn>;
        _aparelhos = r[3] as List<Aparelho>;
        _eventos = r[4] as List<EventoFw>;
      });
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      setState(() => _erro = errorText(e));
    }
  }

  Future<void> _acao(Future<void> Function() f) async {
    try {
      await f();
      await _load();
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
    }
  }

  /// Card de marca com os ataques barrados na sede (24 h) + alertas, túneis e aparelhos.
  Widget _destaques(TradeTokens t, Firewall fw) {
    final fg = t.fgOnBrand;
    final b = _tops;
    return Grade(minLargura: 200, maxColunas: 5, largos: const {0}, alturaIgual: true, children: [
      Container(
        padding: EdgeInsets.all(t.space6),
        decoration: BoxDecoration(color: t.bgBrand, borderRadius: BorderRadius.circular(t.radiusXl)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          eyebrow('Ataques barrados · 24 h', cor: fg),
          SizedBox(height: t.space2),
          Text(b == null ? '—' : '${b.total}', style: dataStyle(context, TradeType.dataXl).copyWith(color: fg)),
          Text(
            b == null ? 'sem leitura' : [for (final v in viasSonicwall) '${rotuloVia(v)} ${b.porVia[v] ?? 0}'].join(' · '),
            style: dataStyle(context, TradeType.dataSm).copyWith(color: fg),
          ),
        ]),
      ),
      Indicador(rotulo: 'Alertas abertos', valor: '${_alertas.length}', corValor: _alertas.isEmpty ? null : t.warning),
      Indicador(rotulo: 'Túneis VPN', valor: _saude == null ? '—' : '${_saude!.tuneis.length}', dica: 'de pé pelo SNMP'),
      Indicador(rotulo: 'Aparelhos', valor: '${_aparelhos.length}', dica: 'na rede'),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final fws = _fws;
    if (fws == null) {
      return Center(
        child: _erro == null
            ? const CircularProgressIndicator()
            : Text(_erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
      );
    }
    if (fws.isEmpty) return _Cadastro(api: api, aoSalvar: _load);
    final fw = fws.first;
    return ListView(
      padding: EdgeInsets.all(t.space6),
      children: [
        if (_erro != null)
          Padding(
            padding: EdgeInsets.only(bottom: t.space4),
            child: Text(_erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
          ),
        _Status(fw: fw, aoEditar: () async {
          final ok = await showDialog<bool>(context: context, builder: (_) => _Editar(api: api, fw: fw));
          if (ok == true) _load();
        }),
        SizedBox(height: t.space4),
        _destaques(t, fw),
        SizedBox(height: t.space4),
        PortasEntradaCard(api: api, fwId: fw.id),
        SizedBox(height: t.space4),
        IpsBarradosCard(api: api, fwId: fw.id),
        SizedBox(height: t.space4),
        DuasColunas(children: [
          AlertasFwCard(api: api, fwId: fw.id, abertos: _alertas, aoMudar: _load),
          _Saude(saude: _saude, vpn: _vpn),
          _Conflitos(conflitos: _saude?.conflitosIp, aparelhos: _aparelhos),
          _Licencas(fw: fw),
          _Aparelhos(
            aparelhos: _aparelhos,
            busca: _busca,
            aoBuscar: (v) => setState(() => _busca = v),
            filtro: _filtroTipo,
            aoFiltrar: (v) => setState(() => _filtroTipo = v),
            aoApelidar: (a) async {
              final apelido = await showDialog<String?>(context: context, builder: (_) => _Apelido(atual: a.apelido));
              if (apelido != null) _acao(() => api.apelidar(fw.id, a.mac, apelido.isEmpty ? null : apelido));
            },
          ),
          _Eventos(
            eventos: _eventos,
            aparelhos: _aparelhos,
            tipo: _tipo,
            ip: _ip,
            aoFiltrar: (tipo, ip) {
              setState(() { _tipo = tipo; _ip = ip; });
              _load();
            },
          ),
        ]),
      ],
    );
  }
}

class _Status extends StatelessWidget {
  const _Status({required this.fw, required this.aoEditar});
  final Firewall fw;
  final VoidCallback aoEditar;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final ultimo = fw.ultimoEvento == null ? null : DateTime.tryParse(fw.ultimoEvento!);
    final mudo = ultimo == null || DateTime.now().difference(ultimo) >= const Duration(minutes: 30);
    final rel = relativo(fw.ultimoEvento);
    final recebendo = ultimo == null
        ? 'nenhum evento recebido ainda'
        : mudo
            ? 'sem eventos há $rel'
            : 'recebendo · último há $rel';
    final cabecalho = Wrap(
        spacing: t.space3,
        runSpacing: t.space2,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Text('${fw.nome} · ${fw.ip}', style: TradeType.heading3.copyWith(color: t.fgPrimary)),
          Selo(recebendo, mudo ? t.negative : t.positive, ponto: true),
          Selo(
            switch (fw.snmpOk) { true => 'SNMP ok', false => 'SNMP sem resposta', null => 'SNMP aguardando' },
            switch (fw.snmpOk) { true => t.positive, false => t.negative, null => t.fgSecondary },
          ),
          TextButton.icon(onPressed: aoEditar, icon: const Icon(Icons.edit_outlined, size: 16), label: const Text('Editar')),
          ExportarBloqueados(
            rotulo: 'Exportar IPs bloqueados',
            caminho: '/api/firewalls/${fw.id}/bloqueados',
            periodos: periodosBloqueio,
          ),
        ],
      );
    return TradeCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        cabecalho,
        if (fw.ficha != null) ...[SizedBox(height: t.space4), FichaEquipamento(emLinha: true, itens: fichaFirewall(fw.ficha))],
      ]),
    );
  }
}

class _Conflitos extends StatelessWidget {
  const _Conflitos({required this.conflitos, required this.aparelhos});
  final List<({String ip, List<String> macs, String vistoEm})>? conflitos;
  final List<Aparelho> aparelhos;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final c = conflitos;
    final nomes = {for (final a in aparelhos) a.mac.toLowerCase(): a.apelido ?? a.fabricante};
    String mac(String m) => [m, ?nomes[m.toLowerCase()]].join(' · ');
    return TradeCard(
      titulo: 'IPs em conflito',
      recolhivel: true,
      resumo: [
        Selo(c == null ? 'sem leitura' : (c.isEmpty ? 'nenhum' : '${c.length} IP${c.length > 1 ? 's' : ''}'),
            c == null ? t.fgSecondary : (c.isEmpty ? t.positive : t.negative)),
      ],
      child: c == null || c.isEmpty
          ? Text(c == null ? 'O SNMP do SonicWall ainda não respondeu.' : 'Nenhum IP disputado por dois aparelhos na última hora.',
              style: TradeType.bodyMd.copyWith(color: t.fgSecondary))
          : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              for (final x in c)
                Padding(
                  padding: EdgeInsets.symmetric(vertical: t.space2),
                  child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    SizedBox(width: 140, child: Text(x.ip, style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary))),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        for (final m in x.macs) Text(mac(m), style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
                      ]),
                    ),
                    Text('há ${relativo(x.vistoEm)}', style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
                  ]),
                ),
            ]),
    );
  }
}

class _Saude extends StatefulWidget {
  const _Saude({required this.saude, required this.vpn});
  final SaudeFw? saude;
  final List<UsuarioVpn> vpn;

  @override
  State<_Saude> createState() => _SaudeState();
}

/// Banda atual (rx+tx) da interface; 0 sem leitura.
num _bandaAtual(Map<String, dynamic> i) {
  final s = i['serie'] as List;
  return s.isEmpty ? 0 : (s.last['rx_bps'] as num? ?? 0) + (s.last['tx_bps'] as num? ?? 0);
}

class _SaudeState extends State<_Saude> {
  String? _sel; // interface escolhida no desenho; sem escolha, a de mais banda agora

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final saude = widget.saude, vpn = widget.vpn;
    final ifs = saude?.interfaces ?? const <Map<String, dynamic>>[];
    final sel = ifs.where((i) => i['nome'] == _sel).firstOrNull ??
        (ifs.isEmpty ? null : ifs.reduce((x, y) => _bandaAtual(y) > _bandaAtual(x) ? y : x));
    final a = saude?.atual;
    String pct(String k) => a?[k] == null ? '—' : '${a![k]}%';
    final linha = TradeType.bodyMd.copyWith(color: t.fgPrimary);
    final fraco = TradeType.bodyMd.copyWith(color: t.fgSecondary);
    final pontos = [
      for (final p in saude?.serie ?? const <Map<String, dynamic>>[])
        if (DateTime.tryParse('${p['em']}') != null)
          PontoSerie(DateTime.parse('${p['em']}').toLocal(),
              {'cpu': (p['cpu'] as num?)?.toInt() ?? 0, 'ram': (p['ram'] as num?)?.toInt() ?? 0}),
    ];
    return TradeCard(
      titulo: 'Saúde e rede',
      recolhivel: true,
      resumo: [Selo('CPU ${pct('cpu')} · RAM ${pct('ram')}', t.fgSecondary)],
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (a == null)
          Text('Sem leitura SNMP ainda.', style: fraco)
        else
          Wrap(spacing: t.space6, runSpacing: t.space2, children: [
            Text('CPU ${pct('cpu')}', style: linha),
            Text('Memória ${pct('ram')}', style: linha),
            Text('Conexões ${a['conexoes'] ?? '—'}${a['conexoes_max'] == null ? '' : ' de ${a['conexoes_max']}'}',
                style: linha),
          ]),
        if (pontos.length > 1) ...[SizedBox(height: t.space4), GraficoLinha(pontos: pontos, series: const ['cpu', 'ram'])],
        SizedBox(height: t.space4),
        Text('Interfaces', style: TradeType.label.copyWith(color: t.fgSecondary)),
        if (ifs.isNotEmpty) ...[
          SizedBox(height: t.space2),
          PainelPortas(
            emLinha: true,
            portas: [for (final i in ifs) PortaVista(nome: '${i['nome']}', estado: i['up'] == true ? 'up' : 'down')],
            aoTocar: (p) => setState(() => _sel = p.nome),
          ),
        ],
        for (final i in ifs)
          InkWell(
            onTap: () => setState(() => _sel = '${i['nome']}'),
            child: Container(
              color: identical(i, sel) ? t.brandTint : null,
              padding: EdgeInsets.symmetric(vertical: t.space1, horizontal: t.space2),
              margin: EdgeInsets.only(top: t.space1),
              child: Row(children: [
                SizedBox(width: 120, child: Text('${i['nome']}', style: linha)),
                Selo(i['up'] == true ? 'up' : 'down', i['up'] == true ? t.positive : t.fgSecondary),
                SizedBox(width: t.space4),
                if ((i['serie'] as List).isNotEmpty)
                  Text('↓ ${_mbps((i['serie'] as List).last['rx_bps'])} · ↑ ${_mbps((i['serie'] as List).last['tx_bps'])}',
                      style: fraco.copyWith(fontFeatures: const [FontFeature.tabularFigures()])),
              ]),
            ),
          ),
        if (sel != null) ...[SizedBox(height: t.space4), _banda(t, sel)],
        SizedBox(height: t.space4),
        Text('Túneis VPN ativos (${saude?.tuneis.length ?? 0})', style: TradeType.label.copyWith(color: t.fgSecondary)),
        Paginado(itens: [
          for (final x in saude?.tuneis ?? const <TunelFw>[])
            Padding(
              padding: EdgeInsets.only(top: t.space2),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(x.nome == null ? x.peer : '${x.nome} · ${x.peer}', style: linha),
                if (_trafego(x).isNotEmpty) Text(_trafego(x), style: fraco),
              ]),
            ),
        ]),
        SizedBox(height: t.space4),
        Text('Usuários na VPN (${vpn.length})', style: TradeType.label.copyWith(color: t.fgSecondary)),
        for (final u in vpn)
          Padding(
            padding: EdgeInsets.only(top: t.space2),
            child: Text(
                [u.usuario ?? '?', u.ip ?? '', if (u.pais != null) u.pais!, if (u.desde != null) 'desde ${u.desde}']
                    .where((s) => s.isNotEmpty)
                    .join(' · '),
                style: linha),
          ),
      ]),
    );
  }
}

extension on _SaudeState {
  /// Detalhe da interface com o gráfico de ↓/↑ (Mbps; kbps quando o pico é baixo).
  Widget _banda(TradeTokens t, Map<String, dynamic> i) {
    final serie = [for (final p in i['serie'] as List) if (DateTime.tryParse('${p['em']}') != null) p];
    final pico = serie.fold<num>(0, (m, p) => [m, p['rx_bps'] as num? ?? 0, p['tx_bps'] as num? ?? 0].reduce((a, b) => a > b ? a : b));
    final kbps = pico < 10e6, div = kbps ? 1e3 : 1e6;
    final pontos = [
      for (final p in serie)
        PontoSerie(DateTime.parse('${p['em']}').toLocal(),
            {'rx': ((p['rx_bps'] as num? ?? 0) / div).round(), 'tx': ((p['tx_bps'] as num? ?? 0) / div).round()}),
    ];
    return Container(
      key: const Key('detalhe-interface'),
      padding: EdgeInsets.all(t.space4),
      decoration: BoxDecoration(color: t.bgSubtle, borderRadius: BorderRadius.circular(t.radiusMd)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('Interface ${i['nome']}', style: TradeType.heading4.copyWith(color: t.fgPrimary)),
        SizedBox(height: t.space1),
        Text(pontos.length > 1 ? 'Banda em ${kbps ? 'kbps' : 'Mbps'}' : 'Sem leitura de banda nesta interface.',
            style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
        if (pontos.length > 1) ...[SizedBox(height: t.space2), GraficoLinha(pontos: pontos, series: const ['rx', 'tx'])],
      ]),
    );
  }
}

class _Licencas extends StatelessWidget {
  const _Licencas({required this.fw});
  final Firewall fw;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final fraco = TradeType.bodyMd.copyWith(color: t.fgSecondary);
    final Widget corpo;
    if (fw.apiUsuario == null) {
      corpo = Text('API do SonicOS não configurada (opcional). Cadastre o usuário só leitura em Editar.', style: fraco);
    } else if (fw.api == null) {
      corpo = Text('Aguardando a primeira consulta à API.', style: fraco);
    } else if (fw.api != 'ok') {
      corpo = Text('API indisponível: ${fw.api}', style: TradeType.bodyMd.copyWith(color: t.warning));
    } else {
      corpo = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('Firmware: ${fw.versao ?? '—'}', style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
        for (final l in fw.licencas)
          Padding(
            padding: EdgeInsets.only(top: t.space2),
            child: Text('${l.servico} · ${l.venceEm == null ? 'sem vencimento' : 'vence em ${_data(l.venceEm)}'}',
                style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
          ),
      ]);
    }
    return TradeCard(
      titulo: 'Licenças e firmware',
      recolhivel: true,
      resumo: [if (fw.licencas.isNotEmpty) Selo('${fw.licencas.length} licenças', t.fgSecondary)],
      child: corpo,
    );
  }
}

class _Aparelhos extends StatelessWidget {
  const _Aparelhos({
    required this.aparelhos,
    required this.busca,
    required this.aoBuscar,
    required this.aoApelidar,
    required this.filtro,
    required this.aoFiltrar,
  });
  final List<Aparelho> aparelhos;
  final String? busca;
  final String filtro;
  final ValueChanged<String> aoBuscar, aoFiltrar;
  final ValueChanged<Aparelho> aoApelidar;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final q = (busca ?? '').trim().toLowerCase();
    final lista = [
      for (final a in aparelhos)
        if ((q.isEmpty || '${a.nome} ${a.ip} ${a.mac} ${a.fabricante} ${a.tipo}'.toLowerCase().contains(q)) &&
            filtrosTipo[filtro]!(a.tipo))
          a,
    ]..sort((a, b) => b.eventos24h.compareTo(a.eventos24h));
    final agora = DateTime.now();
    return TradeCard(
      titulo: 'Aparelhos',
      recolhivel: true,
      resumo: [Selo('${aparelhos.length}', t.fgSecondary)],
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        TextField(
          decoration: const InputDecoration(labelText: 'Buscar aparelho', prefixIcon: Icon(Icons.search, size: 20)),
          onChanged: aoBuscar,
        ),
        SizedBox(height: t.space3),
        Wrap(spacing: t.space2, runSpacing: t.space2, children: [
          for (final f in filtrosTipo.keys)
            ChoiceChip(
              key: Key('filtro-tipo-$f'),
              label: Text('$f ${aparelhos.where((a) => filtrosTipo[f]!(a.tipo)).length}'),
              selected: f == filtro,
              onSelected: (_) => aoFiltrar(f),
            ),
        ]),
        SizedBox(height: t.space2),
        if (aparelhos.isEmpty)
          Text('A lista vem da tabela ARP do SonicWall pelo SNMP.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        Paginado(itens: [for (final a in lista)
          Padding(
            padding: EdgeInsets.symmetric(vertical: t.space2),
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(a.nome,
                      overflow: TextOverflow.ellipsis,
                      style: TradeType.bodyMd.copyWith(color: t.fgPrimary, fontWeight: FontWeight.w600)),
                  SizedBox(height: t.space1),
                  Wrap(spacing: t.space2, children: [
                    SeloTipo(a.tipo, provavel: a.tipoProvavel),
                    if (agora.difference(DateTime.tryParse(a.vistoPrimeiro ?? '') ?? DateTime(2000)) < const Duration(hours: 24))
                      Selo('novo', t.info),
                  ]),
                ]),
              ),
              SizedBox(width: t.space3),
              SizedBox(width: 160, child: Text(a.mac, style: TradeType.bodySm.copyWith(color: t.fgSecondary))),
              SizedBox(
                width: 110,
                child: Text('${a.eventos24h} eventos 24 h',
                    style: TradeType.bodySm.copyWith(color: a.eventos24h > 0 ? t.warning : t.fgSecondary)),
              ),
              IconButton(
                key: Key('apelidar-${a.mac}'),
                tooltip: 'Apelido',
                icon: const Icon(Icons.edit_outlined, size: 18),
                onPressed: () => aoApelidar(a),
              ),
            ]),
          )]),
      ]),
    );
  }
}

class _Eventos extends StatelessWidget {
  const _Eventos({required this.eventos, required this.aparelhos, required this.tipo, required this.ip, required this.aoFiltrar});
  final List<EventoFw> eventos;
  final List<Aparelho> aparelhos;
  final String? tipo, ip;
  final void Function(String? tipo, String? ip) aoFiltrar;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final comIp = [for (final a in aparelhos) if (a.ip != null) a];
    return TradeCard(
      titulo: 'Últimos eventos de segurança',
      recolhivel: true,
      resumo: [Selo('${eventos.length}', t.fgSecondary)],
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Wrap(spacing: t.space4, runSpacing: t.space2, children: [
          SizedBox(
            width: 220,
            child: DropdownButtonFormField<String?>(
              initialValue: tipo,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Tipo'),
              items: [
                const DropdownMenuItem(value: null, child: Text('Todos')),
                for (final e in rotuloEventoFw.entries) DropdownMenuItem(value: e.key, child: Text(e.value)),
              ],
              onChanged: (v) => aoFiltrar(v, ip),
            ),
          ),
          SizedBox(
            width: 320,
            child: DropdownButtonFormField<String?>(
              initialValue: comIp.any((a) => a.ip == ip) ? ip : null,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Aparelho'),
              items: [
                const DropdownMenuItem(value: null, child: Text('Todos')),
                for (final a in comIp) DropdownMenuItem(value: a.ip, child: Text(a.nome, overflow: TextOverflow.ellipsis)),
              ],
              onChanged: (v) => aoFiltrar(tipo, v),
            ),
          ),
        ]),
        SizedBox(height: t.space2),
        if (eventos.isEmpty)
          Text('Nenhum evento de segurança.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        Paginado(itens: [for (final e in eventos)
          Padding(
            padding: EdgeInsets.symmetric(vertical: t.space2),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              SizedBox(width: 70, child: Text(relativo(e.quando), style: TradeType.bodySm.copyWith(color: t.fgSecondary))),
              SizedBox(width: 150, child: Selo(rotuloEventoFw[e.tipo] ?? e.tipo ?? '?', t.fgSecondary)),
              SizedBox(width: t.space3),
              Expanded(
                child: Text(
                  [e.nome ?? e.internoIp, if (e.externoIp != null) '↔ ${e.externoIp}', e.texto]
                      .whereType<String>()
                      .where((s) => s.isNotEmpty)
                      .join(' · '),
                  style: TradeType.bodyMd.copyWith(color: t.fgPrimary),
                ),
              ),
            ]),
          )]),
      ]),
    );
  }
}

class _Cadastro extends StatefulWidget {
  const _Cadastro({required this.api, required this.aoSalvar});
  final ApiClient api;
  final VoidCallback aoSalvar;

  @override
  State<_Cadastro> createState() => _CadastroState();
}

class _CadastroState extends State<_Cadastro> {
  final _nome = TextEditingController(), _ip = TextEditingController(), _community = TextEditingController();
  bool _busy = false;
  String? _erro;

  @override
  void dispose() {
    _nome.dispose();
    _ip.dispose();
    _community.dispose();
    super.dispose();
  }

  Future<void> _salvar() async {
    setState(() { _busy = true; _erro = null; });
    try {
      await widget.api.criarFirewall(_nome.text.trim(), _ip.text.trim(), community: _community.text.trim());
      widget.aoSalvar();
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      setState(() { _busy = false; _erro = errorText(e); });
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    return ListView(padding: EdgeInsets.all(t.space6), children: [
      TradeCard(
        titulo: 'Cadastrar o firewall',
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(
            width: 420,
            child: Column(children: [
              TextField(controller: _nome, decoration: const InputDecoration(labelText: 'Nome')),
              SizedBox(height: t.space4),
              TextField(controller: _ip, decoration: const InputDecoration(labelText: 'IP da LAN')),
              SizedBox(height: t.space4),
              TextField(
                controller: _community,
                obscureText: true,
                decoration: const InputDecoration(labelText: 'Community SNMP', hintText: 'em branco = public'),
              ),
            ]),
          ),
          if (_erro != null)
            Padding(
              padding: EdgeInsets.only(top: t.space3),
              child: Text(_erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
            ),
          SizedBox(height: t.space4),
          FilledButton(onPressed: _busy ? null : _salvar, child: const Text('Salvar')),
        ]),
      ),
      SizedBox(height: t.space4),
      TradeCard(
        titulo: 'Como configurar o SonicWall',
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          for (final p in _passos)
            Padding(
              padding: EdgeInsets.only(bottom: t.space2),
              child: Text('• $p', style: TradeType.bodyMd.copyWith(color: t.fgPrimary)),
            ),
          Text('O NodeBeat só lê o SonicWall: nada é alterado nele.',
              style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
        ]),
      ),
    ]);
  }
}

class _Editar extends StatefulWidget {
  const _Editar({required this.api, required this.fw});
  final ApiClient api;
  final Firewall fw;

  @override
  State<_Editar> createState() => _EditarState();
}

class _EditarState extends State<_Editar> {
  late final _nome = TextEditingController(text: widget.fw.nome), _ip = TextEditingController(text: widget.fw.ip);
  final _community = TextEditingController(), _apiSenha = TextEditingController();
  late final _apiUsuario = TextEditingController(text: widget.fw.apiUsuario ?? '');
  late final _apiPorta = TextEditingController(text: '${widget.fw.apiPorta}');
  bool _remover = false, _busy = false;
  String? _erro;

  @override
  void dispose() {
    for (final c in [_nome, _ip, _community, _apiUsuario, _apiSenha, _apiPorta]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _salvar() async {
    setState(() { _busy = true; _erro = null; });
    try {
      await widget.api.editarFirewall(widget.fw.id,
          nome: _nome.text.trim(), ip: _ip.text.trim(), community: _community.text.trim(),
          apiUsuario: _apiUsuario.text.trim(), apiSenha: _apiSenha.text,
          apiPorta: int.tryParse(_apiPorta.text.trim()), removerApi: _remover);
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (!mounted || sessionExpired(context, e)) return;
      setState(() { _busy = false; _erro = errorText(e); });
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    return AlertDialog(
      title: const Text('Editar firewall'),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: _nome, decoration: const InputDecoration(labelText: 'Nome')),
            SizedBox(height: t.space4),
            TextField(controller: _ip, decoration: const InputDecoration(labelText: 'IP da LAN')),
            SizedBox(height: t.space4),
            TextField(
              controller: _community,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'Community SNMP', hintText: 'em branco = mantém a atual'),
            ),
            SizedBox(height: t.space4),
            TextField(
              controller: _apiUsuario,
              enabled: !_remover,
              decoration: const InputDecoration(labelText: 'Usuário da API (só leitura, opcional)'),
            ),
            SizedBox(height: t.space4),
            TextField(
              controller: _apiSenha,
              enabled: !_remover,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'Senha da API', hintText: 'em branco = mantém a atual'),
            ),
            SizedBox(height: t.space4),
            TextField(
              controller: _apiPorta,
              enabled: !_remover,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'Porta HTTPS da gerência', hintText: 'a do painel web do SonicWall'),
            ),
            if (widget.fw.apiUsuario != null)
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: _remover,
                onChanged: (v) => setState(() => _remover = v ?? false),
                title: const Text('Remover o acesso à API'),
              ),
            if (_erro != null)
              Padding(
                padding: EdgeInsets.only(top: t.space3),
                child: Text(_erro!, style: TradeType.bodyMd.copyWith(color: t.negative)),
              ),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.of(context).pop(false), child: const Text('Cancelar')),
        FilledButton(onPressed: _busy ? null : _salvar, child: const Text('Salvar')),
      ],
    );
  }
}

/// Devolve o apelido digitado ('' = apagar) ou null se cancelou.
class _Apelido extends StatefulWidget {
  const _Apelido({required this.atual});
  final String? atual;

  @override
  State<_Apelido> createState() => _ApelidoState();
}

class _ApelidoState extends State<_Apelido> {
  late final _c = TextEditingController(text: widget.atual ?? '');

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Apelido do aparelho'),
        content: SizedBox(
          width: 360,
          child: TextField(
            controller: _c,
            maxLength: 40,
            autofocus: true,
            decoration: const InputDecoration(labelText: 'Apelido', hintText: 'em branco = sem apelido'),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancelar')),
          FilledButton(onPressed: () => Navigator.of(context).pop(_c.text.trim()), child: const Text('Salvar')),
        ],
      );
}
