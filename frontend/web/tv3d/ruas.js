import { B } from './layout.js';

// Meio da rua logo à frente da praça.
export const saidaDaPraca = ([i, j]) => ({ x: i * B, z: j * B + B / 2 });

// Polilinha em L pelas ruas; cada faixa (módulo 6) corre deslocada de -0,4 a +0,4 m, dentro da meia rua, para os cabos não se sobreporem.
export function rota(praca, frente, faixa) {
  const o = ((((faixa % 6) + 6) % 6) - 2.5) * 0.16;
  const s = saidaDaPraca(praca);
  const bx = Math.round(frente.x / B) * B; // centro da quadra do local
  const xV = bx > 0 ? bx - B / 2 : bx + B / 2; // rua lateral do lado da praça
  const bruta = [s, { x: s.x, z: s.z + o }, { x: xV + o, z: s.z + o }, { x: xV + o, z: frente.z + o }, { x: frente.x, z: frente.z + o }];
  const p = bruta.filter((v, k) => k === 0 || Math.hypot(v.x - bruta[k - 1].x, v.z - bruta[k - 1].z) > 0.01);
  p.push({ x: frente.x, z: frente.z });
  return p;
}
