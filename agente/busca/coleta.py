"""Coletores diretos: páginas de busca dos portais, API glue e Apify."""
import concurrent.futures as cf
from datetime import date
import html as htmllib
import json
import re
import requests
import time
from urllib.parse import urljoin
from urllib.parse import urlparse

from agente.busca.filtros import find_vagas, first_price, is_listing_url, norm
from agente.busca.web import BLOCKED_HINTS, first_area, http_get
from agente.config import APIFY_DEFAULT_INPUT, AREA_TOL_DOWN, CITY_UF, GLUE_COLLECTORS, GLUE_TIPOS, PRICE_TOL, SITES, UA, UF_NAMES
from agente.infra import CACHE, cached, secret
from agente.seguranca import foto_segura, preencher, redigir
from agente.titulos import find_endereco, montar_titulo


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
                     tipo=p.get("tipo") or "", tipo_path=TIPO_PATH.get(p.get("tipo") or "", ""), valor_max=int(p["valor_max"]), preco_max=int(p["valor_max"] * (1 + PRICE_TOL)), area_min=int(p["area_m2"]) - AREA_TOL_DOWN)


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


FOTO_MODELO = {"description": "foto", "action": "fit-in", "width": "614", "height": "460"}  # modelo de URL da API glue
URL_KEYS = ("url", "link", "href", "canonicalUrl", "permalink", "listingUrl", "detailUrl", "urlImovel")
RENT_KEYS = ("rentPrice", "rent", "aluguel", "valorAluguel", "monthlyRent", "rentValue")
SALE_KEYS = ("salePrice", "valorVenda", "sellPrice", "askingPrice")
ANY_PRICE_KEYS = ("price", "preco", "valor", "listingPrice", "totalPrice")
AREA_KEYS = ("usableAreas", "usableArea", "area", "areaUtil", "area_util", "privateArea", "livingArea", "totalArea",
             "totalAreas", "areaM2", "m2", "floorSize")
TITLE_KEYS = ("title", "name", "titulo", "headline")
TYPE_KEYS = ("type", "unitTypes", "propertyType", "tipo", "houseType")
HOOD_KEYS = ("neighbourhood", "neighborhood", "bairro", "regionName")
CITY_KEYS = ("city", "cidade", "addressLocality")
VAGAS_KEYS = ("parkingSpaces", "parkingSpots", "parkingSpace", "garageSpaces", "garages", "vagas", "vagasGaragem", "garagem")


def _coord(d, addr):
    """(lat, lon) do anúncio, quando o portal informa (glue: address.point; JSON-LD: geo)."""
    for o in (d.get("geo"), addr.get("point"), d.get("point"), addr, d):
        if not isinstance(o, dict):
            continue
        for a, b in (("latitude", "longitude"), ("lat", "lon"), ("lat", "lng"), ("approximateLat", "approximateLon")):
            try:
                lat, lon = float(o[a]), float(o[b])
            except (KeyError, TypeError, ValueError):
                continue
            if -35 <= lat <= 6 and -75 <= lon <= -30:  # dentro do Brasil
                return lat, lon
    return None


def _foto(d, base):
    """URL da 1ª foto do anúncio ("" se o portal não informa). Glue: medias, com modelo de URL; Pilar: images."""
    for k in ("medias", "thumbnailUrl", "image", "images", "photos"):
        v = d.get(k)
        for x in v if isinstance(v, list) else [v]:
            if isinstance(x, dict):
                if x.get("type") not in (None, "IMAGE", "ImageObject"):
                    continue  # vídeo ou tour virtual
                x = x.get("url") or x.get("contentUrl") or x.get("watermarkUrl")
            if isinstance(x, str) and x:
                if "quintoandar.com.br" in base:  # às vezes vem só o nome do arquivo; "med" é nítida no cartão
                    x = re.sub(r"^(?:https://www\.quintoandar\.com\.br/img/sml/)?(?=[^/]+$)", "https://www.quintoandar.com.br/img/med/", x)
                foto = foto_segura(urljoin(base, preencher(x, FOTO_MODELO)))
                if foto:
                    return foto
    return ""


