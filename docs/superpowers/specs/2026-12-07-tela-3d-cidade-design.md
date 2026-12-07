# Tela 3D "Cidade dos ataques": desenho

Data: 07/12/2026 · Branch: `feat/layout-cockpit` · Referência visual: `tela3d.jpg` (raiz do repo)

## Intenção

Ter uma tela nova de ataques, em 3D, no estilo da `tela3d.jpg`. Ela **não substitui** o mapa atual (`/tv`, `/tv/sonicwall`). A ideia é mostrar, de forma visual e imediata, **qual cliente está sendo atacado e de onde**:

- Uma cidade em maquete isométrica. Cada equipamento monitorado (MKs e firewall) vira uma construção, com o desenho que o admin escolher: prédio, escola, casa ou barracão.
- Um globo apoiado no chão, numa praça. A cada tentativa, um pulso neon sai do país de origem no globo e percorre **as ruas** até a construção atacada, levando a bandeira do país.
- A tela roda no PC da TV do NOC, instalada como app pelo navegador, e também em qualquer navegador.

## Objetivos

1. Uma página web `/tv3d` com a cidade, os ataques ao vivo e os totais do dia, **das MKs e do firewall juntos**.
2. As construções ligadas a equipamentos ficam em destaque: plataforma teal iluminada, marcador flutuante e cartão com o contador. Os prédios de enchimento são só cenário.
3. Ataques reais: o feed das MKs (`/api/tv/ataques`) e o do SonicWall (`/api/tv/sonicwall/ataques`). O pulso nasce na latitude/longitude do país e leva a bandeira.
4. Clique numa construção ou no cartão dela abre o **resumo do cliente**: equipamento, IP público, rede local, VPN, provedor, situação, ataques de hoje, países de origem e serviços visados. **Só para admin logado.**
5. Pode ser instalada como app (PWA) no Chrome/Edge do PC da TV, em janela própria e tela cheia.

## Fora do escopo

- Substituir ou mudar o mapa atual da TV.
- O app nativo Windows com Thermion. Foi testado e descartado (ver Abordagens).
- Editar equipamentos pela tela 3D. O painel é só leitura.
- Tema claro. A tela da TV já usa paleta própria escura, e a 3D segue a referência escura (ver Restrições).

## Anti-objetivos (falhou mesmo que funcione)

- Expor IP, VPN, provedor, `mk_id` ou usuário na página aberta sem login.
- Tela que trava ou esquenta o PC da TV com rajadas de ataques.
- Cartões amontoados que escondem a cidade (regra do repo: "cards sem informação amontoada").

## Restrições

- **Segurança:** as rotas `/api/tv/*` são públicas e entregam só campos fechados (`nodebeat/tv.py`). Os dados sensíveis vêm das rotas autenticadas já existentes (`/api/mks...`, cookie de sessão, `auth.admin_user`), e só quando há sessão de admin.
- **Deploy:**
  - A web é compilada localmente (`deploy/deploy.sh`) e servida pelo nginx do container `frontend`.
  - Tudo da página fica copiado dentro do repo: Three.js, fontes, tokens e bandeiras. Nada vem de CDN nem da pasta global, como manda o Trade UI.
- **Trade UI:**
  - O HUD (topo, lista, cartões e painel) usa os tokens de `tokens.css` com `data-theme="dark"`, Poppins/Space Mono, números tabulares e ícones de traço 1,5 px com `aria-label` no botão de fechar.
  - Sem emojis: as bandeiras são os PNGs de `assets/bandeiras`.
  - As cores da cena 3D são "canvas" (como os gráficos) e ficam num objeto de paleta único no JS.
  - Fica só o tema escuro, como a TV atual, que já é exceção ao tema global.
- **Hardware:** PC da TV com AMD Radeon integrada. Precisa rodar liso a 30–60 fps.

## Abordagens consideradas

| Abordagem | Prós | Contras | Decisão |
|---|---|---|---|
| A. Isométrico desenhado no canvas do Flutter | Sem dependência, mesmo código da TV | Sem 3D real: câmera fixa, sem luz nem sombra | Descartada: visual abaixo do pedido |
| B. Thermion (Filament) em app Windows + web | 3D PBR, Dart | Teste real (`C:\src\tv3d`): build quebra com espaço no caminho, formato de profundidade incompatível com AMD, travamento com chamadas simultâneas, sem MSAA no Windows; web só experimental; dois builds | Descartada após o teste |
| **C. Three.js numa página web** | Padrão do 3D no navegador, maduro; uma página serve navegador e app instalado; bloom, sombras e instancing prontos | Um trecho em JS fora do Flutter | **Escolhida pelo dono em 07/12** |

