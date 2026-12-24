"""
Ranqueamento — código puro (sem Streamlit), usado pelo nó `rank` do grafo.

Além dos pontos de "qualidade do dado" do grafo (bairro, preço, área, tipo, portal), soma dois critérios:

1. ESTADO DO IMÓVEL (`estado_pontos`): usa a heurística do módulo de reforma (palavras do anúncio + idade do prédio)
   para estimar o nível 0..3 (novo .. precisa de reforma) e o custo da reforma recomendada.
       nível 0 (novo/reformado) +2 · nível 1 (bom) +1 · nível 2 (regular) 0 · nível 3 (precisa de reforma) -2
   - Confiança "baixa" (anúncio sem idade e sem nenhuma pista no texto) vale 0: não pune quem só não descreveu.
   - Quem quer pronto para morar: -2 a mais nos níveis 2 e 3. Idade máxima informada: +1 dentro, -3 acima.
   - Se o usuário disse que aceita reformar ("aceita reforma", "para reformar"...), o estado não tira nem dá pontos.
   - Compra: se preço + reforma recomendada (custo de referência SP 2026) passar do valor máximo, -2.
     O imóvel cabe no bolso no anúncio, mas não depois da obra.

2. SIMILARIDADE COM O CARRINHO (`similaridade`): compara o anúncio com cada imóvel guardado no carrinho (mesma
   finalidade) e fica com o mais parecido. Pesos dentro da similaridade:
       preço 30% · área 25% · bairro 20% · quartos 15% · tipo 10%
   Preço e área: 100% iguais e cai até 0 quando um é 1,5x o outro (escala logarítmica, então 20% mais caro e
   20% mais barato pesam igual). Quartos: igual 100%, 1 de diferença 50%. Bairro e tipo: igual ou não.
   Só compara o que os dois têm; precisa de preço ou área em comum. A nota 0..1 vira 0..4 pontos.

Os pontos são inteiros de propósito: empates continuam acontecendo e o `diversify` do grafo segue alternando os
portais neles.
"""
import math
import re

from agente import reforma as rf
from agente.busca.filtros import main_tipo

PONTOS_ESTADO = {0: 2, 1: 1, 2: 0, 3: -2}
PENALIDADE_ESTOURO = -2
IDADE_DENTRO, IDADE_ACIMA = 1, -3   # quando o usuário informa a idade máxima do prédio
PESOS_SIM = {"preco": 0.30, "area": 0.25, "bairro": 0.20, "quartos": 0.15, "tipo": 0.10}
RAZAO_ZERO = 1.5   # preço/área 1,5x maior (ou menor) = similaridade 0 nesse item
PONTOS_SIM_MAX = 4

ACEITA_REFORMA = ("aceita reforma", "aceito reforma", "aceita reformar", "aceito reformar", "para reformar",
                  "pra reformar", "precisa de reforma", "precisando de reforma", "a reformar", "quero reformar",
                  "posso reformar", "nao me importo com reforma", "topa reforma", "topo reforma")


def _norm(t):
    return rf._norm(t)


def aceita_reforma(profile, user_msg=""):
    if profile.get("reforma") in ("sim", "nao"):  # resposta explícita vale mais que as palavras da mensagem
        return profile["reforma"] == "sim"
    t = _norm(f"{profile.get('extras') or ''} {user_msg or ''}")
    return any(k in t for k in ACEITA_REFORMA)


def avaliar_estado(c):
    """Classifica o estado do anúncio pelo texto disponível (título, trecho, idade). Guarda em c['estado']."""
    texto = f"{c.get('titulo', '')} {c.get('trecho', '')}"
    idade = c.get("idade")
    if idade is None:
        idade = rf.find_age(texto)
    cls = rf.classify_heuristic(texto, idade)
    c["estado"] = {"nivel": cls["nivel"], "estado": cls["estado"], "confianca": cls["confianca"],
                   "motivos": cls["motivos"], "idade": idade}
    return c["estado"]


def custo_reforma(c, nivel):
    """Custo de referência (R$) da reforma recomendada para o nível, ou 0 se não precisa / sem área."""
    chave = rf.RECOMENDA.get(nivel)
    area = c.get("area")
    if not chave or not area:
        return 0
    return rf.PACOTES[chave]["m2"][1] * area


