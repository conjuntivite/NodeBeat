// Maquetes da cidade: ruas, quadras, desenhos por local (porte do protótipo) e cabos pelas ruas.
import * as THREE from './vendor/three/three.module.js';
import { CSS2DObject } from './vendor/three/addons/renderers/CSS2DRenderer.js';
import { B, Q } from './layout.js';
import { rota } from './ruas.js';
import { PALETA as P } from './cena.js';

// ---------- cor por local ----------
const css = (n) => `#${n.toString(16).padStart(6, '0')}`;

function hash(s) { // FNV-1a
  let h = 2166136261;
  for (const c of s) h = Math.imul(h ^ c.codePointAt(0), 16777619) >>> 0;
  return h;
}

// Cor determinística por nome, numa paleta curta por desenho. Firewall sempre no acento vermelho/laranja.
export function variacao(nome, desenho, fw = false) {
  if (fw) return { casca: P.fw, luz: P.fwLuz };
  const p = P.variacoes[desenho] ?? P.variacoes.predio, h = hash(nome);
  return { casca: p.casca[h % p.casca.length], luz: p.luz[(h >>> 8) % p.luz.length] };
}

// ---------- materiais e utilitários ----------
const std = (color, o = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.6, metalness: 0.1, ...o });
const neon = (color, i = 2) => new THREE.MeshStandardMaterial({ color: P.preto, emissive: color, emissiveIntensity: i, roughness: 1 });

function materiais() {
  return {
    rua: std(P.rua, { roughness: 0.75, metalness: 0.05 }),
    calcada: std(P.calcada, { roughness: 0.8 }),
    quadra: std(P.quadra, { roughness: 0.85 }),
    faixa: std(P.faixa, { roughness: 0.6, emissive: P.faixaBrilho, emissiveIntensity: 0.4 }),
    poste: std(P.poste, { metalness: 0.7, roughness: 0.35 }),
    luzPoste: neon(P.luzPoste, 3.2),
    cabo: neon(P.teal, 1.3),
    predio: std(P.predio, { metalness: 0.35, roughness: 0.4 }),
    escuro: std(P.predioEscuro, { metalness: 0.4, roughness: 0.5 }),
  };
}

function texJanelas(colunas, linhas, acesas, quente = true, seed = 1) {
  const c = document.createElement('canvas');
  c.width = colunas * 16; c.height = linhas * 16;
  const g = c.getContext('2d');
  g.fillStyle = '#000'; g.fillRect(0, 0, c.width, c.height);
  let s = seed;
  const rnd = () => ((s = (s * 9301 + 49297) % 233280) / 233280);
  for (let y = 0; y < linhas; y++) for (let x = 0; x < colunas; x++) {
    if (rnd() > acesas) continue;
    g.fillStyle = quente ? (rnd() > 0.3 ? css(P.janelaQuente) : css(P.janelaQuente2)) : (rnd() > 0.4 ? css(P.janelaFria) : css(P.janelaFria2));
    g.fillRect(x * 16 + 3, y * 16 + 4, 10, 8);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

function caixa(mat, w, h, d, x, y, z, sombra = true) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
  m.position.set(x, y, z);
  m.castShadow = sombra; m.receiveShadow = true;
  return m;
}

const Y = 0.33; // topo da quadra

// telhado de duas águas (cumeeira ao longo de x) com oitões; usado por barracão e casa
function telhado(g, c, w, d, h, caida, casca, telha) {
  const perfil = new THREE.Shape([new THREE.Vector2(-d / 2 - 0.15, 0), new THREE.Vector2(0, caida), new THREE.Vector2(d / 2 + 0.15, 0), new THREE.Vector2(d / 2 + 0.15, -0.08), new THREE.Vector2(0, caida - 0.08), new THREE.Vector2(-d / 2 - 0.15, -0.08)]);
  const tel = new THREE.Mesh(new THREE.ExtrudeGeometry(perfil, { depth: w + 0.3, bevelEnabled: false }), telha);
  tel.rotation.y = Math.PI / 2; tel.position.set(c.x - w / 2 - 0.15, Y + h, c.z);
  tel.castShadow = tel.receiveShadow = true; g.add(tel);
  const oit = new THREE.Mesh(new THREE.ShapeGeometry(new THREE.Shape([new THREE.Vector2(-d / 2, 0), new THREE.Vector2(0, caida - 0.08), new THREE.Vector2(d / 2, 0)])), casca);
  for (const s of [-1, 1]) { const o = oit.clone(); o.rotation.y = Math.PI / 2 * s; o.position.set(c.x + s * w / 2, Y + h, c.z); g.add(o); }
}

// ---------- desenhos: (lote, cores, M) -> { g, topo } ----------
function predioEnchimento(x, z, w, d, h, seed) {
  const g = new THREE.Group();
  const tj = texJanelas(Math.round(w * 3), Math.max(2, Math.round(h * 2.5)), 0.14, seed % 3 !== 0, seed);
  const lado = new THREE.MeshStandardMaterial({ color: P.enchLado, metalness: 0.3, roughness: 0.55, emissive: P.branco, emissiveMap: tj, emissiveIntensity: 0.18 });
  const topo = std(P.enchTopo, { roughness: 0.7 });
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), [lado, lado, topo, topo, lado, lado]);
  m.position.set(x, Y + h / 2, z); m.castShadow = m.receiveShadow = true;
  g.add(m);
  g.add(caixa(topo, w * 0.4, 0.3, d * 0.4, x + w * 0.15, Y + h + 0.15, z - d * 0.1));
  return g;
}

