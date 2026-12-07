# Tela 3D "Cidade dos ataques": plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Página `/tv3d/` em Three.js. Mostra a cidade com uma construção por equipamento (MKs e firewalls), ataques ao vivo das MKs e do SonicWall correndo pelas ruas desde o globo, e um painel/escolha de desenhos só para admin.

**Architecture:**
- **Backend:** ganha o campo `desenho` (catálogo fixo) em MKs e firewalls, duas rotas `PUT` de admin e a rota pública `GET /api/tv/locais`.
- **Frontend:** a tela é uma página estática em `frontend/web/tv3d/`, que o `flutter build web` já copia e o nginx já serve. Os módulos de lógica pura (layout, rotas, fila, mapeamento) não importam Three.js e são testados com `node --test`. Os módulos de cena portam o protótipo `C:\src\tv3d-web`.

**Tech Stack:** FastAPI + Motor (pytest), Three.js r187 copiado no repo (ES modules, sem CDN), HTML/CSS com `tokens.css` do Trade UI, `node --test` (Node 26).

**Spec:** `docs/superpowers/specs/2026-12-07-tela-3d-cidade-design.md`

## Global Constraints

- **Catálogo de desenhos:** exatamente `predio`, `escola`, `casa`, `barracao`, `sede`.
- **Letreiro:** campo `letreiro` com até 24 caracteres, aparado, sem caracteres de controle (`\x00-\x1f`, `\x7f`); vazio = nome do equipamento. Só é desenhado no desenho `sede`. O padrão da MK é `predio` e o do firewall é `barracao`. Fora do catálogo → 422.
- **Rotas `/api/tv/*` públicas:** nunca devolvem id, IP, usuário nem `mk_id`. `/api/tv/locais` devolve só `{nome, desenho}` e `{nome, desenho, fw: true}`.
- **Painel de detalhe e escolha de desenhos:** só com `GET /api/auth/me` → `admin: true`. As rotas de escrita usam `auth.admin_user`.
- **Cópia local:** nada vem de CDN nem da pasta global. Three.js, `tokens.css`, ícones e manifest ficam em `frontend/web/tv3d/`. Bandeiras e fontes vêm do build (`../assets/assets/bandeiras/`, `../assets/assets/fonts/`).
- **CSP do nginx (`script-src 'self'`):** nenhum `<script>` inline (nem `importmap`) e nenhum handler inline (`onerror=`, `onclick=`). Os imports do Three são relativos.
- **Trade UI no HUD:** só `var(--…)` de `tokens.css` com `<html data-theme="dark">`, números em Space Mono com `tabular-nums`, ícones de traço 1,5 px, botão só de ícone com `aria-label`. Sem emojis. As cores da cena 3D ficam num único objeto `PALETA` em `cena.js`.
- **Pulsos e consulta:** até 40 pulsos simultâneos; acima disso, descarta o mais antigo. Feed a cada 5 s, lote espalhado em 5 s, tops a cada 60 s. Com a aba oculta, não consulta nem desenha.
- **Listas longas** (lista "Desenhos"): 10 por página, com controles de página. Com 10 ou menos, sem controles.
- **Deploy** só com o OK do dono (`bash deploy/deploy.sh`).

## Review Focus

1. **Ataque de uma MK que não está em `/api/tv/locais`** (MK criada depois que a página abriu, ou nome com caixa/espaço diferente): o pulso não pode quebrar o laço. Ele vai para o globo e some, e a lista ao vivo mostra o ataque. Teste em Task 4 (`mapearAtaque` devolve `null` → `fila` ignora).
2. **Feed com `lat`/`lon` nulos** (IP sem geolocalização): o pulso nasce no topo do globo, sem bandeira. Teste em Task 4 (`origemDoPulso`).
3. **Admin troca um desenho e a cidade se remonta enquanto há pulsos no ar:** os pulsos ativos são descartados sem erro e a posição dos outros locais não muda. Teste em Task 4 (`posicionar` estável ao trocar um desenho).
4. **Sessão de admin expira com a página aberta:** `PUT` devolve 401. O painel fecha, os controles de admin somem e a cidade segue funcionando. Verificação manual em Task 7.
5. **Bandeira ausente para o país (`pais` sem PNG)** ou CSP bloqueando um handler inline: a etiqueta mostra só a sigla. Teste manual em Task 6 (e a regra de CSP vale em todas as tasks).

