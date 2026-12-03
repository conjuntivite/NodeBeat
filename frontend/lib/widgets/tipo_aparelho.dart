import 'package:material_ui/material_ui.dart';

import '../theme/theme.dart';
import 'common.dart';

const _dicaAleatorio = 'Celular ou notebook pessoal: o aparelho troca o MAC em cada rede';

/// Selo com o tipo provável do aparelho (vem do servidor, pelo MAC e pelo fabricante); nada se não houver tipo.
class SeloTipo extends StatelessWidget {
  const SeloTipo(this.tipo, {super.key, this.provavel = false});
  final String? tipo;
  final bool provavel;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    if (tipo == null) return const SizedBox.shrink();
    final aleatorio = tipo == 'MAC aleatório';
    final dica = aleatorio ? _dicaAleatorio : (provavel ? 'Tipo provável, pelo fabricante' : null);
    final selo = Selo(tipo!, aleatorio ? t.info : t.fgSecondary);
    return dica == null ? selo : Tooltip(message: dica, child: selo);
  }
}

/// Filtros da lista de aparelhos: rótulo → teste sobre o tipo.
final Map<String, bool Function(String? tipo)> filtrosTipo = {
  'Todos': (_) => true,
  'Câmeras': (x) => x == 'Câmera',
  'Computadores': (x) => x?.startsWith('Computador') == true,
  'Celulares': (x) => x?.startsWith('Celular') == true,
  'MAC aleatório': (x) => x == 'MAC aleatório',
  'Rede': (x) => x == 'Rede',
  'Outros': (x) =>
      x == null ||
      !(x == 'Câmera' || x.startsWith('Computador') || x.startsWith('Celular') || x == 'MAC aleatório' || x == 'Rede'),
};