function predio(c, cores, M) {
  const g = new THREE.Group();
  const andares = 16, hA = 0.62, w = 3.2, seed = hash(`${c.x},${c.z}`) % 997;
  const tj = texJanelas(10, andares, 0.35, true, seed);
  const pele = new THREE.MeshStandardMaterial({ color: cores.casca, metalness: 0.55, roughness: 0.3, emissive: P.branco, emissiveMap: tj, emissiveIntensity: 0.55 });
  const topoM = std(P.predio, { metalness: 0.3, roughness: 0.4 });
  const h = andares * hA;
  const corpo = new THREE.Mesh(new THREE.BoxGeometry(w, h, w), [pele, pele, topoM, topoM, pele, pele]);
  corpo.position.set(c.x, Y + h / 2, c.z); corpo.castShadow = corpo.receiveShadow = true;
  g.add(corpo);
  for (let i = 1; i < andares; i += 3) g.add(caixa(M.predio, w + 0.12, 0.06, w + 0.12, c.x, Y + i * hA, c.z)); // frisos
  for (const [sx, sz] of [[1, 1], [-1, 1], [1, -1], [-1, -1]]) g.add(caixa(M.predio, 0.14, h, 0.14, c.x + sx * w / 2, Y + h / 2, c.z + sz * w / 2));
  g.add(caixa(M.escuro, w * 0.6, 0.5, w * 0.45, c.x, Y + h + 0.25, c.z)); // casa de máquinas
  g.add(caixa(M.predio, w * 0.25, 0.25, w * 0.25, c.x + 0.9, Y + h + 0.12, c.z + 0.9));
  const antena = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 1.6, 6), M.poste);
  antena.position.set(c.x - 0.8, Y + h + 0.8, c.z - 0.6); g.add(antena);
  const farol = new THREE.Mesh(new THREE.SphereGeometry(0.09, 8, 6), neon(P.alerta, 4));
  farol.position.set(c.x - 0.8, Y + h + 1.62, c.z - 0.6); g.add(farol);
  g.add(caixa(neon(cores.luz, 1.2), w * 0.5, 0.5, 0.04, c.x, 0.6, c.z - w / 2 - 0.03, false)); // portaria iluminada
  return { g, topo: Y + h + 2 };
}

