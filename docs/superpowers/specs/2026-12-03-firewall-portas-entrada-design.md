# Portas de entrada do firewall: design

Data: 03/12/2026 · Firewall: SonicWall TZ370 da sede (SonicOS 7.3.4)

## Por quê

O dono quer uma análise geral do que entra pela internet na sede. Para cada porta aberta, a tela responde:

- quais portas recebem mais acesso de entrada;
- quais portas recebem mais tentativas;
- para qual IP interno a porta está redirecionada;
- quais IPs externos conseguiram conectar e quais não conseguiram.

Também quer saber se uma abertura vale só para um IP externo específico. Isso depende da API do SonicWall, cujo login está sendo recusado hoje. Por isso fica preparado para uma segunda etapa.

## O que o SonicWall manda (amostra real de 60 s, 03/12/2026)

- **Volume:**
  - de cerca de 38.700 linhas por minuto, só umas 660 são de entrada (`srcZone=WAN`);
  - essas 660 viram 109 combinações distintas de (protocolo/porta, IP público, IP interno, IP externo, resultado).
- **Mensagens que importam:**
  - `m=537` "Connection Closed": vem com totais de pacotes e bytes, nos dois sentidos;
  - `m=1198` (GEO-IP) e `m=1200` (BOTNET): bloqueio, com `fw_action="drop"`;
  - `m=98` "Connection Opened" não traz nada que o 537 não traga.
- **Campos:**
  - `proto=tcp/9009`;
  - `natDst=<IP público>:<porta>`: o endereço acessado. Não vem quando o destino é o próprio SonicWall;
  - `dst=<IP>:<porta>:<interface>`: o IP interno depois do redirecionamento. Quando o destino é o próprio SonicWall, é o IP da WAN;
  - `src=<IP externo>:<porta>:<interface>`;
  - `rule="RECEPÇÃO DE ALARMES"`: nos bloqueios vem com sufixo, como `"RECPÇÃO DE ALARMES_256"`;
  - `spkt`/`rpkt` e `sent`/`rcvd`.
- **Bloqueio vem em dobro:** todo bloqueio 1198/1200 é seguido de um 537 do mesmo `src` com 1 pacote e sem resposta. Na amostra as contagens bateram uma a uma (61/61, 50/50, 46/46).

## Objetivos

1. Ranking de portas de entrada. Cada linha mostra:
   - protocolo/porta pública;
   - destinos internos e regras;
   - conexões completas, tentativas sem resposta e bloqueios;
   - quantos IPs externos distintos e os principais países.
2. Detalhe de uma porta: os IPs externos, com país, quantas vezes conectaram, ficaram sem resposta ou foram bloqueados, e quando apareceram pela última vez.
3. Indicadores do período: portas com entrada, conexões completas, tentativas e bloqueios.
4. Janela de 24 h, com opção de 7 dias.
5. Coluna "Liberado para", pronta para receber a origem permitida pela regra quando a API ler as regras.

**Não faz parte:**
- tráfego de saída, porque a navegação dos usuários é a maior parte das 38 mil linhas;
- conexões ainda abertas, que entram quando fecharem;
- alertas novos;
- tela pública ou TV.

**Seria fracasso mesmo funcionando:**
- o receptor perder syslog ou travar por causa do trabalho extra;
- bloqueios contados em dobro;
- a tela demorar a abrir.

## Abordagens consideradas

1. **Somar na memória e gravar a soma por minuto (escolhida pelo dono).** É o molde do `gravar_sonicwall`. Grava cerca de 157 mil registros por dia e responde a todos os objetivos. Os horários ficam com precisão de 1 minuto.
2. **Gravar cada conexão de entrada.** Seriam cerca de 950 mil registros por dia, com detalhe por conexão. Banco e agregação ficam bem mais pesados.
3. **Só contadores por porta.** É o mais barato, mas não diz quem conectou.

## Desenho

**Tradutor puro (`sonicwall.py`): `entrada(dado: bytes) -> dict | None`**
- **Filtro barato antes de interpretar a linha:** `b"srcZone=WAN"` presente e `m` ∈ {537, 1198, 1200}. O resto devolve `None`.
- **Campos devolvidos:**
  - `proto`: `tcp` ou `udp`;
  - `porta`: porta pública. Vem de `natDst`; sem `natDst`, de `dst`;
  - `ip_publico`: de `natDst`; sem `natDst`, de `dst`;
  - `ip_interno`: de `dst`;
  - `porta_interna`: de `dst`;
  - `ip_externo`: de `src`;
  - `src_porta`;
  - `regra`: o `rule` sem o sufixo `_<número>`;
  - `resultado`: `bloqueado` (1198/1200), `conectou` (537 com `rpkt` > 0) ou `sem_resposta` (537 sem resposta);
  - `bytes`: `sent` + `rcvd`.
