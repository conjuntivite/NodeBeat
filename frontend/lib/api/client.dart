import 'dart:convert';

import 'package:http/http.dart' as http;

class ApiError implements Exception {
  ApiError(this.message, [this.status, this.fields = const {}]);
  final String message;
  final int? status;

  /// Erros 422 por campo (último item de `loc` -> mensagem), quando o servidor os envia.
  final Map<String, String> fields;
  @override
  String toString() => message;
}

class MkRow {
  MkRow.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        nome = j['nome'],
        status = j['status'],
        desde = j['desde'],
        cpu = (j['cpu'] as num?)?.toDouble(),
        mem = (j['mem'] as num?)?.toDouble(),
        uptime = j['uptime'],
        ifacesOk = j['ifaces_ok'],
        ifacesTotal = j['ifaces_total'],
        alertas = List<String>.from(j['alertas']),
        versao = j['versao'],
        provedor = j['provedor'],
        backupFalhou = j['backup_falhou'] == true;
  final String id, nome;
  final bool backupFalhou;

  /// Provedor de internet: o digitado no cadastro ou o dono do IP público; null sem IP público.
  final String? provedor;

  /// no_ar | offline | vpn_caiu | erro_acesso | reiniciando | aguardando
  final String status;
  final String? desde, uptime, versao;
  final double? cpu, mem;
  final int ifacesOk, ifacesTotal;
  final List<String> alertas;
}

class StatusData {
  StatusData.fromJson(Map<String, dynamic> j)
      : noAr = j['resumo']['no_ar'],
        comAlerta = j['resumo']['com_alerta'],
        fora = j['resumo']['fora'],
        filaPendente = j['fila_pendente'],
        sedeOk = j['sede_ok'],
        dadosOk = j['dados_ok'] == true,
        alertasFw = j['alertas_fw'] ?? 0,
        atendimentos = j['atendimentos'] ?? 0,
        mks = [for (final m in j['mks']) MkRow.fromJson(m)];
  final int noAr, comAlerta, fora, filaPendente;

  /// Alertas de segurança do firewall abertos (não vistos).
  final int alertasFw;

  /// Cards abertos no quadro de atendimentos (Novo + Em atendimento).
  final int atendimentos;
  final bool sedeOk;

  /// false = worker parado (dados velhos).
  final bool dadosOk;
  final List<MkRow> mks;
}

/// Porta de switch/MK pronta para desenhar. estado: 'up' | 'down' | 'caiu'.
class PortaVista {
  const PortaVista({required this.nome, required this.estado, this.velocidade, this.desde, this.uplink = false, this.ligadoA});
  final String nome, estado;
  final int? velocidade;
  final String? desde, ligadoA;
  final bool uplink;
}

/// 'caiu' = link fora há menos de 24 h; 'down' = fora há mais (ou sem data).
String estadoPorta(Map p, DateTime agora) {
  if (p['up'] == true) return 'up';
  final caiu = DateTime.tryParse('${p['caiu_em'] ?? ''}');
  return caiu != null && agora.difference(caiu) < const Duration(hours: 24) ? 'caiu' : 'down';
}

/// `portas` = {nome: {up, desde, caiu_em, velocidade}}; `uplinks` = {porta: {filho, ...}}.
List<PortaVista> portasVista(Object? portas, Map uplinks) {
  final agora = DateTime.now().toUtc();
  return [
    for (final e in ((portas as Map?) ?? const {}).entries)
      PortaVista(
        nome: '${e.key}',
        estado: estadoPorta(e.value as Map, agora),
        velocidade: (e.value['velocidade'] as num?)?.toInt(),
        desde: e.value['desde'],
        uplink: uplinks.containsKey(e.key),
        ligadoA: (uplinks[e.key] as Map?)?['filho'] as String?,
      ),
  ];
}

class Equipamento {
  Equipamento.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        tipo = j['tipo'],
        nome = j['nome'],
        ip = j['ip'],
        local = j['local'],
        localNome = j['local_nome'],
        origem = j['origem'],
        provedor = j['provedor'],
        estado = j['estado'] as Map<String, dynamic>?,
        portasTotal = j['portas_total'] ?? 0,
        portasUp = j['portas_up'] ?? 0,
        uplinks = Map<String, dynamic>.from(j['uplinks'] ?? (j['estado'] as Map?)?['uplinks'] ?? {}),
        portas = portasVista((j['estado'] as Map?)?['portas'], j['uplinks'] ?? (j['estado'] as Map?)?['uplinks'] ?? const {}),
        unifi = j['unifi'] is Map ? UnifiSwitch.fromJson(Map<String, dynamic>.from(j['unifi'])) : null,
        ficha = j['ficha'] is Map ? Map<String, dynamic>.from(j['ficha']) : null;
  final String id, tipo, nome, ip;
  final Map<String, dynamic>? ficha; // fabricante, modelo, firmware, atualizacao
  final UnifiSwitch? unifi;
  /// Provedor do local (MK ou sede); só nos cadastrados à mão.
  final String? local, localNome, origem, provedor;
  final Map<String, dynamic>? estado;
  final int portasTotal, portasUp;
  final List<PortaVista> portas;
  final Map<String, dynamic> uplinks;
}

class Firewall {
  Firewall.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        nome = j['nome'],
        ip = j['ip'],
        ultimoEvento = j['ultimo_evento'],
        snmpOk = j['snmp_ok'],
        alertasAbertos = j['alertas_abertos'] ?? 0,
        apiUsuario = j['api_usuario'],
        apiPorta = j['api_porta'] ?? 443,
        api = j['api'],
        versao = j['versao'],
        licencas = [for (final l in j['licencas'] ?? const []) (servico: '${l['servico']}', venceEm: l['vence_em'] as String?)],
        ficha = j['ficha'] is Map ? Map<String, dynamic>.from(j['ficha']) : null;
  final String id, nome, ip;
  final Map<String, dynamic>? ficha; // SNMP: fabricante, modelo, firmware, rom, serie, nome
  final String? ultimoEvento, apiUsuario, versao;
  final int apiPorta; // HTTPS da gerência do SonicWall (a sede usa 10075)

  /// null = sem API cadastrada ou ainda sem leitura; "ok"; ou o motivo da falha.
  final String? api;
  final bool? snmpOk;
  final int alertasAbertos;
  final List<({String servico, String? venceEm})> licencas;
}

class Aparelho {
  Aparelho.fromJson(Map<String, dynamic> j)
      : mac = j['mac'],
        ip = j['ip'],
        fabricante = j['fabricante'],
        apelido = j['apelido'],
        nome = j['nome'],
        vistoPrimeiro = j['visto_primeiro'],
        tipo = j['tipo'],
        tipoProvavel = j['tipo_provavel'] == true,
        eventos24h = j['eventos_24h'] ?? 0;
  final String mac, nome;
  final String? ip, fabricante, apelido, vistoPrimeiro, tipo;
  final bool tipoProvavel;
  final int eventos24h;
}

class EventoFw {
  EventoFw.fromJson(Map<String, dynamic> j)
      : quando = j['recebido_em'],
        tipo = j['tipo'],
        nome = j['nome'],
        internoIp = j['interno_ip'],
        externoIp = j['externo_ip'],
        texto = j['texto'] ?? '';
  final String quando, texto;
  final String? tipo, nome, internoIp, externoIp;
}

/// Card do quadro de atendimentos (GET /atendimentos). coluna: novo | atendimento | finalizado.
class Atendimento {
  Atendimento.fromJson(Map<String, dynamic> j)
      : origem = j['origem'],
        id = j['id'],
        numero = j['numero'] as String?,
        titulo = j['titulo'],
        tipo = j['tipo'],
        detalhe = j['detalhe'] ?? '',
        prioridade = j['prioridade'],
        coluna = j['coluna'],
        abertoEm = j['aberto_em'] as String?,
        atendente = j['atendente'] as String?,
        fechamento = j['fechamento'] as String?,
        finalizadoPor = j['finalizado_por'] as String?,
        duracaoS = (j['duracao_s'] as num?)?.toInt(),
        quedas24h = (j['quedas_24h'] as num?)?.toInt(),
        notas = [
          for (final n in j['notas'] ?? const [])
            (usuario: '${n['usuario']}', em: '${n['em']}', texto: '${n['texto']}')
        ],
        link = j['link'];
  final String origem, id, titulo, tipo, detalhe, prioridade, coluna, link;
  final String? numero, abertoEm, atendente, fechamento, finalizadoPor;
  final int? duracaoS;
  /// Interface ou aparelho: quantas vezes o mesmo alvo caiu em 24 h (null nos outros tipos).
  final int? quedas24h;
  final List<({String usuario, String em, String texto})> notas;
}

/// Alerta do firewall: aberto -> reconhecido -> encerrado (com motivo); pode ter responsável e notas.
class AlertaFw {
  AlertaFw.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        tipo = j['tipo'],
        inicio = j['inicio'],
        detalhe = j['detalhe'] ?? '',
        reconhecidoPor = j['reconhecido_por'] as String?,
        reconhecidoEm = j['reconhecido_em'] as String?,
        responsavel = j['responsavel'] as String?,
        encerradoPor = j['encerrado_por'] as String?,
        encerradoEm = j['encerrado_em'] as String?,
        motivo = j['motivo'] as String?,
        fim = j['fim'] as String?,
        notas = [
          for (final n in j['notas'] as List? ?? const [])
            (usuario: n['usuario'] as String, em: n['em'] as String, texto: n['texto'] as String),
        ];
  final String id, tipo, inicio, detalhe;
  final String? reconhecidoPor, reconhecidoEm, responsavel, encerradoPor, encerradoEm, motivo;

  /// Fechado sozinho (ex.: o firewall voltou a mandar log), sem ninguém encerrar.
  final String? fim;
  final List<({String usuario, String em, String texto})> notas;
}

/// Tempos de tratamento dos alertas nos últimos 30 dias (medianas em minutos; null = sem dado).
typedef TemposAlertas = ({int alertas, int abertosSemReconhecer, int? medianaReconhecerMin, int? medianaEncerrarMin});

/// Túnel ativo do SonicWall (tabela de SAs): bytes e hora em que subiu, se o SNMP der.
typedef TunelFw = ({String peer, String? nome, int? rx, int? tx, String? desde});

class SaudeFw {
  SaudeFw.fromJson(Map<String, dynamic> j)
      : atual = j['atual'] as Map<String, dynamic>?,
        serie = [for (final p in j['serie'] ?? const []) Map<String, dynamic>.from(p)],
        interfaces = [for (final i in j['interfaces'] ?? const []) Map<String, dynamic>.from(i)],
        tuneis = [
          for (final x in j['tuneis'] ?? const [])
            (
              peer: '${x['peer']}',
              nome: x['nome'] as String?,
              rx: (x['rx'] as num?)?.toInt(),
              tx: (x['tx'] as num?)?.toInt(),
              desde: x['desde'] as String?,
            )
        ],
        conflitosIp = [
          for (final x in j['conflitos_ip'] ?? const [])
            (ip: '${x['ip']}', macs: [for (final m in x['macs'] ?? const []) '$m'], vistoEm: '${x['visto_em']}'),
        ];