function barracao(c, cores, M, _letra, _az, fw = false) {
  const g = new THREE.Group();
  const w = 2.4, d = 3.8, h = fw ? 2.8 : 1.6, caida = 0.8; // firewall mais alto: não some atrás da sede
  const casca = std(cores.casca, { metalness: 0.6, roughness: 0.35 });
  const telha = std(new THREE.Color(cores.casca).multiplyScalar(0.6), { metalness: 0.7, roughness: 0.3 });
  const luz = neon(cores.luz, 2);
  g.add(caixa(casca, w, h, d, c.x, Y + h / 2, c.z));
  telhado(g, c, w, d, h, caida, casca, telha);
  for (let x = -w / 2 + 0.25; x < w / 2; x += 0.35) g.add(caixa(telha, 0.06, h, 0.06, c.x + x, Y + h / 2, c.z - d / 2 - 0.03)); // nervuras
  for (const s of [-1, 1]) { // portões e faixa do beiral nos dois lados (a câmera vê o +z)
    for (let k = 0; k < 2; k++) g.add(caixa(luz, w / 3, 0.9, 0.05, c.x - w / 4 + k * w / 2, Y + 0.45, c.z + s * (d / 2 + 0.07), false));
    g.add(caixa(luz, w * 0.96, 0.05, 0.05, c.x, Y + h - 0.1, c.z + s * (d / 2 + 0.07), false));
  }
  if (fw) { // baliza laranja alta, para o firewall aparecer acima da sede vizinha
    const mastroFw = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 2.6, 6), M.poste);
    mastroFw.position.set(c.x, Y + h + caida + 1.3, c.z); g.add(mastroFw);
    const farolFw = new THREE.Mesh(new THREE.SphereGeometry(0.18, 10, 8), neon(cores.luz, 5));
    farolFw.position.set(c.x, Y + h + caida + 2.65, c.z); g.add(farolFw);
  }
  for (const dx of [-w / 4, w / 4]) { // antenas de rede
    const a = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 1.2, 6), M.poste);
    a.position.set(c.x + dx, Y + h + caida + 0.5, c.z); g.add(a);
  }
  return { g, topo: Y + h + caida + 1.3 };
}

function escola(c, cores, M) {
  const g = new THREE.Group();
  const seed = hash(`${c.x},${c.z}`) % 997;
  const parede = std(cores.casca, { roughness: 0.75 });
  const faixa = std(cores.luz, { metalness: 0.2, roughness: 0.4 });
  const fachada = new THREE.MeshStandardMaterial({ color: cores.casca, roughness: 0.75, emissive: P.branco, emissiveMap: texJanelas(14, 2, 0.8, false, seed), emissiveIntensity: 0.35 });
  const bloco = (x, z, w, d) => {
    const h = 1.6;
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), [fachada, fachada, parede, parede, fachada, fachada]);
    m.position.set(x, Y + h / 2, z); m.castShadow = m.receiveShadow = true; g.add(m);
    g.add(caixa(faixa, w + 0.1, 0.12, d + 0.1, x, Y + h + 0.06, z));
  };
  bloco(c.x, c.z - 1.6, 5.0, 1.6);
  bloco(c.x + 1.7, c.z + 0.8, 1.6, 3.2);
  g.add(caixa(std(P.gramado, { roughness: 0.9 }), 2.6, 0.02, 1.8, c.x - 1.0, 0.35, c.z + 1.0, false)); // quadra
  const linha = neon(P.branco, 0.5);
  for (const [w, d, x, z] of [[2.4, 0.03, 0, -0.8], [2.4, 0.03, 0, 0.8], [0.03, 1.6, -1.2, 0], [0.03, 1.6, 1.2, 0], [0.03, 1.6, 0, 0]])
    g.add(caixa(linha, w, 0.02, d, c.x - 1.0 + x, 0.37, c.z + 1.0 + z, false));
  const mastro = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 2.2, 6), M.poste);
  mastro.position.set(c.x - 2.4, Y + 1.1, c.z - 0.2); g.add(mastro);
  g.add(caixa(neon(cores.luz, 1.4), 0.5, 0.3, 0.02, c.x - 2.13, Y + 2.0, c.z - 0.2, false));
  return { g, topo: Y + 1.6 + 1.6 };
}

