import gzip

from nodebeat import geoip


def _fixture(tmp_path):
    f = tmp_path / "f.csv.gz"
    with gzip.open(f, "wt") as g:
        g.write("16777216,16777471,AU\n")  # 1.0.0.0-1.0.0.255
    p = tmp_path / "p.csv"
    p.write_text("cc,nome,lat,lon\nAU,Austrália,-27,133\n", encoding="utf-8")
    geoip.carregar(f, p)


def test_pais_por_faixa(tmp_path):
    _fixture(tmp_path)
    assert geoip.pais("1.0.0.0").cc == "AU"
    assert geoip.pais("1.0.0.255").cc == "AU"
    assert geoip.pais("1.0.1.0") is None


def test_pais_desconhecido(tmp_path):
    _fixture(tmp_path)
    assert geoip.pais("2001:db8::1") is None
    assert geoip.pais("lixo") is None
    assert geoip.pais("10.0.0.1") is None


def test_pais_tem_centroide(tmp_path):
    _fixture(tmp_path)
    p = geoip.pais("1.0.0.1")
    assert (p.nome, p.lat, p.lon) == ("Austrália", -27.0, 133.0)


def test_dados_reais_carregam():
    geoip._dados = None  # descarta fixture de outros testes
    assert geoip.pais("8.8.8.8").cc == "US"


def _asn(tmp_path, *linhas):
    f = tmp_path / "asn.csv.gz"
    with gzip.open(f, "wt", encoding="utf-8") as g:
        g.write("".join(linhas))
    geoip.carregar_asn(f)


def test_provedor_por_faixa(tmp_path):
    _asn(tmp_path, '3221225472,3221225727,"Exemplo Net Telecom"\n')  # 192.0.0.0-192.0.0.255
    assert geoip.provedor("192.0.0.7") == "Exemplo Net Telecom"
    assert geoip.provedor("192.0.1.0") is None
    assert geoip.provedor("lixo") is None
    assert geoip.provedor("") is None


def test_provedor_sem_sufixo_societario(tmp_path):
    _asn(tmp_path, '1,1,"HYPER NET TELECOMUNICACOES LTDA ME"\n', '2,2,"Lizitec Telecomunicações Eireli"\n',
         '3,3,"TELEFÔNICA BRASIL S.A"\n', '4,4,"ALTA REDE TELECOM LTDA - EPP"\n', '5,5,"Rede X LTDA-ME"\n')
    assert [geoip.provedor(f"0.0.0.{i}") for i in range(1, 6)] == [
        "HYPER NET TELECOMUNICACOES", "Lizitec Telecomunicações", "TELEFÔNICA BRASIL", "ALTA REDE TELECOM", "Rede X"]


def test_asn_real_carrega():
    geoip._asn = None
    assert geoip.provedor("152.234.64.1") == "TELEFÔNICA BRASIL"  # faixa da operadora, não de cliente