---

### Task 1: Campo `desenho` em MKs e firewalls, com rotas de admin

**Files:**
- Create: `backend/nodebeat/cidade.py`
- Modify: `backend/nodebeat/api.py` (rotas junto de `@mks.put("/mks/{id}")` ~l.698 e das rotas `/firewalls/{id}` ~l.1915)
- Test: `backend/tests/test_api_cidade.py`

**Interfaces:**
- Produces:
  - `cidade.DESENHOS: tuple[str, ...] = ("predio", "escola", "casa", "barracao", "sede")`
  - `cidade.letreiro_de(equip: dict) -> str`: `equip.get("letreiro")` ou `equip["nome"]`.
  - `cidade.desenho_mk(mk: dict) -> str`: `mk.get("desenho")` válido, senão `"predio"`.
  - `cidade.desenho_fw(fw: dict) -> str`: idem, com padrão `"barracao"`.
  - `PUT /api/mks/{id}/desenho` e `PUT /api/firewalls/{id}/desenho`, corpo `DesenhoIn{desenho: Literal["predio","escola","casa","barracao","sede"], letreiro: str = Field("", max_length=24)}` (validador apara e recusa caractere de controle → 422; sem `letreiro` no corpo, mantém o atual), resposta 204. Exigem admin. Id inexistente → 404.
  - Cada troca chama `_registrar_alteracao(equip, f"Desenho da cidade 3D: {antigo} → {novo} por {user['usuario']}")` (se o letreiro mudar, acrescenta `; letreiro "{letreiro}"`)`, onde `equip` é a MK ou o firewall (ambos têm `id` e `nome`).
  - `GET /api/mks/{id}` e `GET /api/firewalls/{id}` passam a incluir `"desenho"`, já com o padrão aplicado, e `"letreiro"` (o gravado, pode ser `""`).

- [ ] **Step 1: Escrever os testes que falham**

`backend/tests/test_api_cidade.py`. Reaproveite `criar` de `tests.test_api_mks`, `comum` de `tests.test_api_usuarios`, as fixtures `anon, client, db` de `tests.test_api_painel`, e o `NOVO` de `tests.test_api_firewalls` para criar firewall.

```python
async def test_mk_nasce_predio_e_firewall_barracao(client):
    mk = await criar(client)
    assert (await client.get(f"/api/mks/{mk}")).json()["desenho"] == "predio"
    fw = (await client.post("/api/firewalls", json=NOVO)).json()["id"]
    assert (await client.get(f"/api/firewalls/{fw}")).json()["desenho"] == "barracao"

async def test_admin_troca_desenho_e_fica_no_historico(client, db):
    mk = await criar(client)
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "escola"})).status_code == 204
    assert (await client.get(f"/api/mks/{mk}")).json()["desenho"] == "escola"
    hist = (await client.get(f"/api/mks/{mk}/historico")).json()
    assert any("Desenho da cidade 3D: predio → escola" in str(h) for h in hist)

async def test_desenho_fora_do_catalogo_e_422(client):
    mk = await criar(client)
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "castelo"})).status_code == 422

async def test_comum_e_anonimo_nao_trocam_desenho(client, app, db, anon):
    mk = await criar(client)
    c = await comum(app, db)
    assert (await c.put(f"/api/mks/{mk}/desenho", json={"desenho": "casa"})).status_code == 403
    assert (await anon.put(f"/api/mks/{mk}/desenho", json={"desenho": "casa"})).status_code == 401

async def test_sede_com_letreiro(client):
    mk = await criar(client)
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede", "letreiro": "  INVIOLÁVEL  "})).status_code == 204
    j = (await client.get(f"/api/mks/{mk}")).json()
    assert (j["desenho"], j["letreiro"]) == ("sede", "INVIOLÁVEL")

async def test_letreiro_longo_ou_com_controle_e_422(client):
    mk = await criar(client)
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede", "letreiro": "x" * 25})).status_code == 422
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede", "letreiro": "a\nb"})).status_code == 422

