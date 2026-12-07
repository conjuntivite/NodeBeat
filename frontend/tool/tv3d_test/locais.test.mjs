import test from 'node:test';
import assert from 'node:assert/strict';
import { atrasoRetentativa, locaisMudaram } from '../../web/tv3d/locais.js';

test('atrasoRetentativa: 5, 10, 20, 40 s e teto de 60 s', () => {
  assert.deepEqual([0, 1, 2, 3, 4, 5, 20].map(atrasoRetentativa), [5000, 10000, 20000, 40000, 60000, 60000, 60000]);
});

test('locaisMudaram: mesmo texto não remonta, texto diferente remonta', () => {
  assert.equal(locaisMudaram('[{"nome":"A"}]', '[{"nome":"A"}]'), false);
  assert.equal(locaisMudaram('[{"nome":"A"}]', '[{"nome":"A"},{"nome":"B"}]'), true);
  assert.equal(locaisMudaram(null, '[]'), true); // primeira carga
});
