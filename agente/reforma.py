"""
Módulo de reforma — código puro (sem Streamlit), para testar e encaixar em qualquer interface.

A partir do anúncio (área, idade, fotos, descrição):
  1. extrai detalhes da página do anúncio (descrição, fotos, ano de construção)   -> extract_details(html)
  2. classifica o estado do imóvel por heurística (palavras-chave + idade)        -> classify_heuristic(...)
     ou por IA (texto + fotos), com prompt e parser prontos                        -> llm_prompt(...) / parse_llm(...)
  3. sugere pacotes leve, médio e completo com custo por m² e prazo                -> packages(...)

SUPOSIÇÕES (marcadas com [SUPOSIÇÃO] no código; todas editáveis na interface):
  - Custos por m² de São Paulo capital, padrão de acabamento "médio", mão de obra + material, sem projeto de
    arquitetura nem móveis planejados. Fontes: Lar Pontual (Portal da Reforma, atualizado em out/2026) e
    meutudo (jan/2026). Referência de obra nova: CUB-SP R8-N out/2026 = R$ 2.245,68/m² (Sinduscon-SP).
  - Prazos são estimativas de obra com uma equipe, sem esperar aprovação de condomínio.
  - A reforma é paga com recursos próprios no início (não entra no financiamento).
"""
import json
import re
import unicodedata
from datetime import date

ESTADOS = {  # nível 0..3
    0: ("Novo / reformado", "Pronto para morar; no máximo ajustes de gosto."),
    1: ("Bom", "Conservado; pintura e pequenos reparos resolvem."),
    2: ("Regular", "Desgaste visível; áreas molhadas ou pisos pedem troca."),
    3: ("Precisa de reforma", "Original/antigo ou com problemas; elétrica e hidráulica provavelmente precisam ser refeitas."),
}

# [SUPOSIÇÃO] R$/m² (mín, referência, máx) para padrão médio em SP, 2026.
PACOTES = {
    "leve": {"nome": "Leve", "m2": (250, 450, 650),
             "escopo": "Pintura geral, pequenos reparos, troca de tomadas/interruptores e metais, piso vinílico sobre o existente.",
             "prazo_sem": (2, 40)},   # prazo = base + área / m² por semana
    "medio": {"nome": "Médio", "m2": (700, 1150, 1600),
              "escopo": "Leve + troca de pisos e revestimentos, banheiro(s) e cozinha parciais, revisão elétrica e hidráulica pontual.",
              "prazo_sem": (5, 20)},
    "completo": {"nome": "Completo", "m2": (1500, 2400, 3800),
                 "escopo": "Demolição, elétrica e hidráulica novas, gesso/forro, esquadrias, banheiros e cozinha completos, acabamentos.",
                 "prazo_sem": (10, 12)},
}
PADRAO = {"Econômico": 0.80, "Médio": 1.00, "Alto": 1.50}  # [SUPOSIÇÃO] multiplicador sobre o padrão médio
RECOMENDA = {0: None, 1: "leve", 2: "medio", 3: "completo"}

POS = ["reformado", "reformada", "recem reformad", "totalmente reformad", "novo", "nova", "na planta", "lancamento",
       "pronto para morar", "impecavel", "nunca habitad", "primeira locacao", "entrega em", "acabamento de alto padrao",
       "modernizado", "porcelanato", "planejados"]
NEG = ["precisa de reforma", "necessita de reforma", "necessita reforma", "precisa reforma", "para reformar",
       "a reformar", "reformar a gosto", "reforme a seu gosto", "oportunidade para reforma", "original", "antigo",
       "conservacao regular", "infiltracao", "mofo", "umidade", "rachadura", "trinca", "piso de taco",
       "carpete", "estado original", "inventario", "espolio", "abaixo do valor de mercado", "imovel no estado"]
