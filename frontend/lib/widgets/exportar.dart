import 'package:material_ui/material_ui.dart';

import '../ataques/aba.dart';
import '../theme/theme.dart';
import '../theme/tokens.g.dart';
import 'shell.dart';

/// Períodos da exportação do firewall: o SonicWall guarda os bloqueios por 30 dias.
const periodosBloqueio = {'24 h': 24, '7 dias': 168, '30 dias': 720};

/// Botão que abre a escolha de formato (e de período, se houver) e baixa `<caminho>.csv|pdf` do servidor.
class ExportarBloqueados extends StatelessWidget {
  const ExportarBloqueados({
    super.key,
    required this.rotulo,
    required this.caminho,
    this.periodos = const {},
    this.consulta = const {},
    this.baixar = baixarArquivo,
  });
  final String rotulo, caminho;

  /// Rótulo → horas; vazio = sem escolha de período.
  final Map<String, int> periodos;

  /// Filtros extras na query string (ex.: os da tela de auditoria).
  final Map<String, String> consulta;
  final void Function(String url) baixar;

  @override
  Widget build(BuildContext context) => TextButton.icon(
        onPressed: () => showDialog<void>(context: context, builder: (_) => _Dialogo(this)),
        icon: const Icon(Icons.download_outlined, size: 16),
        label: Text(rotulo),
      );
}

class _Dialogo extends StatefulWidget {
  const _Dialogo(this.w);
  final ExportarBloqueados w;

  @override
  State<_Dialogo> createState() => _DialogoState();
}

class _DialogoState extends State<_Dialogo> {
  int _periodo = 0;

  void _baixar(String formato) {
    final w = widget.w;
    final q = {...w.consulta, if (w.periodos.isNotEmpty) 'horas': '${w.periodos.values.elementAt(_periodo)}'};
    w.baixar('${w.caminho}.$formato${q.isEmpty ? '' : '?${Uri(queryParameters: q).query}'}');
    Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    final w = widget.w;
    return AlertDialog(
      title: Text(w.rotulo),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (w.periodos.isNotEmpty) ...[
          AbasPilula(itens: w.periodos.keys.toList(), valor: _periodo, aoMudar: (i) => setState(() => _periodo = i)),
          SizedBox(height: t.space4),
        ],
        Text('CSV abre no Excel; PDF é para guardar ou enviar.', style: TradeType.bodyMd.copyWith(color: t.fgSecondary)),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancelar')),
        OutlinedButton(onPressed: () => _baixar('csv'), child: const Text('CSV (Excel)')),
        OutlinedButton(onPressed: () => _baixar('pdf'), child: const Text('PDF')),
      ],
    );
  }
}
