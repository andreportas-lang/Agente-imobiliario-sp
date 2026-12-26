"""
Agente Imobiliário — Streamlit + grafo de execução (Claude ou OpenAI)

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
        if pacote is None:  # importa com a trava: outra sessão não pode ver o pacote pela metade e descartá-lo
            import agente  # noqa: F401
            return
        if hasattr(pacote, "VERSAO") and pacote.VERSAO == pacote.versao():
            return
        for nome in [n for n in sys.modules if n == "agente" or n.startswith("agente.")]:
            sys.modules.pop(nome, None)
        import agente  # noqa: F401  (grava a VERSAO nova antes de soltar a trava)


recarregar_modulos_antigos()

from agente.ui.acesso import exigir_senha, liberado
from agente.ui.estilo import CSS
from agente.ui.marca import ICONE, ICONE_ABA, MARCA, logo_html, titulo_aba

st.markdown(CSS, unsafe_allow_html=True)
st.logo(MARCA, size="large")
# As páginas são funções definidas mais abaixo (por isso o lambda). A navegação vem antes da senha para que um link
# direto, como /salvos, caia na tela de acesso.
PG_BUSCAR = st.Page(lambda: pagina_buscar(), title="Buscar", url_path="buscar", default=True)
PG_SALVOS = st.Page(lambda: pagina_salvos(), title="Salvos", url_path="salvos")
PG_HISTORICO = st.Page(lambda: pagina_historico(), title="Histórico", url_path="historico")
PG_AJUSTES = st.Page(lambda: pagina_ajustes(), title="Ajustes", url_path="ajustes")
pagina = st.navigation([PG_BUSCAR, PG_SALVOS, PG_HISTORICO, PG_AJUSTES], position="top" if liberado() else "hidden")
st.set_page_config(page_title=titulo_aba(pagina.title if liberado() else "Entrar"), page_icon=ICONE_ABA, layout="wide")

COM_SENHA = exigir_senha()  # antes de tudo: sem a senha, nada é lido do banco nem exibido

from agente import reforma as rf
from agente.busca.coleta import run_collectors
from agente.busca.filtros import brl, chave_anuncio
from agente.busca.grafo import LABELS, build_graph
from agente.busca.web import DDG_CFG, ENGINE_KEYS, http_get, test_engines
from agente.config import APIFY_DEFAULT_INPUT, DEFAULT_MODELS, MODEL_OPTIONS, OTHER, PAGE_COLLECTORS_DEFAULT, PRICES, SITES, SITES_PADRAO
from agente.eficiencia import compute_eff
from agente.infra import CACHE, cached, hint, secret, secret_info
from agente.llm import llm, llm_web, parse_json
from agente.pagamento import BANKS_DEFAULT, CONS_DEFAULT, RATES_DATE_DEFAULT, pay_scenarios
from agente.persistencia import (backend, cart_key, cart_load, cart_save, discard_add, discard_load,
                                 discard_remove, messages_add, messages_clear,
                                 messages_load, search_add, search_list, usage_add_run, usage_load, usage_save)
from agente.ui.cards import card_html, m2_de, melhores, money_html, salvo_html, selos
from agente.ui.formatacao import brl2, secs, tiles, usd
from agente.seguranca import csv_seguro, md, redigir, sem_imagens, url_segura
from agente.sugestoes import sugestoes
from agente.titulos import titulo_limpo

# ----------------------------------------------------------------------------
# Estado da sessão
# ----------------------------------------------------------------------------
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
    """Corrige nomes gravados antes (salvos e histórico) com texto interno da página ou códigos."""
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
        return "chave válida"
    except Exception as e:
        return f"{type(e).__name__}: {redigir(e)[:200]}{hint(e)}"


# ----------------------------------------------------------------------------
# Ajustes: valem em todas as páginas
# ----------------------------------------------------------------------------
# O Streamlit apaga o valor de um campo quando a página dele sai da tela. Regravar a chave a cada execução o mantém.
# Só campos simples podem usar o prefixo aj_ (botões e tabelas editáveis não aceitam valor gravado).
for _k in [k for k in ss if str(k).startswith("aj_")]:
    ss[_k] = ss[_k]
CHAVES_IA = {"Claude": "ANTHROPIC_API_KEY", "OpenAI": "OPENAI_API_KEY"}  # a primeira é o provedor padrão
PADRAO_IA = "claude"  # muda quando o padrão muda: escolhas gravadas sob o padrão anterior deixam de valer


def ia_inicial():
    """Provedor e modelo no início da sessão: a última escolha gravada; sem chave dela, o Claude (Haiku) ou, se só
    houver chave da OpenAI, a OpenAI."""
    escolha = usage_load().get("ia") or {}
    if escolha.get("padrao") != PADRAO_IA:
        escolha = {}
    for p, opcoes in MODEL_OPTIONS.items():
        if escolha.get(f"aj_modelo_{p}") in opcoes + [OTHER]:
            ss.setdefault(f"aj_modelo_{p}", escolha[f"aj_modelo_{p}"])
            ss.setdefault(f"aj_modelo_id_{p}", str(escolha.get(f"aj_modelo_id_{p}") or ""))
    com_chave = [p for p, k in CHAVES_IA.items() if secret(k)]
    p = escolha.get("aj_provider")
    return p if p in com_chave else (com_chave or list(CHAVES_IA))[0]


def gravar_ia():
    """Ao mudar provedor ou modelo em Ajustes: vale também nas próximas visitas."""
    u = usage_load()
    u["ia"] = {k: ss[k] for k in ss if k == "aj_provider" or str(k).startswith("aj_modelo_")} | {"padrao": PADRAO_IA}
    usage_save(u)


if "aj_provider" not in ss:
    ss.aj_provider = ia_inicial()
DOMINIOS_EDITAVEIS = ("Tamaras", "Pilar Homes", "Thura")
for _k, _v in {"aj_cidade": "São Paulo", "aj_sites": list(SITES_PADRAO), "aj_motor": "Automático",
               "aj_nv": False, "aj_fb": True, "aj_coll_on": True, "aj_uf": "SP", "aj_glue": True, "aj_ddg": "auto",
               "aj_fx": 5.50, **{f"aj_dom_{n}": SITES[n] for n in DOMINIOS_EDITAVEIS}}.items():
    ss.setdefault(_k, _v)

provider = ss.aj_provider
ss.setdefault(f"aj_modelo_{provider}", MODEL_OPTIONS[provider][0])
model = ss[f"aj_modelo_{provider}"]
if model == OTHER:
    model = ss.setdefault(f"aj_modelo_id_{provider}", "")
MODELO = model.strip() or DEFAULT_MODELS[provider]
for _k, _v in zip(("pin", "pout"), PRICES.get(MODELO, (0.0, 0.0))):
    ss.setdefault(f"aj_{_k}_{provider}_{MODELO}", float(_v))
pin, pout = ss[f"aj_pin_{provider}_{MODELO}"], ss[f"aj_pout_{provider}_{MODELO}"]
fx = ss.aj_fx
MOTORES_COM_CHAVE = [n for n, k in ENGINE_KEYS.items() if secret(k)]
motor = ss.aj_motor
if motor == "Automático":
    engines = MOTORES_COM_CHAVE + ["DuckDuckGo"]
else:
    engines = [] if motor == "IA (busca nativa)" else [motor]
for _n in DOMINIOS_EDITAVEIS:
    SITES[_n] = re.sub(r"/.*$", "", re.sub(r"^(https?://)?(www\.)?", "", ss[f"aj_dom_{_n}"].strip().lower())) or SITES[_n]
DDG_CFG["backend"], DDG_CFG["proxy"] = ss.aj_ddg, secret("DDG_PROXY")


def tabelas_coletores():
    """Tabelas de modelos de URL e de atores Apify, com as últimas edições feitas em Ajustes."""
    import pandas as pd

    if "tab_urls" not in ss:
        ss.tab_urls = pd.DataFrame([{"Site": k, "Modelo de URL de busca": v} for k, v in PAGE_COLLECTORS_DEFAULT.items()])
        ss.tab_apify = pd.DataFrame([{"Site": k, "Ator": "", "Input (JSON)": APIFY_DEFAULT_INPUT}
                                     for k in ("ZAP Imóveis", "Viva Real", "QuintoAndar")])
    return ss.tab_urls, ss.tab_apify


def coletores_cfg():
    urls, apify = tabelas_coletores()
    return {"on": ss.aj_coll_on, "uf": (ss.aj_uf or "sp").lower(), "glue_on": ss.aj_glue,
            "pages": {str(r["Site"]): str(r["Modelo de URL de busca"]).strip()
                      for _, r in urls.fillna("").iterrows() if str(r["Modelo de URL de busca"]).strip()},
            "apify": {r["Site"]: {"actor": str(r["Ator"]).strip(), "input": str(r["Input (JSON)"]).strip()}
                      for _, r in apify.fillna("").iterrows() if str(r["Ator"]).strip()},
            "apify_on": bool(secret("APIFY_TOKEN"))}


def item_para_salvar(o):
    """O anúncio do resultado com o contexto da busca, no formato gravado nos salvos e lido pela simulação."""
    pf = ss.profile
    item = {f: o.get(f) for f in ("titulo", "endereco", "proximidade", "fonte", "preco", "area_m2", "quartos", "vagas",
                                  "aderencia", "motivo", "url", "foto", "tipo_detectado", "tipo_flag", "verificado",
                                  "preco_origem", "preco_busca", "trecho", "bairro", "reforma_estimada", "estado", "tambem_em")}
    item["bairro"] = item["bairro"] or pf.get("bairro")
    return {**item, "finalidade": pf.get("finalidade"), "salvo_em": time.strftime("%d/%m %H:%M"),
            "busca": f"{pf.get('bairro', '')}/{pf.get('cidade', '')} · {pf.get('finalidade', '')}"}


def alternar_salvo(o):
    """Botão Salvar/Salvo de cada cartão: grava ou tira dos salvos."""
    if any(c["url"] == o["url"] for c in ss.cart):
        remover_salvo(o["url"])
    else:
        ss.cart.append(item_para_salvar(o))
        cart_save(ss.cart)


def remover_salvo(url):
    ss.cart = [c for c in ss.cart if c["url"] != url]
    cart_save(ss.cart)


def discard(o):
    """Callback do botão Descartar: tira do resultado e dos salvos; as próximas buscas não trazem mais o anúncio."""
    k = chave_anuncio(o["url"])
    campos = ("titulo", "url", "fonte", "preco", "area_m2", "endereco", "quartos", "vagas", "tipo_detectado")
    item = {**{f: o.get(f) for f in campos}, "titulo": titulo_limpo(o), "finalidade": ss.profile.get("finalidade")}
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
    mini = {"provider": provider, "model": MODELO, "llm_log": [], "ratelimit": {},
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
    with st.expander("Reforma: estado do imóvel e custo", expanded=True):
        det = ss.get(f"{kx}_ref_det") or {}
        b1, b2 = st.columns(2)
        if b1.button("Ler descrição e fotos do anúncio", key=f"{kx}_ref_ler", width="stretch"):
            try:
                with st.spinner("Abrindo o anúncio..."):
                    det, _ = cached("reforma:" + item["url"], lambda: reforma_details(item["url"]))
                ss[f"{kx}_ref_det"] = det
            except Exception as ex:
                st.warning(f"Não consegui abrir o anúncio ({type(ex).__name__}: {redigir(ex)[:120]}). Sigo com o texto da busca.")
        if b2.button("Classificar com IA (texto + fotos)", key=f"{kx}_ref_ia", width="stretch",
                     help="Usa o provedor escolhido em Ajustes. Fotos exigem modelo com visão e custam mais tokens."):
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
            "Pacote": p["pacote"] + (" (sugerido)" if p["recomendado"] else ""), "R$/m²": brl(p["m2"]),
            "Faixa R$/m²": f"{brl(p['m2_min'])} a {brl(p['m2_max'])}", "Total estimado": brl(p["total"]),
            "Faixa total": f"{brl(p['total_min'])} a {brl(p['total_max'])}", "Prazo": f"~{p['semanas']} semanas",
            "O que inclui": p["escopo"]} for p in pk]), hide_index=True, width="stretch")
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


@st.dialog("Avaliação de pagamento", width="large")
def pay_dialog(item):
    import pandas as pd

    e = htmllib.escape
    kx = cart_key(item["url"])
    st.markdown(f"**{md(item['titulo'])}**  \n{md(item['fonte'])} · {md(item.get('busca', ''))}")
    if url_segura(item["url"]):
        st.link_button("Ver anúncio", item["url"])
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

    with st.expander("Premissas (editáveis)"):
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
    with st.expander(f"Taxas de referência ({ss.rates_date})"):
        if st.button("Atualizar taxas via web (IA)", help="Usa a busca nativa do provedor: ~US$ 0,01 por busca + tokens."):
            try:
                with st.spinner("Pesquisando taxas atuais..."):
                    eff = refresh_rates(provider, MODELO)
                st.success(f"Taxas atualizadas. Custo da atualização: ~{usd(eff['cost_usd'])} ({brl2(eff['cost_usd'] * fx)}).".replace("&nbsp;", " "))
            except Exception as ex:
                st.error(f"Não consegui atualizar: {type(ex).__name__}: {redigir(ex)[:200]}{hint(ex)}")
        banks = st.data_editor(ss.rates_banks, num_rows="dynamic", hide_index=True, width="stretch", key="ed_banks",
                               column_config={"Taxa a.a. (%)": st.column_config.NumberColumn(min_value=0.0, max_value=40.0,
                                                                                            step=0.01, format="%.2f")})
        cons = st.data_editor(ss.rates_cons, num_rows="dynamic", hide_index=True, width="stretch", key="ed_cons",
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
    st.dataframe(show, hide_index=True, width="stretch")
    st.bar_chart(pd.DataFrame({"Total pago (R$)": [r["Total"] for r in sorted(rows, key=lambda r: r["Total"])]},
                              index=[r["Opção"] for r in sorted(rows, key=lambda r: r["Total"])]), horizontal=True)
    st.caption("Total pago = entrada + parcelas + amortizações extras + tarifas + ITBI/escritura (se marcado) + reforma (se escolhida), em valores de hoje, sem reajustes "
               "futuros. Custo extra = total pago − valor do imóvel. CET aproximado (o do consórcio inclui o reajuste anual informado; o do financiamento usa a TR estimada). Consórcio não tem juros, mas tem taxa de "
               "administração, fundo de reserva e seguro, e a contemplação (lance ou sorteio) não é garantida. "
               "Simulação com taxas de referência: não substitui a proposta oficial nem aconselhamento financeiro. "
               "Confirme as condições com bancos e administradoras.")


def reopen_search(b):
    ss.profile, ss.top3 = dict(b["perfil"]), nomes_limpos(b["top3"])


def limpar_salvos():
    ss.cart = []
    cart_save([])


def nova_conversa():
    messages_clear()
    ss.messages, ss.profile, ss.top3, ss.last_state = [], {}, [], None


def vazio(titulo, texto):
    st.markdown(f'<div class="vazio"><strong>{titulo}</strong>{texto}</div>', unsafe_allow_html=True)


# ----------------------------------------------------------------------------
# Página Buscar
# ----------------------------------------------------------------------------
EXEMPLOS = ["Apartamento para comprar em Pinheiros, até R$ 1,2 milhão, 70 m²",
            "Apartamento para alugar na Vila Mariana, até R$ 4.500, 60 m², perto do metrô",
            "Casa para comprar no Butantã, até R$ 1,5 milhão, 120 m², com 2 vagas"]
TIPOS = ["apartamento", "casa", "casa de vila", "sobrado", "casa de condomínio", "cobertura", "studio/kitnet", "terreno"]


@st.dialog("Editar busca")
def editar_busca():
    pf = ss.profile
    with st.form("form_busca", border=False):
        fin = st.radio("Finalidade", ["comprar", "alugar"], index=int(pf.get("finalidade") == "alugar"), horizontal=True,
                       format_func=str.capitalize)
        a, b = st.columns(2)
        bairro = a.text_input("Bairro", pf.get("bairro") or "")
        cidade = b.text_input("Cidade", pf.get("cidade") or ss.aj_cidade)
        valor = a.number_input("Valor máximo (R$)", min_value=0, value=int(pf.get("valor_max") or 0), step=1000)
        area = b.number_input("Área mínima (m²)", min_value=0, value=int(pf.get("area_m2") or 0), step=5)
        quartos = a.number_input("Quartos (0 = tanto faz)", 0, 10, min(int(pf.get("quartos") or 0), 10))
        vagas = b.number_input("Vagas (0 = tanto faz)", 0, 10, min(int(pf.get("vagas") or 0), 10))
        tipo = st.selectbox("Tipo", TIPOS, index=TIPOS.index(pf["tipo"]) if pf.get("tipo") in TIPOS else None,
                            placeholder="Qualquer tipo")
        if st.form_submit_button("Buscar de novo", type="primary", width="stretch"):
            if not (bairro.strip() and cidade.strip() and valor and area):
                st.error("Preencha bairro, cidade, valor e área.")
                return
            msg = (f"{(tipo or 'imóvel').capitalize()} para {fin} em {bairro.strip()}, {cidade.strip()}, até {brl(valor)}, "
                   f"{area} m²" + (f", {quartos} quarto(s)" if quartos else "") + (f", {vagas} vaga(s)" if vagas else ""))
            responder(msg, {"finalidade": fin, "bairro": bairro.strip(), "cidade": cidade.strip(), "valor_max": valor,
                            "area_m2": area, "quartos": quartos or None, "vagas": vagas or None, "tipo": tipo,
                            "_finalidade_inferida": False})
            st.rerun()


def processar(prompt, perfil_botao):
    """Roda o agente para uma mensagem, dentro da caixa da conversa, e grava o resultado."""
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        state = {
            "user_msg": prompt, "history": list(ss.messages), "profile": dict(ss.profile), "top3": nao_descartados(ss.top3),
            "cart": list(ss.cart), "descartados": list(ss.discarded),
            "provider": provider, "model": MODELO,
            "cidade_default": ss.aj_cidade, "sites": ss.aj_sites or SITES_PADRAO, "attempt": 0,
            "native_fb": ss.aj_fb or motor == "IA (busca nativa)", "native_used": False, "engines": list(engines),
            "allow_unverified": ss.aj_nv, "coll_cfg": coletores_cfg(), "collect_log": [], "apify_items": 0,
            "perfil_botao": perfil_botao, "ratelimit": {}, "raw": {}, "dropped": [], "cands": [], "queries": [],
            "search_log": [], "llm_log": [], "trace": [], "errors": [], "reply": "", "intent": "", "missing": [],
        }
        with st.status("Trabalhando...", expanded=False) as status:
            t0 = time.perf_counter()
            build_graph().run(state, on_step=lambda n: status.update(label=LABELS.get(n, n) + "..."))
            state["wall_ms"] = round((time.perf_counter() - t0) * 1000)
            status.update(label="Pronto", state="error" if state["errors"] else "complete", expanded=False)
        st.markdown(sem_imagens(state["reply"]))
    novas = [{"role": "user", "content": prompt}, {"role": "assistant", "content": state["reply"]}]
    ss.messages += novas
    messages_add(novas)
    ss.profile = dict(state["profile"])
    if state["intent"] == "busca" and not state["missing"]:
        ss.top3 = state["top3"]
        search_add(prompt, ss.profile, ss.top3)
    ss.last_state = state
    ss.last_eff = compute_eff(state, pin, pout)
    usage_add_run(ss.last_eff)
    if state.get("ratelimit"):
        ss.setdefault("rate", {})[state["provider"]] = state["ratelimit"]


def caixa_de_mensagem():
    with st.container(key="caixa"):
        st.chat_input("Bairro, valor e tamanho" if not ss.messages else "Peça um ajuste na busca", key="entrada")


def perguntas():
    """Perguntas de refinamento: a primeira à vista, as outras recolhidas."""
    def mostra(i, q):
        st.markdown(f"**{q['pergunta']}**" if q["opcoes"] else q["pergunta"])
        if q["opcoes"]:
            with st.container(horizontal=True, gap="small"):
                for op in q["opcoes"]:
                    st.button(op["rotulo"], key=f"sug_{i}_{op['rotulo']}", on_click=responder,
                              args=(op["mensagem"], op["perfil"]))

    qs = sorted(sugestoes(ss.profile, ss.cart, ss.top3), key=lambda q: not q["opcoes"])
    if qs:
        mostra(0, qs[0])
    if len(qs) > 1:
        with st.expander("Mais perguntas para refinar"):
            for i, q in enumerate(qs[1:], 1):
                mostra(i, q)


def cartao(o, fin, selo):
    """Uma opção do resultado, com as ações."""
    k = cart_key(o["url"])
    with st.container(key=f"card_{k}"):
        st.markdown(card_html(o, fin, selo), unsafe_allow_html=True)
        with st.container(horizontal=True, gap="small"):
            if url_segura(o["url"]):
                st.link_button("Ver anúncio", o["url"], type="primary")
            if fin != "alugar" and st.button("Simular pagamento", key=f"sim_{k}"):
                pay_dialog(item_para_salvar(o))
            salvo = any(c["url"] == o["url"] for c in ss.cart)
            st.button("Salvo" if salvo else "Salvar", key=f"salvar_{k}", on_click=alternar_salvo, args=(o,),
                      icon=":material/check:" if salvo else None, help="Tirar dos salvos" if salvo else None)
            st.button("Descartar", key=f"desc_{k}", on_click=discard, args=(o,), type="tertiary",
                      help="Tira este imóvel do resultado. Ele não volta nas próximas buscas.")


def resultados():
    pf, visiveis = ss.profile, nao_descartados(ss.top3)
    fin = pf.get("finalidade")
    n = len(visiveis)
    if visiveis:
        st.title(f"{n} {'imóvel' if n == 1 else 'imóveis'}" + (f" para {fin}" if fin else "")
                 + (f" na região de {md(pf['bairro'])}" if pf.get("bairro") else ""), anchor=False)
    elif pf.get("bairro"):
        st.title(f"Busca em {md(pf['bairro'])}", anchor=False)
    crit = [f"Até {brl(pf['valor_max'])}" if pf.get("valor_max") else "", f"{int(pf['area_m2'])} m²" if pf.get("area_m2") else "",
            str(pf.get("tipo") or "").capitalize(), f"{int(pf['quartos'])} quarto(s)" if pf.get("quartos") else "",
            f"{int(pf['vagas'])} vaga(s)" if pf.get("vagas") else "",
            f"Perto de {', '.join(pf['referencias'])}" if pf.get("referencias") else ""]
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        if any(crit):
            st.markdown('<div class="criterios">' + "".join(f"<span>{htmllib.escape(c)}</span>" for c in crit if c) + "</div>",
                        unsafe_allow_html=True, width="content")
        if st.button("Editar busca", key="editar_busca"):
            editar_busca()
    if not visiveis:
        if ss.top3:
            vazio("Você descartou todas as opções", "Edite a busca para ver outras ou restaure um imóvel abaixo.")
        elif ss.last_state and ss.last_state["intent"] == "busca" and not ss.last_state["missing"]:
            vazio("Nenhum imóvel atende a esses critérios", "Tente aumentar o valor, reduzir a área ou mudar o bairro.")
        else:
            vazio("Seus resultados aparecem aqui", "Informe bairro, valor e tamanho para começar a busca.")
    for o, selo in zip(visiveis, selos(visiveis)):
        cartao(o, fin, selo)
    if ss.discarded:
        with st.expander(f"Descartados ({len(ss.discarded)})"):
            st.caption("Não aparecem em novas buscas, assim como os imóveis salvos. Restaure para que possam voltar.")
            for d in ss.discarded:
                a, b = st.columns([4, 1], vertical_alignment="center")
                a.markdown(f"[{md(titulo_limpo(d))}](<{url_segura(d['url'])}>), {md(d.get('fonte'))}, "
                           f"{md(brl(d['preco'])) if d.get('preco') else 'preço não informado'}")
                b.button("Restaurar", key=f"rest_{cart_key(d['url'])}", on_click=restore, args=(d,), width="stretch")


def pagina_buscar():
    prompt, perfil_botao = ss.get("entrada"), {}
    if ss.get("pendente"):
        msg, perfil = ss.pop("pendente")
        if not prompt:
            prompt, perfil_botao = msg, perfil

    if not prompt and not ss.messages and not ss.top3:  # primeira visita: só a pergunta e exemplos
        with st.container(key="inicio"):
            st.markdown(logo_html(ICONE, "logo-inicio"), unsafe_allow_html=True)
            st.title("Que imóvel você procura?", anchor=False)
            st.markdown("Diga o bairro, o valor e o tamanho. O agente procura nos principais portais e traz as 3 melhores opções.")
            caixa_de_mensagem()
            st.markdown("**Exemplos**")
            for i, ex in enumerate(EXEMPLOS):
                st.button(ex, key=f"ex_{i}", on_click=responder, args=(ex, {}), width="stretch")
    else:
        with st.container(key="busca"):
            esq, dir_ = st.columns([1, 2.6], gap="medium")
        with esq, st.container(key="conversa"):
            with st.container(key="historico_conversa", height=320, border=False, autoscroll=True):
                for m in ss.messages:
                    with st.chat_message(m["role"]):
                        st.markdown(sem_imagens(m["content"]))
                if prompt:
                    with dir_:
                        aviso = st.empty()
                    with aviso.container():
                        vazio("Trabalhando no seu pedido", "Uma busca nos portais pode levar até um minuto.")
                    processar(prompt, perfil_botao)
                    aviso.empty()
            perguntas()  # depois do processamento, para usar o perfil e as opções já atualizados
            caixa_de_mensagem()
            st.button("Nova conversa", type="tertiary", on_click=nova_conversa,
                      help="Apaga a conversa gravada. Os salvos, os descartados e o histórico de buscas continuam.")
        with dir_:
            resultados()
    if not COM_SENHA:
        st.caption("App sem senha: quem tiver o link usa suas chaves de IA e vê seus dados. Veja como proteger em Ajustes.")


# ----------------------------------------------------------------------------
# Página Salvos
# ----------------------------------------------------------------------------
def csv_salvos():
    import pandas as pd

    linhas = [{"Imóvel": c["titulo"], "Site": c["fonte"], "Tipo": c.get("tipo_detectado") or "—", "Preço": c.get("preco"),
               "Área (m²)": c.get("area_m2"), "R$/m²": m2_de(c), "Quartos": c.get("quartos"), "Vagas": c.get("vagas"),
               "Aderência": c.get("aderencia"), "Busca": c.get("busca"), "Salvo em": c.get("salvo_em"), "Link": c["url"]}
              for c in ss.cart]
    return pd.DataFrame(linhas).map(csv_seguro).to_csv(index=False).encode("utf-8-sig")


def pagina_salvos():
    n = len(ss.cart)
    st.title("Salvos" if not n else f"{n} {'imóvel salvo' if n == 1 else 'imóveis salvos'}", anchor=False)
    if not n:
        vazio("Nenhum imóvel salvo", "Toque em Salvar em um resultado para comparar os imóveis aqui, lado a lado.")
        if st.button("Ir para a busca", type="primary"):
            st.switch_page(PG_BUSCAR)
        return
    with st.container(horizontal=True, gap="small"):
        st.download_button("Baixar planilha (CSV)", csv_salvos(), "imoveis_salvos.csv", "text/csv")
        with st.popover("Remover todos"):
            st.write("Os imóveis salvos serão apagados.")
            st.button("Apagar todos os salvos", type="primary", on_click=limpar_salvos)
    grupos = [("Para comprar", [c for c in ss.cart if c.get("finalidade") != "alugar"]),
              ("Para alugar", [c for c in ss.cart if c.get("finalidade") == "alugar"])]
    for nome, itens in grupos:  # compara compra com compra e aluguel com aluguel
        if not itens:
            continue
        if all(g[1] for g in grupos):
            st.header(nome, anchor=False)
        melhor = melhores(itens)
        for i in range(0, len(itens), 3):
            for col, c in zip(st.columns(3), itens[i:i + 3]):
                k = cart_key(c["url"])
                with col, st.container(key=f"salvo_{k}"):
                    st.markdown(salvo_html(c, melhor), unsafe_allow_html=True)
                    if c.get("finalidade") != "alugar" and st.button("Simular pagamento", key=f"pagar_{k}", type="primary",
                                                                     width="stretch"):
                        pay_dialog(c)
                    if url_segura(c["url"]):
                        st.link_button("Ver anúncio", c["url"], width="stretch")
                    st.button("Remover", key=f"rem_{k}", type="tertiary", on_click=remover_salvo, args=(c["url"],),
                              width="stretch")


# ----------------------------------------------------------------------------
# Página Histórico
# ----------------------------------------------------------------------------
def pagina_historico():
    st.title("Buscas anteriores", anchor=False)
    hist = search_list(limit=30)
    if not hist:
        vazio("Nenhuma busca ainda", "As buscas concluídas ficam guardadas aqui, com as opções encontradas.")
        return
    for b in hist:
        pf = b["perfil"]
        quando = time.strftime("%d/%m %H:%M", time.localtime(b["ts"]))
        resumo = " ".join(str(x) for x in (str(pf.get("tipo") or "imóvel").capitalize(),
                                           f"para {pf['finalidade']}" if pf.get("finalidade") else "",
                                           f"em {pf['bairro']}" if pf.get("bairro") else "") if x)
        n = len(b["top3"])
        with st.expander(f"{md(resumo)}, {quando} ({n} {'opção' if n == 1 else 'opções'})"):
            st.caption(md(b["pergunta"]))
            for o in b["top3"]:
                st.markdown(f"- [{md(titulo_limpo(o))}](<{url_segura(o['url'])}>), "
                            f"{md(brl(o['preco'])) if o.get('preco') else 'preço não informado'}")
            if st.button("Ver resultado", key=f"reopen_{b['id']}"):
                reopen_search(b)
                st.switch_page(PG_BUSCAR)


# ----------------------------------------------------------------------------
# Página Ajustes
# ----------------------------------------------------------------------------
def pagina_ajustes():
    st.title("Ajustes", anchor=False)
    if not COM_SENHA:
        st.warning("App sem senha: quem tiver o link usa suas chaves de IA e vê seus dados. Defina `APP_PASSWORD` nos secrets.")
    geral, portais, custos, diag = st.tabs(["Geral", "Portais", "Custos", "Diagnóstico"])
    with geral:
        ajustes_gerais()
    with portais:
        ajustes_portais()
    with custos:
        ajustes_custos()
    with diag:
        ajustes_diagnostico()


def ajustes_gerais():
    a, b = st.columns(2, gap="large")
    with a:
        st.header("Busca", anchor=False)
        st.text_input("Cidade padrão", key="aj_cidade")
        st.multiselect("Sites", list(SITES), key="aj_sites")
        if len(ss.aj_sites) > 4:
            st.caption("Com mais de 4 sites, as buscas são agrupadas em lotes de 3 para evitar bloqueio do DuckDuckGo.")
        st.toggle("Mostrar anúncios não verificados", key="aj_nv",
                  help="Desligado: só aparecem anúncios confirmados no ar (evita links de imóveis já vendidos/alugados). "
                       "Ligue se algum site bloquear a verificação e você quiser ver esses anúncios mesmo assim.")
    with b:
        st.header("Inteligência artificial", anchor=False)
        st.radio("Provedor", list(CHAVES_IA), horizontal=True, key="aj_provider", on_change=gravar_ia)
        if not secret(CHAVES_IA[provider]):
            st.warning(f"A chave da {provider} não está configurada (secret {CHAVES_IA[provider]}).")
        sel = st.selectbox(
            "Modelo", MODEL_OPTIONS[provider] + [OTHER], key=f"aj_modelo_{provider}", on_change=gravar_ia,
            format_func=lambda m: (f"{m} (US$ {PRICES[m][0]:g} / {PRICES[m][1]:g} por 1M)" if m in PRICES else m),
            help="Preços: entrada / saída por 1M de tokens. Modelos menores são mais baratos e rápidos.")
        if sel == OTHER:
            st.text_input("ID do modelo", key=f"aj_modelo_id_{provider}", on_change=gravar_ia, placeholder="cole o ID exato do modelo")
        st.toggle("Usar a busca da própria IA se faltarem opções", key="aj_fb",
                  help="Usada se o DuckDuckGo falhar ou faltarem opções. ~US$ 0,01 por busca + tokens.")


def ajustes_portais():
    urls, apify = tabelas_coletores()
    if "ed_pages" not in ss or "base_urls" not in ss:  # entrou na página: a tabela recomeça da última versão editada
        ss.base_urls, ss.base_apify = urls, apify
    st.header("Leitura direta dos portais", anchor=False)
    st.toggle("Ler os portais diretamente (recomendado)", key="aj_coll_on",
              help="Lê a página de busca de cada portal: dezenas de anúncios atuais por consulta, com preço e "
                   "área. Com 8+ opções boas, o buscador e o fallback pago nem são usados.")
    st.toggle("ZAP e Viva Real via API interna (experimental)", key="aj_glue",
              help="Costuma ser bloqueada em servidores de nuvem (Cloudflare). Se falhar, use o Apify abaixo.")
    st.text_input("UF padrão", max_chars=2, key="aj_uf", width=160,
                  help="Usada quando a cidade não está na lista interna (capitais e grandes cidades já são reconhecidas).")
    col_site = {"Site": st.column_config.SelectboxColumn(options=list(SITES))}
    ss.tab_urls = st.data_editor(ss.base_urls, num_rows="dynamic", hide_index=True, width="stretch", key="ed_pages",
                                 column_config=col_site)
    st.caption("Placeholders: {bairro_slug} {cidade_slug} {uf} {UF} {estado} {alugar_comprar} {aluguel_venda} "
               "{para_alugar_a_venda}. Para Tamaras, Pilar Homes e Thura: abra uma busca no site, copie a URL e "
               "troque bairro/cidade pelos placeholders.")
    st.caption("Ler páginas de portais pode contrariar os termos de uso deles. Use para consulta pessoal; "
               "o app guarda os resultados em cache por 1 hora para não repetir acessos.")
    st.header("Endereços dos sites", anchor=False)
    for col, n in zip(st.columns(3), DOMINIOS_EDITAVEIS):
        col.text_input(n, key=f"aj_dom_{n}")
    st.caption("O domínio da Thura não foi verificado. Se a busca não achar nada nos sites, confirme o endereço oficial.")
    st.header("Apify", anchor=False)
    st.caption("Opcional, pago por anúncio; contorna bloqueios com proxies residenciais. Token (secret APIFY_TOKEN): "
               + ("configurado." if secret("APIFY_TOKEN") else "não configurado."))
    ss.tab_apify = st.data_editor(ss.base_apify, num_rows="dynamic", hide_index=True, width="stretch", key="ed_apify",
                                  column_config=col_site)
    st.caption("Ator no formato usuario/nome-do-ator (escolha um na Apify Store). Adapte o Input ao formato do ator; "
               "aceita os mesmos placeholders e {search_url} (o modelo de URL do site, já preenchido).")


def ajustes_custos():
    painel_eficiencia()
    st.header("Preços e saldo", anchor=False)
    a, b = st.columns(2)
    a.number_input("Preço entrada (US$/1M tokens)", min_value=0.0, step=0.01, format="%.3f", key=f"aj_pin_{provider}_{MODELO}")
    b.number_input("Preço saída (US$/1M tokens)", min_value=0.0, step=0.01, format="%.3f", key=f"aj_pout_{provider}_{MODELO}")
    if MODELO not in PRICES:
        st.caption("Modelo sem preço cadastrado: informe os valores acima para o custo ficar correto.")
    a.number_input("Cotação US$ para R$", min_value=0.0, step=0.05, key="aj_fx", help="Edite conforme a cotação do dia.")
    u = usage_load()
    saldo = b.number_input(f"Saldo atual na {provider} (US$)", min_value=0.0, step=1.0, key=f"saldo_{provider}",
                           value=float(u["budget"].get(provider, 0.0)),
                           help="Copie do console de cobrança do provedor. O app desconta cada consulta a partir daí.")
    if saldo != float(u["budget"].get(provider, 0.0)):
        u["budget"][provider], u["since"][provider] = saldo, time.time()
        usage_save(u)
        st.rerun()  # o painel acima usa o saldo
    if st.button("Zerar contador de gasto"):
        u["since"][provider] = time.time()
        usage_save(u)
        st.rerun()


def ajustes_diagnostico():
    st.header("Chaves", anchor=False)
    for label, name in CHAVES_IA.items():
        v, src = secret_info(name)
        st.write(f"**{label}:** " + (f"final `{v[-4:]}`, {len(v)} caracteres, fonte: {src}" if v else "não encontrada"))
    if st.button("Testar chaves"):
        st.write("OpenAI:", test_key("OpenAI"))
        st.write("Claude:", test_key("Claude"))
    st.header("Motores de busca", anchor=False)
    a, b = st.columns(2)
    a.selectbox("Motor de busca", ["Automático", "DuckDuckGo"] + MOTORES_COM_CHAVE + ["IA (busca nativa)"], key="aj_motor",
                help="Automático: motores com chave primeiro, depois o DuckDuckGo. "
                     "IA (busca nativa): pula o DuckDuckGo e usa a busca da própria IA (paga por busca).")
    b.selectbox("Backend do DuckDuckGo", ["auto", "duckduckgo", "bing", "brave", "google", "yahoo", "mojeek"], key="aj_ddg",
                help="Se um backend funcionar no teste abaixo e o auto não, escolha-o aqui.")
    pausa = CACHE.get("ddg_down_until", 0) - time.time()
    if pausa > 0 and "DuckDuckGo" in engines:
        st.warning(f"DuckDuckGo pausado por ~{int(pausa // 60) + 1} min (falhou há pouco); usando a busca nativa da IA.")
        if st.button("Reativar DuckDuckGo agora"):
            CACHE.pop("ddg_down_until", None)
            st.rerun()
    if not MOTORES_COM_CHAVE:
        st.caption("Dica: `TAVILY_API_KEY` (créditos mensais grátis) ou `SERPER_API_KEY` (cota inicial grátis) nos secrets "
                   "deixam a busca complementar bem mais estável que o DuckDuckGo.")
    st.caption("Proxy (secret DDG_PROXY): " + ("configurado" if DDG_CFG["proxy"] else "não configurado"))
    with st.container(horizontal=True, gap="small"):
        testar_buscas = st.button("Testar buscas agora")
        testar_portais = st.button("Testar leitura dos portais",
                                   help="Consulta de exemplo nos sites marcados: Pinheiros, São Paulo, compra, 80 m², até R$ 3 milhões.")
        if st.button("Limpar cache de buscas"):
            CACHE.clear()
            st.toast("Cache limpo")
    if testar_buscas:
        with st.spinner("Testando..."):
            df, ver = test_engines()
        st.caption(f"Biblioteca ddgs: {ver}")
        st.dataframe(df, hide_index=True, width="stretch")
    if testar_portais:
        with st.spinner("Lendo os portais..."):
            itens, log, _ = run_collectors({"bairro": "Pinheiros", "cidade": "São Paulo", "valor_max": 3_000_000,
                                            "area_m2": 80, "finalidade": "comprar"}, ss.aj_sites, coletores_cfg())
        if log:
            st.dataframe(log, hide_index=True, width="stretch")
            st.caption(f"{len(itens)} anúncios lidos no total.")
        else:
            st.info("Nenhum site marcado tem leitura direta configurada.")
    st.header("Última busca", anchor=False)
    st.caption(f"Dados gravados em {backend()}.")
    painel_debug()


def painel_debug():
    """Erros, passos do grafo, chamadas de IA e anúncios descartados da última busca."""
    s = ss.last_state
    if not s:
        st.caption("Faça uma busca para ver os detalhes técnicos.")
    else:
        for e in s["errors"]:
            st.error(e)
        t = st.tabs(["Grafo", "LLM", "Buscas", "Candidatos", "Descartados", "Estado", "Coletores"])
        with t[6]:
            st.caption("Leitura direta dos portais (1ª fonte). Sites com 3+ anúncios aqui não passam pelo buscador.")
            st.dataframe(s.get("collect_log", []), width="stretch")
        with t[0]:
            st.dataframe(s["trace"], width="stretch")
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
            st.dataframe(s["search_log"], width="stretch")
        with t[3]:
            st.json([{k: v for k, v in c.items() if k != "trecho"} for c in s["cands"]], expanded=False)
        with t[4]:
            st.caption("Links descartados e o motivo (listagem, área abaixo do mínimo, preço, fora do ar, já nos salvos ou descartado por você).")
            st.dataframe(s["dropped"], width="stretch")
        with t[5]:
            st.json({"perfil": s["profile"], "intent": s["intent"], "faltando": s["missing"],
                     "tentativas": s["attempt"], "native_usada": s["native_used"]}, expanded=False)


def painel_eficiencia():
    """Custo e tempo da última consulta, acumulado e saldo."""
    import pandas as pd

    e = ss.last_eff
    st.header("Última consulta", anchor=False)
    if not e:
        st.caption("Faça uma busca para ver custo e tempo.")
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
    st.header(f"Acumulado na {provider}", anchor=False)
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

    st.header(f"Saldo disponível na {provider}", anchor=False)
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
        st.info("Informe seu saldo atual em **Preços e saldo**, abaixo. Até onde sei, OpenAI e "
                "Anthropic não expõem o saldo por chave de API: o app desconta o custo de cada consulta "
                "do valor que você informar. O saldo real fica no console de cobrança do provedor.")
    rl = ss.get("rate", {}).get(provider)
    if rl:
        st.markdown("##### Limite de uso da API (janela atual)")
        st.markdown(tiles([(k.capitalize(), str(v), "") for k, v in rl.items()]), unsafe_allow_html=True)
        st.caption("Vem dos headers da última chamada; é o limite de taxa, não o saldo financeiro.")


pagina.run()
