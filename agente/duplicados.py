"""
O mesmo imóvel anunciado mais de uma vez (em geral, em portais diferentes) — código puro.

Só trata como igual quando os dados sustentam: mesma rua, área e preço aproximados e quartos/vagas sem divergência.
Na dúvida (sem rua, área ou preço), os dois aparecem: repetir um anúncio é melhor que esconder outro imóvel.
"""
import re

from agente.busca.filtros import chave_anuncio, main_tipo, norm
from agente.titulos import find_endereco

AREA_TOL_M2, AREA_TOL = 2, 0.03   # vale o maior: portais arredondam a área de formas diferentes
PRECO_TOL = 0.05
PREFIXOS = {"r", "rua", "av", "avenida", "al", "alameda", "praca", "pc", "pca", "travessa", "estrada", "largo"}
ABREVIADOS = {"dr": "doutor", "dra": "doutora", "prof": "professor", "des": "desembargador", "cel": "coronel",
              "dep": "deputado", "sen": "senador", "eng": "engenheiro", "pe": "padre", "cap": "capitao"}


def _rua(c):
    """(nome da rua normalizado, número) a partir do endereço do anúncio; ("", "") se não houver."""
    texto = c.get("endereco") or find_endereco(f"{c.get('titulo', '')}. {c.get('trecho', '')}")
    partes = str(texto or "").split(",")
    palavras = [p for p in norm(partes[0]).split("-") if p]
    if palavras and palavras[0] in PREFIXOS:
        palavras = palavras[1:]
    numero = re.match(r"\s*(\d+)", partes[1]) if len(partes) > 1 else None
    return "-".join(ABREVIADOS.get(p, p) for p in palavras), numero.group(1) if numero else ""


def _area(c):
    return c.get("area") or c.get("area_m2")


def _tipo(c):
    t = c.get("tipo_detectado") or main_tipo(set(c.get("tipos") or []))
    return {"cobertura": "apartamento", "sobrado": "casa", "casa de vila": "casa", "casa de condomínio": "casa"}.get(t, t)


def _diverge(a, b):
    return a is not None and b is not None and a != "" and b != "" and a != b


def mesmo_imovel(a, b):
    """True se os dois anúncios descrevem o mesmo imóvel."""
    if a.get("url") and b.get("url") and chave_anuncio(a["url"]) == chave_anuncio(b["url"]):
        return True
    if _diverge(a.get("finalidade"), b.get("finalidade")) or _diverge(_tipo(a), _tipo(b)):
        return False
    aa, ab, pa, pb = _area(a), _area(b), a.get("preco"), b.get("preco")
    if not (aa and ab and pa and pb):
        return False
    (rua_a, num_a), (rua_b, num_b) = _rua(a), _rua(b)
    if not rua_a or rua_a != rua_b or _diverge(num_a, num_b):
        return False
    qa, qb = a.get("quartos"), b.get("quartos")
    if _diverge(qa, qb) or _diverge(a.get("vagas"), b.get("vagas")):
        return False
    if a.get("fonte") == b.get("fonte"):  # no mesmo portal costuma ser outra unidade do prédio: exige tudo igual
        return aa == ab and pa == pb and bool(qa) and qa == qb
    return abs(aa - ab) <= max(AREA_TOL_M2, AREA_TOL * max(aa, ab)) and abs(pa - pb) <= PRECO_TOL * max(pa, pb)


def _preferencia(c):
    """Qual anúncio manter: no ar, com foto, mais completo, mais barato e, por fim, melhor no ranking."""
    completos = sum(bool(x) for x in (c.get("quartos"), c.get("vagas") is not None, _rua(c)[1], c.get("endereco")))
    return (not c.get("verificado"), not c.get("foto"), -completos, c.get("preco") or float("inf"), -c.get("score", 0))


def unificar(cands):
    """(mantidos, repetidos). Em cada mantido, `tambem_em` lista os outros portais que anunciam o mesmo imóvel.
    O mantido herda a melhor nota do grupo, para não perder posição no ranking."""
    mantidos, repetidos = [], []
    for c in sorted(cands, key=_preferencia):
        igual = next((m for m in mantidos if mesmo_imovel(m, c)), None)
        if igual is None:
            mantidos.append(c)
            continue
        repetidos.append((c, igual))
        igual["score"] = max(igual.get("score", 0), c.get("score", 0))
        fontes = {*igual.get("tambem_em", []), *c.get("tambem_em", []), c.get("fonte")} - {igual.get("fonte"), None}
        igual["tambem_em"] = sorted(fontes)
    ids = {id(m) for m in mantidos}
    return [c for c in cands if id(c) in ids], repetidos