async def test_desenho_de_id_inexistente_e_404(client):
    assert (await client.put("/api/firewalls/000000000000000000000000/desenho", json={"desenho": "casa"})).status_code == 404
```

Antes de escrever, confira o formato real de `/api/mks/{id}/historico` e ajuste a última asserção ao campo do texto. Confira também a fixture `app` usada em `test_api_usuarios.py`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd backend && python -m pytest tests/test_api_cidade.py -q`
Expected: FAIL (404 nas rotas novas / KeyError `desenho`)

- [ ] **Step 3: Implementar `cidade.py`, `DesenhoIn` e as duas rotas**

Use `store.update_mk(db, id, {"desenho": ...})` e `store.atualizar_firewall(db, id, {"desenho": ...})`, com `Depends(auth.admin_user)` no parâmetro `user`. A rota da MK usa `_achar(id)` e a do firewall usa `_fw(id)`, porque ambas já devolvem 404. Inclua `"desenho"` na lista de campos de `GET /api/mks/{id}` (~l.686) e na resposta de `GET /api/firewalls/{id}`.

- [ ] **Step 4: Rodar e ver passar, mais a suíte de MKs e firewalls**

Run: `cd backend && python -m pytest tests/test_api_cidade.py tests/test_api_mks.py tests/test_api_firewalls.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/nodebeat/cidade.py backend/nodebeat/api.py backend/tests/test_api_cidade.py
git commit -m "feat(cidade): desenho 3D por MK e firewall, troca só por admin"
```

---

### Task 2: Rota pública `GET /api/tv/locais`

**Files:**
- Modify: `backend/nodebeat/cidade.py`, `backend/nodebeat/api.py` (junto das rotas `@tv.get`, ~l.1561)
- Test: `backend/tests/test_api_cidade.py`

**Interfaces:**
- Consumes: `cidade.desenho_mk`, `cidade.desenho_fw` (Task 1).
- Produces:
  - `cidade.locais_publicos(mks: list[dict], fws: list[dict]) -> list[dict]`: `[{"nome", "desenho"}]` das MKs mais `[{"nome", "desenho", "fw": True}]` dos firewalls, em ordem de nome (`casefold`). Com desenho `sede`, acrescenta `"letreiro": letreiro_de(equip)`.
  - `GET /api/tv/locais` devolve essa lista. A rota é pública, como `/api/tv/tops`.

- [ ] **Step 1: Testes que falham**

```python
async def test_tv_locais_so_nome_e_desenho(anon, client):
    mk = await criar(client)
    await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "escola"})
    await client.post("/api/firewalls", json=NOVO)
    j = (await anon.get("/api/tv/locais")).json()
    assert {"nome": MK["nome"], "desenho": "escola"} in j
    fws = [x for x in j if x.get("fw")]
    assert fws and set(fws[0]) == {"nome", "desenho", "fw"} and fws[0]["desenho"] == "barracao"
    assert all(set(x) <= {"nome", "desenho", "fw", "letreiro"} for x in j)  # nunca id/ip

def test_locais_publicos_letreiro_so_na_sede():
    j = cidade.locais_publicos([{"nome": "VPNS", "desenho": "sede"}, {"nome": "P", "letreiro": "X"}], [])
    assert j == [{"nome": "P", "desenho": "predio"}, {"nome": "VPNS", "desenho": "sede", "letreiro": "VPNS"}]

def test_locais_publicos_ordena_e_aplica_padrao():
    j = cidade.locais_publicos([{"nome": "b", "ip_publico": "1.2.3.4"}, {"nome": "A", "desenho": "x"}], [])
    assert j == [{"nome": "A", "desenho": "predio"}, {"nome": "b", "desenho": "predio"}]
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd backend && python -m pytest tests/test_api_cidade.py -q -k locais`
Expected: FAIL (404 / AttributeError)

- [ ] **Step 3: Implementar `locais_publicos` e a rota**

A rota usa `store.list_mks(db)` e `store.listar_firewalls(db)`.

- [ ] **Step 4: Rodar e ver passar, incluindo a suíte da TV**

