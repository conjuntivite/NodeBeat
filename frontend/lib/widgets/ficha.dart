import 'package:material_ui/material_ui.dart';

import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';

/// Um dado da ficha; [selo] (ex. "atualização disponível · 7.25.2") aparece ao lado do valor.
typedef ItemFicha = ({String rotulo, String? valor, String? selo});

/// Ficha do equipamento (modelo, firmware…). Item sem valor não aparece; sem nenhum, nada aparece.
/// [emLinha]: rótulo em cima e valor embaixo, lado a lado (cards largos); senão uma linha por item (ficha da MK),
/// com os avisos de atualização juntos no fim (valores alinhados). [recolhida]: só os avisos.
class FichaEquipamento extends StatelessWidget {
  const FichaEquipamento({super.key, required this.itens, this.emLinha = false, this.recolhida = false});
  final List<ItemFicha> itens;
  final bool emLinha, recolhida;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final vis = itens.where((i) => (i.valor ?? '').trim().isNotEmpty).toList();
    if (vis.isEmpty) return const SizedBox.shrink();
    final rotulo = TradeType.label.copyWith(color: t.fgSecondary);
    final nums = dataStyle(context, TradeType.dataSm).copyWith(color: t.fgPrimary);
    // na lista (ficha da MK) o valor encosta à direita, como as outras linhas do card
    Widget valor(ItemFicha i) => Wrap(
        spacing: t.space2, runSpacing: t.space1, crossAxisAlignment: WrapCrossAlignment.center,
        alignment: emLinha ? WrapAlignment.start : WrapAlignment.end, children: [
          SelectableText(i.valor!.trim(), style: nums),
          if (i.selo != null) Selo(i.selo!, t.info),
        ]);
    if (emLinha) {
      return Wrap(spacing: t.space6, runSpacing: t.space3, children: [
        for (final i in vis)
          Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(i.rotulo, style: rotulo),
            SizedBox(height: t.space1),
            valor(i),
          ]),
      ]);
    }
    final avisos = [for (final i in vis) if (i.selo != null) '${i.rotulo}: ${i.selo}'];
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (!recolhida)
        for (final i in vis)
          Padding(
            padding: EdgeInsets.symmetric(vertical: t.space1),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(child: Text(i.rotulo, style: rotulo)),
              Flexible(
                  flex: 2,
                  child: Align(alignment: Alignment.centerRight, child: SelectableText(i.valor!.trim(), style: nums))),
            ]),
          ),
      if (avisos.isNotEmpty)
        Padding(
          padding: EdgeInsets.only(top: t.space2),
          child: Wrap(spacing: t.space2, runSpacing: t.space2, children: [for (final a in avisos) Selo(a, t.info)]),
        ),
    ]);
  }
}

String? _s(Object? v) => v == null || '$v'.trim().isEmpty ? null : '$v';

/// MK: modelo, RouterOS (selo com a versão nova da mesma linha), firmware RouterBOOT e série.
List<ItemFicha> fichaMk(Map<String, dynamic>? f) => f == null
    ? const []
    : [
        (rotulo: 'Modelo', valor: _s(f['modelo']), selo: null),
        (rotulo: 'RouterOS', valor: _s(f['routeros']), selo: f['atualizacao'] == null ? null : 'atualização disponível · ${f['atualizacao']}'),
        (rotulo: 'Firmware', valor: _s(f['firmware']), selo: f['firmware_novo'] == true ? 'atualização disponível' : null),
        (rotulo: 'Série', valor: _s(f['serie']), selo: null),
      ];

/// Firewall (SNMP): sem fonte de versão nova, então sem selo.
List<ItemFicha> fichaFirewall(Map<String, dynamic>? f) => f == null
    ? const []
    : [
        (rotulo: 'Fabricante', valor: _s(f['fabricante']), selo: null),
        (rotulo: 'Modelo', valor: _s(f['modelo']), selo: null),
        (rotulo: 'Firmware', valor: _s(f['firmware']), selo: null),
        (rotulo: 'ROM', valor: _s(f['rom']), selo: null),
        (rotulo: 'Série', valor: _s(f['serie']), selo: null),
        (rotulo: 'Nome no aparelho', valor: _s(f['nome']), selo: null),
      ];

/// Switch: o selo vem do controlador UniFi; pelo SNMP nunca há.
List<ItemFicha> fichaSwitch(Map<String, dynamic>? f) => f == null
    ? const []
    : [
        (rotulo: 'Fabricante', valor: _s(f['fabricante']), selo: null),
        (rotulo: 'Modelo', valor: _s(f['modelo']), selo: null),
        (rotulo: 'Firmware', valor: _s(f['firmware']), selo: f['atualizacao'] == true ? 'atualização disponível' : null),
      ];
