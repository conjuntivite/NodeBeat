import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.document = { hidden: false };
const { iniciarFeed } = await import('../../web/tv3d/feed.js');
const resp = (corpo, status = 200) => ({ ok: status < 400, status, json: async () => corpo });
const espera = (ms) => new Promise((r) => setTimeout(r, ms));

test('400 zera o cursor da fonte', async () => {
  const urls = [];
  globalThis.fetch = async (u) => {
    if (!u.startsWith('/api/tv/ataques')) return resp({ total: 0 });
    urls.push(u);
    if (urls.length === 1) return resp({ cursor: 'abc', ataques: [] });
    return urls.length === 2 ? resp({}, 400) : resp({ cursor: 'novo', ataques: [] });
  };
  const f = iniciarFeed({ aoAtaque() {}, aoTops() {}, intervalos: { ataques: 5, tops: 60000 } });
  await espera(100);
  f.parar();
  assert.equal(urls[1], '/api/tv/ataques?desde=abc');
  assert.equal(urls[2], '/api/tv/ataques?desde=');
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

test('a mesma fonte não inicia segunda chamada enquanto uma está em voo', async () => {
  const chamadas = [];
  globalThis.fetch = (u) => {
    chamadas.push(u);
    return u.startsWith('/api/tv/ataques') ? new Promise(() => {}) : Promise.resolve(resp({ cursor: 'c', ataques: [], total: 0 }));
  };
  const f = iniciarFeed({ aoAtaque() {}, aoTops() {}, intervalos: { ataques: 5, tops: 5 } });
  await espera(100); // ~20 ciclos
  f.parar();
  assert.equal(chamadas.filter((u) => u.startsWith('/api/tv/ataques')).length, 1);
  assert.ok(chamadas.filter((u) => u.endsWith('/tops')).length > 1); // as outras fontes seguem
});