O protótipo aprovado está em `C:\src\tv3d-web` (fora do repo), com dados simulados.

## Decisões já tomadas com o dono

- Globo **rente ao chão**, numa praça no fundo da cidade.
- Cidade com ruas, calçadas, faixas tracejadas e postes acesos. Os cabos **seguem as ruas**, fazendo curva nas esquinas, até a frente de cada local, cada um numa faixa paralela.
- O pulso sai do país de origem no globo e carrega a **bandeira + sigla do país**.
- Destaque forte nas construções ligadas a equipamentos. O enchimento fica grafite e apagado.
- Escolas com desenho próprio (prédio em L com quadra e mastro).
- Barracões lado a lado na mesma plataforma, como a sede do protótipo, cada um com seu cartão.
- O painel de detalhe só abre para admin logado.
- **O dono escolhe o desenho de cada equipamento**: cada MK e o firewall. A tela concentra todos os ataques, das MKs e do SonicWall.
- **O posicionamento é automático.**
- A MK das VPNs da sede é a cadastrada como **"INVIOLAVEL - VPNS"**. Ela usa o desenho **`sede`**: prédio de 2 andares com destaque próprio e **letreiro neon personalizado** (texto definido pelo admin, até 24 caracteres; vazio = nome do equipamento). O código não depende do nome dela: o lugar vem do desenho.

## Desenho

### Página e arquivos

- `frontend/web/tv3d/` vira a pasta da página. O `flutter build web` copia `web/` para `build/web/`, então ela é servida em `/tv3d/` pelo nginx atual, sem mexer no `nginx.conf`. Conferir na implementação se o `try_files` resolve `/tv3d/` para `tv3d/index.html`; se não resolver, criar uma `location` própria.
- Arquivos:
  - `index.html`, `cidade.js`;
  - `vendor/three/`, só os módulos usados, com `LICENSE`;
  - `tokens.css`, copiado do Trade UI;
  - `manifest.webmanifest` + ícones NodeBeat (claro/escuro) para instalar como app.
- Fontes e bandeiras: reaproveitar `assets/fonts` e `assets/bandeiras`, que o build web já publica em `assets/assets/...`, apontando os caminhos para lá em vez de duplicar.
- `cidade.js` fica dividido em módulos pequenos para dar para testar:
  - `cena.js`: renderização e pós-processamento;
  - `maquetes.js`: prédio, escola, barracão, enchimento e plataforma;
  - `ruas.js`: grade, rotas e curvas;
  - `feed.js`: consulta e fila de pulsos;
  - `painel.js`: detalhe do admin.

### Dados

1. **Desenho de cada equipamento:**
   - Catálogo fixo: `predio`, `escola`, `casa`, `barracao`, `sede`.
   - Campo `letreiro` (texto, até 24 caracteres, sem caracteres de controle, espaços aparados) em MKs e firewalls. Só é desenhado quando o desenho é `sede`.
   - Campo `desenho` na MK. O padrão é `predio`, e um valor fora do catálogo é recusado.
   - Os firewalls (cadastro `/api/firewalls`, hoje o SonicWall da sede) têm o mesmo campo, com padrão `barracao`. Cada firewall cadastrado vira uma construção.
   - Rotas de admin (`auth.admin_user`): `PUT /api/mks/{id}/desenho` e `PUT /api/firewalls/{id}/desenho`, com corpo `{desenho, letreiro?}`. Cada troca entra no histórico de alterações, como as outras mudanças.
   - A cor de cada construção sai automática do id, numa paleta curta por desenho, para vizinhos iguais não ficarem idênticos. O firewall leva sempre o acento vermelho/laranja.
2. **Rota pública nova `GET /api/tv/locais`:** devolve `[{nome, desenho}]` das MKs mais os firewalls (`{nome, desenho, fw: true}`). Quando o desenho é `sede`, inclui também `letreiro` (o texto escolhido ou o nome). Sem id e sem IP. Com ela a página monta a cidade sem login.
3. **Ataques:**
   - A página consulta `/api/tv/ataques?desde=cursor` e `/api/tv/sonicwall/ataques?desde=cursor` a cada 5 s, como `MapaAtaques`.
   - O ataque chega à construção pelo `mk_nome`. O SonicWall chega como "Sede" e vai para o barracão do firewall.
   - `lat`/`lon`/`pais` vêm do feed. Sem coordenada, o pulso nasce no topo do globo, sem bandeira.
