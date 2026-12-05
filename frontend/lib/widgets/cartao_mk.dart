import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';

/// Bloco de uma MK no painel: status, provedor, CPU/memória em barra, uptime e interfaces.
class CartaoMk extends StatelessWidget {
  const CartaoMk({super.key, required this.mk, required this.aoAbrir});
  final MkRow mk;
  final VoidCallback aoAbrir;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final alert = mk.alertas.isNotEmpty;
    final cor = statusColor(t, mk.status, alert);
    final fraco = TradeType.bodySm.copyWith(color: t.fgSecondary);
    Widget barra(String rotulo, double? v) => Row(children: [
          SizedBox(width: 36, child: Text(rotulo, style: TradeType.eyebrow.copyWith(color: t.fgSecondary))),
          Expanded(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(t.radiusPill),
              child: LinearProgressIndicator(
                value: (v ?? 0) / 100,
                minHeight: 6,
                backgroundColor: t.borderSubtle,
                color: (v ?? 0) >= 80 ? t.warning : t.positive,
              ),
            ),
          ),
          SizedBox(width: 44, child: Text(v == null ? '—' : '${v.round()}%', textAlign: TextAlign.right, style: dataStyle(context, TradeType.dataSm))),
        ]);
    return Material(
      color: t.bgSurface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(t.radiusLg), side: BorderSide(color: t.borderSubtle)),
      child: InkWell(
        key: ValueKey('bloco-${mk.id}'),
        onTap: aoAbrir,
        hoverColor: t.bgHover,
        borderRadius: BorderRadius.circular(t.radiusLg),
        child: Padding(
          padding: EdgeInsets.all(t.space4),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            Row(children: [
              Container(width: 8, height: 8, decoration: BoxDecoration(color: cor, shape: BoxShape.circle)),
              SizedBox(width: t.space2),
              Expanded(
                child: Text(mk.nome, overflow: TextOverflow.ellipsis, style: TradeType.heading4.copyWith(color: t.fgPrimary)),
              ),
              Text(statusLabel(mk.status, alert), style: TradeType.label.copyWith(color: cor)),
            ]),
            Text(mk.provedor ?? '—', overflow: TextOverflow.ellipsis, style: fraco),
            if (alert) Text(mk.alertas.join(' · '), maxLines: 1, overflow: TextOverflow.ellipsis, style: fraco.copyWith(color: t.warning)),
            if (mk.backupFalhou) Padding(padding: EdgeInsets.only(top: t.space1), child: Selo('Backup falhou', t.warning)),
            SizedBox(height: t.space3),
            barra('CPU', mk.cpu),
            SizedBox(height: t.space1),
            barra('MEM', mk.mem),
            SizedBox(height: t.space3),
            Row(children: [
              Expanded(child: Text('↑ ${mk.uptime ?? '—'}', style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgSecondary))),
              Text(mk.ifacesTotal == 0 ? 'interf. —' : 'interf. ${mk.ifacesOk}/${mk.ifacesTotal}',
                  style: dataStyle(context, TradeType.dataSm).copyWith(color: mk.ifacesOk < mk.ifacesTotal ? t.negative : t.fgSecondary)),
            ]),
          ]),
        ),
      ),
    );
  }
}
