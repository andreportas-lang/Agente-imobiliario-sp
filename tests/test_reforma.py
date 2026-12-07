from datetime import date

from agente import reforma as rf


def test_idade_por_ano_e_por_anos():
    assert rf.find_age("Prédio construído em 1990, ótimo", today=date(2026, 1, 1)) == 36
    assert rf.find_age('{"yearBuilt": "2020"}', today=date(2026, 1, 1)) == 6
    assert rf.find_age("apartamento com 12 anos de construção") == 12
    assert rf.find_age("3 quartos, 2 vagas") is None


def test_classifica_precisa_reforma():
    c = rf.classify_heuristic("Apartamento antigo, precisa de reforma, piso de taco original", idade=45)
    assert c["nivel"] == 3 and c["recomendado"] == "completo" and c["confianca"] == "alta"


def test_classifica_reformado():
    c = rf.classify_heuristic("Totalmente reformado, pronto para morar, porcelanato e planejados", idade=30)
    assert c["nivel"] <= 1


def test_a_ser_reformado_nao_conta_como_reformado():
    c = rf.classify_heuristic("Imóvel a ser reformado", idade=None)
    assert c["nivel"] >= 2


def test_sem_sinais_baixa_confianca():
    c = rf.classify_heuristic("Apartamento 2 quartos", idade=None)
    assert c["confianca"] == "baixa" and c["nivel"] in (1, 2)


def test_pacotes_custos_e_prazo():
    ps = rf.packages(70, "Médio", 1.0, nivel=2)
    by = {p["chave"]: p for p in ps}
    assert by["medio"]["recomendado"] and not by["leve"]["recomendado"]
    assert by["leve"]["total"] < by["medio"]["total"] < by["completo"]["total"]
    assert by["medio"]["total"] == 1150 * 70
    assert by["leve"]["semanas"] < by["medio"]["semanas"] < by["completo"]["semanas"]
    alto = {p["chave"]: p for p in rf.packages(70, "Alto")}
    assert alto["medio"]["total"] == by["medio"]["total"] * 1.5


def test_extract_details():
    html = ('<meta property="og:description" content="Apto reformado com vista">'
            '<meta property="og:image" content="https://img.x/1.jpg">'
            '<script type="application/ld+json">{"@type":"Apartment","description":"Construído em 2001",'
            '"image":["https://img.x/1.jpg","https://img.x/2.jpg"]}</script><p>Sala ampla</p>')
    d = rf.extract_details(html)
    assert d["fotos"] == ["https://img.x/1.jpg", "https://img.x/2.jpg"]
    assert "reformado" in d["descricao"] and d["idade"] == date.today().year - 2001


def test_parse_llm():
    c = rf.parse_llm('ok {"nivel": 3, "confianca": "media", "motivos": ["banheiro original"], "itens": ["elétrica"]}')
    assert c["nivel"] == 3 and c["confianca"] == "média" and c["recomendado"] == "completo"
