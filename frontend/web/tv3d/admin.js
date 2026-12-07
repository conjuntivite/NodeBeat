// Admin da cidade: painel de detalhe (clique na maquete/etiqueta) e lista "Desenhos" com troca de desenho.
// Só liga com admin: true em /api/auth/me; qualquer 401/403 desliga tudo. Texto da API entra só por textContent.
import * as THREE from './vendor/three/three.module.js';

const DESENHOS = [['predio', 'Prédio'], ['escola', 'Escola'], ['casa', 'Casa'], ['barracao', 'Barracão'], ['sede', 'Sede'], ['condominio', 'Condomínio fechado']];
const ICONES = {
  predio: 'M6 21V4h12v17M9 8h2M13 8h2M9 12h2M13 12h2M10 21v-4h4v4',
  escola: 'M3 21V10l9-6 9 6v11M3 21h18M10 21v-5h4v5M12 10v2',
  casa: 'M3 12l9-8 9 8M5 10v11h14V10M10 21v-6h4v6',
  barracao: 'M3 21V10l9-4 9 4v11M3 21h18M8 21v-7h8v7',
  sede: 'M4 21V8l8-5 8 5v13M2 21h20M8 12h2M14 12h2M8 16h2M14 16h2',
  condominio: 'M10 20H3V8h18v12h-7M6 16l2-2 2 2v2H6zM14 16l2-2 2 2v2h-4z',
};
const TIPO = { predio: 'Condomínio', escola: 'Escola', casa: 'Casa', barracao: 'Barracão', sede: 'Sede', condominio: 'Condomínio fechado' };
const POR_PAGINA = 10;
const NS = 'http://www.w3.org/2000/svg';

// Corpo do PUT: letreiro só vai com 'sede' (aparado); nos outros desenhos a chave não existe e o gravado é mantido.
export function corpoDesenho(desenho, letreiro) {
  return desenho === 'sede' && letreiro !== undefined ? { desenho, letreiro: letreiro.trim() } : { desenho };
}

export function pagina(lista, p, tam = POR_PAGINA) {
  const paginas = Math.max(1, Math.ceil(lista.length / tam));
  const k = Math.min(Math.max(0, p), paginas - 1);
  return { itens: lista.slice(k * tam, (k + 1) * tam), pagina: k, paginas };
}

// Status do MK na API: no_ar, aguardando (sem leitura ainda) e os de FORA do backend (offline, vpn_caiu, erro_acesso).
const FORA = new Set(['offline', 'vpn_caiu', 'erro_acesso']);
export function rotuloStatus(s) {
  if (s === 'no_ar') return 'Online';
  if (s === 'aguardando') return 'Aguardando';
  if (FORA.has(s)) return 'Fora do ar';
  const t = String(s ?? '');
  return t ? t[0].toUpperCase() + t.slice(1) : 'Aguardando';
}

const chave = (n) => String(n ?? '').trim().toLowerCase();
const fmt = (n) => Number(n ?? 0).toLocaleString('pt-BR');

function h(tag, cls, ...filhos) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  e.append(...filhos.filter((f) => f !== null && f !== undefined));
  return e;
}
const txt = (tag, cls, t) => Object.assign(h(tag, cls), { textContent: t });
function svg(d, tam = 16) {
  const s = document.createElementNS(NS, 'svg');
  for (const [k, v] of Object.entries({ width: tam, height: tam, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5, 'aria-hidden': 'true' })) s.setAttribute(k, v);
  const p = document.createElementNS(NS, 'path');
  p.setAttribute('d', d);
  s.append(p);
  return s;
}
function botao(cls, rotulo, filho, aoClicar) {
  const b = h('button', cls, filho);
  b.type = 'button';
  b.setAttribute('aria-label', rotulo);
  b.title = rotulo;
  b.addEventListener('click', aoClicar);
  return b;
}

