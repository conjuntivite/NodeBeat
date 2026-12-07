// Layout determinístico da cidade. Quadra [i, j]: centro em (i*B, j*B); ruas em k*B + B/2.
export const B = 8, Q = 6;

const porNome = (a, b) => (a.nome < b.nome ? -1 : a.nome > b.nome ? 1 : 0);
const cel = (i, j) => `${i},${j}`;

// FNV-1a do nome normalizado: posição inicial estável, não depende dos outros locais.
function hash(nome) {
  let h = 0x811c9dc5;
  for (const c of nome.trim().toLowerCase()) h = Math.imul(h ^ c.codePointAt(0), 0x01000193) >>> 0;
  h ^= h >>> 15; h = Math.imul(h, 0x2c1b3c6d) >>> 0; h ^= h >>> 12; // mistura: nomes parecidos não caem em células vizinhas
  return h >>> 0;
}

// Início da sondagem: constante, para não depender de quantos locais existem.
const DOMINIO = 64;

// Quadras livres (linhas >= 1) em ordem de "casca" ~3:2 em torno da praça, longa o bastante para n locais.
function sequenciaLivre(n) {
  const lado = Math.ceil(Math.sqrt(3 * (DOMINIO + 2 * n))) + 2, cs = [];
  for (let j = 1; j <= lado; j++) for (let i = -lado; i <= lado; i++) cs.push([i, j]);
  const chave = ([i, j]) => Math.max(Math.abs(i) / 0.75, j);
  return cs.sort((a, b) => chave(a) - chave(b) || a[1] - b[1] || Math.abs(a[0]) - Math.abs(b[0]) || a[0] - b[0]);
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

  // demais locais: hash -> índice inicial (0..DOMINIO-1) na sequência, sondagem adiante (passo derivado do hash) até caber (ordem alfabética resolve colisões)
  const seq = sequenciaLivre(demais.length + casas.length);
  const casasPorQuadra = new Map(); // quadra -> lotes já usados
  for (const l of [...demais, ...casas].sort(porNome)) {
    const casa = l.desenho === 'casa';
    // casa completa primeiro uma quadra de casas já aberta (4 por quadra); senão sonda a partir do hash
    const aberta = casa ? seq.find((q) => (casasPorQuadra.get(cel(...q)) ?? 4) < 4) : null;
    const h = hash(l.nome);
    for (let k = h % DOMINIO; ; k++) {
      const q = aberta ?? seq[k], c = cel(...q);
      if (usadas.has(c) && !aberta) continue;
      const lote = casa ? casasPorQuadra.get(c) ?? 0 : 0;
      if (casa) casasPorQuadra.set(c, lote + 1);
      por(l, q, lote);
      break;
    }
  }

  const meia = Math.max(0, ...lotes.map((l) => Math.abs(l.quadra[0])));
  const altura = Math.max(0, ...lotes.map((l) => l.quadra[1])) + 1;
  const colunas = Array.from({ length: 2 * meia + 1 }, (_, k) => k - meia);
  const linhas = Array.from({ length: altura }, (_, k) => k);
  const enchimento = [];
  for (const j of linhas) for (const i of colunas) if (!usadas.has(cel(i, j))) enchimento.push([i, j]);
  return { colunas, linhas, praca: [0, 0], lotes, enchimento };
}