// casa térrea (lote de 2,6 x 2,6): telhado de duas águas, janelas acesas, garagem
function casa(c, cores, M) {
  const g = new THREE.Group();
  const w = 1.5, d = 1.4, h = 0.8, caida = 0.5, cx = c.x - 0.3;
  const casca = std(cores.casca, { roughness: 0.75 });
  const telha = std(new THREE.Color(cores.casca).multiplyScalar(0.45), { metalness: 0.2, roughness: 0.6 });
  const luz = neon(cores.luz, 2.2);
  g.add(caixa(casca, w, h, d, cx, Y + h / 2, c.z));
  telhado(g, { x: cx, z: c.z }, w, d, h, caida, casca, telha);
  for (const s of [-1, 1]) { // janelas acesas na frente e nos fundos
    for (const dx of [-0.4, 0.15]) g.add(caixa(luz, 0.32, 0.28, 0.03, cx + dx, Y + 0.5, c.z + s * (d / 2 + 0.015), false));
  }
  g.add(caixa(M.escuro, 0.26, 0.5, 0.03, cx + 0.55, Y + 0.25, c.z - d / 2 - 0.015, false)); // porta
  // garagem anexa
  g.add(caixa(casca, 0.7, 0.55, 1.1, c.x + 0.8, Y + 0.275, c.z));
  g.add(caixa(telha, 0.78, 0.06, 1.18, c.x + 0.8, Y + 0.58, c.z));
  g.add(caixa(luz, 0.5, 0.4, 0.03, c.x + 0.8, Y + 0.22, c.z - 0.565, false)); // portão
  return { g, topo: Y + h + caida + 0.5 };
}

// condomínio fechado (quadra inteira): muro com faixa de luz, portaria e portão na frente, rua interna e 6 casas
function condominio(c, cores, M) {
  const g = new THREE.Group();
  const L = Q - 1, hM = 0.5, e = 0.12, vao = 1.0, seed = hash(`${c.x},${c.z}`);
  const muro = std(P.calcada, { roughness: 0.85 }), luz = neon(cores.luz, 1.8);
  const lados = [[L, e, 0, L / 2], [e, L, -L / 2, 0], [e, L, L / 2, 0]]; // fundos e laterais
  const trecho = (L - vao) / 2; // frente: dois trechos com o vão do portão no meio
  for (const s of [-1, 1]) lados.push([trecho, e, s * (vao + trecho) / 2, -L / 2]);
  for (const [w, d, x, z] of lados) {
    g.add(caixa(muro, w, hM, d, c.x + x, Y + hM / 2, c.z + z));
    g.add(caixa(luz, w, 0.04, d + 0.02, c.x + x, Y + hM + 0.02, c.z + z, false));
  }
  g.add(caixa(luz, vao, 0.4, 0.04, c.x, Y + 0.2, c.z - L / 2, false)); // portão
  g.add(caixa(M.predio, 0.7, 0.6, 0.6, c.x + vao / 2 + 0.45, Y + 0.3, c.z - L / 2 + 0.45)); // portaria
  g.add(caixa(M.escuro, 0.8, 0.06, 0.7, c.x + vao / 2 + 0.45, Y + 0.63, c.z - L / 2 + 0.45));
  g.add(caixa(M.escuro, vao - 0.1, 0.02, L - 0.4, c.x, Y + 0.01, c.z + 0.1, false)); // rua interna
  const tons = P.variacoes.condominio.casca;
  let k = 0;
  for (const z of [-1.1, 0.3, 1.7]) for (const s of [-1, 1]) {
    const casca = std(tons[(seed + k++) % tons.length], { roughness: 0.75 });
    const telha = std(new THREE.Color(casca.color).multiplyScalar(0.45), { metalness: 0.2, roughness: 0.6 });
    const p = { x: c.x + s * 1.35, z: c.z + z }, w = 1.1, d = 0.9, h = 0.55;
    g.add(caixa(casca, w, h, d, p.x, Y + h / 2, p.z));
    telhado(g, p, w, d, h, 0.35, casca, telha);
    g.add(caixa(neon(P.janelaQuente, 2), 0.26, 0.2, 0.03, p.x - s * 0.2, Y + 0.32, p.z - d / 2 - 0.015, false)); // janela acesa
  }
  return { g, topo: Y + 1.4 };
}

