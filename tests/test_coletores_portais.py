"""Coletores diretos contra páginas REAIS gravadas dos portais (tests/fixtures/portais/).

Grave/atualize as páginas com `python tests/capturar_paginas.py`. Sem gravação, o teste do portal é pulado.
Testes ao vivo (rede de verdade): `COLETORES_AO_VIVO=1 pytest -m ao_vivo`.
"""
import json
import os
import re
from urllib.parse import urlparse

import curl_cffi.requests as creq
import pytest

from coletores import CASOS, FAIXA_PRECO, FIXTURES, GLUE, PAGINAS, app, slug

COMERCIAL = re.compile(r"predio|galpao|sala|conjunto|loja|barracao|comercial")
COMBOS = [(s, f) for s in PAGINAS + GLUE for f in CASOS]


class Resp:
    def __init__(self, c):
        self.status_code, self.url = c["status"], c["final_url"]
        self.text = (FIXTURES / c["arquivo"]).read_text(encoding="utf-8")
        self.content = self.text.encode()
        self.headers = {"content-type": c.get("content_type", "")}

    def json(self):
        return json.loads(self.text)


def manifesto(site, fin):
    arq = FIXTURES / f"{slug(site)}_{fin}.json"
    if not arq.exists():
        pytest.skip(f"sem página gravada de {site} ({fin}); rode tests/capturar_paginas.py")
    return json.loads(arq.read_text(encoding="utf-8"))


@pytest.fixture
def replay(monkeypatch):
    """Faz http_get / curl_cffi.get devolverem as respostas gravadas, pela URL (+ parâmetros)."""
    def instala(m):
        fila = {}
        for c in m["chamadas"]:
            fila.setdefault((c["url"], json.dumps(c["params"], sort_keys=True)), []).append(c)

        def pega(url, params=None):
            k = (url, json.dumps(params, sort_keys=True))
            if not fila.get(k):
                raise AssertionError(f"chamada não gravada: {url} {params}")
            return Resp(fila[k].pop(0))

        monkeypatch.setattr(app, "http_get", lambda url: pega(url))
        monkeypatch.setattr(creq, "get", lambda url, params=None, **kw: pega(url, params))
    return instala


def roda(site, fin):
    ctx = app.coll_ctx(dict(CASOS[fin]))
    if site in GLUE:
        return app.collect_glue(site, ctx, fin)[0]
    return app.collect_page(site, app.PAGE_COLLECTORS_DEFAULT[site], ctx, fin)[0]


def confere(site, fin, itens):
    dom = app.SITES[site]
    assert len(itens) >= 5, f"{site}: só {len(itens)} anúncios extraídos"
    urls = [i["url"] for i in itens]
    assert len(set(urls)) == len(urls), "anúncios duplicados"
    for i in itens:
        assert urlparse(i["url"]).netloc.endswith(dom), i["url"]
        assert app.is_listing_url(i["url"]), f"não é URL de anúncio: {i['url']}"
        assert i["area"] is None or 10 <= i["area"] <= 5000
    lo, hi = FAIXA_PRECO[fin]
    comerciais = [i for i in itens if COMERCIAL.search(app.norm(urlparse(i["url"]).path + " " + i["titulo"]))]
    # comerciais (galpão, prédio...) são descartados depois, em app.py:481; aqui só não entram na checagem de preço
    itens = [i for i in itens if i not in comerciais]
    precos = [i["preco"] for i in itens if i["preco"]]
    assert len(precos) >= 0.7 * len(itens), f"{site}: só {len(precos)}/{len(itens)} com preço"
    fora = [p for p in precos if not lo <= p <= hi]
    assert not fora, f"{site}: preços fora da faixa de {fin} (aluguel lido como venda ou vice-versa?): {fora[:5]}"


def _com_xfail(site, motivo):
    return pytest.param(site, marks=pytest.mark.xfail(strict=True, reason=motivo)) if motivo else site


AREA_XFAIL = {"Chaves na Mão": "coletor não lê a área (ela está no título e na URL: '...-45m2-RS...')"}


@pytest.mark.parametrize("fin", list(CASOS))
@pytest.mark.parametrize("site", [_com_xfail(s, AREA_XFAIL.get(s)) for s in PAGINAS + GLUE])
def test_area_preenchida_com_pagina_real(site, fin, replay):
    m = manifesto(site, fin)
    replay(m)
    itens = roda(site, fin)
    assert sum(1 for i in itens if i["area"]) >= 0.5 * len(itens), f"{site}: poucos anúncios com área"


@pytest.mark.parametrize("site,fin", COMBOS)
def test_coletor_com_pagina_real(site, fin, replay):
    m = manifesto(site, fin)
    if m["chamadas"] and all(c["status"] in (403, 429, 503) for c in m["chamadas"]):
        pytest.xfail(f"{site} bloqueou a captura (HTTP {m['chamadas'][0]['status']}); grave de outro IP")
    replay(m)
    confere(site, fin, roda(site, fin))


@pytest.mark.ao_vivo
@pytest.mark.skipif(not os.environ.get("COLETORES_AO_VIVO"), reason="defina COLETORES_AO_VIVO=1 para ir à rede")
@pytest.mark.parametrize("site,fin", COMBOS)
def test_coletor_ao_vivo(site, fin):
    confere(site, fin, roda(site, fin))