def estado_pontos(c, profile, user_msg=""):
    """(pontos, explicação) do estado do imóvel. Também grava c['estado'] e c['reforma_estimada']."""
    est = avaliar_estado(c)
    nivel, conf = est["nivel"], est["confianca"]
    motivos = []
    pts = 0
    if aceita_reforma(profile, user_msg):
        motivos.append("estado neutro: você aceita reformar")
    elif conf == "baixa":
        motivos.append("estado desconhecido")
    else:
        pts = PONTOS_ESTADO[nivel]
        motivos.append(f"estado {est['estado'].lower()} ({pts:+d})")
    if profile.get("reforma") == "nao" and nivel >= 2 and conf != "baixa":  # quer pronto para morar
        pts -= 2
        motivos.append("você quer pronto para morar (-2)")
    maxima, idade = profile.get("idade_max"), est.get("idade")
    if maxima and idade is not None:
        extra = IDADE_DENTRO if idade <= maxima else IDADE_ACIMA
        pts += extra
        motivos.append(f"prédio com ~{idade} anos, {'dentro' if idade <= maxima else 'acima'} do máximo ({extra:+d})")
    custo = custo_reforma(c, nivel) if conf != "baixa" else 0
    c["reforma_estimada"] = round(custo) if custo else None
    if (custo and profile.get("finalidade") == "comprar" and c.get("preco") and profile.get("valor_max")
            and c["preco"] + custo > profile["valor_max"]):
        pts += PENALIDADE_ESTOURO
        motivos.append(f"com a reforma passa do teto ({PENALIDADE_ESTOURO:+d})")
    return pts, "; ".join(motivos)


# ---------------------------------------------------------------------------- similaridade
def _razao(a, b):
    if not a or not b or a <= 0 or b <= 0:
        return None
    return max(0.0, 1 - abs(math.log(a / b)) / math.log(RAZAO_ZERO))


def _bairro(item):
    if item.get("bairro") or item.get("bairro_item"):
        return _norm(item.get("bairro") or item["bairro_item"])
    m = re.match(r"\s*([^/·]+)/", str(item.get("busca") or ""))  # itens antigos: "Pinheiros/São Paulo · comprar"
    return _norm(m.group(1)) if m else ""


def similaridade_item(c, item):
    """0..1: quão parecido o anúncio c é com um imóvel do carrinho. None se não dá para comparar."""
    notas = {
        "preco": _razao(c.get("preco"), item.get("preco")),
        "area": _razao(c.get("area") or c.get("area_m2"), item.get("area_m2") or item.get("area")),
    }
    if notas["preco"] is None and notas["area"] is None:
        return None
    qa, qb = c.get("quartos"), item.get("quartos")
    if qa and qb:
        notas["quartos"] = max(0.0, 1 - 0.5 * abs(float(qa) - float(qb)))
    ba, bb = _bairro(c), _bairro(item)
    if ba and bb:
        notas["bairro"] = 1.0 if ba == bb or ba in bb or bb in ba else 0.0
    ta = c.get("tipo_detectado") or main_tipo(set(c.get("tipos") or []))
    tb = item.get("tipo_detectado")
    if ta and tb:
        notas["tipo"] = 1.0 if ta == tb else 0.0
    notas = {k: v for k, v in notas.items() if v is not None}
    peso = sum(PESOS_SIM[k] for k in notas)
    return sum(PESOS_SIM[k] * v for k, v in notas.items()) / peso


def similaridade(c, cart, finalidade=None):
    """(nota 0..1, item do carrinho mais parecido). Ignora itens de outra finalidade e o próprio anúncio."""
    best, best_item = 0.0, None
    for item in cart or []:
        if item.get("url") == c.get("url"):
            continue
        if finalidade and item.get("finalidade") and item["finalidade"] != finalidade:
            continue
        sim = similaridade_item(c, item)
        if sim is not None and sim > best:
            best, best_item = sim, item
    return best, best_item


def similaridade_pontos(c, cart, finalidade=None):
    """(pontos 0..4, explicação). Grava c['similaridade'] (0..100) e c['parecido_com']."""
    sim, item = similaridade(c, cart, finalidade)
    c["similaridade"] = round(sim * 100) if item else None
    c["parecido_com"] = (item.get("titulo") or "")[:80] if item else None
    if not item:
        return 0, ""
    pts = round(PONTOS_SIM_MAX * sim)
    return pts, f"{c['similaridade']}% parecido com “{c['parecido_com'][:40]}” do carrinho ({pts:+d})"


def pontos_extras(c, profile, cart=None, user_msg=""):
    """Soma estado + similaridade. Grava os componentes em c['score_extra'] e a explicação em c['score_motivo']."""
    if not c.get("bairro_item") and profile.get("bairro"):  # sem bairro estruturado: usa o pedido se o texto o cita
        texto = _norm(f"{c.get('titulo', '')} {c.get('trecho', '')} {c.get('url', '')}".replace("-", " "))
        if _norm(profile["bairro"]) in texto:
            c["bairro"] = profile["bairro"]
    pe, me = estado_pontos(c, profile, user_msg)
    ps, ms = similaridade_pontos(c, cart, profile.get("finalidade"))
    c["score_extra"] = {"estado": pe, "similaridade": ps}
    c["score_motivo"] = "; ".join(x for x in (me, ms) if x)
    return pe + ps