  /// {em, cpu, ram, conexoes, conexoes_max}; campo null = o SonicWall não respondeu esse OID.
  final Map<String, dynamic>? atual;
  final List<Map<String, dynamic>> serie, interfaces;
  final List<TunelFw> tuneis;

  /// IP que alternou entre MACs na tabela ARP do SonicWall na última hora.
  final List<({String ip, List<String> macs, String vistoEm})> conflitosIp;
}

/// Uma porta que recebe entrada pela WAN (GET /firewalls/{id}/portas).
class PortaEntrada {
  PortaEntrada.fromJson(Map<String, dynamic> j)
      : proto = '${j['proto']}',
        porta = j['porta'] as int,
        destinos = [
          for (final d in j['destinos'] ?? const [])
            (ipInterno: '${d['ip_interno']}', portaInterna: d['porta_interna'] as int?, regra: d['regra'] as String?, proprioFw: d['proprio_fw'] == true),
        ],
        conectou = j['conectou'] ?? 0,
        semResposta = j['sem_resposta'] ?? 0,
        bloqueado = j['bloqueado'] ?? 0,
        bytes = j['bytes'] ?? 0,
        origens = j['origens'] ?? 0,
        paises = [for (final p in j['paises'] ?? const []) '$p'],
        liberadoPara = j['liberado_para'] == null ? null : [for (final o in j['liberado_para']) '$o'];
  final String proto;
  final int porta, conectou, semResposta, bloqueado, bytes, origens;
  final List<({String ipInterno, int? portaInterna, String? regra, bool proprioFw})> destinos;
  final List<String> paises;

  /// Origem permitida pela regra (API do SonicOS); null = sem leitura.
  final List<String>? liberadoPara;
}

class PortasFw {
  PortasFw.fromJson(Map<String, dynamic> j)
      : resumo = {for (final e in (j['resumo'] as Map? ?? const {}).entries) '${e.key}': (e.value as num).toInt()},
        portas = [for (final p in j['portas'] ?? const []) PortaEntrada.fromJson(p)];

  /// portas, conectou, sem_resposta, bloqueado, origens.
  final Map<String, int> resumo;
  final List<PortaEntrada> portas;
}

class OrigemPorta {
  OrigemPorta.fromJson(Map<String, dynamic> j)
      : ipExterno = '${j['ip_externo']}',
        pais = j['pais'],
        conectou = j['conectou'] ?? 0,
        semResposta = j['sem_resposta'] ?? 0,
        bloqueado = j['bloqueado'] ?? 0,
        ultimo = '${j['ultimo']}';
  final String ipExterno, ultimo;
  final String? pais;
  final int conectou, semResposta, bloqueado;
}

class UsuarioVpn {
  UsuarioVpn.fromJson(Map<String, dynamic> j)
      : usuario = j['usuario'],
        ip = j['ip'],
        desde = j['desde'],
        pais = j['pais'];
  final String? usuario, ip, desde, pais;
}

double? _d(Object? v) => (v as num?)?.toDouble();
int? _i(Object? v) => (v as num?)?.toInt();

class UnifiCliente {
  UnifiCliente.fromJson(Map j)
      : nome = j['nome'] as String?,
        ip = j['ip'] as String?,
        mac = j['mac'] as String?,
        fabricante = j['fabricante'] as String?,
        mbps = _d(j['mbps']);
  final String? nome, ip, mac, fabricante;
  final double? mbps;
}

class UnifiPorta {
  UnifiPorta.fromJson(Map j)
      : poeW = _d(j['poe_w']),
        rxMbps = _d(j['rx_mbps']),
        txMbps = _d(j['tx_mbps']),
        erros = _i(j['erros']),
        stp = j['stp'] as String?,
        uplink = j['uplink'] == true,
        clientes = [for (final c in (j['clientes'] as List?) ?? const []) UnifiCliente.fromJson(c as Map)],
        aparelhos = _i(j['aparelhos']) ?? ((j['clientes'] as List?)?.length ?? 0);
  final double? poeW, rxMbps, txMbps;
  final int? erros;
  final String? stp;
  final bool uplink;
  final int aparelhos;
  final List<UnifiCliente> clientes;
}

/// Dados do controlador UniFi do switch (`sistema` + `portas` por nome SNMP); campos numéricos podem ser null.
class UnifiSwitch {
  UnifiSwitch.fromJson(Map<String, dynamic> j)
      : sistema = Map<String, dynamic>.from((j['sistema'] as Map?) ?? const {}),
        portas = {
          for (final e in ((j['portas'] as Map?) ?? const {}).entries) '${e.key}': UnifiPorta.fromJson(e.value as Map),
        };
  final Map<String, dynamic> sistema;
  final Map<String, UnifiPorta> portas;
  String? get firmware => sistema['firmware'] as String?;
  bool get atualizacao => sistema['atualizacao'] == true;
  double? get cpu => _d(sistema['cpu']);
  double? get mem => _d(sistema['mem']);
  double? get temperatura => _d(sistema['temperatura']);
  double? get poeUsadoW => _d(sistema['poe_usado_w']);
  double? get poeMaxW => _d(sistema['poe_max_w']);
  int? get clientes => _i(sistema['clientes']);
  int? get uptimeS => _i(sistema['uptime_s']);
  Map? get uplink => sistema['uplink'] as Map?;

  /// A porta SNMP (ex.: 0/12) cujo número final é o índice do uplink no UniFi.
  bool ehUplink(String nomePorta) {
    final n = uplink?['porta'];
    return n != null && RegExp(r'(\d+)$').firstMatch(nomePorta)?.group(1) == '$n';
  }
}

/// Túnel da MK (lote 5b): tipo wireguard|ipsec, situacao de_pe|caido|nunca.
typedef TunelMk = ({String tipo, String nome, String situacao, int? contatoS, int? rx, int? tx});

/// Estado atual guardado pelo worker; null em MkDetail se a MK ainda não foi lida.
class MkEstado {
  MkEstado.fromJson(Map<String, dynamic> j)
      : status = j['status'],
        detalhe = j['detalhe'],
        desde = j['desde'],
        cpu = (j['cpu'] as num?)?.toDouble(),
        mem = (j['mem'] as num?)?.toDouble(),
        uptime = j['uptime'],
        ifaces = Map<String, bool>.from(j['ifaces'] ?? {}),
        versao = j['versao'],
        atualizadoEm = j['atualizado_em'],
        portas = portasVista(j['portas'], const {}),
        tuneis = [
          for (final x in j['tuneis'] ?? const [])
            (
              tipo: '${x['tipo']}',
              nome: '${x['nome']}', // o RouterOS pode mandar nome numérico
              situacao: '${x['situacao']}',
              contatoS: (x['contato_s'] as num?)?.toInt(),
              rx: (x['rx'] as num?)?.toInt(),
              tx: (x['tx'] as num?)?.toInt(),
            )
        ];
  final List<PortaVista> portas;
  final List<TunelMk> tuneis;
  final String status;
  final String? detalhe, desde, uptime, versao, atualizadoEm;
  final double? cpu, mem;
  final Map<String, bool> ifaces;
}

class MkDetail {
  MkDetail.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        nome = j['nome'],
        ipTunel = j['ip_tunel'],
        ipPublico = j['ip_publico'],
        semIpsec = j['sem_ipsec'] == true,
        interna = j['interna'] == true,
        usuario = j['usuario'],
        interfacesVigiadas = List<String>.from(j['interfaces_vigiadas'] ?? []),
        certSha256 = j['cert_sha256'],
        temRw = j['tem_rw'] == true,
        provedor = j['provedor'],
        provedorManual = j['provedor_manual'] ?? '',
        estado = j['estado'] == null ? null : MkEstado.fromJson(j['estado']),
        ficha = j['ficha'] is Map ? Map<String, dynamic>.from(j['ficha']) : null;
  final String id, nome, ipTunel, ipPublico, usuario, provedorManual;
  final Map<String, dynamic>? ficha; // modelo, serie, routeros, atualizacao, firmware, firmware_novo
  final String? provedor;
  final bool semIpsec, interna, temRw;
  final List<String> interfacesVigiadas;
  final String? certSha256;
  final MkEstado? estado;
}

class MkInput {
  MkInput({required this.nome, required this.ipTunel, required this.ipPublico, required this.usuario, this.semIpsec = false, this.interna = false, this.senha, this.senhaRw, this.removerRw = false, this.provedorManual = ''});
  final String nome, ipTunel, ipPublico, usuario, provedorManual;
  final bool semIpsec, interna, removerRw;

  /// null/vazio = manter a senha de alterações (nodebeat-rw).
  final String? senhaRw;

  /// null na edição = manter a senha atual (o campo não é enviado).
  final String? senha;
  Map<String, dynamic> toJson() => {
        'nome': nome, 'ip_tunel': ipTunel, 'ip_publico': ipPublico, 'usuario': usuario, 'sem_ipsec': semIpsec, 'interna': interna,
        'provedor_manual': provedorManual,
        if (senha != null) 'senha': senha,
        if (senhaRw != null) 'senha_rw': senhaRw,
        if (removerRw) 'remover_rw': true,
      };
}

int? _porta(Object? v) => v is num ? v.toInt() : int.tryParse('${v ?? ''}');

class PeerIpsec {
  PeerIpsec.fromJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        nome = j['nome'] as String?,
        endereco = (j['endereco'] ?? '') as String,
        desativado = j['desativado'] == true,
        comentario = j['comentario'] as String?,
        porDominio = j['por_dominio'] == true;
  final String id, endereco;
  final String? nome, comentario;
  final bool desativado, porDominio;
}

class Liberacao {
  Liberacao.fromJson(Map<String, dynamic> j)
      : descricao = (j['descricao'] ?? '') as String,
        protocolos = List<String>.from(j['protocolos'] ?? const []),
        portaExterna = _porta(j['porta_externa']),
        ipInterno = j['ip_interno'] as String?,
        portaInterna = _porta(j['porta_interna']),
        wan = j['wan'] as String?,
        desativada = j['desativada'] == true;
  final String descricao;
  final List<String> protocolos;
  final int? portaExterna, portaInterna;
  final String? ipInterno, wan;
  final bool desativada;
}