Run: `cd backend && python -m pytest tests/test_api_cidade.py tests/test_api_tv.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/nodebeat/cidade.py backend/nodebeat/api.py backend/tests/test_api_cidade.py
git commit -m "feat(tv): rota pública /api/tv/locais com nome e desenho"
```

---

### Task 3: Esqueleto da página `/tv3d/` com Three.js copiado e CSP limpa

**Files:**
- Create: `frontend/tool/vendor_three.mjs`
- Create: `frontend/web/tv3d/index.html`, `frontend/web/tv3d/tv3d.css`, `frontend/web/tv3d/manifest.webmanifest`, `frontend/web/tv3d/tokens.css` (cópia de `~/design-systems/trade-ui/tokens/tokens.css`)
- Create (gerados pelo script): `frontend/web/tv3d/vendor/three/` com `three.module.js`, `three.core.js`, `LICENSE` e só os addons usados: `controls/OrbitControls.js`, `environments/RoomEnvironment.js`, `postprocessing/{EffectComposer,RenderPass,ShaderPass,MaskPass,Pass,UnrealBloomPass,SMAAPass,OutputPass}.js`, `shaders/{CopyShader,LuminosityHighPassShader,OutputShader,SMAAShader}.js`, `renderers/CSS2DRenderer.js`
- Test: `frontend/tool/tv3d_test/vendor.test.mjs`

**Interfaces:**
- Produces:
  - `node frontend/tool/vendor_three.mjs <pasta node_modules/three>`: copia os arquivos acima e reescreve `from 'three'` (aspas simples e duplas) para o caminho relativo até `vendor/three/three.module.js`. Também reescreve, nos addons, os imports entre addons que já são relativos e precisam continuar válidos. Ao final, confere que nenhum arquivo copiado ficou com import "nu" de `'three'` e falha se ficou.
  - `index.html` tem a estrutura do HUD do protótipo: `header` (marca, KPIs `#kTot #kPais #kLoc`, `#relogio`), `#cena`, `#rotulos`, `footer #lista`, `aside#detalhe hidden` e um botão `#btnDesenhos hidden`. Carrega `<script type="module" src="main.js">`, que ainda não existe e vem na Task 5. Não há `<script>` inline nem `importmap`.
  - Os estilos ficam em `tv3d.css` (não inline), portados do protótipo. As fontes usam `@font-face` com `url(../assets/assets/fonts/…)`.
  - O manifest tem `name: "NodeBeat · Cidade"`, `start_url: "/tv3d/"`, `scope: "/tv3d/"`, `display: "fullscreen"`, `background_color`, e ícones apontando para `../assets/assets/brand/nodebeat-icon-dark.png`.

- [ ] **Step 1: Teste que falha**

`vendor.test.mjs` (usa `node:test`, `node:fs`):
- `test('nenhum import nu de three nos arquivos copiados')`: varre `frontend/web/tv3d/vendor/three/**/*.js` e afirma que nenhum casa `/from\s+['"]three['"]/`.
- `test('index.html sem script inline nem importmap')`: lê `index.html`; afirma que todo `<script` tem `src=` e que não existe `importmap` nem atributo `on[a-z]+=`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `node --test frontend/tool/tv3d_test/`
Expected: FAIL (arquivos inexistentes)

- [ ] **Step 3: Escrever o script e o esqueleto, e rodar o script**

```bash
cd C:/src/tv3d-web && node "C:/Users/Inviolavel TI/repos/NodeBeat/frontend/tool/vendor_three.mjs" node_modules/three
```

Se `C:\src\tv3d-web` não existir: `npm i three@0.187.0` numa pasta temporária e aponte o script para lá.

- [ ] **Step 4: Rodar e ver passar**

