# Classificação dos IPs atacantes com ação sugerida — design

Data: 08/12/2026. Status: aguardando aprovação. Origem: imagem `classificação de eventos.png` (raiz do repo).

## Por que

Hoje o NodeBeat lista quem atacou, mas não diz o que fazer. A equipe quer, para cada IP, o comportamento reconhecido e
a ação que a pessoa deve tomar. **O NodeBeat não bloqueia nada**: só informa (decisão do usuário). A própria imagem
pede para não automatizar bloqueio só pela quantidade de tentativas.

## Objetivos

- Cada IP nas listas de atacantes ganha **comportamento** (etiqueta) e **ação sugerida** (texto).
- Onde aparece (decisão do usuário: opção A, na lista, não no quadro de atendimentos):
  - Lista de atacantes das MKs (`/seguranca/atacantes`).
  - Card novo **"IPs barrados"** na tela do firewall (hoje esses IPs só existem na exportação).
  - Exportação CSV/PDF dos IPs barrados ganha a coluna "Ação sugerida".

## Não objetivos

- Bloquear, seja no SonicWall ou na MK; integração de escrita com a API do SonicOS.
- Virar card no quadro de atendimentos.
- Guardar histórico da classificação de cada IP.

## Regras (uma por IP; vale a primeira que bater, na ordem)

| # | Comportamento | Sinal | Ação sugerida |
|---|---|---|---|
| 1 | Cliente validado | IP é o `ip_publico` de uma MK cadastrada (decisão do usuário) | Monitoramento de disponibilidade |
| 2 | Botnet | SonicWall marcou o IP como botnet (tipo `botnet` em `ataques_sonicwall`, mesmo período) | Bloqueio pelo SonicWall |
| 3 | Possível port scan | 10 ou mais portas diferentes (no firewall) | Alerta de possível port scan |
| 4 | Possível flood | 10 ou mais tentativas dentro de 10 minutos | Investigar possível flood |
| 5 | Estrangeiro recorrente | País ≠ BR e visto em 2 ou mais dias diferentes (horário de Brasília) no período | Alerta de segurança |
| 6 | Mesma porta | País = BR e sempre a mesma porta (firewall) ou o mesmo serviço (MK: SSH, Winbox, API...), com 2 ou mais tentativas | Verificar possível equipamento de cliente |
| — | Sem classificação | nenhum acima | sem etiqueta |

- Cliente validado vem primeiro: um cliente nunca recebe sugestão de bloqueio.
- Limites (10 tentativas/10 min, 10 portas, 2 dias, 2 tentativas) são escolha do construtor sugerida ao usuário e
  ficam como constantes num lugar só.
- Na lista das MKs, "porta" é o serviço (via) do log, que é o que o RouterOS registra.

## Abordagens consideradas

1. **Regras num lugar só, no servidor (escolhida).** Função pura `classificar(sinais) -> (comportamento, acao) | None`
   usada pela lista das MKs, pelo card do firewall e pela exportação. Tela e exportação nunca divergem.
2. Regras na tela (Flutter): a exportação é gerada no servidor, as regras ficariam duplicadas. Descartada.
3. Worker grava a classificação no banco: ninguém pediu histórico; mais uma coleção e mais um passo. Descartada.

## Design

- **Backend:** módulo novo `nodebeat/classificacao.py`, puro, com as constantes e `classificar`. Entrada: `ip`, `pais`
  (cc), `ips_clientes` (set de `ip_publico` das MKs), `botnet` (bool), `rajada` (bool), `portas` (set de portas ou
  serviços), `tentativas`, `dias` (set de datas). Saída: `{"comportamento": str, "acao": str}` ou `None`.
- **Lista das MKs** (`atacantes_frota.agrupar`): passa a acumular, por IP, os dias vistos, as vias e a rajada
  (10 falhas em 10 min, qualquer MK); recebe `ips_clientes` e `ips_botnet` (IPs do SonicWall tipo botnet no mesmo
  período) e devolve `classificacao` em cada linha.
- **Firewall:** rota nova `GET /api/firewalls/{id}/barrados?horas=24|168` com os IPs de `bloqueados_sonicwall` +
  `portas_bloqueadas` + classificação. A exportação usa a mesma montagem e ganha a coluna. Rajada no firewall: algum
  intervalo de 10 min com soma de tentativas ≥ 10 nos lotes de `ataques_sonicwall`.
- **Tela:** na lista de atacantes, cada IP mostra um selo com o comportamento e, embaixo, a ação sugerida em texto
  secundário. Card "IPs barrados" no firewall: IP, país, tentativas, portas, selo e ação; com `Paginado` e filtro
  24 h / 7 dias. Cores: `negative` para botnet/flood/port scan/estrangeiro, `info` para mesma porta, `positive` para
  cliente validado. Trade UI, dois temas.

## Testes

- `classificar`: cada regra, a ordem (cliente validado vence botnet; botnet vence port scan; port scan vence flood, porque quem varre 10 portas quase sempre o faz em menos de 10 min) e o "sem classificação".
- Lista das MKs: IP de MK cadastrada sai como cliente; IP botnet do SonicWall sai como botnet; rajada de 10 em 10 min.
- Rota do firewall e exportação com a coluna; exige login.
- Telas: selo e ação aparecem; dois temas sem overflow.

## Fica para o construtor

Nomes internos, texto exato dos selos, layout fino do card.
