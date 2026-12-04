# NodeBeat — padrões do projeto

## Telas (frontend/)

- Interface segue o Trade UI (ver CLAUDE.md global): só tokens, temas claro e escuro, números tabulares e nenhum emoji.
- **Lista com muitos registros sempre tem paginador.** Use `Paginado` de `frontend/lib/widgets/paginador.dart`: com poucas linhas ele mostra tudo, sem os controles. Nunca deixe uma lista crescer sem limite dentro de um card.
- **Cards sem informação amontoada.**
  - Cada linha de uma lista mostra o essencial; o resto vai para um detalhe, ou para uma segunda linha em texto secundário.
  - As ações ficam agrupadas no fim da linha ou num menu, não espalhadas pelo meio.
  - Os cards não têm altura fixa e crescem com o conteúdo. Para o espaço não ser mal usado, quebre em seções ou páginas.
