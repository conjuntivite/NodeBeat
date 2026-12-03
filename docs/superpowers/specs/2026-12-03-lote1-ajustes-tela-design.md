# Lote 1 — ajustes de tela (desenho curto)

Aprovado pelo dono em 03/12/2026. Faz parte da lista de 14 melhorias dividida em lotes; este é o primeiro.

## Intenção

Corrigir quatro incômodos visuais sem mudar o backend:

1. **MK com portas em linha.** O painel de portas da MK desenha as portas empilhadas, ímpar em cima e par embaixo, como num switch. As RouterBoards têm as portas numa fileira só.
2. **Switch com portas na largura toda.** O painel de portas do switch não ocupa a largura do card nem se adapta à tela.
3. **Botão no rodapé na Segurança.** Nos cards de MK da aba Segurança, o botão "Ver detalhes" fica no meio do card. Deve ficar fixo no rodapé, alinhado entre os cards da mesma linha.
4. **Mapas numa aba só.** Os mapas de ataque às MKs e à sede (firewall) ficam em duas entradas do menu e devem virar uma aba só, com um seletor e botões para as páginas de TV.

## Desenho

**`PainelPortas`** (`frontend/lib/widgets/painel_portas.dart`), usado pela MK e pelo switch:

- **Parâmetro novo `emLinha` (padrão `false`).**
  - Com `emLinha: true`, as portas não-SFP ficam numa fileira só, em ordem numérica.
  - As SFP ficam num grupo à direita.
  - A MK passa `emLinha: true`; o switch mantém as duas fileiras.
- **Tamanho pela largura.**
  - Um LayoutBuilder calcula o tamanho da porta a partir da largura disponível e do total de colunas, já descontados os espaços entre grupos.
  - O tamanho fica preso entre 24 e 64 px de largura. A altura é 0,8 da largura.
  - Quando tudo cabe numa linha, os grupos se distribuem pela largura (spaceBetween), o que deixa as SFP encostadas à direita.
  - Quando não cabe (no mínimo de 24 px), os grupos quebram linha (Wrap).
  - No modo em linha, a própria fileira também quebra, para não estourar em tela estreita.

**Segurança** (`seguranca.dart`, `_cartaoCorpo`):

- Os botões ("Ver detalhes" e "Limpar invasão") vão para o fim do card, com um `Spacer` antes. A Grade já iguala a altura da linha com IntrinsicHeight, então o rodapé fica alinhado.

**Ataques** (`screens/ataques.dart`):

- **Seletor.** `AtaquesScreen` ganha `sede` (padrão `false`) e um seletor `AbasPilula` no topo: **MKs | Sede (firewall)**.
- **Mapa.** O mapa troca entre as fontes: o feed das MKs, com bloqueio para admin, e `/tv/sonicwall`, sem bloqueio. Cada fonte tem sua `Key`, para o mapa recomeçar ao trocar.
- **Subtítulo** segue a escolha:
  - MKs: "Tentativas de acesso às MKs, ao vivo";
  - Sede: "Tentativas barradas pelo firewall da sede, ao vivo".
- **Ações.** Dois botões abrem as páginas de TV em nova aba: "TV das MKs" (`/tv`) e "TV da sede" (`/tv/sonicwall`).
  - **Decisão minha:** a "/firewall" do pedido foi entendida como a página de TV da sede.
- **Menu e rotas.**
  - O item "Mapa da sede" sai do menu e `ataques_sede.dart` é apagado.
  - A rota `/ataques/sede` passa a abrir `AtaquesScreen(sede: true)`, para links salvos continuarem valendo.
  - O menu marca "Ataques" nas duas opções.

## Fora do escopo

Backend, dados novos, mudança no mapa da TV.

## Testes

Testes de widget para:

- ordem e fileira das portas em linha, com as SFP à direita;
- tamanho conforme a largura: largo ocupa a largura toda, estreito quebra linha;
- botões no rodapé alinhados entre cards de alturas diferentes;
- seletor troca o feed, a rota antiga abre na sede, o menu não tem mais "Mapa da sede";
- bloqueio só no mapa das MKs.

Conferência visual: temas claro e escuro, e largura de 360 px.