// letreiro neon: placa unitária (escalada pelo texto) com a mesma arte nos dois lados. A textura só nasce depois da
// fonte, com o canvas já no tamanho final (textura redimensionada depois do 1º envio não atualiza na GPU).
function letreiro(texto, cor, maxL, altura) {
  const g = new THREE.Group();
  g.visible = false;
  const m = new THREE.MeshStandardMaterial({ color: P.preto, emissive: P.branco, emissiveIntensity: 2.6, roughness: 1 });
  g.add(caixa(std(P.predioEscuro, { metalness: 0.4, roughness: 0.5 }), 1, 1, 0.05, 0, 0, 0));
  for (const s of [-1, 1]) {
    const p = new THREE.Mesh(new THREE.PlaneGeometry(0.98, 0.98), m);
    p.position.z = s * 0.027; if (s < 0) p.rotation.y = Math.PI;
    g.add(p);
  }
  const desenhar = () => {
    if (g.userData.morto) return; // a cidade foi remontada antes da fonte chegar: não cria textura órfã
    const f = '500 96px Poppins', pad = 48;
    const c = document.createElement('canvas'), x = c.getContext('2d');
    x.font = f;
    const larg = Math.ceil(x.measureText(texto).width) + 2 * pad;
    c.width = larg; c.height = 160;
    x.fillStyle = css(P.letreiroFundo); x.fillRect(0, 0, c.width, c.height);
    const neonCss = css(cor);
    x.font = f; x.textAlign = 'center'; x.textBaseline = 'middle';
    x.shadowColor = neonCss; x.shadowBlur = 24; x.fillStyle = neonCss;
    x.fillText(texto, larg / 2, 84); x.fillText(texto, larg / 2, 84);
    x.shadowBlur = 0; x.fillStyle = css(P.letreiroMiolo); x.fillText(texto, larg / 2, 84);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 8;
    m.emissiveMap = tex; m.needsUpdate = true;
    const w = Math.min(maxL, altura * larg / 160), h = w * 160 / larg;
    g.scale.set(w, h, 1);
    g.visible = true;
  };
  document.fonts.load('500 64px Poppins').then(desenhar, desenhar);
  return g;
}

// sede (nossa base): 2 andares altos de vidro no lote inteiro, marquise, luz da marca, mastro e letreiro neon grande
function sede(c, cores, M, letra, az = 0) {
  const g = new THREE.Group();
  const w = 2.6, d = 5.2, h = 3.6;
  const seed = hash(`${c.x},${c.z}`) % 997;
  const vidro = new THREE.MeshStandardMaterial({ color: P.vidro, metalness: 0.9, roughness: 0.15, emissive: P.branco, emissiveMap: texJanelas(8, 8, 0.9, false, seed), emissiveIntensity: 0.8 });
  const topo = std(P.predio, { metalness: 0.3, roughness: 0.4 });
  const corpo = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), [vidro, vidro, topo, topo, vidro, vidro]);
  corpo.position.set(c.x, Y + h / 2, c.z); corpo.castShadow = corpo.receiveShadow = true;
  g.add(corpo);
  const faixa = neon(cores.luz, 3);
  g.add(caixa(M.predio, w + 0.1, 0.1, d + 0.1, c.x, Y + h / 2, c.z)); // laje entre os andares
  g.add(caixa(M.predio, w + 0.16, 0.12, d + 0.16, c.x, Y + h + 0.06, c.z)); // platibanda
  for (const [bw, bd, x, z] of [[w + 0.2, 0.06, 0, -d / 2 - 0.09], [w + 0.2, 0.06, 0, d / 2 + 0.09], [0.06, d + 0.2, -w / 2 - 0.09, 0], [0.06, d + 0.2, w / 2 + 0.09, 0]])
    g.add(caixa(faixa, bw, 0.1, bd, c.x + x, Y + h - 0.25, c.z + z, false)); // faixa de luz da marca
  for (const [sx, sz] of [[1, 1], [-1, 1], [1, -1], [-1, -1]]) g.add(caixa(faixa, 0.06, h, 0.06, c.x + sx * (w / 2 + 0.03), Y + h / 2, c.z + sz * (d / 2 + 0.03), false));
  g.add(caixa(M.predio, 1.5, 0.07, 0.9, c.x, Y + 1.0, c.z - d / 2 - 0.45)); // marquise
  g.add(caixa(faixa, 1.5, 0.04, 0.04, c.x, Y + 0.96, c.z - d / 2 - 0.88, false));
  for (const s of [-1, 1]) g.add(caixa(M.poste, 0.05, 1.0, 0.05, c.x + s * 0.7, Y + 0.5, c.z - d / 2 - 0.85));
  const mastro = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 3.4, 6), M.poste);
  mastro.position.set(c.x + w / 2 - 0.2, Y + h + 1.7, c.z + d / 2 - 0.3); g.add(mastro);
  g.add(caixa(neon(cores.luz, 1.8), 0.7, 0.4, 0.02, c.x + w / 2 - 0.55, Y + h + 3.0, c.z + d / 2 - 0.3, false)); // bandeira
  if (letra) { // placa de pé sobre o telhado, de frente para o azimute da câmera
    const l = letreiro(letra, cores.luz, 5.0, 1.4);
    l.rotation.y = az;
    l.position.set(c.x, Y + h + 0.12 + 0.3 + 0.7, c.z);
    g.add(l);
    for (const s of [-1, 1]) g.add(caixa(M.poste, 0.06, 0.5, 0.06, c.x + s * 0.9 * Math.cos(az), Y + h + 0.12 + 0.25, c.z - s * 0.9 * Math.sin(az)));
  }
  return { g, topo: Y + h + 3.4 };
}