- Só fica IP externo público (`is_global`), como em `ataque()`.

**Receptor (`syslog.py`)**
- **Onde entra:** no caminho do SonicWall, antes da regra que descarta o ruído. Hoje o 537 é descartado sem ler nada, e o 1198/1200 continua alimentando a TV como já faz.
- **Sem contar em dobro:**
  - guarda por 60 s, num dicionário com teto, os `(ip_externo, src_porta)` dos bloqueios;
  - um 537 `sem_resposta` que casar com um deles é ignorado;
  - se o bloqueio chegar depois do 537, o par vira 1 sem resposta + 1 bloqueio. Isso fica aceito e anotado como limite.
- **Soma:** um `Counter` por chave (proto, porta, ip_publico, ip_interno, porta_interna, ip_externo, regra, resultado), com o total de linhas e de bytes.
- **Teto:** 5.000 chaves por minuto, como `MAX_CHAVES_SONICWALL`. O que passar disso é contado em `descartes["entrada_teto"]`.
- **Gravação:** a cada 60 s, `entradas_fw` recebe `{fw_id, quando, ...chave, n, bytes}`. Se o Mongo falhar, o lote é perdido, como no `gravar_sonicwall`.

**Banco**
- Coleção `entradas_fw` com TTL de 7 dias (`NODEBEAT_ENTRADAS_DIAS`, padrão 7). A janela da tela vai até 7 dias, e 30 dias seriam cerca de 4,7 milhões de registros.
- Índice `(fw_id, quando)`.

**API (logada)**
- `GET /api/firewalls/{id}/portas?horas=24` (de 1 a 168): `{"resumo": {...}, "portas": [...]}`.
  - O resumo traz: portas, conectou, sem_resposta, bloqueado, origens.
  - Cada porta traz: proto, porta, destinos `[{ip_interno, porta_interna, regra}]`, conectou, sem_resposta, bloqueado, bytes, origens (IPs distintos), paises (top 3), liberado_para.
  - Ordem: conectou + sem_resposta + bloqueado, do maior para o menor.
- `GET /api/firewalls/{id}/portas/{proto}/{porta}?horas=24`: `[{ip_externo, pais, conectou, sem_resposta, bloqueado, ultimo}]`, no máximo 500, os mais ativos primeiro.
- Agregação no Mongo (`$match` por fw_id e quando, `$group`). O país sai de `geoip.pais`, só para os IPs devolvidos.

**Tela (aba Firewall)**
- **Onde fica:** card recolhível "Portas de entrada", de largura inteira, logo abaixo dos destaques, antes das duas colunas.
- **Ao abrir:**
  - pílulas 24 h / 7 dias;
  - uma linha de indicadores: portas, conexões completas, tentativas sem resposta, bloqueios;
  - a tabela de portas, paginada em 15 linhas.
- **Colunas da tabela:**

```
Porta     Destino interno       Regra                Conectou  Sem resp.  Bloqueado  Origens  Países     Liberado para
tcp/9009  192.168.1.104:9009    RECEPÇÃO DE ALARMES        30          0         50       41  CL BR AR   —
tcp/4433  o próprio SonicWall   Default Access Rule         0          0         61       60  RU NL      —
```

- **Detalhe da porta:** tocar numa linha abre um painel com a lista de IPs externos (IP, país, conectou, sem resposta, bloqueado, último), paginada.
- **"Liberado para":** mostra "—" com a dica "sem leitura da API" enquanto não houver regras lidas.

**Preparado para a API (segunda etapa)**
- O campo `liberado_para` já existe na resposta da API e na tela, vindo de `firewalls.regras_entrada`, que está vazio por enquanto.
- O casamento vai ser pelo nome da regra, que o log já traz sem o sufixo.
- **Já fica pronto:** o tradutor puro `sonicos_api.regras_entrada(dados) -> [{nome, origem}]`, com testes em cima de JSON de exemplo. O caminho da API está marcado como `shortcut:` a conferir no aparelho.
- **Não é feito agora:** a chamada no worker, que espera o login da API funcionar.

## Restrições

- Trade UI, os dois temas, pt-BR.
- Nada de segredo no código ou no git.
- O receptor não pode bloquear: o trabalho por linha é só o filtro em bytes, a interpretação das linhas de entrada (cerca de 11 por segundo) e o `Counter`.
- O deploy segue o procedimento do CT 119, só com o OK do dono.

## Fica para quem constrói

- Nomes internos, fora os campos da API acima.
- Layout fino do painel de detalhe, dentro do Trade UI.
- Mostrar "o próprio SonicWall" quando `dst` for um IP público da sede (`ips_publicos_sede`) ou o IP da WAN.