STRONG_NEG = {"precisa de reforma", "necessita de reforma", "necessita reforma", "precisa reforma", "para reformar",
              "a reformar", "estado original", "imovel no estado"}
STRONG_POS = {"reformado", "reformada", "recem reformad", "totalmente reformad", "na planta", "lancamento",
              "nunca habitad", "impecavel"}


def _norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t)


def _has(text, kw):
    return re.search(r"(?<![a-z])" + re.escape(kw), text) is not None


# ---------------------------------------------------------------------------- extração da página
YEAR_RX = [
    re.compile(r'"(?:yearBuilt|constructionYear|anoConstrucao|ano_construcao|buildYear)"\s*:\s*"?(\d{4})', re.I),
    re.compile(r"(?:constru[ií]d[oa]|ano de constru[cç][aã]o|edificad[oa]|entregue)\s*(?:em|:)?\s*(?:de\s*)?(\d{4})", re.I),
]
AGE_RX = re.compile(r"(\d{1,3})\s*anos?\s*(?:de\s*)?(?:constru[cç][aã]o|de idade|de pr[eé]dio|de uso)", re.I)


def find_age(text, today=None):
    """Idade do prédio em anos a partir do texto/HTML, ou None."""
    year_now = (today or date.today()).year
    for rx in YEAR_RX:
        for m in rx.finditer(text or ""):
            y = int(m.group(1))
            if 1900 <= y <= year_now + 4:
                return max(year_now - y, 0)
    m = AGE_RX.search(text or "")
    if m and int(m.group(1)) <= 120:
        return int(m.group(1))
    return None


def _ld_blocks(html):
    out = []
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html or "", re.S | re.I):
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            continue
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(x)
            elif isinstance(x, dict):
                out.append(x)
                stack.extend(v for v in x.values() if isinstance(v, (list, dict)))
    return out


def extract_details(html, max_fotos=6):
    """Descrição, fotos e idade do imóvel a partir do HTML do anúncio (og:*, JSON-LD e texto)."""
    html = html or ""
    desc, fotos = [], []
    for m in re.finditer(r'<meta[^>]+(?:property|name)="(og:description|description|og:image)"[^>]+content="([^"]+)"',
                         html, re.I):
        (fotos if m.group(1).lower() == "og:image" else desc).append(m.group(2).strip())
    for d in _ld_blocks(html):
        if isinstance(d.get("description"), str):
            desc.append(d["description"].strip())
        img = d.get("image") or d.get("photo")
        for i in (img if isinstance(img, list) else [img]):
            u = i.get("url") or i.get("contentUrl") if isinstance(i, dict) else i
            if isinstance(u, str):
                fotos.append(u)
    body = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html, flags=re.S | re.I)
    body = re.sub(r"\s+", " ", body)
    uniq = []
    for u in fotos:
        if u.startswith("http") and u not in uniq:
            uniq.append(u)
    descricao = " ".join(dict.fromkeys(d for d in desc if d))[:2000]
    return {"descricao": descricao, "fotos": uniq[:max_fotos], "idade": find_age(html) or find_age(body),
            "texto": body[:4000]}


