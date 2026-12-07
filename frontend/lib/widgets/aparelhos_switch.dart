import 'dart:math';

import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'barra_carregamento.dart';
import 'common.dart';
import 'grade.dart';
import 'paginador.dart';

const ressalvaIpsLivres = 'Aparelho desligado com IP fixo não aparece: livre quer dizer sem uso visto';

/// "Gi1/0/1–3, 5 · Te1/0/25": agrupa pelo prefixo (o nome sem o número do fim) e junta sequências.
String resumirPortas(List<String> nomes) {
  if (nomes.isEmpty) return 'nenhuma';
  final grupos = <String, List<int>>{};
  for (final n in nomes) {
    final m = RegExp(r'^(.*?)(\d+)$').firstMatch(n);
    if (m == null) {
      grupos.putIfAbsent(n, () => []);
    } else {
      grupos.putIfAbsent(m.group(1)!, () => []).add(int.parse(m.group(2)!));
    }
  }
  return grupos.entries.map((g) {
    final ns = g.value..sort();
    final partes = <String>[];
    for (var i = 0; i < ns.length; i++) {
      var j = i;
      while (j + 1 < ns.length && ns[j + 1] == ns[j] + 1) {
        j++;
      }
      partes.add(i == j ? '${ns[i]}' : '${ns[i]}–${ns[j]}');
      i = j;
    }
    return ns.isEmpty ? g.key : '${g.key}${partes.join(', ')}';
  }).join(' · ');
}

/// ".197–.225" quando as duas pontas estão na mesma /24; senão os IPs inteiros.
String curtoFaixa(String de, String ate) {
  final a = de.split('.'), b = ate.split('.');
  final mesma = a.length == 4 && b.length == 4 && a.take(3).join('.') == b.take(3).join('.');
  if (!mesma) return de == ate ? de : '$de–$ate';
  return de == ate ? '.${a[3]}' : '.${a[3]}–.${b[3]}';
}

/// Balão de um traço da barra de portas.
String dicaPorta(String nome, String estado, AparelhosSwitch d) {
  if (estado == 'livre') return 'Porta $nome · livre';
  if (estado == 'uplink') {
    final n = d.uplinks.where((u) => u.porta == nome).map((u) => u.n).firstOrNull;
    return 'Porta $nome · outro switch${n != null ? ' · $n aparelhos atrás' : ''}';
  }
  final aqui = d.aparelhos.where((a) => a.porta == nome).toList();
  if (aqui.isEmpty) return 'Porta $nome · em uso';
  final a = aqui.first;
  final quem = [a.ip, a.nome ?? (a.ip == null ? a.fabricante ?? a.mac : null)].whereType<String>().join(' ');
  return 'Porta $nome · em uso · $quem${aqui.length > 1 ? ' e mais ${aqui.length - 1}' : ''}';
}

/// Balão de um traço da barra de IPs (um endereço).
String dicaIp(String ip, bool livre, AparelhosSwitch d) {
  if (livre) return '$ip · livre';
  final a = d.aparelhos.where((a) => a.ip == ip).firstOrNull;
  return a == null ? '$ip · em uso' : '$ip · em uso · ${a.nome ?? a.fabricante ?? a.mac} · porta ${a.porta}';
}

String _ipTxt(int v) => [24, 16, 8, 0].map((s) => (v >> s) & 255).join('.');

/// Traço da barra: cresce um pouco com o mouse em cima e mostra o balão.
class _Traco extends StatefulWidget {
  const _Traco({required this.cor, required this.dica});
  final Color cor;
  final String dica;

  @override
  State<_Traco> createState() => _TracoState();
}

class _TracoState extends State<_Traco> {
  bool _sobre = false;

  @override
  Widget build(BuildContext context) => Tooltip(
        message: widget.dica,
        waitDuration: const Duration(milliseconds: 150),
        child: MouseRegion(
          onEnter: (_) => setState(() => _sobre = true),
          onExit: (_) => setState(() => _sobre = false),
          child: AnimatedScale(
            scale: _sobre ? 1.35 : 1,
            duration: const Duration(milliseconds: 120),
            child: DecoratedBox(decoration: BoxDecoration(color: widget.cor, borderRadius: BorderRadius.circular(2))),
          ),
        ),
      );
}

