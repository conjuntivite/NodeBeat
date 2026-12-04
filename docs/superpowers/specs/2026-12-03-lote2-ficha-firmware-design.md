# Lote 2 — ficha do equipamento e firmware (desenho curto)

Aprovado pelo dono em 03/12/2026. O aviso de atualização é **apenas um selo na ficha**: nada de evento, alerta ou webhook.

## Intenção
Mostrar nas telas da MK, do firewall e do switch a ficha de cada equipamento: nome, modelo, fabricante, versão e firmware. Quando houver fonte confiável, indicar que existe atualização.

## Desenho

**MK.**
- O card do batimento, à esquerda, ganha o bloco "Equipamento":
  - Modelo;
  - RouterOS, com o selo "atualização disponível · X";
  - Firmware, com o selo "atualização disponível" quando `upgrade-firmware` é maior que `current-firmware`;
  - Série.
- **Leitura.** `/system/routerboard/print` entra na leitura que já existe (`routeros.fetch`).
  - O modelo usa `board-name` de `/system/resource` como reserva (CHR).
  - Sem leitura, a ficha guarda a última conhecida.
- **Versão nova.** O worker lê, 1 vez por dia, as versões publicadas pela MikroTik e guarda no Redis.
  - Linha 7: `https://upgrade.mikrotik.com/routeros/NEWESTa7.stable`.
  - Linha 6: `https://upgrade.mikrotik.com/routeros/NEWEST6.long-term`.
  - Cada MK é comparada com a última da sua própria linha; a linha 6 nunca recebe selo para a 7.
  - Feed fora do ar não gera selo e não dá erro na tela.

**Firewall.**
- O card de status do topo ganha a ficha, lida por SNMP na leitura de saúde que já existe:
  - Fabricante "SonicWall";
  - Modelo (`.8741.2.1.1.1.0`), Série (`.2.0`), Firmware (`.3.0`), ROM (`.4.0`);
  - nome no aparelho (`sysName`).
- Não tem selo, porque não existe fonte pública de versão.

**Switch.**
- Card "Ficha" no topo, antes do painel frontal.
- **UniFi.** Fabricante Ubiquiti; modelo e firmware vêm do controlador; selo pelo `upgradable`.
  - O texto de firmware sai do subtítulo.
- **Dell e outros por SNMP.** Fabricante, modelo e firmware saem do `sysDescr` ("Dell EMC Networking N1148T-ON, 6.4.2.8, Linux …"), sem selo.
  - Descrição sem modelo nem versão reconhecíveis: a ficha mostra só o que houver.

**Visual.** Um widget de ficha compartilhado pelas três telas, com linhas rótulo/valor e números tabulares. O selo usa `Selo` com a cor `info`.

## Fora do escopo
Eventos ou alertas de firmware; atualizar o equipamento pelo NodeBeat; versão nova da SonicWall e da Dell.