Run: `node --test frontend/tool/tv3d_test/`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add frontend/tool/vendor_three.mjs frontend/tool/tv3d_test/vendor.test.mjs frontend/web/tv3d
git commit -m "feat(tv3d): esqueleto da página da cidade com Three.js no repo"
```

---

### Task 4: Lógica pura (layout, ruas, fila, mapeamento) com testes

**Files:**
- Create: `frontend/web/tv3d/layout.js`, `frontend/web/tv3d/ruas.js`, `frontend/web/tv3d/fila.js`, `frontend/web/tv3d/mapear.js`
- Test: `frontend/tool/tv3d_test/layout.test.mjs`, `ruas.test.mjs`, `fila.test.mjs`, `mapear.test.mjs`

Nenhum desses módulos importa Three.js. Pontos são `{x, z}` em metros.

**Interfaces:**
- Produces:
  - `layout.js`:
    - `export const B = 8, Q = 6;`
    - `export function posicionar(locais: {nome, desenho, fw?}[]) -> { colunas: number[], linhas: number[], praca: [i, j], lotes: {nome, desenho, fw, quadra: [i, j], lote: 0..3, centro: {x, z}, frente: {x, z}}[], enchimento: [i, j][] }`
  - `ruas.js`:
    - `export function saidaDaPraca(praca: [i, j]) -> {x, z}`
    - `export function rota(praca: [i, j], frente: {x, z}, faixa: number) -> {x, z}[]` (polilinha em L, sempre no eixo das ruas)
  - `fila.js`:
    - `export class FilaPulsos { constructor(teto = 40); entrar(pulso) -> pulso | null /* descartado */; sair(pulso); get ativos() }`
    - `export function espalhar(n: number, janelaMs = 5000) -> number[] /* atrasos */`
  - `mapear.js`:
    - `export function indexar(locais) -> Map<string, string>` (chave = `nome.trim().toLowerCase()`)
    - `export function mapearAtaque(ataque, indice, fonte: 'mks' | 'sonicwall') -> string | null` (nome do local ou `null`)
    - `export function origemDoPulso(ataque) -> { lat, lon, bandeira: string | null }`

- [ ] **Step 1: Testes que falham**

- `layout.test.mjs`:
  - `posicionar é determinístico`: chamar duas vezes com a mesma lista (em ordens diferentes) dá os mesmos `quadra/lote` por nome.
  - `sede e barracões ficam colados à praça`: com 1 sede, 1 barracão e 5 prédios, a sede cai em `[praca[0] - 1, praca[1]]`, e o barracão na mesma quadra que ela, em outro lote. Com 3 barracões, o 2º e o 3º vão para `[praca[0] + 1, praca[1]]`.
  - `casas dividem quadra, até 4`: 6 casas ocupam 2 quadras (4 + 2). Prédio e escola ocupam 1 quadra cada, sozinhos.
  - `ocupação de cerca de 40%`: com 29 locais (20 prédios, 5 escolas, 2 casas, 2 barracões), `quadrasComLocal / totalDeQuadras` fica entre 0,30 e 0,50.
  - `trocar um desenho não move os outros`: mudar só a casa → escola de "Z" mantém `quadra` de todos os outros locais que não são casa nem barracão.
  - `praça no centro do fundo`: `praca[1] === linhas[0]`, e `praca[0]` é a coluna do meio.
- `ruas.test.mjs`:
  - `rota anda só sobre ruas`: todo segmento consecutivo é horizontal ou vertical. Todo ponto intermediário tem `x` ou `z` em `k*B + B/2` (com tolerância de `faixa*0.16`).
  - `rota começa na saída da praça e termina na frente do lote`: o primeiro ponto é a `saidaDaPraca`; o último é `frente` (tolerância 1e-6).
  - `faixas paralelas não coincidem`: as rotas de faixas 0 e 1 para o mesmo destino não têm ponto intermediário igual.
- `fila.test.mjs`:
  - `teto 40: o 41º descarta o mais antigo` (entrar devolve o descartado e `ativos.length === 40`).
  - `espalhar(4)` → `[0, 1250, 2500, 3750]`; `espalhar(0)` → `[]`.
- `mapear.test.mjs`:
  - `mks: casa pelo nome sem diferenciar caixa/espaço`: ataque `{mk_nome: ' inviolavel - vpns '}` com local `INVIOLAVEL - VPNS` → `'INVIOLAVEL - VPNS'`.
  - `sonicwall: vai para o primeiro firewall`: fonte `'sonicwall'` → o nome do 1º local com `fw: true`; sem firewall → `null`.
  - `local desconhecido → null`.
  - `origemDoPulso sem lat/lon`: `{lat: 90, lon: 0, bandeira: null}`. Com `pais: 'BR'` e coordenadas → `bandeira: 'br'`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `node --test frontend/tool/tv3d_test/`
Expected: FAIL (módulos inexistentes)

- [ ] **Step 3: Implementar os quatro módulos**

Algoritmo do `posicionar`, que os testes não fixam sozinhos:
- **Tamanho da grade:** `quadrasNecessarias = barracõesEmQuadras + casasEmQuadras + prédios + escolas`. Total de quadras ≈ `ceil(quadrasNecessarias / 0.4)`. Colunas ímpares, com proporção de 3 colunas para 2 linhas.
- **Praça:** `[0, linhas[0]]`, com colunas centradas em 0.
- **Sede e barracões:** a sede (ordenada por nome) ocupa o lote 0 de `[-1, j0]`. Os barracões, por nome, preenchem os lotes livres, 2 por quadra, em `[-1, j0]`, `[1, j0]`, `[-2, j0]`… A sede conta como 1 dos 2 da quadra.
- **Demais locais:** ordem alfabética, numa sequência fixa de quadras livres que pula uma a cada duas (padrão xadrez), para a cidade "respirar". Casas são agrupadas 4 por quadra, na ordem alfabética das casas.
- **Pontos de cada lote:** `frente` = meio da rua à frente da quadra (`z = centro.z - B/2`), no `x` do lote. `centro` = centro da quadra, ou do lote, para casas.

O `rota` porta a função `rota()` do protótipo (`C:\src\tv3d-web\cidade.js`), trocando `THREE.Vector3` por `{x, z}`.

- [ ] **Step 4: Rodar e ver passar**

Run: `node --test frontend/tool/tv3d_test/`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add frontend/web/tv3d/layout.js frontend/web/tv3d/ruas.js frontend/web/tv3d/fila.js frontend/web/tv3d/mapear.js frontend/tool/tv3d_test
git commit -m "feat(tv3d): layout determinístico, rotas pelas ruas, fila e mapeamento de ataques"
```

