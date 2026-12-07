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


@pytest.mark.xfail(strict=True, reason="collect_page aborta no 1º erro HTTP em vez de tentar a página sem filtro de tipo")
def test_pagina_filtrada_404_tenta_sem_filtro(monkeypatch):
    pedidas = []

    def get(url):
        pedidas.append(url)
        return R(404) if url.endswith("/apartamento") else R(200, f"<html><body>{ANUNCIOS}</body></html>", url)

    monkeypatch.setattr(app, "http_get", get)
    itens, onde = app.collect_page("QuintoAndar", app.PAGE_COLLECTORS_DEFAULT["QuintoAndar"], ctx(), "alugar")
    assert len(itens) == 6 and "sem filtro" in onde


@pytest.mark.xfail(strict=True, reason="'captcha' no <head> (script do reCAPTCHA) é lido como página anti-robô")
def test_script_recaptcha_nao_e_bloqueio(monkeypatch):
    html = ('<html><head><script src="https://www.google.com/recaptcha/api.js"></script></head>'
            f"<body>{ANUNCIOS}</body></html>")
    monkeypatch.setattr(app, "http_get", lambda url: R(200, html, url))
    itens, _ = app.collect_page("QuintoAndar", app.PAGE_COLLECTORS_DEFAULT["QuintoAndar"], ctx(), "alugar")
    assert len(itens) == 6


@pytest.mark.xfail(strict=True, reason="paginação da API glue usa from=len(anúncios aceitos): repete páginas")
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
