import * as THREE from './vendor/three/three.module.js';
import { CSS2DObject } from './vendor/three/addons/renderers/CSS2DRenderer.js';
import { criarCena, llParaVec, PALETA, R } from './cena.js';
import { montarCidade } from './maquetes.js';
import { posicionar } from './layout.js';
import { FilaPulsos, espalhar } from './fila.js';
import { indexar, mapearAtaque, origemDoPulso } from './mapear.js';
import { iniciarFeed } from './feed.js';

const cena = criarCena(document.getElementById('cena'), document.getElementById('rotulos'));
let locais = new Map(); // nome -> { grupo, base, frente, curva, etiqueta, cartao }
let indice = indexar([]);
const fila = new FilaPulsos(40);
const estado = new Map(); // nome -> { n, ultimo } (sobrevive à remontagem da cidade)
const timers = new Set(); // disparos atrasados ainda não executados

// Busca os locais, posiciona e remonta a cidade (a Task 7 chama de novo ao trocar um desenho).
let seq = 0;
export async function remontar() {
  const minha = ++seq;
  const r = await fetch('/api/tv/locais');
  if (!r.ok) throw new Error(`/api/tv/locais ${r.status}`);
  const dados = await r.json();
  if (minha !== seq) return null; // chegou outra chamada depois: resultado velho é descartado
  const layout = posicionar(dados);
  const letreiros = new Map(dados.map((d) => [d.nome, d.letreiro]));
  for (const l of layout.lotes) l.letreiro = letreiros.get(l.nome);
  descartarPulsos();
  locais = montarCidade(cena, layout);
  indice = indexar(dados);
  for (const [nome, l] of locais) {
    const rot = cena.etiquetas.find((e) => e.el === l.etiqueta);
    const c = new CSS2DObject(l.cartao);
    c.position.copy(rot.pos);
    c.center.set(0.5, 0);
    cena.cidade.add(c);
    atualizarLocal(nome);
  }
  cena.enquadrar(layout);
  return { layout, locais };
}

// ---------- pulsos ----------
const pulsoVS = 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }';
const pulsoFS = `uniform float cabeca; uniform float cauda; uniform vec3 cor; varying vec2 vUv;
void main(){ float d = cabeca - vUv.x; if (d < 0. || d > cauda) discard; float k = 1. - d / cauda; k = k*k;
  vec3 c = mix(cor, vec3(1.), smoothstep(.85, 1., k)); gl_FragColor = vec4(c * (1.5 + 8.*k), k); }`;

function etiquetaBandeira(cc, sigla) {
  const el = document.createElement('div');
  el.className = 'bandeira';
  if (cc) {
    const img = document.createElement('img');
    img.alt = '';
    img.src = `../assets/assets/bandeiras/${cc}.png`;
    img.addEventListener('error', () => img.remove()); // sem PNG: fica só a sigla
    el.append(img);
  }
  const t = document.createElement('span');
  t.className = 'num';
  t.textContent = sigla;
  el.append(t);
  return el;
}

function destruirPulso(p) {
  cena.scene.remove(p.m, p.bandeira);
  cena.globo.remove(p.marca);
  p.m.geometry.dispose(); p.mat.dispose();
  p.marca.geometry.dispose(); p.marca.material.dispose();
  p.bandeira.element.remove();
}

function descartarPulsos() {
  timers.forEach(clearTimeout); timers.clear();
  apagados.forEach(clearTimeout); apagados.clear();
  for (const p of fila.limpar()) destruirPulso(p);
}

function disparar(ataque, fonte) {
  const nome = mapearAtaque(ataque, indice, fonte);
  const l = locais.get(nome);
  if (!l) return;
  const o = origemDoPulso(ataque);
  cena.globo.updateMatrixWorld();
  const origem = cena.globo.localToWorld(llParaVec(o.lat, o.lon, R * 1.01));
  const inicio = l.curva.getPoint(0);
  const meio = origem.clone().lerp(inicio, 0.5).add(new THREE.Vector3(0, 1.5, 1.2));
  const caminho = new THREE.CurvePath();
  caminho.add(new THREE.QuadraticBezierCurve3(origem, meio, inicio));
  for (const c of l.curva.curves) caminho.add(c);
  const comp = caminho.getLength();
  const cauda = Math.min(0.25, 10 / comp);
  const mat = new THREE.ShaderMaterial({
    vertexShader: pulsoVS, fragmentShader: pulsoFS, transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending,
    uniforms: { cabeca: { value: 0 }, cauda: { value: cauda }, cor: { value: new THREE.Color(PALETA.pulso) } },
  });
  const m = new THREE.Mesh(new THREE.TubeGeometry(caminho, Math.ceil(comp * 8), 0.2, 10, false), mat);
  m.renderOrder = 10; // acima do chão e dos cabos
  cena.scene.add(m);
  const marca = new THREE.Mesh(new THREE.SphereGeometry(0.12, 10, 8), new THREE.MeshBasicMaterial({ color: PALETA.pulsoMarca }));
  marca.position.copy(cena.globo.worldToLocal(origem.clone()));
  cena.globo.add(marca);
  const bandeira = new CSS2DObject(etiquetaBandeira(o.bandeira, ataque.pais || '??'));
  bandeira.center.set(0.5, 1.4);
  cena.scene.add(bandeira);
  const p = { m, mat, marca, bandeira, caminho, cauda, nome, ataque, t0: performance.now(), dur: 900 + comp * 70 };
  const velho = fila.entrar(p);
  if (velho) destruirPulso(velho);
}