---

### Task 5: Cena 3D e maquetes a partir de `/api/tv/locais`

**Files:**
- Create: `frontend/web/tv3d/cena.js`, `frontend/web/tv3d/maquetes.js`, `frontend/web/tv3d/main.js`

**Interfaces:**
- Consumes: `posicionar`, `rota`, `saidaDaPraca`, `B`, `Q` (Task 4).
- Produces:
  - `cena.js`:
    - `export const PALETA` (todas as cores da cena, valores do protótipo);
    - `export function criarCena(elCena, elRotulos) -> { scene, camera, renderer, cidade: THREE.Group, globo: THREE.Group, R: number, desenhar(agora), clicaveis: THREE.Object3D[] }`. Inclui renderer, câmera ortográfica, controles, luzes, pós-processamento, chão, grade e globo pontilhado; o `terra.json` vem de `../assets/assets/ataques/terra.json`.
  - `maquetes.js`:
    - `export function montarCidade(cena, layout) -> Map<nome, { grupo, base: {borda, halo}, frente: {x, z}, curva: THREE.CurvePath, etiqueta: HTMLElement, cartao: HTMLElement }>`. Limpa a cidade anterior (com `dispose` das geometrias e materiais) e monta: ruas, calçadas, faixas e postes instanciados; quadras de enchimento; plataforma teal; marcador; maquete do desenho; cabo pela rota; etiqueta curta (nome + contador) sempre visível; cartão completo `hidden`.
    - `export function variacao(nome: string, desenho: string) -> {casca: number, luz: number}`: cor determinística por hash do nome, numa paleta curta por desenho. Firewall (`fw`) usa sempre o acento vermelho/laranja.
    - Desenhos: `predio` (torre do protótipo), `escola` (L com quadra e mastro), `barracao` (protótipo), `casa` (novo: casa térrea com telhado de duas águas, janelas acesas, garagem, no lote de 2,6 × 2,6 m), `sede` (novo: prédio de 2 andares, mais largo, com fachada de vidro, marquise de entrada, faixa de luz na cor `PALETA.marca` e mastro, mais um **letreiro neon** no alto da fachada com o texto de `letreiro`, desenhado em `CanvasTexture` com Poppins e cor emissiva, que acompanha o comprimento do texto).
    - `montarCidade` recebe `letreiro` de `/api/tv/locais` e o usa só no desenho `sede`.
  - `main.js`: `fetch('/api/tv/locais')` → `posicionar` → `montarCidade` → laço `requestAnimationFrame` (parado com `document.hidden`). Exporta `export function remontar()` para a Task 7.

