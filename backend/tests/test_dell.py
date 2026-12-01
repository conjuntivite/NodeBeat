from datetime import UTC, datetime

from nodebeat import dell
from nodebeat.unifi import GRUPOS

AGORA = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)
CAB = b"<190> Dec  2 04:12:04 192.168.1.196-1 "


def ev(linha: bytes):
    return dell.evento(linha, "eq:d1", AGORA)


def test_login_com_usuario_e_ip():
    d = ev(CAB + b"CLI_WEB[emWeb]: cmd_logger_api.c(260) 391865 %% [CLI:admin:192.168.1.109] User has successfully logged in\x00")
    assert d["mk_id"] == "eq:d1" and d["origem"] == "dell" and d["recebido_em"] == AGORA
    assert d["tipo"] == "login" and d["campos"]["usuario"] == "admin" and d["campos"]["ip"] == "192.168.1.109"
    assert d["mensagem"] == "admin entrou de 192.168.1.109"


def test_logout():
    d = ev(CAB + b"CLI_WEB[emWeb]: cmd_logger_api.c(260) 391867 %% [CLI:admin:192.168.1.109] User has logged out\x00")
    assert d["tipo"] == "logout" and d["mensagem"] == "admin saiu (192.168.1.109)"


def test_falha_de_login_sem_ip():
    d = ev(b"<190> Dec  2 04:12:22 192.168.1.196-1 USER_MGR[tRpcsrv.01001]: user_mgr.c(1811) 391868 %% "
           b"User admin Failed to login because of authentication failures\x00")
    assert d["tipo"] == "login_falha" and d["campos"]["usuario"] == "admin" and d["severidade"] == "medium"
    assert d["mensagem"] == "Falha de login do usuário admin"


def test_comando_vira_mudanca_admin():
    d = ev(CAB + b"CLI_WEB[emWeb]: cmd_logger_api.c(260) 391857 %% [CLI:admin:192.168.1.109] Copy file running-config to startup-config\x00")
    assert d["tipo"] == "mudanca_admin" and d["mensagem"] == "admin executou: Copy file running-config to startup-config"


def test_link_down_e_up_com_porta():
    d = ev(b"<189> Dec  2 04:20:00 192.168.1.196-1 TRAPMGR[trapTask]: traputil.c(721) 391920 %% Link Down: Gi1/0/5\x00")
    assert d["tipo"] == "cliente_desconectou" and d["campos"]["porta"] == 5 and d["mensagem"] == "Gi1/0/5 sem link"
    d = ev(b"<189> Dec  2 04:20:09 192.168.1.196-1 TRAPMGR[trapTask]: traputil.c(721) 391921 %% Link Up: Gi1/0/5\x00")
    assert d["tipo"] == "cliente_conectou" and d["campos"]["porta"] == 5 and d["mensagem"] == "Gi1/0/5 com link"


def test_ruido_e_duplicados_sao_descartados():
    for linha in [
        b"TRAPMGR[trapTask]: traputil.c(721) 391866 %% Session 0 of type 3 started for user admin connected from 192.168.1.109.\x00",
        b"TRAPMGR[tRpcsrv.01001]: traputil.c(763) 391869 %% Failed User Login with User ID: admin\x00",
        b"CLI_WEB[emWeb]: cmd_logger_api.c(260) 391913 %% [CLI:admin:192.168.1.109] User admin logged in to enable mode.\x00",
        b"TRAPMGR[trapTask]: traputil.c(721) 391859 %% 'startup-config' has changed.\x00",
        b"OpEN[tRpcsrv.01001]: openapi_logging.c(1294) 391904 %% SUPPORT-ASSIST: Unable to resolve hostname: 'stor.g3.ph.dell.com'.\x00",
        b"DNS_CLI[dnsTask]: dns_client_txrx.c(723) 391900 %% DNS Client: Failed to send query packet.\x00",
        b"SSHD[sshdEvTask]: sshd_control.c(496) 391850 %% sshdEventKeyGenerateSet success, event=3\n\x00",
        b"General[procLOG]: procmgr.c(832) 391853 %% Application Started (opensshd, ID = 8, PID = 3521\x00",
    ]:
        assert ev(CAB + linha) is None, linha


def test_desconhecido_so_fica_se_for_grave():
    assert ev(b"<190> Dec  2 04:00:00 h-1 X[t]: x.c(1) 1 %% algo informativo\x00") is None
    d = ev(b"<187> Dec  2 04:00:00 h-1 X[t]: x.c(1) 1 %% Fan 2 failed\x00")
    assert d["tipo"] == "outro" and d["severidade"] == "high" and d["mensagem"] == "Fan 2 failed"


def test_sem_cabecalho_nao_quebra():
    assert ev(b"lixo qualquer") is None
    assert ev(b"") is None


def test_tipos_novos_tem_grupo():
    assert GRUPOS["login"] == GRUPOS["logout"] == "mudancas" and GRUPOS["login_falha"] == "alertas"


def test_porta_24_real():
    t = b"<189> Dec  2 04:24:40 192.168.1.196-1 TRAPMGR[trapTask]: traputil.c(721) 391925 %% "
    assert ev(t + b"Link Down: Gi1/0/24\x00")["campos"]["porta"] == 24
    assert ev(t + b"Link Up: Gi1/0/24\x00")["mensagem"] == "Gi1/0/24 com link"
    assert ev(t + b"Link on Gi1/0/24 is failed\x00") is None  # cópia do Link Down
    assert ev(t + b"Gi1/0/24 is transitioned from the Forwarding state to the Blocking state in instance 0\x00") is None
