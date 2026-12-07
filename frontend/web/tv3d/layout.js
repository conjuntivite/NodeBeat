// Layout determinístico da cidade. Quadra [i, j]: centro em (i*B, j*B); ruas em k*B + B/2.
export const B = 8, Q = 6;

const porNome = (a, b) => (a.nome < b.nome ? -1 : a.nome > b.nome ? 1 : 0);
const cel = (i, j) => `${i},${j}`;

// Células de xadrez (i+j par) em ordem de "casca" ~3:2, independente do tamanho final da grade.
function sequenciaLivre(n) {
  const cs = [];
  for (let j = 1; j <= 4 * n + 4; j++) for (let i = -(3 * n + 6); i <= 3 * n + 6; i++) if ((i + j) % 2 === 0) cs.push([i, j]);
  const chave = ([i, j]) => Math.max(Math.abs(i) / 0.75, j);
  cs.sort((a, b) => chave(a) - chave(b) || a[1] - b[1] || Math.abs(a[0]) - Math.abs(b[0]) || a[0] - b[0]);
  return cs;
}

// Posição do lote dentro da quadra: casas em 2x2, barracões lado a lado, demais no centro.
function deslocamento(desenho, lote) {
  const d = Q / 4;
  if (desenho === 'casa') return { x: lote % 2 ? d : -d, z: lote < 2 ? -d : d };
  if (desenho === 'barracao' || desenho === 'sede') return { x: lote % 2 ? d : -d, z: 0 };
  return { x: 0, z: 0 };
}

export function posicionar(locais) {
  const ord = [...locais].sort(porNome);
  const de = (t) => ord.filter((l) => l.desenho === t);
  const galpoes = [...de('sede'), ...de('barracao')];
  const casas = de('casa');
  const demais = ord.filter((l) => l.desenho !== 'sede' && l.desenho !== 'barracao' && l.desenho !== 'casa');

  const lotes = [];
  const usadas = new Set([cel(0, 0)]);
  const por = (l, quadra, lote) => {
    const cx = quadra[0] * B, cz = quadra[1] * B, o = deslocamento(l.desenho, lote);
    usadas.add(cel(...quadra));
    lotes.push({ nome: l.nome, desenho: l.desenho, fw: !!l.fw, quadra, lote,
      centro: { x: cx + o.x, z: cz + o.z }, frente: { x: cx + o.x, z: cz - B / 2 } });
  };

  // sede + barracões: 2 por quadra, colados à praça (-1, +1, -2, +2...)
  galpoes.forEach((l, k) => {
    const n = Math.floor(k / 2), i = n % 2 === 0 ? -(n / 2 + 1) : (n + 1) / 2;
    por(l, [i, 0], k % 2);
  });

  const seq = sequenciaLivre(ord.length);
  let p = 0;
  const proxima = () => { while (usadas.has(cel(...seq[p]))) p++; return seq[p++]; };
  demais.forEach((l) => por(l, proxima(), 0));
  let quadraCasas;
  casas.forEach((l, k) => {
    if (k % 4 === 0) quadraCasas = proxima();
    por(l, quadraCasas, k % 4);
  });

  const meia = Math.max(0, ...lotes.map((l) => Math.abs(l.quadra[0])));
  const altura = Math.max(0, ...lotes.map((l) => l.quadra[1])) + 1;
  const colunas = Array.from({ length: 2 * meia + 1 }, (_, k) => k - meia);
  const linhas = Array.from({ length: altura }, (_, k) => k);
  const enchimento = [];
  for (const j of linhas) for (const i of colunas) if (!usadas.has(cel(i, j))) enchimento.push([i, j]);
  return { colunas, linhas, praca: [0, 0], lotes, enchimento };
}