- [ ] **Step 1: Portar cena e maquetes do protótipo, com o desenho `casa` novo**

Cada desenho é uma função `(lote, cores) -> {grupo, topo}`.

- [ ] **Step 2: Verificar no navegador com o backend local**

Run: `cd frontend && flutter build web --release --no-web-resources-cdn` e sirva `build/web` com `/api` apontando para o backend de dev, do jeito que o repo já faz em dev. Abra `http://localhost:<porta>/tv3d/`.
Expected:
- a cidade aparece com um local por MK/firewall cadastrado;
- os barracões ficam ao lado da praça;
- no console, sem erro de CSP nem de import.

- [ ] **Step 3: Rodar os testes JS (não podem quebrar)**

Run: `node --test frontend/tool/tv3d_test/`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add frontend/web/tv3d/cena.js frontend/web/tv3d/maquetes.js frontend/web/tv3d/main.js
git commit -m "feat(tv3d): cena 3D com maquetes por desenho montada de /api/tv/locais"
```

---

### Task 6: Feed real, pulsos com bandeira, cartões e HUD

**Files:**
- Create: `frontend/web/tv3d/feed.js`
- Modify: `frontend/web/tv3d/main.js`

**Interfaces:**
- Consumes: `FilaPulsos`, `espalhar`, `indexar`, `mapearAtaque`, `origemDoPulso` (Task 4); o mapa de locais de `montarCidade` (Task 5).
- Produces:
  - `feed.js`: `export function iniciarFeed({ aoAtaque(ataque, fonte), aoTops(mks, sw) }) -> { parar() }`. Consulta `/api/tv/ataques?desde=` e `/api/tv/sonicwall/ataques?desde=` a cada 5 s, com o cursor de cada fonte guardado (a 1ª chamada sem `desde` só fixa o cursor), e `/api/tv/tops` + `/api/tv/sonicwall/tops` a cada 60 s. Pausa com `document.hidden`. Erro de rede → tenta no próximo ciclo, sem acumular chamadas (uma por vez por fonte).
  - Em `main.js`:
    - **Disparo:** cada ataque vira pulso (atraso de `espalhar`). O trecho globo→praça é criado por pulso, e a cabeça leva a etiqueta `.bandeira` (`<img>` de `../assets/assets/bandeiras/{cc}.png`, com `addEventListener('error', remove)`, + sigla).
    - **Chegada:** a base pisca, a etiqueta soma 1 e o cartão completo aparece por 4 s.
    - **HUD:** KPIs do topo vêm dos tops (MKs + SonicWall somados; países = união) e a lista ao vivo mostra as 6 últimas.
    - Ataque `sucesso: true` vira pulso e marca da lista em `var(--negative)`.

- [ ] **Step 1: Implementar `feed.js` e a ligação em `main.js`**

- [ ] **Step 2: Verificar com o backend de dev**

Insira eventos de falha de login como em `tests/test_api_tv.py::falha` numa MK cadastrada (ou use o SonicWall de dev).
Expected:
- o pulso sai do país no globo, percorre as ruas e chega à maquete certa;
- a bandeira aparece; para um país sem PNG, só a sigla;
- os KPIs batem com `/api/tv/tops`;
- com a aba oculta 1 min e depois visível, não há rajada acumulada além do teto de 40.

- [ ] **Step 3: Rodar os testes JS**

Run: `node --test frontend/tool/tv3d_test/`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add frontend/web/tv3d/feed.js frontend/web/tv3d/main.js
git commit -m "feat(tv3d): ataques reais das MKs e do SonicWall com bandeira no pulso"
```

---

### Task 7: Admin: painel de detalhe e escolha de desenhos

