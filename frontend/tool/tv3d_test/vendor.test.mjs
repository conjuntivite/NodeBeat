import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const tv3d = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'web', 'tv3d');

function arquivosJs(pasta) {
  return readdirSync(pasta).flatMap((n) => {
    const p = join(pasta, n);
    return statSync(p).isDirectory() ? arquivosJs(p) : p.endsWith('.js') ? [p] : [];
  });
}

test('nenhum import nu de three nos arquivos copiados', () => {
  const arquivos = arquivosJs(join(tv3d, 'vendor', 'three'));
  assert.ok(arquivos.length > 0, 'vendor/three vazio');
  for (const a of arquivos) {
    assert.doesNotMatch(readFileSync(a, 'utf8'), /^\s*(import|export)[^;]*?from\s+['"]three['"]/m, a);
  }
});

test('index.html sem script inline nem importmap', () => {
  const html = readFileSync(join(tv3d, 'index.html'), 'utf8');
  for (const m of html.matchAll(/<script\b[^>]*>/g)) assert.match(m[0], /\bsrc=/, m[0]);
  assert.doesNotMatch(html, /importmap/);
  assert.doesNotMatch(html, /\son[a-z]+\s*=/i);
});
