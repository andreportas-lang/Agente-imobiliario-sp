"""Nós do grafo de busca e montagem do grafo."""
import concurrent.futures as cf
import hashlib
import json
import random
import time

from agente import proximidade
from agente.busca.coleta import ensure_fin, run_collectors
from agente.busca.filtros import TIPO_QUERY, brl, canon_tipo, chave_anuncio, find_vagas, first_price, is_listing_url, main_tipo, norm, ok_price, reject_reason
from agente.busca.web import fetch_meta, first_area, search_web, site_name
from agente.config import AREA_TOL_DOWN, PRICE_TOL, SITES, SITE_PATH
from agente.criterios import ler_criterios
from agente.duplicados import mesmo_imovel, unificar
from agente.infra import CACHE, cached, hint
from agente.llm import falha_ia, llm, llm_web, num, parse_json
from agente.motor import Graph
from agente.ranking import pontos_extras
from agente.seguranca import redigir
from agente.titulos import titulo_limpo


JA_NO_CARRINHO, JA_DESCARTADO = "já está nos salvos", "descartado por você"


def motivo_oculto(s, url, anuncio=None):
    """Motivo para não trazer o anúncio de novo (já está no carrinho ou foi descartado pelo usuário), ou "".
    Com os dados do anúncio, vale também para o mesmo imóvel publicado em outro portal."""
    if "ocultos" not in s:
        s["ocultos"] = {chave_anuncio(o.get("url")): m for m, itens in
                        ((JA_DESCARTADO, s.get("descartados")), (JA_NO_CARRINHO, s.get("cart"))) for o in itens or []}
    motivo = s["ocultos"].get(chave_anuncio(url), "")
    if motivo or not anuncio:
        return motivo
    fin = s["profile"].get("finalidade")
    atual = {**anuncio, "finalidade": fin}
    return next((m for m, itens in ((JA_DESCARTADO, s.get("descartados")), (JA_NO_CARRINHO, s.get("cart")))
                 for o in itens or [] if mesmo_imovel(atual, o)), "")


def sem_repetidos(s, cands):
    """Um anúncio por imóvel; os repetidos entram no log de descartados com o link do que ficou."""
    mantidos, repetidos = unificar(cands)
    s["dropped"] += [{"url": c["url"], "motivo": f"mesmo imóvel de outro anúncio ({m['fonte']}): {m['url']}"}
                     for c, m in repetidos]
    return mantidos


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
        "extras (texto curto com outras preferências, ex: aceita pet, andar alto), "
        "referencias (lista de lugares perto dos quais o usuário quer ficar, ex: ['metrô Faria Lima', 'Parque Ibirapuera']; "
        "o bairro procurado não entra na lista), sem_referencias (true só se ele disser que a localização não importa mais), "
        "reforma ('sim' se aceita imóvel para reformar, 'nao' se quer pronto para morar, senão null), "
        "idade_max (idade máxima do prédio em anos, número ou null). Use null para o que não foi informado."
    )
    try:
        data = parse_json(llm(s, "extract", system, user, max_tokens=1500, as_json=True))
    except Exception as e:
        s["errors"].append(f"[extract] fallback regex ({redigir(e)}){hint(e)}")
        s["ia_erro"] = falha_ia(e, s["provider"])
        data = ler_criterios(msg, prof)
    refs = data.get("referencias")
    refs = [refs] if isinstance(refs, str) else refs
    refs = [str(r).strip()[:80] for r in refs or [] if str(r or "").strip()]
    mudou_bairro = data.get("bairro") and prof.get("bairro") and norm(data["bairro"]) != norm(prof["bairro"])
    if refs:
        prof["referencias"] = refs[:proximidade.MAX_REFS]
    elif mudou_bairro or data.get("sem_referencias") is True:
        prof.pop("referencias", None)
    if data.get("reforma") in ("sim", "nao"):
        prof["reforma"] = data["reforma"]
    if num(data.get("idade_max")):
        prof["idade_max"] = int(num(data["idade_max"]))
    for k in ["bairro", "cidade", "valor_max", "finalidade", "area_m2", "quartos", "vagas", "extras"]:
        v = data.get(k)
        if k in ("valor_max", "area_m2", "quartos", "vagas"):
            v = num(v)
        if v not in (None, "", 0):
            prof[k] = v
    if canon_tipo(data.get("tipo")):
        prof["tipo"] = canon_tipo(data["tipo"])
    if data.get("finalidade"):
        prof["_finalidade_inferida"] = False
    prof.setdefault("cidade", s["cidade_default"])
    prof.update(s.get("perfil_botao") or {})  # resposta dada por botão: vale mesmo que a IA não a extraia
    s["intent"] = "busca" if s.get("perfil_botao") else data.get("intent", "busca")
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
    if s.get("ia_erro"):  # sem isto, a falha da IA parece um pedido repetido dos mesmos dados
        s["reply"] = (f"{s['ia_erro']} Por isso li sua mensagem sem IA e não identifiquei: **{falta}**. "
                      "Toque em **Editar busca** e preencha os campos: a busca funciona mesmo sem a IA.")
        return "IA indisponível; pediu dados faltantes"
    s["reply"] = (f"Para buscar, ainda preciso de: **{falta}**. "
                  "Pode também me contar quartos, vagas, se aceita pet, ou lugares perto dos quais quer ficar "
                  "(ex.: perto do metrô Faria Lima).")
    return "pediu dados faltantes (sem LLM)"


