"""Estado do imóvel e similaridade com o carrinho no ranking (pesos documentados em agente/ranking.py)."""
from agente import ranking as rk
from agente.busca.grafo import diversify

P = {"bairro": "Pinheiros", "cidade": "São Paulo", "finalidade": "comprar", "valor_max": 1_000_000, "area_m2": 60}


def _c(fonte="Loft", i=1, **kw):
    return {"url": f"https://{fonte}/{i}", "fonte": fonte, "titulo": "Apartamento", "trecho": "", "preco": 900_000,
            "area": 60, "quartos": 2, **kw}


def test_estado_bom_pontua_mais_que_precisa_reforma():
    novo = _c(trecho="apartamento reformado, impecavel, nunca habitado")
    velho = _c(trecho="imovel antigo, estado original, precisa de reforma")
    assert rk.estado_pontos(novo, P)[0] > 0
    assert rk.estado_pontos(velho, P)[0] < 0


def test_sem_pistas_nao_pune():
    c = _c(trecho="apartamento 2 quartos")
    assert rk.estado_pontos(c, P)[0] == 0


def test_idade_alta_penaliza():
    c = _c(trecho="prédio construído em 1970 com original")
    pts, _ = rk.estado_pontos(c, P)
    assert pts < 0 and c["estado"]["idade"] is not None


def test_aceita_reforma_neutraliza_estado():
    velho = _c(trecho="imovel antigo, estado original, precisa de reforma")
    barato = _c(preco=500_000, trecho="imovel antigo, estado original, precisa de reforma")
    assert rk.estado_pontos(barato, {**P, "extras": "aceita reforma"})[0] == 0
    assert rk.estado_pontos(velho, P, "pode ser para reformar")[1].startswith("estado neutro")


def test_estoura_teto_com_reforma():
    c = _c(preco=990_000, trecho="imovel antigo, estado original, precisa de reforma")
    pts, motivo = rk.estado_pontos(c, P)
    assert c["reforma_estimada"] > 10_000 and "teto" in motivo
    assert pts == rk.PONTOS_ESTADO[3] + rk.PENALIDADE_ESTOURO


def test_similaridade_igual_e_diferente():
    cart = [{"url": "x", "preco": 900_000, "area_m2": 60, "quartos": 2, "bairro": "Pinheiros", "finalidade": "comprar"}]
    igual = _c(bairro="Pinheiros")
    longe = _c(preco=2_000_000, area=150, quartos=4, bairro="Moema")
    assert rk.similaridade(igual, cart)[0] > 0.95
    assert rk.similaridade(longe, cart)[0] < 0.1
    assert rk.similaridade_pontos(igual, cart)[0] == rk.PONTOS_SIM_MAX


def test_carrinho_de_outra_finalidade_ou_vazio_ignorado():
    cart = [{"url": "x", "preco": 4000, "area_m2": 60, "finalidade": "alugar"}]
    assert rk.similaridade(_c(), cart, "comprar") == (0.0, None)
    assert rk.similaridade(_c(), [], "comprar") == (0.0, None)


def test_proprio_item_do_carrinho_nao_conta():
    c = _c()
    assert rk.similaridade(c, [{"url": c["url"], "preco": c["preco"], "area_m2": 60}])[1] is None


def test_bairro_de_item_antigo_vem_da_busca():
    item = {"url": "x", "preco": 900_000, "area_m2": 60, "busca": "Pinheiros/São Paulo · comprar"}
    assert rk.similaridade(_c(bairro="Pinheiros"), [item])[0] > 0.95


def test_empate_continua_alternando_portais():
    cart = [{"url": "x", "preco": 900_000, "area_m2": 60, "quartos": 2, "finalidade": "comprar"}]
    cands = []
    for f in ("Loft", "ZAP"):
        for i in range(3):
            c = _c(f, i)
            c["score"] = 10 + rk.pontos_extras(c, P, cart)
            cands.append(c)
    assert [c["fonte"] for c in diversify(cands)[:4]] == ["Loft", "ZAP", "Loft", "ZAP"]


def test_parecido_com_carrinho_sobe_no_ranking():
    cart = [{"url": "x", "preco": 900_000, "area_m2": 60, "quartos": 2, "bairro": "Pinheiros", "finalidade": "comprar"}]
    a, b = _c("Loft", 1, bairro="Pinheiros"), _c("ZAP", 1, preco=700_000, area=40, quartos=1, bairro="Lapa")
    for c in (a, b):
        c["score"] = 10 + rk.pontos_extras(c, P, cart)
    assert [c["fonte"] for c in diversify([b, a])] == ["Loft", "ZAP"]
