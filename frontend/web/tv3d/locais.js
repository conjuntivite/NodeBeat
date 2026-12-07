// Regras puras da recarga dos locais (testáveis sem DOM).

// Espera antes da tentativa k+1 (k começa em 0): 5 s, 10 s, 20 s... no máximo 60 s.
export const atrasoRetentativa = (k) => Math.min(60000, 5000 * 2 ** k);

// A cidade só é remontada se o JSON dos locais mudou (senão os pulsos em voo seriam descartados à toa).
export const locaisMudaram = (ultimoTexto, texto) => ultimoTexto !== texto;
