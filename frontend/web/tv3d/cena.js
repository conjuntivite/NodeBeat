// Cena 3D da cidade dos ataques (porte de C:/src/tv3d-web/cidade.js): renderer, câmera, luzes, pós, chão e globo na praça.
import * as THREE from './vendor/three/three.module.js';
import { OrbitControls } from './vendor/three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from './vendor/three/addons/environments/RoomEnvironment.js';
import { EffectComposer } from './vendor/three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from './vendor/three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from './vendor/three/addons/postprocessing/UnrealBloomPass.js';
import { SMAAPass } from './vendor/three/addons/postprocessing/SMAAPass.js';
import { OutputPass } from './vendor/three/addons/postprocessing/OutputPass.js';
import { CSS2DRenderer } from './vendor/three/addons/renderers/CSS2DRenderer.js';
import { B, Q } from './layout.js';

export const PALETA = {
  fundo: 0x1a1e24, chao: 0x23272e, calcada: 0x3b4049, rua: 0x1c1f25, faixa: 0x6a707a, faixaBrilho: 0x2a2d33,
  quadra: 0x2e333b, predio: 0xc9ced6, predioEscuro: 0x3a3f48, vidro: 0x2a3340,
  teal: 0x34e0d0, tealFraco: 0x1b6f69, poste: 0x6a6f78, luzPoste: 0xffd9a0,
  fw: 0xc4482a, fwLuz: 0xff7a4d, escola: 0xe8e2d4, escolaFaixa: 0x2b6cb0,
  marca: 0xc2f86c, // faixa de luz e letreiro da sede (limão da marca)
  branco: 0xffffff, preto: 0x000000, ceu: 0xb8c6d6, grade: 0x2c313a, praca: 0x1e2228,
  globo: 0x07121c, globoLuz: 0x0a2a3a, enchLado: 0x4b515b, enchTopo: 0x565c66, alerta: 0xff3b3b, gramado: 0x2e7d4f,
  platTopo: 0x0a1f1e, platLado: 0x123b38, platFundo: 0x04201e, platFundoSede: 0x0f1a04, platFundoFw: 0x240d04,
  janelaQuente: 0xffd39a, janelaQuente2: 0xfff1d6, janelaFria: 0x9fe6ff, janelaFria2: 0xe6fbff,
  pulso: 0xff3d6e, pulsoMarca: 0xff4d6d, // pulso de ataque e marca do país no globo
  letreiroFundo: 0x070b0a, letreiroMiolo: 0xf4ffe0,
  incendio: 0xb01810, fogo: 0xff5a14, fogoMiolo: 0xffd27a, fumaca: 0x1e2126, fumacaClara: 0x5c626c, // MK fora do ar / em alerta (efeitos.js)
  // cor por desenho (variacao em maquetes.js): casca e luz de acento
  variacoes: {
    predio: { casca: [0xaab1bb, 0xa3b4c4, 0xb4aeb8, 0xaab8b0], luz: [0x34e0d0, 0x9fe6ff, 0x7cf0b0] },
    escola: { casca: [0xe8e2d4, 0xe6dcc0, 0xd8e4ea], luz: [0x2b6cb0, 0x2b8a6c, 0xb0562b] },
    barracao: { casca: [0x9aa3b2, 0x8f9cab, 0xa8a090, 0x8aa098], luz: [0x9fe6ff, 0xb4ffd0, 0xffe2a0] },
    casa: { casca: [0xe8dcc8, 0xd8e2d0, 0xd9d4e6, 0xe6d0c8], luz: [0xffd39a, 0xffe2b0] },
    sede: { casca: [0xdfe6ee], luz: [0xc2f86c] },
    condominio: { casca: [0xe8dcc8, 0xd8e2d0, 0xd9d4e6, 0xe6d0c8], luz: [0x34e0d0, 0x9fe6ff, 0xffd39a] },
  },
};

export const R = 5.3; // raio do globo (peça central da cena)
const ZOOM = 19.5;

export const llParaVec = (lat, lon, r) => {
  const fi = (90 - lat) * Math.PI / 180, te = (lon + 180) * Math.PI / 180;
  return new THREE.Vector3(-r * Math.sin(fi) * Math.cos(te), r * Math.cos(fi), r * Math.sin(fi) * Math.sin(te));
};

