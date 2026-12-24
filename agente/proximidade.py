"""
Locais de referência ("perto do metrô Faria Lima") no ranking — sem Streamlit.

Para cada referência e cada anúncio:
- distância em linha reta, usando a coordenada do portal (ZAP/Viva Real/Chaves) ou o endereço geocodificado no
  OpenStreetMap (Nominatim): até 500 m +4 · 1 km +3 · 2 km +2 · 3,5 km +1
- se o próprio anúncio cita a referência ("a 200 m do metrô Faria Lima"), vale pelo menos +3
A nota do anúncio é a média entre as referências: ganha quem fica perto de todas.

O Nominatim é gratuito e limita a 1 consulta por segundo: há cache, teto de consultas e de tempo por busca.
"""
import math
import re
import threading
import time

import requests

from agente.busca.filtros import norm
from agente.infra import cached
from agente.titulos import find_endereco

NOMINATIM = "https://nominatim.openstreetmap.org/search"
UA_GEO = {"User-Agent": "agente-imobiliario-app/1.0"}
FAIXAS = ((0.5, 4), (1.0, 3), (2.0, 2), (3.5, 1))
PONTOS_CITADO = 3
MAX_REFS = 3
MAX_CONSULTAS = 25   # endereços novos geocodificados por busca
MAX_SEGUNDOS = 30
MAX_KM_PLAUSIVEL = 60  # acima disso, a geocodificação provavelmente pegou um homônimo
# palavras genéricas: não servem sozinhas para dizer que o anúncio cita o lugar
GENERICAS = {"metro", "estacao", "parque", "praca", "shopping", "colegio", "escola", "universidade", "faculdade",
             "hospital", "rua", "avenida", "av", "do", "da", "de", "dos", "das", "o", "a", "trabalho", "meu", "minha"}

_trava = threading.Lock()
_ultima = [0.0]


def _consultar(q):
    with _trava:
        espera = 1.1 - (time.time() - _ultima[0])
        if espera > 0:
            time.sleep(espera)
        _ultima[0] = time.time()
    r = requests.get(NOMINATIM, params={"q": q, "format": "json", "limit": 1, "countrycodes": "br"},
                     headers=UA_GEO, timeout=8)
    r.raise_for_status()
    achados = r.json()
    return (float(achados[0]["lat"]), float(achados[0]["lon"])) if achados else None


def geocodificar(q):
    return cached("geo:" + norm(q), lambda: _consultar(q), ttl=86400)[0]


def geocodificar_referencia(ref, cidade):
    estacao = re.sub(r"(?i)^(?:o |a )?(?:esta[cç][aã]o de )?metr[oô] (?:de |da |do )?", "Estação ", ref)
    for nome in dict.fromkeys([estacao, ref]):
        ponto = geocodificar(f"{nome}, {cidade}, Brasil")
        if ponto:
            return ponto
    return None


def distancia_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def citado(c, ref):
    """O anúncio cita a referência? Exige as palavras próprias dela, em sequência."""
    proprias = [w for w in norm(ref).split("-") if w not in GENERICAS]
    if not proprias:
        return False
    texto = "-" + norm(f"{c.get('titulo', '')} {c.get('trecho', '')} {c.get('descricao', '')}") + "-"
    if len(proprias) == 1:  # "Faria Lima" basta; uma palavra só precisa vir com o qualificativo ("metro-pinheiros")
        return f"-{norm(ref)}-" in texto
    return f"-{'-'.join(proprias)}-" in texto


def endereco_de(c):
    if not c.get("endereco"):
        c["endereco"] = find_endereco(c.get("titulo")) or find_endereco(c.get("trecho"))
    return c["endereco"]


def pontos_km(km):
    return next((p for limite, p in FAIXAS if km <= limite), 0)


def texto_distancia(km):
    return f"{round(km * 1000, -1):.0f} m" if km < 1 else f"{km:.1f} km".replace(".", ",")


def aplicar(cands, profile, estado):
    """Soma os pontos de proximidade em c['score'] (na ordem recebida: mande os melhores primeiro)."""
    refs = [r for r in (profile.get("referencias") or []) if str(r).strip()][:MAX_REFS]
    if not refs or not cands:
        return 0
    cidade = profile.get("cidade") or ""
    fim = time.time() + MAX_SEGUNDOS
    pontos, novas, falhou = {}, set(), False

    def tentar(fn):
        nonlocal falhou
        if falhou or time.time() > fim:
            return None
        try:
            return fn()
        except Exception as e:  # sem rede/bloqueio: segue só com as citações no texto
            falhou = True
            estado.setdefault("geo_erro", f"{type(e).__name__}: {str(e)[:120]}")
            return None

    for ref in refs:
        pontos[ref] = tentar(lambda: geocodificar_referencia(ref, cidade))
    estado["refs_nao_localizadas"] = [r for r in refs if not pontos[r]]
    com_distancia = 0
    for c in cands:
        coord = c.get("coord")
        rua = endereco_de(c)
        if not coord and rua and any(pontos.values()):
            q = f"{rua.split(' - ')[0]}, {c.get('bairro_item') or profile.get('bairro', '')}, {cidade}, Brasil"
            if q in novas or len(novas) < MAX_CONSULTAS:
                novas.add(q)
                coord = tentar(lambda: geocodificar(q))
        prox, notas = [], []
        for ref in refs:
            km = distancia_km(coord, pontos[ref]) if coord and pontos[ref] else None
            if km is not None and km > MAX_KM_PLAUSIVEL:
                km = None
            cita = citado(c, ref)
            notas.append(max(pontos_km(km) if km is not None else 0, PONTOS_CITADO if cita else 0))
            if km is not None or cita:
                prox.append({"ref": ref, "km": None if km is None else round(km, 2), "citado": cita,
                             "texto": f"{texto_distancia(km)} de {ref}" if km is not None else f"anúncio cita {ref}"})
        c["proximidade"] = prox
        c["pts_prox"] = round(sum(notas) / len(refs))
        c["score"] = c.get("score", 0) + c["pts_prox"]
        com_distancia += any(x["km"] is not None for x in prox)
    return com_distancia
