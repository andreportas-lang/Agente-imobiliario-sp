"""Problemas encontrados lendo os coletores, reproduzidos sem rede.

Marcados xfail(strict): o teste passa a "XPASS" (e falha a suíte) quando o bug for corrigido,
lembrando de tirar a marca.
"""
import json

import curl_cffi.requests as creq
import pytest

from coletores import CASOS, app

ANUNCIOS = "".join(
    f'<a href="/imovel/{900000 + i}/alugar">Apartamento {60 + i} m² · R$ {4000 + i}</a>' for i in range(6))


class R:
    def __init__(self, status, text="", url="https://www.quintoandar.com.br/x"):
        self.status_code, self.text, self.url = status, text, url

    def json(self):
        return json.loads(self.text)


def ctx(fin="alugar"):
    return app.coll_ctx(dict(CASOS[fin]))


def test_pagina_filtrada_404_tenta_sem_filtro(monkeypatch):
    pedidas = []

    def get(url):
        pedidas.append(url)
        return R(404) if url.endswith("/apartamento") else R(200, f"<html><body>{ANUNCIOS}</body></html>", url)

    monkeypatch.setattr(app, "http_get", get)
    itens, onde = app.collect_page("QuintoAndar", app.PAGE_COLLECTORS_DEFAULT["QuintoAndar"], ctx(), "alugar")
    assert len(itens) == 6 and "sem filtro" in onde


def test_script_recaptcha_nao_e_bloqueio(monkeypatch):
    html = ('<html><head><script src="https://www.google.com/recaptcha/api.js"></script></head>'
            f"<body>{ANUNCIOS}</body></html>")
    monkeypatch.setattr(app, "http_get", lambda url: R(200, html, url))
    itens, _ = app.collect_page("QuintoAndar", app.PAGE_COLLECTORS_DEFAULT["QuintoAndar"], ctx(), "alugar")
    assert len(itens) == 6


def test_glue_paginacao_avanca_pelo_tamanho_da_pagina(monkeypatch):
    froms = []

    def linha(i, valido=True):
        L = {"id": str(i), "usableAreas": [70], "pricingInfos": [{"businessType": "RENTAL", "price": "5000"}],
             "unitTypes": ["APARTMENT"], "address": {"neighborhood": "Pinheiros", "city": "São Paulo"}}
        if not valido:
            L["pricingInfos"], L["usableAreas"] = [], []
        return {"listing": L, "link": {"href": f"/imovel/apto-{i}-id-{i}/"}}

    def get(url, params=None, **kw):
        f = params["from"]
        froms.append(f)
        rows = [linha(f + k, valido=k % 2 == 0) for k in range(24)] if f < 72 else []
        return R(200, json.dumps({"search": {"result": {"listings": rows}}}), url)

    monkeypatch.setattr(creq, "get", get)
    app.collect_glue("Viva Real", ctx(), "alugar")
    assert froms == [0, 24, 48]


def test_loft_pede_pagina_ja_filtrada_por_preco_e_area():
    url = app.PAGE_COLLECTORS_DEFAULT["Loft"].format_map(ctx())
    assert "precoMax=6600" in url and "areaMin=50" in url  # 6000 + 10% de tolerância; 60 - 10 m²


def test_find_vagas_em_texto():
    assert app.find_vagas("3 quartos, 2 vagas") == 2
    assert app.find_vagas("Apartamento com uma vaga") == 1
    assert app.find_vagas("4 SUÍTES E 4 VAGAS") == 4
    assert app.find_vagas("sem garagem") is None


@pytest.mark.parametrize("site", ["Viva Real", "ZAP Imóveis"])
def test_glue_le_vagas(site, monkeypatch):
    L = {"id": "1", "usableAreas": [70], "pricingInfos": [{"businessType": "RENTAL", "price": "5000"}],
         "unitTypes": ["APARTMENT"], "parkingSpaces": [2], "address": {"neighborhood": "Pinheiros", "city": "São Paulo"}}
    row = {"listing": L, "link": {"href": "/imovel/apto-1-id-1/"}}
    monkeypatch.setattr(creq, "get", lambda url, params=None, **kw: R(200, json.dumps(
        {"search": {"result": {"listings": [row] if params["from"] == 0 else []}}}), url))
    itens, _ = app.collect_glue(site, ctx(), "alugar")
    assert itens[0]["vagas"] == 2


def test_quintoandar_json_le_vagas():
    html = ('<script id="__NEXT_DATA__" type="application/json">{"h":[{"id":123456,"rent":4000,"area":60,'
            '"parkingSpots":1,"bedrooms":2}]}</script>')
    itens = app.extract_listings(html, "https://www.quintoandar.com.br/", "alugar", "QuintoAndar")
    assert itens and itens[0]["vagas"] == 1


PILAR = __import__("pathlib").Path(__file__).parent / "fixtures" / "pilar"


def test_pilar_le_payload_nuxt_com_vagas():
    html = (PILAR / "comprar_pagina1.html").read_text(encoding="utf-8")
    itens = app.extract_listings(html, "https://www.pilarhomes.com.br/", "comprar", "Pilar Homes")
    assert len(itens) == 12
    assert all(i["preco"] and i["quartos"] for i in itens)
    assert sum(1 for i in itens if i["area"]) >= 10 and sum(1 for i in itens if i["vagas"] is not None) >= 10


def test_pilar_pagina_varias_paginas(monkeypatch):
    paginas = {1: "comprar_pagina1.html", 2: "comprar_pagina2.html"}
    pedidas = []

    def get(url):
        pedidas.append(url)
        n = int(url.split("page=")[1]) if "page=" in url else 1
        return R(200, (PILAR / paginas[n]).read_text(encoding="utf-8") if n in paginas else "<html></html>", url)

    monkeypatch.setattr(app, "http_get", get)
    itens, _ = app.collect_page("Pilar Homes", app.PAGE_COLLECTORS_DEFAULT["Pilar Homes"], ctx("comprar"), "comprar")
    assert len(itens) == 24 and len({i["url"] for i in itens}) == 24
    assert any("page=2" in u for u in pedidas)


def test_pilar_ignora_anuncio_de_venda_em_busca_de_aluguel():
    html = (PILAR / "comprar_pagina1.html").read_text(encoding="utf-8")
    assert app.extract_listings(html, "https://www.pilarhomes.com.br/", "alugar", "Pilar Homes") == []
