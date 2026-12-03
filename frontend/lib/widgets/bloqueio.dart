import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'common.dart';

/// Confirma e executa o bloqueio de [ips] na MK. Devolve true se algum IP foi bloqueado.
Future<bool> confirmarBloqueio(
  BuildContext context,
  ApiClient api, {
  required String mkId,
  required String mkNome,
  required List<String> ips,
}) async {
  final ok = await showDialog<bool>(
    context: context,
    barrierDismissible: false, // fechar no meio do envio esconderia o resultado
    builder: (_) => _Bloqueio(api: api, mkId: mkId, mkNome: mkNome, ips: ips),
  );
  return ok == true;
}

class _Bloqueio extends StatefulWidget {
  const _Bloqueio({required this.api, required this.mkId, required this.mkNome, required this.ips});
  final ApiClient api;
  final String mkId, mkNome;
  final List<String> ips;

  @override
  State<_Bloqueio> createState() => _BloqueioState();
}

class _BloqueioState extends State<_Bloqueio> {
  bool _enviando = false, _winbox = false;
  String? _erro;
  BloqueioResultado? _res; // com recusados: fica aberto para mostrar o motivo

  Future<void> _enviar({bool confirmarWinbox = false}) async {
    setState(() => _enviando = true); // _erro fica: a caixa do Winbox ainda o mostra
    try {
      final r = await widget.api.bloquear(widget.mkId, widget.ips, confirmarWinbox: confirmarWinbox);
      if (!mounted) return;
      if (r.recusados.isEmpty) return Navigator.of(context).pop(true);
      setState(() {
        _res = r;
        _enviando = false;
        _winbox = false;
      });
    } catch (e) {
      if (!mounted) return;
      if (e is ApiError && e.status == 401) {
        Navigator.of(context).pop(false);
        sessionExpired(context, e);
        return;
      }
      setState(() {
        _enviando = false;
        _winbox = e is ApiError && e.status == 409 && e.message.contains('Winbox');
        _erro = errorText(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final r = _res;
    final ips = widget.ips.join(', ');
    final texto = TradeType.bodyMd.copyWith(color: t.fgPrimary);
    final fechar = r == null
        ? null
        : TextButton(onPressed: () => Navigator.of(context).pop(r.bloqueados.isNotEmpty), child: const Text('Fechar'));
    return PopScope(
      canPop: !_enviando,
      child: AlertDialog(
      title: Text(_winbox ? 'Sou eu?' : 'Bloquear em ${widget.mkNome}?'),
      content: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 480),
        child: SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            if (r != null) ...[
              if (r.bloqueados.isNotEmpty) Text('Bloqueado: ${r.bloqueados.join(', ')}', style: texto),
              for (final x in r.recusados) Text('${x.ip}: ${x.motivo}', style: texto.copyWith(color: t.negative)),
            ] else if (_winbox)
              Text(_erro!, style: texto)
            else ...[
              Text('MK: ${widget.mkNome}\nIP: $ips', style: texto),
              SizedBox(height: t.space3),
              Text('O NodeBeat roda na MK:', style: TradeType.bodySm.copyWith(color: t.fgSecondary)),
              SizedBox(height: t.space1),
              for (final ip in widget.ips)
                SelectableText('/ip firewall address-list add list=nodebeat-bloqueio address=$ip',
                    style: dataStyle(context, TradeType.dataSm)),
              if (_erro != null)
                Padding(
                  padding: EdgeInsets.only(top: t.space3),
                  child: Text(_erro!, style: texto.copyWith(color: t.negative)),
                ),
            ],
          ]),
        ),
      ),
      actions: [
        if (fechar != null)
          fechar
        else if (_winbox) ...[
          TextButton(onPressed: _enviando ? null : () => Navigator.of(context).pop(false), child: const Text('Sou eu')),
          FilledButton(onPressed: _enviando ? null : () => _enviar(confirmarWinbox: true), child: const Text('Não, bloquear mesmo assim')),
        ] else ...[
          TextButton(onPressed: _enviando ? null : () => Navigator.of(context).pop(false), child: const Text('Cancelar')),
          FilledButton(onPressed: _enviando ? null : _enviar, child: const Text('Bloquear')),
        ],
      ],
    ),
    );
  }
}
