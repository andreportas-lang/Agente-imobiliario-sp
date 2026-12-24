"""Nova busca não repete imóveis do carrinho nem os descartados."""
import json
import re
from pathlib import Path

import pytest

from agente import persistencia as P
from agente.busca import grafo
from agente.busca.coleta import extract_listings
from agente.busca.filtros import chave_anuncio
from agente.infra import CACHE

QA = "https://www.quintoandar.com.br/imovel/{}/comprar/apartamento-2-quartos-pinheiros-sao-paulo"


@pytest.fixture(autouse=True)
def sem_cache():
    CACHE.clear()


@pytest.mark.parametrize("a, b", [
    # o preço faz parte do endereço no Viva Real; o ZAP usa o mesmo código
    ("https://www.vivareal.com.br/imovel/casa-2-quartos-171m2-venda-RS1580000-id-2923280115/",
     "https://www.vivareal.com.br/imovel/casa-2-quartos-171m2-venda-RS1490000-id-2923280115/?source=ranking"),
    ("https://www.vivareal.com.br/imovel/casa-2-quartos-171m2-venda-RS1580000-id-2923280115/",
     "https://www.zapimoveis.com.br/imovel/venda-casa-2-quartos-sao-paulo-sp-171m2-id-2923280115/"),
    ("https://www.chavesnamao.com.br/imovel/apartamento-45m2-RS850000/id-47213205/",
     "https://chavesnamao.com.br/imovel/apartamento-45m2-RS800000/id-47213205"),
    (QA.format(895641852), "https://www.quintoandar.com.br/imovel/895641852/comprar"),
    ("https://www.loft.com.br/imovel/apartamento-rua-x-92m2/mk2243c1?tipoTransacao=venda",
     "https://loft.com.br/imovel/apartamento-rua-x-reformado/mk2243c1"),
])
def test_mesmo_anuncio(a, b):
    assert chave_anuncio(a) == chave_anuncio(b)


def test_anuncios_diferentes():
    urls = [QA.format(1), QA.format(2), "https://www.loft.com.br/imovel/apartamento-rua-x-92m2/mk2243c1",
            "https://www.loft.com.br/imovel/apartamento-rua-x-92m2/pl2wbgw7", "https://www.chavesnamao.com.br/imovel/a/id-2/",
            "https://www.vivareal.com.br/imovel/a-id-2/", "https://x.com.br/detalhe?imovel=1", "https://x.com.br/detalhe?imovel=2"]
    assert len({chave_anuncio(u) for u in urls}) == len(urls)


def test_chave_nos_portais_reais():
    """Uma chave por código de anúncio (o QuintoAndar lista o mesmo código com duas URLs diferentes)."""
    pasta = Path(__file__).parent / "fixtures" / "portais"
    for f, base, codigo in (("loft_comprar_0", "https://www.loft.com.br", r"/([^/?]+)(?:\?|$)"),
                            ("quintoandar_comprar_0", "https://www.quintoandar.com.br", r"/imovel/(\d+)"),
                            ("chaves-na-mao_comprar_0", "https://www.chavesnamao.com.br", r"/id-(\d+)")):
        urls = {i["url"] for i in extract_listings((pasta / f"{f}.html").read_text(), base, "comprar", f)}
        codigos = {re.search(codigo, u).group(1) for u in urls}
        assert len(codigos) > 10 and len({chave_anuncio(u) for u in urls}) == len(codigos)


def anuncio(i):
    return {"url": QA.format(i), "fonte": "QuintoAndar", "titulo": f"Apartamento {i}", "trecho": "apartamento em Pinheiros",
            "preco": 900_000, "area": 80, "quartos": 2, "vagas": 1, "cidade_item": "São Paulo", "bairro_item": "Pinheiros"}


def buscar(monkeypatch, ids, cart=(), descartados=(), **extra):
    """Roda o grafo inteiro com portal e IA simulados; a IA escolhe os 3 primeiros candidatos."""
    monkeypatch.setattr(grafo, "run_collectors", lambda p, sites, cfg: ([anuncio(i) for i in ids], [], 0))
    prompts = []

    def llm(s, no, system, user, **k):
        prompts.append((no, user))
        if no == "extract":
            return json.dumps({"intent": "busca", "bairro": "Pinheiros", "valor_max": 1_000_000, "area_m2": 70,
                               "finalidade": "comprar", "tipo": "apartamento"})
        return json.dumps({"opcoes": [{"id": i, "aderencia": 90, "motivo": "ok"} for i in range(3)]})
    monkeypatch.setattr(grafo, "llm", llm)
    s = {"user_msg": "busca", "history": [], "profile": {}, "top3": [], "cart": list(cart), "descartados": list(descartados),
         "provider": "OpenAI", "model": "m", "cidade_default": "São Paulo", "sites": ["QuintoAndar"], "attempt": 0,
         "native_fb": False, "native_used": False, "engines": [], "allow_unverified": False, "coll_cfg": {"on": True},
         "raw": {}, "dropped": [], "cands": [], "queries": [], "search_log": [], "llm_log": [], "trace": [], "errors": [],
         "reply": "", "intent": "", "missing": [], **extra}
    grafo.build_graph().run(s)
    assert not s["errors"], s["errors"]
    return s


