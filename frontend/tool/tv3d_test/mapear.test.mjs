import test from 'node:test';
import assert from 'node:assert/strict';
import { indexar, mapearAtaque, origemDoPulso } from '../../web/tv3d/mapear.js';

const locais = [{ nome: 'INVIOLAVEL - VPNS', desenho: 'predio' }, { nome: 'Sede', desenho: 'sede', fw: true }, { nome: 'Outro', desenho: 'casa', fw: true }];

test('mks: casa pelo nome sem diferenciar caixa/espaço', () => {
  assert.equal(mapearAtaque({ mk_nome: ' inviolavel - vpns ' }, indexar(locais), 'mks'), 'INVIOLAVEL - VPNS');
});

test('sonicwall: vai para o primeiro firewall', () => {
  assert.equal(mapearAtaque({}, indexar(locais), 'sonicwall'), 'Sede');
  assert.equal(mapearAtaque({}, indexar([locais[0]]), 'sonicwall'), null);
});

test('local desconhecido → null', () => {
  assert.equal(mapearAtaque({ mk_nome: 'x' }, indexar(locais), 'mks'), null);
  assert.equal(mapearAtaque({}, indexar(locais), 'mks'), null);
});

test('origemDoPulso', () => {
  assert.deepEqual(origemDoPulso({ pais: 'BR', lat: null, lon: null }), { lat: 90, lon: 0, bandeira: null });
  assert.deepEqual(origemDoPulso({}), { lat: 90, lon: 0, bandeira: null });
  assert.deepEqual(origemDoPulso({ pais: 'BR', lat: -10, lon: -50 }), { lat: -10, lon: -50, bandeira: 'br' });
});
