import test from 'node:test';
import assert from 'node:assert/strict';
import { FilaPulsos, espalhar } from '../../web/tv3d/fila.js';

test('teto 40: o 41º descarta o mais antigo', () => {
  const f = new FilaPulsos();
  const ps = Array.from({ length: 41 }, (_, k) => ({ k }));
  for (let k = 0; k < 40; k++) assert.equal(f.entrar(ps[k]), null);
  assert.equal(f.entrar(ps[40]), ps[0]);
  assert.equal(f.ativos.length, 40);
  assert.ok(!f.ativos.includes(ps[0]));
});

test('sair remove o pulso', () => {
  const f = new FilaPulsos();
  const a = {}, b = {};
  f.entrar(a); f.entrar(b); f.sair(a); f.sair({});
  assert.deepEqual(f.ativos, [b]);
});

test('espalhar divide a janela', () => {
  assert.deepEqual(espalhar(4), [0, 1250, 2500, 3750]);
  assert.deepEqual(espalhar(0), []);
});

test('ativos é cópia e limpar devolve os removidos', () => {
  const f = new FilaPulsos();
  const a = {}, b = {};
  f.entrar(a); f.entrar(b);
  f.ativos.length = 0;
  assert.equal(f.ativos.length, 2);
  assert.deepEqual(f.limpar(), [a, b]);
  assert.deepEqual(f.ativos, []);
});
