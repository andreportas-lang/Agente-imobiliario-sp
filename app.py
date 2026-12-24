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
import sys
import threading
import time

st.set_page_config(page_title="Agente Imobiliário", page_icon="🏠", layout="wide")


@st.cache_resource
def _trava_modulos():
    return threading.Lock()


def recarregar_modulos_antigos():
    """Descarta da memória os módulos agente.* de antes do último deploy.

    O Streamlit só vigia os arquivos enquanto há uma aba aberta. Se o deploy chega com o app fechado, o processo
    roda o app.py novo com os módulos antigos e quebra com ImportError até alguém reiniciar o app.
    """
    with _trava_modulos():
        pacote = sys.modules.get("agente")
        if pacote is None or (hasattr(pacote, "VERSAO") and pacote.VERSAO == pacote.versao()):
            return
        for nome in [n for n in sys.modules if n == "agente" or n.startswith("agente.")]:
            sys.modules.pop(nome, None)
        import agente  # noqa: F401  (grava a VERSAO nova antes de soltar a trava)


recarregar_modulos_antigos()

from agente.ui.acesso import exigir_senha

COM_SENHA = exigir_senha()  # antes de tudo: sem a senha, nada é lido do banco nem exibido

from agente import reforma as rf
from agente.busca.coleta import run_collectors
from agente.busca.filtros import brl, chave_anuncio
from agente.busca.grafo import LABELS, build_graph
from agente.busca.web import DDG_CFG, ENGINE_KEYS, http_get, test_engines
from agente.config import APIFY_DEFAULT_INPUT, DEFAULT_MODELS, MODEL_OPTIONS, OTHER, PAGE_COLLECTORS_DEFAULT, PRICES, SITES
from agente.eficiencia import compute_eff
from agente.infra import CACHE, cached, hint, secret, secret_info
from agente.llm import llm, llm_web, parse_json
from agente.pagamento import BANKS_DEFAULT, CONS_DEFAULT, RATES_DATE_DEFAULT, pay_scenarios
from agente.persistencia import (backend, cart_key, cart_load, cart_save, discard_add, discard_load,
                                 discard_remove, messages_add, messages_clear,
                                 messages_load, search_add, search_list, usage_add_run, usage_load, usage_save)
from agente.ui.cards import card_html, money_html
from agente.ui.estilo import CSS
from agente.ui.formatacao import brl2, secs, tiles, usd
from agente.seguranca import csv_seguro, md, redigir, sem_imagens, url_segura
from agente.sugestoes import sugestoes
from agente.titulos import titulo_limpo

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
ss.setdefault("discarded", discard_load())


def nomes_limpos(itens):
    """Corrige nomes gravados antes (carrinho e histórico) com texto interno da página ou códigos."""
    return [{**o, "titulo": titulo_limpo(o)} for o in itens]


ss.cart, ss.top3 = nomes_limpos(ss.cart), nomes_limpos(ss.top3)


def responder(mensagem, perfil):
    """Botão de pergunta sugerida: envia a resposta como mensagem na próxima execução."""
    ss.pendente = (mensagem, perfil)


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
        return f"❌ {type(e).__name__}: {redigir(e)[:200]}{hint(e)}"


