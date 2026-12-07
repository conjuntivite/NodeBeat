import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.document = { hidden: false };
const { iniciarFeed } = await import('../../web/tv3d/feed.js');
const resp = (corpo, status = 200) => ({ ok: status < 400, status, json: async () => corpo });
const espera = (ms) => new Promise((r) => setTimeout(r, ms));

test('400 zera o cursor da fonte', async () => {
  const urls = [];
  globalThis.fetch = async (u) => {
    urls.push(u);
    if (u.startsWith('/api/tv/ataques')) return urls.filter((x) => x.startsWith('/api/tv/ataques')).length === 1 ? resp({}, 400) : resp({ cursor: 'c', ataques: [] });
    return resp({ total: 0 });
  };
  const f = iniciarFeed({ aoAtaque() {}, aoTops() {} });
  await espera(50);
  f.parar();
  assert.ok(urls.some((u) => u === '/api/tv/ataques?desde='));
});

test('falha do SonicWall nos tops ainda entrega os das MKs', async () => {
  globalThis.fetch = async (u) => (u === '/api/tv/sonicwall/tops' ? resp({}, 500) : resp({ cursor: 'c', ataques: [], total: 7 }));
  let recebido;
  const f = iniciarFeed({ aoAtaque() {}, aoTops: (mks, sw) => { recebido = { mks, sw }; } });
  await espera(50);
  f.parar();
  assert.equal(recebido.mks.total, 7);
  assert.equal(recebido.sw, null);
});

test('não inicia segunda chamada enquanto uma está em voo', async () => {
  let ativas = 0, maximo = 0;
  globalThis.fetch = async () => { ativas++; maximo = Math.max(maximo, ativas); await espera(20); ativas--; return resp({ cursor: 'c', ataques: [], total: 0 }); };
  const f = iniciarFeed({ aoAtaque() {}, aoTops() {} });
  await espera(100);
  f.parar();
  // 3 ciclos independentes (mks, sonicwall, tops com 2 chamadas) = no máximo 4 simultâneas; nunca mais por fonte
  assert.ok(maximo <= 4, `máximo simultâneo ${maximo}`);
});
