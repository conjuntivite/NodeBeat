# Lote 3 — card único de portas na MK (desenho)

Aprovado pelo dono em 04/12/2026 (caminho A). Regra de tela: nada de informação amontoada; lista longa tem paginador (CLAUDE.md do repo).

## Intenção
Hoje só dá para ver as portas abertas da MK e liberar ou remover as regras criadas pelo NodeBeat. As regras que já existiam na MK não podem ser tocadas. O pedido:
- bloquear essas regras, com desfazer em 1 clique;
- limitar uma porta a um IP externo (caso: empresa de monitoramento acessando só o DVR);
- juntar tudo num card só.

## Decisões
- **Bloquear (caminho A).**
  - A regra dst-nat recebe `disabled=yes` e o comentário ganha o prefixo `[bloqueado NodeBeat] `. A regra continua na MK.
  - Desfazer: `disabled=no` e o comentário volta ao original.
  - O estado mora na própria MK. Quem abrir o Winbox vê o motivo, e nada depende do banco do NodeBeat.
  - Regras do NodeBeat (comentário `nodebeat:`) são bloqueadas só com `disabled=yes`, sem prefixo, porque o comentário é a chave delas.
- **Limitar a um IP.**
  - Só vale para regra da MK aberta para todos (sem src-address nem src-address-list).
  - A regra recebe `src-address=<IP público>` e o prefixo `[limitado NodeBeat] `.
  - Desfazer: limpa o src-address e tira o prefixo.
- **Liberação nova:** campo opcional "Permitir só deste IP externo" (IPv4 público), gravado como `src-address`.
- **Leitura e segurança das ações.**
  - O card lê ao vivo ao abrir e no "Recarregar", com o usuário de leitura.
  - Cada ação manda os ids e a impressão da regra (protocolo|porta|destino|porta interna). A API relê a MK e recusa com 409 se algo mudou.
- **Serviços** (Winbox, SSH…): aparecem numa seção recolhida, só para ver, com link para a Segurança, que já corrige com desfazer automático.
- **Registro e permissão.** Toda ação passa por confirmação e entra no histórico de alterações da MK, com quem fez. Exige o usuário de alterações (`tem_rw`), igual às ações de hoje.
- **Fim dos cards antigos.** "Portas" e "Portas liberadas" saem do detalhe da MK. O "Conferir porta" vai para o card novo.

## Tela
- **Linha 1:** porta externa → nome (descrição ou comentário), com o selo de origem (da MK / NodeBeat) e o selo de estado (BLOQUEADA, desativada).
- **Linha 2**, em texto secundário: `destino:porta · TCP+UDP · aberta para todos | só de X`.
- **Ações.**
  - Menu ⋮ no fim da linha: Bloquear, Limitar a um IP, Remover (só NodeBeat).
  - Botão visível só "Desfazer" (bloqueio ou limitação feitos pelo NodeBeat).
- **Filtros:** pílulas Todas | Abertas | Bloqueadas | NodeBeat, cada uma com contagem.
- **Paginação:** `Paginado` com 10 por página.

## Fora do escopo
Bloquear serviços da MK (isso é da Segurança), regras de filter, NAT que não seja dst-nat.
