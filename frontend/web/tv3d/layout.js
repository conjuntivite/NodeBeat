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

// Posição do lote dentro da quadra: casas em 2x2, barracões lado a lado, demais (sede inclusive) no centro.
function deslocamento(desenho, lote) {
  const d = Q / 4;
  if (desenho === 'casa') return { x: lote % 2 ? d : -d, z: lote < 2 ? -d : d };
  if (desenho === 'barracao') return { x: lote % 2 ? d : -d, z: 0 };
  return { x: 0, z: 0 };
}

// Desenhos que dividem quadra (só com o mesmo desenho): vagas por quadra. Sede tem quadra própria.
const VAGAS = { casa: 4, barracao: 2 };

export function posicionar(locais) {
  const ord = [...locais].sort(porNome);
  const lotes = [];
  const usadas = new Set([cel(0, 0)]);
  const por = (l, quadra, lote) => {
    const cx = quadra[0] * B, cz = quadra[1] * B, o = deslocamento(l.desenho, lote);
    usadas.add(cel(...quadra));
    lotes.push({ nome: l.nome, desenho: l.desenho, fw: !!l.fw, quadra, lote,
      centro: { x: cx + o.x, z: cz + o.z }, frente: { x: cx + o.x, z: cz - B / 2 } });
  };

  // hash -> índice inicial (0..DOMINIO-1) na sequência, sondagem adiante (passo +1) até caber (ordem alfabética resolve colisões).
  // Nada fica na fileira do globo: a sequência só tem linhas >= 1.
  const seq = sequenciaLivre(ord.length);
  const divididas = new Map(); // quadra -> { g, n } dos desenhos que dividem quadra
  const sedes = []; // quadras com sede: outra sede não encosta nelas, nem na diagonal
  const pertoDeSede = ([i, j]) => sedes.some(([a, b]) => Math.abs(a - i) <= 1 && Math.abs(b - j) <= 1);
  for (const l of ord) {
    const vagas = VAGAS[l.desenho] ?? 1, g = l.desenho;
    // quem divide quadra completa primeiro uma quadra já aberta do mesmo desenho; senão sonda a partir do hash
    const aberta = vagas > 1 ? seq.find((q) => { const d = divididas.get(cel(...q)); return d?.g === g && d.n < vagas; }) : null;
    for (let k = hash(l.nome) % DOMINIO; ; k++) {
      const q = aberta ?? seq[k], c = cel(...q);
      if (!aberta && (usadas.has(c) || (l.desenho === 'sede' && pertoDeSede(q)))) continue;
      if (l.desenho === 'sede') sedes.push(q);
      const lote = divididas.get(c)?.n ?? 0;
      if (vagas > 1) divididas.set(c, { g, n: lote + 1 });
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
