"""O mesmo imóvel em dois portais aparece uma vez só."""
import pytest

from agente.config import SITES, SITES_PADRAO
from agente.duplicados import mesmo_imovel, unificar
from agente.ui.cards import card_html
from test_ocultar_vistos import anuncio, buscar

A = {"url": "https://loft.com.br/imovel/a/x1", "fonte": "Loft", "preco": 900_000, "area": 80, "quartos": 2, "vagas": 1,
     "endereco": "R. Dr. Virgílio de Carvalho Pinto", "score": 10}
B = {**A, "url": "https://www.pilarhomes.com.br/imovel/P1/x", "fonte": "Pilar Homes", "preco": 920_000, "area": 81,
     "endereco": "Rua Doutor Virgílio de Carvalho Pinto, 100", "foto": "https://x.com/a.jpg", "score": 9}


def test_padrao_com_pilar_e_sem_zap():
    assert "Pilar Homes" in SITES_PADRAO and "ZAP Imóveis" not in SITES_PADRAO
    assert "ZAP Imóveis" in SITES and set(SITES_PADRAO) <= set(SITES)


def test_mantem_o_mais_completo_e_guarda_a_melhor_nota():
    mantidos, repetidos = unificar([dict(A), dict(B)])
    assert [m["fonte"] for m in mantidos] == ["Pilar Homes"] and len(repetidos) == 1
    assert mantidos[0]["tambem_em"] == ["Loft"] and mantidos[0]["score"] == 10
    h = card_html({**mantidos[0], "titulo": "Apartamento"}, "comprar")
    assert "também em Loft" in h and 'class="logo"' in h


@pytest.mark.parametrize("muda", [{"endereco": "Rua Oscar Freire"}, {"endereco": ""}, {"area": 90}, {"preco": 1_100_000},
                                  {"quartos": 3}, {"vagas": 2}, {"preco": None}])
def test_na_duvida_mostra_os_dois(muda):
    assert not mesmo_imovel(A, {**B, **muda})


def test_numeros_diferentes_e_outra_unidade_do_mesmo_portal():
    assert not mesmo_imovel({**A, "endereco": "Rua X, 10"}, {**B, "endereco": "Rua X, 20"})
    outra = {**A, "url": "https://loft.com.br/imovel/a/x2"}
    assert mesmo_imovel(A, outra) and not mesmo_imovel(A, {**outra, "preco": 910_000})


@pytest.mark.parametrize("onde", ["resultado", "cart", "descartados"])
def test_na_busca(monkeypatch, onde):
    import test_ocultar_vistos as t

    def com_rua(i):  # 101 e 102 são o mesmo imóvel em portais diferentes; os demais, outros
        igual = i in (101, 102)
        return {**anuncio(i), "endereco": "Rua Capri" if igual else f"Rua {i}",
                "fonte": "Loft" if i == 102 else "QuintoAndar"}
    monkeypatch.setattr(t, "anuncio", com_rua)
    if onde == "resultado":
        s = buscar(monkeypatch, range(101, 113))
        assert sum(o["url"] in (t.QA.format(101), t.QA.format(102)) for o in s["cands"]) == 1
    else:  # salvo/descartado em um portal: a cópia do outro também não volta
        visto = {**com_rua(101), "area_m2": 80}
        s = buscar(monkeypatch, range(102, 113), **{onde: [visto]})
        assert t.QA.format(102) not in {o["url"] for o in s["cands"]}
        assert "Não repeti 1" in s["reply"]
