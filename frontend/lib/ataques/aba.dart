import 'aba_stub.dart' if (dart.library.js_interop) 'aba_web.dart' as impl;

/// Abre o mapa em tela cheia noutra aba, em /tv (no-op fora do navegador).
void abrirMapaEmNovaAba([String rota = '/tv']) => impl.abrirMapaEmNovaAba(rota);

/// Aba em primeiro plano? Oculta, o mapa não consulta o servidor.
bool abaVisivel() => impl.abaVisivel();

/// Abre outra página do site (ex.: /tv3d/) numa aba nova.
void abrirPaginaEmNovaAba(String url) => impl.baixarArquivo(url); // mesmo window.open em _blank

/// Baixa um arquivo do servidor (o cookie da sessão vai junto) numa aba nova.
void baixarArquivo(String url) => impl.baixarArquivo(url);

/// Id da paleta do mapa na TV, guardado no navegador.
String? paletaTvSalva() => impl.paletaTvSalva();
void salvarPaletaTv(String id) => impl.salvarPaletaTv(id);

/// Ficha do equipamento aberta no detalhe da MK (vale para todas as MKs), guardada no navegador.
bool fichaMkAberta() => impl.fichaMkAberta();
void salvarFichaMkAberta(bool aberta) => impl.salvarFichaMkAberta(aberta);
