// Fora do navegador (testes na VM).
void abrirMapaEmNovaAba(String rota) {}
void baixarArquivo(String url) {}
bool abaVisivel() => true;

String? _paleta;
String? paletaTvSalva() => _paleta;
void salvarPaletaTv(String id) => _paleta = id;

bool _fichaAberta = true;
bool fichaMkAberta() => _fichaAberta;
void salvarFichaMkAberta(bool aberta) => _fichaAberta = aberta;