int _ipInt(String ip) => ip.split('.').fold(0, (v, o) => v * 256 + int.parse(o));

/// Aparelhos ligados ao switch (lote 5a, versão C): números no topo, faixa livre em barras e a lista com filtro.
class AparelhosSwitchCard extends StatefulWidget {
  const AparelhosSwitchCard({super.key, required this.api, required this.id});
  final ApiClient api;
  final String id;

  @override
  State<AparelhosSwitchCard> createState() => _AparelhosSwitchCardState();
}

class _AparelhosSwitchCardState extends State<AparelhosSwitchCard> with Carrega<AparelhosSwitchCard, AparelhosSwitch> {
  String _filtro = '';
  bool _todasFaixas = false;

  @override
  Future<AparelhosSwitch> buscar() => widget.api.aparelhosSwitch(widget.id);

  static String _norm(String? s) => (s ?? '').toLowerCase().replaceAll(':', '');

  bool _casa(AparelhoSwitch a) {
    final f = _norm(_filtro.trim());
    return f.isEmpty || [a.ip, a.mac, a.nome].any((c) => _norm(c).contains(f));
  }

  TextStyle _num(TextStyle s, Color c) => s.copyWith(color: c, fontFeatures: const [FontFeature.tabularFigures()]);

  Widget _numero(TradeTokens t, String rotulo, String valor, {String? de, String? sub}) => Container(
        padding: EdgeInsets.all(t.space4),
        decoration: BoxDecoration(
            color: t.bgElevated, border: Border.all(color: t.borderSubtle), borderRadius: BorderRadius.circular(t.radiusLg)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(rotulo, style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
          SizedBox(height: t.space1),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Text.rich(TextSpan(children: [
              TextSpan(text: valor, style: _num(TradeType.dataLg, t.fgPrimary)),
              if (de != null) TextSpan(text: ' $de', style: _num(TradeType.bodyMd, t.fgMuted)),
            ])),
          ),
          if (sub != null) Text(sub, style: _num(TradeType.bodySm, t.fgMuted)),
        ]),
      );

  /// Barra de traços iguais; cada traço tem cor e balão.
  Widget _barra(List<({Color cor, String dica})> tracos, {double gap = 2}) => SizedBox(
        height: 18,
        child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          for (var i = 0; i < tracos.length; i++) ...[
            if (i > 0) SizedBox(width: gap),
            Expanded(child: _Traco(cor: tracos[i].cor, dica: tracos[i].dica)),
          ],
        ]),
      );

  /// Os hosts da rede em até 256 traços (numa /24, um por IP); a cor diz quantos IPs do traço estão livres.
  Widget? _barraIps(TradeTokens t, AparelhosSwitch d) {
    final rede = d.ipsRede;
    if (rede == null || d.ipsMotivo != null) return null;
    final p = rede.split('/');
    final total = 1 << (32 - int.parse(p[1]));
    if (total < 4) return null;
    final ini = _ipInt(p[0]) + 1, hosts = total - 2;
    final por = max(1, (hosts / 256).ceil());
    final livres = List.filled((hosts / por).ceil(), 0);
    for (final f in d.ipsFaixas) {
      for (var ip = _ipInt(f.de); ip <= _ipInt(f.ate); ip++) {
        final i = (ip - ini) ~/ por;
        if (i >= 0 && i < livres.length) livres[i]++;
      }
    }
    return _barra([
      for (var i = 0; i < livres.length; i++)
        (
          cor: livres[i] == 0 ? t.fgMuted.withValues(alpha: .35) : (livres[i] == por ? t.positive : t.positive.withValues(alpha: .5)),
          dica: por == 1
              ? dicaIp(_ipTxt(ini + i), livres[i] == 1, d)
              : '${curtoFaixa(_ipTxt(ini + i * por), _ipTxt(min(ini + (i + 1) * por, ini + hosts) - 1))} · ${livres[i]} livres',
        ),
    ], gap: 1);
  }

  Widget _faixaLivre(TradeTokens t, AparelhosSwitch d) {
    final sec = TradeType.bodySm.copyWith(color: t.fgSecondary);
    // uplink em roxo: t.info (azul-esverdeado) ficava quase igual ao verde-água de livre; roxo não soa como alerta
    final corPorta = {'livre': t.positive, 'uplink': t.accentShort, 'uso': t.fgMuted.withValues(alpha: .35)};
    final barraIps = _barraIps(t, d);
    final blocos = [...d.ipsFaixas]..sort((a, b) => b.n.compareTo(a.n));
    Widget linha(String rotulo, List<Widget> conteudo) => Padding(
          padding: EdgeInsets.only(bottom: t.space3),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SizedBox(width: t.space16 * 1.5, child: Text(rotulo, style: sec)),
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: conteudo)),
          ]),
        );
    return Container(
      padding: EdgeInsets.all(t.space4),
      decoration: BoxDecoration(border: Border.all(color: t.borderSubtle), borderRadius: BorderRadius.circular(t.radiusLg)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        eyebrow('Faixa livre', cor: t.fgSecondary),
        SizedBox(height: t.space3),
        linha('Portas', [
          if (d.portas.isNotEmpty) ...[_barra([for (final p in d.portas) (cor: corPorta[p.estado] ?? t.fgMuted, dica: dicaPorta(p.nome, p.estado, d))]), SizedBox(height: t.space2)],
          Text(resumirPortas(d.portasLivres), style: _num(TradeType.bodyMd, t.fgPrimary)),
          if (d.portas.isNotEmpty) ...[
            SizedBox(height: t.space2),
            Wrap(spacing: t.space3, runSpacing: t.space1, children: [
              Selo('livre', corPorta['livre']!, ponto: true),
              Selo('em uso', corPorta['uso']!, ponto: true),
              Selo('uplink', corPorta['uplink']!, ponto: true),
            ]),
          ],
        ]),
        linha('IPs', [
          if (barraIps != null) ...[barraIps, SizedBox(height: t.space2)],
          if (d.ipsMotivo != null)
            Text(d.ipsMotivo!, style: sec)
          else if (d.ipsFaixas.isEmpty)
            Text('Nenhum IP livre em ${d.ipsRede}', style: _num(TradeType.bodyMd, t.fgPrimary))
          else
            Wrap(spacing: t.space2, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Text('Primeiro livre ${d.ipsFaixas.first.de}', style: _num(TradeType.bodyMd, t.fgPrimary)),
              Text('· maiores blocos ${blocos.take(3).map((f) => '${curtoFaixa(f.de, f.ate)} (${f.n})').join(', ')}',
                  style: _num(TradeType.bodyMd, t.fgPrimary)),
              TextButton(
                onPressed: () => setState(() => _todasFaixas = !_todasFaixas),
                child: Text(_todasFaixas ? 'esconder as faixas' : 'ver as ${d.ipsFaixas.length} faixas'),
              ),
            ]),
          if (_todasFaixas && d.ipsMotivo == null)
            Paginado(porPagina: 10, itens: [
              for (final f in d.ipsFaixas)
                Padding(
                  padding: EdgeInsets.symmetric(vertical: t.space1),
                  child: Row(children: [
                    Expanded(child: Text(f.de == f.ate ? f.de : '${f.de} – ${f.ate}', style: _num(TradeType.bodyMd, t.fgPrimary))),
                    Text('${f.n}', style: _num(TradeType.bodyMd, t.fgSecondary)),
                  ]),
                ),
            ]),
        ]),
        Text(
            '${barraIps != null ? 'Passe o mouse nas barras para ver cada porta e cada IP de ${d.ipsRede}. ' : ''}$ressalvaIpsLivres',
            style: TradeType.bodySm.copyWith(color: t.fgMuted)),
      ]),
    );
  }

  Widget _linha(TradeTokens t, AparelhoSwitch a) {
    final cor = a.presente ? t.fgPrimary : t.fgSecondary;
    final link = a.linkUp == true
        ? (a.velocidade != null ? velocidadeTxt(a.velocidade!) : 'com link')
        : 'sem link${a.linkDesde != null ? ' há ${relativo(a.linkDesde)}' : ''}';
    final detalhes = [
      a.mac,
      if (a.fabricante != null) a.fabricante!,
      if (a.linkUp != null) link,
      if (a.portaAnterior != null) 'era a porta ${a.portaAnterior}',
      if (!a.presente) 'visto há ${relativo(a.vistoUltimo)}',
    ];
    return Container(
      padding: EdgeInsets.symmetric(vertical: t.space2),
      decoration: BoxDecoration(border: Border(top: BorderSide(color: t.borderSubtle))),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [
              Text(a.ip ?? 'sem IP', style: _num(TradeType.bodyMd, cor)),
              if (a.nome != null) ...[
                SizedBox(width: t.space3),
                Flexible(child: Text(a.nome!, style: TradeType.bodyMd.copyWith(color: cor), overflow: TextOverflow.ellipsis)),
              ],
            ]),
            Text(detalhes.join(' · '), style: _num(TradeType.bodySm, t.fgSecondary)),
          ]),
        ),
        SizedBox(width: t.space3),
        Selo(a.porta, a.linkUp == true ? t.positive : t.fgSecondary, ponto: true),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final d = dados;
    final Widget corpo;
    if (d == null) {
      corpo = erro != null ? Text(erro!, style: TradeType.bodyMd.copyWith(color: t.negative)) : const BarraCarregamento();
    } else if (!d.lido) {
      corpo = Text('Ainda sem leitura dos aparelhos', style: TradeType.bodyMd.copyWith(color: t.fgSecondary));
    } else {
      final lista = d.aparelhos.where(_casa).toList();
      final hosts = d.ipsRede == null ? null : max(0, (1 << (32 - int.parse(d.ipsRede!.split('/')[1]))) - 2);
      final livresIp = d.ipsFaixas.fold(0, (s, f) => s + f.n);
      final up = d.uplinks.isEmpty ? null : d.uplinks.first;
      corpo = Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        for (final r in d.ipsRepetidos)
          Padding(
            padding: EdgeInsets.only(bottom: t.space3),
            child: Text('${r.ip} em uso por ${r.n} aparelhos', style: TradeType.bodyMd.copyWith(color: t.warning)),
          ),
        Grade(minLargura: 200, maxColunas: 4, alturaIgual: true, children: [
          _numero(t, 'Aparelhos aqui', '${d.aparelhos.length}'),
          _numero(t, 'Portas livres', '${d.portasLivres.length}', de: d.portas.isEmpty ? null : 'de ${d.portas.length}'),
          _numero(t, 'IPs livres', d.ipsMotivo != null ? '—' : '$livresIp', de: d.ipsMotivo != null || hosts == null ? null : 'de $hosts'),
          _numero(t, 'Outro switch', up?.porta ?? 'nenhum',
              sub: up == null ? null : '${up.n} aparelhos atrás dele${d.uplinks.length > 1 ? ' · +${d.uplinks.length - 1} porta' : ''}'),
        ]),
        SizedBox(height: t.space4),
        _faixaLivre(t, d),
        SizedBox(height: t.space4),
        Row(children: [
          Expanded(
            child: TextField(
              decoration: const InputDecoration(labelText: 'Filtrar por IP, MAC ou nome'),
              onChanged: (v) => setState(() => _filtro = v),
            ),
          ),
          SizedBox(width: t.space4),
          Text('${lista.length} aparelhos', style: _num(TradeType.bodySm, t.fgSecondary)),
        ]),
        SizedBox(height: t.space2),
        Paginado(key: ValueKey(_filtro), itens: [for (final a in lista) _linha(t, a)]),
      ]);
    }
    return TradeCard(titulo: 'Aparelhos', child: corpo);
  }
}
