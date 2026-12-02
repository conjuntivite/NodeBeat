import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../ataques/aba.dart';
import '../sessao.dart';
import '../widgets/bloqueio.dart';
import '../widgets/mapa_ataques.dart';
import '../widgets/shell.dart';

/// Mapa de ataques ao vivo; o admin bloqueia o IP na MK atacada.
class AtaquesScreen extends StatelessWidget {
  const AtaquesScreen({super.key, required this.api});
  final ApiClient api;

  @override
  Widget build(BuildContext context) => AppShell(
        ativo: 'ataques',
        titulo: 'Ataques',
        subtitulo: 'Tentativas de acesso às MKs, ao vivo',
        acoes: const [
          IconButton(tooltip: 'Abrir em tela cheia', icon: Icon(Icons.open_in_new, size: 20), onPressed: abrirMapaEmNovaAba),
        ],
        body: ValueListenableBuilder<Eu?>(
          valueListenable: usuarioAtual,
          builder: (_, eu, _) => MapaAtaques(
            api: api,
            aoExpirarSessao: () => Navigator.of(context).pushNamedAndRemoveUntil('/login', (_) => false),
            aoBloquear: eu?.admin == true
                ? (mkId, mkNome, ip) => confirmarBloqueio(context, api, mkId: mkId, mkNome: mkNome, ips: [ip])
                : null,
          ),
        ),
      );
}
