// Copia o Three.js (só o que a tela /tv3d/ usa) para web/tv3d/vendor/three/,
// reescrevendo `from 'three'` para caminho relativo (a CSP não permite importmap).
// Uso: node tool/vendor_three.mjs <pasta node_modules/three>
import { mkdirSync, copyFileSync, readFileSync, writeFileSync, existsSync } from 'node:fs';
import { join, dirname, relative, posix } from 'node:path';
import { fileURLToPath } from 'node:url';

const origem = process.argv[2];
if (!origem || !existsSync(origem)) {
  console.error('uso: node vendor_three.mjs <pasta node_modules/three>');
  process.exit(2);
}
const destino = join(dirname(fileURLToPath(import.meta.url)), '..', 'web', 'tv3d', 'vendor', 'three');

const addons = [
  'controls/OrbitControls.js',
  'environments/RoomEnvironment.js',
  ...['EffectComposer', 'RenderPass', 'ShaderPass', 'MaskPass', 'Pass', 'UnrealBloomPass', 'SMAAPass', 'OutputPass'].map((n) => `postprocessing/${n}.js`),
  ...['CopyShader', 'LuminosityHighPassShader', 'OutputShader', 'SMAAShader'].map((n) => `shaders/${n}.js`),
  'renderers/CSS2DRenderer.js',
];
const arquivos = [
  ['build/three.module.js', 'three.module.js'],
  ['build/three.core.js', 'three.core.js'],
  ['LICENSE', 'LICENSE'],
  ...addons.map((a) => [`examples/jsm/${a}`, `addons/${a}`]),
];

// só import/export de verdade (início de linha), não exemplos em JSDoc
const importNu = /^((?:import|export)\b[^;]*?\bfrom\s*)(['"])three\2/gm;
const falhas = [];

for (const [de, para] of arquivos) {
  const saida = join(destino, para);
  mkdirSync(dirname(saida), { recursive: true });
  if (!para.endsWith('.js')) { copyFileSync(join(origem, de), saida); continue; }
  const rel = posix.relative(posix.dirname(para), 'three.module.js');
  const caminho = rel.startsWith('.') ? rel : `./${rel}`;
  const texto = readFileSync(join(origem, de), 'utf8').replace(importNu, `$1'${caminho}'`);
  writeFileSync(saida, texto);
  if (new RegExp(importNu.source, 'm').test(texto)) falhas.push(para);
}
if (falhas.length) {
  console.error('import nu de three em:', falhas.join(', '));
  process.exit(1);
}
console.log(`${arquivos.length} arquivos em ${relative(process.cwd(), destino)}`);
