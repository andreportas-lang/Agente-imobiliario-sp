"""Locais de referência no ranking, nomes sem código e perguntas de refinamento."""
from pathlib import Path

from agente import proximidade as px
from agente import ranking as rk
from agente.busca.coleta import extract_listings, listing_from_dict
from agente.sugestoes import sugestoes
from agente.titulos import LIXO_RE, find_endereco, titulo_limpo

FIX = Path(__file__).parent / "fixtures" / "portais"
P = {"bairro": "Pinheiros", "cidade": "São Paulo", "finalidade": "comprar", "valor_max": 1_000_000, "area_m2": 60}


def test_loft_sem_codigo_no_nome():
    for fin in ("comprar", "alugar"):
        itens = extract_listings((FIX / f"loft_{fin}_0.html").read_text(encoding="utf-8"), "https://loft.com.br", fin, "Loft")
        assert len(itens) >= 30
        assert not [i["titulo"] for i in itens if LIXO_RE.search(i["titulo"]) or i["url"].split("/")[-1][:8] in i["titulo"]]
        assert sum(bool(i["endereco"]) for i in itens) > len(itens) * 0.9
        assert sum(bool(i["quartos"]) for i in itens) > len(itens) * 0.8


def test_titulo_limpo():
    assert titulo_limpo({"titulo": "Apartamento 3 dorms em Pinheiros - Ref: AP1234"}) == "Apartamento 3 dorms em Pinheiros"
    assert titulo_limpo({"titulo": "Casa de vila no Butantã (Cód. 9981)"}) == "Casa de vila no Butantã"
    assert titulo_limpo({"titulo": "Studio mobiliado | AXS1906"}) == "Studio mobiliado"
    ruim = {"titulo": "true mk2243c1 0 false listings undefined", "area_m2": 92, "tipo_detectado": "apartamento",
            "endereco": "R. Henrique Schaumann", "bairro": "Pinheiros"}
    assert titulo_limpo(ruim) == "Apartamento 92 m² · R. Henrique Schaumann, Pinheiros"
    for bom in ("Apartamento com 2 quartos, 58m² em Pinheiros", "Cobertura de 120 m2 (2 suítes)", "Rua Capote Valente, Pinheiros"):
        assert titulo_limpo({"titulo": bom}) == bom


def test_find_endereco():
    assert find_endereco("Apartamento R$ 1.280.000 R. Dr. Melo Alves, Pinheiros Área 92 m²") == "R. Dr. Melo Alves"
    assert find_endereco("Apartamento na Rua Oscar Freire com 3 quartos") == "Rua Oscar Freire"
    assert find_endereco("Kitnet na Avenida Eusébio Matoso, 654, Pinheiros") == "Avenida Eusébio Matoso, 654"
    assert find_endereco("Apartamento reformado") == ""


def test_coordenada_e_endereco_do_portal():
    it = listing_from_dict({"url": "/imovel/x-id-123456", "price": 500000, "usableAreas": [60],
                            "address": {"street": "Rua A", "streetNumber": "10", "neighborhood": "Pinheiros",
                                        "point": {"approximateLat": -23.56, "approximateLon": -46.69}}},
                           "https://www.zapimoveis.com.br", "comprar", "ZAP Imóveis")
    assert it["endereco"] == "Rua A, 10" and it["coord"] == (-23.56, -46.69)


def test_mais_perto_das_referencias_pontua_mais(monkeypatch):
    mapa = {"Estação Faria Lima": (-23.5672, -46.6938), "Rua Perto": (-23.5680, -46.6940), "Rua Longe": (-23.60, -46.66)}
    monkeypatch.setattr(px, "geocodificar", lambda q: next((v for k, v in mapa.items() if q.startswith(k)), None))
    perto = {"titulo": "Apto", "trecho": "", "endereco": "Rua Perto", "score": 10}
    longe = {"titulo": "Apto", "trecho": "", "endereco": "Rua Longe", "score": 10}
    cita = {"titulo": "Apto a 200 m do metrô Faria Lima", "trecho": "", "score": 10}
    estado = {}
    px.aplicar([perto, longe, cita], {**P, "referencias": ["metrô Faria Lima"]}, estado)
    assert perto["score"] == 14 and longe["score"] == 10 and cita["score"] == 13
    assert perto["proximidade"][0]["texto"] == "90 m de metrô Faria Lima"
    assert estado["refs_nao_localizadas"] == []


def test_sem_mapa_usa_so_o_texto(monkeypatch):
    def falha(q):
        raise RuntimeError("bloqueado")
    monkeypatch.setattr(px, "geocodificar", falha)
    c = {"titulo": "Apto perto do Parque Ibirapuera", "trecho": "", "score": 5}
    estado = {}
    px.aplicar([c], {**P, "referencias": ["Parque Ibirapuera"]}, estado)
    assert c["score"] == 8 and "bloqueado" in estado["geo_erro"]


def test_pronto_para_morar_e_idade():
    velho = {"titulo": "Apartamento", "trecho": "imóvel antigo, precisa de reforma, prédio com 40 anos", "area": 60}
    assert rk.estado_pontos(dict(velho), {**P, "reforma": "nao", "idade_max": 10})[0] < rk.estado_pontos(dict(velho), P)[0]
    assert not rk.aceita_reforma({"reforma": "nao"}, "não aceito reforma")


def test_perguntas():
    qs = sugestoes(P, cart=[{"url": "x"}], top3=[{}])
    assert len(qs) == 3 and "carrinho" in qs[0]["pergunta"]
    depois = sugestoes({**P, "reforma": "sim", "idade_max": 10, "referencias": ["x"], "vagas": 1, "quartos": 2}, [], [{}])
    assert depois == [] and sugestoes({}, [], []) == []
