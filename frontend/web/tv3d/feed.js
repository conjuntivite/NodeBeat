// Consulta os ataques (5 s) e os tops (60 s) das MKs e do SonicWall. Uma chamada por vez por fonte; pausa com a aba oculta.
const ROTAS = { mks: '/api/tv/ataques', sonicwall: '/api/tv/sonicwall/ataques' };
const TOPS = { mks: '/api/tv/tops', sonicwall: '/api/tv/sonicwall/tops' };

async function buscar(url) {
  const r = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(15000) }); // conexão pendurada não trava a fonte
  if (!r.ok) throw Object.assign(new Error(`${url} ${r.status}`), { status: r.status });
  return r.json();
}

export function iniciarFeed({ aoAtaque, aoTops, intervalos = { ataques: 5000, tops: 60000 } }) { // intervalos: só os testes mudam
  let parado = false;
  const cursores = { mks: '', sonicwall: '' };
  const timers = new Set();
  const ultimos = { mks: null, sw: null }; // último tops bom de cada lado
  // roda fn a cada ms; só agenda a próxima depois que a atual termina (sem acumular chamadas)
  const ciclo = (fn, ms) => {
    const passo = async () => {
      timers.delete(t);
      if (parado) return;
      if (!document.hidden) { try { await fn(); } catch (e) { console.warn('tv3d feed', e.message); } }
      if (!parado) { t = setTimeout(passo, ms); timers.add(t); }
    };
    let t = setTimeout(passo, 0); timers.add(t);
  };
  for (const fonte of ['mks', 'sonicwall']) {
    ciclo(async () => {
      let d;
      try { d = await buscar(`${ROTAS[fonte]}?desde=${encodeURIComponent(cursores[fonte])}`); }
      catch (e) { if (e.status === 400) cursores[fonte] = ''; throw e; } // cursor inválido: a próxima chamada fixa outro
      if (typeof d.cursor === 'string' && d.cursor) cursores[fonte] = d.cursor;
      for (const a of d.ataques ?? []) aoAtaque(a, fonte);
    }, intervalos.ataques);
  }
  ciclo(async () => {
    const [a, b] = await Promise.allSettled([buscar(TOPS.mks), buscar(TOPS.sonicwall)]);
    if (a.status === 'fulfilled') ultimos.mks = a.value;
    if (b.status === 'fulfilled') ultimos.sw = b.value;
    if (ultimos.mks || ultimos.sw) aoTops(ultimos.mks, ultimos.sw);
  }, intervalos.tops);
  return { parar() { parado = true; timers.forEach(clearTimeout); timers.clear(); } };
}