const DESENHOS = { predio, escola, barracao, casa, sede, condominio };
const PLATAFORMA = { predio: [Q - 0.4, Q - 0.4], escola: [Q - 0.4, Q - 0.4], barracao: [2.8, Q - 0.4], sede: [2.8, Q - 0.4], casa: [2.8, 2.8], condominio: [Q - 0.4, Q - 0.4] };

// ---------- plataforma de destaque (placa teal com borda neon e halo no chão) ----------
function texGrade(cor = P.teal, fundo = P.platFundo) {
  const c = document.createElement('canvas'); c.width = c.height = 256;
  const g = c.getContext('2d');
  g.fillStyle = css(fundo); g.fillRect(0, 0, 256, 256);
  g.strokeStyle = css(cor); g.lineWidth = 2; g.globalAlpha = 0.55;
  for (let k = 0; k <= 256; k += 32) { g.beginPath(); g.moveTo(k, 0); g.lineTo(k, 256); g.stroke(); g.beginPath(); g.moveTo(0, k); g.lineTo(256, k); g.stroke(); }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

function baseDestaque(c, w, d, grade, cor = P.teal) {
  const g = new THREE.Group();
  const borda = neon(cor, 1.6);
  const topoM = new THREE.MeshStandardMaterial({ color: P.platTopo, emissive: P.branco, emissiveMap: grade, emissiveIntensity: 0.9, roughness: 0.4, metalness: 0.3 });
  const lado = std(P.platLado, { emissive: cor, emissiveIntensity: 0.35 });
  const laje = new THREE.Mesh(new THREE.BoxGeometry(w, 0.3, d), [lado, lado, topoM, lado, lado, lado]);
  laje.position.set(c.x, Y + 0.15, c.z); laje.receiveShadow = true; g.add(laje);
  const e = 0.09;
  for (const [bw, bd, x, z] of [[w + e, e, 0, -d / 2], [w + e, e, 0, d / 2], [e, d, -w / 2, 0], [e, d, w / 2, 0]])
    g.add(caixa(borda, bw, 0.08, bd, c.x + x, Y + 0.3, c.z + z, false));
  const mat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    uniforms: { forca: { value: 0.35 }, cor: { value: new THREE.Color(cor) } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }',
    fragmentShader: 'uniform float forca; uniform vec3 cor; varying vec2 vUv; void main(){ vec2 q=abs(vUv-.5)*2.; float d=max(q.x,q.y); float a=smoothstep(1.,.72,d)*forca; gl_FragColor=vec4(cor*a,a); }',
  });
  const brilho = new THREE.Mesh(new THREE.PlaneGeometry(w + 2.2, d + 2.2), mat);
  brilho.rotation.x = -Math.PI / 2; brilho.position.set(c.x, 0.335, c.z);
  g.add(brilho);
  // halo.material.opacity = v ajusta a força do brilho (v 0,08 apagado, 0,35 atacado)
  return { g, borda, halo: { material: { set opacity(v) { mat.uniforms.forca.value = v * 4.3; } } }, alt: 0.3 };
}

