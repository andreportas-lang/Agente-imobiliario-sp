"""
Agente Imobiliário — Streamlit + grafo de execução (OpenAI ou Claude)

Fluxo (grafo):
  extract ─► [conversa] ─► answer ─► END
          ├► [faltam dados] ─► ask ─► END
          └► queries ─► search(paralelo) ─► rank(heurística) ─► enrich(paralelo)
                       ─► select(1 chamada LLM) ─► [<3 opções e 1ª tentativa] ─► queries (busca relaxada)
                                                └► compose ─► END
Só 2 nós usam LLM no caminho feliz (extract e select), ambos com modelo barato
e poucos tokens. Busca, ranqueamento, filtros e resposta final são código puro.

Secrets esperados (Streamlit Community Cloud > Settings > Secrets):
  OPENAI_API_KEY = "sk-..."
  ANTHROPIC_API_KEY = "sk-ant-..."
"""
import html as htmllib
import re
import streamlit as st
import time

import reforma as rf

st.set_page_config(page_title="Agente Imobiliário", page_icon="🏠", layout="wide")

<<<<<<< HEAD
# ----------------------------------------------------------------------------
# Configuração
# ----------------------------------------------------------------------------
SITES = {
    "QuintoAndar": "quintoandar.com.br",
    "Loft": "loft.com.br",
    "Viva Real": "vivareal.com.br",
    "Tamaras": "maramores.com.br",
    "ZAP Imóveis": "zapimoveis.com.br",
    "Imovelweb": "imovelweb.com.br",
    "Chaves na Mão": "chavesnamao.com.br",
    "OLX": "olx.com.br",
    "Pilar Homes": "pilarhomes.com.br",
    "Thura": "thura.com.br",  # domínio não verificado: confirme/edite na barra lateral
}
DEFAULT_MODELS = {"OpenAI": "gpt-4o-mini", "Claude": "claude-haiku-5-5"}
MODEL_OPTIONS = {  # modelos oferecidos na lista (há também a opção "Outro" para digitar qualquer ID)
    "OpenAI": ["gpt-4o-mini", "gpt-4.1-mini", "gpt-4.1", "gpt-4o"],
    "Claude": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-4-5"],
}
OTHER = "Outro (digitar ID)"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
CACHE_TTL = 3600
# US$ por 1M de tokens (entrada, saída). Confira no site do provedor; dá para ajustar na barra lateral.
PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4o": (2.50, 10.00),
}
SEARCH_FEE = 0.01  # US$ por busca web nativa (OpenAI e Anthropic: ~US$ 10 / 1.000 buscas)
USAGE_FILE = Path(__file__).with_name("usage_log.json")
APIFY_PRICE_1K = 3.0  # US$ por 1.000 anúncios (ordem de grandeza dos atores de imóveis no Apify; confira o do seu ator)
UF_NAMES = {"ac": "Acre", "al": "Alagoas", "ap": "Amapá", "am": "Amazonas", "ba": "Bahia", "ce": "Ceará",
            "df": "Distrito Federal", "es": "Espírito Santo", "go": "Goiás", "ma": "Maranhão", "mt": "Mato Grosso",
            "ms": "Mato Grosso do Sul", "mg": "Minas Gerais", "pa": "Pará", "pb": "Paraíba", "pr": "Paraná",
            "pe": "Pernambuco", "pi": "Piauí", "rj": "Rio de Janeiro", "rn": "Rio Grande do Norte",
            "rs": "Rio Grande do Sul", "ro": "Rondônia", "rr": "Roraima", "sc": "Santa Catarina", "sp": "São Paulo",
            "se": "Sergipe", "to": "Tocantins"}
CITY_UF = {"sao-paulo": "sp", "rio-de-janeiro": "rj", "belo-horizonte": "mg", "curitiba": "pr", "porto-alegre": "rs",
           "brasilia": "df", "salvador": "ba", "recife": "pe", "fortaleza": "ce", "florianopolis": "sc",
           "campinas": "sp", "santos": "sp", "guarulhos": "sp", "sao-bernardo-do-campo": "sp", "santo-andre": "sp",
           "osasco": "sp", "barueri": "sp", "niteroi": "rj", "goiania": "go", "vitoria": "es", "manaus": "am",
           "belem": "pa", "natal": "rn", "joao-pessoa": "pb", "maceio": "al", "aracaju": "se", "teresina": "pi",
           "sao-luis": "ma", "cuiaba": "mt", "campo-grande": "ms", "ribeirao-preto": "sp", "sorocaba": "sp",
           "sao-jose-dos-campos": "sp", "joinville": "sc", "londrina": "pr", "uberlandia": "mg"}
# Coletores diretos: leem a página de busca do próprio portal (dezenas de anúncios atuais por consulta).
# Placeholders: {bairro_slug} {cidade_slug} {uf} {UF} {estado} {alugar_comprar} {aluguel_venda} {para_alugar_a_venda}
PAGE_COLLECTORS_DEFAULT = {
    "QuintoAndar": "https://www.quintoandar.com.br/{alugar_comprar}/imovel/{bairro_slug}-{cidade_slug}-{uf}-brasil{tipo_path}",
    "Loft": "https://loft.com.br/{aluguel_venda}/imoveis/{uf}/{cidade_slug}/{bairro_slug}_{cidade_slug}_{uf}",
    "Chaves na Mão": "https://www.chavesnamao.com.br/imoveis-{para_alugar_a_venda}/{uf}-{cidade_slug}/{bairro_slug}/",
    "Pilar Homes": "https://www.pilarhomes.com.br/{aluguel_venda}/imoveis/{bairro_slug}-{cidade_slug}-{uf}-brasil{tipo_path}",
    "Tamaras": "", "Thura": "",
}
# ZAP e Viva Real: API interna "glue" que o próprio site usa (não documentada; costuma bloquear IPs de nuvem)
GLUE_COLLECTORS = {
    "Viva Real": ("https://glue-api.vivareal.com/v2/listings", "www.vivareal.com.br"),
    "ZAP Imóveis": ("https://glue-api.zapimoveis.com.br/v2/listings", "www.zapimoveis.com.br"),
}
GLUE_TIPOS = {"APARTMENT": "apartamento", "HOME": "casa", "CONDOMINIUM": "casa de condomínio", "PENTHOUSE": "cobertura",
              "VILLAGE_HOUSE": "casa de vila", "TWO_STORY_HOUSE": "sobrado", "KITNET": "studio/kitnet", "FLAT": "apartamento",
              "RESIDENTIAL_ALLOTMENT_LAND": "terreno"}
APIFY_DEFAULT_INPUT = '{"startUrls": [{"url": "{search_url}"}], "maxItems": 40}'
AREA_TOL_DOWN = 10   # tolerância máxima (m²) abaixo do tamanho pedido
PRICE_TOL = 0.10     # tolerância de 10% acima do valor máximo
# Só aceitamos URLs que apontam para UM imóvel (não páginas de busca/listagem)
LISTING_RE = {
    "quintoandar.com.br": r"/imovel/\d+",
    "loft.com.br": r"/home/[A-Za-z0-9]{5,}|/imovel/",
    "vivareal.com.br": r"/imovel/",
    "zapimoveis.com.br": r"/imovel/",
    "imovelweb.com.br": r"/propriedades/",
    "chavesnamao.com.br": r"/imovel/",
    "olx.com.br": r"-\d{7,}(?:[/?#]|$)",
    "pilarhomes.com.br": r"/imovel/[A-Za-z0-9]+|/(imoveis|apartamento|apartamentos|unidade|aluguel|locacao|venda)/[^?#]*\d{3,}",
    "thura.com.br": r"/imovel/|/(imoveis|apartamento|apartamentos|unidade|aluguel|locacao|venda)/[^?#]*\d{3,}",
    "maramores.com.br": r"/imovel/|/(imoveis|casa|casas|apartamento|apartamentos|unidade|aluguel|locacao|venda)/[^?#]*\d{3,}",
}
SITE_PATH = {"quintoandar.com.br": "/imovel", "loft.com.br": "/home", "vivareal.com.br": "/imovel",
             "zapimoveis.com.br": "/imovel", "chavesnamao.com.br": "/imovel", "imovelweb.com.br": "/propriedades"}


@st.cache_resource
def _cache_store():
    return {}


CACHE = _cache_store()


def cached(key, fn, ttl=CACHE_TTL):
    hit = CACHE.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1], True
    val = fn()
    CACHE[key] = (time.time(), val)
    return val, False


def secret_info(name):
    try:
        v, src = st.secrets.get(name), "st.secrets"
    except Exception:
        v, src = None, ""
    if not v:
        v, src = os.environ.get(name), "variável de ambiente"
    if isinstance(v, str):
        v = v.strip().strip("\"'").strip()  # remove espaços/aspas coladas por engano
    return (v, src) if v else (None, "")


def secret(name):
    return secret_info(name)[0]


def hint(e):
    """Dica amigável para erros comuns de API."""
    code = getattr(e, "status_code", None)
    msg = str(e)
    if code == 401 or "401" in msg or "AuthenticationError" in type(e).__name__:
        return (" → CHAVE RECUSADA (401): chave inválida, revogada ou de outro projeto/organização. "
                "Veja 'Diagnóstico das chaves' na barra lateral.")
    if code == 429 or "RateLimit" in type(e).__name__:
        return " → limite de uso/crédito atingido (429)."
    return ""


# ----------------------------------------------------------------------------
# Mini-motor de grafo (nós, arestas fixas e condicionais, trace p/ debug)
# ----------------------------------------------------------------------------
class Graph:
    def __init__(self, entry):
        self.nodes, self.edges, self.entry = {}, {}, entry

    def node(self, name, fn):
        self.nodes[name] = fn
        return self

    def edge(self, a, b):  # b: nome do nó, "END" ou função(state)->nome
        self.edges[a] = b
        return self

    def run(self, state, on_step=None, max_steps=20):
        cur = self.entry
        for _ in range(max_steps):
            if cur == "END":
                break
            if on_step:
                on_step(cur)
            t0 = time.perf_counter()
            note = ""
            try:
                note = self.nodes[cur](state) or ""
                nxt = self.edges.get(cur, "END")
                nxt = nxt(state) if callable(nxt) else nxt
            except Exception as e:  # erro em um nó -> vai para "fail"
                state["errors"].append(f"[{cur}] {type(e).__name__}: {e}{hint(e)}")
                note, nxt = f"ERRO: {e}", "fail"
                if cur == "fail":
                    nxt = "END"
            state["trace"].append(
                {"nó": cur, "ms": round((time.perf_counter() - t0) * 1000), "info": str(note)[:200], "próximo": nxt}
            )
            cur = nxt
        return state


# ----------------------------------------------------------------------------
# LLM (OpenAI ou Claude) com contagem de tokens para debug
# ----------------------------------------------------------------------------
def call_raw(api, **kw):
    """Chama api.with_raw_response.create para obter também os headers (limites de uso restantes)."""
    raw = api.with_raw_response.create(**kw)
    return raw.parse(), dict(raw.headers)


def rl_parse(provider, hdr):
    h = {k.lower(): v for k, v in (hdr or {}).items()}
    if provider == "OpenAI":
        keys = {"requisições restantes": "x-ratelimit-remaining-requests", "limite de requisições": "x-ratelimit-limit-requests",
                "tokens restantes": "x-ratelimit-remaining-tokens", "limite de tokens": "x-ratelimit-limit-tokens",
                "renova em": "x-ratelimit-reset-tokens"}
    else:
        keys = {"requisições restantes": "anthropic-ratelimit-requests-remaining",
                "limite de requisições": "anthropic-ratelimit-requests-limit",
                "tokens restantes": "anthropic-ratelimit-tokens-remaining",
                "limite de tokens": "anthropic-ratelimit-tokens-limit", "renova em": "anthropic-ratelimit-tokens-reset"}
    return {k: h[v] for k, v in keys.items() if h.get(v) is not None}


def llm(state, node, system, user, max_tokens=600, as_json=False, images=None):
    """images: URLs de fotos enviadas junto com o texto (precisa de modelo com visão)."""
    provider, model = state["provider"], state["model"]
    images = images or []
    t0 = time.perf_counter()
    if provider == "OpenAI":
        key = secret("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY não encontrada nos secrets.")
        from openai import OpenAI

        kw = {"response_format": {"type": "json_object"}} if as_json else {}
        r, hdr = call_raw(OpenAI(api_key=key).chat.completions,
            model=model,
            max_completion_tokens=max_tokens,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": [{"type": "text", "text": user}] +
                       [{"type": "image_url", "image_url": {"url": u}} for u in images] if images else user}],
            **kw,
        )
        text = r.choices[0].message.content or ""
        stop = r.choices[0].finish_reason
        tin, tout = r.usage.prompt_tokens, r.usage.completion_tokens
    else:
        key = secret("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY não encontrada nos secrets.")
        import anthropic

        r, hdr = call_raw(anthropic.Anthropic(api_key=key).messages,
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": [{"type": "image", "source": {"type": "url", "url": u}} for u in images] +
                       [{"type": "text", "text": user}] if images else user}],
        )
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        stop = f"{r.stop_reason} | blocos={[getattr(b, 'type', '?') for b in r.content]}"
        tin, tout = r.usage.input_tokens, r.usage.output_tokens
    state["ratelimit"] = rl_parse(provider, hdr)
    state["llm_log"].append(
        {"nó": node, "modelo": f"{provider}:{model}", "tokens_in": tin, "tokens_out": tout,
         "max_tokens": max_tokens, "parada": stop, "ms": round((time.perf_counter() - t0) * 1000),
         "enviado_system": system, "enviado_user": user, "resposta": text[:1500]}
    )
    if not text.strip():
        raise RuntimeError(
            f"Resposta vazia do LLM (parada={stop}; tokens_out={tout}/{max_tokens}). "
            "Provável: o modelo gastou o limite de tokens 'pensando'. Aumente max_tokens ou troque o modelo."
        )
    return text


def llm_web(state, node, system, user, domains, max_tokens=4000):
    """Chamada com busca web NATIVA do provedor (usada só como fallback do DuckDuckGo)."""
    provider, model = state["provider"], state["model"]
    t0 = time.perf_counter()
    if provider == "OpenAI":
        key = secret("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY não encontrada nos secrets.")
        from openai import OpenAI

        client = OpenAI(api_key=key)
        kw = dict(model=model, instructions=system, input=user, max_output_tokens=max_tokens)
        try:
            r, hdr = call_raw(client.responses, tools=[{"type": "web_search"}], **kw)
        except Exception:  # modelos antigos só aceitam a versão preview da ferramenta
            r, hdr = call_raw(client.responses, tools=[{"type": "web_search_preview"}], **kw)
        text = r.output_text or ""
        nsearch = sum(1 for o in r.output if getattr(o, "type", "") == "web_search_call")
        stop = str(r.status)
        tin, tout = r.usage.input_tokens, r.usage.output_tokens
    else:
        key = secret("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY não encontrada nos secrets.")
        import anthropic

        r, hdr = call_raw(anthropic.Anthropic(api_key=key).messages,
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 3,
                    **({"allowed_domains": domains} if domains else {})}],
        )
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        nsearch = getattr(getattr(r.usage, "server_tool_use", None), "web_search_requests", 0) or 0
        stop = f"{r.stop_reason} | blocos={[getattr(b, 'type', '?') for b in r.content]}"
        tin, tout = r.usage.input_tokens, r.usage.output_tokens
    state["ratelimit"] = rl_parse(provider, hdr)
    state["llm_log"].append(
        {"nó": node, "modelo": f"{provider}:{model}", "tokens_in": tin, "tokens_out": tout,
         "max_tokens": max_tokens, "web_searches": nsearch, "parada": stop,
         "ms": round((time.perf_counter() - t0) * 1000), "enviado_system": system, "enviado_user": user,
         "resposta": text[:1500]}
    )
    if not text.strip():
        raise RuntimeError(f"Busca nativa retornou vazio (parada={stop}; tokens_out={tout}/{max_tokens}).")
    return text


def num(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def parse_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"LLM não retornou JSON: {text[:200]}")
    return json.loads(m.group(0))


# ----------------------------------------------------------------------------
# Utilidades (regex, busca, fetch)
# ----------------------------------------------------------------------------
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
    u = urlparse(url)
    host, path = u.netloc.replace("www.", ""), u.path
    for dom, pat in LISTING_RE.items():
        if dom in host:
            return bool(re.search(pat, path))
    return bool(re.search(r"/(imovel|imoveis|propriedades?|anuncio|ad)/.*\d{4,}|-\d{6,}(?:[/?#]|$)", path))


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