class ResultadoPeer {
  ResultadoPeer.fromJson(Map<String, dynamic> j)
      : antigo = j['antigo'] as String?,
        novo = j['novo'] as String?,
        confirmado = j['confirmado'] == true,
        policiesErro = List<String>.from(j['policies_erro'] ?? const []),
        via = j['via'] as String?;
  final String? antigo, novo, via;

  /// ids das policies que não foram atualizadas para o novo peer.
  final List<String> policiesErro;
  final bool confirmado;
}

/// Regra dst-nat da MK no card único de portas (tcp e udp iguais vêm juntas).
class RegraPorta {
  RegraPorta.fromJson(Map<String, dynamic> j)
      : ids = List<String>.from(j['ids'] ?? const []),
        impressao = List<String>.from(j['impressao'] ?? const []),
        protocolos = List<String>.from(j['protocolos'] ?? const []),
        portaExterna = j['porta_externa'] as String?,
        destino = j['destino'] as String?,
        portaInterna = j['porta_interna'] as String?,
        origem = (j['origem'] ?? 'mk') as String,
        nome = (j['nome'] ?? '') as String,
        soDe = j['so_de'] as String?,
        lista = j['lista'] as String?,
        aberta = j['aberta'] == true,
        ativa = j['ativa'] != false,
        bloqueada = j['bloqueada'] == true,
        limitada = j['limitada'] == true;
  final List<String> ids, impressao, protocolos;
  final String? portaExterna, destino, portaInterna, soDe, lista;
  final String origem, nome;
  final bool aberta, ativa, bloqueada, limitada;
  bool get nodebeat => origem == 'nodebeat';
}

class PortasMk {
  PortasMk.fromJson(Map<String, dynamic> j)
      : regras = [for (final r in j['regras'] ?? const []) RegraPorta.fromJson(Map<String, dynamic>.from(r))],
        servicos = [for (final s in j['servicos'] ?? const []) Servico.fromJson(s)],
        via = j['via'] as String?;
  final List<RegraPorta> regras;
  final List<Servico> servicos;
  final String? via;
}

class ResultadoLiberar {
  ResultadoLiberar.fromJson(Map<String, dynamic> j)
      : wan = j['wan'] as String?,
        via = j['via'] as String?,
        avisos = List<String>.from(j['avisos'] ?? const []);
  final String? wan, via;
  final List<String> avisos;
}

class IfaceInfo {
  IfaceInfo.fromJson(Map<String, dynamic> j)
      : nome = j['nome'],
        running = j['running'];
  final String nome;
  final bool running;
}

class HistEvent {
  HistEvent.fromJson(Map<String, dynamic> j)
      : evento = j['evento'],
        tipo = j['tipo'],
        mkId = j['mk']?['id'],
        mkNome = j['mk']?['nome'],
        detalhe = j['detalhe'],
        inicio = j['inicio'],
        fim = j['fim'],
        duracaoS = (j['duracao_s'] as num?)?.toInt();
  final String evento, tipo;
  final String? mkId, mkNome, detalhe, inicio, fim;
  final int? duracaoS;
}

class PrepararMkInfo {
  PrepararMkInfo.fromJson(Map<String, dynamic> j)
      : ipOrigem = j['ip_origem'],
        ipsSede = List<String>.from(j['ips_publicos_sede'] ?? const []),
        ipLanSede = j['ip_lan_sede'];
  final String? ipOrigem, ipLanSede;
  final List<String> ipsSede;
}

class Evento {
  Evento.fromJson(Map<String, dynamic> j)
      : recebidoEm = DateTime.parse(j['recebido_em']),
        severidade = j['severidade'] ?? '',
        tipo = j['tipo'] ?? '',
        mensagem = j['mensagem'] ?? '',
        topicos = List<String>.from(j['topicos'] ?? const []),
        campos = Map<String, dynamic>.from(j['campos'] ?? const {});
  final DateTime recebidoEm;
  final String severidade, tipo, mensagem;
  final List<String> topicos;
  final Map<String, dynamic> campos;
}

class EventosPagina {
  EventosPagina.fromJson(Map<String, dynamic> j)
      : eventos = [for (final e in j['eventos'] ?? const []) Evento.fromJson(e)],
        syslogAtivo = j['syslog_ativo'] ?? false;
  final List<Evento> eventos;
  final bool syslogAtivo;
}

Map<String, int> _mapaInt(Object? m) => {for (final e in (m as Map? ?? const {}).entries) e.key as String: (e.value as num).toInt()};
List<Map<String, dynamic>> _lista(Object? l) => [for (final e in (l as List? ?? const [])) Map<String, dynamic>.from(e as Map)];

class PontoSerie {
  PontoSerie(this.hora, this.valores);
  PontoSerie.fromJson(Map<String, dynamic> j)
      : hora = DateTime.parse(j['hora']),
        valores = {for (final e in j.entries) if (e.key != 'hora') e.key: (e.value as num).toInt()};
  final DateTime hora;
  final Map<String, int> valores;
}

class ContaMk {
  ContaMk.fromJson(Map<String, dynamic> j)
      : mkId = j['mk_id'],
        nome = j['nome'],
        n = (j['n'] as num).toInt();
  final String? mkId; // a TV pública não recebe mk_id
  final String nome;
  final int n;
}

class ContaIp {
  ContaIp.fromJson(Map<String, dynamic> j)
      : ip = j['ip'],
        n = (j['n'] as num).toInt(),
        pais = j['pais'],
        paisNome = j['pais_nome'];
  final String ip;
  final int n;
  final String? pais, paisNome;
}

class Ataque {
  Ataque({
    required this.ip, this.pais, this.paisNome, this.lat, this.lon,
    required this.mkNome, required this.via, required this.n, required this.sucesso,
    required this.quando, this.usuario, this.mkId,
  });
  Ataque.fromJson(Map<String, dynamic> j)
      : ip = j['ip'],
        pais = j['pais'],
        paisNome = j['pais_nome'],
        lat = (j['lat'] as num?)?.toDouble(),
        lon = (j['lon'] as num?)?.toDouble(),
        mkNome = j['mk_nome'],
        via = j['via'],
        n = (j['n'] as num).toInt(),
        sucesso = j['sucesso'] == true,
        quando = DateTime.parse(j['quando']),
        usuario = j['usuario'],
        mkId = j['mk_id']; // ausente na TV pública
  final String ip, mkNome, via;
  final String? pais, paisNome, usuario, mkId;
  final double? lat, lon;
  final int n;
  final bool sucesso;
  final DateTime quando;
}

class BloqueioResultado {
  BloqueioResultado.fromJson(Map<String, dynamic> j)
      : bloqueados = List<String>.from(j['bloqueados'] ?? const []),
        recusados = [for (final e in _lista(j['recusados'])) (ip: '${e['ip']}', motivo: '${e['motivo']}')];
  final List<String> bloqueados;
  final List<({String ip, String motivo})> recusados;
}

List<String> _textos(Object? l) => [for (final e in (l as List? ?? const [])) '$e'];

class SegurancaResumo {
  SegurancaResumo.fromJson(Map<String, dynamic> j)
      : mkId = j['mk_id'],
        nome = j['nome'],
        estado = j['estado'] ?? 'desconhecido',
        resumo = _textos(j['resumo']),
        pendencias = _textos(j['pendencias']),
        verificadoEm = j['verificado_em'],
        erro = j['erro'];
  final String mkId, nome, estado;
  final List<String> resumo, pendencias;
  final String? verificadoEm, erro;
}

class Achado {
  Achado.fromJson(Map<String, dynamic> j)
      : chave = j['chave'],
        tipo = j['tipo'],
        gravidade = j['gravidade'],
        titulo = j['titulo'],
        detalhe = j['detalhe'] ?? '',
        alvo = j['alvo'] ?? '',
        corrigivel = j['corrigivel'] == true,
        nota = j['nota'],
        limpoEm = j['limpo_em'],
        comandos = _textos(j['comandos']);
  final String chave, tipo, gravidade, titulo, detalhe, alvo;
  final bool corrigivel;
  final String? nota;
  final String? limpoEm; // ISO: já foi limpo pelo NodeBeat e voltou
  final List<String> comandos;
}

/// GET /mks/{id}/seguranca. Os atacantes (24 h) têm o formato do feed de ataques.
class SegurancaMk {
  SegurancaMk.fromJson(Map<String, dynamic> j)
      : estado = j['estado'] ?? 'desconhecido',
        achados = [for (final e in _lista(j['achados'])) Achado.fromJson(e)],
        pendencias = _textos(j['pendencias']),
        verificadoEm = j['verificado_em'],
        erro = j['erro'],
        rwPolicy = j['rw_policy'] == true,
        bloqueados = _textos(j['bloqueados']),
        corrigidas = [for (final e in _lista(j['corrigidas'])) '${e['chave']}'],
        atacantes = [for (final e in _lista(j['atacantes'])) Ataque.fromJson(e)];
  final String estado;
  final List<Achado> achados;
  final List<String> pendencias, bloqueados, corrigidas;
  final String? verificadoEm, erro;
  final bool rwPolicy;
  final List<Ataque> atacantes;
}

class Limpeza {
  Limpeza.fromJson(Map<String, dynamic> j)
      : feitos = _textos(j['feitos']),
        voltaram = j['voltaram'] == null ? null : _textos(j['voltaram']),
        falhas = [for (final e in _lista(j['falhas'])) (chave: '${e['chave']}', detalhe: '${e['detalhe']}')],
        bloqueados = _textos(j['bloqueados']),
        recusados = [for (final e in _lista(j['recusados'])) (ip: '${e['ip']}', motivo: '${e['motivo']}')],
        pedemConfirmacao = _textos(j['pedem_confirmacao']);
  final List<String> feitos, bloqueados, pedemConfirmacao;

  /// null: não deu para reler a MK depois de limpar (a tela não pode dizer que ficou limpa).
  final List<String>? voltaram;
  final List<({String chave, String detalhe})> falhas;
  final List<({String ip, String motivo})> recusados;
}

class FeedAtaques {
  FeedAtaques.fromJson(Map<String, dynamic> j)
      : cursor = j['cursor'],
        ataques = [for (final e in _lista(j['ataques'])) Ataque.fromJson(e)],
        descartados = (j['descartados'] as num?)?.toInt() ?? 0;
  final String cursor;
  final List<Ataque> ataques;
  final int descartados;
}

class BlocoPainel {
  BlocoPainel.fromJson(Map<String, dynamic> j)
      : total = (j['total'] as num).toInt(),
        porMk = [for (final e in _lista(j['por_mk'])) ContaMk.fromJson(e)],
        topIps = [for (final e in _lista(j['top_ips'])) ContaIp.fromJson(e)],
        porVia = _mapaInt(j['por_via']),
        porSubtipo = _mapaInt(j['por_subtipo']),
        topPaises = _lista(j['top_paises']),
        loginsExternos = _lista(j['logins_externos']),
        ultimos = _lista(j['ultimos']),
        interfaces = _lista(j['interfaces']);
  final int total;
  final List<ContaMk> porMk;
  final List<ContaIp> topIps;
  final Map<String, int> porVia, porSubtipo;
  final List<Map<String, dynamic>> topPaises, loginsExternos, ultimos, interfaces;
}