**Files:**
- Create: `frontend/web/tv3d/admin.js`
- Modify: `frontend/web/tv3d/main.js`, `frontend/web/tv3d/tv3d.css`

**Interfaces:**
- Consumes: `remontar()` e `clicaveis` (Task 5); `PUT /api/mks/{id}/desenho`, `PUT /api/firewalls/{id}/desenho` (Task 1); rotas existentes `GET /api/auth/me`, `GET /api/status` (lista `mks[]` com `id, nome, status, versao, provedor`), `GET /api/mks/{id}` (ficha + `estado.tuneis` + `desenho`), `GET /api/firewalls` e `/api/firewalls/{id}`, `GET /api/mks/eventos/painel?periodo=24h&mk={id}`.
- Produces:
  - `admin.js`: `export async function iniciarAdmin({ clicaveis, aoTrocarDesenho }) -> { ativo: boolean }`.
  - Sem `admin: true` em `/api/auth/me` (401 ou comum): devolve `{ativo: false}` e não instala nada.
  - Com admin:
    - liga nome → id (MKs por `/api/status`, firewalls por `/api/firewalls`);
    - o seletor de desenho mostra também o campo **Letreiro** (até 24 caracteres) quando o desenho escolhido é `sede`; salvar envia `{desenho, letreiro}`;
    - mostra `#btnDesenhos`;
    - clique numa maquete ou no cartão abre `aside#detalhe` com o que o spec pede (equipamento, IP público, rede, VPN pelos túneis, provedor, situação, ataques de hoje, países, serviços, acessos aceitos) e o seletor de desenho no topo;
    - `#btnDesenhos` abre a lista de todos os equipamentos, 10 por página, com nome, situação e seletor (miniaturas SVG simples dos 4 desenhos, traço 1,5 px);
    - troca chama o `PUT` e, com 204, `aoTrocarDesenho()` → `remontar()`;
    - 401/403 em qualquer chamada esconde os controles de admin e fecha o painel;
    - Esc e o X (com `aria-label="Fechar"`) fecham.

- [ ] **Step 1: Implementar `admin.js` e ligar em `main.js`**

Tirar `cursor: pointer` e clique quando `ativo` é falso.

- [ ] **Step 2: Verificar no navegador**

Expected:
- **sem login**, nenhum botão "Desenhos", e o clique na maquete não faz nada;
- **logado como admin:**
  - o painel abre com os dados reais da MK;
  - trocar o desenho de uma MK de `predio` para `casa` remonta a cidade, os outros locais não mudam de quadra e aparece uma linha no histórico da MK;
  - a lista "Desenhos" pagina com mais de 10 equipamentos;
- **logado como usuário comum**, igual a sem login;
- **apagar o cookie com a página aberta** e trocar um desenho: os controles somem, sem quebrar a cidade.

- [ ] **Step 3: Rodar todos os testes**

Run: `node --test frontend/tool/tv3d_test/ && cd backend && python -m pytest -q`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add frontend/web/tv3d/admin.js frontend/web/tv3d/main.js frontend/web/tv3d/tv3d.css
git commit -m "feat(tv3d): painel de detalhe e escolha de desenhos só para admin"
```

---

### Task 8: Publicação (só com OK do dono) e conferência na TV

**Files:** nenhum de código. Atualizar a memória `tela-3d-thermion.md`, ou renomear para algo sobre a tela 3D, com a situação.

- [ ] **Step 1: Pedir OK ao dono para o deploy**

- [ ] **Step 2: `bash deploy/deploy.sh`** (exige a VPN com o PC fora da sede)

- [ ] **Step 3: Conferir em produção**

Expected:
- `https://<host>/tv3d/` abre sem erro de CSP no console;
- `/api/tv/locais` não traz id nem IP.
- Pela própria tela, logado como admin:
  - marcar **INVIOLAVEL - VPNS** como `sede` e definir o letreiro com o dono; ela vai para a quadra colada à praça, com o firewall (barracão) ao lado;
  - o dono marca as escolas e as casas.

- [ ] **Step 4: Instalar como app no PC da TV**

Chrome ou Edge → "Instalar NodeBeat · Cidade". Deixar 1 h rodando e conferir memória estável e animação fluida.