// polilinha com cantos arredondados -> curva
function curvaRuas(pts, raio = 0.6) {
  const caminho = new THREE.CurvePath();
  let atual = pts[0].clone();
  for (let k = 1; k < pts.length; k++) {
    const a = pts[k], prox = pts[k + 1];
    if (!prox) { caminho.add(new THREE.LineCurve3(atual, a.clone())); break; }
    const d1 = a.clone().sub(atual), d2 = prox.clone().sub(a);
    const r = Math.min(raio, d1.length() / 2, d2.length() / 2);
    const ent = a.clone().sub(d1.normalize().multiplyScalar(r));
    const sai = a.clone().add(d2.normalize().multiplyScalar(r));
    if (ent.distanceTo(atual) > 1e-3) caminho.add(new THREE.LineCurve3(atual, ent));
    caminho.add(new THREE.QuadraticBezierCurve3(ent, a.clone(), sai));
    atual = sai;
  }
  return caminho;
}

// ---------- montagem ----------
function limpar(cena) {
  cena.cidade.traverse((o) => {
    o.userData.morto = true;
    o.geometry?.dispose();
    o.dispose?.(); // InstancedMesh
    for (const m of [].concat(o.material ?? [])) { m.emissiveMap?.dispose(); m.map?.dispose(); m.dispose(); }
    if (o.isCSS2DObject) o.element.remove();
  });
  cena.cidade.clear();
  cena.marcadores.length = 0;
  cena.clicaveis.length = 0;
  cena.etiquetas.length = 0;
}