class MkPainel {
  MkPainel.fromJson(Map<String, dynamic> j)
      : mkId = j['mk_id'],
        nome = j['nome'],
        semaforo = j['semaforo'],
        motivos = List<String>.from(j['motivos'] ?? const []),
        contagens = _mapaInt(j['contagens']);
  final String mkId, nome, semaforo;
  final List<String> motivos;
  final Map<String, int> contagens;
}

class AtencaoItem {
  AtencaoItem.fromJson(Map<String, dynamic> j)
      : mkId = j['mk_id'],
        nome = j['nome'],
        semaforo = j['semaforo'],
        motivo = j['motivo'],
        detalhes = [for (final d in j['detalhes'] ?? []) AtencaoDetalhe.fromJson(d)];
  final String mkId, nome, semaforo, motivo;
  final List<AtencaoDetalhe> detalhes;
}

/// Um motivo do semáforo: o que fazer e os eventos que o dispararam (mais recentes primeiro).
class AtencaoDetalhe {
  AtencaoDetalhe.fromJson(Map<String, dynamic> j)
      : motivo = j['motivo'],
        tipo = j['tipo'],
        semaforo = j['semaforo'],
        comoCorrigir = j['como_corrigir'],
        total = (j['total'] as num).toInt(),
        ocorrencias = [for (final o in j['ocorrencias'] ?? []) Ocorrencia.fromJson(o)];
  final String motivo, tipo, semaforo, comoCorrigir;
  final int total; // ocorrências traz no máximo 20
  final List<Ocorrencia> ocorrencias;
}

class Ocorrencia {
  Ocorrencia.fromJson(Map<String, dynamic> j)
      : quando = DateTime.parse(j['quando']),
        tipo = j['tipo'],
        evento = j['evento'],
        ipOrigem = j['ip_origem'],
        ipDestino = j['ip_destino'];
  final DateTime quando;
  final String tipo, evento;
  final String? ipOrigem, ipDestino;
}

class Incidente {
  Incidente.fromJson(Map<String, dynamic> j)
      : inicio = DateTime.parse(j['inicio']),
        fim = DateTime.parse(j['fim']),
        sintoma = j['sintoma'],
        mks = List<String>.from(j['mks']);
  final DateTime inicio, fim;
  final String sintoma;
  final List<String> mks;
}

class MudancaConfig {
  MudancaConfig.fromJson(Map<String, dynamic> j)
      : mkId = j['mk_id'],
        nome = j['nome'],
        quando = DateTime.parse(j['quando']),
        usuario = j['usuario'],
        objeto = j['objeto'],
        acao = j['acao'],
        foraHorario = j['fora_horario'] == true,
        usuarioNovo = j['usuario_novo'] == true;
  final String mkId, nome;
  final DateTime quando;
  final String? usuario, objeto, acao;
  final bool foraHorario, usuarioNovo;
}

/// Selo e variação de uma categoria: estado = esperado | normal | atencao | critico.
class EstadoCategoria {
  EstadoCategoria.fromJson(Map<String, dynamic> j)
      : estado = j['estado'] as String,
        deltaPct = (j['delta_pct'] as num?)?.toInt();
  final String estado;
  final int? deltaPct; // null: sem base de comparação
}

class PainelEventos {
  PainelEventos.fromJson(Map<String, dynamic> j)
      : periodo = j['periodo'],
        resumo = _mapaInt(j['resumo']),
        resumoEstado = {
          for (final e in (j['resumo_estado'] as Map? ?? const {}).entries)
            e.key as String: EstadoCategoria.fromJson(Map<String, dynamic>.from(e.value)),
        },
        serieHora = [for (final e in _lista(j['serie_hora'])) PontoSerie.fromJson(e)],
        blocos = {for (final e in (j['blocos'] as Map).entries) e.key as String: BlocoPainel.fromJson(Map<String, dynamic>.from(e.value))},
        porMk = [for (final e in _lista(j['por_mk'])) MkPainel.fromJson(e)],
        atencao = [for (final e in _lista(j['atencao'])) AtencaoItem.fromJson(e)],
        incidentes = [for (final e in _lista(j['incidentes'])) Incidente.fromJson(e)],
        config = [for (final e in _lista(j['config'])) MudancaConfig.fromJson(e)];
  final String periodo;
  final Map<String, int> resumo;
  final Map<String, EstadoCategoria> resumoEstado;
  final List<PontoSerie> serieHora;
  final Map<String, BlocoPainel> blocos;
  final List<MkPainel> porMk;
  final List<AtencaoItem> atencao;
  final List<Incidente> incidentes;
  final List<MudancaConfig> config;
}

class EventoSwitch {
  EventoSwitch.fromJson(Map<String, dynamic> j)
      : quando = DateTime.parse(j['quando']),
        switchNome = (j['switch_nome'] ?? '') as String,
        porta = (j['porta'] as num?)?.toInt(),
        mensagem = (j['mensagem'] ?? '') as String,
        severidade = j['severidade'] as String?;
  final DateTime quando;
  final String switchNome, mensagem;
  final int? porta;
  final String? severidade;
}

class TotaisSwitches {
  TotaisSwitches.fromJson(Map<String, dynamic> j)
      : eventos = _i(j['eventos']),
        eventosAnterior = _i(j['eventos_anterior']),
        quedasCliente = _i(j['quedas_cliente']),
        quedasClienteAnterior = _i(j['quedas_cliente_anterior']),
        portasInstaveis = _i(j['portas_instaveis']),
        projecao30d = _i(j['projecao_30d']);
  final int? eventos, eventosAnterior, quedasCliente, quedasClienteAnterior, portasInstaveis, projecao30d;
}

class PortaTop {
  PortaTop.fromJson(Map<String, dynamic> j)
      : switchNome = (j['switch_nome'] ?? '') as String,
        switchId = j['switch_id']?.toString(),
        porta = _i(j['porta']),
        eventos = _i(j['eventos']) ?? 0,
        projecaoMes = _d(j['projecao_mes']),
        instavel = j['instavel'] == true;
  final String switchNome;
  final String? switchId;
  final int? porta;
  final int eventos;
  final double? projecaoMes;
  final bool instavel;
}

class ClienteTop {
  ClienteTop.fromJson(Map<String, dynamic> j)
      : cliente = (j['cliente'] ?? '') as String,
        switchNome = (j['switch_nome'] ?? '') as String,
        quedas = _i(j['quedas']) ?? 0,
        ip = j['ip'] as String?,
        mac = j['mac'] as String?,
        porta = j['porta']?.toString();
  final String cliente, switchNome;
  final int quedas;
  final String? ip, mac, porta;
}

class AtualSwitch {
  AtualSwitch.fromJson(Map<String, dynamic> j)
      : poeUsadoW = _d(j['poe_usado_w']),
        poeMaxW = _d(j['poe_max_w']),
        clientes = _i(j['clientes']),
        temperatura = _d(j['temperatura']),
        portasTotal = _i(j['portas_total']),
        portasEmUso = _i(j['portas_em_uso']),
        poePorPorta = [
          for (final p in _lista(j['poe_por_porta'])) ('${p['porta']}', _d(p['w']) ?? 0),
        ];
  final double? poeUsadoW, poeMaxW, temperatura;
  final int? clientes, portasTotal, portasEmUso;

  /// (porta, watts) para a pizza de consumo PoE.
  final List<(String, double)> poePorPorta;
}

class PontoCapacidade {
  PontoCapacidade.fromJson(Map<String, dynamic> j)
      : em = DateTime.parse(j['em']),
        poeW = _d(j['poe_usado_w']),
        clientes = _i(j['clientes']),
        temperatura = _d(j['temperatura']);
  final DateTime em;
  final double? poeW, temperatura;
  final int? clientes;
}

class ProjecoesSwitch {
  ProjecoesSwitch.fromJson(Map<String, dynamic> j)
      : diasHistorico = _i(j['dias_historico']) ?? 0,
        poeDiasAte80 = _i((j['poe'] as Map?)?['dias_ate_80']),
        poeTendenciaWDia = _d((j['poe'] as Map?)?['tendencia_w_dia']),
        temperaturaTendenciaCSemana = _d((j['temperatura'] as Map?)?['tendencia_c_semana']),
        portasDiasAteCheio = _i((j['portas'] as Map?)?['dias_ate_cheio']),
        temPoe = j['poe'] != null;
  final int diasHistorico;
  final int? poeDiasAte80, portasDiasAteCheio;
  final double? poeTendenciaWDia, temperaturaTendenciaCSemana;
  final bool temPoe;
}

class CapacidadeSwitch {
  CapacidadeSwitch.fromJson(Map<String, dynamic> j)
      : switchNome = (j['switch_nome'] ?? '') as String,
        atual = j['atual'] is Map ? AtualSwitch.fromJson(Map<String, dynamic>.from(j['atual'])) : null,
        historico = [for (final e in _lista(j['historico'])) PontoCapacidade.fromJson(e)],
        projecoes = ProjecoesSwitch.fromJson(Map<String, dynamic>.from((j['projecoes'] as Map?) ?? const {}));
  final String switchNome;
  final AtualSwitch? atual;
  final List<PontoCapacidade> historico;
  final ProjecoesSwitch projecoes;
  bool get temPoe => atual?.poeMaxW != null || projecoes.temPoe;
}

class EventosSwitches {
  EventosSwitches.fromJson(Map<String, dynamic> j)
      : contagens = _mapaInt(j['contagens']),
        eventos = [for (final e in _lista(j['eventos'])) EventoSwitch.fromJson(e)],
        totais = TotaisSwitches.fromJson(Map<String, dynamic>.from((j['totais'] as Map?) ?? const {})),
        serie = [for (final e in _lista(j['serie'])) PontoSerie.fromJson(e)],
        portasTop = [for (final e in _lista(j['portas_top'])) PortaTop.fromJson(e)],
        clientesTop = [for (final e in _lista(j['clientes_top'])) ClienteTop.fromJson(e)],
        capacidade = [for (final e in _lista(j['capacidade'])) CapacidadeSwitch.fromJson(e)];
  final Map<String, int> contagens;
  final List<EventoSwitch> eventos;
  final TotaisSwitches totais;
  final List<PontoSerie> serie;
  final List<PortaTop> portasTop;
  final List<ClienteTop> clientesTop;
  final List<CapacidadeSwitch> capacidade;
}