with st.sidebar:
    st.header("⚙️ Configurações")
    if not COM_SENHA:
        st.warning("🔓 App sem senha: quem tiver o link usa suas chaves de IA e vê seus dados. "
                   "Defina `APP_PASSWORD` nos secrets.")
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
                 help="Apaga a conversa gravada. O carrinho, os descartados e o histórico de buscas continuam."):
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
            st.write(f"**{label}:** " + (f"final `{v[-4:]}` · {len(v)} caracteres · fonte: {src}" if v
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
            item = {f: o.get(f) for f in ("titulo", "endereco", "proximidade", "fonte", "preco", "area_m2", "quartos", "vagas", "aderencia", "motivo", "url",
                                          "tipo_detectado", "tipo_flag", "verificado", "preco_origem", "preco_busca", "trecho",
                                          "bairro", "reforma_estimada", "estado")}
            item["bairro"] = item["bairro"] or pf.get("bairro")
            item.update({"finalidade": pf.get("finalidade"), "salvo_em": time.strftime("%d/%m %H:%M"),
                         "busca": f"{pf.get('bairro', '')}/{pf.get('cidade', '')} · {pf.get('finalidade', '')}"})
            ss.cart.append(item)
    else:
        ss.cart = [c for c in ss.cart if c["url"] != o["url"]]
    cart_save(ss.cart)


def discard(o):
    """Callback do botão Descartar: tira do resultado e do carrinho; as próximas buscas não trazem mais o anúncio."""
    k = chave_anuncio(o["url"])
    item = {**{f: o.get(f) for f in ("titulo", "url", "fonte", "preco", "area_m2")}, "titulo": titulo_limpo(o)}
    ss.discarded = [item] + [d for d in ss.discarded if d["url"] != o["url"]]
    discard_add(item)
    if any(chave_anuncio(c["url"]) == k for c in ss.cart):
        ss.cart = [c for c in ss.cart if chave_anuncio(c["url"]) != k]
        cart_save(ss.cart)


def restore(o):
    """Desfaz o descarte: o anúncio pode voltar a aparecer."""
    k = chave_anuncio(o["url"])
    for d in [d for d in ss.discarded if chave_anuncio(d["url"]) == k]:
        discard_remove(d["url"])
    ss.discarded = [d for d in ss.discarded if chave_anuncio(d["url"]) != k]


def nao_descartados(itens):
    fora = {chave_anuncio(d["url"]) for d in ss.discarded}
    return [o for o in itens if chave_anuncio(o["url"]) not in fora]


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
    usage_add_run(eff)
    res["custo_usd"] = eff["cost_usd"]
    return res


def reforma_ui(item, kx):
    """Seção de reforma do diálogo de pagamento. Devolve (custo escolhido em R$, prazo em semanas, somar à carta do consórcio, parâmetros do financiamento da obra)."""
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
                st.warning(f"Não consegui abrir o anúncio ({type(ex).__name__}: {redigir(ex)[:120]}). Sigo com o texto da busca.")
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
                st.error(f"A IA não classificou: {type(ex).__name__}: {redigir(ex)[:200]}{hint(ex)}")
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
            return 0.0, 0, False, {"on": False}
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
                   "faixa real varia muito. Por padrão a reforma é paga à vista, com recursos próprios, logo após a compra.")
        if esc == "Nenhuma":
            return 0.0, 0, False, {"on": False}
        p = next(p for p in pk if p["pacote"] == esc)
        no_cons = st.checkbox("Somar a reforma à carta do consórcio", value=False, key=f"{kx}_ref_cons",
                              help="O consórcio passa a financiar a obra: a carta sobe, e a reforma paga taxa de administração, "
                                   "fundo de reserva e seguro. A obra só começa depois da contemplação (não garantida). "
                                   "À vista e financiamento continuam pagando a reforma com dinheiro próprio.")
        fin = st.checkbox("Financiar a reforma nas opções de financiamento", value=False, key=f"{kx}_ref_fin",
                          help="O financiamento do imóvel só cobre a compra. Aqui a obra vira um empréstimo à parte "
                               "(linha de reforma ou crédito com garantia do imóvel), em parcelas Price somadas à 1ª parcela.")
        fp = {"on": False}
        if fin:
            f1, f2, f3 = st.columns(3)
            fp = {"on": True,
                  "taxa": f1.number_input("Taxa da reforma (% a.a.)", 1.0, 60.0, 18.0, 0.5, key=f"{kx}_ref_taxa",
                                          help="Suposição: crédito com garantia de imóvel/linha de reforma costuma ficar entre 12% e 24% a.a. Confirme com o banco."),
                  "anos": f2.number_input("Prazo (anos)", 1, 35, 10, 1, key=f"{kx}_ref_anos"),
                  "cota": f3.number_input("Financia até (% da obra)", 10.0, 100.0, 80.0, 5.0, key=f"{kx}_ref_cota")}
        return p["total"], p["semanas"], no_cons, fp


@st.dialog("💳 Avaliação de pagamento", width="large")
def pay_dialog(item):
    import pandas as pd

    e = htmllib.escape
    kx = cart_key(item["url"])
    st.markdown(f"**{md(item['titulo'])}**  \n{md(item['fonte'])} · {md(item.get('busca', ''))}")
    if url_segura(item["url"]):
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
                st.error(f"Não consegui atualizar: {type(ex).__name__}: {redigir(ex)[:200]}{hint(ex)}")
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

    ref_custo, ref_sem, ref_cons, ref_fin = reforma_ui(item, kx)
    rows = pay_scenarios(preco, entrada, banks, cons, anos, n_cons, mes_cont, cota, itbi, desc, seg_f, tarifa, adm_m, tr,
                         seg_c, incluir, inc_cons, extra_aa, "prazo" if modo_am == "Reduzir prazo" else "parcela",
                         ref_custo, ref_sem, ref_cons, ref_fin["on"],
                         ref_fin.get("taxa", 18.0), ref_fin.get("anos", 10), ref_fin.get("cota", 80.0))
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
    ss.profile, ss.top3 = dict(b["perfil"]), nomes_limpos(b["top3"])


st.markdown(CSS, unsafe_allow_html=True)
st.markdown('<div class="hero"><div class="logo">🏠</div><div><h1>Agente Imobiliário</h1>'
            '<p>Informe bairro, valor e tamanho — busco as 3 melhores opções nos principais portais.</p></div></div>',
            unsafe_allow_html=True)
left, right = st.columns(2, gap="large")

with left:
    with st.tabs(["💬 Conversa"])[0]:
        box = st.container(height=H)
    prompt = st.chat_input("Ex.: apartamento em Pinheiros, até R$ 4.500, 60 m², perto do metrô Faria Lima")
perfil_botao = {}
if ss.get("pendente"):
    _msg, _perfil = ss.pop("pendente")
    if not prompt:
        prompt, perfil_botao = _msg, _perfil

with box:
    if not ss.messages:
        st.info("Informe **bairro**, **valor** e **tamanho** do imóvel. Quanto mais detalhes, melhor a busca.")
    for m in ss.messages:
        with st.chat_message(m["role"]):
            st.markdown(sem_imagens(m["content"]))

    if prompt:
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            state = {
                "user_msg": prompt, "history": list(ss.messages), "profile": dict(ss.profile), "top3": nao_descartados(ss.top3),
                "cart": list(ss.cart), "descartados": list(ss.discarded),
                "provider": provider, "model": model.strip() or DEFAULT_MODELS[provider],
                "cidade_default": cidade, "sites": sites or list(SITES)[:3], "attempt": 0,
                "native_fb": native_fb or motor == "IA (busca nativa)", "native_used": False, "engines": engines,
                "allow_unverified": mostrar_nv, "coll_cfg": coll_cfg, "collect_log": [], "apify_items": 0,
                "perfil_botao": perfil_botao, "ratelimit": {}, "raw": {}, "dropped": [], "cands": [], "queries": [], "search_log": [], "llm_log": [],
                "trace": [], "errors": [], "reply": "", "intent": "", "missing": [],
            }
            with st.status("Trabalhando...", expanded=False) as status:
                _t0 = time.perf_counter()
                build_graph().run(state, on_step=lambda n: status.update(label=LABELS.get(n, n) + "..."))
                state["wall_ms"] = round((time.perf_counter() - _t0) * 1000)
                status.update(label="Pronto", state="error" if state["errors"] else "complete", expanded=False)
            st.markdown(sem_imagens(state["reply"]))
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

with left:  # depois do processamento, para usar o perfil e as opções já atualizados
    _perguntas = sugestoes(ss.profile, ss.cart, ss.top3)
    if _perguntas:
        st.markdown("**Para refinar a próxima busca**")
    for _i, _q in enumerate(_perguntas):
        st.caption(_q["pergunta"])
        if _q["opcoes"]:
            for _col, _op in zip(st.columns(len(_q["opcoes"])), _q["opcoes"]):
                _col.button(_op["rotulo"], key=f"sug_{_i}_{_op['rotulo']}", on_click=responder,
                            args=(_op["mensagem"], _op["perfil"]), use_container_width=True)

with right:
    tab_res, tab_cart, tab_hist, tab_dbg, tab_eff = st.tabs(["🏘️ Resultado", "🛒 Carrinho", "🕘 Histórico", "🐞 Debug",
                                                             "⚡ Eficiência"])

    with tab_res:
        with st.container(height=H):
            visiveis = nao_descartados(ss.top3)
            if not visiveis:
                _vazio = ("Você descartou todas as opções desta busca. Faça uma nova busca para ver outras." if ss.top3
                          else "As 3 melhores opções aparecerão aqui.")
                st.markdown(f'<div class="empty">{_vazio}</div>', unsafe_allow_html=True)
            fin = ss.profile.get("finalidade")
            in_cart = {c["url"] for c in ss.cart}
            for i, o in enumerate(visiveis, 1):
                st.markdown(card_html(i, o, fin), unsafe_allow_html=True)
                _k = cart_key(o["url"])
                ss[_k] = o["url"] in in_cart  # mantém o checkbox sincronizado com o carrinho
                st.checkbox("🛒 Guardar no carrinho", key=_k, on_change=toggle_cart, args=(_k, o))
                st.button("🚫 Descartar", key=f"desc_{_k}", on_click=discard, args=(o,), use_container_width=True,
                          help="Tira este imóvel do resultado. Ele não volta nas próximas buscas.")
                st.write("")
            if ss.discarded:
                with st.expander(f"🚫 Descartados ({len(ss.discarded)})"):
                    st.caption("Não aparecem em novas buscas, assim como os imóveis do carrinho. Restaure para que possam voltar.")
                    for d in ss.discarded:
                        st.markdown(f"[{md(titulo_limpo(d))}](<{url_segura(d['url'])}>) · {d.get('fonte') or ''} · "
                                    f"{brl(d['preco']) if d.get('preco') else 'preço não informado'}")
                        st.button("Restaurar", key=f"rest_{cart_key(d['url'])}", on_click=restore, args=(d,),
                                  use_container_width=True)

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
                                 "Quartos": c.get("quartos"), "Vagas": c.get("vagas"), "Aderência": c.get("aderencia"), "Busca": c.get("busca"),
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
                st.download_button("⬇️ Baixar comparação (CSV)", df.map(csv_seguro).to_csv(index=False).encode("utf-8-sig"),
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
                        st.markdown(f"- [{md(titulo_limpo(o))}](<{url_segura(o['url'])}>) · "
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
                    st.caption("Links descartados e o motivo (listagem, área abaixo do mínimo, preço, fora do ar, já no carrinho ou descartado por você).")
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