function animarPulsos(agora) {
  for (const p of fila.ativos) {
    const t = (agora - p.t0) / p.dur;
    if (t >= 1) { fila.sair(p); destruirPulso(p); chegou(p); continue; }
    p.mat.uniforms.cabeca.value = t * (1 + p.cauda);
    p.bandeira.position.copy(p.caminho.getPointAt(t));
  }
}

// ---------- chegada: base pisca, etiqueta soma, cartão aparece por 4 s ----------
const apagar = new Map();
const apagados = new Set(); // resets do brilho da base (só limpos ao remontar)
function atualizarLocal(nome) {
  const l = locais.get(nome), e = estado.get(nome);
  if (!l || !e) return;
  l.etiqueta.querySelector('[data-n]').textContent = e.n.toLocaleString('pt-BR');
  const c = l.cartao;
  c.replaceChildren();
  const t = document.createElement('div'); t.className = 't';
  t.append(document.createElement('i'), Object.assign(document.createElement('span'), { textContent: nome }));
  const linha = (rot, val) => {
    const d = document.createElement('div'); d.className = 'l';
    d.append(Object.assign(document.createElement('span'), { textContent: rot }), Object.assign(document.createElement('span'), { className: 'num', textContent: val }));
    return d;
  };
  c.append(t, linha('Tentativas', e.n.toLocaleString('pt-BR')));
  if (e.ultimo) c.append(linha('Origem', e.ultimo.pais_nome || e.ultimo.pais || '—'), linha('Via', String(e.ultimo.via ?? '').toUpperCase()));
}

function chegou(p) {
  const l = locais.get(p.nome);
  if (!l) return;
  const e = estado.get(p.nome) ?? { n: 0, ultimo: null };
  e.n += p.ataque.n ?? 1; e.ultimo = p.ataque;
  estado.set(p.nome, e);
  atualizarLocal(p.nome);
  l.base.borda.emissiveIntensity = 5;
  l.base.halo.material.opacity = 0.35;
  l.cartao.hidden = false; l.cartao.classList.add('atacado');
  clearTimeout(apagar.get(p.nome));
  apagar.set(p.nome, setTimeout(() => { l.cartao.hidden = true; l.cartao.classList.remove('atacado'); }, 4000));
  const t = setTimeout(() => { apagados.delete(t); l.base.borda.emissiveIntensity = 1; l.base.halo.material.opacity = 0.08; }, 900);
  apagados.add(t);
}

// ---------- feed e HUD ----------
const paises = new Set(); // união: tops (só 5) + países vistos ao vivo
let tops = { mks: null, sw: null };
const el = (id) => document.getElementById(id);
const fmt = (n) => n.toLocaleString('pt-BR');
function atualizarKpis() {
  const { mks, sw } = tops;
  el('kTot').textContent = fmt((mks?.total ?? 0) + (sw?.total ?? 0));
  el('kPais').textContent = fmt(paises.size);
  el('kLoc').textContent = fmt((mks?.por_mk ?? []).filter((x) => x.n > 0).length + ((sw?.total ?? 0) > 0 ? 1 : 0));
}

function listar(a, fonte) {
  const lista = el('lista');
  const li = document.createElement('li');
  if (a.sucesso) li.className = 'sucesso';
  const col = (cls, txt) => Object.assign(document.createElement('span'), { className: cls, textContent: txt });
  const hora = new Date(a.quando);
  li.append(col('h num', Number.isNaN(hora.getTime()) ? '--:--:--' : hora.toLocaleTimeString('pt-BR')), col('v', a.pais || '??'),
    col('v', `${mapearAtaque(a, indice, fonte) ?? a.mk_nome ?? ''} · ${String(a.via ?? '').toUpperCase()}`));
  lista.prepend(li);
  while (lista.children.length > 6) lista.lastChild.remove();
}

let pendentes = [];
function aoAtaque(a, fonte) {
  if (/^[A-Za-z]{2}$/.test(a.pais ?? '')) { paises.add(a.pais.toUpperCase()); atualizarKpis(); }
  if (!pendentes.length) setTimeout(soltar, 0); // junta o lote da resposta e o espalha em 5 s
  pendentes.push([a, fonte]);
}
function soltar() {
  const lote = pendentes.slice(-fila.teto); // aba voltou de longe: só os mais recentes
  pendentes = [];
  espalhar(lote.length, 5000).forEach((ms, k) => {
    const t = setTimeout(() => { timers.delete(t); listar(...lote[k]); if (!document.hidden) disparar(...lote[k]); }, ms);
    timers.add(t);
  });
}
iniciarFeed({
  aoAtaque,
  aoTops(mks, sw) {
    tops = { mks, sw };
    for (const t of [mks, sw]) for (const p of t?.top_paises ?? []) if (p.pais) paises.add(String(p.pais).toUpperCase());
    atualizarKpis();
  },
});

const relogio = () => { el('relogio').textContent = new Date().toLocaleTimeString('pt-BR'); };
relogio(); setInterval(relogio, 1000);

let rodando = false;
function quadro(agora) {
  if (document.hidden) { rodando = false; return; }
  animarPulsos(performance.now());
  cena.desenhar(agora);
  requestAnimationFrame(quadro);
}
function retomar() { if (!rodando && !document.hidden) { rodando = true; requestAnimationFrame(quadro); } }
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { timers.forEach(clearTimeout); timers.clear(); pendentes = []; } // ninguém desenha: descarta o que está na fila
  retomar();
});

remontar().catch((e) => console.error('tv3d', e));
retomar();