def n_answer(s):
    ctx = json.dumps([{k: v for k, v in o.items() if k != "foto"} for o in s["top3"]], ensure_ascii=False)[:4000]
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
        why = motivo_oculto(s, it["url"], {**it, "bairro": hood})
        if why:  # fora daqui, não conta como opção boa: se faltarem novas, a busca continua nas outras fontes
            s["dropped"].append({"url": it["url"], "motivo": why})
            continue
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
                            "erro": f"{type(e).__name__}: {redigir(e)[:120]}"})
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
    return "native" if (not s["raw"] and s["native_fb"] and not s["native_used"] and not s.get("ia_erro")) else "rank"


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
    vistos = [o["url"] for o in (s.get("descartados") or [])[:20] + (s.get("cart") or [])[-20:] if o.get("url")]
    if vistos:
        user += "\nO usuário já viu estes anúncios; NÃO os retorne, traga outros:\n" + "\n".join(vistos)
    nkey = "native:" + hashlib.md5(json.dumps([crit, domains, s["provider"], s["model"], vistos], ensure_ascii=False,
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


def diversify(cands):
    """Ordena por score e, no empate, alterna os portais (1º de cada portal, depois o 2º...).
    Sem isso, os anúncios diretos empatam no score máximo e o corte em 20 fica só com o primeiro portal da lista."""
    cands = sorted(cands, key=lambda c: c.get("score", 0), reverse=True)
    pos, seen = {}, {}
    for c in cands:
        key = (c.get("score", 0), c.get("fonte"))
        seen[key] = seen.get(key, 0) + 1
        pos[id(c)] = seen[key]
    return sorted(cands, key=lambda c: (-c.get("score", 0), pos[id(c)]))


def n_rank(s):
    p = s["profile"]
    bairro = norm(p["bairro"])
    cands = []
    seen_drop = {d["url"] for d in s["dropped"]}
    for c in s["raw"].values():
        if c["url"] in seen_drop:
            continue  # já descartado em rodada anterior (evita o log repetido)
        why = motivo_oculto(s, c["url"], c)
        if why:
            s["dropped"].append({"url": c["url"], "motivo": why})
            continue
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
        if c.get("vagas") is None:
            c["vagas"] = find_vagas(text)
        why = reject_reason(c, p)
        if why:
            s["dropped"].append({"url": c["url"], "motivo": why})
            continue
        c["score"] = (2 * (bairro in norm(text + " " + c["url"])) + 2 * bool(c["preco"]) + 2 * bool(c["area"])
                      + (1 if c["area"] and c["area"] >= p["area_m2"] else 0) + (2 if c.get("tipo_ok") else 0)
                      + (3 if c.get("direto") else 0))
        # estado do imóvel (reforma/idade) + parecença com o carrinho; ver agente/ranking.py para os pesos
        c["score_base"] = c["score"]
        c["score"] += pontos_extras(c, p, s.get("cart"), s.get("user_msg", ""))
        cands.append(c)
    cands = sem_repetidos(s, cands)  # antes do corte em 20, para a cópia não ocupar o lugar de outro imóvel
    proximidade.aplicar(diversify(cands), p, s)  # locais de referência; geocodifica os melhores primeiro
    s["cands"] = diversify(cands)[:20]
    nd = sum(1 for c in s["cands"] if c.get("direto"))
    return f"{len(s['cands'])} candidatos ({nd} diretos dos portais; {len(s['dropped'])} descartados de {len(s['raw'])})"


def n_enrich(s):
    """Abre TODOS os candidatos: confirma que o anúncio está no ar e lê preço/área/cidade/tipo ATUAIS da página."""
    p = s["profile"]
    todo = [c for c in s["cands"] if "meta" not in c and not c.get("direto")]  # diretos já vêm atuais do portal

    def one(c):
        try:
            meta, _ = cached("meta5:" + c["url"], lambda: fetch_meta(c["url"]))
            return c, meta
        except Exception as e:
            return c, {"erro": redigir(e)[:80], "vivo": None}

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
            c["foto"] = c.get("foto") or meta.get("foto") or ""
            c["trecho"] = (c["trecho"] + " " + meta.get("desc", ""))[:500]
            if c.get("vagas") is None:
                c["vagas"] = meta.get("vagas") or find_vagas(c["trecho"])
    keep = []
    for c in s["cands"]:  # reaplica os filtros com os dados novos (área/preço lidos da página)
        why = motivo_oculto(s, c.get("url_final") or c["url"], c) or reject_reason(c, p, final=True)
        if not why and not c.get("verificado") and not s.get("allow_unverified"):
            why = "não confirmado no ar (o site bloqueou a verificação)"
        if why:
            s["dropped"].append({"url": c["url"], "motivo": why})
        else:
            if not c.get("direto"):  # a descrição lida da página pode mudar o estado estimado
                c["score"] = c.get("score_base", 0) + pontos_extras(c, p, s.get("cart"), s.get("user_msg", ""))
                proximidade.aplicar([c], p, s)  # a página pode ter revelado o endereço
            c["score"] = c.get("score", 0) + (3 if c.get("verificado") else 0)  # verificados primeiro
            keep.append(c)
    s["cands"] = keep = diversify(sem_repetidos(s, keep))  # a página pode ter completado os dados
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
    refs = p.get("referencias") or []
    compact = [{"id": i, "fonte": c["fonte"], "titulo": titulo_limpo(c)[:120], "endereco": c.get("endereco") or None,
                "proximidade": [x["texto"] for x in c.get("proximidade") or []], "trecho": c["trecho"][:350],
                "preco_detectado": c.get("preco"), "area_detectada": c.get("area"),
                "tipo_detectado": main_tipo(set(c.get("tipos", []))), "verificado": bool(c.get("verificado")),
                "do_portal": bool(c.get("direto")), "quartos": c.get("quartos"),
                "vagas": c.get("vagas"), "estado_estimado": (c.get("estado") or {}).get("estado") if (c.get("estado") or {}).get("confianca") != "baixa" else None,
                "reforma_estimada": c.get("reforma_estimada"), "parecido_com_carrinho": c.get("similaridade")}
               for i, c in enumerate(pool)]
    crit = {k: v for k, v in p.items() if not k.startswith("_")}
    system = ("Você é um corretor especialista. Escolha até 3 anúncios que melhor atendem aos critérios, SOMENTE entre "
              "os candidatos fornecidos. Nunca invente dados: use null quando não souber. Responda só JSON.")
    regra_refs = (f"O usuário quer ficar perto de: {', '.join(refs)}. Entre opções equivalentes nos demais critérios, "
                  "escolha as mais próximas (campo proximidade, distância em linha reta; ou o endereço) e cite isso no "
                  "motivo. Não invente distâncias. " if refs else "")
    user = (f"Critérios: {json.dumps(crit, ensure_ascii=False)}\n{regra_refs}"
            f"REGRAS: área mínima {min_area} m² (nunca escolha área menor); valor máximo R$ {int(p['valor_max'])}; cidade obrigatória: {p['cidade']}; tipo obrigatório: {p.get('tipo') or 'qualquer'}; "
            "prefira anúncios com verificado=true (confirmados no ar) e com preço e área confirmados; se não aparecerem nos dados, use null. "
            "Os candidatos já vêm ordenados pelo ranking (estado do imóvel e parecença com o carrinho incluídos); "
            "em caso de dúvida, prefira imóveis em melhor estado e com parecido_com_carrinho alto, e cite isso no motivo.\n"
            f"Candidatos: {json.dumps(compact, ensure_ascii=False)}\n\n"
            'Formato: {"opcoes":[{"id":int,"titulo":str,"preco":number|null,"area_m2":number|null,"quartos":number|null,"vagas":number|null,'
            '"aderencia":0-100,"motivo":"1-2 frases","alertas":["divergências com o pedido"]}]} ordenado por aderência.')
    try:
        data = parse_json(llm(s, "select", system, user, max_tokens=4000, as_json=True))
    except Exception as e:  # os candidatos já vêm filtrados e ordenados: melhor mostrá-los que perder a busca
        s["errors"].append(f"[select] fallback ranking ({redigir(e)}){hint(e)}")
        s["ia_erro"] = falha_ia(e, s["provider"])
        data = {"opcoes": [{"id": i} for i in range(min(3, len(pool)))]}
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
        quartos = c.get("quartos") if c.get("quartos") is not None else num(o.get("quartos"))
        vagas = c.get("vagas") if c.get("vagas") is not None else num(o.get("vagas"))
        titulo = titulo_limpo({**c, "area": area, "bairro": c.get("bairro_item") or p.get("bairro")})
        out.append({**o, "titulo": titulo, "foto": c.get("foto") or "", "endereco": c.get("endereco", ""), "proximidade": c.get("proximidade") or [],
                    "preco": preco, "area_m2": area, "quartos": quartos, "vagas": vagas, "url": c.get("url_final") or c["url"], "fonte": c["fonte"],
                    "trecho": c.get("trecho", "")[:500], "verificado": bool(c.get("verificado")),
                    "preco_origem": c.get("preco_origem", ""), "preco_busca": c.get("preco_busca"),
                    "tipo_detectado": main_tipo(set(c.get("tipos", []))), "tipo_flag": c.get("tipo_flag", ""),
                    "bairro": c.get("bairro_item") or p.get("bairro"), "estado": c.get("estado"),
                    "reforma_estimada": c.get("reforma_estimada"), "similaridade": c.get("similaridade"),
                    "parecido_com": c.get("parecido_com"), "tambem_em": c.get("tambem_em") or [], "score_motivo": c.get("score_motivo", "")})
    s["top3"] = out
    return f"{len(out)} opções escolhidas"


def r_after_select(s):
    if len(s["top3"]) >= 3:
        return "compose"
    if s["attempt"] < 2 and not s.get("ddg_down"):
        return "queries"  # 1ª tentativa insuficiente -> busca relaxada (se o DuckDuckGo estiver respondendo)
    if s["native_fb"] and not s["native_used"] and not s.get("ia_erro"):
        return "native"  # ainda faltam opções -> busca nativa da IA (1x)
    return "compose"


def unverified_note(s):
    nv = sum(1 for d in s["dropped"] if d["motivo"].startswith("não confirmado no ar"))
    if not nv:
        return ""
    return (f"\n\n{nv} anúncio(s) foram omitidos porque não consegui confirmar que ainda estão no ar (o site bloqueou a "
            "verificação). Ative **Mostrar anúncios não verificados** em **Ajustes** para vê-los.")


def ocultos_note(s):
    vistos = {chave_anuncio(d["url"]): d["motivo"] for d in s["dropped"] if d["motivo"] in (JA_NO_CARRINHO, JA_DESCARTADO)}
    nc = sum(1 for m in vistos.values() if m == JA_NO_CARRINHO)
    nd = len(vistos) - nc
    partes = ([f"{nc} que já {'está' if nc == 1 else 'estão'} nos seus salvos"] if nc else []) + \
             ([f"{nd} que você descartou"] if nd else [])
    return f"\n\nNão repeti {' e '.join(partes)}." if partes else ""


def referencias_note(s):
    refs = s["profile"].get("referencias")
    if not refs:
        return ""
    if any(x.get("km") is not None for o in s["top3"] for x in o.get("proximidade") or []):
        nota = (f"\n\nConsiderei a proximidade de {', '.join(refs)} (distâncias em linha reta, aproximadas; "
                "mapa © OpenStreetMap).")
        faltou = s.get("refs_nao_localizadas")
        return nota + (f" Não localizei no mapa: {', '.join(faltou)}." if faltou else "")
    return (f"\n\nNão consegui calcular distâncias até {', '.join(refs)} (lugar ou endereço não localizado no mapa); "
            "só considerei o que os anúncios citam no texto.")


def n_compose(s):
    p, n = s["profile"], len(s["top3"])
    min_area = int(p["area_m2"]) - AREA_TOL_DOWN
    if n == 0:
        s["reply"] = (f"Não encontrei anúncios específicos com **mínimo de {min_area} m²** e valor até "
                      f"{brl(p['valor_max'])}. Tente ampliar o valor ou o bairro "
                      "(**Ajustes > Diagnóstico** mostra o que foi descartado e por quê).")
        if s.get("search_errors"):
            s["reply"] += ("\n\nAs buscas falharam por timeout/bloqueio do DuckDuckGo (comum em servidores de nuvem). "
                           "Ligue o **fallback de busca nativa da IA**, ou configure `SERPER_API_KEY` ou `BRAVE_API_KEY` nos "
                           "secrets e escolha esse motor em **Ajustes**. Use **Ajustes > Diagnóstico** para ver o que funciona.")
        s["reply"] += ocultos_note(s) + unverified_note(s)
        return "nenhuma opção"
    s["reply"] = (f"Encontrei **{n} opç{'ão' if n == 1 else 'ões'}**{(' de **' + p['tipo'] + '**') if p.get('tipo') else ''} em **{p['bairro']}/{p['cidade']}** para "
                  f"**{p['finalidade']}**, até {brl(p['valor_max'])} e **no mínimo {min_area} m²** "
                  f"(pedido: {int(p['area_m2'])} m², tolerância de {AREA_TOL_DOWN} m² abaixo).")
    sem_preco = sum(1 for o in s["top3"] if not o.get("preco"))
    if sem_preco:
        s["reply"] += (f"\n\n**{sem_preco} de {n} sem valor identificado** — muitos portais carregam o preço via "
                       "JavaScript e não consegui lê-lo. Confirme no link do anúncio.")
    if p.get("_finalidade_inferida"):
        s["reply"] += f"\n\n_Assumi **{p['finalidade']}** pelo valor informado; me diga se for o contrário._"
    if n < 3:
        s["reply"] += "\n\n_Só achei menos de 3 opções confiáveis, mesmo ampliando a busca._"
    s["reply"] += ocultos_note(s) + unverified_note(s)
    s["reply"] += referencias_note(s)
    if s.get("ia_erro"):
        s["reply"] += f"\n\n{s['ia_erro']} Escolhi as opções pela ordem do ranking, sem a análise da IA."
    s["reply"] += "\n\nDados vêm de busca pública: confirme preço e disponibilidade no anúncio."
    return f"{n} opções, {sem_preco} sem preço"


def n_fail(s):
    s["reply"] = (s["ia_erro"] + " " if s.get("ia_erro") else "") + "Tive um problema ao processar seu pedido. Abra **Ajustes > Diagnóstico** para ver o erro."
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
