"""Extração de preço/área, detecção de tipo e regras de descarte de anúncios."""
import re
import unicodedata
from urllib.parse import urlparse

from agente.config import AREA_TOL_DOWN, LISTING_RE, PRICE_TOL
from agente.seguranca import dominio_confere, url_segura


PRICE_RE = re.compile(r"R\$\s?([\d]{1,3}(?:\.\d{3})+|\d+)(?:,\d{2})?")
AREA_RE = re.compile(r"(\d{2,4})(?:[.,]\d+)?\s?(?:m²|m2|metros)", re.I)


def brl(v):
    return "—" if v is None else "R$ " + f"{v:,.0f}".replace(",", ".")


def prices(text):
    out = []
    for m in PRICE_RE.finditer(text or ""):
        before = text[max(0, m.start() - 14):m.start()].lower()
        if any(w in before for w in ("condom", "iptu", "taxa")):  # ignora condomínio/IPTU
            continue
        v = int(m.group(1).replace(".", ""))
        if v >= 300:
            out.append(v)
    return out


VAGAS_RE = re.compile(r"(\d{1,2})\s*(?:vagas?|vg\.?|garagens?)\b(?!\s*de\s*(?:visita|moto))", re.I)
VAGAS_EXT = {"uma": 1, "duas": 2, "dois": 2, "tres": 3, "três": 3, "quatro": 4, "cinco": 5}
VAGAS_EXT_RE = re.compile(r"\b(uma|duas|dois|tr[eê]s|quatro|cinco)\s+vagas?\b", re.I)


def find_vagas(text):
    """Nº de vagas de garagem citado no texto ("2 vagas", "1 vaga", "duas vagas"), ou None."""
    m = VAGAS_RE.search(text or "")
    if m and int(m.group(1)) <= 20:
        return int(m.group(1))
    m = VAGAS_EXT_RE.search(text or "")
    return VAGAS_EXT[m.group(1).lower()] if m else None


def first_price(text):
    pr = prices(text)
    return pr[0] if pr else None


def ok_price(v, fin):
    """Descarta valores implausíveis (ex.: preço de venda numa busca de aluguel)."""
    if not v:
        return None
    if fin == "alugar":
        return v if 300 <= v <= 80_000 else None
    return v if v >= 40_000 else None


def is_listing_url(url):
    if not url_segura(url):
        return False
    path = urlparse(url).path
    for dom, pat in LISTING_RE.items():
        if dominio_confere(url, dom):
            return bool(re.search(pat, path))
    return bool(re.search(r"/(imovel|imoveis|propriedades?|anuncio|ad)/.*\d{4,}|-\d{6,}(?:[/?#]|$)", path))


GRUPO_OLX = ("zapimoveis.com.br", "vivareal.com.br")  # mesma base de anúncios: o código é igual nos dois portais


def chave_anuncio(url):
    """Identidade do anúncio, estável entre buscas: usa o código do portal, porque o resto da URL muda
    (ZAP/Viva Real e Chaves na Mão põem o preço no endereço; outros acrescentam parâmetros de rastreio)."""
    u = urlparse(str(url or "").strip())
    host, path = re.sub(r"^(www|m)\.", "", u.netloc.lower()), u.path.rstrip("/").lower()
    site = "olx-grupo" if any(host == d or host.endswith("." + d) for d in GRUPO_OLX) else host
    m = (re.search(r"[/-]id-(\d+)$", path) or re.search(r"-(\d{6,})(?:\.html?)?$", path))
    if not m and host.endswith(("quintoandar.com.br", "pilarhomes.com.br")):
        m = re.search(r"/imovel/([^/]+)", path)
    if not m and host.endswith("loft.com.br"):
        m = re.search(r"/imovel/[^/]+/([^/]+)$", path)
    if m:
        return f"{site}#{m.group(1)}"
    if u.query and not is_listing_url(u._replace(query="").geturl()):
        return f"{site}{path}?{u.query}"  # o código pode estar nos parâmetros
    return f"{site}{path}"


def norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def city_confirmed(c, p):
    """A cidade pedida precisa aparecer na URL, no título ou na descrição (não no corpo/rodapé da página)."""
    meta = c.get("meta") or {}
    hay = "-" + norm(f"{c['url']} {c['titulo']} {c['trecho']} {meta.get('title', '')} {meta.get('desc', '')}") + "-"
    return f"-{norm(p['cidade'])}-" in hay


TIPO_PRIORIDADE = ["casa de vila", "casa de condomínio", "sobrado", "cobertura", "studio/kitnet", "apartamento", "casa",
                   "terreno"]