def _fotos_dos_links(html, base):
    """{url do anúncio: 1ª foto dentro do link}, para portais que só trazem a foto no HTML (Loft, Chaves na Mão)."""
    out = {}
    for m in re.finditer(r'<a\b[^>]*href="([^"#]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
        img = re.search(r'<img\b[^>]*\bsrc="([^"]+)"', m.group(2), re.I)
        if img:
            foto = foto_segura(urljoin(base, htmllib.unescape(img.group(1))))
            if foto:
                out.setdefault(urljoin(base, m.group(1)), foto)
    return out


def _foto_pelo_codigo(html, url):
    """Foto citada em outro ponto da página com o código do anúncio no caminho (cartões que a Loft carrega depois)."""
    codigo = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    if not re.fullmatch(r"\w{6,20}", codigo):
        return ""
    m = re.search(rf'https://[^"\'\s\\<>]+/{codigo}/[^"\'\s\\<>]+\.(?:jpe?g|webp|png)', html)
    return foto_segura(m.group(0)) if m else ""


def _endereco(d, addr):
    rua = _first(addr, ("streetAddress", "street", "logradouro", "rua", "endereco"))
    if not isinstance(rua, str) or not rua.strip() or "não disponível" in rua.lower():
        return find_endereco(" ".join(str(d.get(k) or "") for k in ("title", "name", "description", "descricao")))
    rua = re.sub(r",\s*[^,\d]+$", "", rua.strip())  # QuintoAndar manda "Rua X, Pinheiros": o bairro já vem à parte
    numero = _first(addr, ("streetNumber",))
    return f"{rua}, {numero}" if numero and rua and str(numero) not in rua else rua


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
    title = str(_first(d, TITLE_KEYS) or "").strip()
    if area is None and price:  # ex.: Chaves na Mão só traz a área no título ("45 m²") e na URL ("...-45m2-RS850000/")
        m = re.search(r"-(\d{2,4})m2(?:-|/|$)", urlparse(url).path)
        area = first_area(title) or (int(m.group(1)) if m and 10 <= int(m.group(1)) <= 2000 else None)
    if not price and not area:
        return None
    tipo = _first(d, TYPE_KEYS)
    tipo = GLUE_TIPOS.get(str(tipo), str(tipo or "")).lower()
    addr = d.get("address") if isinstance(d.get("address"), dict) else d
    hood, city = _first(addr, HOOD_KEYS) or _first(d, HOOD_KEYS), _first(addr, CITY_KEYS) or _first(d, CITY_KEYS)
    quartos = _num(_first(d, ("bedrooms", "quartos", "dormitorios", "rooms")))
    vagas = _num(_first(d, VAGAS_KEYS))
    if vagas is None or not 0 <= vagas <= 20:  # ex.: Chaves na Mão só cita as vagas no título/descrição
        vagas = find_vagas(" ".join(str(d.get(k) or "") for k in ("title", "name", "description", "descricao")))
    ano = _num(_first(d, ("yearBuilt", "constructionYear", "buildYear", "anoConstrucao", "ano_construcao")))
    idade = max(date.today().year - ano, 0) if ano and 1900 <= ano <= date.today().year + 4 else None
    label = " ".join(x for x in (tipo.capitalize() if tipo else "Imóvel", f"{area} m²" if area else "",
                                 f"em {hood}" if hood else "") if x)
    nest = next((d[k] for k in ("about", "itemOffered") if isinstance(d.get(k), dict)), {})  # JSON-LD aninhado
    local = {**nest, **d}
    local_addr = local.get("address") if isinstance(local.get("address"), dict) else addr
    return {"url": url, "fonte": site, "titulo": (title or label)[:160],
            "trecho": (f"{tipo} {label}. {hood or ''}, {city or ''}. {quartos or ''} quartos"
                      + (f", {vagas} vaga{'s' if vagas != 1 else ''}" if vagas is not None else ""))[:350],
            "preco": price, "area": area, "quartos": quartos, "vagas": vagas, "cidade_item": str(city or ""), "bairro_item": str(hood or ""), "idade": idade,
            "endereco": _endereco(d, local_addr), "coord": _coord(local, local_addr), "foto": _foto(local, base)}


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


_NUXT_REFS = ("Reactive", "ShallowReactive", "Ref", "ShallowRef", "EmptyRef")


def nuxt_payload(html, max_depth=4):
    """Decodifica o __NUXT_DATA__ (formato devalue: lista plana com referências por índice) de sites Nuxt, como o Pilar Homes.
    Devolve os objetos de anúncio (têm askingPrice/rentPrice e commercialId) já com os campos aninhados resolvidos."""
    m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return []
    try:
        arr = json.loads(m.group(1))
    except ValueError:
        return []

    def res(i, depth=0):
        v = arr[i]
        if depth > max_depth:
            return None
        if isinstance(v, dict):
            return {k: res(x, depth + 1) if isinstance(x, int) and not isinstance(x, bool) else x for k, x in v.items()}
        if isinstance(v, list):
            if len(v) == 2 and v[0] in _NUXT_REFS and isinstance(v[1], int):
                return res(v[1], depth + 1)
            return [res(x, depth + 1) if isinstance(x, int) and not isinstance(x, bool) else x for x in v]
        return v

    out = []
    for i, v in enumerate(arr):
        if isinstance(v, dict) and "commercialId" in v and ("askingPrice" in v or "rentPrice" in v):
            d = res(i)
            if isinstance(d, dict):
                out.append(d)
    return out


def extract_listings(html, base, fin, site):
    """Extrai anúncios de uma página de busca: JSON-LD > dados JSON embutidos (Next.js etc.) > links da página."""
    out = {}
    blobs = re.findall(r'<script[^>]+type="application/(?:ld\+)?json"[^>]*>(.*?)</script>', html, re.S | re.I)
    blobs += re.findall(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S | re.I)
    blobs += re.findall(r'window\.__(?:INITIAL_STATE|PRELOADED_STATE|NUXT|APOLLO_STATE)__\s*=\s*(\{.*?\});?\s*</script>',
                        html, re.S)
    nuxt = nuxt_payload(html)
    for d in nuxt:  # Pilar Homes: anúncios com url = /imovel/<commercialId>/<slug>
        if not d.get("rentPrice" if fin == "alugar" else "askingPrice"):
            continue  # o Pilar devolve os mesmos anúncios de venda na URL de aluguel: ignora o que não é da finalidade
        ad = d.get("ad") if isinstance(d.get("ad"), dict) else {}
        d = {**d, "url": f"/imovel/{d['commercialId']}/{d.get('slug') or ''}".rstrip("/"), "title": ad.get("title"),
             "bairro": d.get("region"), "city": d.get("city"), "description": ad.get("description")}
        it = listing_from_dict(d, base, fin, site)
        if it:
            it["tipo"] = str((d.get("propertyType") or {}).get("name") or "").lower()
            out[it["url"]] = it
    for b in ([] if nuxt else blobs):  # com payload Nuxt, o JSON-LD só repete (ou mistura) os mesmos anúncios
        try:
            data = json.loads(b)
        except ValueError:
            continue
        dicts = []
        _walk_json(data, dicts, [200_000])
        for d in dicts:
            it = listing_from_dict(d, base, fin, site)
            if not it:
                continue
            antigo = out.get(it["url"])
            if not antigo or (it["preco"] and not antigo["preco"]):
                out[it["url"]], antigo, it = it, it, antigo or {}
            for k in ("endereco", "coord", "foto"):  # o mesmo anúncio aparece em vários blocos: junta os dados
                if not antigo.get(k) and it.get(k):
                    antigo[k] = it[k]
    if len(out) < 3 and not nuxt:  # sem dados estruturados: lê os links de anúncio e o texto ao redor
        for m in re.finditer(r'<a\b[^>]*href="([^"#]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
            url = urljoin(base, m.group(1))
            if url in out or not is_listing_url(url) or urlparse(url).netloc.replace("www.", "") not in base:
                continue
            corpo = re.sub(r'<(\w+)[^>]*display:\s*none[^>]*>[^<]*</\1>', " ", m.group(2))  # códigos ocultos (Loft)
            inner = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", corpo)).strip()
            if first_price(inner) or first_area(inner):  # o link envolve o cartão inteiro: não lê o cartão vizinho
                ctx = inner[:400]
            else:
                ctx = re.sub(r"<[^>]+>", " ", html[m.start():m.end() + 1500])
                ctx = re.sub(r"\s+", " ", ctx)[:400]
            pr, ar = first_price(ctx), first_area(ctx)
            title = inner if len(inner) >= 8 else ctx
            if ar and str(ar) not in title:
                title += f" · {ar} m²"
            if pr or ar:
                q = re.search(r"(\d{1,2})\s*(?:quartos?|dorms?|dormit[oó]rios?)", ctx, re.I)
                it = {"url": url, "fonte": site, "titulo": title[:120], "trecho": ctx, "preco": pr, "area": ar,
                      "quartos": int(q.group(1)) if q else None, "vagas": find_vagas(ctx), "cidade_item": "",
                      "endereco": find_endereco(ctx)}
                if len(inner) > 90 or len(inner) < 8:  # texto do cartão inteiro não é nome: monta um
                    it["titulo"] = montar_titulo({**it, "titulo": ""})
                out[url] = it
    if any(not it.get("foto") for it in out.values()):
        fotos = _fotos_dos_links(html, base)
        for url, it in out.items():
            it["foto"] = it.get("foto") or fotos.get(url, "") or _foto_pelo_codigo(html, url)
    return list(out.values())


PAGINACAO = {"Pilar Homes": ("page", 4)}  # parâmetro de página e nº de páginas (12 anúncios por página no Pilar)


def collect_page(site, tmpl, ctx, fin):
    items, where = _collect_page1(site, tmpl, ctx, fin)
    if items and site in PAGINACAO:
        param, n = PAGINACAO[site]
        base = where.split(" [")[0]
        seen = {i["url"] for i in items}
        for pg in range(2, n + 1):
            try:
                r = http_get(base + ("&" if "?" in base else "?") + f"{param}={pg}")
                if r.status_code >= 400:
                    break
                novos = [i for i in extract_listings(r.text[:3_000_000], str(r.url), fin, site) if i["url"] not in seen]
            except Exception:
                break
            if not novos:
                break
            seen.update(i["url"] for i in novos)
            items += novos
        where += f" [{n} págs. máx.; {len(items)} anúncios]"
    return items, where


def _collect_page1(site, tmpl, ctx, fin):
    if site in ("QuintoAndar", "Pilar Homes") and "{tipo_path}" not in tmpl:
        tmpl += "{tipo_path}"
    tries = [tmpl]
    if "{tipo_path}" in tmpl:  # página filtrada por tipo às vezes vem sem dados embutidos: tenta também a página geral
        tries.append(tmpl.replace("{tipo_path}", ""))
    last = ""
    for t in tries:
        url = preencher(t, ctx)
        r = http_get(url)
        if r.status_code >= 400:
            if t != tries[-1] and r.status_code not in (403, 429):  # ex.: 404 na página filtrada por tipo: tenta a geral
                last = url
                continue
            raise RuntimeError(f"HTTP {r.status_code}{' (bloqueio)' if r.status_code in (403, 429) else ''}")
        items = extract_listings(r.text[:3_000_000], str(r.url), fin, site)
        if items:  # só é bloqueio se não veio nenhum anúncio (páginas normais citam "captcha" em scripts)
            return items, url + ("" if t == tries[0] else " [sem filtro de tipo]")
        probe = norm(r.text[:3000]).replace("-", " ")
        if any(h in probe for h in BLOCKED_HINTS):
            raise RuntimeError("página anti-robô (captcha)")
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
        params = {**base, **filt, "from": pg * base["size"]}
        r = get(params)
        if r.status_code in (400, 422) and filt:  # filtro não aceito: tenta sem ele
            filt, note = {}, "sem filtros (API recusou)"
            r = get({**base, "from": pg * base["size"]})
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
            L.setdefault("medias", row.get("medias"))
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
        return preencher(obj, ctx)
    if isinstance(obj, list):
        return [_fill(x, ctx) for x in obj]
    if isinstance(obj, dict):
        return {k: _fill(v, ctx) for k, v in obj.items()}
    return obj


def collect_apify(site, actor, input_tmpl, ctx, fin):
    """Roda um ator do Apify (proxies residenciais; contorna bloqueios). Precisa de APIFY_TOKEN nos secrets. Pago por item."""
    ator = actor.strip().replace("/", "~")
    if not re.fullmatch(r"[\w.-]+(?:~[\w.-]+)?", ator):
        raise ValueError("ator inválido: use o formato usuario/nome-do-ator")
    body = _fill(json.loads(input_tmpl or APIFY_DEFAULT_INPUT), ctx)
    r = requests.post(f"https://api.apify.com/v2/acts/{ator}/run-sync-get-dataset-items",
                      params={"timeout": 150, "maxItems": 40, "clean": 1},
                      headers={"Authorization": f"Bearer {secret('APIFY_TOKEN')}"},  # fora da URL, que aparece em erros e logs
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
            ctx_site = _SafeDict(ctx, search_url=preencher(cfg.get("pages", {}).get(site) or "", ctx))
            jobs.append((site, "Apify", lambda site=site, ap=ap, c=ctx_site: collect_apify(site, ap["actor"], ap.get("input"), c, fin)))
        elif site in GLUE_COLLECTORS and cfg.get("glue_on", True):
            jobs.append((site, "API glue", lambda site=site: collect_glue(site, ctx, fin)))
        elif (cfg.get("pages") or {}).get(site):
            jobs.append((site, "Página de busca", lambda site=site: collect_page(site, cfg["pages"][site], ctx, fin)))

    def run(job):
        site, metodo, fn = job
        t0 = time.perf_counter()
        key = f"coll4:{site}:{metodo}:{json.dumps(dict(ctx), sort_keys=True, ensure_ascii=False)}"
        try:
            res, hit = cached(key, fn)
            items, where = res[0], res[1]
            billed = res[2] if len(res) > 2 and not hit else 0
            if not items:
                CACHE.pop(key, None)
            return items, {"site": site, "método": metodo, "status": "ok" if items else "0 anúncios",
                           "anúncios": len(items), "cache": hit, "ms": round((time.perf_counter() - t0) * 1000),
                           "erro": "", "url": where}, billed
        except Exception as e:
            return [], {"site": site, "método": metodo, "status": "falhou", "anúncios": 0, "cache": False,
                        "ms": round((time.perf_counter() - t0) * 1000), "erro": f"{type(e).__name__}: {redigir(e)[:120]}",
                        "url": ""}, 0

    items, log, billed = [], [], 0
    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        for it, lg, b in ex.map(run, jobs):
            items += it
            log.append(lg)
            billed += b
    return items, log, billed