class FaixaRede {
  FaixaRede.fromJson(Map<String, dynamic> j)
      : rede = j['rede'],
        origem = j['origem'],
        interface = j['interface'],
        tunel = j['tunel'] == true;
  final String rede;
  final String? origem, interface;
  final bool tunel;
}

class FaixaMk {
  FaixaMk.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        nome = j['nome'],
        lidoEm = j['lido_em'],
        erro = j['erro'],
        desatualizado = j['desatualizado'] == true,
        redes = [for (final r in j['redes'] ?? []) FaixaRede.fromJson(r)];
  final String id, nome;
  final String? lidoEm, erro;
  final bool desatualizado;
  final List<FaixaRede> redes;
}

class Sobreposicao {
  Sobreposicao.fromJson(Map<String, dynamic> j)
      : a = j['a'],
        redeA = j['rede_a'],
        b = j['b'],
        redeB = j['rede_b'];
  final String a, redeA, b, redeB;
}

/// Interfaces da MK para criar rede e as redes que o NodeBeat já criou nela (lidas ao vivo).
/// Aparelhos ligados a um switch (GET /equipamentos/{id}/aparelhos).
class AparelhosSwitch {
  AparelhosSwitch.fromJson(Map<String, dynamic> j)
      : lido = j['lido'] == true,
        aparelhos = [for (final a in j['aparelhos'] ?? const []) AparelhoSwitch.fromJson(Map<String, dynamic>.from(a))],
        uplinks = [for (final u in j['uplinks'] ?? const []) (porta: u['porta'] as String, n: (u['n'] as num).toInt())],
        ipsRepetidos = [for (final r in j['ips_repetidos'] ?? const []) (ip: r['ip'] as String, n: (r['macs'] as List).length)],
        portasLivres = List<String>.from(j['portas_livres'] ?? const []),
        portas = [for (final p in j['portas'] ?? const []) (nome: p['nome'] as String, estado: p['estado'] as String)],
        ipsRede = (j['ips_livres'] ?? const {})['rede'] as String?,
        ipsMotivo = (j['ips_livres'] ?? const {})['motivo'] as String?,
        ipsFaixas = [
          for (final f in (j['ips_livres'] ?? const {})['faixas'] ?? const [])
            (de: f['de'] as String, ate: f['ate'] as String, n: (f['n'] as num).toInt())
        ];
  final bool lido;
  final List<AparelhoSwitch> aparelhos;
  final List<({String porta, int n})> uplinks;
  final List<({String ip, int n})> ipsRepetidos;
  final List<String> portasLivres;
  final List<({String nome, String estado})> portas;
  final String? ipsRede, ipsMotivo;
  final List<({String de, String ate, int n})> ipsFaixas;
}

class AparelhoSwitch {
  AparelhoSwitch.fromJson(Map<String, dynamic> j)
      : mac = j['mac'] as String,
        ip = j['ip'] as String?,
        nome = j['nome'] as String?,
        fabricante = j['fabricante'] as String?,
        porta = j['porta'] as String,
        linkUp = (j['link'] as Map?)?['up'] as bool?,
        velocidade = ((j['link'] as Map?)?['velocidade'] as num?)?.toInt(),
        linkDesde = (j['link'] as Map?)?['desde'] as String?,
        vistoUltimo = j['visto_ultimo'] as String?,
        presente = j['presente'] == true,
        portaAnterior = j['porta_anterior'] as String?;
  final String mac, porta;
  final String? ip, nome, fabricante, linkDesde, vistoUltimo, portaAnterior;
  final bool? linkUp;
  final int? velocidade;
  final bool presente;
}

/// Linha de uma seção do relatório diário.
typedef ItemRelatorio = ({String? mkId, String? nome, String? quando, String detalhe});

/// Relatório diário das 8h: seções na ordem de [rotulos].
class RelatorioDiario {
  RelatorioDiario.fromJson(Map<String, dynamic> j)
      : dia = j['dia'] as String,
        desde = j['desde'] as String,
        ate = j['ate'] as String,
        geradoEm = j['gerado_em'] as String,
        manual = j['manual'] == true,
        rotulos = {for (final e in (j['rotulos'] as Map<String, dynamic>).entries) e.key: e.value as String},
        secoes = {
          for (final e in (j['secoes'] as Map<String, dynamic>).entries)
            e.key: [
              for (final x in e.value as List)
                (mkId: x['mk_id'] as String?, nome: x['nome'] as String?, quando: x['quando'] as String?,
                 detalhe: x['detalhe'] as String),
            ],
        };
  final String dia, desde, ate, geradoEm;
  final bool manual;
  final Map<String, String> rotulos;
  final Map<String, List<ItemRelatorio>> secoes;
}

/// Item da cobertura: nivel = ok | atencao | falha | desconhecido.
typedef ItemCobertura = ({String nivel, String texto});

/// Cobertura de uma MK: o que o NodeBeat está vendo dela.
class CoberturaMk {
  CoberturaMk.fromJson(Map<String, dynamic> j)
      : id = j['mk_id'] as String,
        nome = j['nome'] as String,
        pior = j['pior'] as String,
        itens = {
          for (final e in (j['itens'] as Map<String, dynamic>).entries)
            e.key: (nivel: e.value['nivel'] as String, texto: e.value['texto'] as String),
        };
  final String id, nome, pior;

  /// conexao, syslog, seguranca, rw, backup
  final Map<String, ItemCobertura> itens;
}

/// Um IP da internet que tentou entrar nas MKs, juntando todas as MKs em que bateu.
class AtacanteFrota {
  AtacanteFrota.fromJson(Map<String, dynamic> j)
      : ip = j['ip'] as String,
        pais = j['pais'] as String?,
        paisNome = j['pais_nome'] as String?,
        provedor = j['provedor'] as String?,
        mks = [for (final m in j['mks'] as List) (id: m['mk_id'] as String, nome: m['nome'] as String)],
        tentativas = (j['tentativas'] as num).toInt(),
        entrou = j['entrou'] == true,
        usuarios = [for (final u in j['usuarios'] as List? ?? const []) u as String],
        forcaBruta = j['forca_bruta'] == true,
        vias = [for (final v in j['vias'] as List? ?? const []) v as String],
        ultimo = j['ultimo'] as String,
        sede = (j['sede'] as num? ?? 0).toInt(),
        classificacao = classificacaoDe(j['classificacao']);

  final Classificacao? classificacao;
  final String ip, ultimo;
  final String? pais, paisNome, provedor;
  final List<({String id, String nome})> mks;
  final int tentativas, sede;
  final bool entrou, forcaBruta;
  final List<String> usuarios, vias;
}

/// Comportamento de um IP atacante e a ação que a pessoa deve tomar (o NodeBeat não bloqueia nada).
typedef Classificacao = ({String comportamento, String acao});

Classificacao? classificacaoDe(Object? j) =>
    j is Map ? (comportamento: j['comportamento'] as String, acao: j['acao'] as String) : null;

/// IP que o SonicWall barrou no período, com as portas que tentou e a classificação.
class Barrado {
  Barrado.fromJson(Map<String, dynamic> j)
      : ip = j['ip'] as String,
        pais = j['pais'] as String?,
        paisNome = j['pais_nome'] as String?,
        tipos = [for (final x in j['tipos'] as List) x as String],
        n = (j['n'] as num).toInt(),
        ultimo = j['ultimo'] as String,
        portas = [for (final x in j['portas'] as List) x as String],
        classificacao = classificacaoDe(j['classificacao']);

  final String ip, ultimo;
  final String? pais, paisNome;
  final List<String> tipos, portas;
  final int n;
  final Classificacao? classificacao;
}

class BackupsMk {
  BackupsMk.fromJson(Map<String, dynamic> j)
      : situacao = j['situacao'] as String?,
        motivo = j['motivo'] as String?,
        proximo = j['proximo'] as String?,
        ultimoOk = j['ultimo_ok'] as String?,
        podeAdicionarTest = j['admin_pode_adicionar_test'] == true,
        emAndamento = j['em_andamento'] == true,
        backups = [
          for (final b in j['backups'] ?? const [])
            (
              dia: b['dia'] as String,
              em: b['em'] as String,
              tamanhoBackup: ((b['tamanhos'] ?? const {})['backup'] as num? ?? 0).toInt(),
              tamanhoRsc: ((b['tamanhos'] ?? const {})['rsc'] as num? ?? 0).toInt(),
              manual: b['manual'] == true,
              referencia: b['referencia'] == true,
            )
        ];

  /// ok | falhou | sem_permissao | device_mode | sem_tunel | null (nunca rodou)
  final String? situacao, motivo, proximo, ultimoOk;
  final bool podeAdicionarTest, emAndamento;
  final List<({String dia, String em, int tamanhoBackup, int tamanhoRsc, bool manual, bool referencia})> backups;
}

class RedesMk {
  RedesMk.fromJson(Map<String, dynamic> j)
      : interfaces = [for (final i in j['interfaces'] ?? const []) (nome: i['nome'] as String, tipo: (i['tipo'] ?? '') as String, livre: i['livre'] == true)],
        criadas = [for (final c in j['criadas'] ?? const []) RedeCriada.fromJson(Map<String, dynamic>.from(c))];
  final List<({String nome, String tipo, bool livre})> interfaces;
  final List<RedeCriada> criadas;
}

class RedeCriada {
  RedeCriada.fromJson(Map<String, dynamic> j)
      : nome = j['nome'] as String,
        cidr = j['cidr'] as String?,
        interface = j['interface'] as String?,
        separada = j['separada'] == true,
        dhcp = j['dhcp'] == true;
  final String nome;

  /// null: a criação ficou pela metade (sem endereço); só dá para remover.
  final String? cidr, interface;
  final bool separada, dhcp;
}

class FaixasData {
  FaixasData.fromJson(Map<String, dynamic> j)
      : mks = [for (final m in j['mks']) FaixaMk.fromJson(m)],
        sede = List<String>.from(j['sede'] ?? []),
        sobreposicoes = [for (final s in j['sobreposicoes'] ?? []) Sobreposicao.fromJson(s)];
  final List<FaixaMk> mks;
  final List<String> sede;
  final List<Sobreposicao> sobreposicoes;
}

class IpVisto {
  IpVisto.fromJson(Map<String, dynamic> j)
      : ip = j['ip'],
        mac = j['mac'],
        hostName = j['host_name'],
        fixo = j['fixo'] == true,
        ultimoVisto = j['ultimo_visto'],
        emUso = j['em_uso'] == true;
  final String ip;
  final String? mac, hostName, ultimoVisto;
  final bool fixo, emUso;
}

