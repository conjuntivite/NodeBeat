import test from 'node:test';
import assert from 'node:assert/strict';
import { rota, saidaDaPraca } from '../../web/tv3d/ruas.js';
import { B } from '../../web/tv3d/layout.js';

const praca = [0, 0];
const destinos = [{ x: -2 * B, z: 2 * B - B / 2 }, { x: 3 * B + 1.5, z: 3 * B - B / 2 }, { x: B, z: -B / 2 }, { x: 0, z: 3 * B - B / 2 }];
const naRua = (v, tol) => Math.abs(((v - B / 2) / B) - Math.round((v - B / 2) / B)) * B <= tol + 1e-9;

test('rota anda só sobre ruas', () => {
  for (const d of destinos) for (const f of [0, 1, 5, 7]) {
    const p = rota(praca, d, f);
    for (let k = 1; k < p.length; k++) assert.ok(p[k].x === p[k - 1].x || p[k].z === p[k - 1].z, `diagonal f=${f}`);
    for (const q of p.slice(1, -1)) assert.ok(naRua(q.x, f * 0.16) || naRua(q.z, f * 0.16), `fora da rua ${q.x},${q.z}`);
  }
});

test('rota começa na saída da praça e termina na frente do lote', () => {
  for (const d of destinos) for (const f of [0, 3]) {
    const p = rota(praca, d, f);
    const s = saidaDaPraca(praca);
    assert.ok(Math.hypot(p[0].x - s.x, p[0].z - s.z) < 1e-6);
    const u = p[p.length - 1];
    assert.ok(Math.hypot(u.x - d.x, u.z - d.z) < 1e-6);
  }
});

test('faixas paralelas não coincidem', () => {
  for (const d of destinos) {
    const a = rota(praca, d, 0).slice(1, -1), b = rota(praca, d, 1).slice(1, -1);
    for (const p of a) assert.ok(!b.some((q) => q.x === p.x && q.z === p.z));
  }
});
