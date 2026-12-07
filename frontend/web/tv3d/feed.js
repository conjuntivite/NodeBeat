// Consulta os ataques (5 s) e os tops (60 s) das MKs e do SonicWall. Uma chamada por vez por fonte; pausa com a aba oculta.
const ROTAS = { mks: '/api/tv/ataques', sonicwall: '/api/tv/sonicwall/ataques' };
const TOPS = { mks: '/api/tv/tops', sonicwall: '/api/tv/sonicwall/tops' };

async function buscar(url) {
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok) throw new Error(`${url} ${r.status}`);
  return r.json();
}

export function iniciarFeed({ aoAtaque, aoTops }) {
  let parado = false;
  const cursores = { mks: '', sonicwall: '' };
  const timers = new Set();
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
      const d = await buscar(`${ROTAS[fonte]}?desde=${encodeURIComponent(cursores[fonte])}`);
      if (typeof d.cursor === 'string' && d.cursor) cursores[fonte] = d.cursor;
      for (const a of d.ataques ?? []) aoAtaque(a, fonte);
    }, 5000);
  }
  ciclo(async () => {
    const [mks, sw] = await Promise.all([buscar(TOPS.mks), buscar(TOPS.sonicwall)]);
    aoTops(mks, sw);
  }, 60000);
  return { parar() { parado = true; timers.forEach(clearTimeout); timers.clear(); } };
}
