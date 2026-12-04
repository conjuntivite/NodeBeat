import 'package:web/web.dart' as web;

void abrirMapaEmNovaAba(String rota) => web.window.open('${Uri.base.path}#$rota', '_blank');
void baixarArquivo(String url) => web.window.open(url, '_blank');
bool abaVisivel() => web.document.visibilityState == 'visible';

String? paletaTvSalva() => web.window.localStorage.getItem('nodebeat_tv_paleta');
void salvarPaletaTv(String id) => web.window.localStorage.setItem('nodebeat_tv_paleta', id);

bool fichaMkAberta() => web.window.localStorage.getItem('nodebeat_ficha_mk') != '0';
void salvarFichaMkAberta(bool aberta) => web.window.localStorage.setItem('nodebeat_ficha_mk', aberta ? '1' : '0');
