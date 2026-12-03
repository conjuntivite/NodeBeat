// Fora do navegador (testes na VM).
void abrirMapaEmNovaAba(String rota) {}
bool abaVisivel() => true;

String? _paleta;
String? paletaTvSalva() => _paleta;
void salvarPaletaTv(String id) => _paleta = id;
