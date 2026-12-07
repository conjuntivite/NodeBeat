import test from 'node:test';
import assert from 'node:assert/strict';
import { posicionar, B, Q } from '../../web/tv3d/layout.js';

const mk = (n, desenho, extra = {}) => ({ nome: n, desenho, ...extra });
const porNome = (r) => Object.fromEntries(r.lotes.map((l) => [l.nome, l]));
const chave = (l) => `${l.quadra}/${l.lote}`;

test('posicionar é determinístico', () => {
  const a = [mk('B', 'predio'), mk('A', 'escola'), mk('C', 'casa'), mk('D', 'barracao'), mk('E', 'sede')];
  const r1 = porNome(posicionar(a));
  const r2 = porNome(posicionar([...a].reverse()));
  for (const n of Object.keys(r1)) assert.equal(chave(r1[n]), chave(r2[n]), n);
});

test('nenhum desenho fica na fileira do globo; cada sede tem quadra própria e barracões dividem de 2 em 2', () => {
  const tipos = ['sede', 'barracao', 'casa', 'escola', 'predio', 'condominio'];
  const r = posicionar([mk('Sede', 'sede'), mk('Sede2', 'sede'), mk('Bar1', 'barracao'), mk('Bar2', 'barracao'), mk('Bar3', 'barracao'),
    ...tipos.map((t) => mk('X' + t, t))]);
  for (const l of r.lotes) assert.ok(l.quadra[1] >= 1, `${l.nome} na fileira do globo`);
  const galpoes = r.lotes.filter((l) => l.desenho === 'sede' || l.desenho === 'barracao');
  const q = (l) => l.quadra.join(',');
  assert.equal(new Set(galpoes.map(q)).size, 5); // 3 sedes sozinhas + 4 barracões em 2 quadras
  assert.equal(new Set(galpoes.map((l) => `${q(l)}/${l.lote}`)).size, galpoes.length);
  for (const g of galpoes) assert.ok(r.lotes.every((o) => o === g || q(o) !== q(g) || (g.desenho === 'barracao' && o.desenho === 'barracao')), g.nome);
  for (const s of galpoes.filter((l) => l.desenho === 'sede')) assert.equal(s.centro.x, s.quadra[0] * B);
});

test('casas dividem quadra, até 4', () => {
  const r = posicionar([...[1, 2, 3, 4, 5, 6].map((k) => mk('C' + k, 'casa')), mk('P', 'predio'), mk('E', 'escola')]);
  const q = (l) => l.quadra.join(',');
  const casas = r.lotes.filter((l) => l.desenho === 'casa');
  assert.equal(new Set(casas.map(q)).size, 2);
  assert.equal(new Set(casas.map(chave)).size, 6);
  const outros = r.lotes.filter((l) => l.desenho !== 'casa');
  assert.equal(new Set(outros.map(q)).size, 2);
  assert.ok(!casas.some((c) => outros.some((o) => q(o) === q(c))));
});

test('ocupação de cerca de 40% (0,30 a 0,55)', () => {
  const l = [];
  for (let k = 0; k < 20; k++) l.push(mk('P' + String(k).padStart(2, '0'), 'predio'));
  for (let k = 0; k < 5; k++) l.push(mk('E' + k, 'escola'));
  l.push(mk('C1', 'casa'), mk('C2', 'casa'), mk('B1', 'barracao'), mk('B2', 'barracao'));
  const r = posicionar(l);
  const usadas = new Set(r.lotes.map((x) => x.quadra.join(',')));
  const total = r.colunas.length * r.linhas.length;
  const oc = usadas.size / total;
  assert.ok(oc >= 0.3 && oc <= 0.55, `ocupação ${oc}`);
  assert.equal(r.colunas.length % 2, 1);
  assert.equal(usadas.size + r.enchimento.length + 1, total);
});

const nomes = Array.from({ length: 25 }, (_, k) => 'Local ' + String.fromCharCode(97 + k));
const base = () => [mk('Sede', 'sede'), mk('B1', 'barracao'), mk('Cs1', 'casa'), mk('Cs2', 'casa'),
  ...nomes.map((n, k) => mk(n, k % 4 === 3 ? 'escola' : 'predio'))];

for (const novo of ['escola', 'casa']) {
  test(`trocar um desenho (meio da lista, predio → ${novo}) não move os outros`, () => {
    const l = base();
    const meio = l.findIndex((x) => x.nome === 'Local m');
    const a = porNome(posicionar(l));
    l[meio] = mk('Local m', novo);
    const b = porNome(posicionar(l));
    for (const n of Object.keys(a)) {
      if (n === 'Local m' || a[n].desenho === 'casa' || a[n].desenho === 'barracao') continue;
      assert.deepEqual(b[n].quadra, a[n].quadra, n);
    }
  });
}

test('adicionar um predio mantém ≥ 90% das quadras dos não-casas, para n = 10..59', () => {
  const comp = (n) => [mk('Sede', 'sede'), mk('B1', 'barracao'),
    ...Array.from({ length: n }, (_, k) => mk('Loc ' + k + 'x', k % 4 === 3 ? 'escola' : 'predio')),
    mk('c1', 'casa'), mk('c2', 'casa')];
  for (let n = 10; n < 60; n++) {
    const a = posicionar(comp(n)).lotes.filter((l) => l.desenho !== 'casa');
    const b = porNome(posicionar(comp(n + 1)));
    const iguais = a.filter((l) => chave(l) === chave(b[l.nome])).length;
    assert.ok(iguais / a.length >= 0.9, `n=${n}: ${iguais}/${a.length}`);
  }
});

test('praça no centro do fundo', () => {
  const r = posicionar([...'ABCDEFGH'].map((c) => mk(c, 'predio')));
  assert.equal(r.praca[1], r.linhas[0]);
  assert.equal(r.praca[0], r.colunas[(r.colunas.length - 1) / 2]);
});

test('frente fica na rua à frente do lote', () => {
  const r = posicionar([mk('A', 'predio'), mk('C', 'casa')]);
  for (const l of r.lotes) {
    assert.equal(l.frente.z, l.quadra[1] * B - B / 2);
    assert.ok(Math.abs(l.centro.x - l.quadra[0] * B) <= Q / 2);
  }
});

test('sedes nunca ficam em quadras vizinhas (nem na diagonal)', () => {
  const sedes = Array.from({ length: 6 }, (_, k) => mk('Sede ' + k, 'sede'));
  const outros = Array.from({ length: 25 }, (_, k) => mk('Loc ' + k, k % 3 ? 'predio' : 'barracao'));
  const s = posicionar([...sedes, ...outros]).lotes.filter((l) => l.desenho === 'sede');
  for (const a of s) for (const b of s) {
    if (a === b) continue;
    const perto = Math.abs(a.quadra[0] - b.quadra[0]) <= 1 && Math.abs(a.quadra[1] - b.quadra[1]) <= 1;
    assert.ok(!perto, `${a.nome} ${a.quadra} encosta em ${b.nome} ${b.quadra}`);
  }
});