/// Resposta das conferências de faixa, porta e IP: `resultado` é em_uso | livre | fora_da_faixa | sem_dados.
class Conferencia {
  Conferencia.fromJson(Map<String, dynamic> j)
      : resultado = j['resultado'],
        avisos = List<String>.from(j['avisos'] ?? []),
        faltam = List<String>.from(j['faltam'] ?? []),
        desatualizado = j['desatualizado'] == true,
        colisoes = [for (final c in j['colisoes'] ?? []) '${c['nome']} (${c['rede']})'],
        usos = List<String>.from(j['usos'] ?? []),
        visto = j['visto'] == null ? null : IpVisto.fromJson(j['visto']);
  final String resultado;
  final List<String> avisos, faltam, colisoes, usos;
  final bool desatualizado;
  final IpVisto? visto;
}

class NatRegra {
  NatRegra.fromJson(Map<String, dynamic> j)
      : protocolo = j['protocolo'],
        dstPort = j['dst_port'],
        toAddresses = j['to_addresses'],
        toPorts = j['to_ports'],
        comentario = j['comentario'],
        ativo = j['ativo'] != false,
        aberto = j['aberto'] == true;
  final String? protocolo, dstPort, toAddresses, toPorts, comentario;
  final bool ativo, aberto;
}

class Servico {
  Servico.fromJson(Map<String, dynamic> j)
      : nome = j['nome'],
        porta = j['porta'],
        ativo = j['ativo'] != false,
        aberto = j['aberto'] == true;
  final String nome;
  final Object? porta;
  final bool ativo, aberto;
}

class InventarioMk {
  InventarioMk.fromJson(Map<String, dynamic> j)
      : lidoEm = j['lido_em'],
        erro = j['erro'],
        desatualizado = j['desatualizado'] == true,
        nat = [for (final n in j['nat'] ?? []) NatRegra.fromJson(n)],
        servicos = [for (final s in j['servicos'] ?? []) Servico.fromJson(s)];
  final String? lidoEm, erro;
  final bool desatualizado;
  final List<NatRegra> nat;
  final List<Servico> servicos;
}

class MapaAparelho {
  MapaAparelho.fromJson(Map<String, dynamic> j)
      : ip = j['ip'] ?? '',
        mac = j['mac'],
        fabricante = j['fabricante'],
        nome = j['nome'],
        apelido = j['apelido'],
        vigiado = j['vigiado'] == true,
        eSwitch = j['e_switch'] == true,
        estado = j['estado'] ?? 'desconhecido',
        desde = j['desde'],
        ultimoVisto = j['ultimo_visto'],
        portaDesconhecida = j['porta_desconhecida'] == true,
        gerenciavel = j['gerenciavel'] as bool?,
        portas = [for (final p in j['portas'] ?? []) MapaPorta.fromJson(p)],
        snmpErro = j['snmp_erro'] == true,
        switchLidoEm = j['switch_lido_em'],
        dica = j['dica'],
        tipo = j['tipo'],
        tipoProvavel = j['tipo_provavel'] == true;
  final String ip, estado;
  final String? mac, fabricante, nome, apelido, desde, ultimoVisto, switchLidoEm, dica, tipo;
  final bool tipoProvavel;
  final bool vigiado, eSwitch, portaDesconhecida, snmpErro;
  final bool? gerenciavel; // null: campo ausente (não é switch nem candidato)
  final List<MapaPorta> portas; // só switch gerenciável
}

class MapaPorta {
  MapaPorta.fromJson(Map<String, dynamic> j)
      : nome = j['nome'] ?? '',
        rotulo = j['rotulo'],
        link = j['link'] ?? 'desconhecido',
        vigiados = j['vigiados'] ?? 0,
        noAr = j['no_ar'] ?? 0,
        problema = j['problema'] == true,
        causa = j['causa'],
        aparelhos = [for (final a in j['aparelhos'] ?? []) MapaAparelho.fromJson(a)];
  final String nome, link;
  final String? rotulo, causa;
  final int vigiados, noAr;
  final bool problema;
  final List<MapaAparelho> aparelhos;
}

class MapaMk {
  MapaMk.fromJson(Map<String, dynamic> j)
      : lidoEm = j['lido_em'],
        desatualizado = j['desatualizado'] == true,
        mkNoAr = j['mk_no_ar'] != false,
        portas = [for (final p in j['portas'] ?? []) MapaPorta.fromJson(p)];
  final String? lidoEm;
  final bool desatualizado, mkNoAr;
  final List<MapaPorta> portas;
}

class Eu {
  Eu.fromJson(Map<String, dynamic> j)
      : usuario = j['usuario'],
        admin = j['admin'] == true,
        tema = j['tema'],
        destaque = j['destaque'];
  final String usuario;
  final bool admin;

  /// 'claro' | 'escuro' | null (nunca escolheu).
  final String? tema;

  /// Id de [destaques] (lib/theme/destaques.dart) ou null (nunca escolheu: grafite).
  final String? destaque;
}

class Usuario {
  Usuario.fromJson(Map<String, dynamic> j)
      : usuario = j['usuario'],
        admin = j['admin'] == true,
        criadoEm = DateTime.tryParse('${j['criado_em'] ?? ''}'),
        ultimoLogin = j['ultimo_login'] as String?,
        sessoes = (j['sessoes'] as num?)?.toInt() ?? 0;
  final String usuario;
  final bool admin;
  final DateTime? criadoEm;
  final String? ultimoLogin; // ISO, null = nunca entrou
  final int sessoes;
}

/// Uma linha da trilha de auditoria do NodeBeat.
class LinhaAuditoria {
  LinhaAuditoria.fromJson(Map<String, dynamic> j)
      : em = DateTime.parse(j['em'] as String),
        usuario = j['usuario'] as String?,
        ip = j['ip'] as String?,
        acao = '${j['acao'] ?? ''}',
        ok = j['ok'] == true,
        mkId = j['mk_id'] as String?,
        mkNome = j['mk_nome'] as String?,
        detalhes = [
          for (final d in (j['detalhes'] as List? ?? const []))
            (mkId: d['mk_id'] as String?, mkNome: d['mk_nome'] as String?, texto: '${d['texto'] ?? ''}'),
        ];
  final DateTime em;
  final String? usuario, ip;
  final String? mkId, mkNome; // a MK da rota (/api/mks/{id}/...), mesmo sem detalhe
  final String acao;
  final bool ok;
  final List<({String? mkId, String? mkNome, String texto})> detalhes;
}

class ApiClient {
  ApiClient({http.Client? client, this.base = '/api'}) : _http = client ?? http.Client();
  final http.Client _http;
  final String base;

  // Relativo à origem da página: o navegador envia o cookie de sessão sozinho.
  Uri _uri(String path) => Uri.base.resolve('$base$path');

  Future<dynamic> _send(String method, String path, {Object? body, Map<int, String> erros = const {}}) async {
    final req = http.Request(method, _uri(path));
    if (body != null) {
      req.headers['content-type'] = 'application/json';
      req.body = jsonEncode(body);
    }
    final res = await http.Response.fromStream(await _http.send(req));
    if (res.statusCode >= 200 && res.statusCode < 300) {
      return res.body.isEmpty ? null : jsonDecode(utf8.decode(res.bodyBytes));
    }
    throw ApiError(erros[res.statusCode] ?? _detail(res), res.statusCode, _fields(res));
  }

  Map<String, String> _fields(http.Response res) {
    try {
      final d = jsonDecode(utf8.decode(res.bodyBytes))['detail'];
      if (d is List) return {for (final e in d) (e['loc'] as List).last.toString(): e['msg'].toString()};
    } catch (_) {}
    return const {};
  }

  String _detail(http.Response res) {
    try {
      final j = jsonDecode(utf8.decode(res.bodyBytes));
      final d = j['detail'] ?? j['detalhe'];
      if (d is String) return d;
      if (d is List) return 'Requisição inválida';
    } catch (_) {}
    return 'Erro ${res.statusCode}';
  }

  Future<void> login(String u, String p) => _send('POST', '/auth/login',
      body: {'usuario': u, 'senha': p},
      erros: {401: 'Usuário ou senha inválidos', 429: 'Muitas tentativas. Aguarde 15 minutos.'});

  Future<void> logout() => _send('POST', '/auth/logout');

  Future<Eu> me() async => Eu.fromJson(await _send('GET', '/auth/me'));

  Future<void> salvarTema(String tema) => _send('PUT', '/auth/tema', body: {'tema': tema});

  Future<void> salvarDestaque(String id) => _send('PUT', '/auth/destaque', body: {'destaque': id});

  Future<void> trocarSenha(String atual, String nova) => _send('PUT', '/auth/senha', body: {'atual': atual, 'nova': nova});

  Future<List<Usuario>> usuarios() async => [for (final j in await _send('GET', '/usuarios')) Usuario.fromJson(j)];

  Future<void> criarUsuario(String usuario, String senha, {bool admin = false}) =>
      _send('POST', '/usuarios', body: {'usuario': usuario, 'senha': senha, 'admin': admin});

  Future<void> atualizarUsuario(String u, {String? senha, bool? admin}) =>
      _send('PUT', '/usuarios/${Uri.encodeComponent(u)}', body: {'senha': ?senha, 'admin': ?admin});

  Future<void> removerUsuario(String u) => _send('DELETE', '/usuarios/${Uri.encodeComponent(u)}');
  Future<void> encerrarSessoes(String u) => _send('POST', '/usuarios/${Uri.encodeComponent(u)}/encerrar-sessoes');

  /// Filtros da auditoria em query string (a mesma da exportação `/api/auditoria.csv|pdf`).
  static Map<String, String> filtrosAuditoria({int horas = 168, String? usuario, String? mk, bool falhas = false}) =>
      {'horas': '$horas', 'usuario': ?usuario, 'mk': ?mk, if (falhas) 'falhas': 'true'};

  Future<({List<LinhaAuditoria> linhas, bool truncado})> auditoria(
      {int horas = 168, String? usuario, String? mk, bool falhas = false}) async {
    final q = Uri(queryParameters: filtrosAuditoria(horas: horas, usuario: usuario, mk: mk, falhas: falhas)).query;
    final j = await _send('GET', '/auditoria?$q');
    return (
      linhas: [for (final l in j['linhas'] as List) LinhaAuditoria.fromJson(l as Map<String, dynamic>)],
      truncado: j['truncado'] == true,
    );
  }

  Future<({List<AtacanteFrota> linhas, bool truncado, int total})> atacantesFrota({int horas = 24}) async {
    final j = await _send('GET', '/seguranca/atacantes?horas=$horas');
    return (
      linhas: [for (final l in j['linhas'] as List) AtacanteFrota.fromJson(l as Map<String, dynamic>)],
      truncado: j['truncado'] == true,
      total: (j['total'] as num? ?? 0).toInt(),
    );
  }

