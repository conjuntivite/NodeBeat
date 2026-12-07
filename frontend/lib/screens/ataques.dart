import 'package:material_ui/material_ui.dart';

import '../api/client.dart';
import '../ataques/aba.dart';
import '../sessao.dart';
import '../theme/theme.dart';
import '../widgets/bloqueio.dart';
import '../widgets/mapa_ataques.dart';
import '../widgets/shell.dart';

/// Mapas de ataque ao vivo: às MKs (o admin bloqueia o IP na MK atacada) ou à sede (SonicWall).
class AtaquesScreen extends StatefulWidget {
  const AtaquesScreen({super.key, required this.api, this.sede = false});
  final ApiClient api;
  final bool sede; // /ataques/sede abre já na sede

  @override
  State<AtaquesScreen> createState() => _AtaquesScreenState();
}

class _AtaquesScreenState extends State<AtaquesScreen> {
  late bool _sede = widget.sede;

  @override
  Widget build(BuildContext context) {
    final t = tokensOf(context);
    Widget tv(String rotulo, String rota) => Tooltip(
          message: rotulo,
          child: TextButton.icon(
            onPressed: () => abrirMapaEmNovaAba(rota),
            icon: const Icon(Icons.open_in_new, size: 16),
            label: Text(rotulo),
          ),
        );
    return AppShell(
      ativo: 'ataques',
      titulo: 'Ataques',
      subtitulo: _sede ? 'Tentativas barradas pelo firewall da sede, ao vivo' : 'Tentativas de acesso às MKs, ao vivo',
      acoes: [
        tv('TV das MKs', '/tv'),
        tv('TV da sede', '/tv/sonicwall'),
        Tooltip(
          message: 'TV 3D',
          child: TextButton.icon(
            onPressed: () => abrirPaginaEmNovaAba('/tv3d/'),
            icon: const Icon(Icons.open_in_new, size: 16),
            label: const Text('TV 3D'),
          ),
        ),
      ],
      body: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Padding(
          padding: EdgeInsets.fromLTRB(margemLateral(context), 0, margemLateral(context), t.space4), // o mapa vai de borda a borda; o seletor segue a margem da página
          child: AbasPilula(
            itens: const ['MKs', 'Sede (firewall)'],
            valor: _sede ? 1 : 0,
            aoMudar: (i) => setState(() => _sede = i == 1),
          ),
        ),
        Expanded(
          child: _sede
              ? MapaAtaques(key: const ValueKey('sede'), api: widget.api, fonteTv: '/tv/sonicwall')
              : ValueListenableBuilder<Eu?>(
                  key: const ValueKey('mks'),
                  valueListenable: usuarioAtual,
                  builder: (_, eu, _) => MapaAtaques(
                    api: widget.api,
                    aoExpirarSessao: () => Navigator.of(context).pushNamedAndRemoveUntil('/login', (_) => false),
                    aoBloquear: eu?.admin == true
                        ? (mkId, mkNome, ip) => confirmarBloqueio(context, widget.api, mkId: mkId, mkNome: mkNome, ips: [ip])
                        : null,
                  ),
                ),
        ),
      ]),
    );
  }
}