def money_html(v, fin):
    """Valor abreviado e sem corte: R$ 1,1MM / R$ 850 mil / R$ 4.500."""
    if not v:
        return '<span class="muted">Não informado</span>'
    exato = brl(v)
    if v >= 1_000_000:
        n = f"{v / 1e6:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        body = f"R$&nbsp;{n}<small>MM</small>"
    elif v >= 10_000:
        n = f"{v / 1e3:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        body = f"R$&nbsp;{n}<small>mil</small>"
    else:
        body = f"R$&nbsp;{v:,.0f}".replace(",", ".")
    return f'<span title="{exato}">{body}</span>'


def card_html(i, o, fin):
    e = lambda x: htmllib.escape(str(x), quote=True)
    area = o.get("area_m2")
    score = min(max(int(o.get("aderencia") or 0), 0), 100)
    quartos = o.get("quartos")
    parts = [
        '<div class="card"><div class="card-top">',
        f'<div class="rank">{i}</div><h4>{e(o.get("titulo") or "Imóvel")}</h4>',
        f'<span class="pill">{e(o["fonte"])}</span></div>',
        '<div class="stats">',
        f'<div class="stat"><div class="lbl">{"Aluguel" if fin == "alugar" else "Valor"}</div>'
        f'<div class="val">{money_html(o.get("preco"), fin)}</div></div>',
        '<div class="stat"><div class="lbl">Área</div><div class="val">'
        + (f"{area}<small>m²</small>" if area else '<span class="muted">Não confirmada</span>') + "</div></div>",
        '<div class="stat"><div class="lbl">Quartos</div><div class="val">'
        + (f"{int(quartos)}" if quartos else '<span class="muted">—</span>') + "</div></div>",
        "</div>",
        f'<div class="score">Aderência ao pedido · <b>{score}%</b></div><div class="bar"><i style="width:{score}%"></i></div>',
        f'<div class="why">{e(o.get("motivo", ""))}</div>',
    ]
    pills = []
    if o.get("tipo_detectado"):
        pills.append(f'<span class="pill">🏷️ {e(o["tipo_detectado"])}</span>')
    if o.get("verificado"):
        pills.append('<span class="pill">✅ anúncio confirmado no ar</span>')
    if pills:
        parts.append('<div class="tags">' + " ".join(pills) + "</div>")
    if o.get("verificado") is False:
        parts.append('<div class="alert">⚠️ Não consegui confirmar se o anúncio ainda está no ar (o site bloqueia a checagem '
                     'automática). Se abrir “página não encontrada”, ele já saiu do ar.</div>')
    if o.get("preco_busca"):
        parts.append(f'<div class="alert">ℹ️ A busca indicava {e(brl(o["preco_busca"]))}; usei o valor atual lido na página.</div>')
    elif o.get("preco") and o.get("preco_origem") == "busca":
        parts.append('<div class="alert">⚠️ Preço lido do resultado de busca; pode estar desatualizado. Confirme no anúncio.</div>')
    if o.get("tipo_flag"):
        parts.append(f'<div class="alert">⚠️ {e(o["tipo_flag"])}</div>')
    if not o.get("preco"):
        parts.append('<div class="warn">💲 Valor não identificado no anúncio — confirme no link.</div>')
    for a in o.get("alertas") or []:
        parts.append(f'<div class="alert">⚠️ {e(a)}</div>')
    parts.append(f'<a class="cta" href="{e(o["url"])}" target="_blank" rel="noopener">Abrir anúncio ↗</a></div>')
    return "".join(parts)


def usage_load():
    d = {"budget": {}, "since": {}, "runs": []}
    try:
        d.update(json.loads(USAGE_FILE.read_text()))
    except Exception:
        pass
    return d


def usage_save(d):
    try:
        d["runs"] = d["runs"][-500:]
        USAGE_FILE.write_text(json.dumps(d, ensure_ascii=False))
    except Exception:
        pass  # filesystem somente leitura: segue sem persistir


PHASES = {"extract": "IA · entender pedido", "collect": "Coletores diretos", "queries": "Busca web", "search": "Busca web",
          "native": "Busca nativa (IA)", "rank": "Ranking", "enrich": "Leitura dos anúncios",
          "select": "IA · escolher as 3", "answer": "IA · responder", "ask": "Resposta", "compose": "Resposta",
          "fail": "Resposta"}


def compute_eff(state, pin, pout):
    log = state["llm_log"]
    tin, tout = sum(x["tokens_in"] for x in log), sum(x["tokens_out"] for x in log)
    searches = sum(x.get("web_searches", 0) for x in log)
    # OpenAI cobra um bloco fixo de ~8.000 tokens de entrada por busca nos modelos "mini" (estimativa)
    extra_in = 8000 * searches if state["provider"] == "OpenAI" and "mini" in state["model"].lower() else 0
    cost_tok = (tin + extra_in) * pin / 1e6 + tout * pout / 1e6
    cost_search = searches * SEARCH_FEE + state.get("apify_items", 0) * APIFY_PRICE_1K / 1000
    phases = {}
    for t in state["trace"]:
        k = PHASES.get(t["nó"], t["nó"])
        phases[k] = phases.get(k, 0) + t["ms"]
    busca = sum(phases.get(k, 0) for k in ("Coletores diretos", "Busca web", "Busca nativa (IA)", "Leitura dos anúncios"))
    return {"ts": time.time(), "provider": state["provider"], "model": state["model"],
            "cost_usd": cost_tok + cost_search, "cost_tokens": cost_tok, "cost_search": cost_search,
            "tin": tin, "tout": tout, "searches": searches, "llm_calls": len([x for x in log if x["nó"] != "native"]),
            "wall_ms": state.get("wall_ms") or sum(phases.values()), "busca_ms": busca, "phases": phases,
            "opcoes": len(state["top3"]), "ddg_queries": len(state["search_log"]),
            "cache_hits": sum(1 for x in state["search_log"] if x.get("cache"))}


def usd(v):
    return "US$&nbsp;" + (f"{v:.4f}" if v < 0.1 else f"{v:.2f}").replace(".", ",")


def brl2(v):
    return "R$&nbsp;" + (f"{v:.3f}" if v < 0.1 else f"{v:.2f}").replace(".", ",")


def secs(ms):
    return f"{ms / 1000:.1f}<small>s</small>"


def tiles(items):
    h = '<div class="stats">'
    for lbl, val, sub in items:
        h += f'<div class="stat"><div class="lbl">{lbl}</div><div class="val">{val}</div>'
        h += (f'<div class="score">{sub}</div>' if sub else "") + "</div>"
    return h + "</div>"


# ---------------------------------------------------------------------------
# Avaliação de pagamento (à vista, financiamento, consórcio)
# ---------------------------------------------------------------------------
RATES_DATE_DEFAULT = "out/2026 (reportagens)"
BANKS_DEFAULT = [  # taxas mínimas nominais a.a. + TR; dependem de renda, relacionamento e entrada
    {"Banco": "Caixa", "Taxa a.a. (%)": 10.26, "Obs": "mín. c/ relacionamento, jun/2026; reajuste não confirmado"},
    {"Banco": "Banco do Brasil", "Taxa a.a. (%)": 11.60, "Obs": "mín., jun/2026; reajuste não confirmado"},
    {"Banco": "Santander", "Taxa a.a. (%)": 12.49, "Obs": "reajuste de out/2026"},
    {"Banco": "Itaú", "Taxa a.a. (%)": 12.95, "Obs": "reajuste de out/2026"},
    {"Banco": "Bradesco", "Taxa a.a. (%)": 15.00, "Obs": "reajuste de out/2026"},
]
CONS_DEFAULT = [  # taxa de administração total; fundo de reserva típico de 1% a 3%
    {"Administradora": "Caixa Consórcios", "Taxa adm. (%)": 18.0, "Prazo máx. (meses)": 200, "Fundo reserva (%)": 2.0},
    {"Administradora": "Porto Seguro", "Taxa adm. (%)": 20.0, "Prazo máx. (meses)": 200, "Fundo reserva (%)": 2.0},
    {"Administradora": "Ademicon", "Taxa adm. (%)": 18.0, "Prazo máx. (meses)": 180, "Fundo reserva (%)": 2.0},
    {"Administradora": "Itaú", "Taxa adm. (%)": 19.0, "Prazo máx. (meses)": 200, "Fundo reserva (%)": 2.0},
    {"Administradora": "Sicredi", "Taxa adm. (%)": 17.0, "Prazo máx. (meses)": 180, "Fundo reserva (%)": 2.0},
]


def _npv(flows, r):
    return sum(cf / (1 + r) ** t for t, cf in flows)


def irr_monthly(flows):
    """Menor taxa mensal > 0 que zera o fluxo [(mês, valor)]. Varre uma grade e refina por bisseção
    (o fluxo do consórcio tem várias trocas de sinal, então a bisseção direta não serve)."""
    if _npv(flows, 0.0) >= 0:
        return 0.0
    prev = 0.0
    for k in range(1, 401):  # até 20% ao mês, passos de 0,05%
        r = k * 0.0005
        if _npv(flows, r) >= 0:
            lo, hi = prev, r
            for _ in range(60):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if _npv(flows, mid) < 0 else (lo, mid)
            return (lo + hi) / 2
        prev = r
    return 0.0


def annualize(r_month):
    return ((1 + r_month) ** 12 - 1) * 100


def fin_calc(pv, n, taxa_aa, sistema, seg_pct_m, adm_m, tarifa, extra_aa=0.0, modo="prazo"):
    """Financiamento SAC ou Price (taxa nominal a.a.; juros mensais = taxa/12).
    extra_aa: amortização extra fixa, paga no 12º mês de cada ano sobre o saldo devedor.
    modo: "prazo" (mantém a parcela e quita antes) ou "parcela" (mantém o prazo e reduz a parcela)."""
    i = taxa_aa / 100 / 12
    amort_fix = pv / n
    pmt = (pv * i / (1 - (1 + i) ** -n)) if i > 0 else pv / n
    saldo, parcelas, extras, juros_tot, seg_tot = pv, [], [], 0.0, 0.0
    for t in range(1, n + 1):
        if saldo <= 0.005:
            break
        juros, seg = saldo * i, saldo * seg_pct_m / 100
        amort = amort_fix if sistema == "SAC" else pmt - juros
        amort = saldo if t >= n else min(amort, saldo)
        parcelas.append(amort + juros + seg + adm_m)
        juros_tot += juros
        seg_tot += seg
        saldo -= amort
        if extra_aa > 0 and t % 12 == 0 and saldo > 0.005 and t < n:
            ex = min(extra_aa, saldo)
            saldo -= ex
            extras.append((t, ex))
            if modo == "parcela" and saldo > 0.005:  # recalcula a parcela para o prazo restante
                rem = n - t
                amort_fix = saldo / rem
                pmt = (saldo * i / (1 - (1 + i) ** -rem)) if i > 0 else saldo / rem
    flows = [(0, pv - tarifa)] + [(k + 1, -x) for k, x in enumerate(parcelas)] + [(t, -ex) for t, ex in extras]
    return {"primeira": parcelas[0], "ultima": parcelas[-1], "total_parcelas": sum(parcelas),
            "extras": sum(ex for _, ex in extras), "juros": juros_tot, "seguros": seg_tot + adm_m * len(parcelas),
            "meses": len(parcelas), "cet": annualize(irr_monthly(flows))}


def cons_calc(carta, n, adm_pct, fr_pct, seg_pct_m, mes_cont):
    """Consórcio: parcela = (crédito + taxa adm + fundo de reserva)/prazo + seguro. CET considera a contemplação no mês informado."""
    if carta <= 0 or n < 2:
        return None
    adm, fr = carta * adm_pct / 100, carta * fr_pct / 100
    parcela = (carta + adm + fr) / n + carta * seg_pct_m / 100
    m = min(max(int(mes_cont), 1), n - 1)
    flows = [(m, carta)] + [(t, -parcela) for t in range(1, n + 1)]
    return {"parcela": parcela, "total": parcela * n, "adm": adm, "fr": fr, "mes": m,
            "cet": annualize(irr_monthly(flows))}


CART_FILE = Path(__file__).with_name("cart.json")


def cart_load():
    try:
        return json.loads(CART_FILE.read_text())
    except Exception:
        return []


def cart_save(items):
    try:
        CART_FILE.write_text(json.dumps(items, ensure_ascii=False))
    except Exception:
        pass  # filesystem somente leitura: o carrinho vale só na sessão (use o CSV para guardar)


def cart_key(url):
    return "cart_" + hashlib.md5(url.encode()).hexdigest()[:10]


CSS = """<style>
:root{--acc:#6366f1;--acc2:#0ea5e9;--line:rgba(128,128,128,.25);--soft:rgba(128,128,128,.07)}
.block-container{padding-top:2.2rem;max-width:1400px}
.hero{display:flex;align-items:center;gap:.9rem;margin:0 0 .8rem 0}
.hero .logo{font-size:1.6rem;width:3rem;height:3rem;display:grid;place-items:center;border-radius:14px;
 background:linear-gradient(135deg,var(--acc),var(--acc2));box-shadow:0 6px 18px rgba(99,102,241,.35)}
.hero h1{font-size:1.65rem;margin:0;padding:0;font-weight:700;letter-spacing:-.02em;line-height:1.2}
.hero p{margin:.1rem 0 0 0;opacity:.65;font-size:.9rem}
.card{border:1px solid var(--line);border-radius:16px;padding:1rem 1.1rem;margin:.2rem 0 .9rem 0;background:var(--soft);
 transition:box-shadow .2s,transform .2s}
.card:hover{box-shadow:0 8px 24px rgba(0,0,0,.14);transform:translateY(-1px)}
.card-top{display:flex;align-items:center;gap:.6rem}
.card h4{margin:0;font-size:1rem;line-height:1.3;font-weight:600;padding:0;flex:1;min-width:0}
.rank{width:1.7rem;height:1.7rem;border-radius:50%;display:grid;place-items:center;font-weight:700;font-size:.85rem;
 color:#fff;background:linear-gradient(135deg,var(--acc),var(--acc2));flex:none}
.pill{font-size:.7rem;padding:.15rem .55rem;border-radius:999px;border:1px solid var(--line);opacity:.85;white-space:nowrap;flex:none}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:.5rem;margin:.8rem 0}
.stat{border:1px solid var(--line);border-radius:12px;padding:.5rem .65rem;background:rgba(128,128,128,.05);min-width:0}
.stat .lbl{font-size:.66rem;text-transform:uppercase;letter-spacing:.07em;opacity:.6}
.stat .val{font-size:1.08rem;font-weight:700;line-height:1.35;overflow-wrap:anywhere}
.val small{font-size:.62em;font-weight:600;opacity:.75;margin-left:.1rem}
.muted{font-weight:500;opacity:.55;font-size:.82rem}
.score{font-size:.75rem;opacity:.75}
.tags{margin:.3rem 0}
.bar{height:6px;border-radius:99px;background:var(--line);overflow:hidden;margin:.25rem 0 .1rem}
.bar>i{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,var(--acc),var(--acc2))}
.why{font-size:.9rem;margin:.6rem 0 .3rem 0;line-height:1.45}
.warn{font-size:.82rem;margin:.4rem 0;padding:.45rem .65rem;border-radius:10px;background:rgba(245,158,11,.14);
 border:1px solid rgba(245,158,11,.4)}
.alert{font-size:.8rem;opacity:.8;margin:.2rem 0}
.cta{display:block;text-align:center;margin-top:.8rem;padding:.55rem;border-radius:10px;text-decoration:none!important;
 font-weight:600;color:#fff!important;background:linear-gradient(135deg,var(--acc),var(--acc2));transition:filter .2s}
.cta:hover{filter:brightness(1.1)}
.empty{border:1.5px dashed var(--line);border-radius:16px;padding:2.2rem 1rem;text-align:center;opacity:.7}
[data-testid="stChatMessage"]{border-radius:14px}
button[role="tab"]{font-weight:600}
[data-testid="stSidebar"] h2{font-size:1.1rem}
</style>"""


def first_area(text):
    vals = [int(m) for m in AREA_RE.findall(text or "")]
    vals = [v for v in vals if 10 <= v <= 2000]
    return vals[0] if vals else None


def site_name(url):
    host = urlparse(url).netloc.replace("www.", "")
    for name, dom in SITES.items():
        if dom in host:
            return name
    return host


DDG_CFG = {"backend": "auto", "proxy": None}  # ajustado pela barra lateral / secrets (DDG_PROXY)
ENGINE_KEYS = {"Serper (Google)": "SERPER_API_KEY", "Tavily": "TAVILY_API_KEY", "SearXNG": "SEARXNG_URL",
               "Brave Search": "BRAVE_API_KEY"}