export function montarCidade(cena, layout) {
  limpar(cena);
  const cidade = cena.cidade, M = materiais(), grade = texGrade(), gradeSede = texGrade(P.marca, P.platFundoSede), gradeFw = texGrade(P.fwLuz, P.platFundoFw);
  const { colunas, linhas } = layout;
  const xMin = colunas[0] * B - B / 2, xMax = colunas.at(-1) * B + B / 2;
  const zMin = linhas[0] * B - B / 2, zMax = linhas.at(-1) * B + B / 2;

  // laje de asfalto e quadras elevadas (calçada + miolo)
  cidade.add(caixa(M.rua, xMax - xMin + 2, 0.1, zMax - zMin + 2, (xMin + xMax) / 2, 0, (zMin + zMax) / 2, false));
  for (const i of colunas) for (const j of linhas) {
    cidade.add(caixa(M.calcada, Q, 0.3, Q, i * B, 0.15, j * B, false));
    cidade.add(caixa(M.quadra, Q - 0.8, 0.32, Q - 0.8, i * B, 0.17, j * B, false));
  }
  // faixas tracejadas no meio das ruas
  {
    const pos = [];
    for (let k = 0; k <= colunas.length; k++) for (let z = zMin; z <= zMax; z += 1.4) pos.push([xMin + k * B, z, true]);
    for (let k = 0; k <= linhas.length; k++) for (let x = xMin; x <= xMax; x += 1.4) pos.push([x, zMin + k * B, false]);
    const inst = new THREE.InstancedMesh(new THREE.BoxGeometry(0.7, 0.02, 0.08), M.faixa, pos.length);
    const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Vector3(1, 1, 1), eixo = new THREE.Vector3(0, 1, 0);
    pos.forEach(([x, z, vertical], n) => {
      q.setFromAxisAngle(eixo, vertical ? Math.PI / 2 : 0);
      m4.compose(new THREE.Vector3(x, 0.06, z), q, e);
      inst.setMatrixAt(n, m4);
    });
    inst.receiveShadow = true;
    cidade.add(inst);
  }
  // postes nas esquinas e no meio das quadras
  {
    const pontos = [], h = Q / 2 - 0.25;
    for (const i of colunas) for (const j of linhas)
      for (const [dx, dz] of [[-h, -h], [h, -h], [-h, h], [h, h], [0, -h], [0, h]]) pontos.push([i * B + dx, j * B + dz]);
    const haste = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.04, 0.05, 1.6, 6), M.poste, pontos.length);
    const braco = new THREE.InstancedMesh(new THREE.BoxGeometry(0.4, 0.04, 0.04), M.poste, pontos.length);
    const luz = new THREE.InstancedMesh(new THREE.SphereGeometry(0.11, 10, 8), M.luzPoste, pontos.length);
    const m4 = new THREE.Matrix4();
    pontos.forEach(([x, z], n) => {
      m4.makeTranslation(x, 0.3 + 0.8, z); haste.setMatrixAt(n, m4);
      m4.makeTranslation(x + 0.18, 0.3 + 1.58, z); braco.setMatrixAt(n, m4);
      m4.makeTranslation(x + 0.36, 0.3 + 1.52, z); luz.setMatrixAt(n, m4);
    });
    haste.castShadow = true;
    cidade.add(haste, braco, luz);
  }

  // quadras de enchimento: até 4 prédios por quadra, alturas por hash da posição
  for (const [i, j] of layout.enchimento) {
    [[-1.3, -1.3], [1.3, -1.3], [-1.3, 1.3], [1.3, 1.3]].forEach(([dx, dz], k) => {
      const seed = hash(`${i},${j},${k}`) % 997;
      if (seed % 3 === 0) return;
      cidade.add(predioEnchimento(i * B + dx, j * B + dz, 2.2, 2.2, 0.8 + (seed % 5) * 0.45, seed));
    });
  }

  // locais
  const az = Math.atan2(cena.camera.position.x - cena.controls.target.x, cena.camera.position.z - cena.controls.target.z); // azimute da câmera
  const mapa = new Map();
  layout.lotes.forEach((l, k) => {
    const cores = variacao(l.nome, l.desenho, l.fw);
    const obra = (DESENHOS[l.desenho] ?? predio)(l.centro, cores, M, l.letreiro, az, l.fw);
    const [bw, bd] = PLATAFORMA[l.desenho] ?? PLATAFORMA.predio;
    const ehSede = l.desenho === 'sede' && !l.fw, corBase = ehSede ? P.marca : l.fw ? P.fwLuz : P.teal;
    const base = baseDestaque(l.centro, bw, bd, ehSede ? gradeSede : l.fw ? gradeFw : grade, corBase);
    obra.g.position.y += base.alt; // o local fica em cima da plataforma
    cidade.add(base.g, obra.g);
    for (const o of [obra.g, base.g]) { o.traverse((x) => { x.userData.local = l.nome; }); cena.clicaveis.push(o); }

    const topo = obra.topo + base.alt;
    const marca = new THREE.Mesh(new THREE.OctahedronGeometry(0.35, 0), neon(corBase, 2.2));
    marca.scale.set(1, 1.6, 1);
    const y = topo + 0.9 + (l.desenho === 'sede' ? 1 : 0);
    marca.position.set(l.centro.x, y, l.centro.z);
    cena.marcadores.push({ m: marca, y });
    cidade.add(marca);

    const etiqueta = document.createElement('div');
    etiqueta.className = 'cartao etiqueta';
    etiqueta.innerHTML = '<i></i><span data-nome></span><span>·</span><b class="num" data-n>0</b>';
    etiqueta.querySelector('[data-nome]').textContent = l.nome;
    const rot = new CSS2DObject(etiqueta);
    rot.position.set(l.centro.x, topo + 1.9, l.centro.z);
    rot.center.set(0.5, 1);
    cidade.add(rot);
    cena.etiquetas.push({ el: etiqueta, pos: rot.position });

    const pts = rota(layout.praca, l.frente, k).map((p) => new THREE.Vector3(p.x, 0.42, p.z));
    pts.push(new THREE.Vector3(l.frente.x, 0.42, l.frente.z + (B - Q) / 2)); // até a borda da quadra do local
    const curva = curvaRuas(pts);
    cidade.add(new THREE.Mesh(new THREE.TubeGeometry(curva, 400, 0.08, 8, false), M.cabo));

    mapa.set(l.nome, { grupo: obra.g, base: { borda: base.borda, halo: base.halo }, frente: l.frente, curva, etiqueta });
  });
  return mapa;
}