def test_nova_busca_nao_repete(monkeypatch):
    ids = range(101, 113)
    s1 = buscar(monkeypatch, ids)
    a, b, c = s1["top3"]
    assert "Não repeti" not in s1["reply"]
    # a é guardado, b descartado, c ignorado: só c pode voltar
    s2 = buscar(monkeypatch, ids, cart=[a], descartados=[{**b, "url": b["url"] + "?utm=x"}])
    urls = {o["url"] for o in s2["top3"]} | {x["url"] for x in s2["cands"]}
    assert len(s2["top3"]) == 3 and a["url"] not in urls and b["url"] not in urls and c["url"] in urls
    assert "Não repeti 1 que já está nos seus salvos e 1 que você descartou" in s2["reply"]


def test_sem_novas_opcoes_continua_nas_outras_fontes(monkeypatch):
    vistos = [{"url": QA.format(i)} for i in range(101, 111)]
    s = buscar(monkeypatch, range(101, 111), descartados=vistos)
    assert s["top3"] == [] and s["direct_ok"] == 0
    assert "search" in [t["nó"] for t in s["trace"]]
    assert "10 que você descartou" in s["reply"]


def test_busca_nativa_evita_e_filtra(monkeypatch):
    visto, novo = QA.format(101), QA.format(202)
    enviados = []

    def llm_web(s, no, system, user, domains):
        enviados.append(user)
        return json.dumps({"anuncios": [{"url": u, "titulo": "Apartamento Pinheiros São Paulo", "preco": 900_000, "area_m2": 80}
                                        for u in (visto, novo)]})
    monkeypatch.setattr(grafo, "llm_web", llm_web)
    monkeypatch.setattr(grafo, "fetch_meta", lambda u: {"vivo": True, "status": 200, "final_url": u})
    s = buscar(monkeypatch, [], descartados=[{"url": visto}], native_fb=True)
    assert visto in enviados[0]
    assert [o["url"] for o in s["top3"]] == [novo]


def test_descarta_apos_redirecionamento(monkeypatch):
    visto = QA.format(101)
    curto = "https://www.quintoandar.com.br/imovel/999"
    monkeypatch.setattr(grafo, "llm_web", lambda *a: json.dumps({"anuncios": [
        {"url": curto, "titulo": "Apartamento Pinheiros São Paulo", "preco": 900_000, "area_m2": 80}]}))
    monkeypatch.setattr(grafo, "fetch_meta", lambda u: {"vivo": True, "status": 200, "final_url": visto})
    s = buscar(monkeypatch, [], cart=[{"url": visto}], native_fb=True)
    assert s["top3"] == []


def test_interface_descartar_e_restaurar(tmp_path):
    from streamlit.testing.v1 import AppTest
    P.reset(path=tmp_path / "t.db")
    try:
        top3 = [{"url": QA.format(i), "titulo": f"Apartamento {i}", "fonte": "QuintoAndar", "preco": 900_000, "area_m2": 80}
                for i in (101, 102)]
        P.messages_add([{"role": "user", "content": "oi"}])
        P.search_add("oi", {"bairro": "Pinheiros", "finalidade": "comprar"}, top3)
        P.cart_save(top3[:1])
        at = AppTest.from_file(str(Path(__file__).parent.parent / "app.py"), default_timeout=60).run()
        assert not at.exception
        k = P.cart_key(top3[0]["url"])
        at.button(key=f"desc_{k}").click().run()
        assert not at.exception
        assert P.cart_load() == [] and [d["url"] for d in P.discard_load()] == [top3[0]["url"]]
        chaves = {b.key for b in at.button}
        assert f"desc_{k}" not in chaves and f"desc_{P.cart_key(top3[1]['url'])}" in chaves
        at.button(key=f"rest_{k}").click().run()
        assert not at.exception
        assert P.discard_load() == [] and f"desc_{k}" in {b.key for b in at.button}
    finally:
        P.reset()
