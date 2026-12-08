import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';

/// Bloco de um switch na aba Switch: status, local e IP, modelo, portas com link em barra e há quanto tempo.
class CartaoSwitch extends StatelessWidget {
  const CartaoSwitch({super.key, required this.sw, required this.aoAbrir});
  final Equipamento sw;
  final VoidCallback aoAbrir;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final status = '${sw.estado?['status'] ?? 'aguardando'}';
    final cor = statusColor(t, status == 'desconhecido' ? 'aguardando' : status, false);
    final fraco = TradeType.bodySm.copyWith(color: t.fgSecondary);
    final modelo = '${sw.ficha?['modelo'] ?? ''}'.trim();
    final rel = relativo(sw.estado?['desde']);
    final semLink = sw.portasTotal > 0 && sw.portasUp == 0;
    return Material(
      color: t.bgSurface,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(t.radiusLg),
        side: BorderSide(color: t.borderSubtle),
      ),
      child: InkWell(
        key: ValueKey('bloco-sw-${sw.id}'),
        onTap: aoAbrir,
        hoverColor: t.bgHover,
        borderRadius: BorderRadius.circular(t.radiusLg),
        child: Padding(
          padding: EdgeInsets.all(t.space4),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                children: [
                  Container(
                    width: 8,
                    height: 8,
                    decoration: BoxDecoration(color: cor, shape: BoxShape.circle),
                  ),
                  SizedBox(width: t.space2),
                  Expanded(
                    child: Text(
                      sw.nome,
                      overflow: TextOverflow.ellipsis,
                      style: TradeType.heading4.copyWith(color: t.fgPrimary),
                    ),
                  ),
                  Text(statusLabel(status, false), style: TradeType.label.copyWith(color: cor)),
                ],
              ),
              Text('${sw.localNome ?? 'Sem local'} · ${sw.ip}', overflow: TextOverflow.ellipsis, style: fraco),
              if (modelo.isNotEmpty) Text(modelo, overflow: TextOverflow.ellipsis, style: fraco),
              SizedBox(height: t.space3),
              Row(
                children: [
                  Expanded(
                    child: Text('Portas com link', style: TradeType.eyebrow.copyWith(color: t.fgSecondary)),
                  ),
                  Text(
                    sw.portasTotal == 0 ? '—' : '${sw.portasUp}/${sw.portasTotal}',
                    style: dataStyle(context, TradeType.dataSm).copyWith(color: semLink ? t.negative : t.fgPrimary),
                  ),
                ],
              ),
              SizedBox(height: t.space1),
              ClipRRect(
                borderRadius: BorderRadius.circular(t.radiusPill),
                child: LinearProgressIndicator(
                  value: sw.portasTotal == 0 ? 0 : sw.portasUp / sw.portasTotal,
                  minHeight: 6,
                  backgroundColor: t.borderSubtle,
                  color: t.positive,
                ),
              ),
              if (rel.isNotEmpty) ...[
                SizedBox(height: t.space3),
                Text('${statusLabel(status, false)} há $rel', style: dataStyle(context, TradeType.dataSm).copyWith(color: t.fgSecondary)),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
