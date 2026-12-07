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

test('sede e barracões ficam colados à praça', () => {
  const base = [mk('Sede', 'sede'), mk('Bar1', 'barracao'), ...[1, 2, 3, 4, 5].map((k) => mk('P' + k, 'predio'))];
  const r = posicionar(base);
  const n = porNome(r);
  const [pi, pj] = r.praca;
  assert.deepEqual(n.Sede.quadra, [pi - 1, pj]);
  assert.deepEqual(n.Bar1.quadra, n.Sede.quadra);
  assert.notEqual(n.Bar1.lote, n.Sede.lote);

  const r3 = posicionar([mk('Sede', 'sede'), mk('Bar1', 'barracao'), mk('Bar2', 'barracao'), mk('Bar3', 'barracao')]);
  const m = porNome(r3);
  assert.deepEqual(m.Bar2.quadra, [r3.praca[0] + 1, r3.praca[1]]);
  assert.deepEqual(m.Bar3.quadra, [r3.praca[0] + 1, r3.praca[1]]);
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

test('ocupação de cerca de 40%', () => {
  const l = [];
  for (let k = 0; k < 20; k++) l.push(mk('P' + String(k).padStart(2, '0'), 'predio'));
  for (let k = 0; k < 5; k++) l.push(mk('E' + k, 'escola'));
  l.push(mk('C1', 'casa'), mk('C2', 'casa'), mk('B1', 'barracao'), mk('B2', 'barracao'));
  const r = posicionar(l);
  const usadas = new Set(r.lotes.map((x) => x.quadra.join(',')));
  const total = r.colunas.length * r.linhas.length;
  const oc = usadas.size / total;
  assert.ok(oc >= 0.3 && oc <= 0.5, `ocupação ${oc}`);
  assert.equal(r.colunas.length % 2, 1);
  assert.equal(usadas.size + r.enchimento.length + 1, total);
});

test('trocar um desenho não move os outros', () => {
  const base = [mk('Sede', 'sede'), mk('B1', 'barracao'), mk('C1', 'casa'), mk('C2', 'casa'),
    ...[...'ABCDEFGHIJ'].map((c) => mk('Loc' + c, c < 'E' ? 'predio' : 'escola'))];
  const a = porNome(posicionar([...base, mk('Z', 'casa')]));
  const b = porNome(posicionar([...base, mk('Z', 'escola')]));
  for (const n of Object.keys(a)) {
    if (a[n].desenho === 'casa' || a[n].desenho === 'barracao') continue;
    assert.deepEqual(b[n].quadra, a[n].quadra, n);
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
