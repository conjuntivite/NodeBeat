import { criarCena } from './cena.js';
import { montarCidade } from './maquetes.js';
import { posicionar } from './layout.js';

const cena = criarCena(document.getElementById('cena'), document.getElementById('rotulos'));
let locais = new Map(); // nome -> { grupo, base, frente, curva, etiqueta, cartao }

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
  locais = montarCidade(cena, layout);
  cena.enquadrar(layout);
  return { layout, locais };
}

let rodando = false;
function quadro(agora) {
  if (document.hidden) { rodando = false; return; }
  cena.desenhar(agora);
  requestAnimationFrame(quadro);
}
function retomar() { if (!rodando && !document.hidden) { rodando = true; requestAnimationFrame(quadro); } }
document.addEventListener('visibilitychange', retomar);

remontar().catch((e) => console.error('tv3d', e));
retomar();
