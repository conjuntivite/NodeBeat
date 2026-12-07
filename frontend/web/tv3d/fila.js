// Fila de pulsos na tela: passou do teto, o mais antigo sai.
export class FilaPulsos {
  #lista = [];
  constructor(teto = 40) { this.teto = teto; }
  entrar(pulso) {
    this.#lista.push(pulso);
    return this.#lista.length > this.teto ? this.#lista.shift() : null;
  }
  sair(pulso) {
    const k = this.#lista.indexOf(pulso);
    if (k >= 0) this.#lista.splice(k, 1);
  }
  get ativos() { return [...this.#lista]; }
  // Esvazia a fila (ex.: cidade reconstruída) e devolve os pulsos removidos.
  limpar() { return this.#lista.splice(0); }
}

// Atrasos (ms) que distribuem n pulsos por igual na janela.
export const espalhar = (n, janelaMs = 5000) => Array.from({ length: n }, (_, k) => (k * janelaMs) / n);
