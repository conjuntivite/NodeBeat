import test from 'node:test';
import assert from 'node:assert/strict';
import { pagina } from '../../web/tv3d/admin.js';

test('pagina: 10 por página, sem controles até 10', () => {
  const l = Array.from({ length: 25 }, (_, k) => k);
  assert.deepEqual(pagina(l, 2).itens, [20, 21, 22, 23, 24]);
  assert.equal(pagina(l, 0).paginas, 3);
  assert.equal(pagina(l, 9).pagina, 2); // fora da faixa: última
  assert.equal(pagina(l.slice(0, 10), 0).paginas, 1);
});

import { corpoDesenho } from '../../web/tv3d/admin.js';
test('corpoDesenho: letreiro só com sede, aparado; outros desenhos sem a chave', () => {
  assert.deepEqual(corpoDesenho('sede', '  X '), { desenho: 'sede', letreiro: 'X' });
  assert.deepEqual(corpoDesenho('casa'), { desenho: 'casa' });
  assert.ok(!('letreiro' in corpoDesenho('casa', 'X')));
});

test('rotuloStatus: no_ar, aguardando, FORA do backend e desconhecido', async () => {
  const { rotuloStatus } = await import('../../web/tv3d/admin.js');
  assert.equal(rotuloStatus('no_ar'), 'Online');
  assert.equal(rotuloStatus('aguardando'), 'Aguardando');
  for (const s of ['offline', 'vpn_caiu', 'erro_acesso']) assert.equal(rotuloStatus(s), 'Fora do ar');
  assert.equal(rotuloStatus('manutencao'), 'Manutencao');
});
