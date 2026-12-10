"""O ranking não pode deixar um único portal ocupar todas as vagas quando os scores empatam."""
from collections import Counter

from agente.busca.grafo import diversify


def _c(fonte, i, score=12):
    return {"url": f"https://{fonte}/{i}", "fonte": fonte, "score": score}


def test_empate_alterna_portais():
    cands = [_c("QuintoAndar", i) for i in range(2)] + [_c("Loft", i) for i in range(38)] \
        + [_c("Viva Real", i) for i in range(40)] + [_c("ZAP", i) for i in range(40)]
    top = diversify(cands)[:20]
    n = Counter(c["fonte"] for c in top)
    assert n == {"QuintoAndar": 2, "Loft": 6, "Viva Real": 6, "ZAP": 6}


def test_score_maior_vem_primeiro():
    cands = [_c("Loft", 1, 12), _c("ZAP", 1, 9), _c("Loft", 2, 12), _c("ZAP", 2, 15)]
    assert [c["score"] for c in diversify(cands)] == [15, 12, 12, 9]


def test_mantem_ordem_dentro_do_portal():
    cands = [_c("Loft", i) for i in range(3)] + [_c("ZAP", i) for i in range(3)]
    out = diversify(cands)
    assert [c["url"] for c in out if c["fonte"] == "Loft"] == [f"https://Loft/{i}" for i in range(3)]
    assert [c["fonte"] for c in out[:4]] == ["Loft", "ZAP", "Loft", "ZAP"]
