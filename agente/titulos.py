"""Nomes dos imóveis e endereço — código puro. Tira do nome mensagens e códigos que vêm das páginas dos portais."""
import re

# texto interno da página (cartão da Loft, mensagens de erro/bloqueio) que não é nome de imóvel
LIXO_RE = re.compile(
    r"<[^>]*>?|\b(?:true|false|undefined|null|NaN)\b|\blistings\b|sixteenToNine|Redecorar|Ver mais sobre|Ver \d+ an[uú]ncios|"
    r"Ver contato|Chegou (?:h[aá]|este)|Condom[ií]nio:|class=|data-testid|\[object|^\s*(?:error|erro)\b|"
    r"\b(?:403|404|500|502|503)\b.*\b(?:forbidden|not found|error|erro)|just a moment|access denied|captcha|"
    r"p[aá]gina n[aã]o encontrada", re.I)
# códigos internos do anunciante: "Ref: AP123", "Cód. 4567", "(AXS1906)", "- ID 998877"
CODIGO_RE = re.compile(
    r"\s*[\(\[\|\-–·,]*\s*\b(?:ref(?:er[eê]ncia)?|c[oó]d(?:igo)?|id)\b\s*[.:#nº]*\s*[A-Za-z]{0,6}[-_]?\d[\w\-/]*\s*[\)\]]?"
    r"|\s*[\(\[]\s*(?=[\w\-]*\d)(?=[\w\-]*[A-Za-z])(?!\d+\s?m[²2])[A-Za-z0-9_\-]{5,}\s*[\)\]]"
    r"|\s*[\|\-–·#]\s*(?=[A-Z0-9_]*\d)(?=[A-Z0-9_]*[A-Z])[A-Z0-9_]{5,}\s*$", re.I)

ENDERECO_RE = re.compile(
    r"\b((?:R\.|Rua|Av\.|Avenida|Al\.|Alameda|Pra[cç]a|P[cç]a\.|Travessa|Estrada|Largo)\s+[^,·|\n<>]{3,60}?"
    r"(?:,\s*\d{1,5}(?!\d|\s?m[²2]))?)(?=,|\s+[-–·|]|\s+(?:[Áá]rea|com|em|no|na|para|pr[oó]xim[oa]|perto|[àa] venda)\b|\.?\s*$|\s*<)")


def find_endereco(texto):
    """Primeiro logradouro citado no texto ("R. Capote Valente"), ou ""."""
    m = ENDERECO_RE.search(texto or "")
    return m.group(1).strip(" .-–") if m else ""


def montar_titulo(c):
    """Nome montado só com dados do anúncio: tipo, área, rua e bairro."""
    tipo = c.get("tipo_detectado") or c.get("tipo")
    if not tipo:
        base = f"{c.get('url', '')} {c.get('titulo', '')} {c.get('trecho', '')}".lower()
        tipo = next((t for k, t in (("studio", "studio"), ("kitnet", "kitnet"), ("cobertura", "cobertura"),
                                    ("sobrado", "sobrado"), ("apartamento", "apartamento"), ("casa", "casa"))
                     if re.search(rf"(?<![a-z]){k}(?![a-z])", base)), "imóvel")
    area = c.get("area_m2") or c.get("area")
    nome = tipo.capitalize() + (f" {int(area)} m²" if area else "")
    local = ", ".join(x for x in (c.get("endereco") or find_endereco(c.get("trecho")),
                                  c.get("bairro") or c.get("bairro_item")) if x)
    return f"{nome} · {local}" if local else nome


def titulo_limpo(c):
    """Nome para exibir: o do anúncio sem códigos; se vier com texto interno da página, um nome montado."""
    t = re.sub(r"\s+", " ", str(c.get("titulo") or "")).strip()
    if not t or LIXO_RE.search(t):
        return montar_titulo(c)
    t = CODIGO_RE.sub("", t).strip(" -–|·,:#")
    return t if len(t) >= 6 else montar_titulo(c)