def ddg(query, n=8, backends=None):
    """Busca no DuckDuckGo (via ddgs). 'No results found' = busca vazia (não é falha): devolve [] para tentar outra variante."""
    try:
        from ddgs import DDGS
    except ImportError:
        from duckduckgo_search import DDGS
    if backends is None:
        backends = ("auto", "bing") if DDG_CFG["backend"] == "auto" else (DDG_CFG["backend"],)
    last, answered = None, False
    for backend in backends:  # se um backend vier vazio/der timeout, tenta o próximo
        try:
            kw = {"timeout": 10}
            if DDG_CFG["proxy"]:
                kw["proxy"] = DDG_CFG["proxy"]
            with DDGS(**kw) as d:
                try:
                    res = list(d.text(query, region="br-pt", max_results=n, backend=backend))
                except TypeError:  # versão antiga da lib, sem parâmetro backend
                    res = list(d.text(query, region="br-pt", max_results=n))
            answered = True
            if res:
                return res
        except Exception as e:
            if "no results" in str(e).lower():
                answered = True
                continue
            last = e
            time.sleep(1)
    if last and not answered:
        raise last  # só é erro se nenhum backend chegou a responder
    return []


def serper_search(query, n=8):
    """Resultados do Google via Serper.dev (precisa de SERPER_API_KEY nos secrets)."""
    r = requests.post("https://google.serper.dev/search", timeout=10,
                      headers={"X-API-KEY": secret("SERPER_API_KEY"), "Content-Type": "application/json"},
                      json={"q": query, "gl": "br", "hl": "pt-br", "num": n})
    r.raise_for_status()
    return [{"href": x["link"], "title": x.get("title", ""), "body": x.get("snippet", "")}
            for x in r.json().get("organic", []) if x.get("link")]


def brave_search(query, n=8):
    """Brave Search API (precisa de BRAVE_API_KEY nos secrets)."""
    r = requests.get("https://api.search.brave.com/res/v1/web/search", timeout=10,
                     params={"q": query, "country": "br", "search_lang": "pt", "count": n},
                     headers={"X-Subscription-Token": secret("BRAVE_API_KEY"), "Accept": "application/json"})
    r.raise_for_status()
    return [{"href": x["url"], "title": x.get("title", ""), "body": x.get("description", "")}
            for x in r.json().get("web", {}).get("results", []) if x.get("url")]


def tavily_search(query, n=8):
    """Tavily (precisa de TAVILY_API_KEY). Plano gratuito com créditos mensais; 1 crédito por busca básica."""
    key = secret("TAVILY_API_KEY")
    r = requests.post("https://api.tavily.com/search", timeout=15,
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                      json={"api_key": key, "query": query, "max_results": n, "search_depth": "basic", "country": "brazil"})
    r.raise_for_status()
    return [{"href": x["url"], "title": x.get("title", ""), "body": x.get("content", "")}
            for x in r.json().get("results", []) if x.get("url")]


def searxng_search(query, n=8):
    """Instância SearXNG (SEARXNG_URL, ex.: https://minha-instancia.com). Gratuito se você hospedar; precisa do formato json ativo."""
    base = secret("SEARXNG_URL").rstrip("/")
    r = requests.get(f"{base}/search", timeout=12, params={"q": query, "format": "json", "language": "pt-BR"},
                     headers=UA)
    r.raise_for_status()
    return [{"href": x["url"], "title": x.get("title", ""), "body": x.get("content", "")}
            for x in r.json().get("results", [])[:n] if x.get("url")]


ENGINES = {"DuckDuckGo": ddg, "Serper (Google)": serper_search, "Tavily": tavily_search, "SearXNG": searxng_search,
           "Brave Search": brave_search}


def search_web(query, engines, n=8):
    """Tenta os motores na ordem. Só levanta erro se NENHUM respondeu (vazio conta como resposta)."""
    last, answered = None, False
    for name in engines:
        try:
            res = ENGINES[name](query, n)
            answered = True
            if res:
                return res
        except Exception as e:
            if "no results" in str(e).lower():
                answered = True
                continue
            last = e
    if last and not answered:
        raise last
    return []


JSON_PRICE = [re.compile(x, re.I) for x in (
    r'"(?:rentPrice|salePrice|price|totalCost|rent|listingPrice)"\s*:\s*"?(\d{3,9})',
    r'product:price:amount"[^>]*content="(\d[\d.]*)"', r'itemprop="price"[^>]*content="(\d[\d.]*)"')]
JSON_AREA = [re.compile(x, re.I) for x in (
    r'"(?:usableAreas?|area|totalArea|livingArea|useableArea)"\s*:\s*\[?\s*"?(\d{2,4})',
    r'itemprop="floorSize"[^>]*content="(\d{2,4})')]


SOFT404 = ("pagina nao encontrada", "anuncio nao encontrado", "imovel nao encontrado", "nao esta mais disponivel",
           "anuncio expirado", "anuncio indisponivel", "anuncio foi removido", "pagina nao existe", "nao encontramos",
           "erro 404", "error 404", "imovel indisponivel", "anuncio desativado", "esta pagina nao foi encontrada")
BLOCKED_HINTS = ("captcha", "just a moment", "access denied", "acesso negado", "are you a robot", "voce e humano")


def http_get(url):
    """GET com impressão digital de navegador (curl_cffi), se instalado; senão requests. Ajuda com sites que bloqueiam robôs."""
    try:
        from curl_cffi import requests as creq
    except ImportError:
        return requests.get(url, headers=UA, timeout=8, allow_redirects=True)
    return creq.get(url, headers={"Accept-Language": "pt-BR,pt;q=0.9"}, impersonate="chrome", timeout=8,
                    allow_redirects=True)


def _walk_prices(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("price", "lowPrice") and isinstance(v, (int, float, str)):
                try:
                    out.append(int(float(str(v).replace(",", "."))))
                except ValueError:
                    pass
            else:
                _walk_prices(v, out)
    elif isinstance(obj, list):
        for x in obj:
            _walk_prices(x, out)


def ld_price(html):
    """Preço nos dados estruturados (JSON-LD) do anúncio: a fonte mais confiável."""
    vals = []
    for blk in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            _walk_prices(json.loads(blk), vals)
        except ValueError:
            pass
    vals = [v for v in vals if v >= 300]
    return vals[0] if vals else None


def json_price(html):
    """Preço mais repetido nos campos JSON da página. O do próprio anúncio aparece várias vezes; o de imóveis
    'semelhantes' aparece uma vez, então o valor mais frequente tende a ser o certo."""
    from collections import Counter

    vals = [int(float(x)) for rx in JSON_PRICE for x in rx.findall(html)]
    vals = [v for v in vals if v >= 300]
    return Counter(vals).most_common(1)[0][0] if vals else None


SOFT404 = ("pagina nao encontrada", "anuncio nao encontrado", "imovel nao encontrado", "nao esta mais disponivel",
           "anuncio expirado", "anuncio indisponivel", "anuncio foi removido", "pagina nao existe", "nao encontramos",
           "erro 404", "error 404", "imovel indisponivel", "anuncio desativado", "esta pagina nao foi encontrada")
BLOCKED_HINTS = ("captcha", "just a moment", "access denied", "acesso negado", "are you a robot", "voce e humano")


def fetch_meta(url):
    """Abre o anúncio: confirma se está no ar (vivo=True/False/None se bloqueado) e lê preço e área ATUAIS da página."""
    r = http_get(url)
    out = {"status": r.status_code, "final_url": str(r.url), "title": "", "desc": "", "preco": None, "area": None,
           "origem": "", "vivo": None}
    if r.status_code in (404, 410):
        out["vivo"] = False
        return out
    if r.status_code >= 400:  # 403/429/5xx: o site bloqueou a checagem; não dá para saber
        return out
    html = r.text[:900_000]
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    desc = re.search(r'<meta[^>]+(?:og:description|name="description")[^>]+content="([^"]+)"', html, re.I)
    out["title"] = (title.group(1).strip() if title else "")[:160]
    out["desc"] = (desc.group(1).strip() if desc else "")[:300]
    head = f"{out['title']} {out['desc']}"
    body = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html, flags=re.S | re.I)
    body = re.sub(r"\s+", " ", body)[:3000]
    probe = norm(f"{head} {body[:2500]}").replace("-", " ")
    if any(h in probe for h in BLOCKED_HINTS):
        return out  # página de verificação anti-robô
    if any(x in probe for x in SOFT404):
        out["vivo"] = False  # "200 OK" com mensagem de anúncio não encontrado/expirado
        return out
    out["vivo"] = bool(is_listing_url(str(r.url)))  # redirecionou para busca/home = anúncio saiu do ar
    # ordem de confiança: dados estruturados (JSON-LD) > título/descrição > JSON da página (mais frequente) > corpo
    for origem, fn in (("JSON-LD", lambda: ld_price(html)), ("título/descrição", lambda: first_price(head)),
                       ("JSON da página", lambda: json_price(html)), ("corpo da página", lambda: first_price(body))):
        pr = fn()
        if pr:
            out["preco"], out["origem"] = pr, origem
            break
    ar = first_area(head)
    if not ar:
        for rx in JSON_AREA:
            m = rx.search(html)
            if m:
                ar = int(m.group(1))
                break
    out["area"] = ar or first_area(body)
    return out


