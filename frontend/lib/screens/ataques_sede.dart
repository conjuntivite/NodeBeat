import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../ataques/aba.dart';
import '../widgets/mapa_ataques.dart';
import '../widgets/shell.dart';

/// Mapa-múndi dos ataques barrados pelo SonicWall da sede, ao vivo (o mesmo feed da TV da sede).
class AtaquesSedeScreen extends StatelessWidget {
  const AtaquesSedeScreen({super.key, required this.api});
  final ApiClient api;

  @override
  Widget build(BuildContext context) => AppShell(
        ativo: 'ataques-sede',
        titulo: 'Ataques à sede',
        subtitulo: 'Tentativas barradas pelo firewall da sede, ao vivo',
        acoes: [
          IconButton(
            tooltip: 'Abrir em tela cheia',
            icon: const Icon(Icons.open_in_new, size: 20),
            onPressed: () => abrirMapaEmNovaAba('/tv/sonicwall'),
          ),
        ],
        body: MapaAtaques(api: api, fonteTv: '/tv/sonicwall'),
      );
}