  /// Dias com relatório, do mais novo para o mais velho.
  Future<List<({String dia, bool manual, Map<String, int> contagens})>> relatorios() async => [
        for (final j in await _send('GET', '/relatorios') as List)
          (
            dia: j['dia'] as String,
            manual: j['manual'] == true,
            contagens: {for (final e in (j['contagens'] as Map<String, dynamic>).entries) e.key: (e.value as num).toInt()},
          ),
      ];

  Future<RelatorioDiario> relatorio(String dia) async => RelatorioDiario.fromJson(await _send('GET', '/relatorios/$dia'));

  /// Só admin: gera o de hoje com as últimas 24 h (o automático das 08:00 o substitui).
  Future<RelatorioDiario> gerarRelatorio() async => RelatorioDiario.fromJson(await _send('POST', '/relatorios/gerar'));

  /// MKs (pior primeiro) e, por item, quantas MKs estão em falha.
  Future<({List<CoberturaMk> mks, Map<String, int> resumo})> cobertura() async {
    final j = await _send('GET', '/cobertura');
    return (
      mks: [for (final m in j['mks'] as List) CoberturaMk.fromJson(m as Map<String, dynamic>)],
      resumo: {for (final e in (j['resumo'] as Map<String, dynamic>).entries) e.key: (e.value as num).toInt()},
    );
  }

  Future<StatusData> status() async => StatusData.fromJson(await _send('GET', '/status'));

  Future<MkDetail> mk(String id) async => MkDetail.fromJson(await _send('GET', '/mks/$id'));

  Future<List<Equipamento>> equipamentos({String? tipo}) async => [
        for (final j in await _send('GET', '/equipamentos${tipo == null ? '' : '?tipo=${Uri.encodeQueryComponent(tipo)}'}'))
          Equipamento.fromJson(j)
      ];

  Future<Equipamento> equipamento(String id) async => Equipamento.fromJson(await _send('GET', '/equipamentos/$id'));

  Future<String> criarEquipamento({required String tipo, required String nome, required String ip, String? local, String? community}) async =>
      (await _send('POST', '/equipamentos', body: {
        'tipo': tipo, 'nome': nome, 'ip': ip, 'local': local,
        'community': ?community,
      }))['id'];

  Future<void> atualizarEquipamento(String id, {String? nome, String? ip, String? community}) => _send('PUT', '/equipamentos/$id', body: {
        'nome': ?nome,
        'ip': ?ip,
        'community': ?community,
      });

  Future<void> apagarEquipamento(String id) => _send('DELETE', '/equipamentos/$id');

  Future<List<Firewall>> firewalls() async => [for (final j in await _send('GET', '/firewalls')) Firewall.fromJson(j)];

  Future<String> criarFirewall(String nome, String ip, {String community = ''}) async =>
      (await _send('POST', '/firewalls', body: {'nome': nome, 'ip': ip, 'community': community}))['id'];

  /// community/apiSenha vazias mantêm as atuais; removerApi apaga usuário e senha da API.
  Future<void> editarFirewall(String id,
          {required String nome, required String ip, String community = '', String apiUsuario = '', String apiSenha = '',
          int? apiPorta, bool removerApi = false}) =>
      _send('PUT', '/firewalls/$id', body: {
        'nome': nome, 'ip': ip, 'community': community, 'api_usuario': apiUsuario, 'api_senha': apiSenha,
        'api_porta': ?apiPorta, 'remover_api': removerApi,
      });

  Future<void> apagarFirewall(String id) => _send('DELETE', '/firewalls/$id');

  Future<List<Aparelho>> aparelhos(String fwId) async =>
      [for (final j in await _send('GET', '/firewalls/$fwId/aparelhos')) Aparelho.fromJson(j)];

  Future<void> apelidar(String fwId, String mac, String? apelido) =>
      _send('PUT', '/firewalls/$fwId/aparelhos/$mac', body: {'apelido': apelido});

  Future<List<EventoFw>> eventosFw(String fwId, {String? tipo, String? ip}) async {
    final q = {'tipo': ?tipo, 'ip': ?ip};
    final s = q.isEmpty ? '' : '?${Uri(queryParameters: q).query}';
    return [for (final j in await _send('GET', '/firewalls/$fwId/eventos$s')) EventoFw.fromJson(j)];
  }

  /// situacao: 'abertos' | 'encerrados'.
  Future<List<AlertaFw>> alertasFw(String fwId, {String situacao = 'abertos'}) async =>
      [for (final j in await _send('GET', '/firewalls/$fwId/alertas?situacao=$situacao')) AlertaFw.fromJson(j)];

  Future<TemposAlertas> temposAlertas(String fwId) async {
    final j = await _send('GET', '/firewalls/$fwId/alertas/tempos');
    return (
      alertas: (j['alertas'] as num).toInt(),
      abertosSemReconhecer: (j['abertos_sem_reconhecer'] as num).toInt(),
      medianaReconhecerMin: (j['mediana_reconhecer_min'] as num?)?.toInt(),
      medianaEncerrarMin: (j['mediana_encerrar_min'] as num?)?.toInt(),
    );
  }

  Future<void> reconhecerAlerta(String fwId, String alertaId) =>
      _send('POST', '/firewalls/$fwId/alertas/$alertaId/reconhecer');

  Future<void> assumirAlerta(String fwId, String alertaId, {required bool assumir}) =>
      _send('PUT', '/firewalls/$fwId/alertas/$alertaId/responsavel', body: {'assumir': assumir});

  Future<void> anotarAlerta(String fwId, String alertaId, String texto) =>
      _send('POST', '/firewalls/$fwId/alertas/$alertaId/notas', body: {'texto': texto});

  /// motivo: resolvido | falso_positivo | esperado | outro (outro exige nota).
  Future<void> encerrarAlerta(String fwId, String alertaId, String motivo, {String? nota}) =>
      _send('POST', '/firewalls/$fwId/alertas/$alertaId/encerrar', body: {'motivo': motivo, 'nota': nota});

  Future<List<Atendimento>> atendimentos() async =>
      [for (final j in await _send('GET', '/atendimentos')) Atendimento.fromJson(j)];

  Future<int> atendimentosAbertos() async => ((await _send('GET', '/atendimentos/abertos'))['total'] as num).toInt();

  /// coluna: novo | atendimento | finalizado (finalizado exige motivo e nota).
  Future<void> moverAtendimento(String origem, String id, String coluna, {String? motivo, String? nota}) =>
      _send('POST', '/atendimentos/$origem/$id/mover',
          body: {'coluna': coluna, 'motivo': ?motivo, 'nota': ?nota}, erros: {409: 'Este atendimento já foi finalizado'});

  Future<void> anotarAtendimento(String origem, String id, String texto) =>
      _send('POST', '/atendimentos/$origem/$id/notas', body: {'texto': texto});

  Future<List<Barrado>> barradosFw(String fwId, {int horas = 24}) async => [
        for (final x in (await _send('GET', '/firewalls/$fwId/barrados?horas=$horas'))['ips'] as List)
          Barrado.fromJson(x as Map<String, dynamic>),
      ];
  Future<PortasFw> portasFw(String fwId, {int horas = 24}) async =>
      PortasFw.fromJson(await _send('GET', '/firewalls/$fwId/portas?horas=$horas'));
  Future<List<OrigemPorta>> origensPorta(String fwId, String proto, int porta, {int horas = 24}) async =>
      [for (final o in await _send('GET', '/firewalls/$fwId/portas/$proto/$porta?horas=$horas')) OrigemPorta.fromJson(o)];
  Future<SaudeFw> saudeFw(String fwId) async => SaudeFw.fromJson(await _send('GET', '/firewalls/$fwId/saude'));

  Future<List<UsuarioVpn>> vpnFw(String fwId) async =>
      [for (final j in await _send('GET', '/firewalls/$fwId/vpn')) UsuarioVpn.fromJson(j)];

  Future<List<dynamic>> eventosEquipamento(String id) async => await _send('GET', '/equipamentos/$id/eventos') as List;

  Future<List<HistEvent>> historicoEquipamento(String id) async =>
      [for (final j in await _send('GET', '/equipamentos/$id/historico')) HistEvent.fromJson(j)];

  Future<String> createMk(MkInput i) async => (await _send('POST', '/mks', body: i.toJson()))['id'];

  Future<void> updateMk(String id, MkInput i) => _send('PUT', '/mks/$id', body: i.toJson());

  Future<void> deleteMk(String id) => _send('DELETE', '/mks/$id');

  Future<List<IfaceInfo>> interfaces(String id) async =>
      [for (final j in await _send('GET', '/mks/$id/interfaces')) IfaceInfo.fromJson(j)];

  Future<void> setWatched(String id, List<String> names) =>
      _send('PUT', '/mks/$id/interfaces-vigiadas', body: {'interfaces': names});

  Future<({List<PeerIpsec> peers, String via})> peers(String id) async {
    final j = await _send('GET', '/mks/$id/ipsec/peers');
    return (peers: [for (final p in j['peers']) PeerIpsec.fromJson(Map<String, dynamic>.from(p))], via: j['via'] as String);
  }

  Future<ResultadoPeer> trocarPeer(String id, String peerId, String endereco) async => ResultadoPeer.fromJson(
      await _send('PUT', '/mks/$id/ipsec/peers/${Uri.encodeComponent(peerId)}', body: {'endereco': endereco}));

  Future<List<Liberacao>> liberacoes(String id) async => [
        for (final j in (await _send('GET', '/mks/$id/portas-liberadas'))['liberacoes']) Liberacao.fromJson(Map<String, dynamic>.from(j))
      ];

  Future<ResultadoLiberar> liberarPorta(String id,
          {required String protocolo, required int portaExterna, required String ipInterno, required int portaInterna, required String descricao,
          String? soDe}) async =>
      ResultadoLiberar.fromJson(await _send('POST', '/mks/$id/portas-liberadas', body: {
        'protocolo': protocolo, 'porta_externa': portaExterna, 'ip_interno': ipInterno,
        'porta_interna': portaInterna, 'descricao': descricao, 'so_de': ?soDe,
      }));

  Future<PortasMk> portasMk(String id) async => PortasMk.fromJson(await _send('GET', '/mks/$id/portas'));

  /// bloquear | desbloquear | limitar | deslimitar; devolve o caminho usado ('tunel' ou 'publico').
  Future<String?> acaoPorta(String id, String acao, RegraPorta r, {String? ip}) async =>
      (await _send('POST', '/mks/$id/portas/acao', body: {'acao': acao, 'ids': r.ids, 'impressao': r.impressao, 'ip': ?ip}))['via']
          as String?;

  Future<void> removerLiberacao(String id, String descricao) =>
      _send('DELETE', '/mks/$id/portas-liberadas?descricao=${Uri.encodeComponent(descricao)}');

