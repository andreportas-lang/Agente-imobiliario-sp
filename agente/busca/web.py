"""Buscadores web (DuckDuckGo, Serper, Tavily, SearXNG, Brave) e leitura de anúncios."""
import concurrent.futures as cf
import html as htmllib
import json
import re
import requests
import time
from urllib.parse import urlparse

from agente.busca.filtros import AREA_RE, find_vagas, first_price, is_listing_url, norm
from agente.config import SITES, UA
from agente.infra import secret
from agente.seguranca import MAX_BYTES, dominio_confere, foto_segura, redigir, seguir


def first_area(text):
    vals = [int(m) for m in AREA_RE.findall(text or "")]
    vals = [v for v in vals if 10 <= v <= 2000]
    return vals[0] if vals else None


def site_name(url):
    host = (urlparse(url).hostname or "").removeprefix("www.")
    for name, dom in SITES.items():
        if dominio_confere(url, dom):
            return name
    return host


DDG_CFG = {"backend": "auto", "proxy": None}  # ajustado na página Ajustes / secrets (DDG_PROXY)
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
    """GET com impressão digital de navegador (curl_cffi), se instalado; senão requests. Ajuda com sites que bloqueiam robôs.
    Só abre endereços públicos: cada destino, inclusive de redirecionamento, é conferido antes (agente/seguranca.py)."""
    try:
        from curl_cffi import CurlOpt
        from curl_cffi import requests as creq
    except ImportError:
        with requests.Session() as s:
            return seguir(url, lambda u, _: s.get(u, headers=UA, timeout=8, allow_redirects=False))
    cookies = creq.Cookies()  # os cookies de um redirecionamento valem no seguinte

    def abrir(u, destino):
        host, porta, ip = destino
        opts = {CurlOpt.MAXFILESIZE_LARGE: MAX_BYTES}
        if ip:  # conecta no IP que foi conferido: o DNS não pode mudar entre a conferência e a conexão
            opts[CurlOpt.RESOLVE] = [f"{host}:{porta}:{f'[{ip}]' if ':' in ip else ip}"]
        with creq.Session(curl_options=opts, cookies=cookies) as s:
            r = s.get(u, headers={"Accept-Language": "pt-BR,pt;q=0.9"}, impersonate="chrome", timeout=8,
                      allow_redirects=False)
            cookies.update(s.cookies)
            return r

    return seguir(url, abrir)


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
    foto = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', html, re.I)
    out["foto"] = foto_segura(htmllib.unescape(foto.group(1))) if foto else ""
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
    m = re.search(r'"(?:parkingSpaces|parkingSpots|garageSpaces)"\s*:\s*\[?\s*(\d{1,2})\b', html)
    out["vagas"] = int(m.group(1)) if m else (find_vagas(head) if find_vagas(head) is not None else find_vagas(body))
    return out



def test_engines():
    """Testa cada motor/backend com uma busca simples e mede o tempo. Também testa a conexão com o DuckDuckGo."""
    import importlib.metadata as md
    import pandas as pd

    q = "apartamento para alugar pinheiros são paulo"
    jobs = [(f"DuckDuckGo · {b}", (lambda b=b: ddg(q, 5, (b,)))) for b in ("auto", "duckduckgo", "bing", "brave", "google", "yahoo", "mojeek")]
    for name, key in ENGINE_KEYS.items():
        if secret(key):
            jobs.append((name, (lambda name=name: ENGINES[name](q, 5))))

    def conn():
        r = requests.get("https://html.duckduckgo.com/html/", params={"q": "teste"}, headers=UA, timeout=8)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code} (bloqueio/captcha)")
        return [1]

    jobs.append(("Conexão com html.duckduckgo.com", conn))

    def run(job):
        name, fn = job
        t0 = time.perf_counter()
        try:
            res = fn()
            out = ("ok" if res or name.startswith("Conexão") else "respondeu vazio"), len(res or []), ""
        except Exception as e:
            out = "falhou", 0, f"{type(e).__name__}: {redigir(e)[:110]}"
        return {"Teste": name, "Status": out[0], "Resultados": out[1], "ms": round((time.perf_counter() - t0) * 1000), "Erro": out[2]}

    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        rows = list(ex.map(run, jobs))
    try:
        ver = md.version("ddgs")
    except Exception:
        ver = "não instalada (usando duckduckgo_search?)"
    return pd.DataFrame(rows), ver