export async function iniciarAdmin({ cena, aoTrocarDesenho }) {
  const estado = { ativo: false };
  try {
    const r = await fetch('/api/auth/me');
    if (!r.ok || !(await r.json()).admin) return estado;
  } catch { return estado; }
  estado.ativo = true;

  const painel = document.getElementById('detalhe');
  const btn = document.getElementById('btnDesenhos');
  const dom = cena.renderer.domElement;
  let ids = new Map(); // nome -> { id, fw, status }
  let locais = []; // /api/tv/locais: nome, desenho, letreiro, fw
  let vista = null; // { tipo: 'lista', p } | { tipo: 'item', item }
  let ficha = 0; // descarta resposta de painel que não é mais a aberta

  function desativar() {
    estado.ativo = false;
    fechar();
    btn.hidden = true;
    document.body.classList.remove('admin');
  }
  async function api(url, opc) {
    const r = await fetch(url, opc);
    if (r.status === 401 || r.status === 403) { desativar(); throw new Error('sem permissão'); }
    if (!r.ok) throw new Error(`${url} ${r.status}`);
    return r.status === 204 ? null : r.json();
  }

  let idsEm = 0;
  async function carregarIds(forcar = false) {
    if (!forcar && Date.now() - idsEm < 30000) return; // status e novos equipamentos: no máximo a cada 30 s
    idsEm = Date.now();
    const [st, fws] = await Promise.all([api('/api/status'), api('/api/firewalls')]);
    ids = new Map();
    for (const m of st.mks ?? []) ids.set(chave(m.nome), { id: m.id, fw: false, status: rotuloStatus(m.status) });
    for (const f of fws) ids.set(chave(f.nome), { id: f.id, fw: true, status: f.snmp_ok === true ? 'Online' : f.snmp_ok === false ? 'Sem resposta' : 'Aguardando' });
  }
  async function carregarLocais() {
    const r = await fetch('/api/tv/locais');
    if (r.ok) locais = await r.json();
  }
  const itemDe = (l) => { const i = ids.get(chave(l.nome)); return i ? { ...i, nome: l.nome, desenho: l.desenho, letreiro: l.letreiro } : null; };

  // ---------- painel ----------
  function fechar() {
    vista = null; ficha++;
    painel.hidden = true;
    painel.replaceChildren();
    document.body.classList.remove('detalhe-aberto');
  }
  function mostrar(filhos) {
    const a = document.activeElement;
    const foco = painel.contains(a) ? (a.matches('.mini') ? { cod: a.dataset.cod, item: a.dataset.item } : a.matches('input') ? { input: a.selectionStart } : null) : null;
    painel.replaceChildren(...filhos);
    painel.hidden = false;
    document.body.classList.add('detalhe-aberto');
    const alvo = (foco?.cod && [...painel.querySelectorAll('.mini')].find((b) => b.dataset.cod === foco.cod && b.dataset.item === foco.item))
      || (foco && 'input' in foco && painel.querySelector('input')) || painel.querySelector('h3');
    alvo?.focus();
    if (foco && 'input' in foco && alvo?.matches('input')) alvo.setSelectionRange(foco.input, foco.input);
  }
  const cabecalho = (pequeno, titulo) => h('div', 'cab', h('div', '', txt('small', '', pequeno), Object.assign(txt('h3', '', titulo), { tabIndex: -1 })),
    botao('fechar', 'Fechar', svg('M6 6l12 12M18 6L6 18'), fechar));
  const pilula = (s) => txt('span', `pilula ${s === 'Online' ? 'ok' : 'ruim'}`, s);
  const secao = (titulo, ...filhos) => h('section', '', txt('h4', '', titulo), ...filhos);
  const lin = (rotulo, valor, num) => [txt('dt', '', rotulo), txt('dd', num ? 'num' : '', valor || '—')];
  const aviso = () => painel.querySelector('.aviso');

  async function trocar(item, desenho, letreiro) {
    const corpo = corpoDesenho(desenho, letreiro), minhaFicha = ficha;
    try {
      await api(`/api/${item.fw ? 'firewalls' : 'mks'}/${item.id}/desenho`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) });
    } catch (e) {
      if (estado.ativo && aviso()) aviso().textContent = 'Não foi possível salvar o desenho.';
      return;
    }
    if (!estado.ativo) return;
    try {
      if ((await aoTrocarDesenho()) === null) return; // outra remontagem passou na frente
    } catch {
      if (estado.ativo && aviso()) aviso().textContent = 'Salvo, mas não foi possível atualizar a cidade.';
      return;
    }
    await carregarLocais();
    if (ficha !== minhaFicha) return; // o admin já abriu outra coisa
    const l = locais.find((x) => chave(x.nome) === chave(item.nome));
    if (!l) return;
    if (vista?.tipo === 'item') abrirItem({ ...item, desenho: l.desenho, letreiro: corpo.letreiro ?? item.letreiro });
    else if (vista?.tipo === 'lista') abrirLista(vista.p);
  }

  // Seletor de desenho: uma miniatura por desenho; "Sede" pede o letreiro antes de salvar (só no detalhe).
  function seletor(item, comLetreiro, rascunho = { escolhido: item.desenho, letreiro: item.letreiro ?? '' }) {
    const caixa = h('div', 'desenhos');
    const campo = h('div', 'letreiro');
    const entrada = h('input');
    entrada.type = 'text'; entrada.maxLength = 24; entrada.value = rascunho.letreiro;
    entrada.addEventListener('input', () => { rascunho.letreiro = entrada.value; rascunho.editado = true; });
    entrada.setAttribute('aria-label', 'Letreiro (até 24 caracteres)');
    entrada.placeholder = 'Letreiro';
    campo.append(entrada, botao('salvar', 'Salvar letreiro', txt('span', '', 'Salvar'), () => trocar(item, 'sede', entrada.value)));
    campo.hidden = !(comLetreiro && rascunho.escolhido === 'sede');
    for (const [cod, nome] of DESENHOS) {
      const b = botao('mini', nome, svg(ICONES[cod], 24), () => {
        if (cod === 'sede' && comLetreiro) { rascunho.escolhido = cod; campo.hidden = false; marcar(); return; }
        if (cod === 'sede') { abrirItem(item, 'sede'); return; } // na lista o letreiro fica no detalhe
        if (cod !== item.desenho) trocar(item, cod);
      });
      b.dataset.cod = cod; b.dataset.item = item.nome;
      caixa.append(b);
    }
    const marcar = () => caixa.querySelectorAll('.mini').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.cod === rascunho.escolhido)));
    marcar();
    return comLetreiro ? h('div', '', caixa, campo) : caixa;
  }

  function barras(lista) {
    const max = Math.max(1, ...lista.map((p) => p.n));
    return lista.length ? lista.map((p) => {
      const i = h('i');
      i.style.setProperty('--w', `${(p.n / max) * 100}%`);
      return h('div', 'barra', txt('span', '', p.pais_nome || p.pais || 'Desconhecido'), i, txt('b', 'num', fmt(p.n)));
    }) : [txt('p', 'ultimo', '—')];
  }
  const chips = (vias) => {
    const e = Object.entries(vias ?? {});
    return h('div', 'chips', ...(e.length ? e.map(([v, n]) => h('span', '', `${v.toUpperCase()} `, txt('b', 'num', fmt(n)))) : [document.createTextNode('—')]));
  };
  const ataques = (acesso, aceitos) => h('div', 'ataques',
    secao('Ataques em 24 h', h('div', 'kpis',
      h('div', '', txt('small', '', 'Tentativas'), txt('b', 'num', fmt(acesso?.total))),
      aceitos === null ? null : h('div', '', txt('small', '', 'Acessos aceitos'), txt('b', `num ${aceitos ? 'neg' : ''}`, fmt(aceitos))))),
    secao('Países de origem', ...barras(acesso?.top_paises ?? [])),
    secao('Serviços visados', chips(acesso?.por_via)));

  async function abrirItem(item, escolhido = item.desenho) {
    const minha = ++ficha;
    vista = { tipo: 'item', item };
    const rascunho = { escolhido, letreiro: item.letreiro ?? '' }; // sobrevive à segunda renderização
    await carregarIds().catch(() => {});
    if (minha !== ficha) return;
    item = { ...item, status: ids.get(chave(item.nome))?.status ?? item.status };
    const topo = [cabecalho(TIPO[item.desenho] ?? 'Local', item.nome), pilula(item.status), txt('p', 'aviso', ''), secao('Desenho da cidade', seletor(item, true, rascunho))];
    mostrar([...topo, txt('p', 'ultimo', 'Carregando...')]);
    let corpo;
    try {
      if (item.fw) {
        const [fw, tops] = await Promise.all([api(`/api/firewalls/${item.id}`), fetch('/api/tv/sonicwall/tops').then((r) => (r.ok ? r.json() : null)).catch(() => null)]);
        const ult = fw.ultimo_evento ? new Date(fw.ultimo_evento).toLocaleString('pt-BR') : null;
        corpo = [secao('Equipamento', h('dl', '', ...lin('IP', fw.ip, true), ...lin('Versão', fw.versao), ...lin('Alertas abertos', fmt(fw.alertas_abertos), true), ...lin('Último evento', ult, true))),
          ataques(tops, null)];
      } else {
        const [mk, pn, inv] = await Promise.all([
          api(`/api/mks/${item.id}`),
          api(`/api/eventos/painel?periodo=24h&mk=${encodeURIComponent(item.id)}`).then((p) => p.blocos?.acesso ?? null).catch((e) => { if (!estado.ativo) throw e; return null; }),
          api(`/api/mks/${item.id}/inventario`).catch((e) => { if (!estado.ativo) throw e; return null; }),
        ]);
        const tuneis = mk.estado?.tuneis ?? [];
        const vpn = tuneis.length ? `${tuneis.filter((t) => t.situacao === 'de_pe').length} de ${tuneis.length} de pé` : null;
        const rede = (inv?.redes ?? []).filter((x) => !x.tunel && x.origem !== 'ipsec').slice(0, 3).map((x) => x.rede).join(', ');
        if (!rascunho.editado) rascunho.letreiro = mk.letreiro || rascunho.letreiro;
        corpo = [secao('Equipamento', h('dl', '', ...lin('Modelo', mk.ficha?.modelo), ...lin('RouterOS', mk.ficha?.routeros), ...lin('IP público', mk.ip_publico, true),
          ...lin('Rede local', rede, true), ...lin('VPN', vpn), ...lin('Provedor', mk.provedor))),
          ataques(pn, pn ? (pn.logins_externos ?? []).length : null)];
      }
    } catch { if (minha === ficha) mostrar([...topo, txt('p', 'ultimo', 'Não foi possível carregar os dados.')]); return; }
    if (minha === ficha) { mostrar([...topo.slice(0, 3), secao('Desenho da cidade', seletor(item, true, rascunho)), ...corpo]); ataquesEm = Date.now(); }
  }

  // Ataque novo no local aberto: troca só o bloco de números (sem recriar o painel, o foco e a rolagem ficam); no máximo 1 busca a cada 10 s.
  let ataquesEm = 0;
  async function atualizarAtaques(nome) {
    const item = vista?.tipo === 'item' ? vista.item : null;
    const bloco = painel.querySelector('.ataques');
    if (!item || !bloco || chave(item.nome) !== chave(nome) || Date.now() - ataquesEm < 10000) return;
    ataquesEm = Date.now();
    const minha = ficha;
    try {
      let novo;
      if (item.fw) novo = ataques(await fetch('/api/tv/sonicwall/tops').then((r) => (r.ok ? r.json() : null)), null);
      else {
        const pn = (await api(`/api/eventos/painel?periodo=24h&mk=${encodeURIComponent(item.id)}`)).blocos?.acesso ?? null;
        novo = ataques(pn, pn ? (pn.logins_externos ?? []).length : null);
      }
      if (minha === ficha && estado.ativo) bloco.replaceWith(novo);
    } catch { /* mantém os números anteriores */ }
  }
  estado.aoAtaque = (nome) => { if (estado.ativo) atualizarAtaques(nome); };

  async function abrirLista(p = 0) {
    const minha = ++ficha;
    await Promise.all([carregarLocais(), carregarIds()]).catch(() => {});
    if (minha !== ficha || !estado.ativo) return;
    const itens = locais.map(itemDe).filter(Boolean);
    const pg = pagina(itens, p);
    vista = { tipo: 'lista', p: pg.pagina };
    const linhas = pg.itens.map((it) => {
      const nome = txt('button', 'nome', it.nome);
      nome.type = 'button';
      nome.addEventListener('click', () => abrirItem(it));
      return h('div', 'linha', h('div', 'l1', nome, pilula(it.status)), seletor(it, false));
    });
    const nav = pg.paginas > 1 ? h('div', 'paginas',
      botao('btn-icone', 'Página anterior', svg('M15 6l-6 6 6 6'), () => abrirLista(pg.pagina - 1)),
      txt('span', 'num', `${pg.pagina + 1} / ${pg.paginas}`),
      botao('btn-icone', 'Próxima página', svg('M9 6l6 6-6 6'), () => abrirLista(pg.pagina + 1))) : null;
    if (nav) { nav.children[0].disabled = pg.pagina === 0; nav.children[2].disabled = pg.pagina === pg.paginas - 1; }
    mostrar([cabecalho('Cidade dos ataques', 'Desenhos'), txt('p', 'aviso', ''), ...linhas, nav]);
  }

  // ---------- clique: apertar e soltar sem arrastar (arrastar gira a câmera) ----------
  const ray = new THREE.Raycaster(), mouse = new THREE.Vector2();
  function localSob(e) {
    const r = dom.getBoundingClientRect();
    mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(mouse, cena.camera);
    for (let o = ray.intersectObjects(cena.clicaveis, true)[0]?.object; o; o = o.parent) if (o.userData.local) return o.userData.local;
    return null;
  }
  async function abrirPorNome(nome) {
    const achar = () => { const l = locais.find((x) => chave(x.nome) === chave(nome)); return l && itemDe(l); };
    let it = achar();
    if (!it) { await Promise.all([carregarLocais(), carregarIds(true)]).catch(() => {}); it = estado.ativo && achar(); } // equipamento novo
    if (it) abrirItem(it);
  }
  let apertou = null;
  dom.addEventListener('pointerdown', (e) => { apertou = [e.clientX, e.clientY]; });
  dom.addEventListener('pointerup', (e) => {
    if (!estado.ativo || !apertou || Math.hypot(e.clientX - apertou[0], e.clientY - apertou[1]) > 5) return;
    const nome = localSob(e);
    if (nome) abrirPorNome(nome); else fechar();
  });
  dom.addEventListener('pointermove', (e) => { dom.style.cursor = estado.ativo && localSob(e) ? 'pointer' : ''; });
  document.getElementById('rotulos').addEventListener('click', (e) => {
    const n = estado.ativo && e.target.closest?.('.cartao')?.querySelector('[data-nome]');
    if (n) abrirPorNome(n.textContent);
  });
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && estado.ativo) fechar(); });
  btn.addEventListener('click', () => abrirLista(0));

  try { await Promise.all([carregarIds(true), carregarLocais()]); } catch { estado.ativo = false; return estado; }
  document.body.classList.add('admin');
  btn.hidden = false;
  return estado;
}