  Future<void> acceptCert(String id) => _send('POST', '/mks/$id/aceitar-certificado');

  /// Devolve o caminho usado: 'tunel' ou 'publico'.
  Future<String> reiniciar(String id) async => (await _send('POST', '/mks/$id/reiniciar'))['via'] as String;

  Future<List<HistEvent>> history(String id) async =>
      [for (final j in await _send('GET', '/mks/$id/historico')) HistEvent.fromJson(j)];

  Future<FaixasData> faixas() async => FaixasData.fromJson(await _send('GET', '/faixas'));

  Future<AparelhosSwitch> aparelhosSwitch(String id) async =>
      AparelhosSwitch.fromJson(await _send('GET', '/equipamentos/$id/aparelhos'));

  Future<BackupsMk> backupsMk(String id) async => BackupsMk.fromJson(await _send('GET', '/mks/$id/backups'));

  /// Linhas que entraram/saíram desde o dia anterior (ou desde a referência), com a seção e se é suspeita.
  Future<({String? anterior, List<({String tipo, String? secao, String texto, bool suspeita})> linhas})> mudancasBackup(
      String id, String dia, {bool referencia = false}) async {
    final j = await _send('GET', '/mks/$id/backups/$dia/mudancas${referencia ? '?contra=referencia' : ''}');
    return (
      anterior: j['anterior'] as String?,
      linhas: [
        for (final l in j['linhas'] ?? const [])
          (tipo: l['tipo'] as String, secao: l['secao'] as String?, texto: l['texto'] as String, suspeita: l['suspeita'] == true),
      ],
    );
  }

  Future<void> marcarReferencia(String id, String dia) => _send('POST', '/mks/$id/backups/$dia/referencia');

  /// Pede o backup; ele roda em segundo plano (a lista diz em_andamento até terminar).
  Future<String?> fazerBackup(String id) async => (await _send('POST', '/mks/$id/backups'))['situacao'] as String?;

  Future<void> permitirBackup(String id) => _send('POST', '/mks/$id/backups/permissao');

  String urlBackup(String id, String dia, String formato) => '$base/mks/$id/backups/$dia/$formato';

  Future<RedesMk> redesMk(String id) async => RedesMk.fromJson(await _send('GET', '/mks/$id/redes'));

  /// Devolve os avisos (ex.: a sede ainda não alcança a rede pela VPN).
  Future<List<String>> criarRede(String id,
          {required String nome, required String cidr, required String modo, required String interface, int? vlanId,
          required bool separada}) async =>
      List<String>.from((await _send('POST', '/mks/$id/redes', body: {
        'nome': nome, 'cidr': cidr, 'modo': modo, 'interface': interface, 'vlan_id': vlanId, 'separada': separada,
      }))['avisos'] ?? const []);

  Future<void> removerRede(String id, String nome) => _send('DELETE', '/mks/$id/redes/${Uri.encodeComponent(nome)}');

  Future<void> separarRede(String id, String nome, bool separada) =>
      _send('PUT', '/mks/$id/redes/${Uri.encodeComponent(nome)}/separada', body: {'separada': separada});

  Future<Conferencia> conferirFaixa(String cidr) async =>
      Conferencia.fromJson(await _send('GET', '/faixas/conferir?cidr=${Uri.encodeQueryComponent(cidr)}'));


  Future<PrepararMkInfo> prepararMk() async => PrepararMkInfo.fromJson(await _send('GET', '/preparar-mk'));

  Future<InventarioMk> inventario(String id) async => InventarioMk.fromJson(await _send('GET', '/mks/$id/inventario'));

  Future<InventarioMk> atualizarInventario(String id) async =>
      InventarioMk.fromJson(await _send('POST', '/mks/$id/inventario/atualizar'));

  Future<Conferencia> conferirPorta(String id, int porta, String protocolo) async =>
      Conferencia.fromJson(await _send('GET', '/mks/$id/portas/conferir?porta=$porta&protocolo=$protocolo'));

  Future<List<IpVisto>> ips(String id) async =>
      [for (final j in await _send('GET', '/mks/$id/ips')) IpVisto.fromJson(j)];

  Future<Conferencia> conferirIp(String id, String ip) async =>
      Conferencia.fromJson(await _send('GET', '/mks/$id/ips/conferir?ip=${Uri.encodeQueryComponent(ip)}'));

  Future<EventosPagina> eventos(String id,
      {List<String> tipos = const [], DateTime? desde, DateTime? ate, String? q, int limite = 200}) async {
    final query = [
      for (final t in tipos) 'tipo=${Uri.encodeQueryComponent(t)}',
      if (desde != null) 'desde=${Uri.encodeQueryComponent(desde.toUtc().toIso8601String())}',
      if (ate != null) 'ate=${Uri.encodeQueryComponent(ate.toUtc().toIso8601String())}',
      if (q != null && q.isNotEmpty) 'q=${Uri.encodeQueryComponent(q)}',
      'limite=$limite',
    ].join('&');
    return EventosPagina.fromJson(await _send('GET', '/mks/$id/eventos?$query'));
  }

  Future<PainelEventos> painelEventos(String periodo, {String? mkId}) async {
    final query = 'periodo=${Uri.encodeQueryComponent(periodo)}${mkId == null ? '' : '&mk=${Uri.encodeQueryComponent(mkId)}'}';
    return PainelEventos.fromJson(await _send('GET', '/eventos/painel?$query'));
  }

  Future<FeedAtaques> ataques({String? desde}) async => FeedAtaques.fromJson(await _send(
      'GET', '/eventos/ataques${desde == null ? '' : '?desde=${Uri.encodeQueryComponent(desde)}'}'));

  // TV pública (sem login): campos fechados, sem usuário
  /// [base]: '/tv' (MKs) ou '/tv/sonicwall' (Sede), mesmo formato.
  Future<FeedAtaques> ataquesTv({String? desde, String base = '/tv'}) async => FeedAtaques.fromJson(await _send(
      'GET', '$base/ataques${desde == null ? '' : '?desde=${Uri.encodeQueryComponent(desde)}'}'));

  Future<BlocoPainel> topsTv({String base = '/tv'}) async => BlocoPainel.fromJson(await _send('GET', '$base/tops'));

  Future<EventosSwitches> eventosSwitches(String periodo) async =>
      EventosSwitches.fromJson(await _send('GET', '/eventos/switches?periodo=${Uri.encodeQueryComponent(periodo)}'));

  /// 409 "já entrou pelo Winbox" só passa com [confirmarWinbox] (depois de o usuário confirmar).
  Future<BloqueioResultado> bloquear(String mkId, List<String> ips, {bool confirmarWinbox = false}) async =>
      BloqueioResultado.fromJson(await _send('POST', '/mks/$mkId/bloqueios', body: {'ips': ips, 'confirmar_winbox': confirmarWinbox}));

  Future<List<SegurancaResumo>> listaSeguranca() async =>
      [for (final j in await _send('GET', '/seguranca')) SegurancaResumo.fromJson(j)];

  Future<SegurancaMk> seguranca(String id) async => SegurancaMk.fromJson(await _send('GET', '/mks/$id/seguranca'));

  /// Por dia (SP): quantas MKs estavam invadidas, expostas, ok ou sem leitura.
  Future<List<({String dia, int invadida, int exposta, int ok, int semLeitura})>> evolucaoSeguranca({int dias = 30}) async => [
        for (final d in (await _send('GET', '/seguranca/evolucao?dias=$dias'))['dias'] as List)
          (
            dia: '${d['dia']}',
            invadida: (d['invadida'] as num).toInt(),
            exposta: (d['exposta'] as num).toInt(),
            ok: (d['ok'] as num).toInt(),
            semLeitura: (d['sem_leitura'] as num).toInt(),
          ),
      ];

  /// Mudanças de estado/achados de uma MK, da mais nova para a mais velha.
  Future<List<({DateTime em, String estado, List<String> entraram, List<String> sairam})>> linhaDoTempo(String id) async => [
        for (final l in await _send('GET', '/mks/$id/seguranca/linha-do-tempo') as List)
          (
            em: DateTime.parse(l['em'] as String),
            estado: '${l['estado']}',
            entraram: _textos(l['entraram']),
            sairam: _textos(l['sairam']),
          ),
      ];

  Future<List<SegurancaResumo>> verificarSeguranca({String? mkId}) async =>
      [for (final j in await _send('POST', '/seguranca/verificar', body: {'mk_id': mkId})) SegurancaResumo.fromJson(j)];

  Future<void> desbloquear(String id, String ip) => _send('DELETE', '/mks/$id/bloqueios/${Uri.encodeComponent(ip)}');

  // a chave tem "|", ":" e "/": sempre codificada
  /// Devolve o `revert` da rede de segurança: "desarmado", "pendente" ou null.
  Future<String?> aplicarCorrecao(String id, String chave) async =>
      (await _send('POST', '/mks/$id/correcoes/${Uri.encodeComponent(chave)}'))['revert'] as String?;

  Future<void> desfazerCorrecao(String id, String chave) => _send('DELETE', '/mks/$id/correcoes/${Uri.encodeComponent(chave)}');

  Future<Limpeza> limparInvasao(String id, List<String> chaves) async =>
      Limpeza.fromJson(await _send('POST', '/mks/$id/limpar', body: {'chaves': chaves}));

  Future<void> marcarNosso(String id, String tipo, String alvo, bool nosso) =>
      _send('PUT', '/mks/$id/conhecidos', body: {'tipo': tipo, 'alvo': alvo, 'nosso': nosso});

  Future<void> esquecerIp(String id, String ip) => _send('DELETE', '/mks/$id/ips/$ip');

  Future<MapaMk> mapa(String id, {String? q, bool soProblema = false}) async {
    final query = [
      if (q != null && q.isNotEmpty) 'q=${Uri.encodeQueryComponent(q)}',
      if (soProblema) 'so_problema=true',
    ].join('&');
    return MapaMk.fromJson(await _send('GET', '/mks/$id/mapa${query.isEmpty ? '' : '?$query'}'));
  }

  /// Só os campos informados vão no corpo (ausente = não mexe).
  Future<void> editarAparelho(String id, String ip, {String? apelido, bool? vigiar, bool? eSwitch}) =>
      _send('PUT', '/mks/$id/mapa/aparelhos/${Uri.encodeComponent(ip)}', body: {
        'apelido': ?apelido,
        'vigiar': ?vigiar,
        'e_switch': ?eSwitch,
      });

  Future<void> rotularPorta(String id, String porta, String? rotulo) =>
      _send('PUT', '/mks/$id/mapa/rotulo-porta', body: {'porta': porta, 'rotulo': rotulo});
}