4. **Totais do dia:** `/api/tv/tops` e `/api/tv/sonicwall/tops`, a cada 60 s. A lista ao vivo e o contador de cada cartão somam o que chega pelo feed a partir do total do dia (`por_mk`).
5. **Detalhe (admin):**
   - Ao abrir, a página chama `/api/auth/me`, que já existe. Se for admin, carrega `/api/mks` para ligar nome → id e habilita o clique. Sem sessão de admin, o cursor não muda e o clique não abre nada.
   - Conteúdo:
     - `GET /api/mks/{id}`: modelo, versão, IP público, rede, situação e provedor (`provedor_manual` ou o do ASN);
     - túneis do lote 5b: estado da VPN;
     - `GET /api/mks/eventos/painel?periodo=24h&mk={id}`: tentativas, países, vias e acessos aceitos de hoje.
   - O firewall usa as rotas do SonicWall que já existem.
   - Para o admin, o painel também atualiza ao vivo com o feed.

### Onde o admin escolhe os desenhos

Fica na própria tela 3D, só com sessão de admin:
- **Botão "Desenhos" no topo:** abre uma lista de todos os equipamentos (MKs + firewall), com `Paginado`-equivalente de 10 por página. Cada linha mostra o nome, a situação e o seletor de desenho com miniatura (prédio, escola, casa, barracão). Ao trocar, grava na hora e a cidade se remonta sem recarregar.
- **Painel de detalhe (clique):** ganha o mesmo seletor no topo.

Sem sessão de admin, nada disso aparece.

### Layout da cidade para N locais

- A grade cresce com o número de locais, em quarteirões de 8 m (6 de quadra + 2 de rua).
- A praça do globo fica no centro do fundo.
- **Sede e barracões** ficam nas quadras coladas à praça: o prédio `sede` primeiro e os barracões (o firewall) ao lado dele na mesma plataforma, dois por quadra.
- Os demais desenhos são distribuídos em ordem alfabética, intercalados com quadras de enchimento, até cerca de 40% de ocupação, para a cidade "respirar".
- Casas: até 4 por quadra (lotes pequenos). Prédios e escolas: um por quadra.
- A posição é **determinística pelo nome**, para cada cliente ficar sempre no mesmo lugar entre recargas.
- Cartões: com 29+ locais, todos os cartões completos amontoariam a tela. Fica assim:
  - **Sempre visível:** uma etiqueta curta (nome + contador).
  - **Último ataque:** quando um ataque chega, o local só pisca a base e soma na etiqueta. Os detalhes (local, tentativas, país com bandeira, serviço) aparecem num painel fixo no canto inferior direito da tela, que mostra o último ataque e some após 4 s sem novos. Decisão do dono em 07/12: o cartão sobre o prédio atrapalhava a visão.

### Pulsos e desempenho

- No máximo 40 pulsos simultâneos. Acima disso, o mais antigo é descartado, como a `FilaAtaques` (teto 60) atual.
- Lote do feed espalhado em 5 s, como hoje.
- Cada pulso cria a geometria do trecho globo→praça uma vez e é descartado no fim, sem vazar memória.
- Postes, faixas e janelas do enchimento são instanciados.
- Aba oculta (`visibilitychange`) para de consultar e de desenhar, como `abaVisivel`.

## Testes

- **Lógica pura em JS, com teste usando `node --test`, sem dependência nova:**
  - rota pelas ruas (sempre sobre a rua, termina na frente da quadra certa);
  - distribuição determinística dos locais;
  - fila de pulsos (teto, descarte);
  - mapeamento ataque → local (nome, "Sede", desconhecido).
- **Backend (pytest):**
  - `desenho` da MK e do firewall: padrão, valor fora do catálogo recusado, rota negada sem admin, registro no histórico;
  - `/api/tv/locais` sem campos sensíveis, no mesmo padrão dos testes de `tv.py`;
  - o painel de detalhe não abre sem admin (as rotas já exigem sessão).
- **Manual:**
  - abrir `/tv3d` sem login (sem painel) e logado como admin (com painel);
  - instalar como app no PC da TV;
  - deixar rodando 1 h e observar memória e fps.

## Fica a cargo de quem implementa

- Ajustes finos de cor, brilho e câmera, partindo do protótipo `C:\src\tv3d-web`.
- Divisão exata dos módulos JS.
- Ícone e nome do app instalado ("NodeBeat · Cidade").
