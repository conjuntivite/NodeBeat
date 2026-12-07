const chave = (nome) => String(nome ?? '').trim().toLowerCase();

export function indexar(locais) {
  const m = new Map(locais.map((l) => [chave(l.nome), l.nome]));
  m.firewall = locais.find((l) => l.fw)?.nome ?? null; // alvo dos ataques do SonicWall
  return m;
}

export function mapearAtaque(ataque, indice, fonte) {
  if (fonte === 'sonicwall') return indice.firewall ?? null;
  return indice.get(chave(ataque.mk_nome)) ?? null;
}

// Sem coordenadas o pulso vem do polo norte e não leva bandeira.
export function origemDoPulso(a) {
  if (typeof a.lat !== 'number' || typeof a.lon !== 'number') return { lat: 90, lon: 0, bandeira: null };
  return { lat: a.lat, lon: a.lon, bandeira: /^[A-Za-z]{2}$/.test(a.pais ?? '') ? a.pais.toLowerCase() : null };
}