# ----------------------------------------------------------------------------
# Coletores diretos (páginas de busca dos portais, API glue e Apify)
# ----------------------------------------------------------------------------
class _SafeDict(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def ensure_fin(p):
    if "_finalidade_inferida" not in p:
        p["_finalidade_inferida"] = not p.get("finalidade")
    p["finalidade"] = p.get("finalidade") or ("alugar" if p["valor_max"] <= 20000 else "comprar")
    return p["finalidade"]


def coll_ctx(p, uf_default="sp"):
    fin = ensure_fin(p)
    uf = CITY_UF.get(norm(p.get("cidade")), (uf_default or "sp").lower())
    rent = fin == "alugar"
    return _SafeDict(bairro=p.get("bairro", ""), cidade=p.get("cidade", ""), bairro_slug=norm(p.get("bairro")),
                     cidade_slug=norm(p.get("cidade")), uf=uf, UF=uf.upper(), estado=UF_NAMES.get(uf, ""),
                     alugar_comprar="alugar" if rent else "comprar", aluguel_venda="aluguel" if rent else "venda",
                     para_alugar_a_venda="para-alugar" if rent else "a-venda", business="RENTAL" if rent else "SALE",
                     tipo=p.get("tipo") or "", tipo_path=TIPO_PATH.get(p.get("tipo") or "", ""), valor_max=int(p["valor_max"]), area_min=int(p["area_m2"]) - AREA_TOL_DOWN)


def _first(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            v = d[k]
            if isinstance(v, list):
                v = v[0] if v and not isinstance(v[0], (dict, list)) else None
            elif isinstance(v, dict):
                v = v.get("value") or v.get("amount") or v.get("price")
            if v not in (None, ""):
                return v
    return None


def _num(v):
    try:
        return int(float(str(v).replace("R$", "").replace(".", "").replace(",", ".").strip())) if isinstance(v, str) \
            else int(float(v))
    except (TypeError, ValueError):
        return None


URL_KEYS = ("url", "link", "href", "canonicalUrl", "permalink", "listingUrl", "detailUrl", "urlImovel")
RENT_KEYS = ("rentPrice", "rent", "aluguel", "valorAluguel", "monthlyRent", "rentValue")
SALE_KEYS = ("salePrice", "valorVenda", "sellPrice")
ANY_PRICE_KEYS = ("price", "preco", "valor", "listingPrice", "totalPrice")
AREA_KEYS = ("usableAreas", "usableArea", "area", "areaUtil", "area_util", "privateArea", "livingArea", "totalArea",
             "totalAreas", "areaM2", "m2", "floorSize")
TITLE_KEYS = ("title", "name", "titulo", "headline")
TYPE_KEYS = ("type", "unitTypes", "propertyType", "tipo", "houseType")
HOOD_KEYS = ("neighbourhood", "neighborhood", "bairro", "regionName")
CITY_KEYS = ("city", "cidade", "addressLocality")


def listing_from_dict(d, base, fin, site):
    """Tenta ler um anúncio (url, preço, área...) de um objeto JSON qualquer. Devolve None se não parecer anúncio."""
    url = _first(d, URL_KEYS)
    if isinstance(url, dict):
        url = url.get("href")
    if not url and "quintoandar" in base and str(d.get("id", "")).isdigit():
        url = f"https://www.quintoandar.com.br/imovel/{d['id']}/{'alugar' if fin == 'alugar' else 'comprar'}"
    if not isinstance(url, str):
        return None
    url = urljoin(base, url)
    if not is_listing_url(url):
        return None
    price = None
    for pi in d.get("pricingInfos") or []:  # formato ZAP/Viva Real
        if isinstance(pi, dict) and pi.get("businessType") == ("RENTAL" if fin == "alugar" else "SALE"):
            price = _num(pi.get("price"))
    offers = d.get("offers")
    if price is None and isinstance(offers, dict):
        price = _num(offers.get("price") or offers.get("lowPrice"))
    if price is None:
        keys = (RENT_KEYS if fin == "alugar" else SALE_KEYS) + ANY_PRICE_KEYS
        price = _num(_first(d, keys))
    area = _num(_first(d, AREA_KEYS))
    if area is not None and not 10 <= area <= 5000:
        area = None
    if not price and not area:
        return None
    tipo = _first(d, TYPE_KEYS)
    tipo = GLUE_TIPOS.get(str(tipo), str(tipo or "")).lower()
    addr = d.get("address") if isinstance(d.get("address"), dict) else d
    hood, city = _first(addr, HOOD_KEYS) or _first(d, HOOD_KEYS), _first(addr, CITY_KEYS) or _first(d, CITY_KEYS)
    title = str(_first(d, TITLE_KEYS) or "").strip()
    quartos = _num(_first(d, ("bedrooms", "quartos", "dormitorios", "rooms")))
    label = " ".join(x for x in (tipo.capitalize() if tipo else "Imóvel", f"{area} m²" if area else "",
                                 f"em {hood}" if hood else "") if x)
    return {"url": url, "fonte": site, "titulo": (title or label)[:160],
            "trecho": f"{tipo} {label}. {hood or ''}, {city or ''}. {quartos or ''} quartos"[:350],
            "preco": price, "area": area, "quartos": quartos, "cidade_item": str(city or ""), "bairro_item": str(hood or "")}


def _walk_json(obj, found, budget):
    if budget[0] <= 0:
        return
    budget[0] -= 1
    if isinstance(obj, dict):
        found.append(obj)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _walk_json(v, found, budget)
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, (dict, list)):
                _walk_json(v, found, budget)


def extract_listings(html, base, fin, site):
    """Extrai anúncios de uma página de busca: JSON-LD > dados JSON embutidos (Next.js etc.) > links da página."""
    out = {}
    blobs = re.findall(r'<script[^>]+type="application/(?:ld\+)?json"[^>]*>(.*?)</script>', html, re.S | re.I)
    blobs += re.findall(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S | re.I)
    blobs += re.findall(r'window\.__(?:INITIAL_STATE|PRELOADED_STATE|NUXT|APOLLO_STATE)__\s*=\s*(\{.*?\});?\s*</script>',
                        html, re.S)
    for b in blobs:
        try:
            data = json.loads(b)
        except ValueError:
            continue
        dicts = []
        _walk_json(data, dicts, [200_000])
        for d in dicts:
            it = listing_from_dict(d, base, fin, site)
            if it and (it["url"] not in out or (it["preco"] and not out[it["url"]]["preco"])):
                out[it["url"]] = it
    if len(out) < 3:  # sem dados estruturados: lê os links de anúncio e o texto ao redor
        for m in re.finditer(r'<a\b[^>]*href="([^"#]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
            url = urljoin(base, m.group(1))
            if url in out or not is_listing_url(url) or urlparse(url).netloc.replace("www.", "") not in base:
                continue
            ctx = re.sub(r"<[^>]+>", " ", html[m.start():m.end() + 1500])
            ctx = re.sub(r"\s+", " ", ctx)[:400]
            pr, ar = first_price(ctx), first_area(ctx)
            inner = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip()
            title = inner if len(inner) >= 8 else ctx
            if ar and str(ar) not in title:
                title += f" · {ar} m²"
            if pr or ar:
                out[url] = {"url": url, "fonte": site, "titulo": title[:120], "trecho": ctx, "preco": pr, "area": ar,
                            "quartos": None, "cidade_item": ""}
    return list(out.values())


def collect_page(site, tmpl, ctx, fin):
    if site in ("QuintoAndar", "Pilar Homes") and "{tipo_path}" not in tmpl:
        tmpl += "{tipo_path}"
    tries = [tmpl]
    if "{tipo_path}" in tmpl:  # página filtrada por tipo às vezes vem sem dados embutidos: tenta também a página geral
        tries.append(tmpl.replace("{tipo_path}", ""))
    last = ""
    for t in tries:
        url = t.format_map(ctx)
        r = http_get(url)
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}{' (bloqueio)' if r.status_code in (403, 429) else ''}")
        probe = norm(r.text[:3000]).replace("-", " ")
        if any(h in probe for h in BLOCKED_HINTS):
            raise RuntimeError("página anti-robô (captcha)")
        items = extract_listings(r.text[:3_000_000], str(r.url), fin, site)
        if items:
            return items, url + ("" if t == tries[0] else " [sem filtro de tipo]")
        last = url
    return [], last


TIPO_PATH = {"apartamento": "/apartamento", "casa": "/casa", "casa de vila": "/casa", "sobrado": "/casa",
             "casa de condomínio": "/casa", "cobertura": "/cobertura"}
GLUE_PAGES = 3      # páginas por consulta
GLUE_UNIT = {"apartamento": "APARTMENT", "casa": "HOME", "casa de condomínio": "CONDOMINIUM", "cobertura": "PENTHOUSE",
             "casa de vila": "VILLAGE_HOUSE", "sobrado": "TWO_STORY_HOUSE", "studio/kitnet": "KITNET"}


def collect_glue(site, ctx, fin):
    """API interna de ZAP/Viva Real. Pede já filtrado (preço máximo, área mínima, tipo) e pagina; se o filtro der erro, repete sem ele."""
    api, dom = GLUE_COLLECTORS[site]
    base = {"business": ctx["business"], "listingType": "USED", "categoryPage": "RESULT", "size": 24,
            "addressCountry": "Brasil", "addressState": ctx["estado"], "addressCity": ctx["cidade"],
            "addressNeighborhood": ctx["bairro"]}
    filt = {"priceMax": int(ctx["valor_max"] * (1 + PRICE_TOL)), "usableAreasMin": int(ctx["area_min"])}
    t = ctx.get("tipo")
    if t in ("casa de vila", "sobrado"):
        filt["unitTypes"], filt["unitSubTypes"] = "HOME", GLUE_UNIT[t]
    elif GLUE_UNIT.get(t):
        filt["unitTypes"] = GLUE_UNIT[t]
    hdr = {"x-domain": dom, "Origin": f"https://{dom}", "Referer": f"https://{dom}/", "Accept": "application/json"}

    def get(params):
        try:
            from curl_cffi import requests as creq
            return creq.get(api, params=params, headers=hdr, impersonate="chrome", timeout=10)
        except ImportError:
            return requests.get(api, params=params, headers={**UA, **hdr}, timeout=10)

    out, seen, note = [], set(), "filtrado"
    for pg in range(GLUE_PAGES):
        params = {**base, **filt, "from": len(seen)}
        r = get(params)
        if r.status_code in (400, 422) and filt:  # filtro não aceito: tenta sem ele
            filt, note = {}, "sem filtros (API recusou)"
            r = get({**base, "from": len(seen)})
        if r.status_code >= 400:
            if pg:
                break
            raise RuntimeError(f"HTTP {r.status_code}{' (bloqueio do Cloudflare)' if r.status_code in (403, 429, 503) else ''}")
        rows = (((r.json() or {}).get("search") or {}).get("result") or {}).get("listings") or []
        new = 0
        for row in rows:
            L = dict(row.get("listing") or {})
            href = (row.get("link") or {}).get("href")
            if href:
                L["url"] = href
            it = listing_from_dict(L, f"https://{dom}", fin, site)
            if it and it["url"] not in seen:
                seen.add(it["url"])
                out.append(it)
                new += 1
        if not rows or not new:
            break
    return out, f"{api}?addressCity={ctx['cidade']}&addressNeighborhood={ctx['bairro']} [{note}, {len(out)} anúncios]"


def _fill(obj, ctx):
    if isinstance(obj, str):
        return obj.format_map(ctx)
    if isinstance(obj, list):
        return [_fill(x, ctx) for x in obj]
    if isinstance(obj, dict):
        return {k: _fill(v, ctx) for k, v in obj.items()}
    return obj


def collect_apify(site, actor, input_tmpl, ctx, fin):
    """Roda um ator do Apify (proxies residenciais; contorna bloqueios). Precisa de APIFY_TOKEN nos secrets. Pago por item."""
    body = _fill(json.loads(input_tmpl or APIFY_DEFAULT_INPUT), ctx)
    r = requests.post(f"https://api.apify.com/v2/acts/{actor.strip().replace('/', '~')}/run-sync-get-dataset-items",
                      params={"token": secret("APIFY_TOKEN"), "timeout": 150, "maxItems": 40, "clean": 1},
                      json=body, timeout=170)
    if r.status_code >= 400:
        raise RuntimeError(f"Apify HTTP {r.status_code}: {r.text[:120]}")
    items = r.json() if isinstance(r.json(), list) else []
    out = []
    dom = SITES.get(site, "")
    for d in items:
        if isinstance(d, dict):
            it = listing_from_dict(d, f"https://www.{dom}", fin, site)
            if it:
                out.append(it)
    return out, f"apify:{actor}", len(items)


def run_collectors(p, sites, cfg):
    """Roda os coletores dos sites marcados, em paralelo. Devolve (anúncios, log, itens cobrados no Apify)."""
    ctx = coll_ctx(p, cfg.get("uf"))
    fin = p["finalidade"]
    jobs = []
    for site in sites:
        ap = (cfg.get("apify") or {}).get(site) or {}
        if cfg.get("apify_on") and ap.get("actor"):
            ctx_site = _SafeDict(ctx, search_url=(cfg.get("pages", {}).get(site) or "").format_map(ctx))
            jobs.append((site, "Apify", lambda site=site, ap=ap, c=ctx_site: collect_apify(site, ap["actor"], ap.get("input"), c, fin)))
        elif site in GLUE_COLLECTORS and cfg.get("glue_on", True):
            jobs.append((site, "API glue", lambda site=site: collect_glue(site, ctx, fin)))
        elif (cfg.get("pages") or {}).get(site):
            jobs.append((site, "Página de busca", lambda site=site: collect_page(site, cfg["pages"][site], ctx, fin)))

    def run(job):
        site, metodo, fn = job
        t0 = time.perf_counter()
        key = f"coll2:{site}:{metodo}:{json.dumps(dict(ctx), sort_keys=True, ensure_ascii=False)}"
        try:
            res, hit = cached(key, fn)
            items, where = res[0], res[1]
            billed = res[2] if len(res) > 2 and not hit else 0
            if not items:
                CACHE.pop(key, None)
            return items, {"site": site, "método": metodo, "status": "✅ ok" if items else "⚠️ 0 anúncios",
                           "anúncios": len(items), "cache": hit, "ms": round((time.perf_counter() - t0) * 1000),
                           "erro": "", "url": where}, billed
        except Exception as e:
            return [], {"site": site, "método": metodo, "status": "❌ falhou", "anúncios": 0, "cache": False,
                        "ms": round((time.perf_counter() - t0) * 1000), "erro": f"{type(e).__name__}: {str(e)[:120]}",
                        "url": ""}, 0

    items, log, billed = [], [], 0
    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        for it, lg, b in ex.map(run, jobs):
            items += it
            log.append(lg)
            billed += b
    return items, log, billed


# ----------------------------------------------------------------------------
# Nós do grafo
# ----------------------------------------------------------------------------
def n_extract(s):
    prof = s["profile"]
    msg = s["user_msg"]
    system = "Você extrai critérios de busca imobiliária no Brasil. Responda SOMENTE com JSON válido."
    user = (
        f"Perfil atual: {json.dumps(prof, ensure_ascii=False)}\n"
        f"Mensagem do usuário: {msg}\n\n"
        "Retorne JSON com as chaves: intent ('busca' se o usuário informa/ajusta critérios ou pede nova busca; "
        "'conversa' se é dúvida/comentário sobre opções já mostradas), bairro, cidade, valor_max (número em reais; "
        "'3 mil' = 3000), finalidade ('alugar' ou 'comprar' ou null), area_m2 (número), quartos (número), vagas (número), tipo ('apartamento', 'casa', 'casa de vila', 'sobrado', 'casa de condomínio', 'cobertura', 'studio/kitnet', 'terreno' ou null), "
        "extras (texto curto com outras preferências, ex: aceita pet, andar alto). Use null para o que não foi informado."
    )
    try:
        data = parse_json(llm(s, "extract", system, user, max_tokens=1500, as_json=True))
    except Exception as e:
        s["errors"].append(f"[extract] fallback regex ({e}){hint(e)}")
        data = {"intent": "busca", "valor_max": first_price(msg), "area_m2": first_area(msg), "tipo": canon_tipo(msg)}
    for k in ["bairro", "cidade", "valor_max", "finalidade", "area_m2", "quartos", "vagas", "extras"]:
        v = data.get(k)
        if v not in (None, "", 0):
            prof[k] = v
    if canon_tipo(data.get("tipo")):
        prof["tipo"] = canon_tipo(data["tipo"])
    if data.get("finalidade"):
        prof["_finalidade_inferida"] = False
    prof.setdefault("cidade", s["cidade_default"])
    s["intent"] = data.get("intent", "busca")
    if s["intent"] == "conversa" and not s["top3"] and not any(prof.get(k) for k in ("bairro", "valor_max")):
        s["intent"] = "busca"
    s["missing"] = [lbl for k, lbl in [("bairro", "bairro"), ("valor_max", "valor máximo"), ("area_m2", "tamanho (m²)")]
                    if not prof.get(k)]
    return f"intent={s['intent']} missing={s['missing']}"


def r_after_extract(s):
    if s["intent"] == "conversa":
        return "answer"
    return "ask" if s["missing"] else "collect"


def n_ask(s):
    falta = ", ".join(s["missing"])
    s["reply"] = (f"Para buscar, ainda preciso de: **{falta}**. "
                  "Pode também me contar quartos, vagas, se aceita pet ou outras preferências.")
    return "pediu dados faltantes (sem LLM)"


def n_answer(s):
    ctx = json.dumps(s["top3"], ensure_ascii=False)[:4000]
    hist = "\n".join(f"{m['role']}: {m['content'][:400]}" for m in s["history"][-6:])
    system = ("Você é um corretor de imóveis prestativo. Responda em português, curto e direto, usando apenas as "
              "opções fornecidas. Se faltar informação, diga que precisa confirmar no anúncio.")
    s["reply"] = llm(s, "answer", system, f"Opções atuais: {ctx}\nHistórico:\n{hist}\nPergunta: {s['user_msg']}",
                     max_tokens=1500)
    return "resposta de acompanhamento"


def n_collect(s):
    """1ª fonte: páginas de busca dos próprios portais. Dezenas de anúncios atuais, com preço e área, sem buscador."""
    cfg = s.get("coll_cfg") or {}
    if not cfg.get("on", True):
        return "coletores diretos desligados"
    p = s["profile"]
    items, log, billed = run_collectors(p, s["sites"], cfg)
    s["collect_log"], s["apify_items"] = log, s.get("apify_items", 0) + billed
    per_site = {}
    for it in items:
        if it["url"] in s["raw"]:
            continue
        city = it.pop("cidade_item", "")
        hood = it.pop("bairro_item", "")
        if hood and norm(p["bairro"]) not in norm(hood) and norm(hood) not in norm(p["bairro"]):
            s["dropped"].append({"url": it["url"], "motivo": f"bairro diferente do pedido ({hood} ≠ {p['bairro']})"})
            continue
        it["trecho"] = f"{it['trecho']} {city or p['cidade']}"  # a busca foi feita na cidade pedida
        it.update({"direto": True, "verificado": True, "preco_origem": "portal"})
        s["raw"][it["url"]] = it
        per_site[it["fonte"]] = per_site.get(it["fonte"], 0) + 1
    s["collected_sites"] = {k for k, v in per_site.items() if v >= 3}
    min_area = int(p["area_m2"]) - AREA_TOL_DOWN
    s["direct_ok"] = sum(1 for it in s["raw"].values() if it.get("direto") and (not it["area"] or it["area"] >= min_area)
                         and (not it["preco"] or it["preco"] <= p["valor_max"] * (1 + PRICE_TOL)))
    falhas = sum(1 for x in log if x["erro"])
    return (f"{sum(per_site.values())} anúncios diretos de {len(per_site)} site(s); {s['direct_ok']} dentro dos critérios; "
            f"{falhas} coletor(es) falharam")


def r_after_collect(s):
    # com anúncios diretos suficientes, nem consulta buscador: economiza tempo e evita o fallback pago
    return "rank" if s.get("direct_ok", 0) >= 8 else "queries"


def n_queries(s):
    p, mode = s["profile"], s["attempt"]
    fin = ensure_fin(p)
    tq = TIPO_QUERY.get(p.get("tipo"), p.get("tipo") or "imóvel")
    base = f"{fin} {tq} {p['bairro']} {p['cidade']}"
    area, val = int(p["area_m2"]), int(p["valor_max"])
    extras = f" {int(p['quartos'])} quartos" if p.get("quartos") else ""
    names = [n for n in s["sites"] if n not in s.get("collected_sites", set())]  # já cobertos pelo coletor direto
    # até 4 sites: uma busca por site. Mais que isso: lotes de 3 sites com OR, para não estourar o limite do DuckDuckGo
    groups = [[n] for n in names] if len(names) <= 4 else [names[i:i + 3] for i in range(0, len(names), 3)]
    qs = []
    for g in [g for g in groups if g]:
        with_path = " OR ".join(f"site:{SITES[n]}{SITE_PATH.get(SITES[n], '')}" for n in g)
        no_path = " OR ".join(f"site:{SITES[n]}" for n in g)
        if len(g) > 1:
            with_path, no_path = f"({with_path})", f"({no_path})"
        # variantes da mais específica para a mais simples: se uma vier vazia, tenta a próxima
        v = ([f"{with_path} {base} {area} m2{extras}"] if mode == 0 else [])
        v += [f"{with_path} {base}", f"{no_path} {base}", f"{base} {' '.join(g)}"]
        qs.append((" + ".join(g), list(dict.fromkeys(v))))
    web = ([f"{base} {area} m2 até R$ {val}{extras}"] if mode == 0 else []) + [f"{base} até R$ {val}", f"{base} anúncio"]
    qs.append(("Web", web))
    s["queries"] = qs
    s["attempt"] += 1
    return f"{len(qs)} buscas para {len(names)} sites, até {max(len(v) for _, v in qs)} variantes cada (modo {'relaxado' if mode else 'estrito'})"


def n_search(s):
    eng = list(s.get("engines") or [])
    if "DuckDuckGo" in eng and time.time() < CACHE.get("ddg_down_until", 0):
        eng.remove("DuckDuckGo")  # pausado: deu timeout/bloqueio há pouco; não perde tempo tentando de novo
        s["ddg_paused"] = True
    s["engines"] = eng
    if not eng:
        s["search_log"].append({"site": "—", "tentativa": 0, "query": "", "resultados": 0, "cache": False, "erro": "",
                                "obs": "nenhum motor de busca ativo (DuckDuckGo pausado ou motor = IA)"})
        return "sem motor de busca ativo; segue para a busca nativa da IA"

    def one(item):
        name, variants = item
        res, log = [], []
        for i, q in enumerate(variants):
            if s.get("ddg_down"):  # disjuntor: os motores já falharam várias vezes nesta consulta
                log.append({"site": name, "tentativa": i + 1, "query": q, "resultados": 0, "cache": False, "erro": "",
                            "obs": "pulada: motor de busca indisponível"})
                break
            try:
                ck = "web:" + "|".join(eng) + ":" + q
                res, hit = cached(ck, lambda q=q: (time.sleep(random.uniform(0.2, 0.6)), search_web(q, eng))[1])
                if not res:
                    CACHE.pop(ck, None)  # não guarda busca vazia no cache
                log.append({"site": name, "tentativa": i + 1, "query": q, "resultados": len(res), "cache": hit, "erro": ""})
                if res:
                    break  # achou resultados: não precisa das variantes mais simples
            except Exception as e:  # erro real (timeout/bloqueio): não insiste nesta busca
                s["ddg_errs"] = s.get("ddg_errs", 0) + 1
                if s["ddg_errs"] >= 2:
                    s["ddg_down"] = True
                    if "DuckDuckGo" in eng:
                        CACHE["ddg_down_until"] = time.time() + 600  # pausa de 10 min nas próximas consultas
                log.append({"site": name, "tentativa": i + 1, "query": q, "resultados": 0, "cache": False,
                            "erro": f"{type(e).__name__}: {str(e)[:120]}"})
                break
        return res, log

    hits, errs = 0, []
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        for res, log in ex.map(one, s["queries"]):
            s["search_log"].extend(log)
            hits += sum(1 for x in log if x["cache"])
            errs += [x["erro"] for x in log if x["erro"]]
            for r in res:
                url = r.get("href", "")
                if url and url not in s["raw"]:
                    s["raw"][url] = {"url": url, "fonte": site_name(url), "titulo": r.get("title", ""),
                                     "trecho": r.get("body", "")}
    s["search_errors"] = s.get("search_errors", []) + errs
    rescue = s["native_fb"] and not s["native_used"]
    if errs and not s["raw"] and not rescue:  # sem resultados e sem plano B: avisa, mas não derruba o fluxo
        s["errors"].append(f"[search] A busca falhou em {len(errs)} consulta(s): {errs[0]}")
    return (f"{len(s['raw'])} URLs únicas ({hits} do cache, {len(errs)} falhas, {len(s['search_log'])} tentativas"
            f"{', motor de busca indisponível (pausado por 10 min)' if s.get('ddg_down') else ''})")


def r_after_search(s):
    # DuckDuckGo não trouxe nada (bloqueio/timeout) -> busca nativa da IA, no máximo 1 vez
    return "native" if (not s["raw"] and s["native_fb"] and not s["native_used"]) else "rank"


def n_native(s):
    s["native_used"] = True
    p = s["profile"]
    domains = [SITES[n] for n in s["sites"]]
    crit = {k: v for k, v in p.items() if not k.startswith("_")}
    min_area = int(p["area_m2"]) - AREA_TOL_DOWN
    system = ("Você é um assistente de busca imobiliária no Brasil. Use a ferramenta de busca web para achar anúncios "
              "REAIS nos sites indicados. Cada item deve ser a URL da página de UM imóvel específico (nunca página de "
              "busca, listagem, bairro ou home). Nunca invente URLs ou dados. Responda SOMENTE com JSON, sem texto extra.")
    user = (f"Critérios: {json.dumps(crit, ensure_ascii=False)}\nCidade: {p['cidade']} (somente imóveis nesta cidade). Tipo: {p.get('tipo') or 'qualquer'}. Área mínima: {min_area} m². "
            f"Valor máximo: R$ {int(p['valor_max'])}.\nSites: {', '.join(domains)}\n\n"
            'Retorne até 8 anúncios: {"anuncios":[{"url":str,"titulo":str,"preco":number|null,'
            '"area_m2":number|null,"trecho":"resumo curto"}]}. Use null quando não souber.')
    nkey = "native:" + hashlib.md5(json.dumps([crit, domains, s["provider"], s["model"]], ensure_ascii=False,
                                               sort_keys=True, default=str).encode()).hexdigest()[:16]
    text, nhit = cached(nkey, lambda: llm_web(s, "native", system, user, domains), ttl=1800)  # evita pagar a mesma busca 2x
    data = parse_json(text)
    n, rejeitadas = 0, 0
    for a in data.get("anuncios", [])[:10]:
        url = str(a.get("url", ""))
        if not url.startswith("http") or url in s["raw"]:
            continue
        if not is_listing_url(url):
            rejeitadas += 1
            s["dropped"].append({"url": url, "motivo": "busca nativa: não é a página de um imóvel específico"})
            continue
        s["raw"][url] = {"url": url, "fonte": site_name(url), "titulo": str(a.get("titulo", ""))[:160],
                         "trecho": str(a.get("trecho") or "")[:350], "preco": num(a.get("preco")),
                         "area": num(a.get("area_m2"))}
        n += 1
    return (f"{n} anúncios via busca nativa ({s['provider']}{', do cache' if nhit else ''}); "
            f"{rejeitadas} links descartados por não serem de um imóvel")


def n_rank(s):
    p = s["profile"]
    bairro = norm(p["bairro"])
    cands = []
    seen_drop = {d["url"] for d in s["dropped"]}
    for c in s["raw"].values():
        if c["url"] in seen_drop:
            continue  # já descartado em rodada anterior (evita o log repetido)
        if not is_listing_url(c["url"]):
            s["dropped"].append({"url": c["url"], "motivo": "página de busca/listagem, não é um anúncio específico"})
            continue
        text = f"{c['titulo']} {c['trecho']}"
        if c.get("direto"):  # dados estruturados do portal valem mais que o texto
            c["preco"] = ok_price(c.get("preco"), p["finalidade"]) or ok_price(first_price(text), p["finalidade"])
            c["area"] = c.get("area") or first_area(text)
        else:
            c["preco"] = ok_price(first_price(text) or c.get("preco"), p["finalidade"])
            c["area"] = first_area(text) or c.get("area")
        why = reject_reason(c, p)
        if why:
            s["dropped"].append({"url": c["url"], "motivo": why})
            continue
        c["score"] = (2 * (bairro in norm(text + " " + c["url"])) + 2 * bool(c["preco"]) + 2 * bool(c["area"])
                      + (1 if c["area"] and c["area"] >= p["area_m2"] else 0) + (2 if c.get("tipo_ok") else 0)
                      + (3 if c.get("direto") else 0))
        cands.append(c)
    cands.sort(key=lambda c: c["score"], reverse=True)
    s["cands"] = cands[:20]
    nd = sum(1 for c in s["cands"] if c.get("direto"))
    return f"{len(s['cands'])} candidatos ({nd} diretos dos portais; {len(s['dropped'])} descartados de {len(s['raw'])})"


def n_enrich(s):
    """Abre TODOS os candidatos: confirma que o anúncio está no ar e lê preço/área/cidade/tipo ATUAIS da página."""
    p = s["profile"]
    todo = [c for c in s["cands"] if "meta" not in c and not c.get("direto")]  # diretos já vêm atuais do portal

    def one(c):
        try:
            meta, _ = cached("meta4:" + c["url"], lambda: fetch_meta(c["url"]))
            return c, meta
        except Exception as e:
            return c, {"erro": str(e)[:80], "vivo": None}

    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        for c, meta in ex.map(one, todo):
            c["meta"] = meta
            if meta.get("vivo") is False:
                c["dead"] = True
            c["verificado"] = meta.get("vivo") is True
            if c["verificado"] and meta.get("final_url"):
                c["url_final"] = meta["final_url"]  # link já resolvido (sem redirecionamentos)
            mp = ok_price(meta.get("preco"), p["finalidade"])
            if mp and meta.get("vivo") is not False:
                # o preço da página é o atual; o do resultado de busca pode estar desatualizado
                if c.get("preco") and abs(c["preco"] - mp) / mp > 0.03:
                    c["preco_busca"] = c["preco"]
                c["preco"], c["preco_origem"] = mp, "página"
            elif c.get("preco"):
                c["preco_origem"] = "busca"
            c["area"] = c.get("area") or meta.get("area")
            c["trecho"] = (c["trecho"] + " " + meta.get("desc", ""))[:500]
    keep = []
    for c in s["cands"]:  # reaplica os filtros com os dados novos (área/preço lidos da página)
        why = reject_reason(c, p, final=True)
        if not why and not c.get("verificado") and not s.get("allow_unverified"):
            why = "não confirmado no ar (o site bloqueou a verificação)"
        if why:
            s["dropped"].append({"url": c["url"], "motivo": why})
        else:
            c["score"] = c.get("score", 0) + (3 if c.get("verificado") else 0)  # verificados primeiro
            keep.append(c)
    keep.sort(key=lambda c: c["score"], reverse=True)
    s["cands"] = keep
    ok = sum(1 for c in todo if "erro" not in c["meta"] and c["meta"].get("status", 0) < 400)
    ver = sum(1 for c in keep if c.get("verificado"))
    if not todo:
        return f"{len(keep)} candidatos após filtros (todos vindos direto dos portais; nenhuma página precisou ser aberta)"
    corr = sum(1 for c in keep if c.get("preco_busca"))
    return (f"{ok}/{len(todo)} páginas lidas; {ver} confirmadas no ar; {corr} preços corrigidos pela página; "
            f"{len(keep)} candidatos após filtros")


def n_select(s):
    p = s["profile"]
    pool = s["cands"]
    ver = [c for c in pool if c.get("verificado")]
    if len(ver) >= 3:  # havendo 3+ anúncios confirmados no ar, os não verificados ficam de fora
        pool = ver
    if not pool:
        s["top3"] = []
        return "sem candidatos após os filtros"
    pool = pool[:15]  # até 15 candidatos para a IA (controla tokens)
    min_area = int(p["area_m2"]) - AREA_TOL_DOWN
    compact = [{"id": i, "fonte": c["fonte"], "titulo": c["titulo"][:120], "trecho": c["trecho"][:350],
                "preco_detectado": c.get("preco"), "area_detectada": c.get("area"),
                "tipo_detectado": main_tipo(set(c.get("tipos", []))), "verificado": bool(c.get("verificado")),
                "do_portal": bool(c.get("direto")), "quartos": c.get("quartos")}
               for i, c in enumerate(pool)]
    crit = {k: v for k, v in p.items() if not k.startswith("_")}
    system = ("Você é um corretor especialista. Escolha até 3 anúncios que melhor atendem aos critérios, SOMENTE entre "
              "os candidatos fornecidos. Nunca invente dados: use null quando não souber. Responda só JSON.")
    user = (f"Critérios: {json.dumps(crit, ensure_ascii=False)}\n"
            f"REGRAS: área mínima {min_area} m² (nunca escolha área menor); valor máximo R$ {int(p['valor_max'])}; cidade obrigatória: {p['cidade']}; tipo obrigatório: {p.get('tipo') or 'qualquer'}; "
            "prefira anúncios com verificado=true (confirmados no ar) e com preço e área confirmados; se não aparecerem nos dados, use null.\n"
            f"Candidatos: {json.dumps(compact, ensure_ascii=False)}\n\n"
            'Formato: {"opcoes":[{"id":int,"titulo":str,"preco":number|null,"area_m2":number|null,"quartos":number|null,'
            '"aderencia":0-100,"motivo":"1-2 frases","alertas":["divergências com o pedido"]}]} ordenado por aderência.')
    data = parse_json(llm(s, "select", system, user, max_tokens=4000, as_json=True))
    out = []
    for o in data.get("opcoes", [])[:3]:
        i = o.get("id")
        if not (isinstance(i, int) and 0 <= i < len(pool)):
            continue
        c = pool[i]  # link e valores detectados vêm do anúncio real, nunca do LLM
        area = c.get("area") or num(o.get("area_m2"))
        preco = c.get("preco") or ok_price(num(o.get("preco")), p["finalidade"])
        if area and area < min_area:
            continue
        out.append({**o, "preco": preco, "area_m2": area, "url": c.get("url_final") or c["url"], "fonte": c["fonte"],
                    "trecho": c.get("trecho", "")[:500], "verificado": bool(c.get("verificado")),
                    "preco_origem": c.get("preco_origem", ""), "preco_busca": c.get("preco_busca"),
                    "tipo_detectado": main_tipo(set(c.get("tipos", []))), "tipo_flag": c.get("tipo_flag", "")})
    s["top3"] = out
    return f"{len(out)} opções escolhidas"


def r_after_select(s):
    if len(s["top3"]) >= 3:
        return "compose"
    if s["attempt"] < 2 and not s.get("ddg_down"):
        return "queries"  # 1ª tentativa insuficiente -> busca relaxada (se o DuckDuckGo estiver respondendo)
    if s["native_fb"] and not s["native_used"]:
        return "native"  # ainda faltam opções -> busca nativa da IA (1x)
    return "compose"


def unverified_note(s):
    nv = sum(1 for d in s["dropped"] if d["motivo"].startswith("não confirmado no ar"))
    if not nv:
        return ""
    return (f"\n\nℹ️ {nv} anúncio(s) foram omitidos porque não consegui confirmar que ainda estão no ar (o site bloqueou a "
            "verificação). Ative **Mostrar anúncios não verificados** na barra lateral para vê-los.")


def n_compose(s):
    p, n = s["profile"], len(s["top3"])
    min_area = int(p["area_m2"]) - AREA_TOL_DOWN
    if n == 0:
        s["reply"] = (f"Não encontrei anúncios específicos com **mínimo de {min_area} m²** e valor até "
                      f"{brl(p['valor_max'])}. Tente ampliar o valor ou o bairro "
                      "(a aba **Debug** mostra o que foi descartado e por quê).")
        if s.get("search_errors"):
            s["reply"] += ("\n\n⚠️ As buscas falharam por timeout/bloqueio do DuckDuckGo (comum em servidores de nuvem). "
                           "Ligue o **fallback de busca nativa da IA**, ou configure `SERPER_API_KEY` ou `BRAVE_API_KEY` nos "
                           "secrets e escolha esse motor na barra lateral. Use **🔎 Diagnóstico de busca** para ver o que funciona.")
        s["reply"] += unverified_note(s)
        return "nenhuma opção"
    s["reply"] = (f"Encontrei **{n} opç{'ão' if n == 1 else 'ões'}**{(' de **' + p['tipo'] + '**') if p.get('tipo') else ''} em **{p['bairro']}/{p['cidade']}** para "
                  f"**{p['finalidade']}**, até {brl(p['valor_max'])} e **no mínimo {min_area} m²** "
                  f"(pedido: {int(p['area_m2'])} m², tolerância de {AREA_TOL_DOWN} m² abaixo). Detalhes ao lado →")
    sem_preco = sum(1 for o in s["top3"] if not o.get("preco"))
    if sem_preco:
        s["reply"] += (f"\n\n💲 **{sem_preco} de {n} sem valor identificado** — muitos portais carregam o preço via "
                       "JavaScript e não consegui lê-lo. Confirme no link do anúncio.")
    if p.get("_finalidade_inferida"):
        s["reply"] += f"\n\n_Assumi **{p['finalidade']}** pelo valor informado; me diga se for o contrário._"
    if n < 3:
        s["reply"] += "\n\n_Só achei menos de 3 opções confiáveis, mesmo ampliando a busca._"
    s["reply"] += unverified_note(s)
    s["reply"] += "\n\n⚠️ Dados vêm de busca pública: confirme preço e disponibilidade no anúncio."
    return f"{n} opções, {sem_preco} sem preço"


def n_fail(s):
    s["reply"] = "Tive um problema ao processar seu pedido. Abra a aba **Debug** para ver o erro."
    return "falha"


def build_graph():
    g = Graph(entry="extract")
    g.node("extract", n_extract).edge("extract", r_after_extract)
    g.node("collect", n_collect).edge("collect", r_after_collect)
    g.node("ask", n_ask).edge("ask", "END")
    g.node("answer", n_answer).edge("answer", "END")
    g.node("queries", n_queries).edge("queries", "search")
    g.node("search", n_search).edge("search", r_after_search)
    g.node("native", n_native).edge("native", "rank")
    g.node("rank", n_rank).edge("rank", "enrich")
    g.node("enrich", n_enrich).edge("enrich", "select")
    g.node("select", n_select).edge("select", r_after_select)
    g.node("compose", n_compose).edge("compose", "END")
    g.node("fail", n_fail).edge("fail", "END")
    return g


LABELS = {"extract": "Entendendo o pedido", "collect": "Lendo os portais diretamente", "queries": "Montando buscas", "search": "Buscando nos sites", "native": "Busca nativa da IA (fallback)",
          "rank": "Filtrando candidatos", "enrich": "Lendo anúncios", "select": "Escolhendo as 3 melhores",
          "answer": "Respondendo", "ask": "Verificando dados", "compose": "Finalizando", "fail": "Tratando erro"}
=======
from agente import reforma as rf
from agente.busca.coleta import run_collectors
from agente.busca.filtros import brl
from agente.busca.grafo import LABELS, build_graph
from agente.busca.web import DDG_CFG, ENGINE_KEYS, http_get, test_engines
from agente.config import APIFY_DEFAULT_INPUT, DEFAULT_MODELS, MODEL_OPTIONS, OTHER, PAGE_COLLECTORS_DEFAULT, PRICES, SITES
from agente.eficiencia import compute_eff
from agente.infra import CACHE, cached, hint, secret, secret_info
from agente.llm import llm, llm_web, parse_json
from agente.pagamento import BANKS_DEFAULT, CONS_DEFAULT, RATES_DATE_DEFAULT, pay_scenarios
from agente.persistencia import (backend, cart_key, cart_load, cart_save, messages_add, messages_clear,
                                 messages_load, search_add, search_list, usage_add_run, usage_load, usage_save)
from agente.ui.cards import card_html, money_html
from agente.ui.estilo import CSS
from agente.ui.formatacao import brl2, secs, tiles, usd
>>>>>>> 1bdb746a41310f37e5e2784f34a8b7449c47da4c

# ----------------------------------------------------------------------------
# Interface
# ----------------------------------------------------------------------------
H = 560  # altura fixa e igual para conversa e painel direito (ambos com scroll próprio)
ss = st.session_state
if "messages" not in ss:  # 1ª execução da sessão: retoma conversa e última busca gravadas no banco
    ss.messages = messages_load()
    _last = search_list(limit=1) if ss.messages else []
    ss.profile = dict(_last[0]["perfil"]) if _last else {}
    ss.top3 = _last[0]["top3"] if _last else []
ss.setdefault("last_state", None)
ss.setdefault("last_eff", None)
ss.setdefault("cart", cart_load())


def test_key(provider):
    try:
        if provider == "OpenAI":
            from openai import OpenAI

            OpenAI(api_key=secret("OPENAI_API_KEY")).models.list()
        else:
            import anthropic

            anthropic.Anthropic(api_key=secret("ANTHROPIC_API_KEY")).models.list(limit=1)
        return "✅ chave válida"
    except Exception as e:
        return f"❌ {type(e).__name__}: {str(e)[:200]}{hint(e)}"


with st.sidebar:
    st.header("⚙️ Configurações")
    provider = st.radio("Provedor de IA", ["OpenAI", "Claude"], horizontal=True)
    _sel = st.selectbox(
        "Modelo", MODEL_OPTIONS[provider] + [OTHER], key=f"modelsel_{provider}",
        format_func=lambda m: (f"{m}  ·  US$ {PRICES[m][0]:g} / {PRICES[m][1]:g} por 1M" if m in PRICES else m),
        help="Preços: entrada / saída por 1M de tokens. Modelos menores são mais baratos e rápidos.")
    model = (st.text_input("ID do modelo", key=f"modelcustom_{provider}", placeholder="cole o ID exato do modelo")
             if _sel == OTHER else _sel)
    cidade = st.text_input("Cidade padrão", "São Paulo")
    sites = st.multiselect("Sites", list(SITES), default=list(SITES)[:5])
    if len(sites) > 4:
        st.caption("ℹ️ Com mais de 4 sites, as buscas são agrupadas em lotes de 3 para evitar bloqueio do DuckDuckGo.")
    _keyed = [n for n, k in ENGINE_KEYS.items() if secret(k)]
    motor = st.selectbox("Motor de busca", ["Automático", "DuckDuckGo"] + _keyed + ["IA (busca nativa)"],
                         help="Automático: motores com chave primeiro, depois o DuckDuckGo. "
                              "IA (busca nativa): pula o DuckDuckGo e usa a busca da própria IA (paga por busca).")
    engines = [] if motor == "IA (busca nativa)" else ((_keyed + ["DuckDuckGo"]) if motor == "Automático" else [motor])
    _left = CACHE.get("ddg_down_until", 0) - time.time()
    if _left > 0 and "DuckDuckGo" in engines:
        st.warning(f"⏸ DuckDuckGo pausado por ~{int(_left // 60) + 1} min (falhou há pouco); usando a busca nativa da IA.")
        if st.button("Reativar DuckDuckGo agora", use_container_width=True):
            CACHE.pop("ddg_down_until", None)
            st.rerun()
    if not _keyed:
        st.caption("Dica: `TAVILY_API_KEY` (créditos mensais grátis) ou `SERPER_API_KEY` (cota inicial grátis) nos secrets "
                   "deixam a busca complementar bem mais estável que o DuckDuckGo.")
    with st.expander("🏗️ Coletores diretos (portais)", expanded=False):
        import pandas as _pd

        coll_on = st.toggle("Ler os portais diretamente (recomendado)", value=True, key="coll_on",
                            help="Lê a página de busca de cada portal: dezenas de anúncios atuais por consulta, com preço e "
                                 "área. Com 8+ opções boas, o buscador e o fallback pago nem são usados.")
        coll_uf = st.text_input("UF padrão", "SP", max_chars=2, key="coll_uf",
                                help="Usada quando a cidade não está na lista interna (capitais e grandes cidades já são reconhecidas).")
        glue_on = st.toggle("ZAP e Viva Real via API interna (experimental)", value=True, key="glue_on",
                            help="Costuma ser bloqueada em servidores de nuvem (Cloudflare). Se falhar, use o Apify abaixo.")
        ss.setdefault("coll_pages", _pd.DataFrame([{"Site": k, "Modelo de URL de busca": v}
                                                   for k, v in PAGE_COLLECTORS_DEFAULT.items()]))
        pages_df = st.data_editor(ss.coll_pages, num_rows="dynamic", hide_index=True, use_container_width=True,
                                  key="ed_pages", column_config={"Site": st.column_config.SelectboxColumn(options=list(SITES))})
        st.caption("Placeholders: {bairro_slug} {cidade_slug} {uf} {UF} {estado} {alugar_comprar} {aluguel_venda} "
                   "{para_alugar_a_venda}. Para Tamaras, Pilar Homes e Thura: abra uma busca no site, copie a URL e "
                   "troque bairro/cidade pelos placeholders.")
        st.markdown("**Apify** (opcional, pago por anúncio; contorna bloqueios com proxies residenciais)")
        st.caption("Token (secret APIFY_TOKEN): " + ("configurado" if secret("APIFY_TOKEN") else "não configurado"))
        ss.setdefault("coll_apify", _pd.DataFrame([{"Site": k, "Ator": "", "Input (JSON)": APIFY_DEFAULT_INPUT}
                                                   for k in ("ZAP Imóveis", "Viva Real", "QuintoAndar")]))
        apify_df = st.data_editor(ss.coll_apify, num_rows="dynamic", hide_index=True, use_container_width=True,
                                  key="ed_apify", column_config={"Site": st.column_config.SelectboxColumn(options=list(SITES))})
        st.caption("Ator no formato usuario/nome-do-ator (escolha um na Apify Store). Adapte o Input ao formato do ator; "
                   "aceita os mesmos placeholders e {search_url} (o modelo de URL do site, já preenchido).")
        _apify_cfg = {}
        for _, _r in apify_df.fillna("").iterrows():
            if str(_r["Ator"]).strip():
                _apify_cfg[_r["Site"]] = {"actor": str(_r["Ator"]).strip(), "input": str(_r["Input (JSON)"]).strip()}
        coll_cfg = {"on": coll_on, "uf": (coll_uf or "sp").lower(), "glue_on": glue_on,
                    "pages": {str(_r["Site"]): str(_r["Modelo de URL de busca"]).strip()
                              for _, _r in pages_df.fillna("").iterrows() if str(_r["Modelo de URL de busca"]).strip()},
                    "apify": _apify_cfg, "apify_on": bool(secret("APIFY_TOKEN"))}
        st.caption("⚖️ Ler páginas de portais pode contrariar os termos de uso deles. Use para consulta pessoal; "
                   "o app guarda os resultados em cache por 1 hora para não repetir acessos.")
    with st.expander("🌐 Domínios dos sites"):
        for _n in ("Tamaras", "Pilar Homes", "Thura"):
            _d = st.text_input(_n, SITES[_n], key=f"dom_{_n}")
            SITES[_n] = re.sub(r"/.*$", "", re.sub(r"^(https?://)?(www\.)?", "", _d.strip().lower())) or SITES[_n]
        st.caption("O domínio da Thura não foi verificado por mim. Se a busca não achar nada nos sites, confirme o endereço oficial.")
    mostrar_nv = st.toggle("Mostrar anúncios não verificados", value=False,
                           help="Desligado: só aparecem anúncios confirmados no ar (evita links de imóveis já vendidos/alugados). "
                                "Ligue se algum site bloquear a verificação e você quiser ver esses anúncios mesmo assim.")
    native_fb = st.toggle("Fallback: busca nativa da IA", value=True,
                          help="Usada se o DuckDuckGo falhar ou faltarem opções. ~US$ 0,01 por busca + tokens.")
    if st.button("🗑️ Nova conversa", use_container_width=True,
                 help="Apaga a conversa gravada. O carrinho e o histórico de buscas continuam."):
        messages_clear()
        ss.messages, ss.profile, ss.top3, ss.last_state = [], {}, [], None
        st.rerun()
    with st.expander("🔎 Diagnóstico de busca"):
        DDG_CFG["backend"] = st.selectbox("Backend do DuckDuckGo", ["auto", "duckduckgo", "bing", "brave", "google", "yahoo", "mojeek"],
                                          help="Se um backend funcionar no teste abaixo e o auto não, escolha-o aqui.")
        DDG_CFG["proxy"] = secret("DDG_PROXY")
        st.caption("Proxy (secret DDG_PROXY): " + ("configurado" if DDG_CFG["proxy"] else "não configurado"))
        if st.button("Testar buscas agora", use_container_width=True):
            with st.spinner("Testando..."):
                _df, _ver = test_engines()
            st.caption(f"Biblioteca ddgs: {_ver}")
            st.dataframe(_df, hide_index=True, use_container_width=True)
        if st.button("Testar coletores diretos", use_container_width=True,
                     help="Consulta de exemplo nos sites marcados: Pinheiros, São Paulo, compra, 80 m², até R$ 3 milhões."):
            with st.spinner("Lendo os portais..."):
                _items, _log, _ = run_collectors({"bairro": "Pinheiros", "cidade": "São Paulo", "valor_max": 3_000_000,
                                                  "area_m2": 80, "finalidade": "comprar"}, sites, coll_cfg)
            if _log:
                st.dataframe(_log, hide_index=True, use_container_width=True)
                st.caption(f"{len(_items)} anúncios lidos no total.")
            else:
                st.info("Nenhum site marcado tem coletor configurado.")
    with st.expander("💰 Custos e saldo"):
        _m = model.strip() or DEFAULT_MODELS[provider]
        _pi, _po = PRICES.get(_m, (0.0, 0.0))
        pin = st.number_input("Preço entrada (US$/1M tokens)", min_value=0.0, value=float(_pi), step=0.01,
                              format="%.3f", key=f"pin_{provider}_{_m}")
        pout = st.number_input("Preço saída (US$/1M tokens)", min_value=0.0, value=float(_po), step=0.01,
                               format="%.3f", key=f"pout_{provider}_{_m}")
        if _m not in PRICES:
            st.caption("⚠️ Modelo sem preço cadastrado: informe os valores acima para o custo ficar correto.")
        fx = st.number_input("Cotação US$ → R$", min_value=0.0, value=5.50, step=0.05,
                             help="Edite conforme a cotação do dia.")
        _u = usage_load()
        saldo = st.number_input(f"Saldo atual na {provider} (US$)", min_value=0.0, step=1.0,
                                value=float(_u["budget"].get(provider, 0.0)),
                                help="Copie do console de cobrança do provedor. O app desconta cada consulta a partir daí.")
        if saldo != float(_u["budget"].get(provider, 0.0)):
            _u["budget"][provider], _u["since"][provider] = saldo, time.time()
            usage_save(_u)
        if st.button("Zerar contador de gasto", use_container_width=True):
            _u["since"][provider] = time.time()
            usage_save(_u)
            st.toast("Contador zerado")
    with st.expander("🔑 Diagnóstico das chaves"):
        for label, name, prov in (("OpenAI", "OPENAI_API_KEY", "OpenAI"), ("Claude", "ANTHROPIC_API_KEY", "Claude")):
            v, src = secret_info(name)
            st.write(f"**{label}:** " + (f"`{v[:7]}…{v[-4:]}` · {len(v)} caracteres · fonte: {src}" if v
                                         else "❌ não encontrada"))
        if st.button("Testar chaves", use_container_width=True):
            st.write("OpenAI:", test_key("OpenAI"))
            st.write("Claude:", test_key("Claude"))
        if st.button("Limpar cache de buscas", use_container_width=True):
            CACHE.clear()
            st.toast("Cache limpo")

def toggle_cart(k, o):
    """Callback do checkbox de cada card: adiciona/remove do carrinho e persiste."""
    if ss.get(k):
        if all(c["url"] != o["url"] for c in ss.cart):
            pf = ss.profile
            item = {f: o.get(f) for f in ("titulo", "fonte", "preco", "area_m2", "quartos", "aderencia", "motivo", "url",
                                          "tipo_detectado", "tipo_flag", "verificado", "preco_origem", "preco_busca", "trecho")}
            item.update({"finalidade": pf.get("finalidade"), "salvo_em": time.strftime("%d/%m %H:%M"),
                         "busca": f"{pf.get('bairro', '')}/{pf.get('cidade', '')} · {pf.get('finalidade', '')}"})
            ss.cart.append(item)
    else:
        ss.cart = [c for c in ss.cart if c["url"] != o["url"]]
    cart_save(ss.cart)


<<<<<<< HEAD
def pay_scenarios(preco, entrada, banks, cons, anos, n_cons, mes_cont, cota, itbi, desc, seg_f, tarifa, adm_m, tr,
                  seg_c, incluir, inc_cons=0.0, extra_aa=0.0, modo_am="prazo", reforma=0.0, reforma_sem=0):
    """Monta as linhas do comparativo: à vista, financiamento (SAC/Price por banco) e consórcio (por administradora).
    reforma: custo da obra, pago com recursos próprios logo após a compra (entra no total de todas as opções)."""
    import pandas as pd

    custos = (preco * itbi / 100 if incluir else 0.0) + reforma
    preco_vista = preco * (1 - desc / 100)
    rows = [{"Opção": "À vista", "Detalhe": f"desconto de {desc:g}%" if desc else "pagamento integral",
             "Entrada": preco_vista, "1ª parcela": None, "Última": None, "Total": preco_vista + custos, "CET": None,
             "Renda mín.": None, "Posse": "Imediata", "Prazo": "—", "Economia": None,
             "Alerta": f"Faltam {brl(preco_vista + custos - entrada)}" if entrada < preco_vista + custos else ""}]
    n_fin, ent_min = anos * 12, preco * (1 - cota / 100)
    ent_fin = max(entrada, ent_min)
    if ent_fin < preco:
        for _, b in banks.dropna(subset=["Banco", "Taxa a.a. (%)"]).iterrows():
            taxa = float(b["Taxa a.a. (%)"]) + tr
            for sis in ("SAC", "Price"):
                r = fin_calc(preco - ent_fin, n_fin, taxa, sis, seg_f, adm_m, tarifa, extra_aa, modo_am)
                econ, det = None, f"{taxa:.2f}% a.a. + TR · {anos} anos"
                if extra_aa > 0:  # compara com o mesmo financiamento sem a amortização extra
                    r0 = fin_calc(preco - ent_fin, n_fin, taxa, sis, seg_f, adm_m, tarifa)
                    econ = r0["total_parcelas"] - (r["total_parcelas"] + r["extras"])
                    det += f" · amort. {brl(extra_aa)}/ano ({'reduz prazo' if modo_am == 'prazo' else 'reduz parcela'})"
                rows.append({"Opção": f"Financiamento {b['Banco']} · {sis}", "Detalhe": det,
                             "Entrada": ent_fin, "1ª parcela": r["primeira"], "Última": r["ultima"],
                             "Total": ent_fin + r["total_parcelas"] + r["extras"] + tarifa + custos, "CET": r["cet"],
                             "Renda mín.": r["primeira"] / 0.30, "Posse": "Imediata",
                             "Prazo": f"{r['meses'] / 12:.1f} anos".replace(".", ","), "Economia": econ,
                             "Alerta": f"Entrada ajustada ao mínimo ({brl(ent_min)})" if entrada < ent_min else ""})
    carta = preco - entrada
    if carta > 0:
        for _, c in cons.dropna(subset=["Administradora", "Taxa adm. (%)"]).iterrows():
            pm, fr = c.get("Prazo máx. (meses)"), c.get("Fundo reserva (%)")
            n = int(min(n_cons, pm if pd.notna(pm) and pm else n_cons))
            r = cons_calc(carta, n, float(c["Taxa adm. (%)"]), float(fr) if pd.notna(fr) else 0.0, seg_c, mes_cont)
            if r:
                rows.append({"Opção": f"Consórcio {c['Administradora']}", "Detalhe": f"adm. {c['Taxa adm. (%)']:g}% · {n} meses",
                             "Entrada": entrada, "1ª parcela": r["parcela"], "Última": r["parcela"],
                             "Total": entrada + r["total"] + custos,
                             "CET": ((1 + r["cet"] / 100) * (1 + inc_cons / 100) - 1) * 100, "Renda mín.": r["parcela"] / 0.30,
                             "Posse": f"~mês {r['mes']} (não garantido)", "Prazo": f"{n / 12:.1f} anos".replace(".", ","),
                             "Economia": None, "Alerta": ""})
    if reforma_sem:  # a obra atrasa a mudança
        for r in rows:
            r["Posse"] += f" + obra ~{reforma_sem} sem."
    if reforma > 0:
        for r in rows[1:]:
            if not r["Alerta"]:
                r["Alerta"] = f"Reforma ({brl(reforma)}) exige caixa além da entrada"
    return rows


=======
>>>>>>> 1bdb746a41310f37e5e2784f34a8b7449c47da4c
def refresh_rates(provider, model):
    """Busca taxas atuais na web (busca nativa da IA, paga por busca) e atualiza as tabelas de referência."""
    import pandas as pd

    t0 = time.perf_counter()
    mini = {"provider": provider, "model": model, "llm_log": [], "ratelimit": {}, "trace": [], "search_log": [],
            "top3": []}
    system = ("Você pesquisa condições ATUAIS de crédito imobiliário no Brasil usando a busca web. Nunca invente números: "
              "omita o que não encontrar. Responda SOMENTE com JSON, sem texto extra.")
    user = (f"Hoje é {time.strftime('%d/%m/%Y')}. Pesquise (1) as taxas mínimas atuais de financiamento imobiliário SBPE "
            "(juros nominais ao ano, além da TR) de Caixa, Banco do Brasil, Santander, Itaú e Bradesco e (2) para consórcio "
            "imobiliário a taxa de administração total (%), o prazo máximo (meses) e o fundo de reserva (%) de Caixa, "
            'Porto Seguro, Ademicon, Itaú e Sicredi. Formato: {"data_ref":"mês/ano das fontes","bancos":[{"banco":str,'
            '"taxa_aa":number,"obs":"fonte e mês"}],"consorcios":[{"administradora":str,"taxa_adm":number,'
            '"prazo_max":number,"fundo_reserva":number}]}')
    data = parse_json(llm_web(mini, "taxas", system, user, []))
    banks, cons = [], []
    for b in data.get("bancos", []):
        try:
            if 5 <= float(b["taxa_aa"]) <= 25:
                banks.append({"Banco": str(b["banco"]), "Taxa a.a. (%)": float(b["taxa_aa"]), "Obs": str(b.get("obs", ""))[:80]})
        except (KeyError, TypeError, ValueError):
            pass
    for c in data.get("consorcios", []):
        try:
            if 8 <= float(c["taxa_adm"]) <= 35:
                cons.append({"Administradora": str(c["administradora"]), "Taxa adm. (%)": float(c["taxa_adm"]),
                             "Prazo máx. (meses)": int(c.get("prazo_max") or 180),
                             "Fundo reserva (%)": float(c.get("fundo_reserva") or 2.0)})
        except (KeyError, TypeError, ValueError):
            pass
    if not banks and not cons:
        raise RuntimeError("A busca não retornou taxas utilizáveis. Mantive as taxas anteriores.")
    if banks:
        ss.rates_banks = pd.DataFrame(banks)
        ss.pop("ed_banks", None)
    if cons:
        ss.rates_cons = pd.DataFrame(cons)
        ss.pop("ed_cons", None)
    ss.rates_date = str(data.get("data_ref") or time.strftime("%m/%Y"))
    mini["wall_ms"] = round((time.perf_counter() - t0) * 1000)
    eff = compute_eff(mini, pin, pout)
    eff["kind"] = "taxas"
    usage_add_run(eff)
    return eff


def reforma_details(url):
    """Abre o anúncio e extrai descrição, fotos e idade (cache de 1 h)."""
    r = http_get(url)
    if r.status_code >= 400:
        raise RuntimeError(f"o site respondeu {r.status_code}")
    return rf.extract_details(r.text[:900_000])


def reforma_ai(item, det):
    """Classifica o estado com a IA (descrição + até 4 fotos). Se as fotos falharem, tenta só com o texto."""
    mini = {"provider": provider, "model": (model.strip() or DEFAULT_MODELS[provider]), "llm_log": [], "ratelimit": {},
            "trace": [], "search_log": [], "top3": []}
    fotos = det.get("fotos", [])[:4]
    system, user = rf.llm_prompt(item.get("titulo"), f"{item.get('trecho') or ''} {det.get('descricao', '')}",
                                 item.get("area_m2") or item.get("area"), det.get("idade"), len(fotos))
    try:
        res = rf.parse_llm(llm(mini, "reforma", system, user, max_tokens=700, images=fotos))
    except Exception:
        if not fotos:
            raise
        system, user = rf.llm_prompt(item.get("titulo"), f"{item.get('trecho') or ''} {det.get('descricao', '')}",
                                     item.get("area_m2") or item.get("area"), det.get("idade"), 0)
        res = rf.parse_llm(llm(mini, "reforma", system, user, max_tokens=700))
        res["motivos"].append("as fotos não puderam ser lidas; análise só pelo texto")
    eff = compute_eff(mini, pin, pout)
    eff["kind"] = "reforma"
<<<<<<< HEAD
    u = usage_load()
    u["runs"].append(eff)
    usage_save(u)
=======
    usage_add_run(eff)
>>>>>>> 1bdb746a41310f37e5e2784f34a8b7449c47da4c
    res["custo_usd"] = eff["cost_usd"]
    return res


def reforma_ui(item, kx):
    """Seção de reforma do diálogo de pagamento. Devolve (custo escolhido em R$, prazo em semanas)."""
    import pandas as pd

    e = htmllib.escape
    with st.expander("🔨 Reforma: estado do imóvel e custo", expanded=True):
        det = ss.get(f"{kx}_ref_det") or {}
        b1, b2 = st.columns(2)
        if b1.button("🔎 Ler descrição e fotos do anúncio", key=f"{kx}_ref_ler", use_container_width=True):
            try:
                with st.spinner("Abrindo o anúncio..."):
                    det, _ = cached("reforma:" + item["url"], lambda: reforma_details(item["url"]))
                ss[f"{kx}_ref_det"] = det
            except Exception as ex:
                st.warning(f"Não consegui abrir o anúncio ({type(ex).__name__}: {str(ex)[:120]}). Sigo com o texto da busca.")
        if b2.button("🤖 Classificar com IA (texto + fotos)", key=f"{kx}_ref_ia", use_container_width=True,
                     help="Usa o provedor escolhido na barra lateral. Fotos exigem modelo com visão e custam mais tokens."):
            try:
                with st.spinner("Analisando o estado do imóvel..."):
                    if not det:
                        try:
                            det, _ = cached("reforma:" + item["url"], lambda: reforma_details(item["url"]))
                            ss[f"{kx}_ref_det"] = det
                        except Exception:
                            det = {}
                    ss[f"{kx}_ref_ai"] = reforma_ai(item, det)
            except Exception as ex:
                st.error(f"A IA não classificou: {type(ex).__name__}: {str(ex)[:200]}{hint(ex)}")
        texto = f"{item.get('titulo', '')} {item.get('motivo') or ''} {item.get('trecho') or ''} {det.get('descricao', '')} {det.get('texto', '')[:1500]}"
        idade_txt = det.get("idade") if det.get("idade") is not None else rf.find_age(texto)
        c1, c2, c3 = st.columns(3)
        area = c1.number_input("Área (m²)", 0.0, 5000.0, float(item.get("area_m2") or item.get("area") or 0), 5.0, format="%.0f", key=f"{kx}_ref_area")
        idade = c2.number_input("Idade do prédio (anos)", 0, 120, int(idade_txt or 0), 1, key=f"{kx}_ref_idade_{idade_txt}",
                                help="Lida do anúncio quando aparece; 0 = não sei.")
        padrao = c3.selectbox("Padrão de acabamento", list(rf.PADRAO), index=1, key=f"{kx}_ref_padrao")
        cls = ss.get(f"{kx}_ref_ai") or rf.classify_heuristic(texto, idade or None)
        if det:
            st.caption(f"Anúncio lido: {len(det.get('fotos', []))} foto(s), descrição com {len(det.get('descricao', ''))} caracteres.")
        st.markdown(tiles([("Estado estimado", e(cls["estado"]), e(cls["resumo"])),
                           ("Confiança", e(cls["confianca"]), e(cls["fonte"]))]), unsafe_allow_html=True)
        if cls.get("motivos"):
            st.caption("Por quê: " + "; ".join(cls["motivos"]))
        if cls.get("itens"):
            st.caption("Provável troca: " + ", ".join(cls["itens"]))
        if area <= 0:
            st.info("Informe a área para calcular o custo da reforma.")
            return 0.0, 0
        pk = rf.packages(area, padrao, 1.0, cls["nivel"])
        st.dataframe(pd.DataFrame([{
            "Pacote": p["pacote"] + (" ⭐ sugerido" if p["recomendado"] else ""), "R$/m²": brl(p["m2"]),
            "Faixa R$/m²": f"{brl(p['m2_min'])} a {brl(p['m2_max'])}", "Total estimado": brl(p["total"]),
            "Faixa total": f"{brl(p['total_min'])} a {brl(p['total_max'])}", "Prazo": f"~{p['semanas']} semanas",
            "O que inclui": p["escopo"]} for p in pk]), hide_index=True, use_container_width=True)
        opts = ["Nenhuma"] + [p["pacote"] for p in pk]
        rec = next((i + 1 for i, p in enumerate(pk) if p["recomendado"]), 0)
        esc = st.radio("Incluir no comparativo de pagamento", opts, index=rec, horizontal=True, key=f"{kx}_ref_esc_{rec}")
        st.caption("Custos de referência para São Paulo capital em 2026 (mão de obra + material, sem projeto nem móveis "
                   "planejados), de guias de reforma (Lar Pontual, out/2026; meutudo, jan/2026). Peça orçamentos: a "
                   "faixa real varia muito. A reforma entra como pagamento à vista, com recursos próprios, logo após a compra.")
        if esc == "Nenhuma":
            return 0.0, 0
        p = next(p for p in pk if p["pacote"] == esc)
        return p["total"], p["semanas"]


@st.dialog("💳 Avaliação de pagamento", width="large")
def pay_dialog(item):
    import pandas as pd

    e = htmllib.escape
    kx = cart_key(item["url"])
    st.markdown(f"**{e(item['titulo'])}**  \n`{item['fonte']}` · {item.get('busca', '')}")
    st.link_button("Abrir anúncio ↗", item["url"])
    if item.get("finalidade") == "alugar":
        st.info("Este imóvel é para **aluguel**. À vista, financiamento e consórcio se aplicam à compra.")
        if item.get("preco"):
            st.markdown(tiles([("Aluguel mensal", money_html(item["preco"], None), ""),
                               ("Em 12 meses", money_html(item["preco"] * 12, None), "sem reajuste")]),
                        unsafe_allow_html=True)
        return

    preco0 = float(item.get("preco") or 0)
    c1, c2 = st.columns(2)
    preco = c1.number_input("Valor do imóvel (R$)", min_value=0.0, value=preco0, step=10000.0, format="%.0f",
                            key=f"{kx}_pv", help="Pode ajustar para simular uma negociação.")
    entrada = c2.number_input("Valor de entrada (R$)", min_value=0.0, value=float(round(preco0 * 0.2)), step=5000.0,
                              format="%.0f", key=f"{kx}_ent")
    if preco <= 0:
        st.warning("O anúncio não trouxe o valor. Informe o valor do imóvel acima para simular.")
        return
    st.caption(f"Entrada = {entrada / preco * 100:.1f}% do valor do imóvel.")

    with st.expander("⚙️ Premissas (editáveis)"):
        a1, a2, a3 = st.columns(3)
        anos = a1.slider("Prazo do financiamento (anos)", 5, 35, 30, key="pay_anos")
        n_cons = a2.slider("Prazo do consórcio (meses)", 60, 240, 180, step=12, key="pay_ncons")
        mes_cont = a3.slider("Contemplação estimada (mês)", 1, 60, 12, key="pay_cont",
                             help="Mês em que você recebe a carta de crédito (lance ou sorteio). Não é garantido.")
        b1, b2, b3 = st.columns(3)
        cota = b1.number_input("Financia até (% do imóvel)", 50.0, 100.0, 80.0, 5.0, key="pay_cota")
        itbi = b2.number_input("ITBI + escritura/registro (%)", 0.0, 10.0, 4.5, 0.1, key="pay_itbi")
        desc = b3.number_input("Desconto à vista (%)", 0.0, 30.0, 0.0, 0.5, key="pay_desc")
        d1, d2, d3 = st.columns(3)
        seg_f = d1.number_input("Seguros do financ. (% saldo/mês)", 0.0, 0.5, 0.035, 0.005, format="%.3f", key="pay_segf")
        tarifa = d2.number_input("Avaliação e tarifas (R$)", 0.0, 20000.0, 3500.0, 100.0, key="pay_tar")
        adm_m = d3.number_input("Taxa mensal do contrato (R$)", 0.0, 200.0, 25.0, 5.0, key="pay_admm")
        f1, f2 = st.columns(2)
        tr = f1.number_input("TR estimada (% a.a.)", 0.0, 10.0, 0.0, 0.1, key="pay_tr")
        seg_c = f2.number_input("Seguro do consórcio (% crédito/mês)", 0.0, 0.2, 0.04, 0.005, format="%.3f", key="pay_segc")
        inc_cons = st.number_input("Reajuste anual do consórcio — INCC/IPCA (% a.a., estimativa)", 0.0, 20.0, 5.0, 0.5,
                                   key="pay_inccons", help="Parcelas e carta de crédito são corrigidas todo ano. Entra só no CET, "
                                                           "para comparar com o financiamento em termos nominais.")
        g1, g2 = st.columns(2)
        extra_aa = g1.number_input("Amortização extra anual — financiamento (R$/ano)", 0.0, 10_000_000.0, 0.0, 5000.0,
                                   format="%.0f", key="pay_extra",
                                   help="Valor fixo pago todo ano (no 12º mês) direto sobre o saldo devedor. Vale só para o financiamento.")
        modo_am = g2.radio("Efeito da amortização", ["Reduzir prazo", "Reduzir parcela"], horizontal=True, key="pay_modo",
                           help="Reduzir prazo: mantém a parcela e quita antes (economiza mais juros). "
                                "Reduzir parcela: mantém o prazo e diminui a parcela.")
        incluir = st.checkbox("Incluir ITBI e escritura/registro no total", value=True, key="pay_inc")

    ss.setdefault("rates_banks", pd.DataFrame(BANKS_DEFAULT))
    ss.setdefault("rates_cons", pd.DataFrame(CONS_DEFAULT))
    ss.setdefault("rates_date", RATES_DATE_DEFAULT)
    with st.expander(f"📊 Taxas de referência ({ss.rates_date})"):
        if st.button("🔄 Atualizar taxas via web (IA)", help="Usa a busca nativa do provedor: ~US$ 0,01 por busca + tokens."):
            try:
                with st.spinner("Pesquisando taxas atuais..."):
                    eff = refresh_rates(provider, (model.strip() or DEFAULT_MODELS[provider]))
                st.success(f"Taxas atualizadas. Custo da atualização: ~{usd(eff['cost_usd'])} ({brl2(eff['cost_usd'] * fx)}).".replace("&nbsp;", " "))
            except Exception as ex:
                st.error(f"Não consegui atualizar: {type(ex).__name__}: {str(ex)[:200]}{hint(ex)}")
        banks = st.data_editor(ss.rates_banks, num_rows="dynamic", hide_index=True, use_container_width=True, key="ed_banks",
                               column_config={"Taxa a.a. (%)": st.column_config.NumberColumn(min_value=0.0, max_value=40.0,
                                                                                            step=0.01, format="%.2f")})
        cons = st.data_editor(ss.rates_cons, num_rows="dynamic", hide_index=True, use_container_width=True, key="ed_cons",
                              column_config={"Taxa adm. (%)": st.column_config.NumberColumn(min_value=0.0, max_value=40.0, step=0.1),
                                             "Prazo máx. (meses)": st.column_config.NumberColumn(min_value=12, max_value=300, step=12),
                                             "Fundo reserva (%)": st.column_config.NumberColumn(min_value=0.0, max_value=10.0, step=0.5)})
        st.caption("Financiamento: taxas mínimas (nominal a.a. + TR) em reportagens de out/2026 (Exame/MySide) e jun/2026; "
                   "Caixa e Banco do Brasil podem ter reajustado depois. Consórcio: médias divulgadas pelo Serasa. "
                   "As taxas reais dependem do seu perfil, da renda e da entrada.")

    ref_custo, ref_sem = reforma_ui(item, kx)
    rows = pay_scenarios(preco, entrada, banks, cons, anos, n_cons, mes_cont, cota, itbi, desc, seg_f, tarifa, adm_m, tr,
                         seg_c, incluir, inc_cons, extra_aa, "prazo" if modo_am == "Reduzir prazo" else "parcela",
                         ref_custo, ref_sem)
    if entrada >= preco:
        st.success("Sua entrada cobre o valor do imóvel: dá para comprar à vista.")

    # ------------------------- resultado
    st.markdown("##### Comparativo")
    pool = [r for r in rows if r["Opção"] != "À vista"]
    best = [("Menor custo total", min(rows, key=lambda r: r["Total"]), "Total")]
    if pool:
        best.append(("Menor parcela inicial", min(pool, key=lambda r: r["1ª parcela"]), "1ª parcela"))
        com_cet = [r for r in pool if r["CET"] is not None]  # consórcio contemplado tarde não tem CET
        if com_cet:
            best.append(("Menor CET a.a.", min(com_cet, key=lambda r: r["CET"]), "CET"))
    st.markdown(tiles([(lbl, (f"{r[k]:.1f}<small>%</small>" if k == "CET" else money_html(r[k], None)), e(r["Opção"]))
                       for lbl, r, k in best]), unsafe_allow_html=True)
    show = pd.DataFrame([{
        "Opção": r["Opção"], "Detalhe": r["Detalhe"], "Entrada": brl(r["Entrada"]),
        "1ª parcela": brl(r["1ª parcela"]) if r["1ª parcela"] else "—", "Última": brl(r["Última"]) if r["Última"] else "—",
        "Total pago": brl(r["Total"]), "Custo extra": brl(r["Total"] - preco),
        "CET a.a.": f"{r['CET']:.1f}%" if r["CET"] is not None else "—",
        "Renda mín. (30%)": brl(r["Renda mín."]) if r["Renda mín."] else "—", "Prazo": r.get("Prazo", "—"),
        "Economia c/ amort.": brl(r["Economia"]) if r.get("Economia") else "—", "Posse": r["Posse"], "Alerta": r["Alerta"]}
        for r in sorted(rows, key=lambda r: r["Total"])])
    if not any(r.get("Economia") for r in rows):
        show = show.drop(columns=["Economia c/ amort."])
    st.dataframe(show, hide_index=True, use_container_width=True)
    st.bar_chart(pd.DataFrame({"Total pago (R$)": [r["Total"] for r in sorted(rows, key=lambda r: r["Total"])]},
                              index=[r["Opção"] for r in sorted(rows, key=lambda r: r["Total"])]), horizontal=True)
    st.caption("Total pago = entrada + parcelas + amortizações extras + tarifas + ITBI/escritura (se marcado) + reforma (se escolhida), em valores de hoje, sem reajustes "
               "futuros. Custo extra = total pago − valor do imóvel. CET aproximado (o do consórcio inclui o reajuste anual informado; o do financiamento usa a TR estimada). Consórcio não tem juros, mas tem taxa de "
               "administração, fundo de reserva e seguro, e a contemplação (lance ou sorteio) não é garantida. "
               "Simulação com taxas de referência: não substitui a proposta oficial nem aconselhamento financeiro. "
               "Confirme as condições com bancos e administradoras.")


def remove_selected():
    sel = set(ss.get("cart_rm", []))
    ss.cart = [c for i, c in enumerate(ss.cart) if f"{i + 1}. {c['titulo'][:50]}" not in sel]
    ss.cart_rm = []
    cart_save(ss.cart)


def clear_cart():
    ss.cart, ss.cart_rm = [], []
    cart_save([])


def reopen_search(b):
    ss.profile, ss.top3 = dict(b["perfil"]), b["top3"]


st.markdown(CSS, unsafe_allow_html=True)
st.markdown('<div class="hero"><div class="logo">🏠</div><div><h1>Agente Imobiliário</h1>'
            '<p>Informe bairro, valor e tamanho — busco as 3 melhores opções nos principais portais.</p></div></div>',
            unsafe_allow_html=True)
left, right = st.columns(2, gap="large")

with left:
    with st.tabs(["💬 Conversa"])[0]:
        box = st.container(height=H)
    prompt = st.chat_input("Ex.: apartamento em Pinheiros, até R$ 4.500, 60 m², aceita pet")

with box:
    if not ss.messages:
        st.info("Informe **bairro**, **valor** e **tamanho** do imóvel. Quanto mais detalhes, melhor a busca.")
    for m in ss.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    if prompt:
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            state = {
                "user_msg": prompt, "history": list(ss.messages), "profile": dict(ss.profile), "top3": ss.top3,
                "provider": provider, "model": model.strip() or DEFAULT_MODELS[provider],
                "cidade_default": cidade, "sites": sites or list(SITES)[:3], "attempt": 0,
                "native_fb": native_fb or motor == "IA (busca nativa)", "native_used": False, "engines": engines,
                "allow_unverified": mostrar_nv, "coll_cfg": coll_cfg, "collect_log": [], "apify_items": 0,
                "ratelimit": {}, "raw": {}, "dropped": [], "cands": [], "queries": [], "search_log": [], "llm_log": [],
                "trace": [], "errors": [], "reply": "", "intent": "", "missing": [],
            }
            with st.status("Trabalhando...", expanded=False) as status:
                _t0 = time.perf_counter()
                build_graph().run(state, on_step=lambda n: status.update(label=LABELS.get(n, n) + "..."))
                state["wall_ms"] = round((time.perf_counter() - _t0) * 1000)
                status.update(label="Pronto", state="error" if state["errors"] else "complete", expanded=False)
            st.markdown(state["reply"])
        _new = [{"role": "user", "content": prompt}, {"role": "assistant", "content": state["reply"]}]
        ss.messages += _new
        messages_add(_new)
        ss.profile = {k: v for k, v in state["profile"].items()}
        if state["intent"] == "busca" and not state["missing"]:
            ss.top3 = state["top3"]
            search_add(prompt, ss.profile, ss.top3)
        ss.last_state = state
        ss.last_eff = compute_eff(state, pin, pout)
        usage_add_run(ss.last_eff)
        if state.get("ratelimit"):
            ss.setdefault("rate", {})[state["provider"]] = state["ratelimit"]

with right:
    tab_res, tab_cart, tab_hist, tab_dbg, tab_eff = st.tabs(["🏘️ Resultado", "🛒 Carrinho", "🕘 Histórico", "🐞 Debug",
                                                             "⚡ Eficiência"])

    with tab_res:
        with st.container(height=H):
            if not ss.top3:
                st.markdown('<div class="empty">As 3 melhores opções aparecerão aqui.</div>', unsafe_allow_html=True)
            fin = ss.profile.get("finalidade")
            in_cart = {c["url"] for c in ss.cart}
            for i, o in enumerate(ss.top3, 1):
                st.markdown(card_html(i, o, fin), unsafe_allow_html=True)
                _k = cart_key(o["url"])
                ss[_k] = o["url"] in in_cart  # mantém o checkbox sincronizado com o carrinho
                st.checkbox("🛒 Guardar no carrinho", key=_k, on_change=toggle_cart, args=(_k, o))
                st.write("")

    with tab_cart:
        with st.container(height=H):
            import pandas as pd

            cart = ss.cart
            st.markdown(f"##### Carrinho · {len(cart)} imóve{'l' if len(cart) == 1 else 'is'}")
            if not cart:
                st.markdown('<div class="empty">Marque “Guardar no carrinho” nos resultados para comparar depois.</div>',
                            unsafe_allow_html=True)
            else:
                rows = []
                for c in cart:
                    pr, ar = c.get("preco"), c.get("area_m2")
                    rows.append({"Imóvel": c["titulo"], "Site": c["fonte"], "Tipo": c.get("tipo_detectado") or "—",
                                 "Preço": pr, "Área (m²)": ar, "R$/m²": round(pr / ar) if pr and ar else None,
                                 "Quartos": c.get("quartos"), "Aderência": c.get("aderencia"), "Busca": c.get("busca"),
                                 "Salvo em": c.get("salvo_em"), "Link": c["url"]})
                df = pd.DataFrame(rows)
                esc = lambda t: htmllib.escape(str(t)[:38])
                best = []
                for lbl, col, fn in (("Menor preço", "Preço", min), ("Maior área", "Área (m²)", max),
                                     ("Menor R$/m²", "R$/m²", min)):
                    ok = [(r[col], r["Imóvel"]) for r in rows if r[col]]
                    if ok:
                        v, t = fn(ok, key=lambda x: x[0])
                        val = money_html(v, None) if col != "Área (m²)" else f"{v}<small>m²</small>"
                        best.append((lbl, val, esc(t)))
                if best:
                    st.markdown(tiles(best), unsafe_allow_html=True)
                st.caption("Compare preços apenas entre imóveis da mesma finalidade (aluguel x venda), conforme a coluna Busca.")
                ev = st.dataframe(df, hide_index=True, use_container_width=True, on_select="rerun",
                                  selection_mode="single-row", key="cart_table", column_config={
                    "Preço": st.column_config.NumberColumn(format="R$ %d"),
                    "Área (m²)": st.column_config.NumberColumn(format="%d m²"),
                    "R$/m²": st.column_config.NumberColumn(format="R$ %d"),
                    "Aderência": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d%%"),
                    "Link": st.column_config.LinkColumn("Link", display_text="Abrir ↗"),
                })
                sel = ev.selection.rows if ev else []
                if sel and sel[0] < len(cart):
                    _it = cart[sel[0]]
                    if ss.get("pay_last") != _it["url"]:  # abre ao selecionar (e não reabre a cada rerun)
                        ss.pay_last = _it["url"]
                        pay_dialog(_it)
                else:
                    ss.pay_last = None
                if st.button("💳 Avaliar pagamento do imóvel selecionado", disabled=not sel, use_container_width=True,
                             key="btn_pay"):
                    pay_dialog(cart[sel[0]])
                if not sel:
                    st.caption("Clique em uma linha da tabela para avaliar o pagamento (à vista, financiamento ou consórcio).")
                m2 = [(f"{i + 1}. {r['Imóvel'][:22]}", r["R$/m²"]) for i, r in enumerate(rows) if r["R$/m²"]]
                if len(m2) > 1:
                    st.markdown("##### R$ por m²")
                    st.bar_chart(pd.DataFrame({"R$/m²": [v for _, v in m2]}, index=[k for k, _ in m2]))
                with st.expander("Ver os cartões dos imóveis"):
                    for i, c in enumerate(cart, 1):
                        st.markdown(card_html(i, c, c.get("finalidade")), unsafe_allow_html=True)
                st.multiselect("Remover do carrinho", [f"{i + 1}. {c['titulo'][:50]}" for i, c in enumerate(cart)],
                               key="cart_rm")
                b1, b2 = st.columns(2)
                b1.button("Remover selecionados", on_click=remove_selected, use_container_width=True,
                          disabled=not ss.get("cart_rm"))
                b2.button("Limpar carrinho", on_click=clear_cart, use_container_width=True)
                st.download_button("⬇️ Baixar comparação (CSV)", df.to_csv(index=False).encode("utf-8-sig"),
                                   "carrinho_imoveis.csv", "text/csv", use_container_width=True)

    with tab_hist:
        with st.container(height=H):
            hist = search_list(limit=30)
            st.markdown(f"##### Buscas anteriores · {len(hist)}")
            st.caption(f"Gravadas em {backend()}. Reabrir mostra de novo as 3 opções na aba Resultado.")
            if not hist:
                st.markdown('<div class="empty">As buscas concluídas ficam guardadas aqui.</div>', unsafe_allow_html=True)
            for b in hist:
                pf = b["perfil"]
                quando = time.strftime("%d/%m %H:%M", time.localtime(b["ts"]))
                resumo = " · ".join(str(x) for x in (pf.get("tipo"), pf.get("bairro"), pf.get("cidade"),
                                                     pf.get("finalidade")) if x)
                with st.expander(f"{quando} · {resumo or b['pergunta'][:60]} · {len(b['top3'])} opção(ões)"):
                    st.caption(b["pergunta"])
                    for o in b["top3"]:
                        st.markdown(f"- [{htmllib.escape(o.get('titulo') or o['url'])}]({o['url']}) · "
                                    f"{brl(o['preco']) if o.get('preco') else 'preço não informado'}")
                    st.button("Reabrir no Resultado", key=f"reopen_{b['id']}", on_click=reopen_search, args=(b,))

    with tab_dbg:
        with st.container(height=H):
            s = ss.last_state
            if not s:
                st.caption("Faça uma busca para ver o debug.")
            else:
                for e in s["errors"]:
                    st.error(e)
                t = st.tabs(["Grafo", "LLM", "Buscas", "Candidatos", "Descartados", "Estado", "Coletores"])
                with t[6]:
                    st.caption("Leitura direta dos portais (1ª fonte). Sites com 3+ anúncios aqui não passam pelo buscador.")
                    st.dataframe(s.get("collect_log", []), use_container_width=True)
                with t[0]:
                    st.dataframe(s["trace"], use_container_width=True)
                    st.caption(f"Tempo total: {sum(x['ms'] for x in s['trace'])} ms")
                with t[1]:
                    ws = sum(x.get("web_searches", 0) for x in s["llm_log"])
                    st.caption(f"Tokens: in={sum(x['tokens_in'] for x in s['llm_log'])} "
                               f"out={sum(x['tokens_out'] for x in s['llm_log'])} · "
                               f"buscas nativas: {ws} (~US$ {ws * 0.01:.2f} em taxa de busca)")
                    for x in s["llm_log"]:
                        with st.expander(f"{x['nó']} · {x['modelo']} · {x['ms']} ms"):
                            st.json(x)
                with t[2]:
                    st.dataframe(s["search_log"], use_container_width=True)
                with t[3]:
                    st.json([{k: v for k, v in c.items() if k != "trecho"} for c in s["cands"]], expanded=False)
                with t[4]:
                    st.caption("Links descartados e o motivo (listagem, área abaixo do mínimo, preço, fora do ar).")
                    st.dataframe(s["dropped"], use_container_width=True)
                with t[5]:
                    st.json({"perfil": s["profile"], "intent": s["intent"], "faltando": s["missing"],
                             "tentativas": s["attempt"], "native_usada": s["native_used"]}, expanded=False)

    with tab_eff:
        with st.container(height=H):
            import pandas as pd

            e = ss.last_eff
            st.markdown("##### Última consulta")
            if not e:
                st.markdown('<div class="empty">Faça uma busca para ver custo e tempo.</div>', unsafe_allow_html=True)
            else:
                st.markdown(tiles([
                    ("Custo da consulta", usd(e["cost_usd"]), brl2(e["cost_usd"] * fx)),
                    ("Tempo total", secs(e["wall_ms"]), f"{e['llm_calls']} chamada(s) de IA"),
                    ("Tempo de busca", secs(e["busca_ms"]), "web + leitura dos anúncios"),
                    ("Tokens", f"{e['tin'] + e['tout']:,}".replace(",", "."), f"{e['tin']:,} in · {e['tout']:,} out".replace(",", ".")),
                    ("Busca nativa", f"{e['searches']}", usd(e["cost_search"]) + " em taxas"),
                    ("Cache de buscas", f"{e['cache_hits']}/{e['ddg_queries']}", "queries sem custo/espera"),
                ]), unsafe_allow_html=True)
                st.caption(f"Modelo: {e['provider']} · {e['model']} · custo de tokens {usd(e['cost_tokens'])}".replace("&nbsp;", " "))
                ph = e["phases"]
                if ph:
                    st.markdown("##### Onde o tempo foi gasto (ms)")
                    st.bar_chart(pd.DataFrame({"ms": list(ph.values())}, index=list(ph.keys())), horizontal=True)

            _u = usage_load()
            since = _u["since"].get(provider, 0)
            _since_runs = [r for r in _u["runs"] if r["provider"] == provider and r["ts"] >= since]
            runs = [r for r in _since_runs if r.get("kind") != "taxas"]
            extra_taxas = sum(r["cost_usd"] for r in _since_runs if r.get("kind") == "taxas")
            allp = [r for r in _u["runs"] if r["provider"] == provider]
            st.markdown(f"##### Acumulado · {provider}")
            if runs:
                gasto = sum(r["cost_usd"] for r in runs) + extra_taxas
                st.markdown(tiles([
                    ("Consultas", f"{len(runs)}", f"{len(allp)} no histórico"),
                    ("Gasto contabilizado", usd(gasto), brl2(gasto * fx)),
                    ("Custo médio", usd(gasto / len(runs)), "por consulta"),
                    ("Tempo médio", secs(sum(r["wall_ms"] for r in runs) / len(runs)), "por consulta"),
                ]), unsafe_allow_html=True)
                st.bar_chart(pd.DataFrame({"US$ por consulta": [r["cost_usd"] for r in runs[-20:]]}))
            else:
                gasto = extra_taxas
                st.caption("Nenhuma consulta contabilizada para este provedor ainda.")

            st.markdown(f"##### Saldo disponível · {provider}")
            budget = float(_u["budget"].get(provider, 0.0))
            if budget > 0:
                resta = budget - gasto
                st.markdown(tiles([
                    ("Saldo estimado", usd(max(resta, 0)), brl2(max(resta, 0) * fx)),
                    ("Saldo informado", usd(budget), "ponto de partida"),
                    ("Consultas restantes", f"~{int(max(resta, 0) / (gasto / len(runs))):,}".replace(",", ".") if runs and gasto > 0 else "—",
                     "pelo custo médio"),
                ]), unsafe_allow_html=True)
                if resta < budget * 0.1:
                    st.warning("Saldo estimado abaixo de 10% do informado.")
            else:
                st.info("Informe seu saldo atual em **💰 Custos e saldo** (barra lateral). Até onde sei, OpenAI e "
                        "Anthropic não expõem o saldo por chave de API: o app desconta o custo de cada consulta "
                        "do valor que você informar. O saldo real fica no console de cobrança do provedor.")
            rl = ss.get("rate", {}).get(provider)
            if rl:
                st.markdown("##### Limite de uso da API (janela atual)")
                st.markdown(tiles([(k.capitalize(), str(v), "") for k, v in rl.items()]), unsafe_allow_html=True)
                st.caption("Vem dos headers da última chamada; é o limite de taxa, não o saldo financeiro.")