_TIPO_PAT = {
    "casa de vila": r"casas?-(?:de|em|na|no)-vilas?|casas?-vilas?",
    "casa de condomínio": r"casas?-(?:de|em)-condominios?|casas?-condominios?",
    "sobrado": r"sobrados?",
    "cobertura": r"coberturas?",
    "studio/kitnet": r"kitnets?|kitchenettes?|studios?|estudios?|conjugados?",
    "apartamento": r"apartamentos?|aptos?|apts?|flats?",
    "casa": r"casas?",
    "terreno": r"terrenos?|lotes?",
}
TIPO_RE = {k: re.compile(r"(?<![a-z0-9])(?:" + v + r")(?![a-z0-9])") for k, v in _TIPO_PAT.items()}
TIPO_ACEITA = {
    "casa de vila": {"casa de vila"}, "casa de condomínio": {"casa de condomínio"}, "sobrado": {"sobrado"},
    "casa": {"casa", "casa de vila", "casa de condomínio", "sobrado"}, "apartamento": {"apartamento", "cobertura"},
    "cobertura": {"cobertura"}, "studio/kitnet": {"studio/kitnet"}, "terreno": {"terreno"},
}
TIPO_SUB = {"casa de vila", "casa de condomínio", "sobrado"}
TIPO_QUERY = {"studio/kitnet": "studio", "casa de condomínio": "casa em condomínio"}


def canon_tipo(t):
    n = "-" + norm(t) + "-"
    if "casa" in n and "vila" in n:
        return "casa de vila"
    if "casa" in n and "condominio" in n:
        return "casa de condomínio"
    for key, rx in (("sobrado", r"sobrado"), ("cobertura", r"cobertura"), ("studio/kitnet", r"kitnet|studio|estudio|conjugado"),
                    ("apartamento", r"apartamento|apto|flat"), ("casa", r"casa"), ("terreno", r"terreno|lote")):
        if re.search(rx, n):
            return key
    return None


def detect_tipos(c):
    """Tipos citados no anúncio. Usa o primeiro campo que citar algum: caminho da URL > título > título da página > trecho."""
    meta = c.get("meta") or {}
    for field in (urlparse(c["url"]).path, c["titulo"], meta.get("title", ""), c["trecho"]):
        t = "-" + norm(field) + "-"
        found = {k for k, rx in TIPO_RE.items() if rx.search(t)}
        if found:
            return found
    return set()


def main_tipo(found):
    return next((k for k in TIPO_PRIORIDADE if k in found), "")


def tipo_status(c, p):
    """ok | unknown | generic | mismatch. Define c['tipos'], c['tipo_ok'] e c['tipo_flag']."""
    want, found = p.get("tipo"), detect_tipos(c)
    c["tipos"], c["tipo_ok"], c["tipo_flag"] = sorted(found), False, ""
    if not want:
        return "ok"
    if not found:
        c["tipo_flag"] = f"Tipo não confirmado — verifique se é {want}"
        return "unknown"
    if want in TIPO_SUB:
        if want in found:
            c["tipo_ok"] = True
            return "ok"
        if found <= {"casa"}:
            c["tipo_flag"] = f"O anúncio indica apenas “casa” — confirme se é {want}"
            return "generic"
        return "mismatch"
    if found & TIPO_ACEITA.get(want, {want}):
        c["tipo_ok"] = True
        return "ok"
    return "mismatch"


COMERCIAL_RE = re.compile(r"\b(sala[- ]comercial|conjunto[- ]comercial|imovel[- ]comercial|loja|galpao|predio[- ]comercial|escritorio|consultorio)\b")


def reject_reason(c, p, final=False):
    if c.get("dead"):
        return "anúncio fora do ar (404, expirado ou redirecionado)"
    if tipo_status(c, p) == "mismatch":
        return f"tipo diferente do pedido ({main_tipo(set(c['tipos']))} ≠ {p['tipo']})"
    if COMERCIAL_RE.search(norm(urlparse(c["url"]).path + " " + c.get("titulo", ""))) and not COMERCIAL_RE.search(norm(p.get("tipo") or "")):
        return "imóvel comercial (sala/loja/galpão), não residencial"
    a, pr = c.get("area"), c.get("preco")
    min_area = int(p["area_m2"]) - AREA_TOL_DOWN
    if a and a < min_area:
        return f"área {a} m² abaixo do mínimo ({min_area} m²)"
    if pr and pr > p["valor_max"] * (1 + PRICE_TOL):
        return f"preço {brl(pr)} acima do limite"
    if final and not city_confirmed(c, p):
        return f"cidade não confirmada (esperado: {p['cidade']})"
    return ""
