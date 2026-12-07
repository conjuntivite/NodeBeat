// Situação da MK na cidade: 'fora' = prédio vermelho em chamas (com fumaça); 'alerta' = fumaça; ok = sem efeito.
import * as THREE from './vendor/three/three.module.js';
import { PALETA as P } from './cena.js';

const SUBIDA = { fogo: 3, fumaca: 6 }, DURACAO = { fogo: 1100, fumaca: 4500 }, TAMANHO = { fogo: 1.1, fumaca: 2.8 };
const cFogo = [new THREE.Color(P.fogoMiolo), new THREE.Color(P.fogo), new THREE.Color(P.incendio)];
const cFumaca = new THREE.Color(P.fumaca), cFumacaClara = new THREE.Color(P.fumacaClara);

let tex = null;
function textura() { // borrão redondo e macio, compartilhado por todas as partículas
  if (tex) return tex;
  const c = Object.assign(document.createElement('canvas'), { width: 64, height: 64 }), g = c.getContext('2d');
  const r = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  r.addColorStop(0, 'rgba(255,255,255,1)'); r.addColorStop(0.4, 'rgba(255,255,255,.6)'); r.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = r; g.fillRect(0, 0, 64, 64);
  return (tex = new THREE.CanvasTexture(c));
}

// n partículas em laço: cada uma nasce num ponto da caixa do prédio, sobe e some; fase própria para não pulsarem juntas
function sistema(tipo, caixa, n) {
  const pos = new Float32Array(n * 3), cor = new Float32Array(n * 4), base = [];
  const { min, max } = caixa, rnd = (a, b) => a + Math.random() * (b - a);
  for (let i = 0; i < n; i++) {
    if (tipo === 'fumaca' || Math.random() < 0.55) base.push([rnd(min.x, max.x), max.y - 0.1, rnd(min.z, max.z)]); // telhado
    else { // janelas: um ponto na fachada
      const lado = Math.floor(Math.random() * 4), y = rnd(min.y + 0.3, max.y);
      const x = lado < 2 ? rnd(min.x, max.x) : lado === 2 ? min.x : max.x, z = lado >= 2 ? rnd(min.z, max.z) : lado === 0 ? min.z : max.z;
      base.push([x, y, z]);
    }
    base[i].push(Math.random(), rnd(0.7, 1.3)); // fase e velocidade
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.setAttribute('color', new THREE.BufferAttribute(cor, 4));
  const fogo = tipo === 'fogo';
  const mat = new THREE.PointsMaterial({ map: textura(), vertexColors: true, transparent: true, depthWrite: false,
    blending: fogo ? THREE.AdditiveBlending : THREE.NormalBlending, sizeAttenuation: false, toneMapped: fogo });
  const pts = new THREE.Points(geo, mat);
  pts.frustumCulled = false;
  pts.renderOrder = fogo ? 3 : 2;
  const tmp = new THREE.Color();
  pts.userData.animar = (agora, pxPorUnidade) => {
    mat.size = TAMANHO[tipo] * pxPorUnidade;
    for (let i = 0; i < n; i++) {
      const [x, y, z, fase, vel] = base[i], v = (agora * vel / DURACAO[tipo] + fase) % 1;
      const entra = Math.min(1, v * 8);
      if (fogo) {
        pos.set([x + Math.sin(agora / 180 + fase * 40) * 0.12, y + v * SUBIDA.fogo, z], i * 3);
        if (v < 0.5) tmp.lerpColors(cFogo[0], cFogo[1], v * 2); else tmp.lerpColors(cFogo[1], cFogo[2], (v - 0.5) * 2);
        const a = entra * (1 - v) * 1.1; // aditivo: a cor já vai escurecida
        cor.set([tmp.r * a, tmp.g * a, tmp.b * a, 1], i * 4);
      } else {
        pos.set([x + v * 1.4 + Math.sin(fase * 40) * v * 0.6, y + v * SUBIDA.fumaca, z + Math.cos(fase * 40) * v * 0.6], i * 3); // vento leve para +x
        tmp.lerpColors(cFumaca, cFumacaClara, v);
        cor.set([tmp.r, tmp.g, tmp.b, Math.min(1, Math.sin(Math.PI * v) * 1.6) * 0.9 * entra], i * 4);
      }
    }
    geo.attributes.position.needsUpdate = geo.attributes.color.needsUpdate = true;
  };
  return pts;
}

// troca os materiais do grupo por cópias puxadas para o vermelho (as originais são compartilhadas entre prédios)
function tingir(grupo) {
  const red = new THREE.Color(P.incendio), brasa = new THREE.Color(P.fogo);
  grupo.traverse((o) => {
    if (!o.isMesh) return;
    o.userData.matOrig = o.material;
    o.material = [].concat(o.material).map((m) => {
      const c = m.clone();
      c.color?.lerp(red, 0.9);
      c.emissive?.lerp(brasa, 0.9);
      c.emissiveIntensity *= 0.6; // janelas em brasa sem estourar o bloom para o rosa
      return c;
    });
    if (!Array.isArray(o.userData.matOrig)) o.material = o.material[0];
  });
}
function destingir(grupo) {
  grupo.traverse((o) => {
    if (!o.userData.matOrig) return;
    for (const m of [].concat(o.material)) m.dispose();
    o.material = o.userData.matOrig;
    delete o.userData.matOrig;
  });
}

export function criarEfeitos(cena) {
  const ativos = new Map(); // nome -> { sit, grupo, pts: [] }

  function remover(nome) {
    const e = ativos.get(nome);
    for (const p of e.pts) { p.parent?.remove(p); p.geometry.dispose(); p.material.dispose(); }
    if (e.sit === 'fora') destingir(e.grupo);
    ativos.delete(nome);
  }

  function criar(nome, sit, grupo) {
    const caixa = new THREE.Box3().setFromObject(grupo), alt = caixa.max.y - caixa.min.y;
    const pts = [sistema('fumaca', caixa, 90)];
    if (sit === 'fora') { tingir(grupo); pts.push(sistema('fogo', caixa, Math.min(160, Math.round(60 + alt * 6)))); }
    for (const p of pts) cena.cidade.add(p);
    ativos.set(nome, { sit, grupo, pts });
  }

  return {
    // locais: nome -> { grupo } (montarCidade); situacoes: nome -> 'fora' | 'alerta'. Cidade remontada = grupo novo: refaz.
    aplicar(locais, situacoes) {
      for (const [nome, e] of [...ativos]) if (situacoes.get(nome) !== e.sit || locais.get(nome)?.grupo !== e.grupo) remover(nome);
      for (const [nome, sit] of situacoes) if (!ativos.has(nome) && locais.has(nome)) criar(nome, sit, locais.get(nome).grupo);
    },
    animar(agora) {
      if (!ativos.size) return;
      const cam = cena.camera, px = innerHeight * cam.zoom / (cam.top - cam.bottom);
      for (const e of ativos.values()) for (const p of e.pts) p.userData.animar(agora, px);
    },
  };
}
