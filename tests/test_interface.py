"""Cartões, fotos dos anúncios e páginas da interface."""
import json
from pathlib import Path

import pytest

from agente import persistencia as P
from agente.busca import coleta, grafo
from agente.seguranca import foto_segura
from agente.ui.cards import card_html, melhores, salvo_html, selos

RAIZ = Path(__file__).parent.parent
FIX = RAIZ / "tests" / "fixtures"


@pytest.mark.parametrize("site,arquivo,base,host", [
    ("Loft", "portais/loft_comprar_0.html", "https://loft.com.br/venda", "content.loft.com.br"),
    ("QuintoAndar", "portais/quintoandar_comprar_0.html", "https://www.quintoandar.com.br/comprar", "www.quintoandar.com.br"),
    ("Chaves na Mão", "portais/chaves-na-mao_comprar_0.html", "https://www.chavesnamao.com.br/x/", "www.chavesnamao.com.br"),
    ("Pilar Homes", "pilar/comprar_pagina1.html", "https://www.pilarhomes.com.br/venda", "amazonaws.com")])
def test_foto_das_paginas_reais(site, arquivo, base, host):
    itens = coleta.extract_listings((FIX / arquivo).read_text(encoding="utf-8"), base, "comprar", site)
    fotos = [i["foto"] for i in itens if i["foto"]]
    assert len(fotos) >= 0.8 * len(itens) and all(host in f for f in fotos)
    assert len(set(fotos)) >= len(fotos) / 2  # cada anúncio com a sua (o QuintoAndar repete anúncios em duas URLs)


def test_foto_da_api_glue():
    dados = json.loads((FIX / "portais/zap-imoveis_comprar_0.json").read_text(encoding="utf-8"))
    row = dados["search"]["result"]["listings"][0]
    foto = coleta._foto({"medias": [{"type": "VIDEO", "url": "https://youtu.be/x"}] + row["medias"]}, "https://www.zapimoveis.com.br")
    assert row["medias"][0]["id"] in foto and "{" not in foto and "dimension=614x460" in foto


def test_foto_do_quintoandar_com_e_sem_caminho():
    med = "https://www.quintoandar.com.br/img/med/original1.jpg"
    for v in ("original1.jpg", "https://www.quintoandar.com.br/img/sml/original1.jpg", med):
        assert coleta._foto({"image": v}, "https://www.quintoandar.com.br/comprar/imovel/x") == med


def test_foto_segura():
    assert foto_segura("https://x.com/a.jpg")
    for ruim in ("http://x.com/a.jpg", "javascript:alert(1)", "data:image/png;base64,AA", 'https://x.com/a.jpg" onerror="x',
                 "https://x.com/images/open-graph.jpg", None):
        assert foto_segura(ruim) == ""


def test_foto_vem_do_portal_e_nao_da_ia(monkeypatch):
    monkeypatch.setattr(grafo, "llm", lambda *a, **k: json.dumps({"opcoes": [
        {"id": 0, "aderencia": 90, "motivo": "ok", "foto": "https://mal.example/x.png"}]}))
    cand = {"url": "https://www.quintoandar.com.br/imovel/1", "fonte": "QuintoAndar", "titulo": "Apartamento", "trecho": "",
            "preco": 900_000, "area": 80, "verificado": True}
    s = {"profile": {"bairro": "Pinheiros", "cidade": "São Paulo", "valor_max": 1_000_000, "area_m2": 80,
                     "finalidade": "comprar"}, "cands": [cand]}
    grafo.n_select(s)
    assert s["top3"][0]["foto"] == ""


def test_selos_e_melhores():
    a = {"preco": 1_480_000, "area_m2": 92}
    b = {"preco": 1_290_000, "area_m2": 84}
    c = {"preco": 1_550_000, "area_m2": 95}
    assert selos([a, b, c]) == ["Mais aderente", "Menor preço", "Maior área"]
    assert selos([a, {"preco": None, "area_m2": 95}]) == ["Mais aderente", "Maior área"]  # sem preço, não compara preço
    assert selos([]) == []
    assert melhores([a, b, c]) == {"preco": 1_290_000, "area_m2": 95, "m2": 15357}
    assert melhores([a]) == {}


def test_cartoes_com_dados_incompletos():
    o = {"titulo": "Casa", "fonte": "Loft", "url": "https://loft.com.br/imovel/x"}
    h = card_html(o, "comprar")
    assert "Valor não informado" in h and "Sem foto" in h and "<img src=\"http" not in h
    assert "/mês" in card_html({**o, "preco": 4500}, "alugar")
    assert salvo_html(o, {}).count("<dt>") == 8


def test_paginas_com_e_sem_dados(tmp_path):
    from streamlit.testing.v1 import AppTest
    P.reset(path=tmp_path / "t.db")
    try:
        at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60).run()
        assert not at.exception and at.title[0].value == "Que imóvel você procura?"
        o = {"url": "https://www.quintoandar.com.br/imovel/101", "titulo": "Apartamento", "fonte": "QuintoAndar",
             "preco": 900_000, "area_m2": 80, "foto": "https://www.quintoandar.com.br/img/med/1.jpg"}
        P.messages_add([{"role": "user", "content": "oi"}])
        P.search_add("oi", {"bairro": "Pinheiros", "finalidade": "comprar"}, [o])
        at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60).run()
        assert not at.exception and "1 imóvel para comprar" in at.title[0].value
        k = P.cart_key(o["url"])
        at.button(key=f"salvar_{k}").click().run()
        salvo = P.cart_load()[0]
        assert not at.exception and salvo["foto"] == o["foto"] and salvo["finalidade"] == "comprar"
        at.button(key=f"salvar_{k}").click().run()
        assert P.cart_load() == []
    finally:
        P.reset()


@pytest.mark.parametrize("senha,pagina", [("", "Buscar"), ("x", "Entrar")])
def test_logo_e_titulo_da_aba(tmp_path, monkeypatch, senha, pagina):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    chamadas = []
    monkeypatch.setattr(st, "set_page_config", lambda **k: chamadas.append(k))
    monkeypatch.setenv("APP_PASSWORD", senha)
    P.reset(path=tmp_path / "t.db")
    try:
        at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60).run()
        assert not at.exception and any('class="logo-' in m.value for m in at.markdown)
        assert [c["page_title"] for c in chamadas] == [f"{pagina} · Agente Imobiliário"]
        assert Path(chamadas[0]["page_icon"]).read_bytes().startswith(b"\x89PNG")
    finally:
        P.reset()