export function criarCena(elCena, elRotulos) {
  const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: false, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.setSize(innerWidth, innerHeight);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.0;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  elCena.appendChild(renderer.domElement);

  const rotulos = new CSS2DRenderer({ element: elRotulos });
  rotulos.setSize(innerWidth, innerHeight);

  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(PALETA.fundo, 90, 160);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.7;

  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 400);
  const ajustarCamera = () => {
    const a = innerWidth / innerHeight;
    camera.left = -ZOOM * a; camera.right = ZOOM * a; camera.top = ZOOM; camera.bottom = -ZOOM;
    camera.updateProjectionMatrix();
  };
  camera.position.set(-55, 60, 70);
  ajustarCamera();
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 2.5, 8);
  controls.enableDamping = true;
  controls.maxPolarAngle = Math.PI * 0.42;
  controls.minZoom = 0.3; controls.maxZoom = 2.5;
  controls.update();

  scene.add(new THREE.HemisphereLight(PALETA.ceu, PALETA.fundo, 0.8));
  const sol = new THREE.DirectionalLight(PALETA.branco, 2.4);
  sol.position.set(-40, 70, 30);
  sol.castShadow = true;
  sol.shadow.mapSize.set(4096, 4096);
  Object.assign(sol.shadow.camera, { left: -70, right: 70, top: 60, bottom: -60, near: 1, far: 200 });
  sol.shadow.bias = -0.0004;
  sol.shadow.radius = 4;
  scene.add(sol, sol.target);
  // luz e reflexos acompanham o giro da câmera: de qualquer ângulo a cidade fica iluminada como no ângulo inicial
  const OFS_SOL = sol.position.clone(), giro = new THREE.Vector3(0, 1, 0);
  const azimute = () => Math.atan2(camera.position.x - controls.target.x, camera.position.z - controls.target.z);
  const AZ0 = azimute();
  const seguirCamera = () => {
    const d = azimute() - AZ0;
    sol.target.position.copy(controls.target);
    sol.position.copy(OFS_SOL).applyAxisAngle(giro, d).add(controls.target);
    scene.environmentRotation.y = d;
  };

  const composer = new EffectComposer(renderer);
  composer.addPass(new RenderPass(scene, camera));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(innerWidth, innerHeight), 0.6, 0.45, 0.92));
  composer.addPass(new SMAAPass());
  composer.addPass(new OutputPass());

  const mat = (c, o = {}) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.6, metalness: 0.1, ...o });
  const neon = (c, i) => new THREE.MeshStandardMaterial({ color: PALETA.preto, emissive: c, emissiveIntensity: i, roughness: 1 });

  // chão e grade sutil fora da cidade
  const chao = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), mat(PALETA.chao, { roughness: 0.9 }));
  chao.rotation.x = -Math.PI / 2; chao.position.y = -0.02; chao.receiveShadow = true;
  scene.add(chao);
  const grade = new THREE.GridHelper(400, 100, PALETA.grade, PALETA.grade);
  grade.position.y = -0.01;
  scene.add(grade);

  const cidade = new THREE.Group(); // esvaziado e refeito por montarCidade
  scene.add(cidade);

  // praça em [0, 0]: laje escura, anéis neon e o globo rente ao chão
  const praca = new THREE.Mesh(new THREE.BoxGeometry(Q, 0.34, Q), mat(PALETA.praca, { roughness: 0.5, metalness: 0.4 }));
  praca.position.set(0, 0.17, 0); praca.receiveShadow = true;
  scene.add(praca);
  for (const [r, e, o] of [[3.5, 0.06, 2.2], [4.1, 0.03, 1.4]]) {
    const anel = new THREE.Mesh(new THREE.TorusGeometry(r, e, 8, 96), neon(PALETA.teal, o));
    anel.rotation.x = Math.PI / 2; anel.position.set(0, 0.36, 0); scene.add(anel);
  }
  const globo = new THREE.Group();
  globo.position.set(0, 0.36 + R, 0);
  scene.add(globo);
  globo.add(new THREE.Mesh(new THREE.SphereGeometry(R, 64, 48), new THREE.MeshStandardMaterial({ color: PALETA.globo, metalness: 0.6, roughness: 0.25, emissive: PALETA.globoLuz, emissiveIntensity: 0.6 })));
  globo.add(new THREE.Mesh(new THREE.SphereGeometry(R * 1.08, 64, 48), new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, side: THREE.BackSide, blending: THREE.AdditiveBlending,
    uniforms: { cor: { value: new THREE.Color(PALETA.teal) } },
    vertexShader: 'varying vec3 n; varying vec3 v; void main(){ n=normalize(normalMatrix*normal); vec4 p=modelViewMatrix*vec4(position,1.); v=normalize(-p.xyz); gl_Position=projectionMatrix*p; }',
    fragmentShader: 'uniform vec3 cor; varying vec3 n; varying vec3 v; void main(){ float f=pow(1.-abs(dot(n,v)),3.); gl_FragColor=vec4(cor*f*1.6,f); }',
  })));
  // continentes pontilhados: amostra pontos dentro dos polígonos do terra.json
  fetch('../assets/assets/ataques/terra.json').then((r) => r.json()).then((polys) => {
    const c = document.createElement('canvas'); c.width = 720; c.height = 360;
    const g = c.getContext('2d', { willReadFrequently: true }); g.fillStyle = '#fff';
    for (const p of polys) { g.beginPath(); p.forEach(([lo, la], k) => g[k ? 'lineTo' : 'moveTo']((lo + 180) * 2, (90 - la) * 2)); g.fill(); }
    const px = g.getImageData(0, 0, 720, 360).data;
    const pts = [];
    for (let la = -84; la <= 84; la += 2.2) {
      const passo = 2.2 / Math.max(Math.cos(la * Math.PI / 180), 0.2);
      for (let lo = -180; lo < 180; lo += passo) {
        const x = Math.min(719, Math.round((lo + 180) * 2)), y = Math.min(359, Math.round((90 - la) * 2));
        if (px[(y * 720 + x) * 4] > 128) pts.push(llParaVec(la, lo, R * 1.005));
      }
    }
    globo.add(new THREE.Points(new THREE.BufferGeometry().setFromPoints(pts), new THREE.PointsMaterial({ color: PALETA.teal, size: 0.09, sizeAttenuation: true, transparent: true, opacity: 0.95 })));
  }).catch((e) => console.error('terra.json', e));
  // paralelos e meridianos finos
  const fino = new THREE.LineBasicMaterial({ color: PALETA.tealFraco, transparent: true, opacity: 0.5 });
  for (let la = -60; la <= 60; la += 30) {
    const pts = []; for (let lo = -180; lo <= 180; lo += 4) pts.push(llParaVec(la, lo, R * 1.002));
    globo.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), fino));
  }
  for (let lo = -180; lo < 180; lo += 30) {
    const pts = []; for (let la = -90; la <= 90; la += 4) pts.push(llParaVec(la, lo, R * 1.002));
    globo.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), fino));
  }

  let ultimo = null;
  addEventListener('resize', () => {
    ajustarCamera();
    renderer.setSize(innerWidth, innerHeight);
    composer.setSize(innerWidth, innerHeight);
    rotulos.setSize(innerWidth, innerHeight);
    if (ultimo) cena.enquadrar(ultimo);
  });

  const cena = {
    scene, camera, renderer, controls, cidade, globo, R, clicaveis: [], marcadores: [], etiquetas: [],
    // enquadra a caixa da cidade + globo em ~90% da janela (descontando cabeçalho e rodapé) e refaz no resize
    enquadrar(layout) {
      ultimo = layout;
      const x = layout.colunas, z = layout.linhas, a = innerWidth / innerHeight;
      const x0 = x[0] * B - B / 2, x1 = x.at(-1) * B + B / 2, z0 = z[0] * B - B / 2, z1 = z.at(-1) * B + B / 2;
      const cx = (x0 + x1) / 2, cz = (z0 + z1) / 2;
      camera.position.x += cx - controls.target.x; camera.position.z += cz - controls.target.z;
      controls.target.set(cx, 2.5, cz);
      camera.updateMatrixWorld(true);
      const pts = [];
      for (const px of [x0, x1]) for (const py of [0, 8]) for (const pz of [z0, z1]) pts.push(new THREE.Vector3(px, py, pz));
      let mnx = Infinity, mxx = -Infinity, mny = Infinity, mxy = -Infinity;
      const ext = (v, r = 0) => { v.applyMatrix4(camera.matrixWorldInverse); mnx = Math.min(mnx, v.x - r); mxx = Math.max(mxx, v.x + r); mny = Math.min(mny, v.y - r); mxy = Math.max(mxy, v.y + r); };
      pts.forEach((v) => ext(v));
      ext(new THREE.Vector3(0, 0.36 + R, 0), R * 1.08);
      const dir = (c) => new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, c);
      const util = (innerHeight - 110) / innerHeight; // cabeçalho em cima, lista embaixo
      const zoom = Math.min(2, ZOOM * a * 0.9 / ((mxx - mnx) / 2), ZOOM * util * 0.95 / ((mxy - mny) / 2));
      const un = 2 * ZOOM / zoom / innerHeight; // unidades por pixel
      const mover = new THREE.Vector3().addScaledVector(dir(0), (mnx + mxx) / 2).addScaledVector(dir(1), (mny + mxy) / 2 + 40 * un);
      camera.position.add(mover); controls.target.add(mover);
      camera.zoom = zoom;
      camera.updateProjectionMatrix();
      controls.update();
    },
    desenhar(agora) {
      globo.rotation.y += 0.0015;
      for (const k of cena.marcadores) { k.m.rotation.y += 0.02; k.m.position.y = k.y + Math.sin(agora / 600) * 0.15; }
      controls.update();
      seguirCamera();
      composer.render();
      rotulos.render(scene, camera);
      if (agora - tEtiq > 500) { tEtiq = agora; esconderSobrepostas(); }
    },
  };

  // etiquetas que se sobrepõem na tela: fica só a mais próxima da câmera
  let tEtiq = 0;
  const dirCam = new THREE.Vector3(), rel = new THREE.Vector3();
  function esconderSobrepostas() {
    camera.getWorldDirection(dirCam);
    const l = cena.etiquetas.map((e) => ({ e, p: rel.copy(e.pos).sub(camera.position).dot(dirCam), r: e.el.getBoundingClientRect() })).sort((a, b) => a.p - b.p);
    const vistas = [];
    for (const { e, r } of l) {
      const bate = vistas.some((o) => r.left < o.right && r.right > o.left && r.top < o.bottom && r.bottom > o.top);
      e.el.style.opacity = bate ? '0' : '';
      e.el.style.pointerEvents = bate ? 'none' : '';
      if (!bate) vistas.push(r);
    }
  }
  return cena;
}
