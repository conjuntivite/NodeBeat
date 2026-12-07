import 'package:material_ui/material_ui.dart';
import 'package:flutter/gestures.dart' show PointerDeviceKind;

import 'api/client.dart';
import 'screens/atendimentos.dart';
import 'screens/ataques.dart';
import 'screens/login.dart';
import 'screens/dashboard.dart';
import 'screens/mk_detail.dart';
import 'screens/mapa_ataques_tv.dart';
import 'screens/mk_form.dart';
import 'screens/painel_eventos.dart';
import 'screens/preparar_mk.dart';
import 'screens/atacantes_frota.dart';
import 'screens/seguranca.dart';
import 'screens/switch_detail.dart';
import 'screens/auditoria.dart';
import 'screens/cobertura.dart';
import 'screens/relatorio_diario.dart';
import 'screens/usuarios.dart';
import 'sessao.dart';
import 'theme/destaques.dart';
import 'theme/theme.dart';

/// Rola arrastando também com mouse e touchpad (TV com controle/air mouse); o padrão do Flutter web é só toque.
class RolagemComMouse extends MaterialScrollBehavior {
  const RolagemComMouse();
  @override
  Set<PointerDeviceKind> get dragDevices => PointerDeviceKind.values.toSet();
}

void main() {
  final api = ApiClient();
  // tema/usuário em qualquer página recarregada (ignora erros); a TV é pública e não usa sessão
  if (!ehTv(Uri.base)) carregarSessao(api);
  runApp(NodeBeatApp(api: api));
}

/// Página da TV pública (#/tv): sem sessão, nada de chamada logada.
bool ehTv(Uri u) => Uri.parse(u.fragment).pathSegments.firstOrNull == 'tv';

class NodeBeatApp extends StatelessWidget {
  const NodeBeatApp({super.key, required this.api});
  final ApiClient api;

  Route<dynamic>? _route(RouteSettings s) {
    final seg = Uri.parse(s.name ?? '').pathSegments;
    final page = switch (seg) {
      ['painel'] => DashboardScreen(api: api),
      ['atendimentos'] => AtendimentosScreen(api: api),
      ['tv'] => MapaAtaquesTvScreen(api: api),
      ['tv', 'sonicwall'] => MapaAtaquesTvScreen(api: api, titulo: 'Ataques à Sede · SonicWall', fonte: '/tv/sonicwall'),
      ['faixas'] => DashboardScreen(api: api), // tela antiga: as faixas agora ficam dentro de cada MK
      ['ataques'] => AtaquesScreen(api: api),
      ['ataques', 'sede'] => AtaquesScreen(api: api, sede: true), // link antigo do mapa da sede
      ['seguranca'] => SegurancaScreen(api: api),
      ['seguranca', 'atacantes'] => AtacantesFrotaScreen(api: api),
      ['seguranca', final id] => SegurancaMkScreen(api: api, id: id),
      ['cobertura'] => CoberturaScreen(api: api),
      ['relatorio'] => RelatorioDiarioScreen(api: api),
      ['eventos'] => PainelEventosScreen(api: api),
      ['usuarios'] => UsuariosScreen(api: api),
      ['auditoria'] => AuditoriaScreen(api: api),
      ['preparar-mk'] => PrepararMkScreen(api: api),
      ['switch', final id] => SwitchDetailScreen(api, id),
      ['mk', 'novo'] => MkFormScreen(api: api),
      ['mk', final id] => MkDetailScreen(api: api, id: id, chooseInterfaces: s.arguments == true),
      ['mk', final id, 'editar'] => MkFormScreen(api: api, id: id),
      _ => LoginScreen(api: api, depois: s.arguments is String ? s.arguments as String : '/painel'),
    };
    return MaterialPageRoute(settings: s, builder: (_) => page);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        // tema e cor de destaque refazem o ThemeData; quem usa tokensOf reconstrói junto
        listenable: Listenable.merge([themeMode, destaqueAtual]),
        builder: (_, _) => MaterialApp(
          title: 'NodeBeat',
          debugShowCheckedModeBanner: false,
          scrollBehavior: const RolagemComMouse(),
          theme: tradeTheme(Brightness.light),
          darkTheme: tradeTheme(Brightness.dark),
          themeMode: themeMode.value,
          initialRoute: '/login',
          onGenerateRoute: _route,
          // Recarregar em #/painel não deixa o /login por baixo; em #/mk/<id> o painel fica por
          // baixo e reabre a MK (sem ele não há som nem voltar).
          onGenerateInitialRoutes: (name) => switch (Uri.parse(name).pathSegments) {
            ['mk', final id] when id != 'novo' => [
                MaterialPageRoute(settings: const RouteSettings(name: '/painel'), builder: (_) => DashboardScreen(api: api, abrir: id)),
              ],
            _ => [_route(RouteSettings(name: name))!],
          },
        ),
      );
}