# ---------------------------------------------------------------------------- classificação
def classify_heuristic(texto, idade=None):
    """Estado 0..3 por palavras-chave e idade. Devolve dict com nivel, estado, confianca e motivos."""
    t = _norm(texto)
    pos = [k for k in POS if _has(t, k)]
    neg = [k for k in NEG if _has(t, k)]
    # "reformado" não conta se for "a ser reformado"/"para ser reformado"
    if re.search(r"(?:a|para) ser reformad", t):
        pos = [k for k in pos if not k.startswith("reformad")]
        neg.append("a ser reformado")
    motivos = []
    if idade is None:
        base = 1.5  # [SUPOSIÇÃO] sem idade, parte do meio da escala
        motivos.append("idade não informada")
    else:
        base = 0 if idade < 5 else 1 if idade < 15 else 2 if idade < 30 else 3
        motivos.append(f"prédio com ~{idade} anos")
    score = base
    score -= 1.5 * len(set(pos) & STRONG_POS) + 0.5 * len(set(pos) - STRONG_POS)
    score += 1.5 * len(set(neg) & STRONG_NEG) + 0.5 * len(set(neg) - STRONG_NEG)
    nivel = int(min(3, max(0, round(score))))
    if pos:
        motivos.append("indícios de bom estado: " + ", ".join(pos[:5]))
    if neg:
        motivos.append("indícios de desgaste: " + ", ".join(neg[:5]))
    sinais = len(pos) + len(neg) + (idade is not None)
    conf = "alta" if sinais >= 3 else "média" if sinais >= 1 else "baixa"
    return {"nivel": nivel, "estado": ESTADOS[nivel][0], "resumo": ESTADOS[nivel][1], "confianca": conf,
            "motivos": motivos, "fonte": "heurística (texto e idade)", "recomendado": RECOMENDA[nivel]}


def llm_prompt(titulo, descricao, area=None, idade=None, n_fotos=0):
    """(system, user) para a IA classificar o estado. As fotos vão como imagens na mesma mensagem."""
    system = ("Você é um engenheiro que avalia o estado de conservação de imóveis residenciais no Brasil a partir de "
              "anúncios. Seja conservador: anúncios exageram. Não invente o que não aparece. Responda SOMENTE com JSON.")
    niveis = "; ".join(f"{k}={v[0]} ({v[1]})" for k, v in ESTADOS.items())
    user = (f"Anúncio: {titulo}\nÁrea: {area or 'não informada'} m²\nIdade do prédio: "
            f"{f'{idade} anos' if idade is not None else 'não informada'}\nDescrição: {(descricao or '')[:1500]}\n"
            f"Fotos anexadas: {n_fotos}.\n\nNíveis: {niveis}.\n"
            'Formato: {"nivel":0-3,"confianca":"baixa|média|alta","motivos":["até 4 frases curtas, cite o que viu"],'
            '"itens":["o que provavelmente precisa trocar, ex.: piso da sala, banheiro, elétrica"]}')
    return system, user


def parse_llm(text):
    """Converte a resposta da IA no mesmo formato de classify_heuristic. Levanta ValueError se não der."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("a IA não devolveu JSON")
    d = json.loads(m.group(0))
    nivel = int(min(3, max(0, int(d["nivel"]))))
    conf = str(d.get("confianca", "média")).lower()
    conf = conf if conf in ("baixa", "média", "media", "alta") else "média"
    return {"nivel": nivel, "estado": ESTADOS[nivel][0], "resumo": ESTADOS[nivel][1],
            "confianca": conf.replace("media", "média"), "motivos": [str(x) for x in d.get("motivos", [])][:4],
            "itens": [str(x) for x in d.get("itens", [])][:8], "fonte": "IA", "recomendado": RECOMENDA[nivel]}


# ---------------------------------------------------------------------------- pacotes
def prazo_semanas(chave, area):
    base, m2_sem = PACOTES[chave]["prazo_sem"]
    return round(base + (area or 0) / m2_sem)


def packages(area, padrao="Médio", fator_regional=1.0, nivel=None):
    """Lista de pacotes com custo/m², faixa e total, e prazo. Marca o recomendado para o nível informado."""
    mult = PADRAO.get(padrao, 1.0) * fator_regional
    rec = RECOMENDA.get(nivel) if nivel is not None else None
    out = []
    for k, p in PACOTES.items():
        lo, ref, hi = (v * mult for v in p["m2"])
        out.append({"chave": k, "pacote": p["nome"], "escopo": p["escopo"], "m2_min": lo, "m2": ref, "m2_max": hi,
                    "total_min": lo * area, "total": ref * area, "total_max": hi * area,
                    "semanas": prazo_semanas(k, area), "recomendado": k == rec})
    return out
